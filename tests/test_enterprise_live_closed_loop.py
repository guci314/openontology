"""Section 5.3 End-to-End Acceptance Suite: Live WeCom/Feishu Org-Tree + HTTP Gateway + MCP SQL + Coupled ERP on SQLite & PG16.

Exercises the complete enterprise high-frequency production closed loop over real HTTP sockets:
1. Live HTTP full-tree pull from WeCom & Feishu Contact APIs -> atomic ``OrgDirectory.replace_snapshot``
   + H2R ontology reconciliation + zero-corruption cycle rollback.
2. Live Bearer-authenticated Streamable HTTP MCP ``query_sql`` & Gateway ``/api/query/sql``
   with plant-level RLS, masked ``x_cost_floor`` anti-side-channel gate, and ``SUM(po.amount_total BY po)`` dedup.
3. High-frequency small-PO ``AUTO_COMMITTED`` burst through coupled ``DeviceDriverRegistry``
   (independent ERP ``actuate`` + ``observe`` homomorphic settlement).
4. Mid-flight live offboarding webhook (WeCom ``delete_user``) -> atomic ``OrgDirectory.apply_delta``
   + governed H2R ``offboard_employee`` revoking active ``AuthorityMandate`` in one transaction
   -> instant MCP/SQL Bearer revocation + stale IM approval callback rejection (zero restart!).
5. Live promotion webhook (Feishu ``contact.user.created_v3``) -> instant RLS grant + signed HTTP
   approval callback -> coupled ERP confirmation + WorkCard completion + persistent anti-replay across restart.
6. Concurrent external ERP drift between $t_0$ card issue and $t_1$ manager click -> independent
   ``observe()`` catches mismatch (``DEVICE_STATE_MISMATCH``), zero false commit, WorkCard preserved.
"""

from __future__ import annotations

from contextlib import contextmanager
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import threading
import time
from typing import Any, Iterator, Mapping
import urllib.error
import urllib.request
import uuid

import psycopg
import pytest

from open_ontology import Actor, OntologyRuntime
from open_ontology.mcp_server import OntologyMCPServer, start_mcp_http_server
from open_ontology.org_authority import (
    AUTHORITY_ORG_SCOPE_DENIED,
    CALLBACK_REPLAY_DETECTED,
    ORG_CYCLE_DETECTED,
    ORG_MEMBER_INACTIVE,
    AuthorityTier,
    OrgDirectory,
    TieredAuthorityPolicy,
    hash_auth_token,
)
from open_ontology.postgres_backend import open_postgres_runtime
from open_ontology.settlement import DEVICE_STATE_MISMATCH
from open_ontology.sql_shell import SQL_MASKED_FIELD_PREDICATE_FORBIDDEN

from examples.cn_org_workcard_bridge import (
    CallbackSecurityError,
    CnOrgWorkCardBridge,
    FeishuOrgApiClient,
    WeComOrgApiClient,
    scope_value_from_tag,
    sign_callback,
)
from examples.live_enterprise_closed_loop import (
    CoupledHrDirectoryLedger,
    CoupledProductionErpLedger,
    EnterpriseClosedLoopGateway,
    build_coupled_enterprise_bus,
    build_enterprise_closed_loop_spec,
    make_http_card_dispatcher,
    start_closed_loop_gateway,
)

PG_DSN = os.environ.get(
    "OPEN_ONTOLOGY_PG_DSN",
    "postgresql://open_ontology:open_ontology_dev@127.0.0.1:15432/open_ontology",
)

ROLE_MAPPING: dict[str, str] = {
    "财务总监": "finance_director",
    "采购部长": "procurement_manager",
    "采购专员": "buyer",
}


# ---------------------------------------------------------------------------
# Real local HTTP Mock WeCom & Feishu OpenAPI + Outbound Card Webhook Server
# ---------------------------------------------------------------------------
class _MockImPlatformState:
    def __init__(self) -> None:
        self.received_cards: list[dict[str, Any]] = []
        self.wecom_depts = {
            "errcode": 0,
            "errmsg": "ok",
            "department": [
                {"id": 100, "name": "华北特钢集团", "parentid": 0, "unit_kind": "group"},
                {"id": 110, "name": "一分厂", "parentid": 100, "unit_kind": "plant"},
                {"id": 111, "name": "一分厂采购组", "parentid": 110, "unit_kind": "team"},
                {"id": 120, "name": "二分厂", "parentid": 100, "unit_kind": "plant"},
                {"id": 121, "name": "二分厂采购组", "parentid": 120, "unit_kind": "team"},
            ],
        }
        self.wecom_users = {
            "errcode": 0,
            "errmsg": "ok",
            "userlist": [
                {"userid": "u_cfo", "name": "陈总监", "department": [100], "position": "集团财务总监", "status": 1},
                {"userid": "u_p1_mgr", "name": "王部长", "department": [110], "position": "一分厂采购部长", "status": 1},
                {"userid": "u_p1_buyer", "name": "张采购", "department": [111], "position": "采购专员", "status": 1},
                {"userid": "u_p2_mgr", "name": "李部长", "department": [120], "position": "二分厂采购部长", "status": 1},
                {"userid": "u_p2_buyer", "name": "赵采购", "department": [121], "position": "采购专员", "status": 1},
            ],
        }
        self.feishu_depts = {
            "code": 0,
            "data": {
                "items": [
                    {"open_department_id": "100", "name": "华北特钢集团", "parent_department_id": "0", "unit_kind": "group"},
                    {"open_department_id": "110", "name": "一分厂", "parent_department_id": "100", "unit_kind": "plant"},
                    {"open_department_id": "111", "name": "一分厂采购组", "parent_department_id": "110", "unit_kind": "team"},
                    {"open_department_id": "120", "name": "二分厂", "parent_department_id": "100", "unit_kind": "plant"},
                    {"open_department_id": "121", "name": "二分厂采购组", "parent_department_id": "120", "unit_kind": "team"},
                ]
            },
        }
        self.feishu_users = {
            "code": 0,
            "data": {
                "items": [
                    {"open_id": "u_cfo", "name": "陈总监", "department_ids": ["100"], "job_title": "集团财务总监", "status": {"is_activated": True}},
                    {"open_id": "u_p1_mgr_new", "name": "周新部长", "department_ids": ["110"], "job_title": "一分厂采购部长", "status": {"is_activated": True}},
                    {"open_id": "u_p1_buyer", "name": "张采购", "department_ids": ["111"], "job_title": "采购专员", "status": {"is_activated": True}},
                    {"open_id": "u_p2_mgr", "name": "李部长", "department_ids": ["120"], "job_title": "二分厂采购部长", "status": {"is_activated": True}},
                    {"open_id": "u_p2_buyer", "name": "赵采购", "department_ids": ["121"], "job_title": "采购专员", "status": {"is_activated": True}},
                ]
            },
        }


@contextmanager
def _start_mock_im_server() -> Iterator[tuple[str, _MockImPlatformState]]:
    state = _MockImPlatformState()

    class _Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send(self, code: int, payload: Any) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path == "/cgi-bin/gettoken":
                self._send(200, {"errcode": 0, "errmsg": "ok", "access_token": "wecom-live-tok"})
            elif path == "/cgi-bin/department/list":
                self._send(200, state.wecom_depts)
            elif path == "/cgi-bin/user/list":
                self._send(200, state.wecom_users)
            elif path == "/open-apis/contact/v3/departments":
                self._send(200, state.feishu_depts)
            elif path == "/open-apis/contact/v3/users":
                self._send(200, state.feishu_users)
            else:
                self._send(404, {"error": path})

        def do_POST(self) -> None:
            path = self.path.split("?", 1)[0]
            clen = int(self.headers.get("Content-Length") or "0")
            raw = self.rfile.read(clen) if clen > 0 else b"{}"
            body = json.loads(raw.decode("utf-8"))
            if path == "/open-apis/auth/v3/tenant_access_token/internal":
                self._send(200, {"code": 0, "tenant_access_token": "feishu-live-tok"})
            elif path == "/webhook/im-cards":
                state.received_cards.append(body)
                self._send(200, {"ok": True, "received": len(state.received_cards)})
            else:
                self._send(404, {"error": path})

    class _ReusableServer(ThreadingHTTPServer):
        allow_reuse_address = True

    srv = _ReusableServer(("127.0.0.1", 0), _Handler)
    port = int(srv.server_address[1])
    thr = threading.Thread(target=srv.serve_forever, daemon=True)
    thr.start()
    try:
        yield f"http://127.0.0.1:{port}", state
    finally:
        srv.shutdown()
        srv.server_close()
        thr.join(timeout=5.0)


def _http_call(
    url: str,
    *,
    method: str = "POST",
    body: Any = None,
    raw_bytes: bytes | None = None,
    headers: Mapping[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    hdrs = dict(headers or {})
    data = raw_bytes
    if data is None and body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def _default_policy() -> TieredAuthorityPolicy:
    return TieredAuthorityPolicy(
        tiers=(
            AuthorityTier(
                tier_id="TIER_1_AUTO",
                min_amount=0.0,
                max_amount=100_000.0,
                mode="AUTO",
                required_approver_role=None,
            ),
            AuthorityTier(
                tier_id="TIER_2_PLANT_MGR",
                min_amount=100_000.01,
                max_amount=500_000.0,
                mode="ESCALATE",
                required_approver_role="procurement_manager",
                require_covering_org_scope=True,
            ),
            AuthorityTier(
                tier_id="TIER_3_GROUP_CFO",
                min_amount=500_000.01,
                max_amount=None,
                mode="ESCALATE",
                required_approver_role="finance_director",
                require_covering_org_scope=True,
            ),
        )
    )


def _pg_available() -> bool:
    try:
        with psycopg.connect(PG_DSN, connect_timeout=2) as conn:
            conn.execute("SELECT 1")
        return True
    except Exception:
        return False


@contextmanager
def _open_coupled_runtime(backend: str, spec: Any, bus_bridge: Any) -> Iterator[OntologyRuntime]:
    if backend == "sqlite":
        rt = OntologyRuntime(spec, db_path=":memory:", world_mode="coupled", source_bridge=bus_bridge)
        try:
            yield rt
        finally:
            rt.close()
        return

    if not _pg_available():
        pytest.skip("Live PostgreSQL 16 not reachable")
    schema = f"s53_loop_{uuid.uuid4().hex[:8]}"
    rt = open_postgres_runtime(
        spec,
        PG_DSN,
        schema_name=schema,
        world_mode="coupled",
        source_bridge=bus_bridge,
    )
    try:
        yield rt
    finally:
        rt.close()
        with psycopg.connect(PG_DSN, autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')


def _seed_production_orders(
    rt: OntologyRuntime,
    erp_ledger: CoupledProductionErpLedger,
    directory: OrgDirectory,
) -> None:
    ent_cls = rt.spec.get_object_type("AccountingEntity")
    pty_cls = rt.spec.get_object_type("BusinessParty")
    sup_cls = rt.spec.get_object_type("P2pSupplierProfile")
    po_cls = rt.spec.get_object_type("P2pPurchaseOrder")
    rcpt_cls = rt.spec.get_object_type("P2pGoodsReceipt")

    rt.put_object(ent_cls(entity_id="ENT-HB", name="华北特钢集团", base_currency="CNY"))
    rt.put_object(pty_cls(party_id="PTY-SUP-01", legal_name="唐山矿业", tax_id="91130200MA0001"))
    rt.put_object(
        sup_cls(
            profile_id="SUP-01",
            party="PTY-SUP-01",
            accounting_entity="ENT-HB",
            payment_terms="NET30",
            status="active",
        )
    )

    p1_org = scope_value_from_tag(directory.get_unit("111").scope_tag)
    p2_org = scope_value_from_tag(directory.get_unit("121").scope_tag)

    orders = [
        # Plant 1 small POs (AUTO <= 100k)
        ("PO-P1-AUTO-1", "PO-2026-001", p1_org, 20.0, 2000.0, 40_000.0, 32_000.0),
        ("PO-P1-AUTO-2", "PO-2026-002", p1_org, 30.0, 2000.0, 60_000.0, 48_000.0),
        # Plant 1 escalated PO (260k -> Plant Manager approval -> live offboard + replacement test)
        ("PO-P1-ESC-1", "PO-2026-003", p1_org, 130.0, 2000.0, 260_000.0, 210_000.0),
        # Plant 1 escalated PO for $t_1$ concurrent external ERP drift test (280k)
        ("PO-P1-DRIFT-1", "PO-2026-004", p1_org, 140.0, 2000.0, 280_000.0, 225_000.0),
        # Plant 2 PO (RLS isolated from Plant 1)
        ("PO-P2-ONLY-1", "PO-2026-005", p2_org, 50.0, 2000.0, 100_000.0, 81_000.0),
    ]
    for po_id, po_num, org_val, qty, price, amt, cost_floor in orders:
        po = po_cls(
            po_id=po_id,
            po_number=po_num,
            supplier="SUP-01",
            accounting_entity="ENT-HB",
            ordered_qty=qty,
            unit_price=price,
            amount_total=amt,
            status="draft",
            org=org_val,
            x_cost_floor=cost_floor,
        )
        rt.put_object(po)
        erp_ledger.seed_po(po_id, po.source_properties())

    # Add 2 receipts on PO-P1-AUTO-1 to prove SQL BY-Object fan-out dedup on real P2P schema!
    rt.put_object(
        rcpt_cls(
            receipt_id="RCPT-001A",
            purchase_order="PO-P1-AUTO-1",
            expected_qty=10.0,
            received_qty=10.0,
            inspection_status="passed",
            status="completed",
        )
    )
    rt.put_object(
        rcpt_cls(
            receipt_id="RCPT-001B",
            purchase_order="PO-P1-AUTO-1",
            expected_qty=10.0,
            received_qty=10.0,
            inspection_status="passed",
            status="completed",
        )
    )


# ---------------------------------------------------------------------------
# Full Live Production Closed Loop Test (Parameterized: SQLite & Live PG16)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("backend", ["sqlite", "postgres"])
def test_live_enterprise_high_frequency_closed_loop(backend: str, tmp_path: Path) -> None:
    spec = build_enterprise_closed_loop_spec()
    erp_ledger = CoupledProductionErpLedger()
    hr_ledger = CoupledHrDirectoryLedger()
    bus = build_coupled_enterprise_bus(erp_ledger, hr_ledger)
    directory = OrgDirectory()
    policy = _default_policy()

    tokens = {
        "u_cfo": "live-tok-cfo-001",
        "u_p1_mgr": "live-tok-p1-mgr-002",
        "u_p1_buyer": "live-tok-p1-buyer-003",
        "u_p2_mgr": "live-tok-p2-mgr-004",
        "u_p2_buyer": "live-tok-p2-buyer-005",
        "u_p1_mgr_new": "live-tok-p1-mgr-new-006",
    }
    token_hashes = {uid: hash_auth_token(tok) for uid, tok in tokens.items()}
    secrets = {"wecom": "sec-wecom-prod-xyz", "feishu": "sec-feishu-prod-abc"}
    nonce_file = tmp_path / f"nonces_{backend}.jsonl"

    with _start_mock_im_server() as (im_url, im_state), _open_coupled_runtime(
        backend, spec, bus.as_source_bridge()
    ) as rt:
        rt.put_object(
            rt.spec.get_object_type("AccountingEntity")(
                entity_id="ENT-HB", name="华北特钢集团", base_currency="CNY"
            )
        )
        wecom_client = WeComOrgApiClient(
            corp_id="ww-test", corp_secret="sec-test", base_url=im_url
        )
        feishu_client = FeishuOrgApiClient(
            app_id="cli-test", app_secret="sec-test", base_url=im_url
        )
        gateway = EnterpriseClosedLoopGateway(
            runtime=rt,
            directory=directory,
            policy=policy,
            role_mapping=ROLE_MAPPING,
            callback_secrets=secrets,
            accounting_entity_id="ENT-HB",
            wecom_client=wecom_client,
            feishu_client=feishu_client,
            token_hashes=token_hashes,
            nonce_store_path=nonce_file,
            card_dispatcher=make_http_card_dispatcher(f"{im_url}/webhook/im-cards"),
        )
        mcp_server = OntologyMCPServer(
            rt,
            Actor(actor_id="unauth-fallback", role="buyer", clearance_tags=set()),
            actor_resolver=directory.build_mcp_actor_resolver(),
        )

        with start_closed_loop_gateway(gateway) as gw, start_mcp_http_server(
            mcp_server, host="127.0.0.1", port=0
        ) as mcp_hdl:
            # ---------------------------------------------------------------
            # 1. Live HTTP WeCom full org-tree pull -> OrgDirectory + H2R
            # ---------------------------------------------------------------
            st_pull, pull_res = _http_call(f"{gw.base_url}/api/im/org-pull/wecom", body={})
            assert st_pull == 200 and pull_res["ok"] is True
            assert len(pull_res["org_diff"]["added_units"]) == 5
            assert len(pull_res["org_diff"]["added_members"]) == 5
            assert len(pull_res["h2r_reconciliation"]["synced_departments"]) == 5
            assert len(pull_res["h2r_reconciliation"]["synced_employees"]) == 5

            sys_actor = Actor(actor_id="sync-admin", role="admin", clearance_tags={"*"})
            hr_ledger.mirror_from_runtime(rt, sys_actor)
            _seed_production_orders(rt, erp_ledger, directory)

            # Grant an active H2R AuthorityMandate from CFO to u_p1_mgr (will auto-revoke on live offboarding!)
            rt.submit_action(
                "RUN-GRANT-MND-01",
                "grant_authority_mandate",
                {
                    "mandate_id": "MND-P1-001",
                    "grantor_id": "EMP-u_cfo",
                    "grantee_id": "EMP-u_p1_mgr",
                    "role_name": "finance_director",
                    "ceiling_cents": 50_000_000,
                    "scope_tag": "org:dept-110",
                },
                Actor(actor_id="u_cfo", role="finance_director", clearance_tags={"*"}),
            )
            assert rt.get_object("AuthorityMandate", "MND-P1-001", sys_actor).status == "active"

            # Corrupted cyclic org-tree webhook must fail closed (HTTP 409) with ZERO live corruption
            ver_before_cycle = directory.snapshot_version
            bad_cycle_bytes = json.dumps(
                {"ChangeType": "update_party", "Id": 100, "ParentId": 110, "Name": "Cyclic"}
            ).encode("utf-8")
            ts_now = int(time.time())
            bad_sig = sign_callback(bad_cycle_bytes, ts_now, "nonce-cycle-01", secrets["wecom"])
            st_cyc, cyc_err = _http_call(
                f"{gw.base_url}/api/im/org-sync/wecom",
                raw_bytes=bad_cycle_bytes,
                headers={
                    "Content-Type": "application/json",
                    "X-IM-Signature": bad_sig,
                    "X-IM-Timestamp": str(ts_now),
                    "X-IM-Nonce": "nonce-cycle-01",
                },
            )
            assert st_cyc == 409 and cyc_err["code"] == ORG_CYCLE_DETECTED
            assert directory.snapshot_version == ver_before_cycle

            # ---------------------------------------------------------------
            # 2. Live MCP Streamable HTTP query_sql: RLS + BY-Object dedup + masking side-channel
            # ---------------------------------------------------------------
            dedup_sql = """
            SELECT
                COUNT(BY po) AS po_cnt,
                SUM(po.amount_total) AS naive_inflated_sum,
                SUM(po.amount_total BY po) AS exact_po_sum,
                COUNT(r.receipt_id) AS receipt_cnt
            FROM P2pPurchaseOrder po
            LEFT JOIN P2pGoodsReceipt r ON r.purchase_order = po.po_id
            """
            st_mcp1, mcp_p1 = _http_call(
                f"http://{mcp_hdl.host}:{mcp_hdl.port}/mcp",
                body={
                    "jsonrpc": "2.0",
                    "id": 10,
                    "method": "tools/call",
                    "params": {"name": "query_sql", "arguments": {"sql": dedup_sql}},
                },
                headers={"Authorization": f"Bearer {tokens['u_p1_buyer']}"},
            )
            assert st_mcp1 == 200 and mcp_p1["result"]["isError"] is False
            p1_sql_data = json.loads(mcp_p1["result"]["content"][0]["text"])
            # Plant 1 has 4 POs (40k + 60k + 260k + 280k = 640k); PO-P1-AUTO-1 has 2 receipts -> naive=680k, exact=640k!
            assert p1_sql_data["rows"] == [
                {
                    "po_cnt": 4,
                    "naive_inflated_sum": 680_000.0,
                    "exact_po_sum": 640_000.0,
                    "receipt_cnt": 2,
                }
            ]

            # Plant 2 buyer sees ONLY Plant 2's 100k PO!
            st_sql2, gw_p2 = _http_call(
                f"{gw.base_url}/api/query/sql",
                body={"sql": dedup_sql},
                headers={"Authorization": f"Bearer {tokens['u_p2_buyer']}"},
            )
            assert st_sql2 == 200 and gw_p2["rows"] == [
                {
                    "po_cnt": 1,
                    "naive_inflated_sum": 100_000.0,
                    "exact_po_sum": 100_000.0,
                    "receipt_cnt": 0,
                }
            ]

            # Masked x_cost_floor: buyer blocked on WHERE probe; CFO sees plaintext!
            st_side, side_err = _http_call(
                f"{gw.base_url}/api/query/sql",
                body={"sql": "SELECT po_id FROM P2pPurchaseOrder WHERE x_cost_floor > 10000"},
                headers={"Authorization": f"Bearer {tokens['u_p1_buyer']}"},
            )
            assert st_side == 409 and side_err["code"] == SQL_MASKED_FIELD_PREDICATE_FORBIDDEN

            st_cfo, cfo_sql = _http_call(
                f"{gw.base_url}/api/query/sql",
                body={"sql": "SELECT SUM(po.x_cost_floor BY po) AS total_floor FROM P2pPurchaseOrder po"},
                headers={"Authorization": f"Bearer {tokens['u_cfo']}"},
            )
            assert st_cfo == 200 and cfo_sql["rows"] == [{"total_floor": 596_000.0}]

            # ---------------------------------------------------------------
            # 3. High-frequency AUTO burst through Coupled ERP Device
            # ---------------------------------------------------------------
            for idx, (po_id, amt) in enumerate(
                [("PO-P1-AUTO-1", 40_000.0), ("PO-P1-AUTO-2", 60_000.0)], start=1
            ):
                st_auto, auto_res = _http_call(
                    f"{gw.base_url}/api/actions/governed-submit",
                    body={
                        "target_unit_id": "111",
                        "run_id": f"RUN-AUTO-{backend}-{idx}",
                        "action": "confirm_p2p_order",
                        "params": {"po_id": po_id},
                        "target_object_type": "P2pPurchaseOrder",
                        "target_object_id": po_id,
                        "amount": amt,
                    },
                    headers={"Authorization": f"Bearer {tokens['u_p1_buyer']}"},
                )
                assert st_auto == 200 and auto_res["outcome"] == "AUTO_COMMITTED"
                assert erp_ledger.purchase_orders[po_id]["status"] == "confirmed"

            # Verify confirmed spend immediately via SQL shell (and non-masked status pushdown!)
            st_conf, conf_sql = _http_call(
                f"{gw.base_url}/api/query/sql",
                body={
                    "sql": (
                        "SELECT SUM(po.amount_total BY po) AS confirmed_amt, COUNT(BY po) AS cnt "
                        "FROM P2pPurchaseOrder po LEFT JOIN P2pGoodsReceipt r ON r.purchase_order = po.po_id "
                        "WHERE po.status = 'confirmed'"
                    )
                },
                headers={"Authorization": f"Bearer {tokens['u_p1_buyer']}"},
            )
            assert st_conf == 200
            assert conf_sql["rows"] == [{"confirmed_amt": 100_000.0, "cnt": 2}]
            assert conf_sql["pushdown_predicates"] == {"P2pPurchaseOrder": {"status": "confirmed"}}

            # ---------------------------------------------------------------
            # 4. Large PO escalates -> real HTTP card push -> Mid-flight offboarding revokes EVERYTHING!
            # ---------------------------------------------------------------
            st_esc, esc_res = _http_call(
                f"{gw.base_url}/api/actions/governed-submit",
                body={
                    "target_unit_id": "111",
                    "run_id": f"RUN-ESC-{backend}-1",
                    "action": "confirm_p2p_order",
                    "params": {"po_id": "PO-P1-ESC-1"},
                    "target_object_type": "P2pPurchaseOrder",
                    "target_object_id": "PO-P1-ESC-1",
                    "amount": 260_000.0,
                    "card_id": "WC-LIVE-260K",
                },
                headers={"Authorization": f"Bearer {tokens['u_p1_buyer']}"},
            )
            assert st_esc == 200 and esc_res["outcome"] == "ESCALATED_WORK_CARD"
            assert esc_res["card_id"] == "WC-LIVE-260K"
            # Verify BOTH Feishu & WeCom cards were pushed live over HTTP to the IM receiver!
            assert len(im_state.received_cards) == 2
            assert {c["platform"] for c in im_state.received_cards} == {"feishu", "wecom"}

            # Mid-flight: WeCom pushes signed delete_user webhook offboarding u_p1_mgr!
            offboard_bytes = json.dumps(
                {"ChangeType": "delete_user", "UserID": "u_p1_mgr"}
            ).encode("utf-8")
            ts_off = int(time.time())
            sig_off = sign_callback(offboard_bytes, ts_off, "nonce-offboard-01", secrets["wecom"])
            st_off, off_res = _http_call(
                f"{gw.base_url}/api/im/org-sync/wecom",
                raw_bytes=offboard_bytes,
                headers={
                    "Content-Type": "application/json",
                    "X-IM-Signature": sig_off,
                    "X-IM-Timestamp": str(ts_off),
                    "X-IM-Nonce": "nonce-offboard-01",
                },
            )
            assert st_off == 200 and off_res["ok"] is True
            assert "u_p1_mgr" in off_res["org_diff"]["revoked_actor_ids"]
            assert "EMP-u_p1_mgr" in off_res["h2r_reconciliation"]["offboarded_employees"]
            assert "MND-P1-001" in off_res["h2r_reconciliation"]["revoked_mandates"]
            # H2R AuthorityMandate was atomically revoked in the SAME transaction!
            assert rt.get_object("AuthorityMandate", "MND-P1-001", sys_actor).status == "revoked"

            # Offboarded manager's Bearer token IMMEDIATELY rejected on BOTH Gateway SQL & MCP HTTP!
            st_rev_sql, rev_sql = _http_call(
                f"{gw.base_url}/api/query/sql",
                body={"sql": "SELECT COUNT(*) FROM P2pPurchaseOrder"},
                headers={"Authorization": f"Bearer {tokens['u_p1_mgr']}"},
            )
            assert st_rev_sql == 403 and rev_sql["code"] == ORG_MEMBER_INACTIVE

            st_rev_mcp, rev_mcp = _http_call(
                f"http://{mcp_hdl.host}:{mcp_hdl.port}/mcp",
                body={
                    "jsonrpc": "2.0",
                    "id": 99,
                    "method": "tools/call",
                    "params": {"name": "query_sql", "arguments": {"sql": "SELECT COUNT(*) FROM P2pPurchaseOrder"}},
                },
                headers={"Authorization": f"Bearer {tokens['u_p1_mgr']}"},
            )
            assert st_rev_mcp == 200 and rev_mcp["error"]["data"]["code"] == ORG_MEMBER_INACTIVE

            # Offboarded manager clicking Approve on the stale IM card is REJECTED!
            stale_cb = json.dumps(
                {"open_id": "u_p1_mgr", "action": {"value": {"card_id": "WC-LIVE-260K", "decision": "APPROVE"}}}
            ).encode("utf-8")
            ts_cb1 = int(time.time())
            sig_cb1 = sign_callback(stale_cb, ts_cb1, "nonce-stale-cb-01", secrets["feishu"])
            st_stale, stale_res = _http_call(
                f"{gw.base_url}/api/im/callback/feishu",
                raw_bytes=stale_cb,
                headers={
                    "Content-Type": "application/json",
                    "X-IM-Signature": sig_cb1,
                    "X-IM-Timestamp": str(ts_cb1),
                    "X-IM-Nonce": "nonce-stale-cb-01",
                },
            )
            assert st_stale == 403 and stale_res["code"] == ORG_MEMBER_INACTIVE
            assert erp_ledger.purchase_orders["PO-P1-ESC-1"]["status"] == "draft"

            # Cross-plant Plant 2 manager attempting to approve Plant 1 card -> AUTHORITY_ORG_SCOPE_DENIED!
            p2_cb = json.dumps(
                {"open_id": "u_p2_mgr", "action": {"value": {"card_id": "WC-LIVE-260K", "decision": "APPROVE"}}}
            ).encode("utf-8")
            ts_p2 = int(time.time())
            sig_p2 = sign_callback(p2_cb, ts_p2, "nonce-cross-plant-01", secrets["feishu"])
            st_xp, xp_res = _http_call(
                f"{gw.base_url}/api/im/callback/feishu",
                raw_bytes=p2_cb,
                headers={
                    "Content-Type": "application/json",
                    "X-IM-Signature": sig_p2,
                    "X-IM-Timestamp": str(ts_p2),
                    "X-IM-Nonce": "nonce-cross-plant-01",
                },
            )
            assert st_xp == 403 and xp_res["code"] == AUTHORITY_ORG_SCOPE_DENIED

            # ---------------------------------------------------------------
            # 5. Live Feishu incremental webhook promotes new Plant 1 Manager -> dynamic settlement + persistent anti-replay
            # ---------------------------------------------------------------
            promote_bytes = json.dumps(
                {
                    "header": {"event_type": "contact.user.created_v3"},
                    "event": {
                        "object": {
                            "open_id": "u_p1_mgr_new",
                            "name": "周新部长",
                            "department_ids": ["110"],
                            "job_title": "一分厂采购部长",
                            "status": {"is_activated": True},
                        }
                    },
                }
            ).encode("utf-8")
            ts_pr = int(time.time())
            sig_pr = sign_callback(promote_bytes, ts_pr, "nonce-promote-01", secrets["feishu"])
            st_pr, pr_res = _http_call(
                f"{gw.base_url}/api/im/org-sync/feishu",
                raw_bytes=promote_bytes,
                headers={
                    "Content-Type": "application/json",
                    "X-IM-Signature": sig_pr,
                    "X-IM-Timestamp": str(ts_pr),
                    "X-IM-Nonce": "nonce-promote-01",
                },
            )
            assert st_pr == 200 and "u_p1_mgr_new" in pr_res["org_diff"]["added_members"]

            # New manager immediately gains Plant 1 RLS via MCP Bearer token!
            st_new_sql, new_sql = _http_call(
                f"{gw.base_url}/api/query/sql",
                body={"sql": "SELECT COUNT(BY po) AS cnt FROM P2pPurchaseOrder po"},
                headers={"Authorization": f"Bearer {tokens['u_p1_mgr_new']}"},
            )
            assert st_new_sql == 200 and new_sql["rows"] == [{"cnt": 4}]

            # New manager signs approval callback -> settles coupled ERP PO + completes WorkCard!
            ok_cb = json.dumps(
                {"open_id": "u_p1_mgr_new", "action": {"value": {"card_id": "WC-LIVE-260K", "decision": "APPROVE"}}}
            ).encode("utf-8")
            ts_ok = int(time.time())
            sig_ok = sign_callback(ok_cb, ts_ok, "nonce-approve-live-01", secrets["feishu"])
            st_ok, ok_res = _http_call(
                f"{gw.base_url}/api/im/callback/feishu",
                raw_bytes=ok_cb,
                headers={
                    "Content-Type": "application/json",
                    "X-IM-Signature": sig_ok,
                    "X-IM-Timestamp": str(ts_ok),
                    "X-IM-Nonce": "nonce-approve-live-01",
                },
            )
            assert st_ok == 200 and ok_res["outcome"] == "APPROVED_AND_SETTLED"
            assert erp_ledger.purchase_orders["PO-P1-ESC-1"]["status"] == "confirmed"
            assert rt.get_object("P2pPurchaseOrder", "PO-P1-ESC-1", sys_actor).status == "confirmed"
            assert rt.get_object("WorkCard", "WC-LIVE-260K", sys_actor).status == "COMPLETED"

            # Replaying the exact same signed HTTP callback fails with CALLBACK_REPLAY_DETECTED!
            st_rep, rep_res = _http_call(
                f"{gw.base_url}/api/im/callback/feishu",
                raw_bytes=ok_cb,
                headers={
                    "Content-Type": "application/json",
                    "X-IM-Signature": sig_ok,
                    "X-IM-Timestamp": str(ts_ok),
                    "X-IM-Nonce": "nonce-approve-live-01",
                },
            )
            assert st_rep == 403 and rep_res["code"] == CALLBACK_REPLAY_DETECTED

            # Even a freshly constructed bridge after process restart rejects the persisted nonce!
            restarted_bridge = CnOrgWorkCardBridge(
                runtime=rt,
                directory=directory,
                policy=policy,
                nonce_store_path=nonce_file,
            )
            with pytest.raises(CallbackSecurityError) as exc_restart_replay:
                restarted_bridge.handle_card_callback(
                    "feishu",
                    ok_cb,
                    signature=sig_ok,
                    timestamp=ts_ok,
                    nonce="nonce-approve-live-01",
                    secret=secrets["feishu"],
                    now_ts=ts_ok,
                )
            assert exc_restart_replay.value.code == CALLBACK_REPLAY_DETECTED

            # ---------------------------------------------------------------
            # 6. Live $t_1$ concurrent external ERP drift -> DEVICE_STATE_MISMATCH blocks false commit!
            # ---------------------------------------------------------------
            st_d_esc, d_esc = _http_call(
                f"{gw.base_url}/api/actions/governed-submit",
                body={
                    "target_unit_id": "111",
                    "run_id": f"RUN-DRIFT-{backend}-1",
                    "action": "confirm_p2p_order",
                    "params": {"po_id": "PO-P1-DRIFT-1"},
                    "target_object_type": "P2pPurchaseOrder",
                    "target_object_id": "PO-P1-DRIFT-1",
                    "amount": 280_000.0,
                    "card_id": "WC-LIVE-DRIFT",
                },
                headers={"Authorization": f"Bearer {tokens['u_p1_buyer']}"},
            )
            assert st_d_esc == 200 and d_esc["outcome"] == "ESCALATED_WORK_CARD"

            # Out-of-band external ERP cancels PO-P1-DRIFT-1 between t0 and t1!
            erp_ledger.inject_external_drift("PO-P1-DRIFT-1", {"status": "cancelled"})

            drift_cb = json.dumps(
                {"open_id": "u_p1_mgr_new", "action": {"value": {"card_id": "WC-LIVE-DRIFT", "decision": "APPROVE"}}}
            ).encode("utf-8")
            ts_dr = int(time.time())
            sig_dr = sign_callback(drift_cb, ts_dr, "nonce-drift-01", secrets["feishu"])
            st_dr, dr_res = _http_call(
                f"{gw.base_url}/api/im/callback/feishu",
                raw_bytes=drift_cb,
                headers={
                    "Content-Type": "application/json",
                    "X-IM-Signature": sig_dr,
                    "X-IM-Timestamp": str(ts_dr),
                    "X-IM-Nonce": "nonce-drift-01",
                },
            )
            assert st_dr == 409 and dr_res["code"] == DEVICE_STATE_MISMATCH
            # Zero false confirmation in ontology AND WorkCard remains OPEN!
            assert rt.get_object("P2pPurchaseOrder", "PO-P1-DRIFT-1", sys_actor).status == "draft"
            assert rt.get_object("WorkCard", "WC-LIVE-DRIFT", sys_actor).status == "OPEN"

            # ---------------------------------------------------------------
            # 7. Live Feishu HTTP full-tree pull & live org status telemetry
            # ---------------------------------------------------------------
            st_fs, fs_res = _http_call(f"{gw.base_url}/api/im/org-pull/feishu", body={})
            assert st_fs == 200 and fs_res["ok"] is True
            st_stat, stat_res = _http_call(f"{gw.base_url}/api/org/status", method="GET")
            assert st_stat == 200
            assert stat_res["world_mode"] == "coupled"
            assert stat_res["active_member_count"] == 5
            assert stat_res["snapshot_version"] >= 5

            # ---------------------------------------------------------------
            # 8. Live department transfer webhook -> instant RLS flip (zero restart!)
            # ---------------------------------------------------------------
            # Before transfer: u_p1_buyer sees Plant 1 (4 POs) and NOT PO-P2-ONLY-1
            st_pre, pre_sql = _http_call(
                f"{gw.base_url}/api/query/sql",
                body={"sql": "SELECT po_id FROM P2pPurchaseOrder ORDER BY po_id"},
                headers={"Authorization": f"Bearer {tokens['u_p1_buyer']}"},
            )
            assert st_pre == 200 and "PO-P2-ONLY-1" not in [r["po_id"] for r in pre_sql["rows"]]

            transfer_bytes = json.dumps(
                {
                    "ChangeType": "update_user",
                    "UserID": "u_p1_buyer",
                    "Department": [121],
                    "Position": "采购专员",
                    "Status": 1,
                }
            ).encode("utf-8")
            ts_tr = int(time.time())
            sig_tr = sign_callback(transfer_bytes, ts_tr, "nonce-transfer-01", secrets["wecom"])
            st_tr, tr_res = _http_call(
                f"{gw.base_url}/api/im/org-sync/wecom",
                raw_bytes=transfer_bytes,
                headers={
                    "Content-Type": "application/json",
                    "X-IM-Signature": sig_tr,
                    "X-IM-Timestamp": str(ts_tr),
                    "X-IM-Nonce": "nonce-transfer-01",
                },
            )
            assert st_tr == 200
            assert tr_res["org_diff"]["moved_members"]["u_p1_buyer"] == {"from": "111", "to": "121"}
            assert "EMP-u_p1_buyer" in tr_res["h2r_reconciliation"]["reassigned_employees"]

            # Immediately after transfer: SAME Bearer token now sees ONLY Plant 2 (PO-P2-ONLY-1)!
            st_post, post_sql = _http_call(
                f"{gw.base_url}/api/query/sql",
                body={"sql": "SELECT po_id FROM P2pPurchaseOrder ORDER BY po_id"},
                headers={"Authorization": f"Bearer {tokens['u_p1_buyer']}"},
            )
            assert st_post == 200
            assert post_sql["rows"] == [{"po_id": "PO-P2-ONLY-1"}]


def test_overlay_masked_orthogonal_to_indexed_fields_gate() -> None:
    from open_ontology import InvariantError, MASKED_FIELD_INDEX_FORBIDDEN
    from open_ontology.overlay import OverlayBuilder
    from examples.std_enterprise_world_model import build_enterprise_standard_spec

    base = build_enterprise_standard_spec(domains=("p2p",))
    ov = OverlayBuilder(base, overlay_id="bad_masked_idx_overlay", require_x_prefix=True)
    with pytest.raises(InvariantError) as exc_info:
        ov.extend_object(
            "P2pPurchaseOrder",
            fields={"x_secret_cost": (float, 0.0)},
            masked_fields={"x_secret_cost": ("finance",)},
            indexed_fields=("x_secret_cost",),
        )
    assert exc_info.value.code == MASKED_FIELD_INDEX_FORBIDDEN
