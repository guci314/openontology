"""Storage Provider Interface (SPI) and default SQLite backend for Pure Runtime.

Extracts persistence mechanics out of :mod:`open_ontology.runtime` into a thin,
domain-agnostic :class:`OntologyStore` contract so ``OntologyRuntime`` can run
transparently over either embedded SQLite (:class:`SQLiteOntologyStore`) or
production PostgreSQL 16 (``open_ontology.postgres_backend.PostgresOntologyStore``).

Also provides deterministic index-planning helpers that enforce the hard
side-channel security invariant ``masked_fields ⊥ indexed_fields``: no column
declared in ``ObjectType.__masked_fields__`` may ever be indexed or pushed down
into backend predicates, and types with masked fields never receive a
full-document JSONB GIN index.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sqlite3
import threading
from typing import Any, Iterator, Mapping, Protocol, Sequence, runtime_checkable

from .sandbox import LoadedObject
from .spec import InvariantError, ObjectType, OntologySpec

__all__ = [
    "SCHEMA_PATH",
    "CORE_SCHEMA_TABLES",
    "MASKED_FIELD_INDEX_FORBIDDEN",
    "ObjectIndexPlan",
    "OntologyStore",
    "SQLiteOntologyStore",
    "plan_spec_indexes",
    "safe_pushdown_filters",
    "validate_index_field_allowed",
]

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

CORE_SCHEMA_TABLES: frozenset[str] = frozenset(
    {
        "ontology_write_gate",
        "ontology_registry",
        "ontology_objects",
        "ontology_links",
        "ontology_action_runs",
        "ontology_overlay",
    }
)

MASKED_FIELD_INDEX_FORBIDDEN = "MASKED_FIELD_INDEX_FORBIDDEN"

_SAFE_FIELD_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _decode_json(raw: Any, default: Any) -> Any:
    if raw is None or raw == "":
        return default
    if isinstance(raw, (dict, list)):
        return raw
    return json.loads(raw)


# ---------------------------------------------------------------------------
# Side-channel-safe expression index planner (masked_fields ⊥ indexed_fields)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ObjectIndexPlan:
    """Deterministic storage index plan for one concrete ``ObjectType``."""

    object_type: str
    expression_fields: tuple[str, ...]
    security_tag_gin: bool
    allow_properties_gin: bool
    excluded_masked_fields: tuple[str, ...]


def validate_index_field_allowed(
    cls: type[ObjectType],
    field_name: str,
    *,
    masked_fields: Mapping[str, Any] | None = None,
) -> str:
    """Validate that ``field_name`` is a real, non-masked, SQL-safe field on ``cls``."""
    fname = str(field_name).strip()
    if not _SAFE_FIELD_IDENT_RE.fullmatch(fname) or fname not in cls.model_fields:
        raise InvariantError(
            f"{cls.__name__}.{field_name!r} is not a valid indexable field",
            code="UNKNOWN_INDEXED_FIELD",
        )
    masked = masked_fields if masked_fields is not None else (getattr(cls, "__masked_fields__", {}) or {})
    if fname in masked:
        raise InvariantError(
            f"{cls.__name__}.{fname!r} is masked and cannot be indexed "
            "(masked_fields ⊥ indexed_fields side-channel gate)",
            code=MASKED_FIELD_INDEX_FORBIDDEN,
        )
    return fname


def safe_pushdown_filters(
    model_cls: type[ObjectType],
    filters: Mapping[str, Any] | None,
    *,
    masked_fields: Mapping[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Extract SQL-pushable equality predicates while enforcing ``masked_fields ⊥ pushdown``."""
    if not isinstance(filters, Mapping) or not filters:
        return None
    masked = masked_fields if masked_fields is not None else (getattr(model_cls, "__masked_fields__", {}) or {})
    pushdown = {
        k: v
        for k, v in filters.items()
        if k in model_cls.model_fields
        and k not in masked
        and _SAFE_FIELD_IDENT_RE.fullmatch(str(k))
        and isinstance(v, (str, int, float, bool))
    }
    return pushdown or None


def plan_spec_indexes(spec: OntologySpec) -> dict[str, ObjectIndexPlan]:
    """Compute side-channel-safe expression index plans for every concrete ``ObjectType``.

    Candidate fields include:
    1. Explicit ``__indexed_fields__`` (hard-fails with ``MASKED_FIELD_INDEX_FORBIDDEN``
       if any declared field overlaps ``__masked_fields__``).
    2. Automatic non-masked candidates: ``__status_field__``, single-value
       ``ObjectProperty`` FK fields, and ``__security_tag_fields__``.

    Any field present in ``__masked_fields__`` is strictly excluded from auto-indexing
    and disables full-document JSONB GIN indexing (``allow_properties_gin=False``).
    """
    plans: dict[str, ObjectIndexPlan] = {}
    for ot_name, cls in sorted(spec.object_types.items()):
        tdef = spec.get_object_type_def(ot_name)
        masked = set(tdef.masked_fields.keys())
        pk_name = tdef.primary_key
        chosen: list[str] = []

        # 1. Explicit __indexed_fields__ — fail closed if any overlaps masked_fields
        for fname in tdef.indexed_fields:
            safe = validate_index_field_allowed(cls, fname, masked_fields=tdef.masked_fields)
            if safe != pk_name and safe not in chosen:
                chosen.append(safe)

        # 2. Automatic high-selectivity non-masked candidates (status, FK, RLS tag fields)
        auto_candidates: list[str] = []
        status_field = tdef.status_field
        if status_field and isinstance(status_field, str):
            auto_candidates.append(status_field)
        for fname, prop in tdef.object_properties.items():
            if prop.cardinality in ("many-to-one", "one-to-one"):
                auto_candidates.append(fname)
        for fname in tdef.security_tag_fields:
            auto_candidates.append(str(fname))

        excluded_masked: list[str] = []
        for fname in auto_candidates:
            if fname == pk_name or fname not in cls.model_fields:
                continue
            if not _SAFE_FIELD_IDENT_RE.fullmatch(fname):
                continue
            if fname in masked:
                if fname not in excluded_masked:
                    excluded_masked.append(fname)
                continue
            if fname not in chosen:
                chosen.append(fname)

        for mfield in sorted(masked):
            if mfield not in excluded_masked:
                excluded_masked.append(mfield)

        sec_tags = tuple(tdef.security_tag_fields)
        plans[ot_name] = ObjectIndexPlan(
            object_type=ot_name,
            expression_fields=tuple(chosen),
            security_tag_gin=bool(sec_tags),
            allow_properties_gin=(len(masked) == 0),
            excluded_masked_fields=tuple(excluded_masked),
        )
    return plans


# ---------------------------------------------------------------------------
# OntologyStore SPI Protocol
# ---------------------------------------------------------------------------
@runtime_checkable
class OntologyStore(Protocol):
    """Thin Storage Provider Interface for ``OntologyRuntime``."""

    @property
    def connection(self) -> Any: ...

    @property
    def is_open(self) -> bool: ...

    def close(self) -> None: ...

    def ensure_schema(self) -> None: ...

    def ensure_spec_storage(self, spec: OntologySpec) -> dict[str, Any]: ...

    @contextmanager
    def write_gate(self) -> Iterator[Any]: ...

    def copy_to_sqlite(self, target_sqlite_conn: sqlite3.Connection) -> None: ...

    def upsert_registry_rows(
        self,
        conn: Any,
        rows: Sequence[tuple[str, str, str, str]],
    ) -> None: ...

    def load_object(self, object_type: str, object_id: str) -> LoadedObject | None: ...

    def load_all(
        self,
        object_type: str,
        *,
        where_eq: Mapping[str, Any] | None = None,
    ) -> list[LoadedObject]: ...

    def get_object_version_and_hash(
        self,
        object_type: str,
        object_id: str,
    ) -> tuple[int, str] | None: ...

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
    ) -> None: ...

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
    ) -> int: ...

    def load_link_targets(
        self,
        link_type: str,
        source_type: str,
        source_id: str,
        target_type: str,
    ) -> list[str]: ...

    def load_link_sources(
        self,
        link_type: str,
        target_type: str,
        target_id: str,
    ) -> list[tuple[str, str]]: ...

    def link_exists(
        self,
        link_type: str,
        source_type: str,
        source_id: str,
        target_type: str,
        target_id: str,
    ) -> bool: ...

    def put_link(
        self,
        conn: Any,
        link_type: str,
        source_type: str,
        source_id: str,
        target_type: str,
        target_id: str,
    ) -> None: ...

    def delete_link(
        self,
        conn: Any,
        link_type: str,
        source_type: str,
        source_id: str,
        target_type: str,
        target_id: str,
    ) -> None: ...

    def replace_object_property_links(
        self,
        conn: Any,
        link_type: str,
        source_type: str,
        source_id: str,
        target_type: str,
        target_ids: Sequence[str],
    ) -> None: ...

    def get_action_run(self, run_id: str) -> dict[str, Any] | None: ...

    def list_action_runs(self, status: str | None = None) -> list[dict[str, Any]]: ...

    def count_objects(self, object_type: str | None = None) -> int: ...

    def list_objects(self, object_type: str | None = None) -> list[dict[str, Any]]: ...

    def list_object_versions(self) -> dict[str, int]: ...

    def scalar_count(self, table: str) -> int: ...


# ---------------------------------------------------------------------------
# Default Pure-Runtime SQLite Implementation
# ---------------------------------------------------------------------------
class SQLiteOntologyStore:
    """Embedded SQLite implementation of :class:`OntologyStore` (also wraps compat conns)."""

    def __init__(
        self,
        db_path: str | Path = ":memory:",
        *,
        connection: Any | None = None,
    ) -> None:
        self.db_path = str(db_path)
        self._conn_lock = threading.RLock()
        if connection is not None:
            self._conn = connection
        else:
            self._conn = sqlite3.connect(
                self.db_path,
                isolation_level=None,
                check_same_thread=False,
            )
            self._conn.row_factory = sqlite3.Row
        self._closed = False
        self.ensure_schema()

    @property
    def connection(self) -> Any:
        return self._conn

    @property
    def is_open(self) -> bool:
        return not self._closed

    def close(self) -> None:
        with self._conn_lock:
            if not self._closed:
                self._conn.close()
                self._closed = True

    def ensure_schema(self) -> None:
        with self._conn_lock:
            if not getattr(self._conn, "is_initialized", False):
                rows = self._conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
                if not CORE_SCHEMA_TABLES <= {str(row[0]) for row in rows}:
                    self._conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))

    def ensure_spec_storage(self, spec: OntologySpec) -> dict[str, Any]:
        plans = plan_spec_indexes(spec)
        return {
            "backend": "sqlite",
            "object_types": sorted(plans.keys()),
            "index_plans": {
                k: {
                    "expression_fields": list(p.expression_fields),
                    "allow_properties_gin": p.allow_properties_gin,
                    "excluded_masked_fields": list(p.excluded_masked_fields),
                }
                for k, p in plans.items()
            },
        }

    @contextmanager
    def write_gate(self) -> Iterator[Any]:
        with self._conn_lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute("UPDATE ontology_write_gate SET is_open = 1 WHERE id = 1")
                yield self._conn
                self._conn.execute("UPDATE ontology_write_gate SET is_open = 0 WHERE id = 1")
                self._conn.execute("COMMIT")
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise

    def copy_to_sqlite(self, target_sqlite_conn: sqlite3.Connection) -> None:
        with self._conn_lock:
            copy_fn = getattr(self._conn, "copy_to_sqlite", None)
            if callable(copy_fn):
                copy_fn(target_sqlite_conn)
            else:
                self._conn.backup(target_sqlite_conn)

    def upsert_registry_rows(
        self,
        conn: Any,
        rows: Sequence[tuple[str, str, str, str]],
    ) -> None:
        with self._conn_lock:
            for kind, name, spec_json, updated_at in rows:
                conn.execute(
                    """
                    INSERT INTO ontology_registry (kind, name, spec_json, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(kind, name) DO UPDATE SET
                        spec_json = excluded.spec_json,
                        updated_at = excluded.updated_at
                    """,
                    (kind, name, spec_json, updated_at),
                )

    @staticmethod
    def _row_to_loaded(row: Any) -> LoadedObject:
        return LoadedObject(
            object_type=str(row["object_type"]),
            object_id=str(row["object_id"]),
            data=dict(_decode_json(row["properties_json"], {})),
            version=int(row["version"]),
            title=row["title"],
            security_tags=list(_decode_json(row["security_tags_json"], [])),
        )

    def load_object(self, object_type: str, object_id: str) -> LoadedObject | None:
        with self._conn_lock:
            row = self._conn.execute(
                """
                SELECT object_type, object_id, title, properties_json, version,
                       security_tags_json
                FROM ontology_objects
                WHERE object_type = ? AND object_id = ?
                """,
                (object_type, str(object_id)),
            ).fetchone()
        return self._row_to_loaded(row) if row else None

    def load_all(
        self,
        object_type: str,
        *,
        where_eq: Mapping[str, Any] | None = None,
    ) -> list[LoadedObject]:
        clauses = ["object_type = ?"]
        params: list[Any] = [object_type]
        if where_eq and isinstance(self._conn, sqlite3.Connection):
            for field_name, val in where_eq.items():
                if (
                    isinstance(val, str)
                    and _SAFE_FIELD_IDENT_RE.fullmatch(str(field_name))
                ):
                    clauses.append(f"json_extract(properties_json, '$.{field_name}') = ?")
                    params.append(val)
        where_sql = " AND ".join(clauses)
        with self._conn_lock:
            rows = self._conn.execute(
                f"""
                SELECT object_type, object_id, title, properties_json, version,
                       security_tags_json
                FROM ontology_objects
                WHERE {where_sql}
                ORDER BY object_id
                """,
                tuple(params),
            ).fetchall()
        return [self._row_to_loaded(row) for row in rows]

    def get_object_version_and_hash(
        self,
        object_type: str,
        object_id: str,
    ) -> tuple[int, str] | None:
        with self._conn_lock:
            row = self._conn.execute(
                """
                SELECT version, content_hash FROM ontology_objects
                WHERE object_type = ? AND object_id = ?
                """,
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
        with self._conn_lock:
            conn.execute(
                """
                INSERT INTO ontology_objects (
                    object_type, object_id, title, properties_json, version,
                    security_tags_json, content_hash, updated_at
                ) VALUES (?, ?, ?, ?, 1, ?, ?, ?)
                """,
                (
                    object_type,
                    object_id,
                    title,
                    _dumps(dict(properties)),
                    _dumps(list(security_tags)),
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
        with self._conn_lock:
            cursor = conn.execute(
                """
                UPDATE ontology_objects
                SET title = ?, properties_json = ?, version = version + 1,
                    security_tags_json = ?, content_hash = ?, updated_at = ?
                WHERE object_type = ? AND object_id = ? AND version = ?
                """,
                (
                    title,
                    _dumps(dict(properties)),
                    _dumps(list(security_tags)),
                    content_hash,
                    updated_at,
                    object_type,
                    object_id,
                    int(expected_version),
                ),
            )
            return int(cursor.rowcount)

    def load_link_targets(
        self,
        link_type: str,
        source_type: str,
        source_id: str,
        target_type: str,
    ) -> list[str]:
        with self._conn_lock:
            rows = self._conn.execute(
                """
                SELECT target_id FROM ontology_links
                WHERE link_type = ? AND source_type = ? AND source_id = ?
                  AND target_type = ?
                ORDER BY target_id
                """,
                (link_type, source_type, str(source_id), target_type),
            ).fetchall()
        return [str(row["target_id"]) for row in rows]

    def load_link_sources(
        self,
        link_type: str,
        target_type: str,
        target_id: str,
    ) -> list[tuple[str, str]]:
        with self._conn_lock:
            rows = self._conn.execute(
                """
                SELECT source_type, source_id FROM ontology_links
                WHERE link_type = ? AND target_type = ? AND target_id = ?
                ORDER BY source_type, source_id
                """,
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
        with self._conn_lock:
            row = self._conn.execute(
                """
                SELECT 1 FROM ontology_links
                WHERE link_type = ? AND source_type = ? AND source_id = ?
                  AND target_type = ? AND target_id = ?
                """,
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
        with self._conn_lock:
            conn.execute(
                """
                INSERT OR IGNORE INTO ontology_links (
                    link_type, source_type, source_id, target_type, target_id
                ) VALUES (?, ?, ?, ?, ?)
                """,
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
        with self._conn_lock:
            conn.execute(
                """
                DELETE FROM ontology_links
                WHERE link_type = ? AND source_type = ? AND source_id = ?
                  AND target_type = ? AND target_id = ?
                """,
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
        with self._conn_lock:
            conn.execute(
                "DELETE FROM ontology_links WHERE link_type = ? AND source_type = ? AND source_id = ?",
                (link_type, source_type, str(source_id)),
            )
            for target_id in target_ids:
                self.put_link(conn, link_type, source_type, str(source_id), target_type, str(target_id))

    @staticmethod
    def _row_to_run(row: Any) -> dict[str, Any]:
        return {
            "run_id": row["run_id"],
            "action_type": row["action_type"],
            "actor_id": row["actor_id"],
            "actor_role": row["actor_role"],
            "params": _decode_json(row["params_json"], {}),
            "status": row["status"],
            "read_versions": _decode_json(row["read_versions_json"], {}),
            "object_diff": _decode_json(row["object_diff_json"], {}),
            "approved_by": row["approved_by"],
            "reverted_by_run_id": row["reverted_by_run_id"],
            "executed_at": row["executed_at"],
            "error_code": row["error_code"],
            "error_message": row["error_message"],
        }

    def get_action_run(self, run_id: str) -> dict[str, Any] | None:
        with self._conn_lock:
            row = self._conn.execute(
                "SELECT * FROM ontology_action_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
        return self._row_to_run(row) if row else None

    def list_action_runs(self, status: str | None = None) -> list[dict[str, Any]]:
        with self._conn_lock:
            if status is None:
                rows = self._conn.execute(
                    "SELECT * FROM ontology_action_runs ORDER BY executed_at, run_id"
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM ontology_action_runs WHERE status = ? "
                    "ORDER BY executed_at, run_id",
                    (status,),
                ).fetchall()
        return [self._row_to_run(row) for row in rows]

    def count_objects(self, object_type: str | None = None) -> int:
        with self._conn_lock:
            if object_type is None:
                row = self._conn.execute("SELECT COUNT(*) AS n FROM ontology_objects").fetchone()
            else:
                row = self._conn.execute(
                    "SELECT COUNT(*) AS n FROM ontology_objects WHERE object_type = ?",
                    (object_type,),
                ).fetchone()
        return int(row["n"])

    def list_objects(self, object_type: str | None = None) -> list[dict[str, Any]]:
        with self._conn_lock:
            if object_type is None:
                rows = self._conn.execute(
                    "SELECT * FROM ontology_objects ORDER BY object_type, object_id"
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM ontology_objects WHERE object_type = ? "
                    "ORDER BY object_id",
                    (object_type,),
                ).fetchall()
        return [
            {
                "object_type": row["object_type"],
                "object_id": row["object_id"],
                "title": row["title"],
                "properties": _decode_json(row["properties_json"], {}),
                "version": int(row["version"]),
                "security_tags": _decode_json(row["security_tags_json"], []),
                "content_hash": row["content_hash"],
                "updated_at": row["updated_at"],
            }
            for row in rows
        ]

    def list_object_versions(self) -> dict[str, int]:
        with self._conn_lock:
            rows = self._conn.execute(
                "SELECT object_type, object_id, version FROM ontology_objects"
            ).fetchall()
        return {
            f"{row['object_type']}:{row['object_id']}": int(row["version"])
            for row in rows
        }

    def scalar_count(self, table: str) -> int:
        if table not in CORE_SCHEMA_TABLES:
            raise ValueError(f"unsupported table for scalar_count: {table!r}")
        with self._conn_lock:
            row = self._conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
        return int(row["n"])
