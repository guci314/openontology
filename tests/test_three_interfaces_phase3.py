"""WO-UI-P3: FDE Three-Participant Assembly Workbench + Gradient Fixture Codegen Suite.

Covers:
1. ``/api/fde/org`` + ``POST /api/fde/org/sync-delta`` live hot-swap, ``snapshot_version``
   increment, inactive actor immediate failure (``ORG_MEMBER_INACTIVE``), and SoD diagnostics.
2. ``/api/fde/agents`` + ``POST /api/fde/agents/sightline-sql`` (ANSI SQL RLS row-count
   difference, ``***`` column masking, ``SQL_MASKED_FIELD_PREDICATE_FORBIDDEN`` on side-channel
   ``WHERE <masked_col>``, plus 403 RBAC enforcement for non-admin callers).
3. ``/api/fde/software`` + ``DeviceDriverRegistry`` lifecycle transitions
   (``MOUNTED -> DRAINING -> DETACHED -> MOUNTED``) & object ownership routing matrix.
4. ``/api/fde/gradients`` + ``GET /api/fde/gradients/{entry_id}/pytest-fixture`` returning
   deterministic, ``ast.parse``-verified Python pytest fixtures.
5. Physical surface isolation: all ``/api/fde/*`` routes return ``404 SURFACE_DISABLED`` when
   ``enabled_surfaces=("app",)``.
6. P1-1 regression lock: ``WC-PO-101-DISP`` preview succeeds (``valid=True``, ``PO-101`` ->
   ``amount_total=95000.0``) for CFO and procurement manager while denying unauthorized roles.
7. Headless Chromium Playwright E2E across ``/fde/org``, ``/fde/agents``, ``/fde/software``,
   ``/fde/gradients``, legacy redirects, and 1440x900 / 1280x800 single-line header checks.
"""

from __future__ import annotations

import ast
from pathlib import Path
import sys
from typing import ClassVar

from fastapi.testclient import TestClient
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from examples.enterprise_console_app import build_console_service
from open_ontology import Actor, DeviceDriverRegistry, MountedDevice, ObjectType, OntologyRuntime, OntologySpec, SourceBridge
from open_ontology.console_server import ConsoleService, DemoActorProfile, create_console_app, start_console_server
from open_ontology.console_surfaces import GradientLedger, SURFACE_DISABLED
from open_ontology.org_authority import ORG_MEMBER_INACTIVE, OrgAuthorityError


# ---------------------------------------------------------------------------
# 1. /api/fde/org + Delta Sync + SoD Diagnostics
# ---------------------------------------------------------------------------
def test_fde_org_snapshot_delta_sync_and_sod() -> None:
    svc = build_console_service(mode="standalone", demo_actor_switch=True)
    try:
        client = TestClient(create_console_app(svc))
        cfo_hdr = {"X-Actor-Id": "act-cfo"}

        r0 = client.get("/api/fde/org", headers=cfo_hdr)
        assert r0.status_code == 200
        j0 = r0.json()
        assert j0["org_bound"] is True
        v0 = j0["snapshot_version"]
        assert v0 >= 1
        assert len(j0["units"]) >= 3
        assert any(m["user_id"] == "act-fin" for m in j0["members"])

        # Add a temporary member cleanly
        first_unit = j0["units"][0]["unit_id"]
        r_add = client.post(
            "/api/fde/org/sync-delta",
            headers=cfo_hdr,
            json={
                "upsert_members": [
                    {
                        "user_id": "act-temp-qa",
                        "display_name": "临时质检员",
                        "role": "warehouse",
                        "unit_id": first_unit,
                        "title": "质检员",
                        "active": True,
                    }
                ],
                "source": "phase3_test_add",
            },
        )
        assert r_add.status_code == 200
        j_add = r_add.json()
        assert j_add["snapshot_version"] == v0 + 1
        assert any(m["user_id"] == "act-temp-qa" and m["active"] for m in j_add["members"])

        # Deactivate temporary member & act-fin -> immediately blocks resolve_actor + triggers SoD
        r_deact = client.post(
            "/api/fde/org/sync-delta",
            headers=cfo_hdr,
            json={
                "deactivate_member_ids": ["act-temp-qa", "act-fin"],
                "source": "phase3_test_deactivate",
            },
        )
        assert r_deact.status_code == 200
        j_deact = r_deact.json()
        assert j_deact["snapshot_version"] == v0 + 2
        assert len(j_deact["sync_history"]) >= 2
        assert j_deact["sync_history"][0]["version"] == v0 + 2
        # act-fin requested WC-JE-BONUS-50K (OPEN), so SoD diagnostics flags it
        assert any(
            it["item_id"] == "WC-JE-BONUS-50K"
            for it in j_deact["sod_diagnostics"]["inactive_requester_items"]
        )
        with pytest.raises(OrgAuthorityError) as exc_info:
            svc.org_directory.resolve_actor("act-temp-qa")
        assert exc_info.value.code == ORG_MEMBER_INACTIVE
    finally:
        svc.close()


# ---------------------------------------------------------------------------
# 2. /api/fde/agents + ANSI SQL Sightline RLS / Masking / Side-Channel Gate
# ---------------------------------------------------------------------------
def test_fde_agents_sightline_sql_rls_masking_and_rbac() -> None:
    svc = build_console_service(mode="standalone", demo_actor_switch=True)
    try:
        client = TestClient(create_console_app(svc))
        cfo_hdr = {"X-Actor-Id": "act-cfo"}
        wh_hdr = {"X-Actor-Id": "act-wh"}

        # Non-admin caller blocked on all /api/fde/* endpoints with 403
        for method, path, body in (
            ("GET", "/api/fde/org", None),
            ("POST", "/api/fde/org/sync-delta", {"deactivate_member_ids": ["act-fin"]}),
            ("GET", "/api/fde/agents", None),
            ("POST", "/api/fde/agents/sightline-sql", {"role": "admin", "sql": "SELECT 1"}),
            ("GET", "/api/fde/software", None),
            ("GET", "/api/fde/gradients", None),
        ):
            r_deny = (
                client.get(path, headers=wh_hdr)
                if method == "GET"
                else client.post(path, headers=wh_hdr, json=body)
            )
            assert r_deny.status_code == 403, f"{path} should return 403 for non-admin"

        r_agents = client.get("/api/fde/agents", headers=cfo_hdr)
        assert r_agents.status_code == 200
        j_agents = r_agents.json()
        assert len(j_agents["agents"]) >= 4
        assert any(
            t["name"] == "query_sql"
            for a in j_agents["agents"]
            for t in a["mcp_tools"]
        )
        # Standalone enterprise overlay declares non-zero masked_fields & table_hints
        shopfloor_agent = next(a for a in j_agents["agents"] if a["role"] == "shopfloor")
        assert "MaterialConsumption.unit_cost_cents" in shopfloor_agent["masked_fields"]
        hints_by_table = {h["table"]: h for h in j_agents["table_hints"]}
        expected_masked = {
            "MaterialConsumption": ("consumption_id", "unit_cost_cents"),
            "O2cCustomerProfile": ("profile_id", "credit_limit"),
            "P2pPurchaseOrder": ("po_id", "buyer_note"),
            "O2cOrder": ("order_id", "risk_note"),
        }
        for tbl, (pk_col, masked_col) in expected_masked.items():
            assert tbl in hints_by_table, f"Missing {tbl} in table_hints"
            hint = hints_by_table[tbl]
            assert masked_col in hint["masked_columns"]
            assert pk_col in hint["sample_columns"]
            assert masked_col in hint["sample_columns"]

        # Standalone enterprise masking & anti-side-channel demo (act-north-sf on MaterialConsumption)
        r_sf_masked = client.post(
            "/api/fde/agents/sightline-sql",
            headers=cfo_hdr,
            json={
                "role": "shopfloor",
                "actor_id": "act-north-sf",
                "sql": "SELECT consumption_id, unit_cost_cents FROM MaterialConsumption",
            },
        )
        assert r_sf_masked.status_code == 200
        j_sf = r_sf_masked.json()
        assert j_sf["ok"] is True
        assert j_sf["row_count"] >= 1
        assert any(col.endswith("unit_cost_cents") for col in j_sf["masked_columns"])
        # Kernel ColumnMaskingAspect masks int columns to 0 without __mask_defaults__
        assert all(row["unit_cost_cents"] == 0 for row in j_sf["rows"])

        r_cfo_unmasked = client.post(
            "/api/fde/agents/sightline-sql",
            headers=cfo_hdr,
            json={
                "role": "finance_director",
                "actor_id": "act-cfo",
                "sql": "SELECT consumption_id, unit_cost_cents FROM MaterialConsumption LIMIT 2",
            },
        )
        assert r_cfo_unmasked.status_code == 200
        j_cfo_mc = r_cfo_unmasked.json()
        assert j_cfo_mc["ok"] is True
        assert j_cfo_mc["masked_columns"] == []
        assert all(
            isinstance(row["unit_cost_cents"], int) and row["unit_cost_cents"] > 0
            for row in j_cfo_mc["rows"]
        )

        r_sf_side = client.post(
            "/api/fde/agents/sightline-sql",
            headers=cfo_hdr,
            json={
                "role": "shopfloor",
                "actor_id": "act-north-sf",
                "sql": "SELECT * FROM MaterialConsumption WHERE unit_cost_cents IS NOT NULL",
            },
        )
        assert r_sf_side.status_code == 200
        assert r_sf_side.json()["ok"] is False
        assert r_sf_side.json()["error_code"] == "SQL_MASKED_FIELD_PREDICATE_FORBIDDEN"

        # RLS row count comparison via sightline-sql (CFO vs South shopfloor / North PM)
        r_sql_cfo = client.post(
            "/api/fde/agents/sightline-sql",
            headers=cfo_hdr,
            json={
                "role": "finance_director",
                "actor_id": "act-cfo",
                "sql": "SELECT po_id, amount_total FROM P2pPurchaseOrder",
            },
        )
        r_sql_south = client.post(
            "/api/fde/agents/sightline-sql",
            headers=cfo_hdr,
            json={
                "role": "shopfloor",
                "actor_id": "act-south-sf",
                "sql": "SELECT po_id, amount_total FROM P2pPurchaseOrder",
            },
        )
        assert r_sql_cfo.status_code == 200 and r_sql_cfo.json()["ok"] is True
        assert r_sql_south.status_code == 200 and r_sql_south.json()["ok"] is True
        assert r_sql_cfo.json()["row_count"] > r_sql_south.json()["row_count"]
    finally:
        svc.close()

    # Dedicated __masked_fields__ Sightline SQL projection & anti-side-channel gate verification
    mspec = OntologySpec()
    mspec.role("finance_director", "Finance director")
    mspec.role("warehouse", "Warehouse")
    mspec.role("admin", "Admin")

    @mspec.object_type
    class BankAuditRow(ObjectType):
        __primary_key__: ClassVar[str] = "row_id"
        __owned__: ClassVar[bool] = True
        __masked_fields__: ClassVar[dict[str, tuple[str, ...]]] = {
            "bank_secret": ("finance_director",)
        }

        row_id: str
        vendor_name: str
        bank_secret: str

    mrt = OntologyRuntime(mspec, db_path=":memory:")
    madmin = Actor(actor_id="m-admin", role="admin", clearance_tags={"*"})
    mrt.put_object(
        BankAuditRow(row_id="B-1", vendor_name="华北特钢", bank_secret="ACCT-SECRET-9988"),
        actor=madmin,
    )
    msvc = ConsoleService(
        mrt,
        demo_actor_switch=True,
        demo_actors=[
            DemoActorProfile(
                actor_id="act-fd",
                display_name="财务总监",
                role="finance_director",
                clearance_tags=("*",),
            ),
            DemoActorProfile(
                actor_id="act-wh-u",
                display_name="仓管员",
                role="warehouse",
                clearance_tags=("*",),
            ),
        ],
    )
    try:
        mclient = TestClient(create_console_app(msvc))
        m_agents = mclient.get("/api/fde/agents", headers={"X-Actor-Id": "act-fd"}).json()
        assert "bank_secret" in m_agents["table_hints"][0]["masked_columns"]

        # Warehouse sees masked *** and never plaintext
        r_masked = mclient.post(
            "/api/fde/agents/sightline-sql",
            headers={"X-Actor-Id": "act-fd"},
            json={
                "role": "warehouse",
                "actor_id": "act-wh-u",
                "sql": "SELECT row_id, vendor_name, bank_secret FROM BankAuditRow LIMIT 5",
            },
        )
        assert r_masked.status_code == 200
        jm = r_masked.json()
        assert jm["ok"] is True
        assert any(col.endswith("bank_secret") for col in jm["masked_columns"])
        assert jm["rows"][0]["bank_secret"] in ("***", "***MASKED***")
        assert "ACCT-SECRET-9988" not in str(jm)

        # Side-channel WHERE probe on masked field MUST fail closed with SQL_MASKED_FIELD_PREDICATE_FORBIDDEN
        r_side = mclient.post(
            "/api/fde/agents/sightline-sql",
            headers={"X-Actor-Id": "act-fd"},
            json={
                "role": "warehouse",
                "actor_id": "act-wh-u",
                "sql": "SELECT * FROM BankAuditRow WHERE bank_secret IS NOT NULL LIMIT 5",
            },
        )
        assert r_side.status_code == 200
        js = r_side.json()
        assert js["ok"] is False
        assert js["error_code"] == "SQL_MASKED_FIELD_PREDICATE_FORBIDDEN"
    finally:
        msvc.close()


# ---------------------------------------------------------------------------
# 3. /api/fde/software + DeviceDriverRegistry Hot-Swap Lifecycle
# ---------------------------------------------------------------------------
def test_fde_software_registry_hot_swap_and_routing() -> None:
    svc = build_console_service(mode="standalone", demo_actor_switch=True)
    try:
        # Standalone starts with 0 parasitic external software
        client = TestClient(create_console_app(svc))
        cfo_hdr = {"X-Actor-Id": "act-cfo"}
        r_std = client.get("/api/fde/software", headers=cfo_hdr)
        assert r_std.status_code == 200
        j_std = r_std.json()
        assert j_std["world_mode"] == "standalone"
        assert j_std["registry_bound"] is False
        assert j_std["devices"] == []

        # Bind a real DeviceDriverRegistry and switch to coupled mode
        reg = DeviceDriverRegistry(spec=svc.runtime.spec)
        dummy_bridge = SourceBridge(
            observe=lambda move=None: {},
            actuate=lambda move: {"ok": True},
        )
        reg.mount(
            MountedDevice(
                device_id="erp-p2p-1",
                name="External P2P ERP",
                kind="ERP",
                endpoint="inproc://erp-p2p",
                bridge=dummy_bridge,
                owned_object_types=("P2pPurchaseOrder",),
                handled_actions=("confirm_p2p_order",),
            )
        )
        svc.runtime.bind_source_bridge(reg.as_source_bridge(), world_mode="coupled")

        r_cpl = client.get("/api/fde/software", headers=cfo_hdr)
        assert r_cpl.status_code == 200
        j_cpl = r_cpl.json()
        assert j_cpl["world_mode"] == "coupled"
        assert j_cpl["registry_bound"] is True
        assert j_cpl["devices"][0]["status"] == "MOUNTED"
        po_route = next(r for r in j_cpl["object_routing"] if r["object_type"] == "P2pPurchaseOrder")
        assert po_route["owner_mode"] == "coupled"
        assert po_route["device_id"] == "erp-p2p-1"

        # Lifecycle hot-swap: MOUNTED -> DRAINING -> DETACHED -> MOUNTED
        r_drain = client.post(
            "/api/fde/software/erp-p2p-1/status",
            headers=cfo_hdr,
            json={"status": "DRAINING"},
        )
        assert r_drain.status_code == 200
        assert r_drain.json()["devices"][0]["status"] == "DRAINING"
        assert r_drain.json()["devices"][0]["driver_status"] == "DEGRADED"

        r_det = client.post(
            "/api/fde/software/erp-p2p-1/status",
            headers=cfo_hdr,
            json={"status": "DETACHED"},
        )
        assert r_det.status_code == 200
        assert r_det.json()["devices"][0]["status"] == "DETACHED"
        assert r_det.json()["devices"][0]["driver_status"] == "UNPLUGGED"

        r_remount = client.post(
            "/api/fde/software/erp-p2p-1/status",
            headers=cfo_hdr,
            json={"status": "MOUNTED"},
        )
        assert r_remount.status_code == 200
        assert r_remount.json()["devices"][0]["status"] == "MOUNTED"
        assert r_remount.json()["devices"][0]["driver_status"] == "MOUNTED"

        # Unknown device_id must return clean 404 OBJECT_NOT_FOUND (not 500 KeyError)
        r_unknown_dev = client.post(
            "/api/fde/software/UNKNOWN/status",
            headers=cfo_hdr,
            json={"status": "DRAINING"},
        )
        assert r_unknown_dev.status_code == 404
        assert r_unknown_dev.json()["error_code"] == "OBJECT_NOT_FOUND"
    finally:
        svc.close()


# ---------------------------------------------------------------------------
# 4 & 5 & 6. Gradients + pytest Fixture Codegen + 404 Gate + P1-1 Preview
# ---------------------------------------------------------------------------
def test_fde_gradients_pytest_fixture_surface_gate_and_p1_1_preview() -> None:
    svc = build_console_service(mode="standalone", demo_actor_switch=True)
    try:
        client = TestClient(create_console_app(svc))
        cfo_hdr = {"X-Actor-Id": "act-cfo"}

        # P1-1 regression: WC-PO-101-DISP (HUMAN_TASK + affects_source=True) previews validly!
        for actor_id in ("act-cfo", "act-proc-mgr"):
            r_po = client.get(
                "/api/app/work-queue/WC-PO-101-DISP/preview",
                headers={"X-Actor-Id": actor_id},
            )
            assert r_po.status_code == 200
            j_po = r_po.json()
            assert j_po["valid"] is True
            assert any(
                ch["object_id"] == "PO-101"
                and any(
                    d["field"] == "amount_total" and d["after"] == 95000.0
                    for d in ch.get("field_deltas", [])
                )
                for ch in j_po["changes"]
            )

        # Create a customer rejection + a runtime rejection for gradient codegen
        r_rej = client.post(
            "/api/work-queue/WC-JE-BONUS-50K/resolve",
            headers={**cfo_hdr, "X-Surface": "app"},
            json={"decision": "reject", "note": "缺少验收单附件"},
        )
        assert r_rej.status_code == 200
        fb_id = r_rej.json()["gradient_entry_id"]

        r_fail = client.post(
            "/api/actions/submit",
            headers=cfo_hdr,
            json={
                "action": "resolve_p2p_dispute",
                "params": {
                    "po_id": "PO-101",
                    "receipt_id": "GR-101",
                    "work_card_id": "WC-PO-101-DISP",
                    "settled_amount": 95000.0,
                },
            },
        )
        assert r_fail.status_code == 200
        assert r_fail.json()["ok"] is False
        assert r_fail.json()["error_code"] == "WORK_CARD_NOT_COMPLETED"
        run_id = r_fail.json()["run_id"]

        r_grad = client.get("/api/fde/gradients", headers=cfo_hdr)
        assert r_grad.status_code == 200
        jg = r_grad.json()
        assert any(f["entry_id"] == fb_id for f in jg["feedback_entries"])
        assert any(d["run_id"] == run_id for d in jg["runtime_deviations"])

        # Both feedback and runtime deviation generate valid AST-parsed pytest code
        for eid in (fb_id, run_id):
            r_fix = client.get(f"/api/fde/gradients/{eid}/pytest-fixture", headers=cfo_hdr)
            assert r_fix.status_code == 200
            jf = r_fix.json()
            assert jf["filename"].endswith(".py")
            ast.parse(jf["code"])
            assert "def test_regression_" in jf["code"]

        # Audit Fix 1: unknown device/entry MUST return 404 OBJECT_NOT_FOUND (not 500)
        r_404_sw = client.post(
            "/api/fde/software/UNKNOWN/status",
            headers=cfo_hdr,
            json={"status": "DETACHED"},
        )
        assert r_404_sw.status_code == 404
        assert r_404_sw.json()["error_code"] == "OBJECT_NOT_FOUND"

        r_404_fix = client.get("/api/fde/gradients/UNKNOWN/pytest-fixture", headers=cfo_hdr)
        assert r_404_fix.status_code == 404
        assert r_404_fix.json()["error_code"] == "OBJECT_NOT_FOUND"

        # Audit Fix 2 & 3: newest feedback entry first + multiline injection sanitization
        e_multiline = svc.gradient_ledger.record(
            source="rejection",
            actor_id="act-cfo",
            actor_role="finance_director",
            item_id="WC-PO-101-DISP",
            action="resolve_p2p_dispute",
            reason="第一行\nassert False  # injected",
            params={"po_id": "PO-101"},
        )
        r_grad_ordered = client.get("/api/fde/gradients", headers=cfo_hdr)
        assert r_grad_ordered.status_code == 200
        fb_list = r_grad_ordered.json()["feedback_entries"]
        assert len(fb_list) >= 2
        assert fb_list[0]["entry_id"] == e_multiline.entry_id
        assert fb_list[1]["entry_id"] == fb_id

        r_safe_fix = client.get(
            f"/api/fde/gradients/{e_multiline.entry_id}/pytest-fixture",
            headers=cfo_hdr,
        )
        assert r_safe_fix.status_code == 200
        safe_code = r_safe_fix.json()["code"]
        ast.parse(safe_code)
        assert all(
            not line.lstrip().startswith("assert False")
            for line in safe_code.splitlines()
        )

        # Surface physical gate: pure ("app",) rejects all /api/fde/* with 404 SURFACE_DISABLED
        app_only_client = TestClient(create_console_app(svc, enabled_surfaces=("app",)))
        for route in ("/api/fde/org", "/api/fde/agents", "/api/fde/software", "/api/fde/gradients"):
            r404 = app_only_client.get(route, headers=cfo_hdr)
            assert r404.status_code == 404
            assert r404.json()["error_code"] == SURFACE_DISABLED
    finally:
        svc.close()


# ---------------------------------------------------------------------------
# 7. Headless Chromium Playwright E2E + Responsive Header Checks
# ---------------------------------------------------------------------------
def test_playwright_phase3_fde_workbench_and_responsive_headers(tmp_path: Path) -> None:
    pw = pytest.importorskip("playwright.sync_api")

    svc = build_console_service(mode="standalone", demo_actor_switch=True)
    svc.gradient_ledger = GradientLedger(path=tmp_path / "p3_e2e_gradient.jsonl")
    svc.gradient_ledger.record(
        source="rejection",
        actor_id="act-cfo",
        actor_role="finance_director",
        item_id="WC-JE-BONUS-50K",
        action="post_journal_entry",
        target_object_type="JournalEntry",
        target_object_id="JE-TECH-50K",
        reason="缺少模具验收单",
        params={"entry_id": "JE-TECH-50K"},
    )
    handle = start_console_server(svc, port=0)
    try:
        with pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()

            console_errors: list[str] = []
            page_errors: list[str] = []
            failed_requests: list[str] = []
            bad_responses: list[str] = []

            page.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            page.on(
                "requestfailed",
                lambda req: failed_requests.append(f"{req.method} {req.url}"),
            )
            page.on(
                "response",
                lambda resp: bad_responses.append(f"{resp.status} {resp.url}")
                if resp.status >= 400
                else None,
            )

            # 1) /fde/org: deactivate + reactivate act-fin and verify snapshot_version bumps
            page.goto(f"{handle.base_url}/fde/org", wait_until="networkidle")
            page.wait_for_selector('[data-testid="fde-org-page"]')
            v_before = page.inner_text('[data-testid="fde-org-version"]')
            with page.expect_response(lambda r: "/api/tbox" in r.url and r.status == 200):
                page.click('[data-testid="fde-member-toggle-act-fin"]')
            page.wait_for_load_state("networkidle")
            v_after = page.inner_text('[data-testid="fde-org-version"]')
            assert v_after != v_before
            with page.expect_response(lambda r: "/api/tbox" in r.url and r.status == 200):
                page.click('[data-testid="fde-member-toggle-act-fin"]')
            page.wait_for_load_state("networkidle")

            # 2) /fde/agents: clicking left role card syncs Sightline actor + masked projection + side-channel block
            page.click('[data-testid="fde-nav-agents"]')
            page.wait_for_selector('[data-testid="fde-agents-page"]')
            page.click('[data-testid="fde-sql-preset-basic"]')
            page.wait_for_selector('[data-testid="fde-sightline-results"]')

            page.click('[data-testid="fde-agent-role-shopfloor"]')
            selected_actor = page.input_value('[data-testid="fde-sightline-actor-select"]')
            assert selected_actor in ("act-north-sf", "act-south-sf"), selected_actor

            masked_btn = page.locator('[data-testid="fde-sql-preset-masked"]')
            assert masked_btn.count() > 0
            with page.expect_response(
                lambda r: "/api/fde/agents/sightline-sql" in r.url and r.status == 200
            ):
                masked_btn.click()
            page.wait_for_function(
                "() => document.querySelector('[data-testid=\"fde-sightline-results\"]')?.textContent?.includes('***')"
            )
            masked_txt = page.inner_text('[data-testid="fde-sightline-results"]')
            assert "***" in masked_txt

            side_btn = page.locator('[data-testid="fde-sql-preset-sidechannel"]')
            assert side_btn.count() > 0
            side_btn.click()
            page.wait_for_selector('[data-testid="fde-sightline-blocked"]')
            assert "SQL_MASKED_FIELD_PREDICATE_FORBIDDEN" in page.inner_text(
                '[data-testid="fde-sightline-blocked"]'
            )

            # 3) /fde/software: inspect native kernel / external software panel
            page.click('[data-testid="fde-nav-software"]')
            page.wait_for_selector('[data-testid="fde-software-page"]')
            page.wait_for_selector('[data-testid="admin-page"]')
            page.wait_for_load_state("networkidle")

            # 4) /fde/gradients: click Generate pytest Fixture & assert valid fixture renders
            page.click('[data-testid="fde-nav-gradients"]')
            page.wait_for_selector('[data-testid="fde-gradients-page"]')
            gen_btn = page.locator('[data-testid^="fde-gen-fixture-"]').first
            gen_btn.click()
            page.wait_for_selector('[data-testid="fde-pytest-fixture-code"]')
            fixture_txt = page.inner_text('[data-testid="fde-pytest-fixture-code"]')
            assert "def test_regression_" in fixture_txt

            # 5) Legacy alias redirects (/fde/devices -> /fde/software, /fde/sightline -> /fde/agents)
            page.goto(f"{handle.base_url}/fde/devices", wait_until="networkidle")
            page.wait_for_selector('[data-testid="fde-software-page"]')
            assert "/fde/software" in page.url

            page.goto(f"{handle.base_url}/fde/sightline", wait_until="networkidle")
            page.wait_for_selector('[data-testid="fde-agents-page"]')
            assert "/fde/agents" in page.url

            # 6) Check single-line header & zero horizontal overflow at 1440x900 and 1280x800
            for width, height in ((1440, 900), (1280, 800)):
                page.set_viewport_size({"width": width, "height": height})
                for route in ("/fde/org", "/builder/feedback", "/app/workforce", "/app/ledger"):
                    page.goto(f"{handle.base_url}{route}", wait_until="networkidle")
                    metrics = page.evaluate(
                        """() => {
                          const header = document.querySelector('header');
                          const navItems = Array.from(document.querySelectorAll('header nav a'));
                          const navTop = navItems.map((el) => Math.round(el.getBoundingClientRect().top));
                          return {
                            scrollW: document.documentElement.scrollWidth,
                            innerW: window.innerWidth,
                            headerH: header ? Math.round(header.getBoundingClientRect().height) : 0,
                            navTops: Array.from(new Set(navTop)),
                          };
                        }"""
                    )
                    assert metrics["scrollW"] <= metrics["innerW"], f"{route}@{width}: {metrics}"
                    assert metrics["headerH"] <= 92, f"{route}@{width} header wrapped: {metrics}"
                    assert len(metrics["navTops"]) <= 1, f"{route}@{width} nav wrapped: {metrics}"

            assert console_errors == []
            assert page_errors == []
            assert failed_requests == []
            assert bad_responses == []
            browser.close()
    finally:
        handle.stop()
