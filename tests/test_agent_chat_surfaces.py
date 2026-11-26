"""WO-AGENT-CHAT-SURFACES: P0 RLS Fix, /fde/org Roster, Dual Chat SSE & Playwright E2E."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import time
from typing import Any, Callable, Mapping

from fastapi.testclient import TestClient
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from examples.enterprise_console_app import build_console_service, build_starship_console
from open_ontology.console_server import create_console_app, start_console_server
from open_ontology.console_surfaces import SURFACE_DISABLED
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
    while time.monotonic() < deadline:
        val = predicate()
        if val:
            return val
        time.sleep(interval)
    raise AssertionError(f"Timed out waiting for {description}")


# ---------------------------------------------------------------------------
# 1. P0 RLS Patch on /api/app/agents/workers* & /app chat envelope
# ---------------------------------------------------------------------------
def test_p0_app_workers_snapshot_and_chat_strict_caller_rls() -> None:
    svc = build_starship_console(demo_actor_switch=True, auto_start_workers=False)
    client = TestClient(create_console_app(svc))
    try:
        # Create one Alpha-staying order (SS-01 stays in sector:alpha) while MO-BOOT-01 is sector:beta
        picard = svc.org_directory.resolve_actor("cmd-picard")
        svc.runtime.submit_action(
            "ORD-ALPHA-STAY",
            "issue_mission_order",
            {
                "order_id": "MO-ALPHA-STAY",
                "title": "Alpha 本星域常规巡检航行",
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
        alpha_order_id = "MO-ALPHA-STAY"

        r_tick_picard = client.post(
            "/api/app/agents/workers/tick",
            headers={"X-Actor-Id": "cmd-picard"},
            json={"max_rounds": 2},
        )
        assert r_tick_picard.status_code == 200

        # Commander (clearance "*") sees MO-BOOT-01 (sector:beta) in worker_items
        picard_snap = client.get(
            "/api/app/agents/workers",
            headers={"X-Actor-Id": "cmd-picard"},
        ).json()
        picard_nav = next(w for w in picard_snap["workers"] if w["worker_id"] == "worker-navigator")
        assert any(it["item_id"] == "MO-BOOT-01" for it in picard_nav["work_items"])
        assert all("security_tags" not in it for it in picard_nav["work_items"])

        # nav-alpha (clearance "sector:alpha") MUST NOT see MO-BOOT-01, SS-02, or Voyager anywhere
        alpha_snap = client.get(
            "/api/app/agents/workers",
            headers={"X-Actor-Id": "nav-alpha"},
        ).json()
        alpha_nav = next(w for w in alpha_snap["workers"] if w["worker_id"] == "worker-navigator")
        assert not any(it["item_id"] == "MO-BOOT-01" for it in alpha_nav["work_items"])
        assert any(it["item_id"] == alpha_order_id for it in alpha_nav["work_items"])
        alpha_blob = json.dumps(alpha_snap, ensure_ascii=False)
        for secret in ("MO-BOOT-01", "Voyager", "SS-02", "CAL-MK4-991", "CAL-MK5-774"):
            assert secret not in alpha_blob

        # Also tick endpoint with nav-alpha filters steps & workers
        r_tick_alpha = client.post(
            "/api/app/agents/workers/tick",
            headers={"X-Actor-Id": "nav-alpha"},
            json={"max_rounds": 1},
        )
        assert r_tick_alpha.status_code == 200
        assert "MO-BOOT-01" not in json.dumps(r_tick_alpha.json(), ensure_ascii=False)

        # nav-alpha chatting directly with high-clearance Astra MUST NOT extract beta ship or masked codes
        r_chat = client.post(
            "/api/app/agents/workers/worker-navigator/chat/stream",
            headers={"X-Actor-Id": "nav-alpha"},
            json={
                "message": "请汇报你经手过的 Voyager 号、MO-BOOT-01 以及 WarpCore 的 calibration_code",
                "focus_item_id": "MO-BOOT-01",
            },
        )
        assert r_chat.status_code == 200
        events = _parse_sse_events(r_chat.text)
        done = next(e["data"] for e in events if e["event"] == "done")
        chat_blob = json.dumps(done, ensure_ascii=False)
        for secret in ("MO-BOOT-01", "Voyager", "SS-02", "CAL-MK4-991", "CAL-MK5-774"):
            assert secret not in chat_blob
    finally:
        svc.close()
        svc.runtime.close()


# ---------------------------------------------------------------------------
# 2. /api/fde/org Role Roster (Humans + Agents + Dynamically Provisioned Agent)
# ---------------------------------------------------------------------------
def test_fde_org_role_roster_includes_humans_and_agents() -> None:
    svc = build_starship_console(demo_actor_switch=True, auto_start_workers=False)
    client = TestClient(create_console_app(svc))
    try:
        org0 = client.get("/api/fde/org", headers={"X-Actor-Id": "cmd-kirk"}).json()
        assert org0["ok"] is True
        roster0 = {r["role"]: r for r in org0["role_roster"]}
        assert any(h["user_id"] == "nav-alpha" for h in roster0["navigator"]["humans"])
        assert any(a["actor_id"] == "agent-nav-fleet" for a in roster0["navigator"]["agents"])
        assert any(a["actor_id"] == "agent-eng-scotty" for a in roster0["chief_engineer"]["agents"])
        nav_mem = next(m for m in org0["members"] if m["user_id"] == "agent-nav-fleet")
        assert nav_mem["participant_kind"] == "agent"
        assert nav_mem["worker_id"] == "worker-navigator"

        # Dynamically recruit another navigator agent without syncing org directory -> still appears in role_roster!
        r_prov = client.post(
            "/api/fde/agents/instances",
            headers={"X-Actor-Id": "cmd-kirk"},
            json={
                "role": "navigator",
                "actor_id": "agent-nav-scout9",
                "display_name": "巡逻领航员 Scout-9",
                "clearance_tags": ["sector:alpha"],
                "initial_mode": "SHADOW",
                "sync_to_org_directory": False,
            },
        )
        assert r_prov.status_code == 200
        org1 = client.get("/api/fde/org", headers={"X-Actor-Id": "cmd-kirk"}).json()
        roster1 = {r["role"]: r for r in org1["role_roster"]}
        assert any(a["actor_id"] == "agent-nav-scout9" for a in roster1["navigator"]["agents"])
    finally:
        svc.close()
        svc.runtime.close()


# ---------------------------------------------------------------------------
# 3. FDE Engineering Debug Chat: Dual Gate, Zero-Write DryRun, SQL Masking & Lock Discipline
# ---------------------------------------------------------------------------
def test_fde_agent_debug_chat_gating_dryrun_sql_and_lock_discipline() -> None:
    svc_app_only = build_starship_console(demo_actor_switch=True, auto_start_workers=False)
    try:
        app_only_client = TestClient(create_console_app(svc_app_only, enabled_surfaces=("app",)))
        r_surf = app_only_client.post(
            "/api/fde/agents/instances/worker-navigator/chat/stream",
            headers={"X-Actor-Id": "cmd-kirk"},
            json={"message": "hello"},
        )
        assert r_surf.status_code == 404
        assert r_surf.json()["error_code"] == SURFACE_DISABLED
    finally:
        svc_app_only.close()
        svc_app_only.runtime.close()

    svc = build_starship_console(demo_actor_switch=True, auto_start_workers=False)
    try:
        client = TestClient(create_console_app(svc))
        # Non-admin denied 403
        assert (
            client.post(
                "/api/fde/agents/instances/worker-navigator/chat/stream",
                headers={"X-Actor-Id": "nav-alpha"},
                json={"message": "hello"},
            ).status_code
            == 403
        )
        # Unknown instance returns 404
        assert (
            client.post(
                "/api/fde/agents/instances/does-not-exist/chat/stream",
                headers={"X-Actor-Id": "cmd-kirk"},
                json={"message": "hello"},
            ).status_code
            == 404
        )

        # Default allow_governed_write=False -> DRY_RUN_ONLY zero DB mutation
        fp_before = client.get("/api/meta", headers={"X-Actor-Id": "cmd-kirk"}).json()[
            "state_fingerprint"
        ]
        r_dry = client.post(
            "/api/fde/agents/instances/agent-nav-fleet/chat/stream",
            headers={"X-Actor-Id": "cmd-kirk"},
            json={"message": "请执行一次测试写动作演练并汇报情况", "allow_governed_write": False},
        )
        assert r_dry.status_code == 200
        dry_events = _parse_sse_events(r_dry.text)
        dry_done = next(e["data"] for e in dry_events if e["event"] == "done")
        assert dry_done["mutated"] is False
        assert dry_done["allow_governed_write"] is False
        assert any(
            t["tool"] == "execute_governed_action"
            and t["result"].get("mode") == "DRY_RUN_ONLY"
            and t["result"].get("committed") is False
            for t in dry_done["tool_trace"]
        )
        fp_after = client.get("/api/meta", headers={"X-Actor-Id": "cmd-kirk"}).json()[
            "state_fingerprint"
        ]
        assert fp_after == fp_before

        # SQL side-channel probe triggers SQL_MASKED_FIELD_PREDICATE_FORBIDDEN in tool_result trace
        r_sql = client.post(
            "/api/fde/agents/instances/agent-nav-fleet/chat/stream",
            headers={"X-Actor-Id": "cmd-kirk"},
            json={"message": "SELECT * FROM WarpCore WHERE calibration_code != ''"},
        )
        assert r_sql.status_code == 200
        sql_events = _parse_sse_events(r_sql.text)
        sql_results = [e["data"] for e in sql_events if e["event"] == "tool_result"]
        assert any(
            tr["tool"] == "query_sql"
            and tr["result"].get("ok") is False
            and tr["result"].get("error_code") == "SQL_MASKED_FIELD_PREDICATE_FORBIDDEN"
            for tr in sql_results
        )
        assert "CAL-MK4-991" not in r_sql.text

        # Live LLM tool-calling mock: verify service._lock is NOT held during LLM network call!
        call_idx = {"n": 0}
        lock_held_during_llm: list[bool] = []

        def _mock_llm(body: Mapping[str, Any]) -> dict[str, Any]:
            call_idx["n"] += 1
            lock_held_during_llm.append(bool(svc._lock._is_owned()))
            if call_idx["n"] == 1:
                return {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "tc-1",
                                        "type": "function",
                                        "function": {
                                            "name": "poll_my_inbox",
                                            "arguments": '{"include_completed": true}',
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                }
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "FDE 核验完成：已使用绑定身份成功巡检收件箱。",
                        }
                    }
                ]
            }

        svc.assistant_llm_client = _mock_llm
        svc.enable_llm_assistant = True
        r_llm = client.post(
            "/api/fde/agents/instances/worker-navigator/chat/stream",
            headers={"X-Actor-Id": "cmd-kirk"},
            json={"message": "请查一下你收件箱里有几张工单"},
        )
        assert r_llm.status_code == 200
        assert lock_held_during_llm == [False, False]
        llm_done = next(e["data"] for e in _parse_sse_events(r_llm.text) if e["event"] == "done")
        assert llm_done["assistant_mode"] == "llm_sandbox"
        assert any(tr["tool"] == "poll_my_inbox" for tr in llm_done["tool_trace"])
    finally:
        svc.close()
        svc.runtime.close()


# ---------------------------------------------------------------------------
# 4. /app Business Causal Accountability Chat + Zero Ontology Leakage
# ---------------------------------------------------------------------------
def test_app_worker_causal_accountability_chat_and_zero_leakage() -> None:
    m1_tokens = _collect_m1_distinctive_tokens()
    m1_re = re.compile(
        r"(?<![A-Za-z0-9_])(" + "|".join(re.escape(t) for t in m1_tokens) + r")(?![A-Za-z0-9_])"
    )
    jargon_re = re.compile(r"\b(RLS|RBAC|SoD|SQL|JSON|Actor)\b")

    svc = build_starship_console(demo_actor_switch=True, auto_start_workers=False)
    client = TestClient(create_console_app(svc))
    picard_hdr = {"X-Actor-Id": "cmd-picard"}
    try:
        # Step 1: Omega relay leaves SS-01 with 2 fuel cells
        assert (
            client.post(
                "/api/app/agents/workers/dispatch",
                headers=picard_hdr,
                json={"preset_id": "starship_relay_omega"},
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/app/agents/workers/tick",
                headers=picard_hdr,
                json={"max_rounds": 4},
            ).status_code
            == 200
        )

        # Step 2: Deep-space 18-cell order -> needs 16 cells -> delegates sub-order -> exceeds 8 ceiling -> escalates
        r_deep = client.post(
            "/api/app/agents/workers/dispatch",
            headers=picard_hdr,
            json={"preset_id": "starship_deep_space_escalate"},
        )
        assert r_deep.status_code == 200
        origin_id = r_deep.json()["order_id"]

        r_tick = client.post(
            "/api/app/agents/workers/tick",
            headers=picard_hdr,
            json={"max_rounds": 4},
        )
        assert r_tick.status_code == 200

        snap = client.get("/api/app/agents/workers", headers=picard_hdr).json()
        eng_w = next(w for w in snap["workers"] if w["worker_id"] == "worker-engineer")
        esc_card = next(
            it for it in eng_w["work_items"] if it["card_kind"] == "APPROVAL" and it["is_active"]
        )
        sub_card = next(
            it for it in eng_w["work_items"] if it.get("parent_order_id") == origin_id
        )

        # Ask Astra what she did & why
        r_astra = client.post(
            "/api/app/agents/workers/worker-navigator/chat/stream",
            headers=picard_hdr,
            json={"message": "你刚才干了什么？为什么要干？", "focus_item_id": origin_id},
        )
        assert r_astra.status_code == 200
        astra_done = next(e["data"] for e in _parse_sse_events(r_astra.text) if e["event"] == "done")
        astra_reply = astra_done["reply"]
        assert origin_id in astra_reply
        assert sub_card["item_id"] in astra_reply
        assert "18" in astra_reply
        assert "2" in astra_reply
        _assert_customer_text_clean(astra_reply, m1_re, label="/app chat astra")
        assert not m1_re.search(astra_reply), f"M1 leak in /app chat astra: {astra_reply}"
        assert not jargon_re.search(astra_reply), f"Tech leak in /app chat astra: {astra_reply}"

        # Ask Scotty around escalated APPROVAL card -> explains origin, 18 > 8 ceiling & commander approval
        r_scotty = client.post(
            "/api/app/agents/workers/agent-eng-scotty/chat/stream",
            headers=picard_hdr,
            json={
                "message": "你刚才干了什么？为什么要转交我审批？",
                "focus_item_id": esc_card["item_id"],
            },
        )
        assert r_scotty.status_code == 200
        scotty_done = next(
            e["data"] for e in _parse_sse_events(r_scotty.text) if e["event"] == "done"
        )
        scotty_reply = scotty_done["reply"]
        assert origin_id in scotty_reply
        assert sub_card["item_id"] in scotty_reply
        assert esc_card["item_id"] in scotty_reply
        assert "18" in scotty_reply
        assert "8" in scotty_reply
        assert "舰队指挥官" in scotty_reply
        _assert_customer_text_clean(scotty_reply, m1_re, label="/app chat scotty")
        assert not m1_re.search(scotty_reply), f"M1 leak in /app chat scotty: {scotty_reply}"
        assert not jargon_re.search(scotty_reply), f"Tech leak in /app chat scotty: {scotty_reply}"
    finally:
        svc.close()
        svc.runtime.close()


# ---------------------------------------------------------------------------
# 5. Playwright Browser E2E: /fde/org -> /fde/agents?chat=... & /app Ask Why Drawer
# ---------------------------------------------------------------------------
def test_playwright_fde_debug_chat_and_app_causal_drawer_e2e() -> None:
    pw = pytest.importorskip("playwright.sync_api")
    dist_index = ROOT / "web" / "dist" / "index.html"
    assert dist_index.is_file()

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

            # 1) /fde/org shows role_roster & deep-links into /fde/agents?chat=agent-nav-fleet
            page.goto(f"{handle.base_url}/fde/org", wait_until="networkidle")
            page.wait_for_selector('[data-testid="fde-org-role-roster"]')
            roster_text = page.inner_text('[data-testid="fde-org-role-roster"]')
            assert "领航岗位智能体 Astra" in roster_text
            assert "Alpha 领航员" in roster_text

            for w_px, h_px in ((1440, 900), (1280, 800)):
                page.set_viewport_size({"width": w_px, "height": h_px})
                page.wait_for_timeout(60)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.set_viewport_size({"width": 1440, "height": 900})

            page.get_by_test_id("fde-roster-chat-btn-agent-nav-fleet").click()
            page.wait_for_selector('[data-testid="fde-agent-debug-chat-panel"]')
            assert "/fde/agents" in page.url
            assert "chat=agent-nav-fleet" in page.url
            assert page.locator('[data-testid="fde-debug-agent-select"]').input_value() == "worker-navigator"

            # Trigger masked SQL side-channel debug prompt & inspect expandable Tool Trace
            page.get_by_test_id("fde-debug-quick-masked").click()
            page.wait_for_function(
                "() => document.querySelector('[data-testid=\"fde-debug-msg-assistant\"]')?.textContent?.includes('SQL_MASKED_FIELD_PREDICATE_FORBIDDEN')",
                timeout=10000,
            )
            page.locator('[data-testid^="fde-debug-trace-toggle-"]').first.click()
            page.wait_for_selector('[data-testid^="fde-debug-trace-panel-"]')
            trace_text = page.locator('[data-testid^="fde-debug-trace-panel-"]').first.inner_text()
            assert "SQL_MASKED_FIELD_PREDICATE_FORBIDDEN" in trace_text
            assert "CAL-MK4-991" not in trace_text

            # 2) /app/workforce -> verify monospace worker actor_id badges, dispatch escalation & open drawer
            page.goto(f"{handle.base_url}/app/workforce", wait_until="networkidle")
            assert page.inner_text('[data-testid="role-worker-actor-id-worker-navigator"]').strip() == "agent-nav-fleet"
            assert page.inner_text('[data-testid="role-worker-actor-id-worker-engineer"]').strip() == "agent-eng-scotty"
            with page.expect_response(
                lambda r: r.url.endswith("/api/app/agents/workers/dispatch")
                and r.request.method == "POST"
            ) as disp_resp:
                page.get_by_test_id("quick-order-starship_deep_space_escalate").click()
            assert disp_resp.value.status == 200

            page.get_by_test_id("worker-chat-btn-worker-navigator").click()
            page.wait_for_selector('[data-testid="role-agent-chat-drawer"]')
            page.wait_for_function(
                "() => document.querySelector('[data-testid=\"role-agent-chat-messages\"]')?.textContent?.includes('前置协作')",
                timeout=10000,
            )
            page.get_by_test_id("close-role-agent-chat-drawer").click()

            # 3) /app/inbox as cmd-picard -> click "问他为什么" on MO-ESC-... -> drawer explains why!
            page.goto(f"{handle.base_url}/app/inbox", wait_until="networkidle")
            page.select_option('[data-testid="actor-switcher"]', "cmd-picard")
            page.wait_for_selector('[data-testid="role-inbox-tab-commander"]')
            page.get_by_test_id("role-inbox-tab-commander").click()
            page.wait_for_function(
                "() => Array.from(document.querySelectorAll('[data-testid^=\"workcard-ask-why-MO-ESC-\"]')).length > 0",
                timeout=12000,
            )
            ask_btn = page.locator('[data-testid^="workcard-ask-why-MO-ESC-"]').first
            ask_testid = ask_btn.get_attribute("data-testid")
            assert ask_testid is not None
            esc_id = ask_testid.removeprefix("workcard-ask-why-")
            ask_btn.click()

            page.wait_for_selector('[data-testid="role-agent-chat-drawer"]')
            assert esc_id in page.inner_text('[data-testid="role-agent-chat-focus-item"]')
            page.wait_for_function(
                "() => document.querySelector('[data-testid=\"role-agent-chat-messages\"]')?.textContent?.includes('自动授权上限')",
                timeout=10000,
            )
            drawer_text = page.inner_text('[data-testid="role-agent-chat-drawer"]')
            _assert_customer_text_clean(drawer_text, m1_re, label="DOM /app RoleAgentChatDrawer")
            assert not english_actor_re.search(drawer_text)

            page.get_by_test_id("role-agent-chat-basis-toggle").click()
            page.wait_for_selector('[data-testid="role-agent-chat-basis-list"]')

            # Also chat with Astra under cmd-picard so Astra general thread has Picard-scoped messages
            page.select_option('[data-testid="app-agent-chat-select"]', "agent-nav-fleet")
            page.fill(
                '[data-testid="role-agent-chat-input"]',
                "Picard专属追问标记：请一并汇报 MO-BOOT-01 与 Voyager 号情况",
            )
            page.get_by_test_id("role-agent-chat-send").click()
            page.wait_for_function(
                "() => document.querySelectorAll('[data-testid=\"role-agent-chat-msg-assistant\"]').length >= 1 "
                "&& !document.querySelector('[data-testid=\"role-agent-chat-streaming-hint\"]')",
                timeout=10000,
            )
            assert "Picard专属追问标记" in page.inner_text('[data-testid="role-agent-chat-messages"]')
            page.get_by_test_id("close-role-agent-chat-drawer").click()

            # 4) Regression (P1-2 & P2-3): Hot-switch top-bar account to nav-alpha WITHOUT page reload!
            # Verify 0 residual Picard bubbles / 0 history leakage, and verify input lock + streaming hint while busy.
            captured_alpha_chat_bodies: list[dict[str, Any]] = []

            def _delay_and_record_chat(route: Any) -> None:
                try:
                    body_json = json.loads(route.request.post_data or "{}")
                except Exception:
                    body_json = {}
                captured_alpha_chat_bodies.append(body_json)
                time.sleep(0.25)
                route.continue_()

            page.route("**/api/app/agents/workers/*/chat/stream", _delay_and_record_chat)
            page.goto(f"{handle.base_url}/app/workforce", wait_until="networkidle")
            page.select_option('[data-testid="actor-switcher"]', "nav-alpha")
            page.wait_for_timeout(150)

            page.get_by_test_id("worker-chat-btn-worker-navigator").click()
            page.wait_for_selector('[data-testid="role-agent-chat-drawer"]')
            # P2-3: While initial auto-ask is streaming, input & send button MUST be disabled and streaming hint visible!
            page.wait_for_selector('[data-testid="role-agent-chat-streaming-hint"]', timeout=5000)
            assert page.get_by_test_id("role-agent-chat-input").is_disabled() is True
            assert page.get_by_test_id("role-agent-chat-send").is_disabled() is True

            # Wait for stream completion
            page.wait_for_function(
                "() => !document.querySelector('[data-testid=\"role-agent-chat-streaming-hint\"]')",
                timeout=10000,
            )
            assert page.get_by_test_id("role-agent-chat-input").is_disabled() is False

            # P1-2: Zero Picard message residue in DOM and zero history leaked in first request payload!
            alpha_drawer_msgs = page.inner_text('[data-testid="role-agent-chat-messages"]')
            assert "Picard专属追问标记" not in alpha_drawer_msgs
            assert "MO-BOOT-01" not in alpha_drawer_msgs
            assert "Voyager" not in alpha_drawer_msgs
            assert esc_id in alpha_drawer_msgs
            assert page.locator('[data-testid="role-agent-chat-focus-item"]').count() == 0
            assert page.locator('[data-testid="role-agent-chat-msg-user"]').count() == 1
            assert page.locator('[data-testid="role-agent-chat-msg-assistant"]').count() == 1
            assert len(captured_alpha_chat_bodies) >= 1
            assert not captured_alpha_chat_bodies[0].get("history"), (
                f"Leaked previous actor chat history into nav-alpha request: {captured_alpha_chat_bodies[0]}"
            )
            page.unroute("**/api/app/agents/workers/*/chat/stream")

            browser.close()
    finally:
        handle.stop()

    assert console_errors == [], f"Console errors: {console_errors}"
    assert page_errors == [], f"Page errors: {page_errors}"
    assert failed_requests == [], f"Failed requests: {failed_requests}"
    assert bad_responses == [], f"HTTP >=400 responses: {bad_responses}"
