"""Pure M2 PostgreSQL 16 storage backend adapter (optional ``psycopg`` dependency).

Provides a SQLite-compatible connection wrapper (:class:`PostgresCompatConnection`)
and high-level entrypoint (:func:`open_postgres_runtime`) backed by
``open_ontology/schema_pg.sql`` with real PostgreSQL PL/pgSQL physical write-gate
triggers, append-only ``ontology_action_runs``, MVCC cross-connection OCC locking,
schema-level multi-tenant isolation, and lock-free ``copy_to_sqlite`` support for
``OntologyRuntime.fork()``.

Importing this module never fails when ``psycopg`` is absent; only connecting to
PostgreSQL requires ``psycopg[binary] >= 3.1``.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import threading
from typing import Any, Iterator, Mapping, Sequence

try:
    import psycopg
    from psycopg import errors as pg_errors
except ImportError as exc:  # pragma: no cover - optional runtime dependency
    psycopg = None  # type: ignore[assignment]
    pg_errors = None  # type: ignore[assignment]
    _PSYCOPG_IMPORT_ERROR: ImportError | None = exc
else:
    _PSYCOPG_IMPORT_ERROR = None

from .runtime import OntologyRuntime, _CORE_SCHEMA_TABLES
from .sandbox import LoadedObject
from .settlement import SourceBridge, WorldMode
from .spec import (
    Actor,
    ConcurrencyConflictError,
    GovernanceViolationError,
    InvariantError,
    OntologySpec,
)
from .store import (
    CORE_SCHEMA_TABLES,
    MASKED_FIELD_INDEX_FORBIDDEN,
    OntologyStore,
    plan_spec_indexes,
    validate_index_field_allowed,
)

__all__ = [
    "SCHEMA_PG_PATH",
    "PostgresCompatRow",
    "PostgresCompatCursor",
    "PostgresCompatConnection",
    "PostgresOntologyStore",
    "PostgresOntologyRuntime",
    "open_postgres_runtime",
    "translate_sqlite_sql",
    "split_sql_script",
    "require_psycopg",
]

SCHEMA_PG_PATH = Path(__file__).with_name("schema_pg.sql")

_SCHEMA_IDENT_RE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
_SAFE_FIELD_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")


def _pg_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _pg_partition_name(prefix: str, key: str) -> str:
    slug = re.sub(r"[^a-z0-9_]+", "_", str(key).lower()).strip("_") or "obj"
    cand = f"{prefix}_{slug}"
    if len(cand) <= 63:
        return cand
    digest = hashlib.sha256(str(key).encode("utf-8")).hexdigest()[:8]
    return f"{prefix}_{slug[: 63 - len(prefix) - 10]}_{digest}"


def _pg_index_name(part_name: str, field_name: str) -> str:
    slug = re.sub(r"[^a-z0-9_]+", "_", f"{part_name}__{field_name}".lower()).strip("_")
    cand = f"idx_{slug}"
    if len(cand) <= 63:
        return cand
    digest = hashlib.sha256(f"{part_name}.{field_name}".encode("utf-8")).hexdigest()[:8]
    return f"idx_{slug[: 63 - 13]}_{digest}"


def _month_bounds_iso(year: int, month: int) -> tuple[str, str]:
    if not (1970 <= year <= 9999 and 1 <= month <= 12):
        raise ValueError(f"invalid partition year/month: {year}-{month}")
    next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)
    start = f"{year:04d}-{month:02d}-01T00:00:00+00:00"
    end = f"{next_year:04d}-{next_month:02d}-01T00:00:00+00:00"
    return start, end


def _adjacent_months(now: datetime | None = None) -> list[tuple[int, int]]:
    dt = now or datetime.now(timezone.utc)
    y, m = dt.year, dt.month
    prev_ym = (y - 1, 12) if m == 1 else (y, m - 1)
    next_ym = (y + 1, 1) if m == 12 else (y, m + 1)
    return [prev_ym, (y, m), next_ym]

_TABLE_PRIMARY_KEYS: dict[str, tuple[str, ...]] = {
    "ontology_write_gate": ("id",),
    "ontology_registry": ("kind", "name"),
    "ontology_objects": ("object_type", "object_id"),
    "ontology_links": ("link_type", "source_type", "source_id", "target_type", "target_id"),
    "ontology_action_runs": ("run_id",),
    "ontology_overlay": ("object_type", "object_id"),
}

_DOLLAR_TAG_RE = re.compile(r"^\$([A-Za-z_][A-Za-z0-9_]*)?\$")
_INSERT_OR_IGNORE_RE = re.compile(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\s+", re.IGNORECASE)
_INSERT_OR_REPLACE_RE = re.compile(
    r"^\s*INSERT\s+OR\s+REPLACE\s+INTO\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]+)\)\s*VALUES\s*(.+)$",
    re.IGNORECASE | re.DOTALL,
)
_SQLITE_MASTER_TABLES_RE = re.compile(
    r"SELECT\s+name\s+FROM\s+sqlite_master\s+WHERE\s+type\s*=\s*'table'",
    re.IGNORECASE,
)


def require_psycopg() -> Any:
    """Return imported ``psycopg`` module or raise a clear installation error."""
    if psycopg is None:
        raise ImportError(
            "psycopg (>=3.1) is required for the PostgreSQL backend; "
            'install with `pip install "psycopg[binary]>=3.1"`'
        ) from _PSYCOPG_IMPORT_ERROR
    return psycopg


def _validate_schema_name(schema_name: str) -> str:
    cleaned = str(schema_name).strip()
    if not _SCHEMA_IDENT_RE.fullmatch(cleaned):
        raise ValueError(
            f"invalid PostgreSQL schema_name {schema_name!r}; must match {_SCHEMA_IDENT_RE.pattern}"
        )
    return cleaned


def _replace_qmarks_and_percent(sql: str, *, escape_percent: bool) -> str:
    """Replace SQLite ``?`` placeholders outside strings/comments/dollar-quotes with ``%s``."""
    out: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        # Single-line comment
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            end = sql.find("\n", i)
            if end == -1:
                seg = sql[i:]
                out.append(seg.replace("%", "%%") if escape_percent else seg)
                break
            seg = sql[i : end + 1]
            out.append(seg.replace("%", "%%") if escape_percent else seg)
            i = end + 1
            continue
        # Block comment
        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            end = sql.find("*/", i + 2)
            if end == -1:
                seg = sql[i:]
                out.append(seg.replace("%", "%%") if escape_percent else seg)
                break
            seg = sql[i : end + 2]
            out.append(seg.replace("%", "%%") if escape_percent else seg)
            i = end + 2
            continue
        # Single-quoted literal
        if ch == "'":
            j = i + 1
            while j < n:
                if sql[j] == "'":
                    if j + 1 < n and sql[j + 1] == "'":
                        j += 2
                        continue
                    j += 1
                    break
                j += 1
            seg = sql[i:j]
            out.append(seg.replace("%", "%%") if escape_percent else seg)
            i = j
            continue
        # Double-quoted identifier
        if ch == '"':
            j = i + 1
            while j < n:
                if sql[j] == '"':
                    if j + 1 < n and sql[j + 1] == '"':
                        j += 2
                        continue
                    j += 1
                    break
                j += 1
            seg = sql[i:j]
            out.append(seg.replace("%", "%%") if escape_percent else seg)
            i = j
            continue
        # Dollar-quoted PL/pgSQL string ($tag$...$tag$)
        if ch == "$":
            m = _DOLLAR_TAG_RE.match(sql[i:])
            if m:
                tag = m.group(0)
                close_idx = sql.find(tag, i + len(tag))
                if close_idx != -1:
                    seg = sql[i : close_idx + len(tag)]
                    out.append(seg.replace("%", "%%") if escape_percent else seg)
                    i = close_idx + len(tag)
                    continue
        if ch == "?":
            out.append("%s")
            i += 1
            continue
        if ch == "%" and escape_percent:
            out.append("%%")
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def split_sql_script(script: str) -> list[str]:
    """Split a SQL script at top-level semicolons, respecting quotes and PL/pgSQL dollar blocks."""
    statements: list[str] = []
    start = 0
    i = 0
    n = len(script)
    while i < n:
        ch = script[i]
        if ch == "-" and i + 1 < n and script[i + 1] == "-":
            end = script.find("\n", i)
            i = n if end == -1 else end + 1
            continue
        if ch == "/" and i + 1 < n and script[i + 1] == "*":
            end = script.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue
        if ch == "'":
            i += 1
            while i < n:
                if script[i] == "'":
                    if i + 1 < n and script[i + 1] == "'":
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            continue
        if ch == '"':
            i += 1
            while i < n:
                if script[i] == '"':
                    if i + 1 < n and script[i + 1] == '"':
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            continue
        if ch == "$":
            m = _DOLLAR_TAG_RE.match(script[i:])
            if m:
                tag = m.group(0)
                close_idx = script.find(tag, i + len(tag))
                if close_idx != -1:
                    i = close_idx + len(tag)
                    continue
        if ch == ";":
            stmt = script[start:i].strip()
            if stmt:
                statements.append(stmt)
            start = i + 1
        i += 1
    tail = script[start:].strip()
    if tail:
        statements.append(tail)
    return statements


def translate_sqlite_sql(sql: str, *, has_params: bool = False) -> str | None:
    """Translate SQLite runtime SQL idioms into standard PostgreSQL 16 SQL.

    Returns ``None`` for SQLite-only no-ops such as ``PRAGMA ...``.
    """
    stripped = sql.strip()
    if not stripped:
        return ""

    core = stripped.rstrip(";").strip()
    upper = core.upper()

    if upper.startswith("PRAGMA ") or upper == "PRAGMA":
        return None
    if upper == "BEGIN IMMEDIATE":
        return "BEGIN"
    if _SQLITE_MASTER_TABLES_RE.search(core):
        translated = _SQLITE_MASTER_TABLES_RE.sub(
            "SELECT tablename AS name FROM pg_tables WHERE schemaname = current_schema()",
            core,
        )
        return _replace_qmarks_and_percent(translated, escape_percent=has_params)

    if _INSERT_OR_IGNORE_RE.match(core):
        rewritten = _INSERT_OR_IGNORE_RE.sub("INSERT INTO ", core, count=1).rstrip()
        if "ON CONFLICT" not in rewritten.upper():
            rewritten = f"{rewritten} ON CONFLICT DO NOTHING"
        return _replace_qmarks_and_percent(rewritten, escape_percent=has_params)

    m_replace = _INSERT_OR_REPLACE_RE.match(core)
    if m_replace:
        table = m_replace.group(1)
        cols_raw = m_replace.group(2)
        values_tail = m_replace.group(3).rstrip()
        cols = [c.strip().strip('"') for c in cols_raw.split(",") if c.strip()]
        pk_cols = _TABLE_PRIMARY_KEYS.get(table)
        if not pk_cols:
            raise ValueError(f"INSERT OR REPLACE unsupported on unknown table {table!r}")
        pk_set = set(pk_cols)
        non_pk = [c for c in cols if c not in pk_set]
        conflict_target = ", ".join(pk_cols)
        if non_pk:
            updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in non_pk)
            on_conflict = f"ON CONFLICT ({conflict_target}) DO UPDATE SET {updates}"
        else:
            on_conflict = f"ON CONFLICT ({conflict_target}) DO NOTHING"
        rewritten = f"INSERT INTO {table} ({cols_raw}) VALUES {values_tail} {on_conflict}"
        return _replace_qmarks_and_percent(rewritten, escape_percent=has_params)

    return _replace_qmarks_and_percent(core, escape_percent=has_params)


class PostgresCompatRow:
    """``sqlite3.Row``-compatible row object supporting index, slice, and key lookups."""

    __slots__ = ("_columns", "_values", "_index_by_name")

    def __init__(self, columns: Sequence[str], values: Sequence[Any]) -> None:
        self._columns = tuple(columns)
        self._values = tuple(values)
        self._index_by_name = {col.lower(): idx for idx, col in enumerate(self._columns)}

    def keys(self) -> list[str]:
        return list(self._columns)

    def __len__(self) -> int:
        return len(self._values)

    def __iter__(self) -> Iterator[Any]:
        return iter(self._values)

    def __getitem__(self, key: int | slice | str) -> Any:
        if isinstance(key, (int, slice)):
            return self._values[key]
        if isinstance(key, str):
            idx = self._index_by_name.get(key.lower())
            if idx is None:
                raise IndexError(f"No item with that key: {key!r}")
            return self._values[idx]
        raise TypeError(f"indices must be integers, slices, or strings, not {type(key).__name__}")

    def __repr__(self) -> str:
        pairs = ", ".join(f"{c}={v!r}" for c, v in zip(self._columns, self._values))
        return f"PostgresCompatRow({pairs})"


class PostgresCompatCursor:
    """Eagerly materialized ``sqlite3.Cursor``-compatible wrapper over a ``psycopg`` cursor."""

    def __init__(
        self,
        *,
        rows: Sequence[PostgresCompatRow] = (),
        rowcount: int = -1,
    ) -> None:
        self._rows = list(rows)
        self._pos = 0
        self.rowcount = int(rowcount)

    def fetchone(self) -> PostgresCompatRow | None:
        if self._pos >= len(self._rows):
            return None
        row = self._rows[self._pos]
        self._pos += 1
        return row

    def fetchall(self) -> list[PostgresCompatRow]:
        rest = self._rows[self._pos :]
        self._pos = len(self._rows)
        return list(rest)

    def fetchmany(self, size: int = 1) -> list[PostgresCompatRow]:
        end = min(len(self._rows), self._pos + max(0, int(size)))
        batch = self._rows[self._pos : end]
        self._pos = end
        return list(batch)

    def __iter__(self) -> Iterator[PostgresCompatRow]:
        return iter(self.fetchall())


def _translate_pg_exception(exc: Exception) -> Exception:
    msg = str(exc)
    if pg_errors is not None:
        if "GOVERNANCE_VIOLATION" in msg:
            return GovernanceViolationError(msg, code="GOVERNANCE_VIOLATION")
        if isinstance(exc, pg_errors.UniqueViolation):
            return ConcurrencyConflictError(msg)
        if isinstance(exc, pg_errors.IntegrityError):
            return GovernanceViolationError(msg)
    return exc


class PostgresCompatConnection:
    """Thread-safe ``sqlite3.Connection``-compatible adapter over PostgreSQL 16 (``psycopg``)."""

    def __init__(
        self,
        dsn: str,
        *,
        schema_name: str | None = None,
        auto_init_schema: bool = True,
    ) -> None:
        pg = require_psycopg()
        self.dsn = str(dsn)
        self.schema_name = _validate_schema_name(schema_name) if schema_name is not None else None
        self._lock = threading.RLock()
        self._pg_conn = pg.connect(self.dsn, autocommit=True)
        self.is_initialized = False
        self._closed = False

        if self.schema_name is not None:
            with self._lock:
                self._raw_exec(f'CREATE SCHEMA IF NOT EXISTS "{self.schema_name}"')
                self._raw_exec(f'SET search_path TO "{self.schema_name}"')

        if auto_init_schema:
            self.ensure_schema()

    @property
    def raw_connection(self) -> Any:
        return self._pg_conn

    def _raw_exec(
        self,
        sql: str,
        params: Sequence[Any] | None = None,
        *,
        stringify_jsonb: bool = True,
    ) -> PostgresCompatCursor:
        try:
            with self._pg_conn.cursor() as cur:
                if params:
                    cur.execute(sql, tuple(params))
                else:
                    cur.execute(sql)
                if cur.description is None:
                    return PostgresCompatCursor(rows=(), rowcount=cur.rowcount)
                cols = [desc.name for desc in cur.description]
                raw_rows = cur.fetchall()
                if stringify_jsonb:
                    rows = [
                        PostgresCompatRow(
                            cols,
                            tuple(
                                _pg_dumps(v) if isinstance(v, (dict, list)) else v
                                for v in vals
                            ),
                        )
                        for vals in raw_rows
                    ]
                else:
                    rows = [PostgresCompatRow(cols, vals) for vals in raw_rows]
                return PostgresCompatCursor(rows=rows, rowcount=cur.rowcount)
        except Exception as exc:
            translated = _translate_pg_exception(exc)
            if translated is not exc:
                raise translated from exc
            raise

    def ensure_schema(self) -> None:
        with self._lock:
            rows = self._raw_exec(
                "SELECT tablename FROM pg_tables WHERE schemaname = current_schema()"
            ).fetchall()
            existing = {str(r["tablename"]) for r in rows}
            if not _CORE_SCHEMA_TABLES <= existing:
                self.executescript(SCHEMA_PG_PATH.read_text(encoding="utf-8"))
            self._ensure_default_and_time_partitions()
            self.is_initialized = True

    def _ensure_default_and_time_partitions(self) -> None:
        """Ensure PG16 DEFAULT partitions and current monthly RANGE action_runs partitions."""
        self._raw_exec(
            "CREATE TABLE IF NOT EXISTS ontology_objects__p_default "
            "PARTITION OF ontology_objects DEFAULT"
        )
        self._raw_exec(
            "CREATE TABLE IF NOT EXISTS ontology_action_runs__p_default "
            "PARTITION OF ontology_action_runs DEFAULT"
        )
        for year, month in _adjacent_months():
            self.ensure_action_run_month_partition(year, month)

    def ensure_action_run_month_partition(self, year: int, month: int) -> str:
        """Idempotently provision a monthly ``RANGE (executed_at)`` partition for ``ontology_action_runs``."""
        part_name = f"ontology_action_runs__p_{year:04d}_{month:02d}"
        start_iso, end_iso = _month_bounds_iso(year, month)
        with self._lock:
            exists = self._raw_exec(
                "SELECT 1 FROM pg_tables WHERE schemaname = current_schema() AND tablename = %s",
                (part_name,),
            ).fetchone()
            if exists is not None:
                return part_name
            conflict = self._raw_exec(
                "SELECT EXISTS ("
                "  SELECT 1 FROM ontology_action_runs__p_default "
                "  WHERE executed_at >= %s AND executed_at < %s"
                ") AS has_rows",
                (start_iso, end_iso),
            ).fetchone()
            if conflict is not None and bool(conflict["has_rows"]):
                return "ontology_action_runs__p_default"
            self._raw_exec(
                f'CREATE TABLE IF NOT EXISTS "{part_name}" '
                f"PARTITION OF ontology_action_runs "
                f"FOR VALUES FROM ('{start_iso}') TO ('{end_iso}')"
            )
            return part_name

    def execute(self, sql: str, params: Sequence[Any] | Mapping[str, Any] = ()) -> PostgresCompatCursor:
        with self._lock:
            if isinstance(params, Mapping):
                raise TypeError("named dict parameters are not supported; pass sequence parameters")
            param_tuple = tuple(params) if params else ()
            translated = translate_sqlite_sql(sql, has_params=bool(param_tuple))
            if translated is None or translated == "":
                return PostgresCompatCursor(rows=(), rowcount=0)
            return self._raw_exec(translated, param_tuple or None)

    def executescript(self, script: str) -> PostgresCompatCursor:
        with self._lock:
            last = PostgresCompatCursor(rows=(), rowcount=0)
            for stmt in split_sql_script(script):
                translated = translate_sqlite_sql(stmt, has_params=False)
                if translated is None or translated == "":
                    continue
                last = self._raw_exec(translated)
            return last

    def drop_schema(self) -> None:
        """Drop isolated non-public schema created for this connection, if configured."""
        if not self.schema_name or self.schema_name == "public":
            raise ValueError("refusing to drop 'public' or unset schema")
        with self._lock:
            self._raw_exec(f'DROP SCHEMA IF EXISTS "{self.schema_name}" CASCADE')
            self.is_initialized = False

    def copy_to_sqlite(self, target_sqlite_conn: sqlite3.Connection) -> None:
        """Read-only snapshot clone from PostgreSQL 16 into an in-memory SQLite ``fork()``."""
        with self._lock:
            reg_rows = self._raw_exec(
                "SELECT kind, name, spec_json, updated_at FROM ontology_registry ORDER BY kind, name"
            ).fetchall()
            obj_rows = self._raw_exec(
                "SELECT object_type, object_id, title, properties_json, version, "
                "security_tags_json, content_hash, updated_at "
                "FROM ontology_objects ORDER BY object_type, object_id"
            ).fetchall()
            link_rows = self._raw_exec(
                "SELECT link_type, source_type, source_id, target_type, target_id "
                "FROM ontology_links ORDER BY link_type, source_type, source_id, target_type, target_id"
            ).fetchall()
            run_rows = self._raw_exec(
                "SELECT run_id, action_type, actor_id, actor_role, params_json, status, "
                "read_versions_json, object_diff_json, approved_by, reverted_by_run_id, "
                "executed_at, error_code, error_message "
                "FROM ontology_action_runs ORDER BY executed_at, run_id"
            ).fetchall()
            overlay_rows = self._raw_exec(
                "SELECT object_type, object_id, patch_json, updated_at "
                "FROM ontology_overlay ORDER BY object_type, object_id"
            ).fetchall()

        target_sqlite_conn.execute("BEGIN IMMEDIATE")
        try:
            target_sqlite_conn.execute("UPDATE ontology_write_gate SET is_open = 1 WHERE id = 1")
            target_sqlite_conn.execute("DELETE FROM ontology_registry")
            target_sqlite_conn.execute("DELETE FROM ontology_objects")
            target_sqlite_conn.execute("DELETE FROM ontology_links")
            target_sqlite_conn.execute("DELETE FROM ontology_overlay")

            target_sqlite_conn.executemany(
                "INSERT INTO ontology_registry (kind, name, spec_json, updated_at) VALUES (?, ?, ?, ?)",
                [(r[0], r[1], r[2], r[3]) for r in reg_rows],
            )
            target_sqlite_conn.executemany(
                "INSERT INTO ontology_objects "
                "(object_type, object_id, title, properties_json, version, "
                "security_tags_json, content_hash, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(r[0], r[1], r[2], r[3], int(r[4]), r[5], r[6], r[7]) for r in obj_rows],
            )
            target_sqlite_conn.executemany(
                "INSERT INTO ontology_links "
                "(link_type, source_type, source_id, target_type, target_id) "
                "VALUES (?, ?, ?, ?, ?)",
                [(r[0], r[1], r[2], r[3], r[4]) for r in link_rows],
            )
            target_sqlite_conn.executemany(
                "INSERT OR IGNORE INTO ontology_action_runs "
                "(run_id, action_type, actor_id, actor_role, params_json, status, "
                "read_versions_json, object_diff_json, approved_by, reverted_by_run_id, "
                "executed_at, error_code, error_message) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[10], r[11], r[12]) for r in run_rows],
            )
            target_sqlite_conn.executemany(
                "INSERT INTO ontology_overlay (object_type, object_id, patch_json, updated_at) VALUES (?, ?, ?, ?)",
                [(r[0], r[1], r[2], r[3]) for r in overlay_rows],
            )
            target_sqlite_conn.execute("UPDATE ontology_write_gate SET is_open = 0 WHERE id = 1")
            target_sqlite_conn.execute("COMMIT")
        except BaseException:
            target_sqlite_conn.execute("ROLLBACK")
            raise

    @property
    def in_transaction(self) -> bool:
        tx_status = getattr(getattr(self._pg_conn, "info", None), "transaction_status", None)
        if tx_status is None:
            return False
        return int(tx_status) != 0

    def commit(self) -> None:
        with self._lock:
            if self.in_transaction:
                self._raw_exec("COMMIT")

    def rollback(self) -> None:
        with self._lock:
            if self.in_transaction:
                self._raw_exec("ROLLBACK")

    def executemany(
        self,
        sql: str,
        seq_of_params: Sequence[Sequence[Any]],
    ) -> PostgresCompatCursor:
        with self._lock:
            last = PostgresCompatCursor(rows=(), rowcount=0)
            for params in seq_of_params:
                last = self.execute(sql, params)
            return last

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._pg_conn.close()
                self._closed = True


class PostgresOntologyStore:
    """Production PostgreSQL 16 implementation of :class:`OntologyStore`.

    Uses native PostgreSQL 16 capabilities directly:
    - Native ``JSONB`` document columns (zero redundant ``json.loads`` on SPI reads);
    - Declarative ``PARTITION BY LIST (object_type)`` per concrete ``ObjectType``;
    - Declarative ``PARTITION BY RANGE (executed_at)`` monthly partitions on
      ``ontology_action_runs`` with cross-partition ``run_id`` uniqueness;
    - Per-partition B-tree expression indexes ``((properties_json ->> '<field>'))``
      enforcing the hard side-channel gate ``masked_fields ⊥ indexed_fields``;
    - Predicate pushdown in :meth:`load_all` hitting partition pruning + expression indexes.
    """

    def __init__(
        self,
        dsn: str,
        *,
        schema_name: str | None = None,
        auto_init_schema: bool = True,
        compat_connection: PostgresCompatConnection | None = None,
    ) -> None:
        if compat_connection is not None:
            self._compat = compat_connection
        else:
            self._compat = PostgresCompatConnection(
                dsn,
                schema_name=schema_name,
                auto_init_schema=auto_init_schema,
            )
        self.dsn = self._compat.dsn
        self.schema_name = self._compat.schema_name

    @property
    def connection(self) -> PostgresCompatConnection:
        return self._compat

    @property
    def is_open(self) -> bool:
        return not self._compat._closed

    def close(self) -> None:
        self._compat.close()

    def ensure_schema(self) -> None:
        self._compat.ensure_schema()

    def ensure_object_partition(self, object_type: str) -> str:
        """Idempotently provision a dedicated ``LIST`` partition for ``object_type``."""
        ot_name = str(object_type).strip()
        if not _SAFE_FIELD_IDENT_RE.fullmatch(ot_name):
            raise InvariantError(f"invalid object_type for partition: {object_type!r}", code="INVALID_OBJECT_TYPE")
        part_name = _pg_partition_name("ontology_objects__p", ot_name)
        with self._compat._lock:
            exists = self._compat._raw_exec(
                "SELECT 1 FROM pg_tables WHERE schemaname = current_schema() AND tablename = %s",
                (part_name,),
            ).fetchone()
            if exists is not None:
                return part_name
            in_default = self._compat._raw_exec(
                "SELECT EXISTS ("
                "  SELECT 1 FROM ontology_objects__p_default WHERE object_type = %s"
                ") AS has_rows",
                (ot_name,),
            ).fetchone()
            if in_default is not None and bool(in_default["has_rows"]):
                return "ontology_objects__p_default"
            lit = ot_name.replace("'", "''")
            self._compat._raw_exec(
                f'CREATE TABLE IF NOT EXISTS "{part_name}" '
                f"PARTITION OF ontology_objects FOR VALUES IN ('{lit}')"
            )
            return part_name

    def ensure_expression_index(
        self,
        spec: OntologySpec,
        object_type: str,
        field_name: str,
    ) -> str:
        """Create a PG16 B-tree JSONB expression index after enforcing ``masked ⊥ index``."""
        cls = spec.get_object_type(object_type)
        safe_field = validate_index_field_allowed(cls, field_name)
        part_name = self.ensure_object_partition(cls.__name__)
        idx_name = _pg_index_name(part_name, safe_field)
        with self._compat._lock:
            self._compat._raw_exec(
                f'CREATE INDEX IF NOT EXISTS "{idx_name}" '
                f'ON "{part_name}" ((properties_json ->> \'{safe_field}\'))'
            )
        return idx_name

    def ensure_action_run_month_partition(self, year: int, month: int) -> str:
        return self._compat.ensure_action_run_month_partition(year, month)

    def ensure_spec_storage(self, spec: OntologySpec) -> dict[str, Any]:
        """Provision PG16 LIST partitions, monthly action_runs partitions, and safe expression indexes."""
        plans = plan_spec_indexes(spec)
        partitions: dict[str, str] = {}
        indexes_by_type: dict[str, list[str]] = {}
        with self._compat._lock:
            self._compat._ensure_default_and_time_partitions()
            for ot_name, plan in plans.items():
                part_name = self.ensure_object_partition(ot_name)
                partitions[ot_name] = part_name
                created_idxs: list[str] = []
                for fname in plan.expression_fields:
                    idx_name = _pg_index_name(part_name, fname)
                    self._compat._raw_exec(
                        f'CREATE INDEX IF NOT EXISTS "{idx_name}" '
                        f'ON "{part_name}" ((properties_json ->> \'{fname}\'))'
                    )
                    created_idxs.append(idx_name)
                if plan.security_tag_gin:
                    gin_name = _pg_index_name(part_name, "security_tags_gin")
                    self._compat._raw_exec(
                        f'CREATE INDEX IF NOT EXISTS "{gin_name}" '
                        f'ON "{part_name}" USING GIN (security_tags_json)'
                    )
                    created_idxs.append(gin_name)
                indexes_by_type[ot_name] = created_idxs
        return {
            "backend": "postgresql16",
            "schema": self.schema_name,
            "partitions": partitions,
            "indexes": indexes_by_type,
        }

    def inspect_storage_topology(self) -> dict[str, Any]:
        """Inspect live PG16 partitions, JSONB column types, and expression indexes."""
        with self._compat._lock:
            col_rows = self._compat._raw_exec(
                "SELECT table_name, column_name, data_type "
                "FROM information_schema.columns "
                "WHERE table_schema = current_schema() "
                "  AND table_name IN ("
                "    'ontology_registry', 'ontology_objects', "
                "    'ontology_action_runs', 'ontology_overlay'"
                "  ) "
                "ORDER BY table_name, ordinal_position"
            ).fetchall()
            part_rows = self._compat._raw_exec(
                "SELECT p.relname AS parent_table, c.relname AS partition_name, "
                "       pg_get_expr(c.relpartbound, c.oid) AS bound_expr "
                "FROM pg_inherits i "
                "JOIN pg_class p ON p.oid = i.inhparent "
                "JOIN pg_class c ON c.oid = i.inhrelid "
                "JOIN pg_namespace n ON n.oid = p.relnamespace "
                "WHERE n.nspname = current_schema() "
                "ORDER BY p.relname, c.relname"
            ).fetchall()
            idx_rows = self._compat._raw_exec(
                "SELECT tablename, indexname, indexdef "
                "FROM pg_indexes "
                "WHERE schemaname = current_schema() "
                "ORDER BY tablename, indexname"
            ).fetchall()
            parent_kinds = self._compat._raw_exec(
                "SELECT c.relname, c.relkind "
                "FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = current_schema() "
                "  AND c.relname IN ('ontology_objects', 'ontology_action_runs') "
                "ORDER BY c.relname"
            ).fetchall()
        return {
            "parent_relkinds": {str(r["relname"]): str(r["relkind"]) for r in parent_kinds},
            "jsonb_columns": [
                f"{r['table_name']}.{r['column_name']}"
                for r in col_rows
                if str(r["data_type"]).lower() == "jsonb"
            ],
            "partitions": [
                {
                    "parent_table": str(r["parent_table"]),
                    "partition_name": str(r["partition_name"]),
                    "bound": str(r["bound_expr"]),
                }
                for r in part_rows
            ],
            "indexes": [
                {
                    "table": str(r["tablename"]),
                    "index": str(r["indexname"]),
                    "definition": str(r["indexdef"]),
                }
                for r in idx_rows
            ],
        }

    @contextmanager
    def write_gate(self) -> Iterator[PostgresCompatConnection]:
        with self._compat._lock:
            self._compat._raw_exec("BEGIN")
            try:
                self._compat._raw_exec("UPDATE ontology_write_gate SET is_open = 1 WHERE id = 1")
                yield self._compat
                self._compat._raw_exec("UPDATE ontology_write_gate SET is_open = 0 WHERE id = 1")
                self._compat._raw_exec("COMMIT")
            except BaseException:
                self._compat._raw_exec("ROLLBACK")
                raise

    def copy_to_sqlite(self, target_sqlite_conn: sqlite3.Connection) -> None:
        self._compat.copy_to_sqlite(target_sqlite_conn)

    def upsert_registry_rows(
        self,
        conn: Any,
        rows: Sequence[tuple[str, str, str, str]],
    ) -> None:
        with self._compat._lock:
            for kind, name, spec_json, updated_at in rows:
                self._compat._raw_exec(
                    "INSERT INTO ontology_registry (kind, name, spec_json, updated_at) "
                    "VALUES (%s, %s, %s::jsonb, %s) "
                    "ON CONFLICT (kind, name) DO UPDATE SET "
                    "spec_json = EXCLUDED.spec_json, updated_at = EXCLUDED.updated_at",
                    (kind, name, spec_json, updated_at),
                )

    @staticmethod
    def _row_to_loaded(row: PostgresCompatRow) -> LoadedObject:
        props = row["properties_json"]
        tags = row["security_tags_json"]
        return LoadedObject(
            object_type=str(row["object_type"]),
            object_id=str(row["object_id"]),
            data=dict(props) if isinstance(props, dict) else json.loads(props),
            version=int(row["version"]),
            title=row["title"],
            security_tags=list(tags) if isinstance(tags, list) else list(json.loads(tags)),
        )

    def load_object(self, object_type: str, object_id: str) -> LoadedObject | None:
        with self._compat._lock:
            row = self._compat._raw_exec(
                "SELECT object_type, object_id, title, properties_json, version, "
                "       security_tags_json "
                "FROM ontology_objects "
                "WHERE object_type = %s AND object_id = %s",
                (object_type, str(object_id)),
                stringify_jsonb=False,
            ).fetchone()
        return self._row_to_loaded(row) if row else None

    def load_all(
        self,
        object_type: str,
        *,
        where_eq: Mapping[str, Any] | None = None,
    ) -> list[LoadedObject]:
        clauses = ["object_type = %s"]
        params: list[Any] = [object_type]
        if where_eq:
            for field_name, val in where_eq.items():
                if not _SAFE_FIELD_IDENT_RE.fullmatch(str(field_name)):
                    continue
                if isinstance(val, str):
                    # Matches per-partition B-tree expression index ((properties_json ->> '<field>'))
                    clauses.append(f"(properties_json ->> '{field_name}') = %s")
                    params.append(val)
                elif isinstance(val, (bool, int, float)):
                    clauses.append("properties_json @> %s::jsonb")
                    params.append(_pg_dumps({field_name: val}))
        where_sql = " AND ".join(clauses)
        with self._compat._lock:
            rows = self._compat._raw_exec(
                f"SELECT object_type, object_id, title, properties_json, version, "
                f"       security_tags_json "
                f"FROM ontology_objects "
                f"WHERE {where_sql} "
                f"ORDER BY object_id",
                tuple(params),
                stringify_jsonb=False,
            ).fetchall()
        return [self._row_to_loaded(r) for r in rows]

    def get_object_version_and_hash(
        self,
        object_type: str,
        object_id: str,
    ) -> tuple[int, str] | None:
        with self._compat._lock:
            row = self._compat._raw_exec(
                "SELECT version, content_hash FROM ontology_objects "
                "WHERE object_type = %s AND object_id = %s",
                (object_type, str(object_id)),
            ).fetchone()
        if row is None:
            return None
        return int(row["version"]), str(row["content_hash"])

    def insert_object(
        self,
        conn: Any,
        *,
        object_type: str,
        object_id: str,
        title: str | None,
        properties: Mapping[str, Any],
        security_tags: Sequence[str],
        content_hash: str,
        updated_at: str,
    ) -> None:
        with self._compat._lock:
            self._compat._raw_exec(
                "INSERT INTO ontology_objects ("
                "  object_type, object_id, title, properties_json, version, "
                "  security_tags_json, content_hash, updated_at"
                ") VALUES (%s, %s, %s, %s::jsonb, 1, %s::jsonb, %s, %s)",
                (
                    object_type,
                    object_id,
                    title,
                    _pg_dumps(dict(properties)),
                    _pg_dumps(list(security_tags)),
                    content_hash,
                    updated_at,
                ),
            )

    def update_object_occ(
        self,
        conn: Any,
        *,
        object_type: str,
        object_id: str,
        expected_version: int,
        title: str | None,
        properties: Mapping[str, Any],
        security_tags: Sequence[str],
        content_hash: str,
        updated_at: str,
    ) -> int:
        with self._compat._lock:
            cur = self._compat._raw_exec(
                "UPDATE ontology_objects "
                "SET title = %s, properties_json = %s::jsonb, version = version + 1, "
                "    security_tags_json = %s::jsonb, content_hash = %s, updated_at = %s "
                "WHERE object_type = %s AND object_id = %s AND version = %s",
                (
                    title,
                    _pg_dumps(dict(properties)),
                    _pg_dumps(list(security_tags)),
                    content_hash,
                    updated_at,
                    object_type,
                    object_id,
                    int(expected_version),
                ),
            )
            return int(cur.rowcount)

    def load_link_targets(
        self,
        link_type: str,
        source_type: str,
        source_id: str,
        target_type: str,
    ) -> list[str]:
        with self._compat._lock:
            rows = self._compat._raw_exec(
                "SELECT target_id FROM ontology_links "
                "WHERE link_type = %s AND source_type = %s AND source_id = %s "
                "  AND target_type = %s "
                "ORDER BY target_id",
                (link_type, source_type, str(source_id), target_type),
            ).fetchall()
        return [str(r["target_id"]) for r in rows]

    def load_link_sources(
        self,
        link_type: str,
        target_type: str,
        target_id: str,
    ) -> list[tuple[str, str]]:
        with self._compat._lock:
            rows = self._compat._raw_exec(
                "SELECT source_type, source_id FROM ontology_links "
                "WHERE link_type = %s AND target_type = %s AND target_id = %s "
                "ORDER BY source_type, source_id",
                (link_type, target_type, str(target_id)),
            ).fetchall()
        return [(str(r["source_type"]), str(r["source_id"])) for r in rows]

    def link_exists(
        self,
        link_type: str,
        source_type: str,
        source_id: str,
        target_type: str,
        target_id: str,
    ) -> bool:
        with self._compat._lock:
            row = self._compat._raw_exec(
                "SELECT 1 FROM ontology_links "
                "WHERE link_type = %s AND source_type = %s AND source_id = %s "
                "  AND target_type = %s AND target_id = %s",
                (link_type, source_type, str(source_id), target_type, str(target_id)),
            ).fetchone()
        return row is not None

    def put_link(
        self,
        conn: Any,
        link_type: str,
        source_type: str,
        source_id: str,
        target_type: str,
        target_id: str,
    ) -> None:
        with self._compat._lock:
            self._compat._raw_exec(
                "INSERT INTO ontology_links "
                "(link_type, source_type, source_id, target_type, target_id) "
                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                (link_type, source_type, str(source_id), target_type, str(target_id)),
            )

    def delete_link(
        self,
        conn: Any,
        link_type: str,
        source_type: str,
        source_id: str,
        target_type: str,
        target_id: str,
    ) -> None:
        with self._compat._lock:
            self._compat._raw_exec(
                "DELETE FROM ontology_links "
                "WHERE link_type = %s AND source_type = %s AND source_id = %s "
                "  AND target_type = %s AND target_id = %s",
                (link_type, source_type, str(source_id), target_type, str(target_id)),
            )

    def replace_object_property_links(
        self,
        conn: Any,
        link_type: str,
        source_type: str,
        source_id: str,
        target_type: str,
        target_ids: Sequence[str],
    ) -> None:
        with self._compat._lock:
            self._compat._raw_exec(
                "DELETE FROM ontology_links "
                "WHERE link_type = %s AND source_type = %s AND source_id = %s",
                (link_type, source_type, str(source_id)),
            )
            for target_id in target_ids:
                self.put_link(
                    conn, link_type, source_type, str(source_id), target_type, str(target_id)
                )

    @staticmethod
    def _row_to_run(row: PostgresCompatRow) -> dict[str, Any]:
        params = row["params_json"]
        rvers = row["read_versions_json"]
        diff = row["object_diff_json"]
        return {
            "run_id": row["run_id"],
            "action_type": row["action_type"],
            "actor_id": row["actor_id"],
            "actor_role": row["actor_role"],
            "params": params if isinstance(params, dict) else json.loads(params),
            "status": row["status"],
            "read_versions": rvers if isinstance(rvers, dict) else json.loads(rvers),
            "object_diff": diff if isinstance(diff, dict) else json.loads(diff),
            "approved_by": row["approved_by"],
            "reverted_by_run_id": row["reverted_by_run_id"],
            "executed_at": row["executed_at"],
            "error_code": row["error_code"],
            "error_message": row["error_message"],
        }

    def get_action_run(self, run_id: str) -> dict[str, Any] | None:
        with self._compat._lock:
            row = self._compat._raw_exec(
                "SELECT * FROM ontology_action_runs WHERE run_id = %s",
                (run_id,),
                stringify_jsonb=False,
            ).fetchone()
        return self._row_to_run(row) if row else None

    def list_action_runs(self, status: str | None = None) -> list[dict[str, Any]]:
        with self._compat._lock:
            if status is None:
                rows = self._compat._raw_exec(
                    "SELECT * FROM ontology_action_runs ORDER BY executed_at, run_id",
                    stringify_jsonb=False,
                ).fetchall()
            else:
                rows = self._compat._raw_exec(
                    "SELECT * FROM ontology_action_runs WHERE status = %s "
                    "ORDER BY executed_at, run_id",
                    (status,),
                    stringify_jsonb=False,
                ).fetchall()
        return [self._row_to_run(r) for r in rows]

    def count_objects(self, object_type: str | None = None) -> int:
        with self._compat._lock:
            if object_type is None:
                row = self._compat._raw_exec(
                    "SELECT COUNT(*) AS n FROM ontology_objects"
                ).fetchone()
            else:
                row = self._compat._raw_exec(
                    "SELECT COUNT(*) AS n FROM ontology_objects WHERE object_type = %s",
                    (object_type,),
                ).fetchone()
        return int(row["n"])

    def list_objects(self, object_type: str | None = None) -> list[dict[str, Any]]:
        with self._compat._lock:
            if object_type is None:
                rows = self._compat._raw_exec(
                    "SELECT * FROM ontology_objects ORDER BY object_type, object_id",
                    stringify_jsonb=False,
                ).fetchall()
            else:
                rows = self._compat._raw_exec(
                    "SELECT * FROM ontology_objects WHERE object_type = %s "
                    "ORDER BY object_id",
                    (object_type,),
                    stringify_jsonb=False,
                ).fetchall()
        return [
            {
                "object_type": r["object_type"],
                "object_id": r["object_id"],
                "title": r["title"],
                "properties": dict(r["properties_json"]) if isinstance(r["properties_json"], dict) else json.loads(r["properties_json"]),
                "version": int(r["version"]),
                "security_tags": list(r["security_tags_json"]) if isinstance(r["security_tags_json"], list) else json.loads(r["security_tags_json"]),
                "content_hash": r["content_hash"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def list_object_versions(self) -> dict[str, int]:
        with self._compat._lock:
            rows = self._compat._raw_exec(
                "SELECT object_type, object_id, version FROM ontology_objects"
            ).fetchall()
        return {
            f"{r['object_type']}:{r['object_id']}": int(r["version"])
            for r in rows
        }

    def scalar_count(self, table: str) -> int:
        if table not in CORE_SCHEMA_TABLES:
            raise ValueError(f"unsupported table for scalar_count: {table!r}")
        with self._compat._lock:
            row = self._compat._raw_exec(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
        return int(row["n"])


class PostgresOntologyRuntime(OntologyRuntime):
    """PostgreSQL 16-backed ``OntologyRuntime`` with strict ``run_id`` parameter-conflict guards."""

    def submit_action(
        self,
        run_id: str,
        action_name: str,
        params: Any,
        actor: Actor,
        *,
        auto_trigger: bool = False,
    ) -> dict[str, Any]:
        action = self.spec.get_action(action_name)
        norm_params = self._build_params(action.params, params).model_dump(mode="json")
        existing = self.get_action_run(run_id)
        if existing is not None:
            if existing["action_type"] == action.name and existing["params"] == norm_params:
                return existing
            raise ConcurrencyConflictError(
                f"idempotency key {run_id!r} already committed for action "
                f"{existing['action_type']!r} with different parameters"
            )
        return super().submit_action(
            run_id,
            action_name,
            params,
            actor,
            auto_trigger=auto_trigger,
        )


def open_postgres_runtime(
    spec: OntologySpec,
    dsn: str,
    *,
    schema_name: str | None = None,
    world_mode: WorldMode | None = None,
    source_bridge: SourceBridge | None = None,
) -> PostgresOntologyRuntime:
    """Create a ``PostgresOntologyRuntime`` backed by a PostgreSQL 16 :class:`PostgresOntologyStore`."""
    store = PostgresOntologyStore(dsn, schema_name=schema_name, auto_init_schema=True)
    return PostgresOntologyRuntime(
        spec,
        db_path=dsn,
        world_mode=world_mode,
        source_bridge=source_bridge,
        store=store,
    )
