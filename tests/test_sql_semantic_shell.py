"""Comprehensive tests for open_ontology.sql_shell (Read-Only ANSI SQL Semantic Shell).

Covers:
1. Standard read-only ANSI SQL subset (SELECT, JOIN, WHERE, GROUP BY, HAVING,
   ORDER BY, LIMIT/OFFSET, DISTINCT, CTEs, CASE, scalar functions, LINKED()).
2. Fan-out-safe object-identity deduplication: SUM/AVG/MIN/MAX(... BY Object)
   and COUNT(BY Object), including LEFT JOIN NULL handling and grain-conflict errors.
3. Actor RLS physical isolation before JOIN/WHERE/GROUP BY/COUNT(*).
4. Column masking + anti-side-channel gate (masked_fields ⊥ WHERE / JOIN ON /
   GROUP BY / HAVING / ORDER BY / DISTINCT / aggregates / expressions / CTE taint).
5. Read-only & SQL-injection red tests (writes, multi-statements, internal tables,
   zero state_fingerprint mutation).
6. MCP Server integration (query_sql & describe_sql_schema with pinned Actor & ScopedView).
7. Live PostgreSQL 16 parity + safe predicate pushdown verification (isolated schema).
"""

from __future__ import annotations

import json
import os
import uuid
from typing import ClassVar, Literal

import pytest

from open_ontology import (
    Actor,
    InvariantError,
    ObjectProperty,
    ObjectType,
    OntologyRuntime,
    OntologySpec,
    PermissionDeniedError,
    ScopedViewSpec,
)
from open_ontology.mcp_server import OntologyMCPServer
from open_ontology.sql_shell import (
    SQL_DEDUP_GRAIN_CONFLICT,
    SQL_INTERNAL_TABLE_FORBIDDEN,
    SQL_INVALID_DEDUP_GRAIN,
    SQL_MASKED_FIELD_PREDICATE_FORBIDDEN,
    SQL_MULTI_STATEMENT_FORBIDDEN,
    SQL_UNGROUPED_COLUMN,
    SQL_UNKNOWN_OBJECT_TYPE,
    SQL_WRITE_FORBIDDEN,
    OntologySqlShell,
    describe_sql_schema,
    execute_semantic_sql,
)

PG_TEST_DSN = os.environ.get(
    "OPEN_ONTOLOGY_TEST_PG_DSN",
    "postgresql://open_ontology:open_ontology_dev@127.0.0.1:15432/open_ontology",
)


# ---------------------------------------------------------------------------
# Test domain ontology (Customer -> Order -> Delivery + M2M Tag via LINKED)
# ---------------------------------------------------------------------------
def _build_sql_test_spec() -> OntologySpec:
    spec = OntologySpec()
    for role in ("sales_rep", "finance", "admin"):
        spec.role(role)

    @spec.object_type
    class SqlAccount(ObjectType):
        __primary_key__: ClassVar[str] = "account_id"
        __security_tag_fields__: ClassVar[tuple[str, ...]] = ("region",)
        __indexed_fields__: ClassVar[tuple[str, ...]] = ("region", "tier")

        account_id: str
        name: str
        region: str
        tier: str = "standard"

    @spec.object_type
    class SqlOrder(ObjectType):
        __primary_key__: ClassVar[str] = "order_id"
        __status_field__: ClassVar[str] = "status"
        __security_tag_fields__: ClassVar[tuple[str, ...]] = ("region",)
        __indexed_fields__: ClassVar[tuple[str, ...]] = ("status", "region")
        __masked_fields__: ClassVar[dict[str, tuple[str, ...]]] = {
            "margin_cost": ("finance",),
            "internal_note": ("finance",),
        }

        order_id: str
        account_id: ObjectProperty[SqlAccount]
        region: str
        status: Literal["draft", "confirmed", "closed"] = "draft"
        amount: float
        margin_cost: float = 0.0
        internal_note: str = ""
        discount: float | None = None

    @spec.object_type
    class SqlDelivery(ObjectType):
        __primary_key__: ClassVar[str] = "delivery_id"
        __security_tag_fields__: ClassVar[tuple[str, ...]] = ("region",)
        __indexed_fields__: ClassVar[tuple[str, ...]] = ("status",)

        delivery_id: str
        order_id: ObjectProperty[SqlOrder]
        region: str
        status: Literal["pending", "shipped", "delivered"] = "pending"
        shipped_qty: int = 0

    @spec.object_type
    class SqlCampaign(ObjectType):
        __primary_key__: ClassVar[str] = "campaign_id"

        campaign_id: str
        code: str

    spec.object_property(
        "order_tagged_campaign",
        domain="SqlOrder",
        range="SqlCampaign",
        cardinality="many-to-many",
        owned=False,
    )

    spec.register_view(
        ScopedViewSpec(
            name="sales_orders_only",
            description="Only accounts and orders; no deliveries or campaigns",
            object_types=("SqlAccount", "SqlOrder"),
            include_reachable_objects=False,
        )
    )

    return spec


def _seed_sql_runtime(rt: OntologyRuntime) -> None:
    rt.load_snapshot(
        objects={
            "SqlAccount": [
                {"account_id": "ACC-N1", "name": "Alpha North", "region": "north", "tier": "vip"},
                {"account_id": "ACC-N2", "name": "Beta North", "region": "north", "tier": "standard"},
                {"account_id": "ACC-S1", "name": "Gamma South", "region": "south", "tier": "vip"},
            ],
            # ACC-N1 has 2 orders:
            #   ORD-N1 (amount=1000, margin_cost=650) with 3 deliveries (fan-out = 3x!)
            #   ORD-N2 (amount=500, margin_cost=300) with 0 deliveries (tests LEFT JOIN NULL!)
            # ACC-N2 has 1 order:
            #   ORD-N3 (amount=200, margin_cost=120) with 1 delivery (draft)
            # ACC-S1 has 1 order (south RLS):
            #   ORD-S1 (amount=4000, margin_cost=2500) with 2 deliveries
            "SqlOrder": [
                {
                    "order_id": "ORD-N1",
                    "account_id": "ACC-N1",
                    "region": "north",
                    "status": "confirmed",
                    "amount": 1000.0,
                    "margin_cost": 650.0,
                    "internal_note": "VIP secret rebate",
                    "discount": 50.0,
                },
                {
                    "order_id": "ORD-N2",
                    "account_id": "ACC-N1",
                    "region": "north",
                    "status": "confirmed",
                    "amount": 500.0,
                    "margin_cost": 300.0,
                    "internal_note": "Standard margin",
                    "discount": None,
                },
                {
                    "order_id": "ORD-N3",
                    "account_id": "ACC-N2",
                    "region": "north",
                    "status": "draft",
                    "amount": 200.0,
                    "margin_cost": 120.0,
                    "internal_note": "Draft deal",
                    "discount": 10.0,
                },
                {
                    "order_id": "ORD-S1",
                    "account_id": "ACC-S1",
                    "region": "south",
                    "status": "confirmed",
                    "amount": 4000.0,
                    "margin_cost": 2500.0,
                    "internal_note": "South confidential",
                    "discount": 100.0,
                },
            ],
            "SqlDelivery": [
                {"delivery_id": "DEL-1", "order_id": "ORD-N1", "region": "north", "status": "delivered", "shipped_qty": 10},
                {"delivery_id": "DEL-2", "order_id": "ORD-N1", "region": "north", "status": "shipped", "shipped_qty": 20},
                {"delivery_id": "DEL-3", "order_id": "ORD-N1", "region": "north", "status": "pending", "shipped_qty": 5},
                {"delivery_id": "DEL-4", "order_id": "ORD-N3", "region": "north", "status": "pending", "shipped_qty": 8},
                {"delivery_id": "DEL-S1", "order_id": "ORD-S1", "region": "south", "status": "delivered", "shipped_qty": 50},
                {"delivery_id": "DEL-S2", "order_id": "ORD-S1", "region": "south", "status": "delivered", "shipped_qty": 30},
            ],
            "SqlCampaign": [
                {"campaign_id": "CMP-Q4", "code": "Q4-PROMO"},
                {"campaign_id": "CMP-VIP", "code": "VIP-CLUB"},
            ],
        },
        links={
            "order_tagged_campaign": [
                ("ORD-N1", "CMP-Q4"),
                ("ORD-N1", "CMP-VIP"),
                ("ORD-S1", "CMP-Q4"),
            ]
        },
    )


def _actors() -> dict[str, Actor]:
    return {
        "north_rep": Actor(actor_id="u-n1", role="sales_rep", clearance_tags={"region:north"}),
        "south_rep": Actor(actor_id="u-s1", role="sales_rep", clearance_tags={"region:south"}),
        "all_rep": Actor(actor_id="u-a1", role="sales_rep", clearance_tags={"*"}),
        "finance_all": Actor(actor_id="u-fin", role="finance", clearance_tags={"*"}),
        "system": Actor(actor_id="sys", role="system", clearance_tags={"*"}),
    }


# ---------------------------------------------------------------------------
# 1. Core ANSI SQL + Fan-Out BY-Object Deduplication + LINKED()
# ---------------------------------------------------------------------------
def test_fanout_by_object_deduplication_and_joins() -> None:
    spec = _build_sql_test_spec()
    actors = _actors()
    with OntologyRuntime(spec, db_path=":memory:") as rt:
        _seed_sql_runtime(rt)
        fp_before = rt.state_fingerprint()

        # Classic 1-to-N fan-out trap: ORD-N1 (amount=1000) has 3 deliveries!
        # Naive SUM(o.amount) double-counts to 3000; SUM(o.amount BY o) yields exact 1000!
        res = execute_semantic_sql(
            rt,
            """
            -- Compare naive fan-out SUM vs deduplicated BY-Object SUM in one query
            SELECT
                a.account_id,
                a.name,
                SUM(o.amount) AS naive_inflated_total,
                SUM(o.amount BY o) AS exact_order_total,
                SUM(o.amount BY SqlOrder) AS exact_by_type_total,
                AVG(o.amount BY o) AS exact_order_avg,
                COUNT(BY o) AS order_count,
                COUNT(d.delivery_id) AS delivery_count,
                COALESCE(SUM(d.shipped_qty), 0) AS total_shipped_qty
            FROM SqlAccount a
            JOIN SqlOrder o ON o.account_id = a.account_id
            LEFT JOIN SqlDelivery d ON d.order_id = o.order_id
            GROUP BY a.account_id, a.name
            ORDER BY exact_order_total DESC
            """,
            actors["all_rep"],
        )

        assert res.row_count == 3
        assert res.truncated is False
        by_acc = {r["account_id"]: r for r in res.rows}

        # ACC-S1: 1 order (4000), 2 deliveries (50+30=80) -> naive=8000, exact=4000!
        assert by_acc["ACC-S1"]["naive_inflated_total"] == pytest.approx(8000.0)
        assert by_acc["ACC-S1"]["exact_order_total"] == pytest.approx(4000.0)
        assert by_acc["ACC-S1"]["exact_by_type_total"] == pytest.approx(4000.0)
        assert by_acc["ACC-S1"]["exact_order_avg"] == pytest.approx(4000.0)
        assert by_acc["ACC-S1"]["order_count"] == 1
        assert by_acc["ACC-S1"]["delivery_count"] == 2
        assert by_acc["ACC-S1"]["total_shipped_qty"] == 80

        # ACC-N1: ORD-N1 (1000 x 3 deliv) + ORD-N2 (500 x 0 deliv) -> naive=3500, exact=1500, avg=750!
        assert by_acc["ACC-N1"]["naive_inflated_total"] == pytest.approx(3500.0)
        assert by_acc["ACC-N1"]["exact_order_total"] == pytest.approx(1500.0)
        assert by_acc["ACC-N1"]["exact_order_avg"] == pytest.approx(750.0)
        assert by_acc["ACC-N1"]["order_count"] == 2
        assert by_acc["ACC-N1"]["delivery_count"] == 3
        assert by_acc["ACC-N1"]["total_shipped_qty"] == 35

        # ACC-N2: ORD-N3 (200 x 1 deliv)
        assert by_acc["ACC-N2"]["exact_order_total"] == pytest.approx(200.0)
        assert by_acc["ACC-N2"]["order_count"] == 1
        assert by_acc["ACC-N2"]["delivery_count"] == 1
        assert by_acc["ACC-N2"]["total_shipped_qty"] == 8

        # Ordering check
        assert [r["account_id"] for r in res.rows] == ["ACC-S1", "ACC-N1", "ACC-N2"]
        assert len(res.deduplicated_aggregates) >= 3
        assert any(
            d["function"] == "SUM" and d["object_type"] == "SqlOrder"
            for d in res.deduplicated_aggregates
        )

        # LINKED() graph traversal across M2M ontology_links
        link_res = execute_semantic_sql(
            rt,
            """
            SELECT o.order_id, c.code, SUM(o.amount BY o) AS order_amt
            FROM SqlOrder o
            JOIN SqlCampaign c ON LINKED(o, 'order_tagged_campaign', c)
            GROUP BY o.order_id, c.code
            ORDER BY o.order_id ASC, c.code ASC
            """,
            actors["all_rep"],
        )
        assert [(r["order_id"], r["code"]) for r in link_res.rows] == [
            ("ORD-N1", "Q4-PROMO"),
            ("ORD-N1", "VIP-CLUB"),
            ("ORD-S1", "Q4-PROMO"),
        ]

        # Grain conflict: child column varying across deliveries cannot be summed BY parent order
        with pytest.raises(InvariantError) as exc_conflict:
            execute_semantic_sql(
                rt,
                """
                SELECT SUM(d.shipped_qty BY o)
                FROM SqlOrder o
                JOIN SqlDelivery d ON d.order_id = o.order_id
                """,
                actors["all_rep"],
            )
        assert exc_conflict.value.code == SQL_DEDUP_GRAIN_CONFLICT

        # Invalid BY target fails closed
        with pytest.raises(InvariantError) as exc_bad_by:
            execute_semantic_sql(
                rt,
                "SELECT SUM(o.amount BY NoSuchObj) FROM SqlOrder o",
                actors["all_rep"],
            )
        assert exc_bad_by.value.code == SQL_INVALID_DEDUP_GRAIN

        assert rt.state_fingerprint() == fp_before


def test_ansi_clauses_ctes_expressions_and_pagination() -> None:
    spec = _build_sql_test_spec()
    actors = _actors()
    with OntologyRuntime(spec, db_path=":memory:") as rt:
        _seed_sql_runtime(rt)

        # WHERE operators, CASE WHEN, COALESCE, LIKE/ILIKE, BETWEEN, IN, IS NULL, CTE, HAVING, LIMIT/OFFSET
        res = execute_semantic_sql(
            rt,
            """
            WITH confirmed_orders AS (
                SELECT
                    order_id,
                    account_id,
                    amount,
                    COALESCE(discount, 0) AS eff_discount,
                    CASE
                        WHEN amount >= 1000 THEN 'large'
                        ELSE 'small'
                    END AS bucket
                FROM SqlOrder
                WHERE status = 'confirmed' AND amount BETWEEN 400 AND 5000
            )
            SELECT
                UPPER(a.tier) AS tier_up,
                c.bucket,
                COUNT(*) AS cnt,
                ROUND(SUM(c.amount - c.eff_discount), 2) AS net_amount
            FROM confirmed_orders c
            JOIN SqlAccount a ON a.account_id = c.account_id
            WHERE a.name ILIKE '%north%' OR a.name LIKE 'Gamma%'
            GROUP BY 1, c.bucket
            HAVING COUNT(*) >= 1
            ORDER BY net_amount DESC
            LIMIT 10 OFFSET 0
            """,
            actors["all_rep"],
        )
        assert res.row_count == 2
        assert res.rows[0] == {"tier_up": "VIP", "bucket": "large", "cnt": 2, "net_amount": 4850.0}
        assert res.rows[1] == {"tier_up": "VIP", "bucket": "small", "cnt": 1, "net_amount": 500.0}

        # DISTINCT + ORDER BY NULLS FIRST/LAST + LIMIT/OFFSET + truncation
        res_nulls = execute_semantic_sql(
            rt,
            """
            SELECT order_id, discount
            FROM SqlOrder
            ORDER BY discount ASC NULLS FIRST, order_id ASC
            """,
            actors["all_rep"],
        )
        assert res_nulls.rows[0]["order_id"] == "ORD-N2"
        assert res_nulls.rows[0]["discount"] is None

        res_trunc = execute_semantic_sql(
            rt,
            "SELECT order_id FROM SqlOrder ORDER BY order_id ASC",
            actors["all_rep"],
            max_rows=2,
        )
        assert res_trunc.row_count == 2
        assert res_trunc.truncated is True
        assert [r["order_id"] for r in res_trunc.rows] == ["ORD-N1", "ORD-N2"]

        # Ungrouped column fails closed
        with pytest.raises(InvariantError) as exc_ungrp:
            execute_semantic_sql(
                rt,
                "SELECT region, COUNT(*) FROM SqlOrder",
                actors["all_rep"],
            )
        assert exc_ungrp.value.code == SQL_UNGROUPED_COLUMN


# ---------------------------------------------------------------------------
# 2. Actor RLS Physical Isolation
# ---------------------------------------------------------------------------
def test_actor_rls_physical_isolation_in_sql() -> None:
    spec = _build_sql_test_spec()
    actors = _actors()
    with OntologyRuntime(spec, db_path=":memory:") as rt:
        _seed_sql_runtime(rt)

        sql = """
        SELECT
            COUNT(BY o) AS order_cnt,
            SUM(o.amount BY o) AS total_amount,
            COUNT(d.delivery_id) AS deliv_cnt
        FROM SqlOrder o
        LEFT JOIN SqlDelivery d ON d.order_id = o.order_id
        """
        north = execute_semantic_sql(rt, sql, actors["north_rep"])
        south = execute_semantic_sql(rt, sql, actors["south_rep"])
        all_r = execute_semantic_sql(rt, sql, actors["all_rep"])

        assert north.rows == [{"order_cnt": 3, "total_amount": 1700.0, "deliv_cnt": 4}]
        assert south.rows == [{"order_cnt": 1, "total_amount": 4000.0, "deliv_cnt": 2}]
        assert all_r.rows == [{"order_cnt": 4, "total_amount": 5700.0, "deliv_cnt": 6}]

        # North actor querying for South IDs gets 0 rows (physically invisible)
        probe = execute_semantic_sql(
            rt,
            "SELECT order_id FROM SqlOrder WHERE order_id = 'ORD-S1'",
            actors["north_rep"],
        )
        assert probe.rows == []


# ---------------------------------------------------------------------------
# 3. Column Masking + Anti-Side-Channel Red Tests
# ---------------------------------------------------------------------------
def test_column_masking_and_anti_side_channel_gate() -> None:
    spec = _build_sql_test_spec()
    actors = _actors()
    with OntologyRuntime(spec, db_path=":memory:") as rt:
        _seed_sql_runtime(rt)

        # Unauthorized sales_rep CAN directly project masked columns -> gets masked placeholders
        proj = execute_semantic_sql(
            rt,
            "SELECT order_id, amount, margin_cost, internal_note FROM SqlOrder WHERE status = 'confirmed' ORDER BY order_id",
            actors["north_rep"],
        )
        assert proj.row_count == 2
        for row in proj.rows:
            assert row["margin_cost"] == 0.0
            assert row["internal_note"] == "***MASKED***"
        assert set(proj.masked_columns_applied) == {
            "SqlOrder.margin_cost",
            "SqlOrder.internal_note",
        }
        assert proj.pushdown_predicates == {"SqlOrder": {"status": "confirmed"}}

        # SELECT * also masks properly
        star = execute_semantic_sql(rt, "SELECT * FROM SqlOrder ORDER BY order_id", actors["north_rep"])
        assert all(r["margin_cost"] == 0.0 and r["internal_note"] == "***MASKED***" for r in star.rows)

        # EVERY side-channel extraction vector MUST be hard-blocked for unauthorized actor
        forbidden_queries = [
            # WHERE predicate oracle
            "SELECT order_id FROM SqlOrder WHERE margin_cost > 500",
            # ORDER BY direct
            "SELECT order_id FROM SqlOrder ORDER BY margin_cost DESC",
            # ORDER BY via SELECT alias
            "SELECT order_id, margin_cost AS mc FROM SqlOrder ORDER BY mc DESC",
            # ORDER BY via 1-based ordinal
            "SELECT order_id, margin_cost FROM SqlOrder ORDER BY 2 DESC",
            # GROUP BY direct
            "SELECT margin_cost, COUNT(*) FROM SqlOrder GROUP BY margin_cost",
            # GROUP BY ordinal
            "SELECT margin_cost, COUNT(*) FROM SqlOrder GROUP BY 1",
            # Aggregates (no silent 0.0 lie!)
            "SELECT SUM(margin_cost) FROM SqlOrder",
            "SELECT SUM(o.margin_cost BY o) FROM SqlOrder o",
            "SELECT AVG(margin_cost) FROM SqlOrder",
            "SELECT MIN(margin_cost) FROM SqlOrder",
            "SELECT MAX(margin_cost) FROM SqlOrder",
            "SELECT COUNT(margin_cost) FROM SqlOrder",
            # SELECT DISTINCT cardinality oracle
            "SELECT DISTINCT margin_cost FROM SqlOrder",
            "SELECT DISTINCT * FROM SqlOrder",
            # Scalar expression / CASE probe
            "SELECT order_id, CASE WHEN margin_cost > 100 THEN 'hi' ELSE 'lo' END FROM SqlOrder",
            "SELECT order_id, margin_cost + 1 FROM SqlOrder",
            # JOIN ON probe
            "SELECT o.order_id FROM SqlOrder o JOIN SqlDelivery d ON o.margin_cost = d.shipped_qty",
            # CTE launder bypass attempt (taint must propagate!)
            """
            WITH leaked AS (
                SELECT order_id, margin_cost AS mc FROM SqlOrder
            )
            SELECT order_id FROM leaked WHERE mc > 200
            """,
            # HAVING probe
            "SELECT status, COUNT(*) FROM SqlOrder GROUP BY status HAVING SUM(margin_cost) > 100",
        ]
        for bad_sql in forbidden_queries:
            with pytest.raises(InvariantError, match="masked column") as exc_info:
                execute_semantic_sql(rt, bad_sql, actors["north_rep"])
            assert exc_info.value.code == SQL_MASKED_FIELD_PREDICATE_FORBIDDEN, f"failed on: {bad_sql}"

        # Authorized finance actor CAN filter, order, aggregate, and CTE-query plaintext!
        fin_res = execute_semantic_sql(
            rt,
            """
            WITH high_cost AS (
                SELECT order_id, amount, margin_cost
                FROM SqlOrder
                WHERE margin_cost >= 300
            )
            SELECT
                COUNT(*) AS cnt,
                SUM(margin_cost) AS total_cost,
                SUM(amount - margin_cost) AS gross_profit
            FROM high_cost
            """,
            actors["finance_all"],
        )
        assert fin_res.masked_columns_applied == []
        # ORD-N1 (650), ORD-N2 (300), ORD-S1 (2500) => cost=3450, amount=5500, profit=2050
        assert fin_res.rows == [{"cnt": 3, "total_cost": 3450.0, "gross_profit": 2050.0}]

        # System actor also sees plaintext
        sys_res = execute_semantic_sql(
            rt,
            "SELECT order_id, margin_cost FROM SqlOrder ORDER BY margin_cost DESC LIMIT 1",
            actors["system"],
        )
        assert sys_res.rows == [{"order_id": "ORD-S1", "margin_cost": 2500.0}]


# ---------------------------------------------------------------------------
# 4. Read-Only & Injection Red Tests (Zero Mutation)
# ---------------------------------------------------------------------------
def test_readonly_and_injection_hard_rejection() -> None:
    spec = _build_sql_test_spec()
    actors = _actors()
    with OntologyRuntime(spec, db_path=":memory:") as rt:
        _seed_sql_runtime(rt)
        fp_before = rt.state_fingerprint()

        write_attacks = [
            "INSERT INTO SqlOrder (order_id, amount) VALUES ('HACK', 999)",
            "UPDATE SqlOrder SET amount = 0 WHERE order_id = 'ORD-N1'",
            "DELETE FROM SqlOrder",
            "DROP TABLE ontology_objects",
            "ALTER TABLE SqlOrder ADD COLUMN x TEXT",
            "CREATE TABLE evil (id INT)",
            "PRAGMA table_info(ontology_objects)",
            "ATTACH DATABASE ':memory:' AS evil",
            "SELECT * INTO evil FROM SqlOrder",
            "SELECT * FROM SqlOrder FOR UPDATE",
        ]
        for sql in write_attacks:
            with pytest.raises(InvariantError) as exc_info:
                execute_semantic_sql(rt, sql, actors["system"])
            assert exc_info.value.code == SQL_WRITE_FORBIDDEN, f"expected write block for: {sql}"

        multi_stmt_attacks = [
            "SELECT order_id FROM SqlOrder; DROP TABLE ontology_objects",
            "SELECT order_id FROM SqlOrder; SELECT account_id FROM SqlAccount",
        ]
        for sql in multi_stmt_attacks:
            with pytest.raises(InvariantError) as exc_info:
                execute_semantic_sql(rt, sql, actors["system"])
            assert exc_info.value.code == SQL_MULTI_STATEMENT_FORBIDDEN

        internal_table_attacks = [
            "SELECT * FROM ontology_objects",
            "SELECT * FROM ontology_links",
            "SELECT * FROM ontology_overlay",
            "SELECT * FROM ontology_action_runs",
            "SELECT * FROM ontology_write_gate",
            "SELECT * FROM sqlite_master",
            "SELECT * FROM pg_tables",
            "SELECT * FROM information_schema.tables",
        ]
        for sql in internal_table_attacks:
            with pytest.raises(InvariantError) as exc_info:
                execute_semantic_sql(rt, sql, actors["system"])
            assert exc_info.value.code == SQL_INTERNAL_TABLE_FORBIDDEN, f"failed on: {sql}"

        with pytest.raises(InvariantError) as exc_unk:
            execute_semantic_sql(rt, "SELECT * FROM NonExistentType", actors["system"])
        assert exc_unk.value.code == SQL_UNKNOWN_OBJECT_TYPE

        assert rt.state_fingerprint() == fp_before


def test_sql_edge_cases_antijoin_or_pushdown_selfjoin_and_enterprise_model() -> None:
    spec = _build_sql_test_spec()
    actors = _actors()
    with OntologyRuntime(spec, db_path=":memory:") as rt:
        _seed_sql_runtime(rt)

        # 1. LEFT JOIN anti-join: find orders with zero deliveries (ORD-N2)
        anti = execute_semantic_sql(
            rt,
            """
            SELECT o.order_id, o.amount
            FROM SqlOrder o
            LEFT JOIN SqlDelivery d ON d.order_id = o.order_id
            WHERE d.delivery_id IS NULL
            ORDER BY o.order_id
            """,
            actors["all_rep"],
        )
        assert anti.rows == [{"order_id": "ORD-N2", "amount": 500.0}]

        # 2. OR predicate must NOT push down a single branch (must return both confirmed & draft)
        or_res = execute_semantic_sql(
            rt,
            """
            SELECT order_id
            FROM SqlOrder
            WHERE status = 'confirmed' OR status = 'draft'
            ORDER BY order_id
            """,
            actors["all_rep"],
        )
        assert [r["order_id"] for r in or_res.rows] == ["ORD-N1", "ORD-N2", "ORD-N3", "ORD-S1"]
        assert or_res.pushdown_predicates == {}

        # 3. Self-join: BY SqlOrder is ambiguous -> blocked; BY o1 succeeds!
        with pytest.raises(InvariantError) as exc_ambig:
            execute_semantic_sql(
                rt,
                """
                SELECT SUM(o1.amount BY SqlOrder)
                FROM SqlOrder o1
                JOIN SqlOrder o2 ON o1.account_id = o2.account_id
                """,
                actors["all_rep"],
            )
        assert exc_ambig.value.code == SQL_INVALID_DEDUP_GRAIN

        self_ok = execute_semantic_sql(
            rt,
            """
            SELECT o1.account_id, SUM(o1.amount BY o1) AS dedup_amt, COUNT(*) AS pair_cnt
            FROM SqlOrder o1
            JOIN SqlOrder o2 ON o1.account_id = o2.account_id
            GROUP BY o1.account_id
            HAVING SUM(o1.amount BY o1) >= 1000
            ORDER BY dedup_amt DESC
            """,
            actors["all_rep"],
        )
        assert self_ok.rows == [
            {"account_id": "ACC-S1", "dedup_amt": 4000.0, "pair_cnt": 1},
            {"account_id": "ACC-N1", "dedup_amt": 1500.0, "pair_cnt": 4},
        ]

        # 4. CTE SELECT * taint + IS NULL / LIKE / IN / BETWEEN masked probes all blocked
        for probe_sql in (
            "WITH t AS (SELECT * FROM SqlOrder) SELECT order_id FROM t WHERE margin_cost > 0",
            "WITH t AS (SELECT * FROM SqlOrder) SELECT order_id, margin_cost FROM t ORDER BY 2",
            "SELECT order_id FROM SqlOrder WHERE margin_cost IS NOT NULL",
            "SELECT order_id FROM SqlOrder WHERE internal_note LIKE 'VIP%'",
            "SELECT order_id FROM SqlOrder WHERE margin_cost IN (300, 650)",
            "SELECT order_id FROM SqlOrder WHERE margin_cost BETWEEN 100 AND 700",
        ):
            with pytest.raises(InvariantError) as exc_m:
                execute_semantic_sql(rt, probe_sql, actors["north_rep"])
            assert exc_m.value.code == SQL_MASKED_FIELD_PREDICATE_FORBIDDEN, f"missed: {probe_sql}"

    # 5. Real 6-domain Enterprise Standard World Model smoke test
    from examples.std_enterprise_world_model import build_enterprise_standard_spec

    ent_spec = build_enterprise_standard_spec()
    with OntologyRuntime(ent_spec, db_path=":memory:") as ent_rt:
        ent_actor = Actor(actor_id="ent-cfo", role="finance_director", clearance_tags={"*"})
        ent_schema = describe_sql_schema(ent_spec, actor=ent_actor)
        ent_tables = {t["table"] for t in ent_schema["tables"]}
        assert {"BusinessParty", "O2cOrder", "P2pPurchaseOrder", "WorkCard"} <= ent_tables

        ent_res = execute_semantic_sql(
            ent_rt,
            "SELECT COUNT(*) AS cnt FROM O2cOrder",
            ent_actor,
        )
        assert ent_res.rows == [{"cnt": 0}]


# ---------------------------------------------------------------------------
# 5. MCP Server Integration (query_sql + describe_sql_schema + ScopedView)
# ---------------------------------------------------------------------------
def test_mcp_server_query_sql_enforces_pinned_actor_masking_and_scoped_view() -> None:
    spec = _build_sql_test_spec()
    actors = _actors()
    with OntologyRuntime(spec, db_path=":memory:") as rt:
        _seed_sql_runtime(rt)
        srv = OntologyMCPServer(
            rt,
            actors["north_rep"],
            view="sales_orders_only",
            enforce_view_scope=True,
        )

        # tools/list exposes query_sql & describe_sql_schema
        tools_reply = srv.handle_jsonrpc_message(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        )
        assert isinstance(tools_reply, dict)
        tool_names = {t["name"] for t in tools_reply["result"]["tools"]}
        assert {"query_sql", "describe_sql_schema"} <= tool_names

        # describe_sql_schema reflects ScopedView & actor-specific masking
        schema_reply = srv.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "describe_sql_schema", "arguments": {}},
            }
        )
        assert isinstance(schema_reply, dict) and schema_reply["result"]["isError"] is False
        schema_payload = json.loads(schema_reply["result"]["content"][0]["text"])
        table_names = {t["table"] for t in schema_payload["tables"]}
        assert table_names == {"SqlAccount", "SqlOrder"}
        order_tbl = next(t for t in schema_payload["tables"] if t["table"] == "SqlOrder")
        masked_cols = {c["name"] for c in order_tbl["columns"] if c["masked_for_actor"]}
        assert masked_cols == {"margin_cost", "internal_note"}

        # Valid scoped query with RLS & BY-Object dedup succeeds
        ok_reply = srv.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "query_sql",
                    "arguments": {
                        "sql": (
                            "SELECT a.account_id, SUM(o.amount BY o) AS total "
                            "FROM SqlAccount a JOIN SqlOrder o ON o.account_id = a.account_id "
                            "GROUP BY a.account_id ORDER BY total DESC"
                        )
                    },
                },
            }
        )
        assert isinstance(ok_reply, dict) and ok_reply["result"]["isError"] is False
        ok_payload = json.loads(ok_reply["result"]["content"][0]["text"])
        # Only North accounts visible!
        assert ok_payload["rows"] == [
            {"account_id": "ACC-N1", "total": 1500.0},
            {"account_id": "ACC-N2", "total": 200.0},
        ]

        # Out-of-scope table (SqlDelivery) is rejected with PermissionDeniedError
        scope_reply = srv.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "query_sql",
                    "arguments": {"sql": "SELECT * FROM SqlDelivery"},
                },
            }
        )
        assert isinstance(scope_reply, dict) and scope_reply["result"]["isError"] is True
        scope_err = json.loads(scope_reply["result"]["content"][0]["text"])
        assert scope_err["error_type"] == "PermissionDeniedError"

        # Masked column predicate side-channel returns structured isError=True
        mask_reply = srv.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "query_sql",
                    "arguments": {"sql": "SELECT SUM(margin_cost) FROM SqlOrder"},
                },
            }
        )
        assert isinstance(mask_reply, dict) and mask_reply["result"]["isError"] is True
        mask_err = json.loads(mask_reply["result"]["content"][0]["text"])
        assert mask_err["code"] == SQL_MASKED_FIELD_PREDICATE_FORBIDDEN

        # Direct helper check: ScopedView outside MCP also raises PermissionDeniedError
        with pytest.raises(PermissionDeniedError):
            execute_semantic_sql(
                rt,
                "SELECT * FROM SqlDelivery",
                actors["north_rep"],
                view="sales_orders_only",
            )


# ---------------------------------------------------------------------------
# 6. Live PostgreSQL 16 Parity + Safe Pushdown Verification
# ---------------------------------------------------------------------------
def _pg_available() -> bool:
    try:
        import psycopg

        with psycopg.connect(PG_TEST_DSN, connect_timeout=2) as conn:
            conn.execute("SELECT 1")
        return True
    except Exception:
        return False


@pytest.mark.skipif(not _pg_available(), reason="Live PostgreSQL 16 not reachable on PG_TEST_DSN")
def test_live_pg16_sql_shell_parity_dedup_rls_masking_and_pushdown() -> None:
    import psycopg
    from open_ontology.postgres_backend import open_postgres_runtime

    schema_name = f"oo_sql_shell_{uuid.uuid4().hex[:10]}"
    spec = _build_sql_test_spec()
    actors = _actors()

    with psycopg.connect(PG_TEST_DSN, autocommit=True) as admin:
        admin.execute(f'CREATE SCHEMA "{schema_name}"')

    try:
        with open_postgres_runtime(
            spec, PG_TEST_DSN, schema_name=schema_name, world_mode="standalone"
        ) as pg_rt, OntologyRuntime(spec, db_path=":memory:") as sq_rt:
            _seed_sql_runtime(pg_rt)
            _seed_sql_runtime(sq_rt)
            fp_before = pg_rt.state_fingerprint()

            # 1. Exact SQLite <-> PG16 parity on fan-out BY-Object dedup + safe pushdown
            query = """
            SELECT
                a.account_id,
                SUM(o.amount BY o) AS order_total,
                COUNT(BY o) AS order_cnt,
                COUNT(d.delivery_id) AS deliv_cnt
            FROM SqlAccount a
            JOIN SqlOrder o ON o.account_id = a.account_id
            LEFT JOIN SqlDelivery d ON d.order_id = o.order_id
            WHERE o.status = 'confirmed'
            GROUP BY a.account_id
            ORDER BY order_total DESC
            """
            pg_res = execute_semantic_sql(pg_rt, query, actors["all_rep"])
            sq_res = execute_semantic_sql(sq_rt, query, actors["all_rep"])

            assert pg_res.rows == sq_res.rows == [
                {"account_id": "ACC-S1", "order_total": 4000.0, "order_cnt": 1, "deliv_cnt": 2},
                {"account_id": "ACC-N1", "order_total": 1500.0, "order_cnt": 2, "deliv_cnt": 3},
            ]
            # Non-masked status='confirmed' pushed straight down to PG16 JSONB expression index!
            assert pg_res.pushdown_predicates == {"SqlOrder": {"status": "confirmed"}}

            # 2. RLS + Masking + Anti-Side-Channel on PG16
            pg_north = execute_semantic_sql(
                pg_rt,
                "SELECT order_id, margin_cost FROM SqlOrder WHERE region = 'north' ORDER BY order_id",
                actors["north_rep"],
            )
            assert pg_north.rows == [
                {"order_id": "ORD-N1", "margin_cost": 0.0},
                {"order_id": "ORD-N2", "margin_cost": 0.0},
                {"order_id": "ORD-N3", "margin_cost": 0.0},
            ]
            assert pg_north.masked_columns_applied == ["SqlOrder.margin_cost"]

            with pytest.raises(InvariantError) as exc_side:
                execute_semantic_sql(
                    pg_rt,
                    "SELECT order_id FROM SqlOrder WHERE margin_cost > 100",
                    actors["north_rep"],
                )
            assert exc_side.value.code == SQL_MASKED_FIELD_PREDICATE_FORBIDDEN

            # 3. Authorized finance role queries plaintext on PG16
            pg_fin = execute_semantic_sql(
                pg_rt,
                "SELECT SUM(o.margin_cost BY o) AS total_margin FROM SqlOrder o LEFT JOIN SqlDelivery d ON d.order_id = o.order_id WHERE o.status = 'confirmed'",
                actors["finance_all"],
            )
            assert pg_fin.rows == [{"total_margin": 3450.0}]

            # 4. Internal table & write attack blocked on PG16 with zero mutation
            with pytest.raises(InvariantError) as exc_pg_tbl:
                execute_semantic_sql(pg_rt, "SELECT * FROM pg_tables", actors["system"])
            assert exc_pg_tbl.value.code == SQL_INTERNAL_TABLE_FORBIDDEN

            assert pg_rt.state_fingerprint() == fp_before
    finally:
        with psycopg.connect(PG_TEST_DSN, autocommit=True) as admin:
            admin.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')
