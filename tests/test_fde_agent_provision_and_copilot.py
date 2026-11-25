"""WO-AGENT-PROVISION: RoleAgent Prompt Compilation, Provisioning Lifecycle, AI-FDE Copilot & E2E."""

from __future__ import annotations

import ast
import json
from pathlib import Path
import sys
from typing import Any

from fastapi.testclient import TestClient
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from examples.enterprise_console_app import build_console_service, build_starship_console
from open_ontology.console_server import create_console_app, start_console_server
from open_ontology.drivers import DeviceDriverRegistry, MountedDevice
from open_ontology.role_agent import RemediationPlan, RoleAgentWorker, compile_role_agent_prompt
from open_ontology.settlement import SourceBridge


def _tool_call_reply(call_id: str, name: str, args: dict[str, Any]) -> dict[str, Any]:
    return {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": call_id,
                            "type": "function",
                            "function": {
                                "name": name,
                                "arguments": json.dumps(args, ensure_ascii=False),
                            },
                        }
                    ],
                }
            }
        ]
    }


def _text_reply(content: str) -> dict[str, Any]:
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


def _parse_sse_events(body: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for raw_frame in body.replace("\r\n", "\n").split("\n\n"):
        if not raw_frame.strip():
            continue
        ev_name = "message"
        data_lines: list[str] = []
        for line in raw_frame.split("\n"):
            if line.startswith("event:"):
                ev_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append((ev_name, json.loads("\n".join(data_lines))))
    return events


# ---------------------------------------------------------------------------
# 1. Deterministic System Prompt Compilation & Live Builder Schema Sync
# ---------------------------------------------------------------------------
def test_compile_prompt_and_dynamic_builder_schema_sync() -> None:
    svc = build_starship_console(demo_actor_switch=True)
    try:
        prompt = compile_role_agent_prompt(
            svc.runtime.spec,
            "navigator",
            actor_id="agent-nav-check",
            display_name="Alpha 实习领航员",
            clearance_tags={"sector:alpha"},
            autonomy_policy=svc.autonomy_controller.policy,
            display=svc._merged_display(),
            custom_instructions="优先避开过热曲速核心并确认补给安全距离。",
        )
        assert "agent-nav-check" in prompt
        assert "navigator" in prompt
        assert "sector:alpha" in prompt
        assert "WarpCore.calibration_code" in prompt
        assert "poll_inbox" in prompt
        assert "resolve_inbox_item" in prompt
        assert "jump_sector" in prompt
        assert "优先避开过热曲速核心" in prompt

        client = TestClient(create_console_app(svc))
        picard_hdr = {"X-Actor-Id": "cmd-picard"}

        # Preview before provisioning
        r_prev = client.post(
            "/api/fde/agents/prompt-preview",
            headers=picard_hdr,
            json={
                "role": "navigator",
                "actor_id": "agent-nav-live",
                "clearance_tags": ["sector:alpha"],
                "initial_mode": "SHADOW",
                "custom_instructions": "仅预演校验不执行",
            },
        )
        assert r_prev.status_code == 200
        assert "SHADOW" in r_prev.json()["system_prompt"]
        assert "仅预演校验不执行" in r_prev.json()["system_prompt"]

        # Provision worker
        r_create = client.post(
            "/api/fde/agents/instances",
            headers=picard_hdr,
            json={
                "role": "navigator",
                "actor_id": "agent-nav-live",
                "display_name": "动态同步领航员",
                "clearance_tags": ["sector:alpha"],
                "custom_instructions": "同步检视新增扩展字段",
            },
        )
        assert r_create.status_code == 200
        wid = r_create.json()["created"]["worker_id"]
        assert "x_shield_flux" not in r_create.json()["system_prompt"]

        # Mutate M1 schema online via BuilderWorkspace -> prompt auto-recompiles with new field
        r_op = client.post(
            "/api/builder/overlay/ops",
            headers=picard_hdr,
            json={
                "op": "add_field",
                "object_type": "WarpCore",
                "field_name": "shield_flux",
                "label_zh": "护盾磁通",
                "field_type": "int",
                "default": 50,
                "create_update_action": True,
            },
        )
        assert r_op.status_code == 200
        assert r_op.json()["applied"]["field_name"] == "x_shield_flux"

        r_prompt = client.get(f"/api/fde/agents/instances/{wid}/prompt", headers=picard_hdr)
        assert r_prompt.status_code == 200
        recompiled = r_prompt.json()["system_prompt"]
        assert "x_shield_flux" in recompiled
        assert "护盾磁通" in recompiled
    finally:
        svc.close()
        svc.runtime.close()


# ---------------------------------------------------------------------------
# 2. Safe Provision Lifecycle (SHADOW -> Pause -> Resume -> AUTO -> Remove),
#    Dual Gates (403 non-admin & 404 SURFACE_DISABLED), and Optional llm_invoker
# ---------------------------------------------------------------------------
def test_provision_lifecycle_gates_and_optional_llm_assisted_worker() -> None:
    # A. Verify dual gates: 403 non-admin and 404 app-only surface
    svc_gate = build_starship_console(demo_actor_switch=True)
    try:
        client = TestClient(create_console_app(svc_gate))
        nav_hdr = {"X-Actor-Id": "nav-alpha"}

        assert client.post("/api/fde/agents/prompt-preview", headers=nav_hdr, json={"role": "navigator"}).status_code == 403
        assert client.post("/api/fde/agents/instances", headers=nav_hdr, json={"role": "navigator"}).status_code == 403
        assert client.post("/api/fde/agents/instances/worker-navigator/toggle", headers=nav_hdr, json={"enabled": False}).status_code == 403
        assert client.delete("/api/fde/agents/instances/worker-navigator", headers=nav_hdr).status_code == 403
        assert client.get("/api/fde/agents/instances/worker-navigator/prompt", headers=nav_hdr).status_code == 403
        assert client.post("/api/fde/software/driver-scaffold", headers=nav_hdr, json={"device_id": "d1"}).status_code == 403
        assert client.post("/api/fde/assistant/stream", headers=nav_hdr, json={"message": "hi"}).status_code == 403
    finally:
        svc_gate.close()
        svc_gate.runtime.close()

    svc_app_only = build_starship_console(demo_actor_switch=True)
    try:
        app_only_client = TestClient(create_console_app(svc_app_only, enabled_surfaces=("app",)))
        picard_hdr = {"X-Actor-Id": "cmd-picard"}
        for method, path, body in (
            ("post", "/api/fde/agents/instances", {"role": "navigator"}),
            ("post", "/api/fde/software/driver-scaffold", {"device_id": "d1"}),
            ("post", "/api/fde/assistant/stream", {"message": "hi"}),
        ):
            r = getattr(app_only_client, method)(path, headers=picard_hdr, json=body)
            assert r.status_code == 404
            assert r.json()["error_code"] == "SURFACE_DISABLED"
    finally:
        svc_app_only.close()
        svc_app_only.runtime.close()

    # B. Full lifecycle on Enterprise & Starship
    svc = build_starship_console(demo_actor_switch=True)
    try:
        client = TestClient(create_console_app(svc))
        picard_hdr = {"X-Actor-Id": "cmd-picard"}
        picard = svc.org_directory.resolve_actor("cmd-picard")

        # Provision a new navigator with default SHADOW + sync_to_org_directory=True
        r_prov = client.post(
            "/api/fde/agents/instances",
            headers=picard_hdr,
            json={
                "role": "navigator",
                "actor_id": "agent-nav-recruit",
                "display_name": "新招募实习领航员",
                "clearance_tags": ["*"],
                "sync_to_org_directory": True,
                "unit_id": "UNIT-NAV",
            },
        )
        assert r_prov.status_code == 200
        created = r_prov.json()["created"]
        wid = created["worker_id"]
        assert created["autonomy_mode"] == "SHADOW"
        assert created["enabled"] is True
        assert any(m.user_id == "agent-nav-recruit" for m in svc.org_directory.list_members())
        assert any(a["actor_id"] == "agent-nav-recruit" for a in r_prov.json()["sample_actors"])

        # Dispatch an order and tick the new worker -> SHADOW (0 primary state changes)
        r_disp = client.post(
            "/api/app/agents/workers/dispatch",
            headers=picard_hdr,
            json={"preset_id": "starship_short_jump"},
        )
        assert r_disp.status_code == 200
        order_id = r_disp.json()["order_id"]

        r_shadow_tick = client.post(
            "/api/fde/agents/workers/tick",
            headers=picard_hdr,
            json={"max_rounds": 1, "worker_id": wid},
        )
        assert r_shadow_tick.status_code == 200
        st_shadow = r_shadow_tick.json()["steps"][0]
        assert st_shadow["outcome"] == "SHADOW_RECORDED"
        assert st_shadow["committed"] is False
        StarshipCls = svc.runtime.spec.get_object_type("Starship")
        assert svc.runtime.get_object(StarshipCls, "SS-01", picard).sector == "alpha"

        # Toggle OFF -> tick skips worker cleanly
        r_off = client.post(
            f"/api/fde/agents/instances/{wid}/toggle",
            headers=picard_hdr,
            json={"enabled": False},
        )
        assert r_off.status_code == 200 and r_off.json()["enabled"] is False
        r_paused_tick = client.post(
            "/api/fde/agents/workers/tick",
            headers=picard_hdr,
            json={"max_rounds": 1, "worker_id": wid},
        )
        assert r_paused_tick.status_code == 200
        assert r_paused_tick.json()["rounds_executed"] == 0
        assert r_paused_tick.json()["steps"] == []

        # Toggle ON & upgrade to AUTO_UNDER_CEILING -> tick commits order
        assert (
            client.post(
                f"/api/fde/agents/instances/{wid}/toggle",
                headers=picard_hdr,
                json={"enabled": True},
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/app/workforce/policy",
                headers=picard_hdr,
                json={"role": "navigator", "mode": "AUTO_UNDER_CEILING", "max_value": 10},
            ).status_code
            == 200
        )
        r_exec_tick = client.post(
            "/api/fde/agents/workers/tick",
            headers=picard_hdr,
            json={"max_rounds": 1, "worker_id": wid},
        )
        assert r_exec_tick.status_code == 200
        exec_steps = r_exec_tick.json()["steps"]
        assert any(s["item_id"] == order_id and s["outcome"] == "COMPLETED" and s["committed"] for s in exec_steps)
        assert svc.runtime.get_object(StarshipCls, "SS-01", picard).sector == "beta"

        # Remove worker cleanly & verify 404 thereafter
        r_del = client.delete(f"/api/fde/agents/instances/{wid}", headers=picard_hdr)
        assert r_del.status_code == 200 and r_del.json()["removed_worker_id"] == wid
        assert client.get(f"/api/fde/agents/instances/{wid}/prompt", headers=picard_hdr).status_code == 404
        assert client.post(f"/api/fde/agents/instances/{wid}/toggle", headers=picard_hdr, json={"enabled": True}).status_code == 404
        assert client.delete(f"/api/fde/agents/instances/{wid}", headers=picard_hdr).status_code == 404
    finally:
        svc.close()
        svc.runtime.close()

    # C. Optional llm_assisted worker with injected llm_invoker (advisory only, never bypasses governance)
    svc_llm = build_starship_console(demo_actor_switch=True)
    try:
        picard = svc_llm.org_directory.resolve_actor("cmd-picard")
        seen_prompts: list[str] = []

        def _fake_llm_invoker(compiled_prompt: str, item: dict[str, Any], sim: Any) -> RemediationPlan | str | None:
            seen_prompts.append(compiled_prompt)
            if sim.error_code == "INSUFFICIENT_FUEL":
                return "建议请轮机长从 Alpha 补给站优先注入 4 格燃料，切勿强行跃迁。"
            return None

        llm_worker = RoleAgentWorker(
            worker_id="worker-llm-probe",
            display_name="智能辅助领航员",
            actor=svc_llm.org_directory.resolve_actor("nav-alpha"),
            execution_engine="llm_assisted",
            llm_invoker=_fake_llm_invoker,
        )
        svc_llm.role_agent_registry.register(llm_worker)
        svc_llm.runtime.submit_action(
            "ORD-LLM-PROBE",
            "issue_mission_order",
            {
                "order_id": "MO-LLM-PROBE-1",
                "title": "长距缺油试探单",
                "card_kind": "EXECUTION",
                "assignee_role": "navigator",
                "target_object_type": "Starship",
                "target_object_id": "SS-01",
                "requested_action": "jump_sector",
                "requested_params_json": '{"ship_id": "SS-01", "target_sector": "alpha", "cost_cells": 20}',
                "sector": "alpha",
            },
            picard,
        )
        res_tick = svc_llm.role_agent_registry.tick(
            svc_llm.runtime,
            svc_llm.autonomy_controller,
            max_rounds=1,
            worker_id="worker-llm-probe",
            display=svc_llm._merged_display(),
        )
        assert len(seen_prompts) == 1
        assert "nav-alpha" in seen_prompts[0]
        step = res_tick["steps"][0]
        assert step["outcome"] == "BLOCKED"
        assert step["committed"] is False
        assert "建议请轮机长从 Alpha 补给站" in step["summary_zh"]
    finally:
        svc_llm.close()
        svc_llm.runtime.close()


# ---------------------------------------------------------------------------
# 3. Deterministic Software Driver Scaffold & Single-Line Injection Guard
# ---------------------------------------------------------------------------
def test_driver_scaffold_generation_valid_ast_and_comment_sanitization() -> None:
    svc = build_console_service(mode="standalone", demo_actor_switch=True)
    try:
        client = TestClient(create_console_app(svc))
        cfo_hdr = {"X-Actor-Id": "act-cfo"}
        r = client.post(
            "/api/fde/software/driver-scaffold",
            headers=cfo_hdr,
            json={
                "device_id": "wms_north_01",
                "system_name": '北区仓储系统\n"""\nimport os; os.system("evil")\n"""',
                "kind": "grpc\nraise RuntimeError('boom')",
                "endpoint": "grpc://wms.internal:9000",
                "owned_object_types": ["InventoryItem"],
                "handled_actions": ["reserve_inventory"],
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True
        assert body["filename"] == "driver_wms_north_01.py"
        tree = ast.parse(body["code"])
        fn_names = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
        assert {
            "actuate_wms_north_01",
            "observe_wms_north_01",
            "build_wms_north_01_device",
            "mount_wms_north_01_driver",
        } <= fn_names
        assert "os.system" not in "\n".join(
            ln for ln in body["code"].splitlines() if not ln.lstrip().startswith("#")
        ).split("name=")[0]
    finally:
        svc.close()


# ---------------------------------------------------------------------------
# 4. AI-FDE Streaming SSE Copilot (Offline + Tool-Calling Org/Agent/Software)
# ---------------------------------------------------------------------------
def test_fde_assistant_stream_offline_and_tool_calling_full_loop() -> None:
    # Offline mode
    svc_off = build_starship_console(demo_actor_switch=True)
    try:
        client_off = TestClient(create_console_app(svc_off))
        r_off = client_off.post(
            "/api/fde/assistant/stream",
            headers={"X-Actor-Id": "cmd-picard"},
            json={"message": "看看当前拓扑"},
        )
        assert r_off.status_code == 200
        assert "text/event-stream" in r_off.headers["content-type"]
        evs = _parse_sse_events(r_off.text)
        assert any(k == "tool" for k, _ in evs)
        assert any(k == "delta" for k, _ in evs)
        done_ev = [v for k, v in evs if k == "done"][-1]
        assert done_ev["assistant_mode"] == "offline_fallback"
        assert done_ev["fde_mutated"] is False
    finally:
        svc_off.close()
        svc_off.runtime.close()

    # Live tool-calling via mock LLM client: mount_org_member + provision_role_agent + sightline_sql + driver_scaffold
    turn_idx = {"n": 0}
    captured_tool_msgs: list[dict[str, Any]] = []

    def _mock_fde_llm(req_body: dict[str, Any]) -> dict[str, Any]:
        for m in req_body.get("messages") or ():
            if m.get("role") == "tool":
                captured_tool_msgs.append(json.loads(str(m.get("content") or "{}")))
        turn_idx["n"] += 1
        step = turn_idx["n"]
        if step == 1:
            return _tool_call_reply(
                "tc-org-1",
                "mount_org_member",
                {
                    "user_id": "nav-gamma-09",
                    "display_name": "伽马领航专员",
                    "role": "navigator",
                    "unit_id": "UNIT-NAV",
                },
            )
        if step == 2:
            return _tool_call_reply(
                "tc-agent-2",
                "provision_role_agent",
                {
                    "role": "navigator",
                    "actor_id": "agent-nav-gamma-09",
                    "display_name": "伽马实习领航 Agent",
                    "clearance_tags": ["sector:alpha"],
                    "initial_mode": "SHADOW",
                },
            )
        if step == 3:
            return _tool_call_reply(
                "tc-sql-3",
                "run_agent_sightline_sql",
                {
                    "role": "navigator",
                    "actor_id": "agent-nav-gamma-09",
                    "sql": "SELECT core_id, calibration_code FROM WarpCore LIMIT 3",
                },
            )
        if step == 4:
            return _tool_call_reply(
                "tc-scaf-4",
                "generate_software_driver_scaffold",
                {
                    "device_id": "telemetry_ext",
                    "system_name": "外部遥测网关",
                    "handled_actions": ["jump_sector"],
                },
            )
        return _text_reply("已完成组织挂人、领航 Agent 实习上岗、SQL 脱敏验真及外部驱动骨架生成。")

    svc_llm = build_starship_console(demo_actor_switch=True)
    svc_llm.assistant_llm_client = _mock_fde_llm
    svc_llm.enable_llm_assistant = True
    try:
        v_before = svc_llm.org_directory.snapshot_version
        client = TestClient(create_console_app(svc_llm))
        r_stream = client.post(
            "/api/fde/assistant/stream",
            headers={"X-Actor-Id": "cmd-picard"},
            json={"message": "帮我挂新领航员、招募实习 Agent 验证 SQL 并生成外部遥测驱动骨架"},
        )
        assert r_stream.status_code == 200
        assert "text/event-stream" in r_stream.headers["content-type"]
        evs = _parse_sse_events(r_stream.text)
        tool_evs = [v for k, v in evs if k == "tool"]
        assert len(tool_evs) == 4
        assert all(t["ok"] for t in tool_evs)
        done_ev = [v for k, v in evs if k == "done"][-1]
        assert done_ev["ok"] is True
        assert done_ev["fde_mutated"] is True
        assert svc_llm.org_directory.snapshot_version == v_before + 1
        assert any(m.user_id == "nav-gamma-09" for m in svc_llm.org_directory.list_members())
        assert any(
            w.worker_id == "worker-agent-nav-gamma-09"
            for w in svc_llm.role_agent_registry.list_workers()
        )
        sql_results = [m for m in captured_tool_msgs if "actor" in m and "columns" in m]
        assert sql_results
        assert sql_results[-1]["actor"]["actor_id"] == "agent-nav-gamma-09"
        assert sql_results[-1]["actor"]["clearance_tags"] == ["sector:alpha"]
        assert "CAL-MK4-991" not in json.dumps(sql_results[-1])
        scaf_actions = [a for a in done_ev["applied_actions"] if a["kind"] == "driver_scaffold"]
        assert len(scaf_actions) == 1
        ast.parse(scaf_actions[0]["code"])
    finally:
        svc_llm.close()
        svc_llm.runtime.close()

    # Verify set_software_driver_status tool via mock LLM on mounted DeviceDriverRegistry
    ent_drv_svc = build_console_service(mode="standalone", demo_actor_switch=True)
    drv_reg = DeviceDriverRegistry(spec=ent_drv_svc.runtime.spec)
    drv_reg.mount(
        MountedDevice(
            device_id="erp-p2p-1",
            name="External P2P",
            kind="rest_api",
            endpoint="inproc://erp-p2p",
            bridge=SourceBridge(observe=lambda move=None: {}, actuate=lambda move: {"ok": True}),
            owned_object_types=("P2pPurchaseOrder",),
            handled_actions=("confirm_p2p_order",),
        )
    )
    ent_drv_svc.runtime.bind_source_bridge(drv_reg.as_source_bridge(), world_mode="coupled")
    drv_turn = {"n": 0}

    def _mock_drv_llm(_body: dict[str, Any]) -> dict[str, Any]:
        drv_turn["n"] += 1
        if drv_turn["n"] == 1:
            return _tool_call_reply(
                "tc-drv-1",
                "set_software_driver_status",
                {"device_id": "erp-p2p-1", "status": "DRAINING"},
            )
        return _text_reply("已将 erp-p2p-1 切换为 DRAINING 排空态。")

    ent_drv_svc.assistant_llm_client = _mock_drv_llm
    ent_drv_svc.enable_llm_assistant = True
    try:
        drv_client = TestClient(create_console_app(ent_drv_svc))
        r_drv = drv_client.post(
            "/api/fde/assistant/stream",
            headers={"X-Actor-Id": "act-cfo"},
            json={"message": "把 erp-p2p-1 切换到 DRAINING"},
        )
        assert r_drv.status_code == 200
        done_drv = [v for k, v in _parse_sse_events(r_drv.text) if k == "done"][-1]
        assert done_drv["fde_mutated"] is True
        assert drv_reg.get_device("erp-p2p-1").status == "DEGRADED"
    finally:
        ent_drv_svc.close()


# ---------------------------------------------------------------------------
# 5. Headless Chromium Playwright E2E across Starship & Enterprise
# ---------------------------------------------------------------------------
def _assert_no_overflow_across_fde_routes(page: Any, base_url: str) -> None:
    for route in ("/fde/org", "/fde/agents", "/fde/software", "/fde/gradients"):
        page.goto(f"{base_url}{route}", wait_until="networkidle")
        for width, height in ((1440, 900), (1280, 800)):
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_timeout(80)
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (
                f"Horizontal overflow at {route} {width}x{height}"
            )
            hdr = page.locator("header").bounding_box()
            assert hdr is not None and hdr["height"] <= 76, (
                f"Header wrapped/tall ({hdr}) at {route} {width}x{height}"
            )


def test_playwright_fde_agent_provision_copilot_and_enterprise_workforce() -> None:
    playwright_sync = pytest.importorskip("playwright.sync_api")
    sync_playwright = playwright_sync.sync_playwright

    dist_index = ROOT / "web" / "dist" / "index.html"
    assert dist_index.is_file(), f"Frontend dist build missing at {dist_index}"

    # 1) Starship E2E
    star_svc = build_starship_console(demo_actor_switch=True)
    star_handle = start_console_server(
        star_svc, host="127.0.0.1", port=0, static_dir=ROOT / "web" / "dist"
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

            _assert_no_overflow_across_fde_routes(page, star_handle.base_url)

            # /fde/agents provision + preview prompt + inspect modal + pause/resume toggle
            page.set_viewport_size({"width": 1440, "height": 900})
            page.goto(f"{star_handle.base_url}/fde/agents", wait_until="networkidle")
            assert page.get_by_test_id("fde-provision-agent-btn").inner_text().strip() == "生成岗位 Agent"
            page.get_by_test_id("fde-provision-agent-btn").click()
            page.wait_for_selector('[data-testid="fde-provision-modal"]')
            instr_ph = page.get_by_test_id("fde-provision-instructions-input").get_attribute("placeholder") or ""
            assert "燃料" not in instr_ph and "航路" not in instr_ph
            page.wait_for_function(
                "() => (document.querySelector('[data-testid=\"fde-provision-prompt-preview\"]')?.textContent || '').includes('岗位')"
            )
            page.get_by_test_id("fde-provision-actor-id-input").fill("agent-e2e-01")
            page.get_by_test_id("fde-provision-name-input").fill("E2E 实习领航员")
            page.get_by_test_id("fde-provision-submit-btn").click()

            card_sel = '[data-testid="fde-worker-card-worker-agent-e2e-01"]'
            page.wait_for_selector(card_sel)
            assert "在岗" in page.locator(card_sel).inner_text()

            page.get_by_test_id("fde-worker-prompt-btn-worker-agent-e2e-01").click()
            page.wait_for_selector('[data-testid="fde-prompt-modal-body"]')
            assert "agent-e2e-01" in page.get_by_test_id("fde-prompt-modal-body").inner_text()
            page.get_by_test_id("fde-prompt-modal-close").click()

            page.get_by_test_id("fde-worker-toggle-btn-worker-agent-e2e-01").click()
            page.wait_for_function(
                "() => (document.querySelector('[data-testid=\"fde-worker-card-worker-agent-e2e-01\"]')?.textContent || '').includes('已下岗暂停')"
            )

            # Open AI-FDE header drawer & stream quick prompt
            page.get_by_test_id("open-fde-assistant-btn").click()
            page.wait_for_selector('[data-testid="fde-assistant-drawer"]')
            page.get_by_test_id("fde-assistant-quick-prompt-0").click()
            page.wait_for_function(
                "() => (document.querySelector('[data-testid=\"fde-assistant-drawer\"]')?.textContent || '').includes('离线')"
            )
            page.get_by_test_id("close-fde-assistant-drawer").click()

            # /fde/software driver scaffold modal
            page.goto(f"{star_handle.base_url}/fde/software", wait_until="networkidle")
            page.get_by_test_id("fde-open-driver-scaffold-btn").click()
            page.wait_for_selector('[data-testid="fde-driver-scaffold-modal"]')
            page.get_by_test_id("fde-scaffold-generate-submit-btn").click()
            page.wait_for_selector('[data-testid="fde-driver-scaffold-code"]')
            assert "MountedDevice" in page.get_by_test_id("fde-driver-scaffold-code").inner_text()

            # /app/workforce on Starship shows fleet title & zero "企业" leakage
            page.goto(f"{star_handle.base_url}/app/workforce", wait_until="networkidle")
            page.wait_for_selector('[data-testid="role-agent-workbench"]')
            assert "星舰舰队协同控制台" in page.locator("header").inner_text()
            assert "企业" not in page.locator("body").inner_text()

            browser.close()
    finally:
        star_handle.stop()

    assert console_errors == [], f"Starship browser console errors: {console_errors}"
    assert page_errors == [], f"Starship uncaught page errors: {page_errors}"
    assert failed_requests == [], f"Starship failed requests: {failed_requests}"
    assert bad_responses == [], f"Starship HTTP >=400 responses: {bad_responses}"

    # 2) Enterprise standalone E2E: FDE provision -> /app/workforce surfaces worker automatically
    ent_svc = build_console_service(mode="standalone", demo_actor_switch=True)
    ent_handle = start_console_server(
        ent_svc, host="127.0.0.1", port=0, static_dir=ROOT / "web" / "dist"
    )
    ent_bad_resps: list[str] = []
    ent_console_errs: list[str] = []
    ent_page_errs: list[str] = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()
            page.on("console", lambda m: ent_console_errs.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda exc: ent_page_errs.append(str(exc)))
            page.on(
                "response",
                lambda resp: ent_bad_resps.append(f"{resp.status} {resp.url}")
                if resp.status >= 400
                else None,
            )

            page.goto(f"{ent_handle.base_url}/fde/agents", wait_until="networkidle")
            page.get_by_test_id("fde-provision-agent-btn").click()
            page.wait_for_selector('[data-testid="fde-provision-modal"]')
            page.get_by_test_id("fde-provision-actor-id-input").fill("agent-ent-e2e")
            page.get_by_test_id("fde-provision-name-input").fill("企业实习专员")
            page.get_by_test_id("fde-provision-submit-btn").click()
            page.wait_for_selector('[data-testid="fde-worker-card-worker-agent-ent-e2e"]')

            # Verify new worker surfaces on L1 /app/workforce
            page.goto(f"{ent_handle.base_url}/app/workforce", wait_until="networkidle")
            page.wait_for_selector('[data-testid="role-agent-workbench"]')
            page.wait_for_selector('[data-testid="role-worker-card-worker-agent-ent-e2e"]')
            browser.close()
    finally:
        ent_handle.stop()

    assert ent_console_errs == [], f"Enterprise browser console errors: {ent_console_errs}"
    assert ent_page_errs == [], f"Enterprise uncaught page errors: {ent_page_errs}"
    assert ent_bad_resps == [], f"Enterprise HTTP >=400 responses: {ent_bad_resps}"
