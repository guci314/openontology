"""WO-WORKITEM-STARSHIP: M2 WorkItem Interface, RoleInbox, RoleAgent Relay & Playwright E2E."""

from __future__ import annotations

import json
from pathlib import Path
import sys

from fastapi.testclient import TestClient
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from examples.enterprise_console_app import build_console_service, build_starship_console
from open_ontology import Actor, OntologyRuntime
from open_ontology.console_server import create_console_app, start_console_server
from open_ontology.inbox import (
    WORK_ITEM_INTERFACE_NAME,
    discover_work_item_types,
    infer_work_item_descriptor,
)
from open_ontology.mcp_server import OntologyMCPServer
from open_ontology.overlay import OverlayBuilder
from pydantic import BaseModel


# ---------------------------------------------------------------------------
# Scenario 1: Standard M2 WorkItem Discovery & MCP RoleInbox RLS
# ---------------------------------------------------------------------------
def test_scenario1_workitem_interface_discovery_and_mcp_inbox_rls() -> None:
    star_svc = build_starship_console(demo_actor_switch=True)
    ent_svc = build_console_service(mode="standalone", demo_actor_switch=True)
    try:
        star_types = discover_work_item_types(star_svc.runtime.spec)
        assert [c.__name__ for c in star_types] == ["MissionOrder"]
        assert WORK_ITEM_INTERFACE_NAME in (star_types[0].__interfaces__ or ())
        star_desc = infer_work_item_descriptor(star_svc.runtime.spec)
        assert star_desc is not None
        assert star_desc.object_type == "MissionOrder"
        assert star_desc.create_op == "issue_mission_order"
        assert star_desc.claim_op == "claim_mission_order"
        assert star_desc.accept_op == "complete_mission_order"
        assert star_desc.decline_op == "reject_mission_order"
        assert star_desc.escalate_op == "escalate_mission_order"

        ent_types = discover_work_item_types(ent_svc.runtime.spec)
        assert [c.__name__ for c in ent_types] == ["WorkCard"]
        assert WORK_ITEM_INTERFACE_NAME in (ent_types[0].__interfaces__ or ())

        # Human commander issues one Alpha order and one Beta order for navigator role
        picard = star_svc.org_directory.resolve_actor("cmd-picard")
        star_svc.runtime.submit_action(
            "ORD-ALPHA-01",
            "issue_mission_order",
            {
                "order_id": "MO-ALPHA-1",
                "title": "Alpha 星域巡航机动",
                "card_kind": "EXECUTION",
                "assignee_role": "navigator",
                "target_object_type": "Starship",
                "target_object_id": "SS-01",
                "requested_action": "jump_sector",
                "requested_params_json": '{"ship_id": "SS-01", "target_sector": "alpha", "cost_cells": 2}',
                "sector": "alpha",
            },
            picard,
        )
        star_svc.runtime.submit_action(
            "ORD-BETA-01",
            "issue_mission_order",
            {
                "order_id": "MO-BETA-1",
                "title": "Beta 隐蔽星域调遣",
                "card_kind": "EXECUTION",
                "assignee_role": "navigator",
                "target_object_type": "Starship",
                "target_object_id": "SS-02",
                "requested_action": "jump_sector",
                "requested_params_json": '{"ship_id": "SS-02", "target_sector": "alpha", "cost_cells": 2}',
                "sector": "beta",
            },
            picard,
        )

        # nav-alpha (clearance sector:alpha) polls via standard OntologyMCPServer -> sees ONLY MO-ALPHA-1
        nav_alpha = star_svc.org_directory.resolve_actor("nav-alpha")
        mcp_alpha = OntologyMCPServer(
            star_svc.runtime,
            nav_alpha,
            autonomy_controller=star_svc.autonomy_controller,
        )
        tool_names = {t["name"] for t in mcp_alpha.list_tools()}
        assert {"poll_inbox", "resolve_inbox_item"} <= tool_names

        poll_res = mcp_alpha.call_tool("poll_inbox", {})
        assert poll_res["isError"] is False
        poll_body = json.loads(poll_res["content"][0]["text"])
        assert poll_body["count"] == 1
        assert [it["item_id"] for it in poll_body["items"]] == ["MO-ALPHA-1"]
        assert "MO-BETA-1" not in json.dumps(poll_body)
        assert "MO-BOOT-01" not in json.dumps(poll_body)

        # nav-alpha attempting to resolve Beta order fails RLS fail-closed
        bad_res = mcp_alpha.call_tool(
            "resolve_inbox_item",
            {"item_id": "MO-BETA-1", "decision": "complete", "note": "cross sector attempt"},
        )
        assert bad_res["isError"] is True

        # nav-alpha resolves MO-ALPHA-1 cleanly via MCP resolve_inbox_item
        ok_res = mcp_alpha.call_tool(
            "resolve_inbox_item",
            {"item_id": "MO-ALPHA-1", "decision": "complete", "note": "Alpha 领航确认执行"},
        )
        assert ok_res["isError"] is False
        ok_body = json.loads(ok_res["content"][0]["text"])
        assert ok_body["ok"] is True and ok_body["committed"] is True
        assert ok_body["outcome"] == "COMPLETED"

        StarshipCls = star_svc.runtime.spec.get_object_type("Starship")
        ship1 = star_svc.runtime.get_object(StarshipCls, "SS-01", picard)
        assert ship1.sector == "alpha"
        assert ship1.fuel_cells == 6
    finally:
        star_svc.close()
        star_svc.runtime.close()
        ent_svc.close()
        ent_svc.runtime.close()


# ---------------------------------------------------------------------------
# Scenario 2: Human Order -> Single RoleAgent Completion + Append-Only TelemetryLog
# ---------------------------------------------------------------------------
def test_scenario2_human_order_single_agent_auto_execution_and_append_only_log() -> None:
    svc = build_starship_console(demo_actor_switch=True)
    try:
        client = TestClient(create_console_app(svc))
        picard_hdr = {"X-Actor-Id": "cmd-picard"}
        picard = svc.org_directory.resolve_actor("cmd-picard")

        r_disp = client.post(
            "/api/app/agents/workers/dispatch",
            headers=picard_hdr,
            json={"preset_id": "starship_short_jump"},
        )
        assert r_disp.status_code == 200
        j_disp = r_disp.json()
        assert j_disp["ok"] is True and j_disp["dispatched"] is True
        order_id = j_disp["order_id"]
        assert order_id

        r_tick = client.post(
            "/api/app/agents/workers/tick",
            headers=picard_hdr,
            json={"max_rounds": 1},
        )
        assert r_tick.status_code == 200
        j_tick = r_tick.json()
        assert j_tick["rounds_executed"] == 1
        assert len(j_tick["steps"]) == 1
        step = j_tick["steps"][0]
        assert step["actor_role"] == "navigator"
        assert step["outcome"] == "COMPLETED"
        assert step["committed"] is True
        assert step["item_id"] == order_id

        StarshipCls = svc.runtime.spec.get_object_type("Starship")
        WarpCoreCls = svc.runtime.spec.get_object_type("WarpCore")
        MissionOrderCls = svc.runtime.spec.get_object_type("MissionOrder")
        TelemetryCls = svc.runtime.spec.get_object_type("TelemetryLog")

        ss01 = svc.runtime.get_object(StarshipCls, "SS-01", picard)
        wc1 = svc.runtime.get_object(WarpCoreCls, "WC-1", picard)
        mo = svc.runtime.get_object(MissionOrderCls, order_id, picard)
        assert ss01.sector == "beta"
        assert ss01.fuel_cells == 6
        assert wc1.thermal_load_pct == 55
        assert mo.status == "COMPLETED"

        logs = svc.runtime.query_objects(TelemetryCls, picard)
        jump_logs = [lg for lg in logs if lg.ship_id == "SS-01" and lg.event_kind == "JUMP"]
        assert len(jump_logs) == 1
        assert jump_logs[0].actor_id == "agent-nav-fleet"
        assert TelemetryCls.is_append_only() is True

        # TelemetryLog is declared __append_only__ = True -> governed action update blocked by APPEND_ONLY_VIOLATION
        class _TamperParams(BaseModel):
            log_id: str

        ov = OverlayBuilder(svc.runtime.spec, overlay_id="tamper_probe", require_x_prefix=False)

        @ov.add_edit_function("tamper_log", params=_TamperParams, touched_object_types=("TelemetryLog",))
        def _tamper(ctx, params: _TamperParams) -> None:
            row = ctx.require(TelemetryCls, params.log_id)
            ctx.modify(row, summary="tampered")

        ov.add_action("tamper_log", edit_function="tamper_log", allowed_roles=("commander",), affects_source=False)
        probe_rt = OntologyRuntime(ov.build(), db_path=":memory:", world_mode="standalone")
        try:
            probe_rt.put_object(jump_logs[0], actor=picard)
            sim_tamper = probe_rt.simulate_action("tamper_log", {"log_id": jump_logs[0].log_id}, picard)
            assert sim_tamper.valid is False
            assert sim_tamper.error_code == "APPEND_ONLY_VIOLATION"
        finally:
            probe_rt.close()
    finally:
        svc.close()
        svc.runtime.close()


# ---------------------------------------------------------------------------
# Scenario 3: Human Order -> 2 RoleAgents Cross-Role Relay (Fuel + Overheat)
# ---------------------------------------------------------------------------
def test_scenario3_human_order_two_role_agents_cross_role_relay() -> None:
    svc = build_starship_console(demo_actor_switch=True)
    try:
        client = TestClient(create_console_app(svc))
        picard_hdr = {"X-Actor-Id": "cmd-picard"}
        picard = svc.org_directory.resolve_actor("cmd-picard")

        # 1) Long-range omega jump (cost_cells=10 > SS-01 current fuel 8)
        r_disp = client.post(
            "/api/app/agents/workers/dispatch",
            headers=picard_hdr,
            json={"preset_id": "starship_relay_omega"},
        )
        assert r_disp.status_code == 200
        parent_id = r_disp.json()["order_id"]

        r_tick = client.post(
            "/api/app/agents/workers/tick",
            headers=picard_hdr,
            json={"max_rounds": 3},
        )
        assert r_tick.status_code == 200
        j_tick = r_tick.json()
        assert j_tick["rounds_executed"] == 3
        steps = j_tick["steps"]

        delegated = next(
            (s for s in steps if s["round_index"] == 1 and s["outcome"] == "DELEGATED_SUBTASK"),
            None,
        )
        assert delegated is not None
        assert delegated["actor_role"] == "navigator"
        assert delegated["target_assignee_role"] == "chief_engineer"
        assert delegated["simulated_error_code"] == "INSUFFICIENT_FUEL"
        child_id = delegated["spawned_item_id"]
        assert child_id

        eng_done = next(
            (
                s
                for s in steps
                if s["round_index"] == 2
                and s["actor_role"] == "chief_engineer"
                and s["outcome"] == "COMPLETED"
            ),
            None,
        )
        assert eng_done is not None and eng_done["item_id"] == child_id

        nav_done = next(
            (
                s
                for s in steps
                if s["round_index"] == 3
                and s["actor_role"] == "navigator"
                and s["outcome"] == "COMPLETED"
            ),
            None,
        )
        assert nav_done is not None and nav_done["item_id"] == parent_id

        StarshipCls = svc.runtime.spec.get_object_type("Starship")
        DepotCls = svc.runtime.spec.get_object_type("FuelDepot")
        MissionOrderCls = svc.runtime.spec.get_object_type("MissionOrder")
        TelemetryCls = svc.runtime.spec.get_object_type("TelemetryLog")

        ss01 = svc.runtime.get_object(StarshipCls, "SS-01", picard)
        depot_a = svc.runtime.get_object(DepotCls, "DEPOT-ALPHA", picard)
        parent_mo = svc.runtime.get_object(MissionOrderCls, parent_id, picard)
        child_mo = svc.runtime.get_object(MissionOrderCls, child_id, picard)

        assert depot_a.reserve_cells == 26  # 30 - 4
        assert ss01.sector == "omega"
        assert ss01.fuel_cells == 2  # (8 + 4) - 10
        assert child_mo.parent_order_id == parent_id
        assert parent_mo.status == "COMPLETED"
        assert child_mo.status == "COMPLETED"

        logs = svc.runtime.query_objects(TelemetryCls, picard)
        ev_kinds = {lg.event_kind for lg in logs if lg.ship_id == "SS-01"}
        assert {"DEPOT_REFUEL", "JUMP"} <= ev_kinds

        # 2) Verify WARP_CORE_OVERHEAT also triggers navigator -> chief_engineer cooling relay
        WarpCoreCls = svc.runtime.spec.get_object_type("WarpCore")
        wc2 = svc.runtime.get_object(WarpCoreCls, "WC-2", picard)
        svc.runtime.put_object(wc2.model_copy(update={"thermal_load_pct": 92}), actor=picard)
        r_overheat = client.post(
            "/api/app/agents/workers/dispatch",
            headers=picard_hdr,
            json={
                "action": "issue_mission_order",
                "params": {
                    "order_id": "MO-OVERHEAT-1",
                    "title": "过热条件测试跃迁",
                    "card_kind": "EXECUTION",
                    "assignee_role": "navigator",
                    "target_object_type": "Starship",
                    "target_object_id": "SS-02",
                    "requested_action": "jump_sector",
                    "requested_params_json": '{"ship_id": "SS-02", "target_sector": "gamma", "cost_cells": 2}',
                    "sector": "beta",
                },
            },
        )
        assert r_overheat.status_code == 200
        t_overheat = client.post(
            "/api/app/agents/workers/tick",
            headers=picard_hdr,
            json={"max_rounds": 3},
        ).json()
        assert any(
            s["outcome"] == "DELEGATED_SUBTASK" and s["simulated_error_code"] == "WARP_CORE_OVERHEAT"
            for s in t_overheat["steps"]
        )
        assert svc.runtime.get_object(StarshipCls, "SS-02", picard).sector == "gamma"
        assert svc.runtime.get_object(WarpCoreCls, "WC-2", picard).thermal_load_pct == 82  # (92 - 30) + 20
    finally:
        svc.close()
        svc.runtime.close()


# ---------------------------------------------------------------------------
# Scenario 4: Ceiling Escalation -> APPROVAL in /app/inbox + SoD -> Settlement
# ---------------------------------------------------------------------------
def test_scenario4_ceiling_escalation_sod_guard_and_commander_signoff() -> None:
    svc = build_starship_console(demo_actor_switch=True)
    try:
        client = TestClient(create_console_app(svc))
        picard_hdr = {"X-Actor-Id": "cmd-picard"}
        picard = svc.org_directory.resolve_actor("cmd-picard")

        r_disp = client.post(
            "/api/app/agents/workers/dispatch",
            headers=picard_hdr,
            json={"preset_id": "starship_deep_space_escalate"},
        )
        assert r_disp.status_code == 200
        parent_id = r_disp.json()["order_id"]

        r_tick = client.post(
            "/api/app/agents/workers/tick",
            headers=picard_hdr,
            json={"max_rounds": 3},
        )
        assert r_tick.status_code == 200
        steps = r_tick.json()["steps"]
        esc_step = next((s for s in steps if s["outcome"] == "ESCALATED_TO_HUMAN"), None)
        assert esc_step is not None
        assert esc_step["actor_role"] == "chief_engineer"
        assert esc_step["target_assignee_role"] == "commander"
        approval_id = esc_step["spawned_item_id"]
        assert approval_id

        StarshipCls = svc.runtime.spec.get_object_type("Starship")
        DepotCls = svc.runtime.spec.get_object_type("FuelDepot")
        # Physical state strictly untouched prior to human signoff
        assert svc.runtime.get_object(StarshipCls, "SS-01", picard).fuel_cells == 8
        assert svc.runtime.get_object(DepotCls, "DEPOT-ALPHA", picard).reserve_cells == 30

        # Self-approval attempt by requester agent-eng-scotty MUST fail SoD
        r_sod = client.post(
            f"/api/work-queue/{approval_id}/resolve",
            headers={"X-Actor-Id": "agent-eng-scotty"},
            json={"decision": "approve", "note": "试图自批"},
        )
        assert r_sod.json()["ok"] is False
        assert r_sod.json()["error_code"] == "SOD_SELF_APPROVAL_FORBIDDEN"

        # Commander previews diff and signs off via /api/work-queue/{id}/resolve
        r_prev = client.get(
            f"/api/app/work-queue/{approval_id}/preview",
            headers={"X-Actor-Id": "cmd-picard", "X-Surface": "app"},
        )
        assert r_prev.status_code == 200
        assert r_prev.json()["valid"] is True
        assert len(r_prev.json()["changes"]) >= 2

        r_ok = client.post(
            f"/api/work-queue/{approval_id}/resolve",
            headers={"X-Actor-Id": "cmd-picard", "X-Surface": "app"},
            json={"decision": "approve", "note": "指挥官特批超限补能"},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["ok"] is True

        assert svc.runtime.get_object(StarshipCls, "SS-01", picard).fuel_cells == 20
        assert svc.runtime.get_object(DepotCls, "DEPOT-ALPHA", picard).reserve_cells == 18

        # Final tick lets navigator complete the waiting jump order
        r_fin = client.post(
            "/api/app/agents/workers/tick",
            headers=picard_hdr,
            json={"max_rounds": 2},
        )
        assert r_fin.status_code == 200
        assert any(
            s["item_id"] == parent_id and s["outcome"] == "COMPLETED"
            for s in r_fin.json()["steps"]
        )
        ss01 = svc.runtime.get_object(StarshipCls, "SS-01", picard)
        assert ss01.sector == "gamma"
        assert ss01.fuel_cells == 2
    finally:
        svc.close()
        svc.runtime.close()


# ---------------------------------------------------------------------------
# Scenario 5: Red Emergency Halt Circuit Breaker -> Zero Writes
# ---------------------------------------------------------------------------
def test_scenario5_emergency_halt_stops_both_role_agents_with_zero_writes() -> None:
    svc = build_starship_console(demo_actor_switch=True)
    try:
        client = TestClient(create_console_app(svc))
        picard_hdr = {"X-Actor-Id": "cmd-picard"}

        # Queue one order for each Role Agent
        assert (
            client.post(
                "/api/app/agents/workers/dispatch",
                headers=picard_hdr,
                json={"preset_id": "starship_short_jump"},
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/app/agents/workers/dispatch",
                headers=picard_hdr,
                json={
                    "action": "issue_mission_order",
                    "params": {
                        "order_id": "MO-ENG-HALT-1",
                        "title": "待机补能指令",
                        "card_kind": "EXECUTION",
                        "assignee_role": "chief_engineer",
                        "target_object_type": "Starship",
                        "target_object_id": "SS-01",
                        "requested_action": "refuel_from_depot",
                        "requested_params_json": '{"ship_id": "SS-01", "depot_id": "DEPOT-ALPHA", "added_cells": 2}',
                        "sector": "alpha",
                    },
                },
            ).status_code
            == 200
        )

        fp_before = client.get("/api/meta").json()["state_fingerprint"]

        r_halt = client.post(
            "/api/app/workforce/policy",
            headers=picard_hdr,
            json={"emergency_halt": True, "halt_reason": "突发星域风暴全局急停"},
        )
        assert r_halt.status_code == 200
        assert r_halt.json()["emergency_halt"] is True

        r_tick = client.post(
            "/api/app/agents/workers/tick",
            headers=picard_hdr,
            json={"max_rounds": 3},
        )
        assert r_tick.status_code == 200
        j_tick = r_tick.json()
        assert len(j_tick["steps"]) == 2
        assert all(s["outcome"] == "EMERGENCY_HALTED" for s in j_tick["steps"])
        assert all(s["committed"] is False for s in j_tick["steps"])
        assert {s["actor_role"] for s in j_tick["steps"]} == {"navigator", "chief_engineer"}
        assert client.get("/api/meta").json()["state_fingerprint"] == fp_before
    finally:
        svc.close()
        svc.runtime.close()


# ---------------------------------------------------------------------------
# Security & Status Regression: Dispatch Allowlist (403) & Unknown IDs (404)
# ---------------------------------------------------------------------------
def test_security_dispatch_allowlist_and_unknown_worker_or_preset_404() -> None:
    svc = build_starship_console(demo_actor_switch=True)
    try:
        client = TestClient(create_console_app(svc))
        picard_hdr = {"X-Actor-Id": "cmd-picard"}
        picard = svc.org_directory.resolve_actor("cmd-picard")
        fp_before = client.get("/api/meta").json()["state_fingerprint"]

        # 1. Arbitrary non-WorkItem business action on /dispatch must be rejected (no autonomy bypass)
        r_bypass = client.post(
            "/api/app/agents/workers/dispatch",
            headers=picard_hdr,
            json={
                "action": "jump_sector",
                "params": {"ship_id": "SS-01", "target_sector": "beta", "cost_cells": 2},
            },
        )
        assert r_bypass.status_code == 403
        j_bypass = r_bypass.json()
        assert j_bypass["ok"] is False
        assert j_bypass["error_code"] == "DISPATCH_ACTION_NOT_ALLOWED"
        assert j_bypass["zero_external_dirty_write"] is True
        assert client.get("/api/meta").json()["state_fingerprint"] == fp_before
        StarshipCls = svc.runtime.spec.get_object_type("Starship")
        assert svc.runtime.get_object(StarshipCls, "SS-01", picard).sector == "alpha"

        # 2. Unknown preset_id -> clean 404 OBJECT_NOT_FOUND
        r_bad_preset = client.post(
            "/api/app/agents/workers/dispatch",
            headers=picard_hdr,
            json={"preset_id": "no-such-preset"},
        )
        assert r_bad_preset.status_code == 404
        assert r_bad_preset.json()["error_code"] == "OBJECT_NOT_FOUND"
        assert client.get("/api/meta").json()["state_fingerprint"] == fp_before

        # 3. Unknown worker_id on both /app and /fde tick endpoints -> clean 404 (not 500)
        for tick_path in ("/api/app/agents/workers/tick", "/api/fde/agents/workers/tick"):
            r_tick = client.post(
                tick_path,
                headers=picard_hdr,
                json={"max_rounds": 1, "worker_id": "no-such-worker"},
            )
            assert r_tick.status_code == 404
            j_tick = r_tick.json()
            assert j_tick["ok"] is False
            assert j_tick["error_code"] == "OBJECT_NOT_FOUND"
    finally:
        svc.close()
        svc.runtime.close()

    # 4. Also verify Enterprise console without role_agent_registry blocks arbitrary dispatch & 404s unknown worker_id
    ent_svc = build_console_service(mode="standalone", demo_actor_switch=True)
    try:
        ent_client = TestClient(create_console_app(ent_svc))
        ent_hdr = {"X-Actor-Id": ent_svc.default_actor.actor_id}
        ent_fp_before = ent_client.get("/api/meta").json()["state_fingerprint"]
        r_ent_bypass = ent_client.post(
            "/api/app/agents/workers/dispatch",
            headers=ent_hdr,
            json={"action": "post_journal_entry", "params": {}},
        )
        assert r_ent_bypass.status_code == 403
        assert r_ent_bypass.json()["error_code"] == "DISPATCH_ACTION_NOT_ALLOWED"
        assert ent_client.get("/api/meta").json()["state_fingerprint"] == ent_fp_before

        for tick_path in ("/api/app/agents/workers/tick", "/api/fde/agents/workers/tick"):
            r_ent_tick = ent_client.post(
                tick_path,
                headers=ent_hdr,
                json={"max_rounds": 1, "worker_id": "no-such-worker"},
            )
            assert r_ent_tick.status_code == 404
            assert r_ent_tick.json()["error_code"] == "OBJECT_NOT_FOUND"
    finally:
        ent_svc.close()
        ent_svc.runtime.close()


# ---------------------------------------------------------------------------
# Headless Chromium Playwright E2E on Starship /app/workforce & /fde/agents
# ---------------------------------------------------------------------------
def test_playwright_starship_workforce_relay_and_fde_sightline() -> None:
    playwright_sync = pytest.importorskip("playwright.sync_api")
    sync_playwright = playwright_sync.sync_playwright

    dist_index = ROOT / "web" / "dist" / "index.html"
    assert dist_index.is_file(), f"Frontend dist build missing at {dist_index}"

    svc = build_starship_console(demo_actor_switch=True)
    handle = start_console_server(
        svc, host="127.0.0.1", port=0, static_dir=ROOT / "web" / "dist"
    )

    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[str] = []
    bad_responses: list[str] = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            page.on("requestfailed", lambda req: failed_requests.append(f"{req.method} {req.url}"))
            page.on(
                "response",
                lambda resp: bad_responses.append(f"{resp.status} {resp.url}")
                if resp.status >= 400
                else None,
            )

            # 1. /app/workforce viewport & overflow checks (1440x900 & 1280x800)
            page.goto(f"{handle.base_url}/app/workforce", wait_until="networkidle")
            page.wait_for_selector('[data-testid="role-agent-workbench"]')
            page.wait_for_selector('[data-testid="role-worker-card-worker-navigator"]')
            page.wait_for_selector('[data-testid="role-worker-card-worker-engineer"]')
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            hdr_1440 = page.locator("header").bounding_box()
            assert hdr_1440 is not None and hdr_1440["height"] <= 76

            page.set_viewport_size({"width": 1280, "height": 800})
            page.wait_for_timeout(100)
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.set_viewport_size({"width": 1440, "height": 900})

            # 2. Dispatch cross-role relay preset and trigger 3-round relay tick
            with page.expect_response(
                lambda r: r.url.endswith("/api/app/agents/workers/dispatch")
                and r.request.method == "POST"
            ) as disp_info:
                page.get_by_test_id("quick-order-starship_relay_omega").click()
            assert disp_info.value.status == 200
            page.wait_for_selector('[data-testid="quick-order-notice"]')

            with page.expect_response(
                lambda r: r.url.endswith("/api/app/agents/workers/tick")
                and r.request.method == "POST"
            ) as tick_info:
                page.get_by_test_id("role-agent-tick-relay-btn").click()
            assert tick_info.value.status == 200
            page.wait_for_selector('[data-testid="role-agent-run-feed"]')

            feed_text = page.get_by_test_id("role-agent-run-feed").inner_text()
            assert "跨岗派单" in feed_text
            assert "轮机" in feed_text
            assert "自动完单" in feed_text
            assert "Enterprise" in feed_text

            ss01_resp = page.request.get(f"{handle.base_url}/api/objects/Starship/SS-01")
            assert ss01_resp.status == 200
            ss01_props = ss01_resp.json()["item"]["properties"]
            assert ss01_props["sector"] == "omega"
            assert ss01_props["fuel_cells"] == 2

            # 3. Navigate to /fde/agents and verify WarpCore.calibration_code masking & side-channel gate
            page.goto(f"{handle.base_url}/fde/agents", wait_until="networkidle")
            page.wait_for_selector('[data-testid="fde-role-workers-panel"]')
            page.get_by_test_id("fde-agent-role-navigator").click()

            with page.expect_response(
                lambda r: r.url.endswith("/api/fde/agents/sightline-sql")
                and r.request.method == "POST"
            ) as masked_info:
                page.get_by_test_id("fde-sql-preset-masked").click()
            assert masked_info.value.status == 200
            page.wait_for_selector('[data-testid="fde-sightline-results"]')
            masked_text = page.get_by_test_id("fde-sightline-results").inner_text()
            assert "***MASKED***" in masked_text
            assert "CAL-MK4-991" not in masked_text

            with page.expect_response(
                lambda r: r.url.endswith("/api/fde/agents/sightline-sql")
                and r.request.method == "POST"
            ) as side_info:
                page.get_by_test_id("fde-sql-preset-sidechannel").click()
            assert side_info.value.status == 200
            page.wait_for_selector('[data-testid="fde-sightline-blocked"]')
            side_text = page.get_by_test_id("fde-sightline-blocked").inner_text()
            assert "SQL_MASKED_FIELD_PREDICATE_FORBIDDEN" in side_text

            browser.close()
    finally:
        handle.stop()

    assert console_errors == [], f"Browser console errors: {console_errors}"
    assert page_errors == [], f"Uncaught page errors: {page_errors}"
    assert failed_requests == [], f"Failed requests: {failed_requests}"
    assert bad_responses == [], f"HTTP >=400 responses: {bad_responses}"
