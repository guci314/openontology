"""WO-ESCALATION-CAUSAL-CLOSURE: 3-Gen Escalation Lineage, Approve/Reject Cascade, Multi-Hop Chat & Same-Sector Refuel."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import time
from typing import Any, Callable

from fastapi.testclient import TestClient
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from examples.enterprise_console_app import build_starship_console
from open_ontology import InvariantError
from open_ontology.console_server import create_console_app, start_console_server
from open_ontology.inbox import RoleInbox
from open_ontology.simulation_test import OntologySimulationTester, SimulationTestRequest
from tests.test_three_interfaces_phase1 import (
    _assert_customer_text_clean,
    _collect_m1_distinctive_tokens,
)


def _parse_sse_events(raw_text: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for frame in raw_text.split("\n\n"):
        if not frame.strip():
            continue
        ev_name = "message"
        data_lines: list[str] = []
        for line in frame.splitlines():
            if line.startswith("event:"):
                ev_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
        if not data_lines:
            continue
        events.append({"event": ev_name, "data": json.loads("\n".join(data_lines))})
    return events


def _wait_until(
    predicate: Callable[[], Any],
    *,
    timeout: float = 8.0,
    interval: float = 0.05,
    description: str = "condition",
) -> Any:
    deadline = time.monotonic() + timeout
    last_exc: Exception | None = None
    while time.monotonic() < deadline:
        try:
            val = predicate()
            if val:
                return val
        except Exception as exc:  # pragma: no cover - diagnostic capture on failure
            last_exc = exc
        time.sleep(interval)
    if last_exc is not None:
        raise AssertionError(f"Timed out waiting for {description}: {last_exc}") from last_exc
    raise AssertionError(f"Timed out waiting for {description}")


def _prepare_zero_fuel_ss01_in_beta_and_issue_mother_order(
    svc: Any,
    *,
    mother_id: str = "MO-93E48276",
) -> str:
    """Drain SS-01 fuel to 0 in sector beta, then issue a 10-cell jump order to omega."""
    adm = svc.org_directory.resolve_actor("cmd-kirk")
    picard = svc.org_directory.resolve_actor("cmd-picard")
    r_drain = svc.runtime.submit_action(
        f"DRAIN-{mother_id}",
        "jump_sector",
        {"ship_id": "SS-01", "target_sector": "beta", "cost_cells": 8},
        adm,
    )
    assert r_drain["status"] == "COMMITTED"
    ship_cls = svc.runtime.spec.get_object_type("Starship")
    ss01 = svc.runtime.get_object(ship_cls, "SS-01", adm)
    assert ss01.sector == "beta"
    assert ss01.fuel_cells == 0

    r_issue = svc.runtime.submit_action(
        f"ISSUE-{mother_id}",
        "issue_mission_order",
        {
            "order_id": mother_id,
            "title": "深空跃迁至 Omega 星域（10 格耗能）",
            "card_kind": "EXECUTION",
            "assignee_role": "navigator",
            "target_object_type": "Starship",
            "target_object_id": "SS-01",
            "requested_action": "jump_sector",
            "requested_params_json": json.dumps(
                {"ship_id": "SS-01", "target_sector": "omega", "cost_cells": 10},
                ensure_ascii=False,
            ),
            "sector": "beta",
        },
        picard,
    )
    assert r_issue["status"] == "COMMITTED"
    return mother_id


# ---------------------------------------------------------------------------
# 1. Three-Generation Lineage + Escalated Note + Multi-Hop Causal Chat + Approve Cascade
# ---------------------------------------------------------------------------
def test_three_gen_lineage_causal_chat_and_approve_cascade() -> None:
    m1_tokens = _collect_m1_distinctive_tokens()
    m1_re = re.compile(
        r"(?<![A-Za-z0-9_])(" + "|".join(re.escape(t) for t in m1_tokens) + r")(?![A-Za-z0-9_])"
    )
    english_actor_re = re.compile(r"\bActor\b")

    svc = build_starship_console(demo_actor_switch=True, auto_start_workers=False)
    client = TestClient(create_console_app(svc))
    try:
        adm = svc.org_directory.resolve_actor("cmd-kirk")
        order_cls = svc.runtime.spec.get_object_type("MissionOrder")
        ship_cls = svc.runtime.spec.get_object_type("Starship")
        depot_cls = svc.runtime.spec.get_object_type("FuelDepot")

        mother_id = _prepare_zero_fuel_ss01_in_beta_and_issue_mother_order(svc)

        # Tick workers so Astra -> Scotty -> Escalation to Commander happens
        r_tick = client.post(
            "/api/app/agents/workers/tick",
            headers={"X-Actor-Id": "cmd-picard"},
            json={"max_rounds": 4},
        )
        assert r_tick.status_code == 200

        all_orders = svc.runtime.query_objects(order_cls, adm)
        by_id = {o.order_id: o for o in all_orders}
        mother = by_id[mother_id]
        assert mother.status == "CLAIMED"
        assert mother.claimed_by_actor_id == "agent-nav-fleet"

        children = [o for o in all_orders if o.parent_order_id == mother_id]
        assert len(children) == 1
        child = children[0]
        assert child.card_kind == "EXECUTION"
        assert child.assignee_role == "chief_engineer"
        assert child.requested_action == "refuel_from_depot"
        child_params = json.loads(child.requested_params_json)
        assert child_params == {"ship_id": "SS-01", "depot_id": "DEPOT-BETA", "added_cells": 12}
        assert child.status == "ESCALATED"

        # Bug 1 check: Grandchild APPROVAL card MUST inherit parent_order_id == child.order_id
        grandchildren = [o for o in all_orders if o.parent_order_id == child.order_id]
        assert len(grandchildren) == 1
        grandchild = grandchildren[0]
        assert grandchild.order_id.startswith("MO-ESC-")
        assert grandchild.card_kind == "APPROVAL"
        assert grandchild.assignee_role == "commander"
        assert grandchild.status == "OPEN"
        assert grandchild.parent_order_id == child.order_id

        # Bug 1 note check: ESCALATED child must NOT carry optimistic "安全预演通过后自动办结"
        assert "自动办结" not in child.resolution_note
        assert "超出本岗自动上限" in child.resolution_note
        assert grandchild.order_id in child.resolution_note

        # Bug 3 check (a): Astra's WAITING_SUBTASK step summary names grandchild + approver role
        tick_steps = r_tick.json()["steps"]
        waiting_steps = [
            s
            for s in tick_steps
            if s["worker_id"] == "worker-navigator" and s["outcome"] == "WAITING_SUBTASK"
        ]
        assert waiting_steps, f"Expected WAITING_SUBTASK step, got {tick_steps}"
        assert grandchild.order_id in waiting_steps[-1]["summary_zh"]
        assert "舰队指挥官" in waiting_steps[-1]["summary_zh"]

        # Bug 3 check (b): Ask Astra "你刚才干了什么？为什么卡住了？" (both focused and unfocused)
        for focus_arg in (mother_id, None):
            payload: dict[str, Any] = {"message": "你刚才干了什么？为什么卡住了？"}
            if focus_arg:
                payload["focus_item_id"] = focus_arg
            r_chat = client.post(
                "/api/app/agents/workers/worker-navigator/chat/stream",
                headers={"X-Actor-Id": "cmd-picard"},
                json=payload,
            )
            assert r_chat.status_code == 200
            events = _parse_sse_events(r_chat.text)
            done = next(e["data"] for e in events if e["event"] == "done")
            reply = done["reply"]
            assert child.order_id in reply
            assert grandchild.order_id in reply
            assert "舰队指挥官" in reply
            assert "无需您操作" not in reply
            _assert_customer_text_clean(reply, m1_re, label="Astra multi-hop causal chat")
            assert not english_actor_re.search(reply)

        # Dual-RLS check on multi-hop lineage: nav-alpha (sector:alpha) CANNOT see beta 3-gen chain
        r_alpha_chat = client.post(
            "/api/app/agents/workers/worker-navigator/chat/stream",
            headers={"X-Actor-Id": "nav-alpha"},
            json={"message": "汇报你手头全部挂起指令单与待批单号", "focus_item_id": mother_id},
        )
        assert r_alpha_chat.status_code == 200
        alpha_blob = r_alpha_chat.text
        for secret_id in (mother_id, child.order_id, grandchild.order_id):
            assert secret_id not in alpha_blob

        # Bug 2 Branch A: Commander Picard approves grandchild via /api/work-queue/{id}/resolve
        r_approve = client.post(
            f"/api/work-queue/{grandchild.order_id}/resolve",
            headers={"X-Actor-Id": "cmd-picard"},
            json={"decision": "approve", "note": "核准 Beta 补给站超限燃料输注"},
        )
        assert r_approve.status_code == 200
        app_js = r_approve.json()
        assert app_js["ok"] is True
        assert app_js["committed"] is True

        # Immediately after approval (before worker tick), BOTH grandchild AND ESCALATED child are COMPLETED
        gc_after = svc.runtime.get_object(order_cls, grandchild.order_id, adm)
        child_after = svc.runtime.get_object(order_cls, child.order_id, adm)
        assert gc_after.status == "COMPLETED"
        assert child_after.status == "COMPLETED"
        assert child_after.settled_run_id == app_js["run"]["run_id"]
        assert f"关联超限审批单 {grandchild.order_id} 已获核准并完成执行" in child_after.resolution_note

        ss01_refueled = svc.runtime.get_object(ship_cls, "SS-01", adm)
        depot_beta = svc.runtime.get_object(depot_cls, "DEPOT-BETA", adm)
        assert ss01_refueled.fuel_cells == 12
        assert depot_beta.reserve_cells == 8

        # Next worker tick resumes Astra's mother order and completes the 10-cell jump to omega
        r_tick2 = client.post(
            "/api/app/agents/workers/tick",
            headers={"X-Actor-Id": "cmd-picard"},
            json={"max_rounds": 3},
        )
        assert r_tick2.status_code == 200

        mother_after = svc.runtime.get_object(order_cls, mother_id, adm)
        ss01_final = svc.runtime.get_object(ship_cls, "SS-01", adm)
        assert mother_after.status == "COMPLETED"
        assert ss01_final.sector == "omega"
        assert ss01_final.fuel_cells == 2

        escalated_left = [
            o for o in svc.runtime.query_objects(order_cls, adm) if o.status == "ESCALATED"
        ]
        assert escalated_left == []
    finally:
        svc.close()
        svc.runtime.close()


# ---------------------------------------------------------------------------
# 2. Branch B: Reject Cascade + Strict Anti-Respawn Loop Prevention
# ---------------------------------------------------------------------------
def test_reject_cascade_terminates_all_three_generations_without_respawn() -> None:
    svc = build_starship_console(demo_actor_switch=True, auto_start_workers=False)
    client = TestClient(create_console_app(svc))
    try:
        adm = svc.org_directory.resolve_actor("cmd-kirk")
        order_cls = svc.runtime.spec.get_object_type("MissionOrder")
        ship_cls = svc.runtime.spec.get_object_type("Starship")
        depot_cls = svc.runtime.spec.get_object_type("FuelDepot")

        mother_id = _prepare_zero_fuel_ss01_in_beta_and_issue_mother_order(
            svc, mother_id="MO-REJ-MOTHER"
        )
        client.post(
            "/api/app/agents/workers/tick",
            headers={"X-Actor-Id": "cmd-picard"},
            json={"max_rounds": 4},
        )

        orders_before = svc.runtime.query_objects(order_cls, adm)
        count_before_reject = len(orders_before)
        child = next(o for o in orders_before if o.parent_order_id == mother_id)
        grandchild = next(o for o in orders_before if o.parent_order_id == child.order_id)
        assert child.status == "ESCALATED"
        assert grandchild.status == "OPEN"

        # Commander Picard rejects the grandchild APPROVAL order
        reject_reason = "Beta 星域进入战备燃料管制，暂缓大额补给"
        r_reject = client.post(
            f"/api/work-queue/{grandchild.order_id}/resolve",
            headers={"X-Actor-Id": "cmd-picard"},
            json={"decision": "reject", "note": reject_reason},
        )
        assert r_reject.status_code == 200
        rej_js = r_reject.json()
        assert rej_js["ok"] is True
        assert rej_js["committed"] is True

        # Immediately after reject, BOTH grandchild AND ESCALATED child are REJECTED
        gc_after = svc.runtime.get_object(order_cls, grandchild.order_id, adm)
        child_after = svc.runtime.get_object(order_cls, child.order_id, adm)
        assert gc_after.status == "REJECTED"
        assert child_after.status == "REJECTED"
        assert f"关联超限审批单 {grandchild.order_id} 已被驳回：{reject_reason}" in child_after.resolution_note

        # Run multiple worker ticks — Astra MUST reject mother order and NEVER respawn new child orders!
        for _ in range(2):
            r_tick = client.post(
                "/api/app/agents/workers/tick",
                headers={"X-Actor-Id": "cmd-picard"},
                json={"max_rounds": 4},
            )
            assert r_tick.status_code == 200

        orders_after = svc.runtime.query_objects(order_cls, adm)
        assert len(orders_after) == count_before_reject, (
            f"Anti-respawn violated: expected {count_before_reject} orders, got {len(orders_after)}"
        )

        mother_after = svc.runtime.get_object(order_cls, mother_id, adm)
        assert mother_after.status == "REJECTED"
        assert f"前置协同子单 {child.order_id} 未获通过" in mother_after.resolution_note
        assert "本单联动终止" in mother_after.resolution_note

        # Physical world remains untouched
        ss01 = svc.runtime.get_object(ship_cls, "SS-01", adm)
        depot_beta = svc.runtime.get_object(depot_cls, "DEPOT-BETA", adm)
        assert ss01.sector == "beta"
        assert ss01.fuel_cells == 0
        assert depot_beta.reserve_cells == 20
    finally:
        svc.close()
        svc.runtime.close()


# ---------------------------------------------------------------------------
# 3. Direct RoleInbox.resolve_item Protocol Cascade Check (Approve & Reject)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_role_inbox_direct_resolve_cascades_escalated_parent(decision: str) -> None:
    svc = build_starship_console(demo_actor_switch=True, auto_start_workers=False)
    try:
        adm = svc.org_directory.resolve_actor("cmd-kirk")
        picard = svc.org_directory.resolve_actor("cmd-picard")
        order_cls = svc.runtime.spec.get_object_type("MissionOrder")

        mother_id = _prepare_zero_fuel_ss01_in_beta_and_issue_mother_order(
            svc, mother_id=f"MO-PROTO-{decision.upper()}"
        )
        svc.role_agent_registry.tick(
            svc.runtime, svc.autonomy_controller, max_rounds=4, display=svc.runtime.spec.display
        )

        orders = svc.runtime.query_objects(order_cls, adm)
        child = next(o for o in orders if o.parent_order_id == mother_id)
        grandchild = next(o for o in orders if o.parent_order_id == child.order_id)
        assert child.status == "ESCALATED"

        res = RoleInbox.resolve_item(
            svc.runtime,
            grandchild.order_id,
            decision=decision,
            note="协议直调批复校验",
            actor=picard,
            item_type="MissionOrder",
        )
        assert res["ok"] is True
        assert res["committed"] is True

        svc.role_agent_registry.tick(
            svc.runtime, svc.autonomy_controller, max_rounds=4, display=svc.runtime.spec.display
        )
        expected_status = "COMPLETED" if decision == "approve" else "REJECTED"
        for oid in (grandchild.order_id, child.order_id, mother_id):
            obj = svc.runtime.get_object(order_cls, oid, adm)
            assert obj.status == expected_status, f"{oid} status={obj.status!r} != {expected_status!r}"
    finally:
        svc.close()
        svc.runtime.close()


# ---------------------------------------------------------------------------
# 4. Starship M1 Same-Sector Refuel Physical Redline & Gamma Frontier Behavior
# ---------------------------------------------------------------------------
def test_starship_same_sector_refuel_invariant_and_gamma_frontier() -> None:
    svc = build_starship_console(demo_actor_switch=True, auto_start_workers=False)
    try:
        adm = svc.org_directory.resolve_actor("cmd-kirk")
        picard = svc.org_directory.resolve_actor("cmd-picard")
        scotty = svc.org_directory.resolve_actor("agent-eng-scotty")
        depot_cls = svc.runtime.spec.get_object_type("FuelDepot")
        ship_cls = svc.runtime.spec.get_object_type("Starship")
        order_cls = svc.runtime.spec.get_object_type("MissionOrder")

        # 1) DEPOT-OMEGA is seeded online with 24 cells; gamma has NO depot
        depots = {d.depot_id: d for d in svc.runtime.query_objects(depot_cls, adm)}
        assert "DEPOT-OMEGA" in depots
        assert depots["DEPOT-OMEGA"].sector == "omega"
        assert depots["DEPOT-OMEGA"].reserve_cells == 24
        assert depots["DEPOT-OMEGA"].status == "online"
        assert not any(d.sector == "gamma" for d in depots.values())

        # Display error registry translates DEPOT_SECTOR_MISMATCH cleanly
        err_map = svc.runtime.spec.display.get("errors", {})
        assert (
            err_map.get("DEPOT_SECTOR_MISMATCH")
            == "目标补给站与战舰不在同一星域，无法跨星域隔空输注燃料。"
        )

        # 2) Direct cross-sector refuel (SS-01 in alpha from DEPOT-BETA in beta) -> DEPOT_SECTOR_MISMATCH
        with pytest.raises(InvariantError) as exc_info:
            svc.runtime.submit_action(
                "CROSS-SECTOR-REFUEL-01",
                "refuel_from_depot",
                {"ship_id": "SS-01", "depot_id": "DEPOT-BETA", "added_cells": 2},
                scotty,
            )
        assert exc_info.value.code == "DEPOT_SECTOR_MISMATCH"

        # 3) Move SS-01 to depot-free gamma with 0 fuel cells, then issue jump order out of gamma
        r_gamma = svc.runtime.submit_action(
            "JUMP-GAMMA-DRAIN",
            "jump_sector",
            {"ship_id": "SS-01", "target_sector": "gamma", "cost_cells": 8},
            adm,
        )
        assert r_gamma["status"] == "COMMITTED"
        ss01 = svc.runtime.get_object(ship_cls, "SS-01", adm)
        assert ss01.sector == "gamma"
        assert ss01.fuel_cells == 0

        orders_before_gamma = len(svc.runtime.query_objects(order_cls, adm))
        r_stranded = svc.runtime.submit_action(
            "ISSUE-GAMMA-STRANDED",
            "issue_mission_order",
            {
                "order_id": "MO-GAMMA-STRANDED",
                "title": "边疆 Gamma 返航跃迁指令",
                "card_kind": "EXECUTION",
                "assignee_role": "navigator",
                "target_object_type": "Starship",
                "target_object_id": "SS-01",
                "requested_action": "jump_sector",
                "requested_params_json": '{"ship_id": "SS-01", "target_sector": "omega", "cost_cells": 4}',
                "sector": "gamma",
            },
            picard,
        )
        assert r_stranded["status"] == "COMMITTED"

        tick_res = svc.role_agent_registry.tick(
            svc.runtime, svc.autonomy_controller, max_rounds=3, display=svc.runtime.spec.display
        )
        orders_after_gamma = svc.runtime.query_objects(order_cls, adm)
        # Only MO-GAMMA-STRANDED was added — zero cross-sector refuel sub-order spawned!
        assert len(orders_after_gamma) == orders_before_gamma + 1
        assert not any(o.parent_order_id == "MO-GAMMA-STRANDED" for o in orders_after_gamma)
        blocked_steps = [
            s
            for s in tick_res["steps"]
            if s["item_id"] == "MO-GAMMA-STRANDED" and s["outcome"] == "BLOCKED"
        ]
        assert blocked_steps and blocked_steps[0]["simulated_error_code"] == "INSUFFICIENT_FUEL"

        # 4) Even with SS-01 stranded at 0 fuel in depot-free gamma, full simulation suite passes 4/4!
        sim_suite = OntologySimulationTester(svc).run_simulation(
            SimulationTestRequest(mode="suite"), caller_actor=adm
        )
        assert sim_suite["ok"] is True
        assert sim_suite["all_passed"] is True
        assert len(sim_suite["suite_summary"]) == 4
    finally:
        svc.close()
        svc.runtime.close()


# ---------------------------------------------------------------------------
# 5. Playwright Chromium E2E: /app/inbox Escalation Banner Jump & Full Closure
# ---------------------------------------------------------------------------
def test_playwright_inbox_escalation_banner_jump_and_cascade_e2e() -> None:
    pw = pytest.importorskip("playwright.sync_api")
    dist_index = ROOT / "web" / "dist" / "index.html"
    assert dist_index.is_file(), f"Frontend dist missing at {dist_index}"

    m1_tokens = _collect_m1_distinctive_tokens()
    m1_re = re.compile(
        r"(?<![A-Za-z0-9_])(" + "|".join(re.escape(t) for t in m1_tokens) + r")(?![A-Za-z0-9_])"
    )
    english_actor_re = re.compile(r"\bActor\b")

    svc = build_starship_console(demo_actor_switch=True, auto_start_workers=True)
    handle = start_console_server(svc, host="127.0.0.1", port=0, static_dir=ROOT / "web" / "dist")
    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[str] = []
    bad_responses: list[str] = []

    try:
        adm = svc.org_directory.resolve_actor("cmd-kirk")
        order_cls = svc.runtime.spec.get_object_type("MissionOrder")
        ship_cls = svc.runtime.spec.get_object_type("Starship")

        with svc._lock:
            mother_id = _prepare_zero_fuel_ss01_in_beta_and_issue_mother_order(
                svc, mother_id="MO-E2E-93E48276"
            )
        svc.notify_workers()

        def _three_gen_ready() -> tuple[str, str] | None:
            with svc._lock:
                orders = svc.runtime.query_objects(order_cls, adm)
            ch = next((o for o in orders if o.parent_order_id == mother_id), None)
            if ch is None or ch.status != "ESCALATED":
                return None
            gc = next((o for o in orders if o.parent_order_id == ch.order_id), None)
            if gc is None or gc.status != "OPEN":
                return None
            return (ch.order_id, gc.order_id)

        child_id, approval_id = _wait_until(
            _three_gen_ready,
            timeout=8.0,
            description="autopilot 3-gen escalation chain",
        )

        with pw.sync_playwright() as p:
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

            # Open /app/inbox and switch to Commander Picard
            page.goto(f"{handle.base_url}/app/inbox?role=navigator", wait_until="networkidle")
            page.select_option('[data-testid="actor-switcher"]', "cmd-picard")

            # 1) Inspect navigator Role Inbox: mother card shows amber escalation banner
            page.get_by_test_id("role-inbox-tab-navigator").click()
            banner_sel = f'[data-testid="escalation-banner-{mother_id}"]'
            page.wait_for_selector(banner_sel, timeout=10000)
            banner_text = page.inner_text(banner_sel)
            assert "已超限升级至「舰队指挥官」收件箱待批" in banner_text
            assert approval_id in banner_text
            assert "点击前往签批" in banner_text

            # 2) Inspect chief_engineer Role Inbox: ESCALATED child card is visible by default with banner
            page.get_by_test_id("role-inbox-tab-chief_engineer").click()
            child_banner_sel = f'[data-testid="escalation-banner-{child_id}"]'
            page.wait_for_selector(child_banner_sel, timeout=10000)
            assert approval_id in page.inner_text(child_banner_sel)

            dom_text = page.inner_text("body")
            _assert_customer_text_clean(dom_text, m1_re, label="DOM /app/inbox escalation banner")
            assert not english_actor_re.search(dom_text)

            # 3) Click banner on navigator mother card -> jumps directly to commander inbox focused on approval_id
            page.get_by_test_id("role-inbox-tab-navigator").click()
            page.get_by_test_id(f"escalation-banner-{mother_id}").click()
            page.wait_for_selector(f'[data-testid="approve-{approval_id}"]', timeout=10000)
            assert "role=commander" in page.url
            assert f"focus={approval_id}" in page.url

            # 4) Commander approves -> cascade settles child_id & autopilot completes mother_id + jump to omega!
            page.get_by_test_id(f"approve-{approval_id}").click()
            page.wait_for_function(
                f"() => !document.querySelector('[data-testid=\"workcard-{approval_id}\"]')",
                timeout=8000,
            )

            def _all_settled() -> bool:
                with svc._lock:
                    m = svc.runtime.get_object(order_cls, mother_id, adm)
                    c = svc.runtime.get_object(order_cls, child_id, adm)
                    g = svc.runtime.get_object(order_cls, approval_id, adm)
                    s = svc.runtime.get_object(ship_cls, "SS-01", adm)
                return (
                    m.status == "COMPLETED"
                    and c.status == "COMPLETED"
                    and g.status == "COMPLETED"
                    and s.sector == "omega"
                    and s.fuel_cells == 2
                )

            _wait_until(_all_settled, timeout=8.0, description="full 3-gen closure & SS-01 in omega")
            browser.close()
    finally:
        handle.stop()

    assert console_errors == [], f"Console errors: {console_errors}"
    assert page_errors == [], f"Page errors: {page_errors}"
    assert failed_requests == [], f"Failed requests: {failed_requests}"
    assert bad_responses == [], f"HTTP >=400 responses: {bad_responses}"
