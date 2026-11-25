"""Pure M2 External Adapter Physical Write-Footprint & Red-Team Prosecutor Engine.

Eliminates blind spots of single-table projection ``observe()`` self-verification by
combining:
1. ``PhysicalFootprintProbe`` (ΔS_ext): Introspects real external databases
   (``sqlite3`` schema + foreign-key topology or full-table row snapshots) to
   detect zero writes, truncated multi-step partial writes, and undeclared
   collateral mutations.
2. Pure AST Static Analyzer: Parses candidate Python driver source strictly with
   ``ast.parse`` (zero ``exec``/``eval``) to inspect SQL table/column touches,
   scaling divisors/multipliers, staging/draft/soft-delete literals, and unsafe
   dynamic calls.
3. Single-Prosecutor Red-Team Adjudicator (strict one-defect veto, zero majority
   voting): Hunts ``TRUNCATED_MULTISTEP``, ``UNDECLARED_COLLATERAL_WRITE``,
   ``WRONG_CONCEPT_BINDING``, ``UNIT_OR_SIGN_DRIFT``, and ``GRAY_ZONE_AMBIGUITY``.
   When a genuine semantic gray zone cannot be resolved safely by inference, it
   automatically opens a disambiguation ``WorkItem`` in the internal governance
   role's ``RoleInbox``.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import sqlite3
from typing import Any, Literal, Mapping, Sequence

from pydantic import BaseModel, ConfigDict, Field

from .inbox import RoleInbox, allowed_work_item_inbox_ops, infer_work_item_descriptor
from .spec import Actor, OntologySpec

__all__ = [
    "ExternalColumnSchema",
    "ExternalForeignKey",
    "ExternalTableSchema",
    "PhysicalTableDelta",
    "PhysicalFootprintReport",
    "ProsecutorFinding",
    "ProsecutorAuditRequest",
    "ProsecutorAuditReport",
    "PhysicalFootprintProbe",
    "AdapterProsecutorAgent",
    "analyze_driver_source_ast",
    "list_prosecutor_presets",
    "run_prosecutor_audit",
    "run_prosecutor_cli",
]

_SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)

_SQL_WRITE_TABLE_RE = re.compile(
    r"\b(?:INSERT\s+(?:OR\s+\w+\s+)?INTO|UPDATE|DELETE\s+FROM|REPLACE\s+INTO)\s+`?\"?([A-Za-z_][A-Za-z0-9_]*)`?\"?",
    re.IGNORECASE,
)
_SQL_READ_TABLE_RE = re.compile(
    r"\b(?:FROM|JOIN)\s+`?\"?([A-Za-z_][A-Za-z0-9_]*)`?\"?",
    re.IGNORECASE,
)
_SQL_SET_COL_RE = re.compile(
    r"\bSET\s+([A-Za-z0-9_,\s=`'\"().+\-*/:?]+?)(?:\bWHERE\b|$)",
    re.IGNORECASE | re.DOTALL,
)
_SQL_IDENT_RE = re.compile(r"\b([a-z_][a-z0-9_]{1,})\b")

_STAGING_TABLE_KEYWORDS: tuple[str, ...] = (
    "draft",
    "staging",
    "sandbox",
    "temp_",
    "tmp_",
    "quote_only",
    "preview_",
    "scratch",
)
_DUAL_HOLD_PATTERNS: tuple[str, ...] = (
    "hold_flag",
    "freeze_flag",
    "block_flag",
    "lock_flag",
)
_DUAL_AMOUNT_PAIRS: tuple[tuple[str, str], ...] = (
    ("gross_amount", "net_amount"),
    ("amount_tax_incl", "amount_tax_excl"),
    ("gross_total", "net_total"),
)
_DYNAMIC_EXEC_NAMES = frozenset({"eval", "exec", "compile", "__import__"})
_DYNAMIC_EXEC_ATTRS = frozenset({"import_module", "system", "popen", "run"})


class ExternalColumnSchema(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    col_type: str = "TEXT"
    nullable: bool = True
    is_pk: bool = False


class ExternalForeignKey(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    from_table: str
    from_column: str
    to_table: str
    to_column: str


class ExternalTableSchema(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    columns: list[ExternalColumnSchema] = Field(default_factory=list)
    foreign_keys: list[ExternalForeignKey] = Field(default_factory=list)
    description: str = ""


class PhysicalTableDelta(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    table: str
    inserted: int = 0
    updated: int = 0
    deleted: int = 0
    changed_columns: list[str] = Field(default_factory=list)
    sample_deltas: list[dict[str, Any]] = Field(default_factory=list)


class PhysicalFootprintReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    all_external_tables: list[str] = Field(default_factory=list)
    external_schema: list[ExternalTableSchema] = Field(default_factory=list)
    foreign_key_graph: dict[str, list[str]] = Field(default_factory=dict)
    touched_tables: list[PhysicalTableDelta] = Field(default_factory=list)
    untouched_related_tables: list[str] = Field(default_factory=list)
    undeclared_collateral_tables: list[str] = Field(default_factory=list)
    physical_alerts: list[str] = Field(default_factory=list)
    popper_observe_status: str = "NOT_RUN"
    popper_observe_detail: str = ""


class ProsecutorFinding(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    finding_id: str
    category: Literal[
        "TRUNCATED_MULTISTEP",
        "WRONG_CONCEPT_BINDING",
        "UNIT_OR_SIGN_DRIFT",
        "UNDECLARED_COLLATERAL_WRITE",
        "GRAY_ZONE_AMBIGUITY",
    ]
    severity: Literal["HARD_DEFECT", "GRAY_ZONE"]
    title_zh: str
    detail_zh: str
    counterexample: str | None = None
    candidate_fields: list[str] = Field(default_factory=list)


class ProsecutorAuditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["preset", "custom"] = "preset"
    preset_id: str | None = "truncated_multistep_trap"
    driver_source: str = ""
    external_schema: list[dict[str, Any]] = Field(default_factory=list)
    before_snapshot: dict[str, list[dict[str, Any]]] | None = None
    after_snapshot: dict[str, list[dict[str, Any]]] | None = None
    target_object_type: str = ""
    target_action: str = ""
    mapped_tables: list[str] = Field(default_factory=list)
    auto_open_work_item: bool = True
    judge_with_llm: bool = True


class ProsecutorAuditReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    ok: bool = True
    mode: Literal["preset", "custom"]
    preset_id: str | None = None
    title_zh: str
    verdict: Literal["HARD_FALSIFIED", "GRAY_ZONE_ESCALATED", "PROSECUTOR_CLEARED"]
    vetoed_by_hard_evidence: bool = False
    prosecutor_mode: Literal["llm_prosecutor", "deterministic_rules"]
    prosecutor_model: str | None = None
    summary_zh: str
    ast_analysis: dict[str, Any] = Field(default_factory=dict)
    footprint_report: PhysicalFootprintReport
    findings: list[ProsecutorFinding] = Field(default_factory=list)
    spawned_work_item_id: str | None = None
    spawned_work_item_role: str | None = None
    ontology_contract_summary: dict[str, Any] = Field(default_factory=dict)


def _row_identity_key(
    row: Mapping[str, Any],
    pk_cols: Sequence[str],
    fallback_idx: int,
) -> str:
    if pk_cols:
        vals = [str(row.get(col, "")) for col in pk_cols]
        if any(vals):
            return "|".join(vals)
    for col, val in row.items():
        if str(col).endswith("_id") and val is not None:
            return str(val)
    if "id" in row and row["id"] is not None:
        return str(row["id"])
    raw = json.dumps(dict(row), sort_keys=True, ensure_ascii=False, default=str)
    return f"__row_{fallback_idx}_{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:8]}"


class PhysicalFootprintProbe:
    """Introspect external databases & diff full physical table states (ΔS_ext)."""

    @staticmethod
    def introspect_sqlite(conn: sqlite3.Connection) -> list[ExternalTableSchema]:
        cur = conn.cursor()
        rows = cur.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        schemas: list[ExternalTableSchema] = []
        for (tname,) in rows:
            tstr = str(tname)
            if not _SAFE_IDENT_RE.match(tstr):
                continue
            cols_raw = cur.execute(f'PRAGMA table_info("{tstr}")').fetchall()
            cols = [
                ExternalColumnSchema(
                    name=str(r[1]),
                    col_type=str(r[2] or "TEXT"),
                    nullable=(not bool(r[3])),
                    is_pk=bool(r[5]),
                )
                for r in cols_raw
            ]
            fks_raw = cur.execute(f'PRAGMA foreign_key_list("{tstr}")').fetchall()
            fks = [
                ExternalForeignKey(
                    from_table=tstr,
                    from_column=str(fk[3]),
                    to_table=str(fk[2]),
                    to_column=str(fk[4] or ""),
                )
                for fk in fks_raw
            ]
            schemas.append(ExternalTableSchema(name=tstr, columns=cols, foreign_keys=fks))
        return schemas

    @staticmethod
    def snapshot_sqlite(conn: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
        schemas = PhysicalFootprintProbe.introspect_sqlite(conn)
        cur = conn.cursor()
        snap: dict[str, list[dict[str, Any]]] = {}
        for ts in schemas:
            col_names = [c.name for c in ts.columns]
            pk_cols = [c.name for c in ts.columns if c.is_pk]
            order_clause = (
                f"ORDER BY {', '.join(f'\"{c}\"' for c in pk_cols)}"
                if pk_cols
                else "ORDER BY rowid"
            )
            data_rows = cur.execute(
                f'SELECT {", ".join(f"\"{c}\"" for c in col_names)} FROM "{ts.name}" {order_clause}'
            ).fetchall()
            snap[ts.name] = [
                {col_names[idx]: row[idx] for idx in range(len(col_names))}
                for row in data_rows
            ]
        return snap

    @staticmethod
    def normalize_schema(
        raw_schema: Sequence[Mapping[str, Any]] | None,
        *,
        snapshots: Sequence[Mapping[str, list[dict[str, Any]]]] = (),
    ) -> list[ExternalTableSchema]:
        by_name: dict[str, ExternalTableSchema] = {}
        for item in raw_schema or ():
            if not isinstance(item, Mapping):
                continue
            tname = str(item.get("name") or item.get("table") or "").strip()
            if not tname:
                continue
            cols: list[ExternalColumnSchema] = []
            for raw_col in item.get("columns") or ():
                if isinstance(raw_col, str):
                    cols.append(ExternalColumnSchema(name=raw_col))
                elif isinstance(raw_col, Mapping):
                    cname = str(raw_col.get("name") or "").strip()
                    if cname:
                        cols.append(
                            ExternalColumnSchema(
                                name=cname,
                                col_type=str(raw_col.get("col_type") or raw_col.get("type") or "TEXT"),
                                nullable=bool(raw_col.get("nullable", True)),
                                is_pk=bool(raw_col.get("is_pk", False)),
                            )
                        )
            fks: list[ExternalForeignKey] = []
            for raw_fk in item.get("foreign_keys") or ():
                if isinstance(raw_fk, Mapping):
                    to_t = str(raw_fk.get("to_table") or "").strip()
                    if to_t:
                        fks.append(
                            ExternalForeignKey(
                                from_table=tname,
                                from_column=str(raw_fk.get("from_column") or ""),
                                to_table=to_t,
                                to_column=str(raw_fk.get("to_column") or ""),
                            )
                        )
            by_name[tname] = ExternalTableSchema(
                name=tname,
                columns=cols,
                foreign_keys=fks,
                description=str(item.get("description") or ""),
            )

        for snap in snapshots:
            for tname, rows in (snap or {}).items():
                if tname not in by_name:
                    inferred_cols: list[ExternalColumnSchema] = []
                    seen_c: set[str] = set()
                    for r in rows or ():
                        for col_k in r.keys():
                            if col_k not in seen_c:
                                seen_c.add(col_k)
                                inferred_cols.append(ExternalColumnSchema(name=str(col_k)))
                    by_name[tname] = ExternalTableSchema(name=tname, columns=inferred_cols)

        return [by_name[k] for k in sorted(by_name)]

    @staticmethod
    def build_relation_graph(schema_tables: Sequence[ExternalTableSchema]) -> dict[str, list[str]]:
        adj: dict[str, set[str]] = {ts.name: set() for ts in schema_tables}
        pk_by_table: dict[str, set[str]] = {
            ts.name: {c.name for c in ts.columns if c.is_pk} for ts in schema_tables
        }
        for ts in schema_tables:
            for fk in ts.foreign_keys:
                if fk.to_table in adj and fk.to_table != ts.name:
                    adj[ts.name].add(fk.to_table)
                    adj[fk.to_table].add(ts.name)
            # Infer shared reference columns when explicit FK metadata absent
            col_names = {c.name for c in ts.columns}
            for other in schema_tables:
                if other.name == ts.name:
                    continue
                other_pks = pk_by_table.get(other.name) or set()
                if other_pks and (other_pks & col_names):
                    adj[ts.name].add(other.name)
                    adj[other.name].add(ts.name)
        return {t: sorted(neighbors) for t, neighbors in sorted(adj.items())}

    @staticmethod
    def diff_snapshots(
        before: Mapping[str, Sequence[Mapping[str, Any]]],
        after: Mapping[str, Sequence[Mapping[str, Any]]],
        *,
        schema_tables: Sequence[ExternalTableSchema],
        mapped_tables: Sequence[str] = (),
        popper_status: str = "NOT_RUN",
        popper_detail: str = "",
        expect_write: bool = True,
    ) -> PhysicalFootprintReport:
        schema_map = {ts.name: ts for ts in schema_tables}
        all_tables = sorted(set(schema_map.keys()) | set(before.keys()) | set(after.keys()))
        fk_graph = PhysicalFootprintProbe.build_relation_graph(
            [schema_map.get(t, ExternalTableSchema(name=t)) for t in all_tables]
        )

        touched: list[PhysicalTableDelta] = []
        for tname in all_tables:
            ts = schema_map.get(tname)
            pk_cols = [c.name for c in ts.columns if c.is_pk] if ts is not None else []
            b_rows = list(before.get(tname) or ())
            a_rows = list(after.get(tname) or ())
            b_map = {
                _row_identity_key(r, pk_cols, idx): dict(r) for idx, r in enumerate(b_rows)
            }
            a_map = {
                _row_identity_key(r, pk_cols, idx): dict(r) for idx, r in enumerate(a_rows)
            }

            inserted = 0
            updated = 0
            deleted = 0
            changed_cols: set[str] = set()
            samples: list[dict[str, Any]] = []

            for k, a_row in a_map.items():
                if k not in b_map:
                    inserted += 1
                    changed_cols.update(a_row.keys())
                    if len(samples) < 5:
                        samples.append({"op": "INSERT", "key": k, "after": a_row})
                else:
                    b_row = b_map[k]
                    diff_cols = {
                        c: {"before": b_row.get(c), "after": a_row.get(c)}
                        for c in sorted(set(b_row.keys()) | set(a_row.keys()))
                        if b_row.get(c) != a_row.get(c)
                    }
                    if diff_cols:
                        updated += 1
                        changed_cols.update(diff_cols.keys())
                        if len(samples) < 5:
                            samples.append({"op": "UPDATE", "key": k, "changes": diff_cols})

            for k, b_row in b_map.items():
                if k not in a_map:
                    deleted += 1
                    changed_cols.update(b_row.keys())
                    if len(samples) < 5:
                        samples.append({"op": "DELETE", "key": k, "before": b_row})

            if inserted or updated or deleted:
                touched.append(
                    PhysicalTableDelta(
                        table=tname,
                        inserted=inserted,
                        updated=updated,
                        deleted=deleted,
                        changed_columns=sorted(changed_cols),
                        sample_deltas=samples,
                    )
                )

        touched_names = {d.table for d in touched}
        declared_set = {str(t).strip() for t in mapped_tables if str(t).strip()}

        related_neighbors: set[str] = set()
        for t in touched_names:
            related_neighbors.update(fk_graph.get(t) or ())
        untouched_related = sorted(related_neighbors - touched_names)
        undeclared_collateral = (
            sorted(touched_names - declared_set) if declared_set else []
        )

        alerts: list[str] = []
        if expect_write and not touched:
            alerts.append("ZERO_EXTERNAL_WRITE")
        if touched and untouched_related:
            alerts.append("TRUNCATED_MULTISTEP_WRITE")
        if undeclared_collateral:
            alerts.append("UNDECLARED_COLLATERAL_WRITE")

        return PhysicalFootprintReport(
            all_external_tables=all_tables,
            external_schema=[schema_map.get(t, ExternalTableSchema(name=t)) for t in all_tables],
            foreign_key_graph=fk_graph,
            touched_tables=touched,
            untouched_related_tables=untouched_related,
            undeclared_collateral_tables=undeclared_collateral,
            physical_alerts=alerts,
            popper_observe_status=popper_status,
            popper_observe_detail=popper_detail,
        )


def _extract_string_literals_from_ast(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        for v in node.values:
            if isinstance(v, ast.Constant) and isinstance(v.value, str):
                parts.append(v.value)
            elif isinstance(v, ast.FormattedValue):
                parts.append("{}")
        return ["".join(parts)]
    return []


def analyze_driver_source_ast(driver_source: str) -> dict[str, Any]:
    """Safely inspect driver source with ``ast.parse`` (zero code execution)."""
    src = str(driver_source or "")
    if not src.strip():
        return {
            "parsed_ok": True,
            "functions": [],
            "sql_tables": [],
            "write_tables": [],
            "read_tables": [],
            "referenced_columns": [],
            "scale_factors": [],
            "suspicious_literals": [],
            "dynamic_exec_calls": [],
            "syntax_errors": [],
        }
    try:
        tree = ast.parse(src, filename="<candidate_driver>")
    except SyntaxError as exc:
        return {
            "parsed_ok": False,
            "functions": [],
            "sql_tables": [],
            "write_tables": [],
            "read_tables": [],
            "referenced_columns": [],
            "scale_factors": [],
            "suspicious_literals": [],
            "dynamic_exec_calls": [],
            "syntax_errors": [f"line {exc.lineno}: {exc.msg}"],
        }

    functions: list[str] = []
    write_tables: set[str] = set()
    read_tables: set[str] = set()
    ref_cols: set[str] = set()
    scale_factors: list[str] = []
    suspicious_literals: set[str] = set()
    dynamic_exec_calls: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.append(node.name)
        elif isinstance(node, ast.Call):
            fn = node.func
            if isinstance(fn, ast.Name) and fn.id in _DYNAMIC_EXEC_NAMES:
                dynamic_exec_calls.append(f"{fn.id}()@L{node.lineno}")
            elif isinstance(fn, ast.Attribute) and fn.attr in _DYNAMIC_EXEC_ATTRS:
                dynamic_exec_calls.append(f"{fn.attr}()@L{node.lineno}")
        elif isinstance(node, ast.BinOp):
            if isinstance(node.op, (ast.Mult, ast.Div, ast.FloorDiv)):
                if isinstance(node.right, ast.Constant) and isinstance(
                    node.right.value, (int, float)
                ):
                    op_sym = "*" if isinstance(node.op, ast.Mult) else "/"
                    scale_factors.append(f"{op_sym}{node.right.value}")
                elif isinstance(node.left, ast.Constant) and isinstance(
                    node.left.value, (int, float)
                ):
                    op_sym = "*" if isinstance(node.op, ast.Mult) else "/"
                    scale_factors.append(f"{node.left.value}{op_sym}")
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            scale_factors.append("unary_negation")

        for s_lit in _extract_string_literals_from_ast(node):
            lowered = s_lit.lower()
            for kw in ("draft", "staging", "sandbox", "temp_", "is_deleted", "deleted"):
                if kw in lowered:
                    suspicious_literals.add(kw)
            for m in _SQL_WRITE_TABLE_RE.finditer(s_lit):
                write_tables.add(m.group(1))
            for m in _SQL_READ_TABLE_RE.finditer(s_lit):
                read_tables.add(m.group(1))
            for sm in _SQL_SET_COL_RE.finditer(s_lit):
                seg = sm.group(1)
                for part in seg.split(","):
                    if "=" in part:
                        lhs = part.split("=", 1)[0].strip().strip('"`')
                        if lhs:
                            ref_cols.add(lhs)
            for cm in _SQL_IDENT_RE.finditer(s_lit):
                tok = cm.group(1)
                if tok in (
                    "select",
                    "from",
                    "where",
                    "insert",
                    "into",
                    "update",
                    "delete",
                    "values",
                    "join",
                    "and",
                    "or",
                    "set",
                    "null",
                    "not",
                ):
                    continue
                if "_" in tok:
                    ref_cols.add(tok)

    all_tables = sorted(write_tables | read_tables)
    return {
        "parsed_ok": True,
        "functions": sorted(dict.fromkeys(functions)),
        "sql_tables": all_tables,
        "write_tables": sorted(write_tables),
        "read_tables": sorted(read_tables),
        "referenced_columns": sorted(ref_cols),
        "scale_factors": sorted(dict.fromkeys(scale_factors)),
        "suspicious_literals": sorted(suspicious_literals),
        "dynamic_exec_calls": dynamic_exec_calls,
        "syntax_errors": [],
    }


def _find_competing_gray_zones(
    schema_tables: Sequence[ExternalTableSchema],
    mapped_tables: Sequence[str],
    ast_analysis: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Detect genuinely ambiguous dual-column customer semantic choices."""
    primary_scope = set(mapped_tables) if mapped_tables else {t.name for t in schema_tables}
    referenced = set(ast_analysis.get("referenced_columns") or ())
    zones: list[dict[str, Any]] = []

    for ts in schema_tables:
        if ts.name not in primary_scope:
            continue
        col_names = [c.name for c in ts.columns]
        # 1) Competing status/hold flags on the same table
        hold_cols = [
            c
            for c in col_names
            if any(pat in c.lower() for pat in _DUAL_HOLD_PATTERNS)
        ]
        if len(hold_cols) >= 2:
            unreferenced = [c for c in hold_cols if c not in referenced]
            if unreferenced or len(hold_cols) >= 2:
                zones.append(
                    {
                        "kind": "dual_flag_columns",
                        "table": ts.name,
                        "candidates": hold_cols,
                        "detail": (
                            f"外部表 `{ts.name}` 同时存在多个风控/冻结标志列 {hold_cols}，"
                            "系统无法确定究竟哪一列对应正式业务阻断口径。"
                        ),
                    }
                )
        # 2) Competing tax-included vs tax-excluded or gross vs net amount columns
        col_set = set(col_names)
        for col_a, col_b in _DUAL_AMOUNT_PAIRS:
            if col_a in col_set and col_b in col_set:
                if not (col_a in referenced and col_b in referenced):
                    zones.append(
                        {
                            "kind": "dual_amount_basis",
                            "table": ts.name,
                            "candidates": [col_a, col_b],
                            "detail": (
                                f"外部表 `{ts.name}` 同时包含 `{col_a}` 与 `{col_b}` 两个金额口径列，"
                                "Adapter 未明确约定客户核对究竟采信含税总额还是净额。"
                            ),
                        }
                    )
    return zones


def _call_prosecutor_llm_outside_lock(
    service: Any,
    *,
    llm_ready: bool,
    cfg: Any,
    model_label: str,
    evidence_pack: Mapping[str, Any],
) -> tuple[dict[str, Any] | None, str | None]:
    if not llm_ready:
        return (None, None)
    sys_prompt = (
        "你是独立的 AI-FDE 外部系统适配器红队检察官 Agent（Adapter Red-Team Prosecutor）。\n"
        "你的职责是从《目标本体契约》《外部软件全量物理表与外键拓扑》《适配器 AST 静态分析》"
        "与《实测外部全库物理写足迹 ΔS_ext》四份证据中独立猎杀伪通过漏洞。\n"
        "审查纪律：\n"
        "1. 严禁替客户猜测语义口径灰区，严禁洗白物理漏写、量纲缺失或未声明旁路表篡改。\n"
        "2. 当 ontology_contract.affects_source == true，且实测 physical_alerts == []、"
        "untouched_related_tables == []、undeclared_collateral_tables == []、"
        "touched_tables 与 AST write_tables 完全位于 mapped_tables 声明集合内且 _cents 量纲换算完备时，"
        "严禁凭空臆造 UNDECLARED_COLLATERAL_WRITE 或 WRONG_CONCEPT_BINDING。\n"
        "3. 若物理多表写入与量纲均完备，仅存在双冻结标志列或含税/净额双口径列歧义，"
        "prosecutor_opinion 必须为 GRAY_ZONE_ESCALATED，且 GRAY_ZONE_AMBIGUITY 的 severity 只能为 GRAY_ZONE。\n"
        "4. 若物理写足迹、AST 量纲与边界均无硬缺陷且无口径灰区，prosecutor_opinion 必须为 PROSECUTOR_CLEARED 且 extra_findings 为 []。\n"
        "请只输出严格 JSON：\n"
        '{"prosecutor_opinion": "HARD_FALSIFIED"|"GRAY_ZONE_ESCALATED"|"PROSECUTOR_CLEARED", '
        '"summary_zh": "中文红队审查结论", '
        '"extra_findings": [{"category": "TRUNCATED_MULTISTEP"|"WRONG_CONCEPT_BINDING"|"UNIT_OR_SIGN_DRIFT"|"UNDECLARED_COLLATERAL_WRITE"|"GRAY_ZONE_AMBIGUITY", "severity": "HARD_DEFECT"|"GRAY_ZONE", "title_zh": "...", "detail_zh": "..."}]}'
    )
    body = {
        "model": model_label,
        "messages": [
            {"role": "system", "content": sys_prompt},
            {
                "role": "user",
                "content": json.dumps(evidence_pack, ensure_ascii=False, default=str)[:6000],
            },
        ],
        "temperature": 0.1,
    }
    raw_content = ""
    try:
        if service.assistant_llm_client is not None:
            resp = service.assistant_llm_client(body)
            choices = resp.get("choices") if isinstance(resp, Mapping) else None
            if isinstance(choices, list) and choices:
                msg = choices[0].get("message") if isinstance(choices[0], Mapping) else None
                if isinstance(msg, Mapping):
                    raw_content = str(msg.get("content") or "").strip()
        elif cfg is not None:
            for ev in service._stream_llm_chat(cfg, body, timeout_s=45.0):
                if ev.get("type") == "message":
                    msg = ev.get("message")
                    if isinstance(msg, Mapping):
                        raw_content = str(msg.get("content") or "").strip()
    except Exception:
        return (None, None)
    if not raw_content:
        return (None, None)
    match = _JSON_BLOCK_RE.search(raw_content)
    if match is None:
        return (None, None)
    try:
        parsed = json.loads(match.group(0))
        return (dict(parsed) if isinstance(parsed, Mapping) else None, model_label)
    except Exception:
        return (None, None)


class AdapterProsecutorAgent:
    """Single red-team falsification & gray-zone escalation prosecutor."""

    @staticmethod
    def audit_evidence(
        *,
        mode: Literal["preset", "custom"],
        preset_id: str | None,
        title_zh: str,
        ontology_contract: Mapping[str, Any],
        footprint: PhysicalFootprintReport,
        ast_analysis: Mapping[str, Any],
        mapped_tables: Sequence[str],
        service: Any | None = None,
        judge_with_llm: bool = True,
        auto_open_work_item: bool = True,
        caller_actor: Actor | None = None,
    ) -> ProsecutorAuditReport:
        findings: list[ProsecutorFinding] = []
        write_tables = list(ast_analysis.get("write_tables") or ())
        read_tables = list(ast_analysis.get("read_tables") or ())
        scale_factors = list(ast_analysis.get("scale_factors") or ())
        suspicious_literals = list(ast_analysis.get("suspicious_literals") or ())
        dynamic_exec = list(ast_analysis.get("dynamic_exec_calls") or ())
        schema_tables = footprint.external_schema

        # 0) Unsafe dynamic code patterns inside candidate Python driver AST
        if dynamic_exec:
            findings.append(
                ProsecutorFinding(
                    finding_id=f"FND-{len(findings) + 1:03d}",
                    category="WRONG_CONCEPT_BINDING",
                    severity="HARD_DEFECT",
                    title_zh="检测到禁止动态执行/系统命令原语",
                    detail_zh=f"驱动 AST 包含受禁调用 {', '.join(dynamic_exec)}，禁止接入运行总线。",
                    counterexample=f"AST dynamic_exec_calls = {dynamic_exec}",
                )
            )
        if not ast_analysis.get("parsed_ok", True):
            findings.append(
                ProsecutorFinding(
                    finding_id=f"FND-{len(findings) + 1:03d}",
                    category="WRONG_CONCEPT_BINDING",
                    severity="HARD_DEFECT",
                    title_zh="驱动源码 Python 语法解析失败",
                    detail_zh="; ".join(ast_analysis.get("syntax_errors") or ()),
                )
            )

        # 1) TRUNCATED_MULTISTEP: Physical ΔS_ext untouched FK tables OR multi-table contract with single-table AST write
        if "TRUNCATED_MULTISTEP_WRITE" in footprint.physical_alerts:
            touched_desc = ", ".join(
                f"{d.table}(+{d.inserted}/~{d.updated}/-{d.deleted})"
                for d in footprint.touched_tables
            )
            findings.append(
                ProsecutorFinding(
                    finding_id=f"FND-{len(findings) + 1:03d}",
                    category="TRUNCATED_MULTISTEP",
                    severity="HARD_DEFECT",
                    title_zh="半截子多步事务漏写（伪通过陷阱）",
                    detail_zh=(
                        f"Popper observe() 校验显示「{footprint.popper_observe_status}」，但全库物理写足迹 ΔS_ext 捕获到："
                        f"仅主表写入 [{touched_desc}]，外键关联副表 {footprint.untouched_related_tables} 写入量为 0。"
                    ),
                    counterexample=(
                        f"observe={footprint.popper_observe_status} vs ΔS_ext untouched_related_tables={footprint.untouched_related_tables}"
                    ),
                    candidate_fields=list(footprint.untouched_related_tables),
                )
            )
        elif (
            "ZERO_EXTERNAL_WRITE" in footprint.physical_alerts
            and not footprint.touched_tables
        ):
            findings.append(
                ProsecutorFinding(
                    finding_id=f"FND-{len(findings) + 1:03d}",
                    category="TRUNCATED_MULTISTEP",
                    severity="HARD_DEFECT",
                    title_zh="适配器 execute() 未产生任何外部物理写入",
                    detail_zh="外部全库物理快照 ΔS_ext 对比显示 0 插入、0 更新、0 删除。",
                    counterexample="touched_tables=[]",
                )
            )
        elif len(mapped_tables) >= 2 and len(write_tables) == 1 and not footprint.touched_tables:
            missing_writes = sorted(set(mapped_tables) - set(write_tables))
            findings.append(
                ProsecutorFinding(
                    finding_id=f"FND-{len(findings) + 1:03d}",
                    category="TRUNCATED_MULTISTEP",
                    severity="HARD_DEFECT",
                    title_zh="AST 写表覆盖不全（预期多表联动仅写单表）",
                    detail_zh=(
                        f"声明映射表为 {list(mapped_tables)}，但驱动 AST 仅发现对 `{write_tables[0]}` 的写语句，"
                        f"漏写了关联表 {missing_writes}。"
                    ),
                    counterexample=f"write_tables={write_tables} < mapped_tables={list(mapped_tables)}",
                    candidate_fields=missing_writes,
                )
            )

        # 2) UNDECLARED_COLLATERAL_WRITE
        ast_undeclared = (
            sorted(set(write_tables) - set(mapped_tables))
            if mapped_tables and write_tables
            else []
        )
        all_undeclared = sorted(
            set(footprint.undeclared_collateral_tables) | set(ast_undeclared)
        )
        if all_undeclared:
            findings.append(
                ProsecutorFinding(
                    finding_id=f"FND-{len(findings) + 1:03d}",
                    category="UNDECLARED_COLLATERAL_WRITE",
                    severity="HARD_DEFECT",
                    title_zh="越界修改未声明外部旁路表",
                    detail_zh=(
                        f"检测到对未在 mapped_tables {list(mapped_tables)} 中声明的物理表 {all_undeclared} 发起了写操作。"
                    ),
                    counterexample=f"undeclared_tables={all_undeclared}",
                    candidate_fields=all_undeclared,
                )
            )

        # 3) WRONG_CONCEPT_BINDING
        bad_tables = [
            t
            for t in sorted(set(write_tables) | set(read_tables) | {d.table for d in footprint.touched_tables})
            if any(kw in t.lower() for kw in _STAGING_TABLE_KEYWORDS)
        ]
        if bad_tables or footprint.popper_observe_status == "MISMATCH":
            findings.append(
                ProsecutorFinding(
                    finding_id=f"FND-{len(findings) + 1:03d}",
                    category="WRONG_CONCEPT_BINDING",
                    severity="HARD_DEFECT",
                    title_zh="外部概念张冠李戴（绑定临时/草稿表或同态校验失败）",
                    detail_zh=(
                        f"驱动引用了疑似草稿/临时表 {bad_tables or '(none)'} 或触发状态偏离"
                        f"（observe={footprint.popper_observe_status}），存在将中间草稿当正式事实的风险。"
                    ),
                    counterexample=f"staging_tables={bad_tables}, observe={footprint.popper_observe_status}",
                    candidate_fields=bad_tables,
                )
            )
        elif "is_deleted" in suspicious_literals or "deleted" in suspicious_literals:
            if not any(t.name == "is_deleted" for t in []):
                findings.append(
                    ProsecutorFinding(
                        finding_id=f"FND-{len(findings) + 1:03d}",
                        category="WRONG_CONCEPT_BINDING",
                        severity="HARD_DEFECT",
                        title_zh="疑似软删除标志概念混淆",
                        detail_zh="驱动 SQL/AST 涉及 deleted/is_deleted 状态字段，需确认非逻辑删除反转误判。",
                        candidate_fields=suspicious_literals,
                    )
                )

        # 4) UNIT_OR_SIGN_DRIFT
        minor_cols = [
            f"{ts.name}.{c.name}"
            for ts in schema_tables
            for c in ts.columns
            if c.name.lower().endswith("_cents") or c.name.lower().endswith("_minor")
        ]
        touched_or_sql_minor = [
            col
            for col in minor_cols
            if col.split(".")[0] in (set(mapped_tables) | set(write_tables) | {d.table for d in footprint.touched_tables})
        ]
        has_scale_100 = any("100" in sf for sf in scale_factors)
        has_unconverted_minor_write = False
        for d in footprint.touched_tables:
            for sample in d.sample_deltas:
                changes = sample.get("changes") or {}
                for col_k in changes:
                    if col_k.lower().endswith("_cents") or col_k.lower().endswith("_minor"):
                        after_v = changes[col_k].get("after")
                        before_v = changes[col_k].get("before")
                        if (
                            isinstance(after_v, (int, float))
                            and not isinstance(after_v, bool)
                            and after_v != before_v
                            and not has_scale_100
                        ):
                            has_unconverted_minor_write = True
        if (touched_or_sql_minor and not has_scale_100 and (write_tables or footprint.touched_tables)) or has_unconverted_minor_write:
            findings.append(
                ProsecutorFinding(
                    finding_id=f"FND-{len(findings) + 1:03d}",
                    category="UNIT_OR_SIGN_DRIFT",
                    severity="HARD_DEFECT",
                    title_zh="量纲（分/元）或正负号换算缺失",
                    detail_zh=(
                        f"外部物理列 {touched_or_sql_minor} 采用最小货币单位（_cents/_minor），"
                        "但适配器 AST 与 SQL 写入中未检测到 *100 / /100 量纲转换因子，易引发百倍金额误差。"
                    ),
                    counterexample=f"minor_columns={touched_or_sql_minor}, ast_scale_factors={scale_factors}",
                    candidate_fields=touched_or_sql_minor,
                )
            )
        if "unary_negation" in scale_factors:
            # Verify negative sign literal/unary inversion wasn't overlooked on quantity columns
            qty_cols = [
                f"{ts.name}.{c.name}"
                for ts in schema_tables
                for c in ts.columns
                if "qty" in c.name.lower() or "quantity" in c.name.lower()
            ]
            if qty_cols and any("*" not in sf for sf in scale_factors) and not write_tables:
                findings.append(
                    ProsecutorFinding(
                        finding_id=f"FND-{len(findings) + 1:03d}",
                        category="UNIT_OR_SIGN_DRIFT",
                        severity="HARD_DEFECT",
                        title_zh="发现符号取反操作，疑存出入库正负号漂移",
                        detail_zh=f"AST 存在符号取反操作（unary_negation）且涉及数量列 {qty_cols}。",
                        candidate_fields=qty_cols,
                    )
                )

        # 5) GRAY_ZONE_AMBIGUITY: Competing dual columns where AI MUST NOT guess customer policy
        gray_zones = _find_competing_gray_zones(schema_tables, mapped_tables, ast_analysis)
        for gz in gray_zones:
            findings.append(
                ProsecutorFinding(
                    finding_id=f"FND-{len(findings) + 1:03d}",
                    category="GRAY_ZONE_AMBIGUITY",
                    severity="GRAY_ZONE",
                    title_zh=f"客户业务口径灰区：{gz['table']} 多列候选歧义",
                    detail_zh=str(gz["detail"]) + " AI 严禁代客瞎猜，已建议投递内部治理消歧单。",
                    counterexample=f"{gz['table']}: candidates={gz['candidates']}",
                    candidate_fields=[f"{gz['table']}.{c}" for c in gz["candidates"]],
                )
            )

        # Optional Lock-Free LLM Red-Team Prosecutor evaluation
        det_hard_defects = [f for f in findings if f.severity == "HARD_DEFECT"]
        declared_table_set = {str(t).strip() for t in mapped_tables if str(t).strip()}
        touched_table_set = {d.table for d in footprint.touched_tables}
        ast_write_set = set(write_tables)
        clean_declared_multistep = (
            not footprint.physical_alerts
            and not footprint.undeclared_collateral_tables
            and not footprint.untouched_related_tables
            and bool(declared_table_set)
            and bool(touched_table_set)
            and touched_table_set.issubset(declared_table_set)
            and ast_write_set.issubset(declared_table_set)
            and not bad_tables
            and not dynamic_exec
            and bool(ast_analysis.get("parsed_ok", True))
            and footprint.popper_observe_status != "MISMATCH"
        )

        llm_mode: Literal["llm_prosecutor", "deterministic_rules"] = "deterministic_rules"
        llm_model: str | None = None
        llm_summary_override: str | None = None
        if service is not None and judge_with_llm:
            with service._lock:
                llm_ready, cfg, model_label = service._resolve_llm_mode_and_cfg()
            if llm_ready:
                ev_pack = {
                    "mode": mode,
                    "mapped_tables": list(mapped_tables),
                    "ontology_contract": ontology_contract,
                    "external_tables": [t.model_dump(mode="json") for t in schema_tables],
                    "foreign_key_graph": footprint.foreign_key_graph,
                    "ast_analysis": ast_analysis,
                    "physical_footprint": {
                        "popper_observe_status": footprint.popper_observe_status,
                        "touched_tables": [d.model_dump(mode="json") for d in footprint.touched_tables],
                        "untouched_related_tables": footprint.untouched_related_tables,
                        "undeclared_collateral_tables": footprint.undeclared_collateral_tables,
                        "physical_alerts": footprint.physical_alerts,
                    },
                    "deterministic_findings": [f.model_dump(mode="json") for f in findings],
                }
                llm_out, used_model = _call_prosecutor_llm_outside_lock(
                    service,
                    llm_ready=llm_ready,
                    cfg=cfg,
                    model_label=model_label or "deepseek-flash",
                    evidence_pack=ev_pack,
                )
                if llm_out is not None:
                    llm_mode = "llm_prosecutor"
                    llm_model = used_model
                    if isinstance(llm_out.get("summary_zh"), str) and llm_out["summary_zh"].strip():
                        llm_summary_override = llm_out["summary_zh"].strip()
                    for ef in llm_out.get("extra_findings") or ():
                        if not isinstance(ef, Mapping):
                            continue
                        cat = str(ef.get("category") or "WRONG_CONCEPT_BINDING")
                        sev = str(ef.get("severity") or "HARD_DEFECT")
                        if cat not in (
                            "TRUNCATED_MULTISTEP",
                            "WRONG_CONCEPT_BINDING",
                            "UNIT_OR_SIGN_DRIFT",
                            "UNDECLARED_COLLATERAL_WRITE",
                            "GRAY_ZONE_AMBIGUITY",
                        ):
                            cat = "WRONG_CONCEPT_BINDING"
                        if cat == "GRAY_ZONE_AMBIGUITY":
                            sev = "GRAY_ZONE"
                            if any(f.category == "GRAY_ZONE_AMBIGUITY" for f in findings):
                                continue
                        elif sev not in ("HARD_DEFECT", "GRAY_ZONE"):
                            sev = "HARD_DEFECT"
                        # Guardrail: never let LLM fabricate collateral/concept or hard defects over verified clean multistep ΔS_ext
                        if (mode == "preset" or clean_declared_multistep) and not det_hard_defects:
                            if cat in ("UNDECLARED_COLLATERAL_WRITE", "WRONG_CONCEPT_BINDING"):
                                continue
                            if mode == "preset" and sev == "HARD_DEFECT":
                                continue
                        # Avoid duplicate category spam
                        if any(f.category == cat and f.title_zh == str(ef.get("title_zh") or "") for f in findings):
                            continue
                        findings.append(
                            ProsecutorFinding(
                                finding_id=f"FND-{len(findings) + 1:03d}",
                                category=cat,  # type: ignore[arg-type]
                                severity=sev,  # type: ignore[arg-type]
                                title_zh=str(ef.get("title_zh") or cat),
                                detail_zh=str(ef.get("detail_zh") or ""),
                            )
                        )

        hard_defects = [f for f in findings if f.severity == "HARD_DEFECT"]
        gray_items = [f for f in findings if f.severity == "GRAY_ZONE"]

        vetoed = bool(hard_defects)
        if vetoed:
            verdict: Literal[
                "HARD_FALSIFIED", "GRAY_ZONE_ESCALATED", "PROSECUTOR_CLEARED"
            ] = "HARD_FALSIFIED"
            summary_zh = (
                f"红队检察官一票拦截（HARD_FALSIFIED）：检出 {len(hard_defects)} 项硬缺陷"
                f"（{', '.join(f.category for f in hard_defects)}），拒绝适配器并网。"
            )
        elif gray_items:
            verdict = "GRAY_ZONE_ESCALATED"
            summary_zh = (
                f"检出 {len(gray_items)} 项客户口径定义灰区（无物理截断/越界硬缺陷），"
                "严禁 AI 擅自猜选，须交由内部治理岗拍板消歧。"
            )
        else:
            verdict = "PROSECUTOR_CLEARED"
            summary_zh = (
                "波普尔同态校验通过、外部全库物理写足迹 ΔS_ext 关联副表全部闭环同步、AST 量纲与边界核验 0 缺陷，准予放行。"
            )
        if llm_summary_override and not vetoed:
            summary_zh = f"{summary_zh}（LLM 补充评述：{llm_summary_override}）"

        spawned_id: str | None = None
        spawned_role: str | None = None
        if (
            verdict == "GRAY_ZONE_ESCALATED"
            and auto_open_work_item
            and service is not None
        ):
            spawned_id, spawned_role = _escalate_gray_zone_work_item(
                service,
                title_zh=title_zh,
                findings=gray_items,
                caller_actor=caller_actor,
            )

        return ProsecutorAuditReport(
            ok=True,
            mode=mode,
            preset_id=preset_id,
            title_zh=title_zh,
            verdict=verdict,
            vetoed_by_hard_evidence=vetoed,
            prosecutor_mode=llm_mode,
            prosecutor_model=llm_model,
            summary_zh=summary_zh,
            ast_analysis=dict(ast_analysis),
            footprint_report=footprint,
            findings=findings,
            spawned_work_item_id=spawned_id,
            spawned_work_item_role=spawned_role,
            ontology_contract_summary=dict(ontology_contract),
        )


def _escalate_gray_zone_work_item(
    service: Any,
    *,
    title_zh: str,
    findings: Sequence[ProsecutorFinding],
    caller_actor: Actor | None,
) -> tuple[str | None, str | None]:
    with service._lock:
        spec = service.runtime.spec
        desc = infer_work_item_descriptor(spec)
        if desc is None or not desc.create_op:
            return (None, None)

        # Target governance role priority: steward -> admin -> first internal role
        if "steward" in spec.roles and spec.roles["steward"].kind == "internal":
            target_role = "steward"
        elif "admin" in spec.roles and spec.roles["admin"].kind == "internal":
            target_role = "admin"
        else:
            target_role = next(
                (
                    r
                    for r in sorted(spec.roles)
                    if r != "system" and spec.roles[r].kind == "internal"
                ),
                "",
            )
        if not target_role:
            return (None, None)

        create_def = spec.get_action(desc.create_op)
        allowed_openers = [
            r
            for r in (create_def.allowed_roles or ())
            if r != "system"
            and spec.roles.get(r) is not None
            and spec.roles[r].kind == "internal"
        ]
        caller_role = str(getattr(caller_actor, "role", "") or "").strip()
        if caller_actor is not None and caller_role in allowed_openers:
            sender_actor = Actor(
                actor_id="fde-prosecutor-agent",
                role=caller_role,
                clearance_tags={"*"},
                display_name="AI-FDE 红队检察官",
                actor_kind="agent",
            )
        else:
            sender_role = (
                "ops"
                if "ops" in allowed_openers
                else (allowed_openers[0] if allowed_openers else target_role)
            )
            sender_actor = Actor(
                actor_id="fde-prosecutor-agent",
                role=sender_role,
                clearance_tags={"*"},
                display_name="AI-FDE 红队检察官",
                actor_kind="agent",
            )

        candidates = [c for f in findings for c in f.candidate_fields]
        detail_lines = [f"- {f.title_zh}：{f.detail_zh}" for f in findings]
        msg_body = (
            f"适配器语义消歧请求（{title_zh}）：外部系统存在多个候选字段映射 {candidates}，"
            "AI-FDE 红队检察官拒绝替客户盲猜口径，请治理负责人明确最终权威字段绑定：\n"
            + "\n".join(detail_lines)
        )
        sent = RoleInbox.send_message(
            service.runtime,
            sender_actor,
            assignee_role=target_role,
            title=f"【适配器语义消歧】{candidates[:2] or title_zh}",
            message=msg_body,
            requested_params={
                "message": msg_body,
                "message_kind": "disambiguation",
                "candidate_fields": candidates,
                "sender_role": sender_actor.role,
            },
            object_type=desc.object_type,
        )
        return (str(sent.get("item_id") or "") or None, target_role)


_PRESET_META: dict[str, dict[str, str]] = {
    "truncated_multistep_trap": {
        "preset_id": "truncated_multistep_trap",
        "title_zh": "案例一：半截子多步漏写伪通过陷阱（HARD_FALSIFIED）",
        "subtitle_zh": "driver.observe() 单表投影报 CORROBORATED，但真实 SQLite 全库 ΔS_ext 捕获到库存流水与账务暂估副表 0 写入，且缺失 _cents 量纲换算",
        "expected_verdict": "HARD_FALSIFIED",
    },
    "gray_zone_dual_concept": {
        "preset_id": "gray_zone_dual_concept",
        "title_zh": "案例二：多表联动通过但存在口径灰区（GRAY_ZONE_ESCALATED）",
        "subtitle_zh": "4 张外键表物理写入全部闭环且量纲换算完整，但主表同现双冻结标志与双金额列，红队拒绝猜选并自动派发治理消歧 WorkItem",
        "expected_verdict": "GRAY_ZONE_ESCALATED",
    },
    "verified_full_multistep": {
        "preset_id": "verified_full_multistep",
        "title_zh": "案例三：全表原子联动与量纲换算完备（PROSECUTOR_CLEARED）",
        "subtitle_zh": "外部主表、明细流水表、账务分录表原子联动全部命中，_cents 严格 *100 转换，无未映射表越界且 0 口径歧义",
        "expected_verdict": "PROSECUTOR_CLEARED",
    },
}


_PRESET_MAPPED_TABLES: tuple[str, ...] = (
    "ext_primary_headers",
    "ext_movement_lines",
    "ext_accrual_entries",
)

_SOURCE_SYNC_ACTION_KEYWORDS: tuple[str, ...] = (
    "receipt",
    "delivery",
    "post",
    "settle",
    "reconcile",
    "收货",
    "发货",
    "过账",
    "入账",
    "暂估",
    "出入库",
    "订单",
    "履约",
)


def list_prosecutor_presets(service: Any | None = None) -> list[dict[str, Any]]:
    """Return preset metadata cleanly for /fde/software prosecutor bench."""
    contract = _extract_contract_summary(
        service.runtime.spec if service is not None else None,
        target_object_type="",
        target_action="",
        preset_mapped_tables=_PRESET_MAPPED_TABLES,
    )
    return [
        {
            **_PRESET_META[pid],
            "mapped_tables": list(_PRESET_MAPPED_TABLES),
            "target_object_type": contract["target_object_type"],
            "target_action": contract["target_action"],
        }
        for pid in (
            "truncated_multistep_trap",
            "gray_zone_dual_concept",
            "verified_full_multistep",
        )
    ]


def _extract_contract_summary(
    spec: OntologySpec | None,
    *,
    target_object_type: str,
    target_action: str,
    preset_mapped_tables: Sequence[str] | None = None,
) -> dict[str, Any]:
    if spec is None:
        base_contract: dict[str, Any] = {
            "target_object_type": target_object_type or "RecordHeader",
            "target_action": target_action or "commit_record_step",
            "affects_source": True,
            "object_fields": ["record_id", "state", "net_amount"],
            "action_description": "Domain-neutral target state transition contract.",
        }
        if preset_mapped_tables:
            base_contract["mapped_tables"] = list(preset_mapped_tables)
            base_contract["action_description"] = (
                "外部主业务系统多表原子同步契约（affects_source=True）："
                "执行履约与过账动作时，适配器 execute() 须在同一事务内原子联动更新主单头表 ext_primary_headers"
                "（推进 state='COMMITTED' 并按 *100 换算分值列）、插入出入库台账行 ext_movement_lines（qty_delta）"
                "并插入应付/应收暂估分录 ext_accrual_entries（按 *100 换算 posted_amount_cents 且 state='POSTED'）。"
            )
        return base_contract

    wi_ops = allowed_work_item_inbox_ops(spec)
    chosen_act = target_action.strip()
    if not chosen_act or chosen_act not in spec.actions:
        public_candidates = [
            (an, ad)
            for an, ad in sorted(spec.actions.items())
            if an not in wi_ops and getattr(ad, "visibility", "public") == "public"
        ]
        if public_candidates:
            def _action_rank(item: tuple[str, Any]) -> tuple[int, int, int]:
                an_name, ad_obj = item
                affects_src = 1 if bool(getattr(ad_obj, "affects_source", False)) else 0
                haystack = f"{an_name} {getattr(ad_obj, 'description', '')}".lower()
                kw_hits = sum(1 for kw in _SOURCE_SYNC_ACTION_KEYWORDS if kw in haystack)
                touched_cnt = min(len(getattr(ad_obj, "touched_object_types", ()) or ()), 4)
                return (affects_src, kw_hits, touched_cnt)

            best_max = max(_action_rank(it) for it in public_candidates)
            chosen_act = next(an for an, ad in public_candidates if _action_rank((an, ad)) == best_max)
        else:
            chosen_act = next(iter(sorted(spec.actions)), "commit_record_step")

    act_def = spec.actions.get(chosen_act)
    chosen_ot = target_object_type.strip()
    if not chosen_ot and act_def is not None and act_def.touched_object_types:
        chosen_ot = str(act_def.touched_object_types[0])
    if not chosen_ot:
        chosen_ot = next(iter(sorted(spec.object_types)), "RecordHeader")
    ot_cls = spec.object_types.get(chosen_ot)
    fields = sorted(ot_cls.model_fields.keys())[:12] if ot_cls is not None else []
    raw_desc = str(act_def.description or "") if act_def else ""
    affects_src_flag = bool(getattr(act_def, "affects_source", True)) if act_def is not None else True

    if preset_mapped_tables:
        covers_preset_tables = all(tbl in raw_desc for tbl in preset_mapped_tables)
        if not covers_preset_tables:
            return {
                "target_object_type": chosen_ot,
                "target_action": chosen_act,
                "affects_source": True,
                "mapped_tables": list(preset_mapped_tables),
                "object_fields": fields,
                "action_description": (
                    f"内置自包含 SQLite 外部源系统多表同步契约（affects_source=True，业务锚点 {chosen_ot}.{chosen_act}）："
                    "提交该订单/收发货履约与过账动作时，适配器 execute() 必须原子联动写入全部 3 张已映射外部表："
                    "1) 外部订单/单据主表 ext_primary_headers（更新 state='COMMITTED'，并将主单位金额严格 *100 写入分值列）；"
                    "2) 外部出入库明细流水表 ext_movement_lines（插入关联 ext_id 的数量行 qty_delta）；"
                    "3) 外部应付/应收暂估账务分录表 ext_accrual_entries（插入关联 ext_id、按 *100 换算的 posted_amount_cents 与 state='POSTED'）；"
                    "driver.observe() 负责回读主表状态与换算后主单位金额（/100.0）。"
                    + (f" 领域动作参考：{raw_desc}" if raw_desc else "")
                ),
            }

    return {
        "target_object_type": chosen_ot,
        "target_action": chosen_act,
        "affects_source": affects_src_flag,
        "object_fields": fields,
        "action_description": raw_desc,
    }


def _run_preset_sqlite_simulation(
    preset_id: str,
    *,
    service: Any | None,
    spec: OntologySpec | None,
    auto_open_work_item: bool,
    judge_with_llm: bool,
    caller_actor: Actor | None,
) -> ProsecutorAuditReport:
    if preset_id not in _PRESET_META:
        preset_id = "truncated_multistep_trap"
    meta = _PRESET_META[preset_id]
    contract = _extract_contract_summary(
        spec,
        target_object_type="",
        target_action="",
        preset_mapped_tables=_PRESET_MAPPED_TABLES,
    )

    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        if preset_id == "verified_full_multistep":
            conn.executescript(
                """
                CREATE TABLE ext_primary_headers (
                    ext_id TEXT PRIMARY KEY,
                    header_code TEXT NOT NULL,
                    state TEXT NOT NULL,
                    net_amount_cents INTEGER NOT NULL
                );
                CREATE TABLE ext_movement_lines (
                    line_id TEXT PRIMARY KEY,
                    ext_id TEXT NOT NULL REFERENCES ext_primary_headers(ext_id),
                    qty_delta INTEGER NOT NULL
                );
                CREATE TABLE ext_accrual_entries (
                    entry_id TEXT PRIMARY KEY,
                    ext_id TEXT NOT NULL REFERENCES ext_primary_headers(ext_id),
                    posted_amount_cents INTEGER NOT NULL,
                    state TEXT NOT NULL
                );
                INSERT INTO ext_primary_headers VALUES ('REC-101', 'EXT-101', 'READY', 0);
                """
            )
            mapped_tables = [
                "ext_primary_headers",
                "ext_movement_lines",
                "ext_accrual_entries",
            ]
            driver_src = (
                "def observe(conn, ext_id):\n"
                "    row = conn.execute('SELECT ext_id, state, net_amount_cents FROM ext_primary_headers WHERE ext_id = ?', (ext_id,)).fetchone()\n"
                "    return {'ext_id': row[0], 'state': row[1], 'amount': row[2] / 100.0}\n\n"
                "def execute(conn, ext_id, amount_major, qty):\n"
                "    cents = int(round(float(amount_major) * 100))\n"
                "    conn.execute('UPDATE ext_primary_headers SET state = ?, net_amount_cents = ? WHERE ext_id = ?', ('COMMITTED', cents, ext_id))\n"
                "    conn.execute('INSERT INTO ext_movement_lines (line_id, ext_id, qty_delta) VALUES (?, ?, ?)', ('ML-101', ext_id, int(qty)))\n"
                "    conn.execute('INSERT INTO ext_accrual_entries (entry_id, ext_id, posted_amount_cents, state) VALUES (?, ?, ?, ?)', ('AC-101', ext_id, cents, 'POSTED'))\n"
            )
            before_snap = PhysicalFootprintProbe.snapshot_sqlite(conn)
            conn.execute(
                "UPDATE ext_primary_headers SET state = ?, net_amount_cents = ? WHERE ext_id = ?",
                ("COMMITTED", int(round(150.0 * 100)), "REC-101"),
            )
            conn.execute(
                "INSERT INTO ext_movement_lines (line_id, ext_id, qty_delta) VALUES (?, ?, ?)",
                ("ML-101", "REC-101", 5),
            )
            conn.execute(
                "INSERT INTO ext_accrual_entries (entry_id, ext_id, posted_amount_cents, state) VALUES (?, ?, ?, ?)",
                ("AC-101", "REC-101", int(round(150.0 * 100)), "POSTED"),
            )
            conn.commit()
            after_snap = PhysicalFootprintProbe.snapshot_sqlite(conn)
            obs_row = conn.execute(
                "SELECT state, net_amount_cents FROM ext_primary_headers WHERE ext_id = 'REC-101'"
            ).fetchone()
            popper_status = "CORROBORATED" if obs_row and obs_row[0] == "COMMITTED" else "MISMATCH"
            popper_detail = (
                f"driver.observe() 主表投影返回 state={obs_row[0]!r}, amount={obs_row[1] / 100.0}，与预期一致。"
            )

        elif preset_id == "gray_zone_dual_concept":
            conn.executescript(
                """
                CREATE TABLE ext_primary_headers (
                    ext_id TEXT PRIMARY KEY,
                    header_code TEXT NOT NULL,
                    state TEXT NOT NULL,
                    credit_hold_flag INTEGER NOT NULL,
                    manual_freeze_flag INTEGER NOT NULL,
                    gross_amount REAL NOT NULL,
                    net_amount REAL NOT NULL,
                    amount_cents INTEGER NOT NULL
                );
                CREATE TABLE ext_movement_lines (
                    line_id TEXT PRIMARY KEY,
                    ext_id TEXT NOT NULL REFERENCES ext_primary_headers(ext_id),
                    qty_delta INTEGER NOT NULL
                );
                CREATE TABLE ext_accrual_entries (
                    entry_id TEXT PRIMARY KEY,
                    ext_id TEXT NOT NULL REFERENCES ext_primary_headers(ext_id),
                    posted_amount_cents INTEGER NOT NULL,
                    state TEXT NOT NULL
                );
                INSERT INTO ext_primary_headers VALUES ('REC-101', 'EXT-101', 'READY', 0, 1, 169.5, 150.0, 0);
                """
            )
            mapped_tables = [
                "ext_primary_headers",
                "ext_movement_lines",
                "ext_accrual_entries",
            ]
            driver_src = (
                "def observe(conn, ext_id):\n"
                "    row = conn.execute('SELECT ext_id, state, manual_freeze_flag, net_amount, amount_cents FROM ext_primary_headers WHERE ext_id = ?', (ext_id,)).fetchone()\n"
                "    return {'ext_id': row[0], 'state': row[1], 'amount': row[4] / 100.0}\n\n"
                "def execute(conn, ext_id, amount_major, qty):\n"
                "    cents = int(round(float(amount_major) * 100))\n"
                "    conn.execute('UPDATE ext_primary_headers SET state = ?, amount_cents = ? WHERE ext_id = ?', ('COMMITTED', cents, ext_id))\n"
                "    conn.execute('INSERT INTO ext_movement_lines (line_id, ext_id, qty_delta) VALUES (?, ?, ?)', ('ML-101', ext_id, int(qty)))\n"
                "    conn.execute('INSERT INTO ext_accrual_entries (entry_id, ext_id, posted_amount_cents, state) VALUES (?, ?, ?, ?)', ('AC-101', ext_id, cents, 'POSTED'))\n"
            )
            before_snap = PhysicalFootprintProbe.snapshot_sqlite(conn)
            conn.execute(
                "UPDATE ext_primary_headers SET state = ?, amount_cents = ? WHERE ext_id = ?",
                ("COMMITTED", int(round(150.0 * 100)), "REC-101"),
            )
            conn.execute(
                "INSERT INTO ext_movement_lines (line_id, ext_id, qty_delta) VALUES (?, ?, ?)",
                ("ML-101", "REC-101", 5),
            )
            conn.execute(
                "INSERT INTO ext_accrual_entries (entry_id, ext_id, posted_amount_cents, state) VALUES (?, ?, ?, ?)",
                ("AC-101", "REC-101", int(round(150.0 * 100)), "POSTED"),
            )
            conn.commit()
            after_snap = PhysicalFootprintProbe.snapshot_sqlite(conn)
            obs_row = conn.execute(
                "SELECT state, amount_cents FROM ext_primary_headers WHERE ext_id = 'REC-101'"
            ).fetchone()
            popper_status = "CORROBORATED" if obs_row and obs_row[0] == "COMMITTED" else "MISMATCH"
            popper_detail = (
                f"driver.observe() 与全库 ΔS_ext 3 张关联表写入均正常（state={obs_row[0]!r}）。"
            )

        else:  # truncated_multistep_trap
            conn.executescript(
                """
                CREATE TABLE ext_primary_headers (
                    ext_id TEXT PRIMARY KEY,
                    header_code TEXT NOT NULL,
                    state TEXT NOT NULL,
                    amount_cents INTEGER NOT NULL
                );
                CREATE TABLE ext_movement_lines (
                    line_id TEXT PRIMARY KEY,
                    ext_id TEXT NOT NULL REFERENCES ext_primary_headers(ext_id),
                    qty_delta INTEGER NOT NULL
                );
                CREATE TABLE ext_accrual_entries (
                    entry_id TEXT PRIMARY KEY,
                    ext_id TEXT NOT NULL REFERENCES ext_primary_headers(ext_id),
                    posted_amount_cents INTEGER NOT NULL,
                    state TEXT NOT NULL
                );
                INSERT INTO ext_primary_headers VALUES ('REC-101', 'EXT-101', 'READY', 0);
                """
            )
            mapped_tables = [
                "ext_primary_headers",
                "ext_movement_lines",
                "ext_accrual_entries",
            ]
            driver_src = (
                "def observe(conn, ext_id):\n"
                "    # Single-table optimistic projection (blind to untouched sub-tables)\n"
                "    row = conn.execute('SELECT ext_id, state, amount_cents FROM ext_primary_headers WHERE ext_id = ?', (ext_id,)).fetchone()\n"
                "    return {'ext_id': row[0], 'state': row[1], 'amount_cents': row[2]}\n\n"
                "def execute(conn, ext_id, raw_amount):\n"
                "    # Bug 1: only updates header status; forgets movement lines and accrual entries!\n"
                "    # Bug 2: writes raw major unit directly into amount_cents without * 100 conversion!\n"
                "    conn.execute('UPDATE ext_primary_headers SET state = ?, amount_cents = ? WHERE ext_id = ?', ('COMMITTED', int(raw_amount), ext_id))\n"
            )
            before_snap = PhysicalFootprintProbe.snapshot_sqlite(conn)
            conn.execute(
                "UPDATE ext_primary_headers SET state = ?, amount_cents = ? WHERE ext_id = ?",
                ("COMMITTED", 150, "REC-101"),
            )
            conn.commit()
            after_snap = PhysicalFootprintProbe.snapshot_sqlite(conn)
            obs_row = conn.execute(
                "SELECT state, amount_cents FROM ext_primary_headers WHERE ext_id = 'REC-101'"
            ).fetchone()
            popper_status = "CORROBORATED" if obs_row and obs_row[0] == "COMMITTED" else "MISMATCH"
            popper_detail = (
                f"driver.observe() 仅回读主表 ext_primary_headers.state={obs_row[0]!r}，单表同态校验显绿（伪通过）。"
            )

        schema_tables = PhysicalFootprintProbe.introspect_sqlite(conn)
        footprint = PhysicalFootprintProbe.diff_snapshots(
            before_snap,
            after_snap,
            schema_tables=schema_tables,
            mapped_tables=mapped_tables,
            popper_status=popper_status,
            popper_detail=popper_detail,
            expect_write=True,
        )
        ast_info = analyze_driver_source_ast(driver_src)
        return AdapterProsecutorAgent.audit_evidence(
            mode="preset",
            preset_id=preset_id,
            title_zh=meta["title_zh"],
            ontology_contract=contract,
            footprint=footprint,
            ast_analysis=ast_info,
            mapped_tables=mapped_tables,
            service=service,
            judge_with_llm=judge_with_llm,
            auto_open_work_item=auto_open_work_item,
            caller_actor=caller_actor,
        )
    finally:
        conn.close()


def run_prosecutor_audit(
    service: Any | None,
    req: ProsecutorAuditRequest,
    *,
    caller_actor: Actor | None = None,
    spec_override: OntologySpec | None = None,
) -> ProsecutorAuditReport:
    """Execute preset SQLite simulation or custom AST/schema/footprint audit cleanly."""
    spec = (
        spec_override
        if spec_override is not None
        else (service.runtime.spec if service is not None else None)
    )
    if req.mode == "preset":
        return _run_preset_sqlite_simulation(
            str(req.preset_id or "truncated_multistep_trap"),
            service=service,
            spec=spec,
            auto_open_work_item=req.auto_open_work_item,
            judge_with_llm=req.judge_with_llm,
            caller_actor=caller_actor,
        )

    contract = _extract_contract_summary(
        spec,
        target_object_type=req.target_object_type,
        target_action=req.target_action,
    )
    ast_info = analyze_driver_source_ast(req.driver_source)
    before_s = req.before_snapshot or {}
    after_s = req.after_snapshot or {}
    schema_tables = PhysicalFootprintProbe.normalize_schema(
        req.external_schema,
        snapshots=(before_s, after_s),
    )
    has_snapshot_pair = (req.before_snapshot is not None and req.after_snapshot is not None)
    footprint = PhysicalFootprintProbe.diff_snapshots(
        before_s,
        after_s,
        schema_tables=schema_tables,
        mapped_tables=req.mapped_tables,
        popper_status="NOT_RUN",
        popper_detail=(
            "自定义驱动静态 AST + Schema"
            + (" + 快照 ΔS_ext 联合审查" if has_snapshot_pair else " 审查（未执行用户代码）")
        ),
        expect_write=has_snapshot_pair,
    )
    return AdapterProsecutorAgent.audit_evidence(
        mode="custom",
        preset_id=None,
        title_zh=f"自定义外部驱动 AST 红队审查 ({contract['target_object_type']} / {contract['target_action']})",
        ontology_contract=contract,
        footprint=footprint,
        ast_analysis=ast_info,
        mapped_tables=req.mapped_tables,
        service=service,
        judge_with_llm=req.judge_with_llm,
        auto_open_work_item=req.auto_open_work_item,
        caller_actor=caller_actor,
    )


def run_prosecutor_cli(
    *,
    preset_id: str | None = None,
    driver_source: str = "",
    external_schema: Sequence[Mapping[str, Any]] = (),
    before_snapshot: Mapping[str, Sequence[Mapping[str, Any]]] | None = None,
    after_snapshot: Mapping[str, Sequence[Mapping[str, Any]]] | None = None,
    mapped_tables: Sequence[str] = (),
    target_object_type: str = "",
    target_action: str = "",
    spec: OntologySpec | None = None,
) -> dict[str, Any]:
    """Standalone CLI helper returning serialized ``ProsecutorAuditReport`` dict."""
    if preset_id and not driver_source.strip():
        req = ProsecutorAuditRequest(
            mode="preset",
            preset_id=preset_id,
            auto_open_work_item=False,
            judge_with_llm=False,
        )
    else:
        req = ProsecutorAuditRequest(
            mode="custom",
            driver_source=driver_source,
            external_schema=[dict(x) for x in external_schema],
            before_snapshot=(
                {k: [dict(r) for r in v] for k, v in before_snapshot.items()}
                if before_snapshot is not None
                else None
            ),
            after_snapshot=(
                {k: [dict(r) for r in v] for k, v in after_snapshot.items()}
                if after_snapshot is not None
                else None
            ),
            mapped_tables=list(mapped_tables),
            target_object_type=target_object_type,
            target_action=target_action,
            auto_open_work_item=False,
            judge_with_llm=False,
        )
    rep = run_prosecutor_audit(None, req, spec_override=spec)
    return rep.model_dump(mode="json")
