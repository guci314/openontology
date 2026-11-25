"""Section 5.1 Acceptance Suite: OntologyStore SPI + PostgreSQL 16 Production Storage.

Verifies:
1. Thin ``OntologyStore`` SPI contract (``SQLiteOntologyStore`` & ``PostgresOntologyStore``)
   and zero remaining direct SQL calls inside ``open_ontology/runtime.py``;
2. Hard side-channel security gate ``masked_fields ⊥ indexed_fields`` across all 3 layers:
   - ``OntologySpec.object_type()`` registration (direct & MRO-inherited);
   - ``plan_spec_indexes()`` & ``PostgresOntologyStore.ensure_expression_index()``;
   - ``OntologyRuntime.query_objects()`` predicate pushdown (never pushes masked fields) &
     zero full-document JSONB GIN index on types with masked fields;
3. Live PostgreSQL 16 (``127.0.0.1:15432``) production topology:
   - All 7 JSON columns are native PG16 ``jsonb``;
   - ``ontology_objects`` is ``PARTITION BY LIST (object_type)`` with per-type child partitions;
   - ``ontology_action_runs`` is ``PARTITION BY RANGE (executed_at)`` with monthly partitions
     and cross-partition global ``run_id`` uniqueness enforcement;
   - Real PG16 ``EXPLAIN (FORMAT JSON)`` proves partition pruning + B-tree expression index
     scan on ``((properties_json ->> 'status'))`` + RLS ``security_tags_json`` GIN index.
"""

from __future__ import annotations

import ast
from contextlib import contextmanager
import os
from pathlib import Path
from typing import Any, ClassVar, Iterator, Mapping
import uuid

import psycopg
import pytest
from pydantic import BaseModel

from open_ontology import (
    MASKED_FIELD_INDEX_FORBIDDEN,
    Actor,
    ConcurrencyConflictError,
    InvariantError,
    ObjectProperty,
    ObjectType,
    OntologyRuntime,
    OntologySpec,
    OntologyStore,
    SQLiteOntologyStore,
    plan_spec_indexes,
)
from open_ontology.postgres_backend import (
    PostgresOntologyStore,
    open_postgres_runtime,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
PG_DSN = os.environ.get(
    "OPEN_ONTOLOGY_PG_DSN",
    "postgresql://open_ontology:open_ontology_dev@127.0.0.1:15432/open_ontology",
)
ADMIN = Actor(actor_id="admin-s5", role="admin", clearance_tags={"*"})
SALES = Actor(actor_id="sales-s5", role="sales_rep", clearance_tags={"region:north"})
FINANCE = Actor(actor_id="fin-s5", role="finance", clearance_tags={"*"})


@contextmanager
def _isolated_pg_schema() -> Iterator[str]:
    schema = f"s5_pg16_{uuid.uuid4().hex[:10]}"
    try:
        yield schema
    finally:
        with psycopg.connect(PG_DSN, autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')


def _build_commercial_spec() -> tuple[OntologySpec, type[ObjectType], type[ObjectType]]:
    spec = OntologySpec()
    for role in ("admin", "sales_rep", "finance"):
        spec.role(role)

    @spec.object_type
    class CustomerAccount(ObjectType):
        __primary_key__: ClassVar[str] = "account_id"
        __title__: ClassVar[str] = "name"
        __security_tag_fields__: ClassVar[tuple[str, ...]] = ("region",)
        __masked_fields__: ClassVar[dict[str, tuple[str, ...]]] = {
            "secret_margin_floor": ("finance", "admin"),
            "risk_note": ("finance", "admin"),
        }
        __indexed_fields__: ClassVar[tuple[str, ...]] = ("tier",)

        account_id: str
        name: str
        region: str = "north"
        tier: str = "STANDARD"
        secret_margin_floor: float = 0.15
        risk_note: str = ""

    @spec.object_type
    class SalesOrder(ObjectType):
        __primary_key__: ClassVar[str] = "order_id"
        __title__: ClassVar[str] = "order_id"
        __status_field__: ClassVar[str] = "status"
        __security_tag_fields__: ClassVar[tuple[str, ...]] = ("region",)
        __indexed_fields__: ClassVar[tuple[str, ...]] = ("currency",)

        order_id: str
        customer: ObjectProperty[CustomerAccount]
        region: str = "north"
        currency: str = "CNY"
        amount: float = 0.0
        status: str = "draft"

    class ConfirmParams(BaseModel):
        order_id: str

    @spec.edit_function("confirm_order", ConfirmParams, touched_object_types=("SalesOrder",))
    def _confirm_order(ctx: Any, params: ConfirmParams) -> None:
        order = ctx.require(SalesOrder, params.order_id)
        ctx.modify(order, status="confirmed")

    spec.declare_action(
        "confirm_order",
        edit_function="confirm_order",
        allowed_roles=("sales_rep", "finance", "admin"),
    )
    return spec, CustomerAccount, SalesOrder


# ---------------------------------------------------------------------------
# 1. OntologyStore SPI contract & zero hardcoded SQL in runtime.py
# ---------------------------------------------------------------------------
def test_runtime_delegates_all_sql_to_ontology_store_spi() -> None:
    rt_path = REPO_ROOT / "open_ontology" / "runtime.py"
    src = rt_path.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(rt_path))

    sql_calls: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in ("execute", "executemany", "executescript"):
                sql_calls.append((node.lineno, node.func.attr))
    assert sql_calls == [], f"runtime.py still contains direct SQL calls: {sql_calls}"
    assert len(src.splitlines()) <= 1250

    spec, CustomerAccount, SalesOrder = _build_commercial_spec()
    store = SQLiteOntologyStore(":memory:")
    assert isinstance(store, OntologyStore)
    rt = OntologyRuntime(spec, store=store)
    try:
        assert rt.store is store
        rt.put_object(CustomerAccount(account_id="C-1", name="Alpha", region="north", tier="VIP"))
        rt.put_object(SalesOrder(order_id="SO-1", customer="C-1", region="north", amount=500.0, status="draft"))
        rt.submit_action("RUN-SPI-1", "confirm_order", {"order_id": "SO-1"}, SALES)
        orders = rt.query_objects(SalesOrder, SALES, filters={"status": "confirmed"})
        assert [o.order_id for o in orders] == ["SO-1"]
    finally:
        rt.close()


# ---------------------------------------------------------------------------
# 2. Side-Channel Security Gate: masked_fields ⊥ indexed_fields (all 3 layers)
# ---------------------------------------------------------------------------
def test_masked_fields_orthogonal_to_indexed_fields_all_layers() -> None:
    # Layer 1a: Direct declaration of masked field in __indexed_fields__ fails closed
    s1 = OntologySpec()
    s1.role("admin")
    with pytest.raises(InvariantError) as exc_direct:
        @s1.object_type
        class BadDirect(ObjectType):
            __primary_key__: ClassVar[str] = "id"
            __masked_fields__: ClassVar[dict[str, tuple[str, ...]]] = {"salary": ("admin",)}
            __indexed_fields__: ClassVar[tuple[str, ...]] = ("salary",)

            id: str
            salary: int = 0
    assert exc_direct.value.code == MASKED_FIELD_INDEX_FORBIDDEN

    # Layer 1b: MRO-inherited masked field in parent + __indexed_fields__ in child fails closed
    s2 = OntologySpec()
    s2.role("admin")

    class BaseMasked(ObjectType):
        __abstract__: ClassVar[bool] = True
        __primary_key__: ClassVar[str] = "id"
        __masked_fields__: ClassVar[dict[str, tuple[str, ...]]] = {"cost_price": ("admin",)}
        id: str
        cost_price: float = 0.0

    s2.object_type(BaseMasked)
    with pytest.raises(InvariantError) as exc_mro:
        @s2.object_type
        class ChildIndexed(BaseMasked):
            __indexed_fields__: ClassVar[tuple[str, ...]] = ("cost_price",)
    assert exc_mro.value.code == MASKED_FIELD_INDEX_FORBIDDEN

    # Layer 1c: Unknown __indexed_fields__ fails closed
    s3 = OntologySpec()
    with pytest.raises(InvariantError) as exc_unk:
        @s3.object_type
        class BadUnknownIdx(ObjectType):
            __primary_key__: ClassVar[str] = "id"
            __indexed_fields__: ClassVar[tuple[str, ...]] = ("nonexistent_col",)
            id: str
    assert exc_unk.value.code == "UNKNOWN_INDEXED_FIELD"

    # Layer 2: plan_spec_indexes excludes masked fields & disables full-doc GIN on masked types
    spec, CustomerAccount, SalesOrder = _build_commercial_spec()
    plans = plan_spec_indexes(spec)
    cust_plan = plans["CustomerAccount"]
    assert "tier" in cust_plan.expression_fields
    assert "region" in cust_plan.expression_fields
    assert "secret_margin_floor" not in cust_plan.expression_fields
    assert "risk_note" not in cust_plan.expression_fields
    assert set(cust_plan.excluded_masked_fields) == {"secret_margin_floor", "risk_note"}
    assert cust_plan.allow_properties_gin is False  # masked type never allows full-doc JSONB GIN
    assert cust_plan.security_tag_gin is True

    order_plan = plans["SalesOrder"]
    assert {"currency", "status", "customer", "region"} <= set(order_plan.expression_fields)
    assert order_plan.allow_properties_gin is True

    # Layer 3: query_objects pushdown spy proves masked fields are NEVER pushed to store.load_all
    recorded_pushdowns: list[dict[str, Any] | None] = []

    class SpySQLiteStore(SQLiteOntologyStore):
        def load_all(self, object_type: str, *, where_eq: Mapping[str, Any] | None = None):
            recorded_pushdowns.append(dict(where_eq) if where_eq is not None else None)
            return super().load_all(object_type, where_eq=where_eq)

    spy_store = SpySQLiteStore(":memory:")
    rt = OntologyRuntime(spec, store=spy_store)
    try:
        rt.put_object(
            CustomerAccount(
                account_id="C-SPY",
                name="SpyCo",
                region="north",
                tier="VIP",
                secret_margin_floor=0.25,
                risk_note="sensitive",
            )
        )
        recorded_pushdowns.clear()
        found = rt.query_objects(
            CustomerAccount,
            FINANCE,
            filters={"tier": "VIP", "secret_margin_floor": 0.25},
        )
        assert [c.account_id for c in found] == ["C-SPY"]
        assert recorded_pushdowns == [{"tier": "VIP"}]
        assert "secret_margin_floor" not in (recorded_pushdowns[0] or {})
    finally:
        rt.close()


# ---------------------------------------------------------------------------
# 3. Live PostgreSQL 16: JSONB, LIST/RANGE Partitions, Expression Index EXPLAIN
# ---------------------------------------------------------------------------
def test_pg16_jsonb_list_range_partitions_expression_indexes_and_explain() -> None:
    spec, CustomerAccount, SalesOrder = _build_commercial_spec()
    with _isolated_pg_schema() as schema:
        rt = open_postgres_runtime(spec, PG_DSN, schema_name=schema)
        try:
            assert isinstance(rt.store, OntologyStore)
            assert isinstance(rt.store, PostgresOntologyStore)

            # Explicit attempt to create expression index on masked field -> MASKED_FIELD_INDEX_FORBIDDEN
            with pytest.raises(InvariantError) as exc_pg_mask:
                rt.store.ensure_expression_index(spec, "CustomerAccount", "secret_margin_floor")
            assert exc_pg_mask.value.code == MASKED_FIELD_INDEX_FORBIDDEN

            # Provision explicit monthly RANGE partitions for cross-month audit test
            p_jan = rt.store.ensure_action_run_month_partition(2026, 1)
            p_feb = rt.store.ensure_action_run_month_partition(2026, 2)
            assert p_jan == "ontology_action_runs__p_2026_01"
            assert p_feb == "ontology_action_runs__p_2026_02"

            topo = rt.store.inspect_storage_topology()

            # 3a. Verify native PG16 JSONB on all 7 JSON columns
            expected_jsonb = {
                "ontology_registry.spec_json",
                "ontology_objects.properties_json",
                "ontology_objects.security_tags_json",
                "ontology_action_runs.params_json",
                "ontology_action_runs.read_versions_json",
                "ontology_action_runs.object_diff_json",
                "ontology_overlay.patch_json",
            }
            assert expected_jsonb <= set(topo["jsonb_columns"]), topo["jsonb_columns"]

            # 3b. Verify both ontology_objects & ontology_action_runs are declarative partitioned parents ('p')
            assert topo["parent_relkinds"] == {
                "ontology_action_runs": "p",
                "ontology_objects": "p",
            }

            obj_parts = {
                p["partition_name"]: p["bound"]
                for p in topo["partitions"]
                if p["parent_table"] == "ontology_objects"
            }
            assert "ontology_objects__p_customeraccount" in obj_parts
            assert "ontology_objects__p_salesorder" in obj_parts
            assert "ontology_objects__p_default" in obj_parts
            assert "'SalesOrder'" in obj_parts["ontology_objects__p_salesorder"]

            run_parts = {
                p["partition_name"]: p["bound"]
                for p in topo["partitions"]
                if p["parent_table"] == "ontology_action_runs"
            }
            assert "ontology_action_runs__p_2026_01" in run_parts
            assert "ontology_action_runs__p_2026_02" in run_parts
            assert "ontology_action_runs__p_default" in run_parts

            # 3c. Verify per-partition expression indexes exist ONLY on non-masked fields
            cust_idx_defs = [
                ix["definition"]
                for ix in topo["indexes"]
                if ix["table"] == "ontology_objects__p_customeraccount"
            ]
            assert any("properties_json ->> 'tier'" in d for d in cust_idx_defs), cust_idx_defs
            assert any("USING gin (security_tags_json)" in d for d in cust_idx_defs), cust_idx_defs
            assert not any("secret_margin_floor" in d for d in cust_idx_defs)
            assert not any("risk_note" in d for d in cust_idx_defs)
            assert not any("USING gin (properties_json)" in d for d in cust_idx_defs)

            so_idx_defs = [
                ix["definition"]
                for ix in topo["indexes"]
                if ix["table"] == "ontology_objects__p_salesorder"
            ]
            assert any("properties_json ->> 'status'" in d for d in so_idx_defs), so_idx_defs
            assert any("properties_json ->> 'currency'" in d for d in so_idx_defs), so_idx_defs
            assert any("properties_json ->> 'customer'" in d for d in so_idx_defs), so_idx_defs

            # 3d. Seed data & verify physical partition routing + EXPLAIN partition pruning & index scan
            rt.put_object(CustomerAccount(account_id="C-N1", name="North Corp", region="north", tier="VIP", secret_margin_floor=0.22))
            rt.put_object(CustomerAccount(account_id="C-S1", name="South Corp", region="south", tier="STANDARD", secret_margin_floor=0.11))
            for i in range(1, 25):
                st = "confirmed" if i % 5 == 0 else "draft"
                rt.put_object(
                    SalesOrder(
                        order_id=f"SO-{i:03d}",
                        customer="C-N1" if i % 2 == 0 else "C-S1",
                        region="north" if i % 2 == 0 else "south",
                        currency="USD" if i % 3 == 0 else "CNY",
                        amount=float(i * 1000),
                        status=st,
                    )
                )

            # Query via OntologyRuntime hits JSONB pushdown + RLS + column masking seamlessly
            north_confirmed = rt.query_objects(SalesOrder, SALES, filters={"status": "confirmed"})
            assert all(o.status == "confirmed" and o.region == "north" for o in north_confirmed)
            assert len(north_confirmed) == 2  # SO-010, SO-020

            sales_custs = rt.query_objects(CustomerAccount, SALES, filters={"tier": "VIP"})
            assert len(sales_custs) == 1
            assert sales_custs[0].account_id == "C-N1"
            assert sales_custs[0].secret_margin_floor == 0.0  # masked for sales_rep

            # Verify physical partition placement via tableoid and EXPLAIN (FORMAT JSON)
            with psycopg.connect(PG_DSN, autocommit=True) as raw:
                raw.execute(f'SET search_path TO "{schema}"')
                tbl_oid = raw.execute(
                    "SELECT tableoid::regclass::text FROM ontology_objects "
                    "WHERE object_type = 'SalesOrder' AND object_id = 'SO-010'"
                ).fetchone()
                assert tbl_oid is not None and "ontology_objects__p_salesorder" in tbl_oid[0]

                raw.execute("ANALYZE ontology_objects__p_salesorder")
                raw.execute("SET enable_seqscan = off")
                plan_json = raw.execute(
                    "EXPLAIN (FORMAT JSON) "
                    "SELECT object_id, properties_json FROM ontology_objects "
                    "WHERE object_type = 'SalesOrder' AND (properties_json ->> 'status') = 'confirmed'"
                ).fetchone()[0]
                plan_blob = str(plan_json)
                assert "ontology_objects__p_salesorder" in plan_blob
                assert "ontology_objects__p_customeraccount" not in plan_blob
                assert "Index Scan" in plan_blob

                # 3e. Cross-month RANGE partition routing + global run_id uniqueness guard
                raw.execute("BEGIN")
                raw.execute("UPDATE ontology_write_gate SET is_open = 1 WHERE id = 1")
                raw.execute(
                    "INSERT INTO ontology_action_runs "
                    "(run_id, action_type, actor_id, actor_role, params_json, status, executed_at) "
                    "VALUES (%s, %s, %s, %s, '{}'::jsonb, 'COMMITTED', %s)",
                    ("RUN-MONTH-1", "confirm_order", "a", "admin", "2026-01-15T08:00:00+00:00"),
                )
                raw.execute(
                    "INSERT INTO ontology_action_runs "
                    "(run_id, action_type, actor_id, actor_role, params_json, status, executed_at) "
                    "VALUES (%s, %s, %s, %s, '{}'::jsonb, 'COMMITTED', %s)",
                    ("RUN-MONTH-2", "confirm_order", "a", "admin", "2026-02-15T08:00:00+00:00"),
                )
                raw.execute("UPDATE ontology_write_gate SET is_open = 0 WHERE id = 1")
                raw.execute("COMMIT")

                r1_part = raw.execute(
                    "SELECT tableoid::regclass::text FROM ontology_action_runs WHERE run_id = 'RUN-MONTH-1'"
                ).fetchone()[0]
                r2_part = raw.execute(
                    "SELECT tableoid::regclass::text FROM ontology_action_runs WHERE run_id = 'RUN-MONTH-2'"
                ).fetchone()[0]
                assert "ontology_action_runs__p_2026_01" in r1_part
                assert "ontology_action_runs__p_2026_02" in r2_part

                # Duplicate run_id across DIFFERENT monthly partition must fail with UniqueViolation (23505)!
                with pytest.raises(psycopg.errors.UniqueViolation):
                    raw.execute("BEGIN")
                    try:
                        raw.execute("UPDATE ontology_write_gate SET is_open = 1 WHERE id = 1")
                        raw.execute(
                            "INSERT INTO ontology_action_runs "
                            "(run_id, action_type, actor_id, actor_role, params_json, status, executed_at) "
                            "VALUES (%s, %s, %s, %s, '{}'::jsonb, 'COMMITTED', %s)",
                            ("RUN-MONTH-1", "confirm_order", "a", "admin", "2026-02-20T09:00:00+00:00"),
                        )
                        raw.execute("COMMIT")
                    except Exception:
                        raw.execute("ROLLBACK")
                        raise

                # Also verify via PostgresOntologyStore write_gate -> maps to ConcurrencyConflictError!
                with pytest.raises(ConcurrencyConflictError):
                    with rt.store.write_gate() as conn:
                        conn.execute(
                            "INSERT INTO ontology_action_runs "
                            "(run_id, action_type, actor_id, actor_role, params_json, status, executed_at) "
                            "VALUES (?, ?, ?, ?, ?, 'COMMITTED', ?)",
                            ("RUN-MONTH-1", "confirm_order", "a", "admin", "{}", "2026-02-21T09:00:00+00:00"),
                        )
        finally:
            rt.close()
