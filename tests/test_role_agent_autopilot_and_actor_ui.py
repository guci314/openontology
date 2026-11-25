"""WO-AGENT-AUTOPILOT: Event-Driven RoleAgent Autopilot, M2 Actor Identity & 1 Role = 1 Inbox UI."""

from __future__ import annotations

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

from examples.enterprise_console_app import build_console_service, build_starship_console
from open_ontology import Actor
from open_ontology.console_server import (
    ConsoleService,
    _intersect_clearance_tags,
    create_console_app,
    start_console_server,
)
from open_ontology.org_authority import OrgMember
from open_ontology.role_agent import RoleAgentWorker
from tests.test_three_interfaces_phase1 import (
    _assert_customer_text_clean,
    _collect_m1_distinctive_tokens,
)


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


# ---------------------------------------------------------------------------
# 1. First-class M2 Actor Identity & Unified actor_directory / bootstrap
# ---------------------------------------------------------------------------
def test_actor_m2_identity_and_directory_bootstrap() -> None:
    human = Actor(
        actor_id="h-1",
        role="commander",
        clearance_tags={"*"},
        display_name="舰队指挥官 Picard",
        actor_kind="human",
    )
    assert human.label() == "舰队指挥官 Picard"
    anon = Actor(actor_id="raw-id", role="viewer")
    assert anon.label() == "raw-id"

    member_agent = OrgMember(
        user_id="agent-ops-01",
        display_name="巡检员零号",
        role="operator",
        unit_id="U1",
        participant_kind="agent",
    )
    assert member_agent.participant_kind == "agent"

    svc = build_starship_console(demo_actor_switch=True, auto_start_workers=False)
    try:
        picard = svc.org_directory.resolve_actor("cmd-picard")
        assert picard.actor_kind == "human"
        assert "Picard" in picard.label()

        astra = svc.org_directory.resolve_actor("agent-nav-fleet")
        assert astra.actor_kind == "agent"
        assert "Astra" in astra.label()

        worker_nav = next(
            w for w in svc.role_agent_registry.list_workers() if w.worker_id == "worker-navigator"
        )
        resolved_w = worker_nav.resolve_actor()
        assert resolved_w.actor_kind == "agent"
        assert resolved_w.actor_id == "agent-nav-fleet"

        client = TestClient(create_console_app(svc))
        meta = client.get("/api/meta").json()
        boot = client.get("/api/console/bootstrap").json()
        assert meta["autopilot"]["running"] is False
        assert boot["actor_directory"] == meta["actor_directory"]

        directory = meta["actor_directory"]
        assert directory["cmd-kirk"]["actor_kind"] == "human"
        assert directory["cmd-picard"]["actor_kind"] == "human"
        assert directory["nav-alpha"]["actor_kind"] == "human"
        assert directory["agent-nav-fleet"]["actor_kind"] == "agent"
        assert directory["agent-nav-fleet"]["worker_id"] == "worker-navigator"
        assert directory["agent-eng-scotty"]["actor_kind"] == "agent"
        assert directory["agent-eng-scotty"]["worker_id"] == "worker-engineer"

        # FDE-provisioned digital worker enters actor_directory with actor_kind="agent"
        r_prov = client.post(
            "/api/fde/agents/instances",
            headers={"X-Actor-Id": "cmd-kirk"},
            json={
                "role": "navigator",
                "actor_id": "agent-nav-scout",
                "display_name": "领航哨兵 Scout",
                "clearance_tags": ["sector:alpha"],
                "initial_mode": "AUTO_UNDER_CEILING",
                "max_value": 5,
                "sync_to_org_directory": True,
                "unit_id": "UNIT-NAV",
            },
        )
        assert r_prov.status_code == 200
        updated_dir = client.get("/api/console/bootstrap").json()["actor_directory"]
        assert updated_dir["agent-nav-scout"]["actor_kind"] == "agent"
        assert updated_dir["agent-nav-scout"]["display_name"] == "领航哨兵 Scout"
        assert updated_dir["agent-nav-scout"]["worker_id"]
    finally:
        svc.close()
        svc.runtime.close()


# ---------------------------------------------------------------------------
# 2. Same-Role Multi-Actor Claimed Mutex Guard (Zero Duplicate Execution)
# ---------------------------------------------------------------------------
def test_same_role_multi_agent_mutex_prevents_double_claim() -> None:
    svc = build_starship_console(demo_actor_switch=True, auto_start_workers=False)
    try:
        wingman = RoleAgentWorker(
            worker_id="worker-navigator-wingman",
            display_name="领航副驾 Wingman",
            actor=Actor(
                actor_id="agent-nav-wingman",
                role="navigator",
                clearance_tags={"*"},
                display_name="领航副驾 Wingman",
                actor_kind="agent",
            ),
            description="同岗备勤领航员",
        )
        svc.role_agent_registry.register(wingman)

        MissionOrderCls = svc.runtime.spec.get_object_type("MissionOrder")
        StarshipCls = svc.runtime.spec.get_object_type("Starship")
        picard = svc.org_directory.resolve_actor("cmd-picard")
        wingman_actor = wingman.resolve_actor()

        # Case A: Item explicitly claimed by wingman MUST be skipped by Astra
        svc.runtime.submit_action(
            "ORD-CLAIMED-BY-WINGMAN",
            "issue_mission_order",
            {
                "order_id": "MO-CLAIM-LOCK",
                "title": "Wingman 已认领短距机动",
                "card_kind": "EXECUTION",
                "assignee_role": "navigator",
                "target_object_type": "Starship",
                "target_object_id": "SS-01",
                "requested_action": "jump_sector",
                "requested_params_json": '{"ship_id": "SS-01", "target_sector": "beta", "cost_cells": 2}',
                "sector": "alpha",
            },
            picard,
        )
        svc.runtime.submit_action(
            "CLM-LOCK",
            "claim_mission_order",
            {"order_id": "MO-CLAIM-LOCK", "note": "Wingman 抢单接手"},
            wingman_actor,
        )

        res_astra = svc.role_agent_registry.tick(
            svc.runtime,
            svc.autonomy_controller,
            max_rounds=1,
            worker_id="worker-navigator",
            display=svc._merged_display(),
        )
        assert not any(
            s["item_id"] == "MO-CLAIM-LOCK" and s["outcome"] == "COMPLETED"
            for s in res_astra["steps"]
        )
        assert svc.runtime.get_object(StarshipCls, "SS-01", picard).sector == "alpha"
        assert svc.runtime.get_object(StarshipCls, "SS-01", picard).fuel_cells == 8

        # Now let wingman complete its own claimed card -> executes cleanly once (fuel 8 -> 6)
        res_wing = svc.role_agent_registry.tick(
            svc.runtime,
            svc.autonomy_controller,
            max_rounds=1,
            worker_id="worker-navigator-wingman",
            display=svc._merged_display(),
        )
        assert any(
            s["item_id"] == "MO-CLAIM-LOCK" and s["outcome"] == "COMPLETED"
            for s in res_wing["steps"]
        )
        assert svc.runtime.get_object(StarshipCls, "SS-01", picard).sector == "beta"
        assert svc.runtime.get_object(StarshipCls, "SS-01", picard).fuel_cells == 6

        # Case B: Unclaimed card for role with 2 active workers executes AT MOST ONCE
        svc.runtime.submit_action(
            "ORD-SINGLE-RUN",
            "issue_mission_order",
            {
                "order_id": "MO-ONE-SHOT",
                "title": "同岗双机互斥单次执行验证",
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
        res_both = svc.role_agent_registry.tick(
            svc.runtime,
            svc.autonomy_controller,
            max_rounds=1,
            display=svc._merged_display(),
        )
        completed_steps = [
            s for s in res_both["steps"] if s["item_id"] == "MO-ONE-SHOT" and s["outcome"] == "COMPLETED"
        ]
        assert len(completed_steps) == 1
        assert svc.runtime.get_object(MissionOrderCls, "MO-ONE-SHOT", picard).status == "COMPLETED"
        assert svc.runtime.get_object(StarshipCls, "SS-01", picard).fuel_cells == 4
    finally:
        svc.close()
        svc.runtime.close()


# ---------------------------------------------------------------------------
# 3. Real Background Event-Driven Autopilot (Zero Manual Tick Calls!)
# ---------------------------------------------------------------------------
def test_autopilot_background_relay_escalation_halt_and_shutdown() -> None:
    svc = build_console_service(
        mode="starship",
        demo_actor_switch=True,
        auto_start_workers=True,
    )
    # Use brisk poll cadence in test so O(1) idle anti-spam also gets exercised repeatedly
    svc.start_worker_autopilot(poll_interval_seconds=0.1)
    client = TestClient(create_console_app(svc))
    StarshipCls = svc.runtime.spec.get_object_type("Starship")
    picard = svc.org_directory.resolve_actor("cmd-picard")
    picard_hdr = {"X-Actor-Id": "cmd-picard"}
    nav_hdr = {"X-Actor-Id": "nav-alpha"}

    try:
        assert svc.role_agent_registry.autopilot_status()["running"] is True

        # Non-admin toggle MUST fail closed with 403
        r_denied = client.post(
            "/api/app/agents/autopilot",
            headers=nav_hdr,
            json={"running": False},
        )
        assert r_denied.status_code == 403

        # A) Dispatch cross-role relay preset -> NO /tick call! Autopilot finishes Astra->Scotty->Astra
        r_disp1 = client.post(
            "/api/app/agents/workers/dispatch",
            headers=picard_hdr,
            json={"preset_id": "starship_relay_omega"},
        )
        assert r_disp1.status_code == 200

        def _omega_done() -> bool:
            ss01 = svc.runtime.get_object(StarshipCls, "SS-01", picard)
            return ss01.sector == "omega" and ss01.fuel_cells == 2

        _wait_until(_omega_done, timeout=6.0, description="background relay to omega")

        snap1 = client.get("/api/app/agents/workers", headers=picard_hdr).json()
        assert snap1["autopilot"]["running"] is True
        nav_card = next(w for w in snap1["workers"] if w["worker_id"] == "worker-navigator")
        eng_card = next(w for w in snap1["workers"] if w["worker_id"] == "worker-engineer")
        assert nav_card["completed_item_count"] >= 1
        assert eng_card["completed_item_count"] >= 1
        assert any(it["item_id"] == r_disp1.json()["order_id"] for it in nav_card["work_items"])

        # O(1) idle anti-spam: waiting 0.35s (~3 poll cycles) while idle MUST NOT emit IDLE/duplicate steps
        run_count_before = len(snap1["recent_runs"])
        assert not any(r["outcome"] == "IDLE" for r in snap1["recent_runs"])
        time.sleep(0.35)
        snap_idle = client.get("/api/app/agents/workers", headers=picard_hdr).json()
        assert len(snap_idle["recent_runs"]) == run_count_before
        assert not any(r["outcome"] == "IDLE" for r in snap_idle["recent_runs"])

        # B) Deep-space escalation (18 cells > 8 ceiling) -> Scotty escalates APPROVAL to commander
        r_disp2 = client.post(
            "/api/app/agents/workers/dispatch",
            headers=picard_hdr,
            json={"preset_id": "starship_deep_space_escalate"},
        )
        assert r_disp2.status_code == 200
        parent_id = r_disp2.json()["order_id"]

        def _escalated_approval_id() -> str | None:
            wk = client.get("/api/app/agents/workers", headers=picard_hdr).json()
            eng = next(w for w in wk["workers"] if w["worker_id"] == "worker-engineer")
            for it in eng["work_items"]:
                if it["card_kind"] == "APPROVAL" and it["is_active"]:
                    return str(it["item_id"])
            return None

        approval_id = _wait_until(
            _escalated_approval_id,
            timeout=6.0,
            description="background escalation APPROVAL card",
        )
        eng_after_esc = next(
            w
            for w in client.get("/api/app/agents/workers", headers=picard_hdr).json()["workers"]
            if w["worker_id"] == "worker-engineer"
        )
        esc_entry = next(it for it in eng_after_esc["work_items"] if it["item_id"] == approval_id)
        assert esc_entry["requester_actor_id"] == "agent-eng-scotty"
        assert esc_entry["assignee_role"] == "commander"

        # Picard signs off -> event wakes background navigator Astra to complete jump to gamma!
        r_resolve = client.post(
            f"/api/work-queue/{approval_id}/resolve",
            headers=picard_hdr,
            json={"decision": "approve", "note": "舰长核准超限补能"},
        )
        assert r_resolve.status_code == 200 and r_resolve.json()["ok"] is True

        _wait_until(
            lambda: svc.runtime.get_object(StarshipCls, "SS-01", picard).sector == "gamma",
            timeout=6.0,
            description="background Astra completing jump to gamma after commander approval",
        )
        assert parent_id is not None

        # C) Emergency halt blocks background autopilot zero writes, then resuming drains queue!
        r_halt = client.post(
            "/api/app/workforce/policy",
            headers=picard_hdr,
            json={"emergency_halt": True, "halt_reason": "演习急停熔断"},
        )
        assert r_halt.status_code == 200 and r_halt.json()["emergency_halt"] is True

        fuel_before_halt = svc.runtime.get_object(StarshipCls, "SS-01", picard).fuel_cells
        r_disp_halt = client.post(
            "/api/app/agents/workers/dispatch",
            headers=picard_hdr,
            json={"preset_id": "starship_short_jump"},
        )
        assert r_disp_halt.status_code == 200
        halted_oid = r_disp_halt.json()["order_id"]

        time.sleep(0.35)
        assert svc.runtime.get_object(StarshipCls, "SS-01", picard).fuel_cells == fuel_before_halt
        MissionOrderCls = svc.runtime.spec.get_object_type("MissionOrder")
        assert svc.runtime.get_object(MissionOrderCls, halted_oid, picard).status == "OPEN"

        # Lift halt -> event wakes autopilot -> executes pending order automatically!
        r_resume = client.post(
            "/api/app/workforce/policy",
            headers=picard_hdr,
            json={"emergency_halt": False},
        )
        assert r_resume.status_code == 200 and r_resume.json()["emergency_halt"] is False

        _wait_until(
            lambda: svc.runtime.get_object(MissionOrderCls, halted_oid, picard).status == "COMPLETED",
            timeout=6.0,
            description="pending order completion once emergency halt is lifted",
        )

        # D) Stop/restart autopilot via API and verify clean shutdown on svc.close()
        r_stop = client.post(
            "/api/app/agents/autopilot",
            headers=picard_hdr,
            json={"running": False},
        )
        assert r_stop.status_code == 200
        assert r_stop.json()["autopilot"]["running"] is False

        r_start = client.post(
            "/api/app/agents/autopilot",
            headers=picard_hdr,
            json={"running": True, "poll_interval_seconds": 0.1},
        )
        assert r_start.status_code == 200
        assert r_start.json()["autopilot"]["running"] is True
    finally:
        svc.close()
        assert svc.role_agent_registry.autopilot_status()["running"] is False
        svc.runtime.close()


# ---------------------------------------------------------------------------
# 4. Cross-Role EXECUTION Preview via Worker Identity & RLS No-Escalation
# ---------------------------------------------------------------------------
def test_cross_role_diff_preview_worker_identity_and_rls_redteam() -> None:
    assert _intersect_clearance_tags({"sector:alpha"}, {"*"}) == {"sector:alpha"}
    assert _intersect_clearance_tags({"*"}, {"sector:alpha"}) == {"sector:alpha"}
    assert _intersect_clearance_tags({"sector:alpha", "sector:beta"}, {"sector:beta"}) == {
        "sector:beta"
    }
    assert _intersect_clearance_tags(set(), {"*"}) == set()

    svc = build_starship_console(demo_actor_switch=True, auto_start_workers=False)
    client = TestClient(create_console_app(svc))
    picard = svc.org_directory.resolve_actor("cmd-picard")
    try:
        # 1) Issue EXECUTION order assigned to navigator; commander previews it via Astra worker
        svc.runtime.submit_action(
            "ORD-PREV-ALPHA",
            "issue_mission_order",
            {
                "order_id": "MO-PREV-01",
                "title": "核查进取号短距跃迁预演",
                "card_kind": "EXECUTION",
                "assignee_role": "navigator",
                "target_object_type": "Starship",
                "target_object_id": "SS-01",
                "requested_action": "jump_sector",
                "requested_params_json": '{"ship_id": "SS-01", "target_sector": "beta", "cost_cells": 2}',
                "sector": "alpha",
            },
            picard,
        )
        r_prev = client.get(
            "/api/app/work-queue/MO-PREV-01/preview",
            headers={"X-Actor-Id": "cmd-picard"},
        )
        assert r_prev.status_code == 200
        js = r_prev.json()
        assert js["valid"] is True
        assert js["preview_actor_id"] == "agent-nav-fleet"
        assert "Astra" in js["preview_actor_name"]
        assert len(js["changes"]) >= 1

        # 2) Red-Team privilege-escalation probe:
        # Card sits in sector:alpha (readable by nav-alpha), targets SS-02 in sector:beta!
        # Even though agent-nav-fleet holds {"*"}, caller nav-alpha holds only {"sector:alpha"}
        # -> intersected clearance MUST remain {"sector:alpha"} and deny target access.
        svc.runtime.submit_action(
            "ORD-REDTEAM-BETA",
            "issue_mission_order",
            {
                "order_id": "MO-REDTEAM-01",
                "title": "Alpha 入口试探 Beta 舰船",
                "card_kind": "EXECUTION",
                "assignee_role": "navigator",
                "target_object_type": "Starship",
                "target_object_id": "SS-02",
                "requested_action": "jump_sector",
                "requested_params_json": '{"ship_id": "SS-02", "target_sector": "alpha", "cost_cells": 2}',
                "sector": "alpha",
            },
            picard,
        )
        r_red = client.get(
            "/api/app/work-queue/MO-REDTEAM-01/preview",
            headers={"X-Actor-Id": "nav-alpha"},
        )
        assert r_red.status_code == 200
        red_js = r_red.json()
        assert red_js["valid"] is False
        assert red_js["error_code"] in ("PERMISSION_DENIED", "OBJECT_NOT_FOUND", "PREVIEW_UNAVAILABLE")
        assert red_js["changes"] == []

        # 3) Cross-role restricted caller ALSO cannot escalate clearance via worker borrow:
        cross_restricted = Actor(
            actor_id="cmd-alpha-obs",
            role="commander",
            clearance_tags={"sector:alpha"},
            display_name="Alpha 督查员",
            actor_kind="human",
        )
        cross_red_js = svc.preview_work_queue_item("MO-REDTEAM-01", cross_restricted)
        assert cross_red_js["preview_actor_id"] == "agent-nav-fleet"
        assert cross_red_js["valid"] is False
        assert cross_red_js["error_code"] in (
            "PERMISSION_DENIED",
            "OBJECT_NOT_FOUND",
            "PREVIEW_UNAVAILABLE",
        )
        assert cross_red_js["changes"] == []
    finally:
        svc.close()
        svc.runtime.close()


# ---------------------------------------------------------------------------
# 5. Playwright E2E: Autopilot Zero-Click Flow + 1 Role = 1 Inbox + ActorBadge
# ---------------------------------------------------------------------------
def test_playwright_autopilot_one_role_one_inbox_and_actor_ui() -> None:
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

            # 1) /app/workforce shows autopilot running & actor identity without manual ticks
            page.goto(f"{handle.base_url}/app/workforce", wait_until="networkidle")
            page.wait_for_selector('[data-testid="role-agent-autopilot-badge"]')
            assert "后台值守运行中" in page.inner_text('[data-testid="role-agent-autopilot-badge"]')
            nav_worker_card = page.inner_text('[data-testid="role-worker-card-worker-navigator"]')
            eng_worker_card = page.inner_text('[data-testid="role-worker-card-worker-engineer"]')
            assert "领航岗位智能体 Astra" in nav_worker_card
            assert "轮机岗位智能体 Scotty" in eng_worker_card

            workforce_body = page.inner_text("body")
            _assert_customer_text_clean(workforce_body, m1_re, label="DOM /app/workforce")
            assert not english_actor_re.search(workforce_body)

            # Dispatch deep-space 18-cell order (NO manual tick clicked!)
            with page.expect_response(
                lambda r: r.url.endswith("/api/app/agents/workers/dispatch")
                and r.request.method == "POST"
            ) as disp_resp:
                page.get_by_test_id("quick-order-starship_deep_space_escalate").click()
            assert disp_resp.value.status == 200
            page.wait_for_selector('[data-testid="quick-order-notice"]')

            # 2) Jump into navigator's Role Inbox via embedded penetration CTA
            page.get_by_test_id("worker-open-inbox-worker-navigator").click()
            page.wait_for_selector('[data-testid="role-inbox-tabs"]')
            assert "/app/inbox" in page.url
            assert "role=navigator" in page.url

            # Roster strip shows BOTH human and digital worker sharing the navigator inbox
            page.wait_for_selector('[data-testid="role-inbox-roster"]')
            roster_text = page.inner_text('[data-testid="role-inbox-roster"]')
            assert "Alpha 领航员" in roster_text
            assert "领航岗位智能体 Astra" in roster_text

            # 3) Overview ALL tab as cmd-kirk (admin): MO-BOOT-01 is in spectator mode by default!
            page.get_by_test_id("role-inbox-tab-ALL").click()
            page.wait_for_selector('[data-testid="spectator-banner-MO-BOOT-01"]')
            assert "只读旁观视角" in page.inner_text('[data-testid="spectator-banner-MO-BOOT-01"]')
            assert page.locator('[data-testid="approve-MO-BOOT-01"]').count() == 0
            # Emergency override collapse toggle exists for admin
            page.get_by_test_id("admin-override-toggle-MO-BOOT-01").click()
            page.wait_for_selector('[data-testid="approve-MO-BOOT-01"]')

            # Layout geometry check (1440x900 and 1280x800) + zero jargon / zero "Actor"
            for width, height in ((1440, 900), (1280, 800)):
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(80)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.set_viewport_size({"width": 1440, "height": 900})
            hdr_box = page.locator("header").bounding_box()
            assert hdr_box is not None and hdr_box["height"] <= 76

            inbox_body = page.inner_text("body")
            _assert_customer_text_clean(inbox_body, m1_re, label="DOM /app/inbox")
            assert not english_actor_re.search(inbox_body)

            # Navigator inbox shows claimed order with Astra in-progress badge
            page.wait_for_function(
                "() => Array.from(document.querySelectorAll('[data-testid^=\"workcard-claimer-\"]')).some((el) => (el.textContent || '').includes('Astra'))",
                timeout=10000,
            )

            # Check chief_engineer tab (toggle all to inspect escalated subtask linking parent_order_id)
            page.get_by_test_id("role-inbox-tab-chief_engineer").click()
            page.get_by_test_id("inbox-toggle-completed").click()
            page.wait_for_function(
                "() => Array.from(document.querySelectorAll('[data-testid^=\"parent-order-link-\"]')).length > 0",
                timeout=10000,
            )

            # 4) Switch persona to cmd-picard -> commander Role Inbox shows escalated APPROVAL card automatically!
            page.select_option('[data-testid="actor-switcher"]', "cmd-picard")
            page.wait_for_selector('[data-testid="role-inbox-tab-commander"]')
            page.get_by_test_id("role-inbox-tab-commander").click()

            # Wait for auto-refresh (2.5s) / autopilot escalation card MO-ESC-... with Scotty requester badge
            page.wait_for_function(
                "() => Array.from(document.querySelectorAll('[data-testid^=\"workcard-MO-ESC-\"]')).length > 0",
                timeout=12000,
            )
            esc_card_testid = page.evaluate(
                "() => document.querySelector('[data-testid^=\"workcard-MO-ESC-\"]')?.getAttribute('data-testid')"
            )
            assert esc_card_testid is not None
            esc_id = esc_card_testid.removeprefix("workcard-")
            assert "轮机岗位智能体 Scotty" in page.inner_text(
                f'[data-testid="workcard-requester-{esc_id}"]'
            )
            page.wait_for_selector(f'[data-testid="workcard-preview-{esc_id}"]')

            # Commander approves -> NO manual tick! Autopilot Astra finishes jump to gamma automatically!
            page.get_by_test_id(f"approve-{esc_id}").click()
            page.wait_for_function(
                f"() => !document.querySelector('[data-testid=\"workcard-{esc_id}\"]')",
                timeout=8000,
            )

            _wait_until(
                lambda: (
                    page.request.get(f"{handle.base_url}/api/objects/Starship/SS-01")
                    .json()["item"]["properties"]["sector"]
                    == "gamma"
                ),
                timeout=8.0,
                description="SS-01 reaching gamma autonomously in E2E",
            )

            browser.close()
    finally:
        handle.stop()

    assert console_errors == [], f"Console errors: {console_errors}"
    assert page_errors == [], f"Page errors: {page_errors}"
    assert failed_requests == [], f"Failed requests: {failed_requests}"
    assert bad_responses == [], f"HTTP >=400 responses: {bad_responses}"
