"""WO-29 Verification Suite: Read-Only Visual M1 Blueprint Explorer & Z3 Formal Prove."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

from fastapi.testclient import TestClient
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from open_ontology import (
    Actor,
    DeviceDriverRegistry,
    MountedDevice,
    ObjectType,
    OntologyRuntime,
    OntologySpec,
    SourceBridge,
)
from open_ontology.console_server import (
    ConsoleService,
    create_console_app,
    start_console_server,
)
from examples.enterprise_console_app import (
    DEMO_TOKEN_SECRET,
    build_console_service,
    build_starship_console,
)


def test_blueprint_zero_eager_z3_or_induction_import() -> None:
    """Gate 6 discipline: importing console_server never imports z3 or induction eagerly."""
    code = (
        "import sys, open_ontology.console_server\n"
        "assert 'z3' not in sys.modules, 'z3 must never be imported at console_server import time'\n"
        "bad = [m for m in sys.modules if m == 'open_ontology.induction' or m.startswith('open_ontology.induction.')]\n"
        "assert bad == [], f'induction leaked on console_server import: {bad}'\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout


def test_blueprint_enterprise_standalone_rls_and_tripartite_kinetics() -> None:
    svc = build_console_service(mode="standalone", demo_actor_switch=True)
    try:
        client = TestClient(create_console_app(svc))

        # Backwards compatibility: /api/tbox intact
        tbox = client.get("/api/tbox").json()
        assert tbox["ok"] is True
        assert len(tbox["object_types"]) == 29

        # CFO blueprint inspection
        cfo_bp = client.get("/api/blueprint").json()
        assert cfo_bp["ok"] is True
        summary = cfo_bp["summary"]
        assert summary["object_type_count"] == 29
        assert summary["rule_action_count"] == 0
        assert summary["edit_function_action_count"] == 33
        assert summary["action_count"] == (
            summary["rule_action_count"] + summary["edit_function_action_count"]
        )
        assert summary["edit_function_count"] == 33
        assert summary["function_count"] == 3
        assert summary["invariant_count"] >= 13
        # 19 of 29 standalone enterprise object types declare FSM transitions;
        # overlay.py must not fabricate __status_field__ on non-FSM extended objects.
        assert summary["fsm_object_count"] == 19

        # Zero M0 instance record leak in blueprint payload
        bp_blob = json.dumps(cfo_bp, ensure_ascii=False)
        for sample_id in ("SO-301", "SO-302", "WC-JE-BONUS-50K", "PO-201"):
            assert sample_id not in bp_blob, f"Blueprint leaked M0 instance ID {sample_id}"

        # Ownership & FSM semantics
        by_type = {o["name"]: o for o in cfo_bp["object_types"]}
        o2c = by_type["O2cOrder"]
        o2c_fields = {f["name"]: f for f in o2c["fields"]}
        assert o2c_fields["sales_channel"]["ownership"] == "overlay_extension"
        assert o2c_fields["risk_note"]["ownership"] == "overlay_extension"
        assert o2c_fields["order_id"]["is_primary_key"] is True
        assert o2c_fields["status"]["is_status_field"] is True
        assert "invoiced" in o2c["terminal_statuses"]
        assert "cancelled" in o2c["terminal_statuses"]
        assert "annotate_order_risk_note" in o2c["touched_by_actions"]
        assert by_type["CrmAccount"]["status_field"] is None
        assert by_type["CrmAccount"]["transitions"] == {}
        assert by_type["O2cCustomerProfile"]["status_field"] is None
        assert by_type["O2cCustomerProfile"]["transitions"] == {}

        wc = by_type["WorkCard"]
        wc_fields = {f["name"]: f for f in wc["fields"]}
        assert wc_fields["card_id"]["ownership"] == "ontology_owned"

        # Code-First tripartite kinetics: all governed actions delegate to native Python edit_function
        act_by_name = {a["name"]: a for a in cfo_bp["actions"]}
        overlay_act = act_by_name["annotate_order_risk_note"]
        assert overlay_act["implementation_kind"] == "edit_function"
        assert overlay_act["edit_function_name"] == "annotate_order_risk_note"
        assert overlay_act["rule_summary"] is None
        assert "O2cOrder" in overlay_act["touched_object_types"]

        post_inv_act = act_by_name["post_o2c_invoice"]
        assert post_inv_act["implementation_kind"] == "edit_function"
        assert post_inv_act["edit_function_name"] == "post_o2c_invoice"
        assert post_inv_act["rule_summary"] is None

        ef_act = act_by_name["complete_work_card"]
        assert ef_act["implementation_kind"] == "edit_function"
        assert ef_act["edit_function_name"] == "complete_work_card"
        assert ef_act["rule_summary"] is None

        offboard_act = act_by_name["offboard_employee"]
        assert offboard_act["implementation_kind"] == "edit_function"
        assert offboard_act["edit_function_name"] == "offboard_employee"
        assert offboard_act["rule_summary"] is None

        # WO-29B: generic rule precondition enum enrichment on /api/blueprint & /api/tbox
        vip_bp_prop = act_by_name["upgrade_account_vip_tier"]["params_schema"]["properties"]["vip_tier"]
        assert vip_bp_prop["enum"] == ["STANDARD", "VIP_KEY", "STRATEGIC"]
        tbox_acts = {a["name"]: a for a in tbox["actions"]}
        vip_tbox_prop = tbox_acts["upgrade_account_vip_tier"]["params"]["properties"]["vip_tier"]
        assert vip_tbox_prop["enum"] == ["STANDARD", "VIP_KEY", "STRATEGIC"]
        meta_payload = client.get("/api/meta").json()
        assert meta_payload["display"]["values"]["STANDARD"] == "标准客户"
        assert meta_payload["display"]["values"]["VIP_KEY"] == "重点大客户"
        assert meta_payload["display"]["values"]["STRATEGIC"] == "战略级客户"

        # Strictly RLS-filtered visible_count (CFO vs North PM)
        pm_bp = client.get(
            "/api/blueprint",
            headers={"X-Actor-Id": "act-north-pm"},
        ).json()
        pm_by_type = {o["name"]: o for o in pm_bp["object_types"]}
        assert cfo_bp["summary"]["object_type_count"] == pm_bp["summary"]["object_type_count"]
        assert pm_by_type["O2cOrder"]["visible_count"] < o2c["visible_count"]
        assert pm_by_type["GlAccount"]["visible_count"] == 0
    finally:
        svc.runtime.close()


def test_blueprint_starship_blind_and_coupled_ownership() -> None:
    # 1. Starship blind M2 blueprint
    star_svc = build_starship_console(demo_actor_switch=True)
    try:
        client = TestClient(create_console_app(star_svc))
        bp = client.get("/api/blueprint").json()
        assert bp["ok"] is True
        assert bp["summary"] == {
            "object_type_count": 5,
            "link_count": 1,
            "action_count": 9,
            "rule_action_count": 0,
            "edit_function_action_count": 9,
            "edit_function_count": 9,
            "function_count": 1,
            "invariant_count": 4,
            "fsm_object_count": 3,
        }
        assert "SS-01" not in json.dumps(bp, ensure_ascii=False)
        by_type = {o["name"]: o for o in bp["object_types"]}
        assert by_type["Starship"]["terminal_statuses"] == ["retired"]
        assert by_type["Starship"]["visible_count"] == 2
        assert by_type["WarpCore"]["transitions"] == {}

        # WO-29B: Literal param enum schema on /api/blueprint & /api/tbox
        jump_bp_enum = next(a for a in bp["actions"] if a["name"] == "jump_sector")["params_schema"]["properties"]["target_sector"]["enum"]
        assert jump_bp_enum == ["alpha", "beta", "omega", "gamma"]
        tbox = client.get("/api/tbox").json()
        jump_tbox_enum = next(a for a in tbox["actions"] if a["name"] == "jump_sector")["params"]["properties"]["target_sector"]["enum"]
        assert jump_tbox_enum == ["alpha", "beta", "omega", "gamma"]

        alpha_bp = client.get(
            "/api/blueprint",
            headers={"X-Actor-Id": "nav-alpha"},
        ).json()
        alpha_types = {o["name"]: o for o in alpha_bp["object_types"]}
        assert alpha_types["Starship"]["visible_count"] == 1
    finally:
        star_svc.runtime.close()

    # 2. Coupled device-mounted blueprint verifying external_synced + overlay_extension
    class RemoteWidget(ObjectType):
        __primary_key__ = "widget_id"
        __owned__ = {"x_tag": "default"}
        widget_id: str
        label: str
        x_tag: str = "default"

    coupled_spec = OntologySpec()
    coupled_spec.object_type(RemoteWidget)
    bus = DeviceDriverRegistry(spec=coupled_spec)
    dummy_bridge = SourceBridge(
        actuate=lambda *_args, **_kwargs: {},
        observe=lambda _ot, _oid, _act: None,
    )
    bus.mount(
        MountedDevice(
            device_id="dev-ext",
            name="External System Driver",
            kind="rest",
            endpoint="http://127.0.0.1:0/mock",
            bridge=dummy_bridge,
            handled_actions=(),
            owned_object_types=("RemoteWidget",),
        )
    )
    coupled_rt = OntologyRuntime(
        coupled_spec,
        source_bridge=bus.as_source_bridge(),
        world_mode="coupled",
    )
    coupled_svc = ConsoleService(coupled_rt, demo_actor_switch=True)
    try:
        c_client = TestClient(create_console_app(coupled_svc))
        c_bp = c_client.get("/api/blueprint").json()
        rw = c_bp["object_types"][0]
        assert rw["name"] == "RemoteWidget"
        assert len(rw["attached_devices"]) == 1
        assert rw["attached_devices"][0]["device_id"] == "dev-ext"
        fmap = {f["name"]: f for f in rw["fields"]}
        assert fmap["widget_id"]["ownership"] == "external_synced"
        assert fmap["label"]["ownership"] == "external_synced"
        assert fmap["x_tag"]["ownership"] == "overlay_extension"
    finally:
        coupled_svc.close()
        coupled_rt.close()


def test_blueprint_endpoints_fail_closed_bearer_auth() -> None:
    svc = build_console_service(mode="standalone", demo_actor_switch=False)
    try:
        client = TestClient(create_console_app(svc))
        r1 = client.get("/api/blueprint")
        assert r1.status_code in (401, 403)
        r2 = client.post("/api/blueprint/static-check", json={})
        assert r2.status_code in (401, 403)

        cfo_headers = {"Authorization": f"Bearer {DEMO_TOKEN_SECRET['act-cfo']}"}
        ok1 = client.get("/api/blueprint", headers=cfo_headers)
        assert ok1.status_code == 200
        assert ok1.json()["ok"] is True
        ok2 = client.post("/api/blueprint/static-check", headers=cfo_headers, json={})
        assert ok2.status_code == 200
        assert ok2.json()["ok"] is True
        assert ok2.json()["verdict"] == "HEALTHY"
    finally:
        svc.runtime.close()


def test_blueprint_static_check_caching_and_all_checks_healthy() -> None:
    star_svc = build_starship_console(demo_actor_switch=True)
    ent_svc = build_console_service(mode="standalone", demo_actor_switch=True)
    try:
        star_client = TestClient(create_console_app(star_svc))
        ent_client = TestClient(create_console_app(ent_svc))

        p1 = star_client.post("/api/blueprint/static-check", json={}).json()
        assert p1["ok"] is True
        assert p1["cached"] is False
        assert p1["verdict"] == "HEALTHY"
        assert p1["summary"]["passed_checks"] == p1["summary"]["total_checks"] == 5
        assert p1["summary"]["failed_checks"] == 0
        assert p1["summary"]["fsm_live_count"] == p1["summary"]["fsm_checked_count"]

        # Second call hits fingerprint cache
        p2 = star_client.post("/api/blueprint/static-check").json()
        assert p2["cached"] is True

        # Force refresh bypasses cache
        p3 = star_client.post("/api/blueprint/static-check", json={"force_refresh": True}).json()
        assert p3["cached"] is False

        # Enterprise static check also HEALTHY with caching
        ep1 = ent_client.post("/api/blueprint/static-check", json={}).json()
        assert ep1["verdict"] == "HEALTHY"
        assert ep1["summary"]["failed_checks"] == 0
        assert ep1["cached"] is False
        ep2 = ent_client.post("/api/blueprint/static-check", json={}).json()
        assert ep2["cached"] is True

        # Retired /api/blueprint/prove is gone
        assert star_client.post("/api/blueprint/prove", json={}).status_code in (404, 405)
    finally:
        star_svc.runtime.close()
        ent_svc.runtime.close()


def test_blueprint_playwright_e2e_enterprise_and_starship() -> None:
    playwright_sync = pytest.importorskip("playwright.sync_api")
    sync_playwright = playwright_sync.sync_playwright

    dist_index = ROOT / "web" / "dist" / "index.html"
    assert dist_index.is_file(), f"Frontend dist build missing at {dist_index}"

    ent_svc = build_console_service(mode="standalone", demo_actor_switch=True)
    star_svc = build_starship_console(demo_actor_switch=True)
    ent_handle = start_console_server(
        ent_svc, host="127.0.0.1", port=0, static_dir=ROOT / "web" / "dist"
    )
    star_handle = start_console_server(
        star_svc, host="127.0.0.1", port=0, static_dir=ROOT / "web" / "dist"
    )

    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[str] = []
    bad_responses: list[str] = []

    def _wire_listeners(pg) -> None:
        pg.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
        pg.on("pageerror", lambda exc: page_errors.append(str(exc)))
        pg.on("requestfailed", lambda req: failed_requests.append(f"{req.method} {req.url}"))
        pg.on(
            "response",
            lambda resp: bad_responses.append(f"{resp.status} {resp.url}")
            if resp.status >= 400
            else None,
        )

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1280, "height": 800})

            # 1. Enterprise standalone /blueprint at 1280x800 and 1440x900
            page = context.new_page()
            _wire_listeners(page)
            page.goto(f"{ent_handle.base_url}/blueprint", wait_until="networkidle")
            page.wait_for_selector('[data-testid="blueprint-page"]')
            page.wait_for_selector('[data-testid="blueprint-topology-svg"]')
            page.wait_for_selector('[data-testid="blueprint-node-O2cOrder"]')
            page.wait_for_selector('[data-testid="fsm-diagram-svg"]')

            # Header & horizontal overflow check at 1280x800
            hdr_1280 = page.locator("header").bounding_box()
            assert hdr_1280 is not None and hdr_1280["height"] <= 76, f"Header wrapped at 1280x800: {hdr_1280}"
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

            # Also check 1440x900
            page.set_viewport_size({"width": 1440, "height": 900})
            page.wait_for_timeout(100)
            hdr_1440 = page.locator("header").bounding_box()
            assert hdr_1440 is not None and hdr_1440["height"] <= 76
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

            # Filter native edit_function actions & run deterministic static check
            page.click('[data-testid="action-filter-edit_function"]')
            page.wait_for_selector('[data-testid="blueprint-action-annotate_order_risk_note"]')
            page.click('[data-testid="blueprint-tab-primitives"]')
            page.click('[data-testid="blueprint-tab-invariants"]')
            page.click('[data-testid="blueprint-tab-actions"]')

            page.click('[data-testid="run-static-check-btn"]')
            page.wait_for_selector('[data-testid="static-health-verdict"]')
            verdict_text = page.inner_text('[data-testid="static-health-verdict"]')
            assert "HEALTHY" in verdict_text

            # HEALTHY defaults to collapsed details so SVG topology stays visible above the fold
            assert page.locator('[data-testid="static-check-item-fsm_liveness"]').count() == 0
            topo_box = page.locator('[data-testid="blueprint-topology-svg"]').bounding_box()
            assert topo_box is not None and topo_box["y"] < 700
            page.click('[data-testid="toggle-static-health-collapse"]')
            page.wait_for_selector('[data-testid="static-check-item-fsm_liveness"]')
            page.close()

            # 2. Starship Pure L1 /blueprint (Zero enterprise copy + Static Check + FSM toggle)
            star_page = context.new_page()
            _wire_listeners(star_page)
            star_page.goto(f"{star_handle.base_url}/blueprint", wait_until="networkidle")
            star_page.wait_for_selector('[data-testid="blueprint-page"]')
            star_page.wait_for_selector('[data-testid="blueprint-node-Starship"]')
            star_page.wait_for_selector('[data-testid="blueprint-node-WarpCore"]')
            star_page.wait_for_selector('[data-testid="fsm-diagram-svg"]')

            star_page.click('[data-testid="blueprint-node-WarpCore"]')
            star_page.wait_for_selector('[data-testid="fsm-empty-state"]')

            star_page.click('[data-testid="run-static-check-btn"]')
            star_page.wait_for_selector('[data-testid="static-health-verdict"]')
            assert star_page.locator('[data-testid="static-check-item-fsm_liveness"]').count() == 0

            star_body = star_page.inner_text("body")
            for forbidden in ("经营驾驶舱", "业务台账", "单据", "客户自有", "客户", "业务"):
                assert forbidden not in star_body, (
                    f"Starship /blueprint 泄漏企业词汇：{forbidden}"
                )
            for jargon in ("TBox", "ABox", "ObjectType", "state_fingerprint", "InvariantError"):
                assert jargon not in star_body, (
                    f"Starship /blueprint 夹带底层技术黑话：{jargon}"
                )

            # 3. WO-29B: Starship /sandbox semantic 3-way pickers (Combobox + localized Enum <select>)
            star_page.click('[data-testid="nav-sandbox"]')
            star_page.wait_for_selector('[data-testid="sandbox-page"]')
            star_page.select_option('[data-testid="sandbox-action-select"]', "jump_sector")
            star_page.wait_for_selector('[data-testid="sandbox-param-ship_id"]')

            # Open ship_id combobox -> strictly Starship records (Enterprise & Voyager), ZERO WarpCore
            star_page.click('[data-testid="sandbox-param-ship_id"]')
            star_page.wait_for_selector('[data-testid="combobox-menu-ship_id"]')
            menu_text = star_page.inner_text('[data-testid="combobox-menu-ship_id"]')
            assert "Enterprise" in menu_text
            assert "Voyager" in menu_text
            assert "WC-1" not in menu_text
            assert "WC-2" not in menu_text

            star_page.click('[data-testid="combobox-option-SS-01"]')
            assert star_page.locator('[data-testid="sandbox-param-ship_id"]').input_value() == "SS-01"
            resolved_pill = star_page.inner_text('[data-testid="combobox-resolved-ship_id"]')
            assert "Enterprise" in resolved_pill
            assert "SS-01" in resolved_pill

            # Inspect target_sector <select> -> localized options, ZERO object IDs
            sector_tag = star_page.locator('[data-testid="sandbox-param-target_sector"]').evaluate(
                "el => el.tagName"
            )
            assert sector_tag == "SELECT"
            sector_options_text = star_page.inner_text('[data-testid="sandbox-param-target_sector"]')
            assert "Omega 星域（omega）" in sector_options_text
            assert "SS-01" not in sector_options_text
            assert "WC-1" not in sector_options_text

            star_page.select_option('[data-testid="sandbox-param-target_sector"]', "omega")
            star_page.click('[data-testid="sandbox-custom-submit"]')
            star_page.wait_for_selector('[data-testid="sandbox-diff-list"]')
            diff_text = star_page.inner_text('[data-testid="sandbox-diff-list"]')
            assert "SS-01" in diff_text
            assert "Enterprise" in diff_text

            sandbox_body = star_page.inner_text("body")
            for forbidden in ("经营驾驶舱", "业务台账", "单据", "客户自有", "客户", "业务"):
                assert forbidden not in sandbox_body, (
                    f"Starship /sandbox 泄漏企业词汇：{forbidden}"
                )
            star_page.close()

            browser.close()
    finally:
        ent_handle.stop()
        star_handle.stop()

    assert console_errors == [], f"Console errors: {console_errors}"
    assert page_errors == [], f"Page errors: {page_errors}"
    assert failed_requests == [], f"Failed requests: {failed_requests}"
    assert bad_responses == [], f"HTTP >=400 responses: {bad_responses}"


def test_code_first_edit_function_kinetics_and_static_health_checks() -> None:
    """Verify Code-First native Python edit_function binding, readonly blueprint export, and static health checks."""
    from pydantic import BaseModel

    from open_ontology import Actor, InvariantError, ObjectType, OntologyRuntime, OntologySpec
    from open_ontology.blueprint import export_spec_blueprint
    from open_ontology.overlay import OverlayBuilder
    from examples.std_enterprise_world_model import build_enterprise_standard_spec

    # 1. Unit check for native Python @spec.edit_function + declare_action + OverlayBuilder + export_spec_blueprint
    class CustomBumpParams(BaseModel):
        item_id: str
        delta: int

    class _Widget(ObjectType):
        __primary_key__ = "item_id"
        item_id: str
        count: int = 0
        status: str = "open"

    unit_spec = OntologySpec()
    unit_spec.role("worker", "Operator")
    unit_spec.object_type(_Widget)

    @unit_spec.edit_function("bump_widget", CustomBumpParams, touched_object_types=("_Widget",))
    def _bump_widget(ctx, params: CustomBumpParams) -> None:
        if params.delta <= 0:
            raise InvariantError("delta must be positive", code="NON_POSITIVE_DELTA")
        w = ctx.require(_Widget, params.item_id)
        ctx.modify(w, count=w.count + params.delta)

    act_def = unit_spec.declare_action(
        "bump_widget",
        edit_function="bump_widget",
        allowed_roles=("worker",),
        description="Bump Widget",
    )
    assert act_def.implementation_kind == "edit_function"
    assert act_def.edit_function == "bump_widget"
    assert act_def.params is CustomBumpParams

    ov = OverlayBuilder(unit_spec, overlay_id="widget_ext")
    ov.extend_object("_Widget", fields={"x_note": (str, "")}, owned_fields=("x_note",))
    ext_unit_spec = ov.build()

    exported_unit = export_spec_blueprint(ext_unit_spec, model_id="unit_code_first_test")
    exported_act = next(a for a in exported_unit.actions if a.name == "bump_widget")
    assert exported_act.implementation_kind == "edit_function"
    assert exported_act.edit_function == "bump_widget"

    rt_unit = OntologyRuntime(ext_unit_spec, db_path=":memory:")
    try:
        op_actor = Actor(actor_id="op-1", role="worker", clearance_tags={"*"})
        WCls = ext_unit_spec.get_object_type("_Widget")
        rt_unit.put_object(WCls(item_id="W-1", count=3))
        rt_unit.submit_action("BUMP-1", "bump_widget", {"item_id": "W-1", "delta": 4}, op_actor)
        assert rt_unit.get_object(WCls, "W-1", op_actor).count == 7
    finally:
        rt_unit.close()

    # 2. Verify all actions across Standard Enterprise, Console, and Starship are native edit_function
    std_spec = build_enterprise_standard_spec()
    assert len(std_spec.actions) == 31
    assert all(a.implementation_kind == "edit_function" for a in std_spec.actions.values())

    ent_svc = build_console_service(mode="standalone", demo_actor_switch=False)
    try:
        ent_spec = ent_svc.runtime.spec
        assert len(ent_spec.actions) == 33
        assert all(a.implementation_kind == "edit_function" for a in ent_spec.actions.values())

        star_svc = build_starship_console(demo_actor_switch=False)
        try:
            star_spec = star_svc.runtime.spec
            assert sorted(star_spec.actions.keys()) == [
                "claim_mission_order",
                "complete_mission_order",
                "cool_warp_core",
                "escalate_mission_order",
                "issue_mission_order",
                "jump_sector",
                "refuel_from_depot",
                "refuel_ship",
                "reject_mission_order",
            ]
            assert all(a.implementation_kind == "edit_function" for a in star_spec.actions.values())

            rep_ent = ent_svc.run_static_check(ent_svc.default_actor)
            assert rep_ent["verdict"] == "HEALTHY"
            assert rep_ent["summary"]["failed_checks"] == 0
            assert rep_ent["summary"]["total_actions"] == 33

            rep_star = star_svc.run_static_check(star_svc.default_actor)
            assert rep_star["verdict"] == "HEALTHY"
            assert rep_star["summary"]["failed_checks"] == 0
            assert rep_star["summary"]["total_actions"] == 9
        finally:
            star_svc.runtime.close()
    finally:
        ent_svc.runtime.close()
