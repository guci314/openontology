"""WO-UI-P4 Verification Suite: Live Declarative BuilderWorkspace & Full-Site SSE Streaming."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any, ClassVar

from fastapi.testclient import TestClient
import pytest

from examples.enterprise_console_app import (
    DEMO_TOKEN_SECRET,
    build_console_service,
    build_starship_console,
)
from open_ontology import Actor, ObjectType, OntologyRuntime, OntologySpec
from open_ontology.builder_workspace import BUILDER_LIVE_EDIT_DISABLED
from open_ontology.console_server import ConsoleService, create_console_app, start_console_server
from open_ontology.console_surfaces import SURFACE_DISABLED

ROOT = Path(__file__).resolve().parents[1]


def _parse_sse_events(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    normalized = raw_text.replace("\r\n", "\n")
    for frame in normalized.split("\n\n"):
        if not frame.strip():
            continue
        ev_name = "message"
        data_lines: list[str] = []
        for line in frame.split("\n"):
            if line.startswith("event:"):
                ev_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
        if data_lines:
            events.append((ev_name, json.loads("\n".join(data_lines))))
    return events


def _tc(call_id: str, name: str, args: dict[str, Any]) -> dict[str, Any]:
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


# ---------------------------------------------------------------------------
# 1. Pure M2 Live BuilderWorkspace: Starship End-to-End Lifecycle & Codegen
# ---------------------------------------------------------------------------
def test_starship_live_builder_ops_undo_reset_and_runnable_python_export() -> None:
    svc = build_starship_console(demo_actor_switch=True)
    clean_base = build_starship_console(demo_actor_switch=True).builder_workspace.base_spec
    try:
        client = TestClient(create_console_app(svc))
        baseline_bp = client.get("/api/blueprint").json()
        baseline_fp = baseline_bp["blueprint_fingerprint"]

        init_state = client.get("/api/builder/overlay").json()
        assert init_state["ok"] is True
        assert init_state["allow_live_edit"] is True
        assert init_state["op_count"] == 0
        assert init_state["can_undo"] is False

        # 1) Add field "供应商" onto WarpCore with default "通用星际动力"
        r_add = client.post(
            "/api/builder/overlay/ops",
            json={
                "op": "add_field",
                "object_type": "WarpCore",
                "field_name": "vendor",
                "label_zh": "供应商",
                "field_type": "str",
                "default": "通用星际动力",
                "create_update_action": True,
            },
        )
        assert r_add.status_code == 200
        j_add = r_add.json()
        assert j_add["ok"] is True
        assert j_add["op_count"] == 1
        assert j_add["applied"]["field_name"] == "x_vendor"
        assert j_add["applied"]["generated_action"] == "set_warp_core_x_vendor"
        assert j_add["blueprint_fingerprint"] != baseline_fp

        # Existing rows immediately carry default & setter action works cleanly
        cores = client.get("/api/objects/WarpCore").json()["items"]
        assert cores[0]["properties"]["x_vendor"] == "通用星际动力"

        r_set = client.post(
            "/api/actions/submit",
            json={
                "action": "set_warp_core_x_vendor",
                "params": {"core_id": "WC-1", "x_vendor": "星际动力公司"},
            },
        )
        assert r_set.status_code == 200
        assert r_set.json()["ok"] is True
        wc1 = client.get("/api/objects/WarpCore/WC-1").json()["item"]
        assert wc1["properties"]["x_vendor"] == "星际动力公司"

        # Verify TBox and Blueprint display updated with Chinese label "供应商" & no fake FSM on WarpCore
        bp_now = client.get("/api/blueprint").json()
        wc_bp = next(o for o in bp_now["object_types"] if o["name"] == "WarpCore")
        assert wc_bp["status_field"] is None
        assert wc_bp["transitions"] == {}
        vendor_field = next(f for f in wc_bp["fields"] if f["name"] == "x_vendor")
        assert vendor_field["display_label"] == "供应商"
        assert vendor_field["ownership"] == "overlay_extension"

        # 2) Add object type + link + role + masking + display label
        assert (
            client.post(
                "/api/builder/overlay/ops",
                json={
                    "op": "add_object_type",
                    "name": "WarpSensor",
                    "label_zh": "曲速传感器",
                    "primary_key": "sensor_id",
                    "fields": [
                        {"name": "model_code", "label_zh": "传感器型号", "field_type": "str", "default": "MK-1"}
                    ],
                    "initial_statuses": ["online"],
                    "transitions": {"online": ["calibrated"], "calibrated": ()},
                },
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/builder/overlay/ops",
                json={
                    "op": "add_link",
                    "object_type": "Starship",
                    "field_name": "sensor_ref",
                    "label_zh": "搭载传感器",
                    "target_object_type": "WarpSensor",
                },
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/builder/overlay/ops",
                json={
                    "op": "add_role",
                    "name": "quality_inspector",
                    "label_zh": "质量检定员",
                },
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/builder/overlay/ops",
                json={
                    "op": "set_field_masking",
                    "object_type": "WarpCore",
                    "field_name": "x_vendor",
                    "allowed_roles": ["admin"],
                },
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/builder/overlay/ops",
                json={
                    "op": "set_display_label",
                    "category": "roles",
                    "key": "quality_inspector",
                    "label_zh": "高级质量检定员",
                },
            ).status_code
            == 200
        )

        # Masking works immediately via Sightline SQL under navigator视角
        r_mask = client.post(
            "/api/fde/agents/sightline-sql",
            json={
                "role": "navigator",
                "actor_id": "nav-alpha",
                "sql": "SELECT core_id, x_vendor FROM WarpCore",
            },
        )
        assert r_mask.status_code == 200
        j_mask = r_mask.json()
        assert j_mask["ok"] is True
        assert any("x_vendor" in c for c in j_mask["masked_columns"])
        assert all(row["x_vendor"] in ("***", "***MASKED***") for row in j_mask["rows"])
        assert "星际动力公司" not in str(j_mask["rows"])

        # Static health check stays HEALTHY
        r_chk = client.post("/api/blueprint/static-check", json={"force_refresh": True})
        assert r_chk.status_code == 200
        assert r_chk.json()["verdict"] == "HEALTHY"

        # 3) Export Python code, parse AST, and ACTUALLY execute it on a fresh Starship base spec!
        r_exp = client.get("/api/builder/overlay/export-python")
        assert r_exp.status_code == 200
        code = r_exp.json()["code"]
        ast.parse(code)
        ns: dict[str, Any] = {}
        exec(compile(code, "<exported_builder_overlay>", "exec"), ns)
        rebuilt_spec = ns["apply_builder_overlay"](clean_base)
        assert "x_vendor" in rebuilt_spec.get_object_type("WarpCore").model_fields
        assert "WarpSensor" in rebuilt_spec.object_types
        assert "x_sensor_ref" in rebuilt_spec.get_object_type("Starship").model_fields
        assert "quality_inspector" in rebuilt_spec.roles
        assert "set_warp_core_x_vendor" in rebuilt_spec.actions

        rebuilt_rt = OntologyRuntime(rebuilt_spec, db_path=":memory:", world_mode="standalone")
        try:
            adm = Actor(actor_id="adm", role="admin", clearance_tags={"*"})
            sensor_cls = rebuilt_spec.get_object_type("WarpSensor")
            rebuilt_rt.put_object(sensor_cls(sensor_id="SEN-1", model_code="MK-9"), actor=adm)
            wc_cls = rebuilt_spec.get_object_type("WarpCore")
            rebuilt_rt.put_object(wc_cls(core_id="WC-X", label="TestCore"), actor=adm)
            rebuilt_rt.submit_action(
                "run-export-verify-1",
                "set_warp_core_x_vendor",
                {"core_id": "WC-X", "x_vendor": "复现验证厂商"},
                actor=adm,
            )
            assert rebuilt_rt.get_object(wc_cls, "WC-X", actor=adm).x_vendor == "复现验证厂商"
        finally:
            rebuilt_rt.close()

        # 4) Undo one step -> op_count drops cleanly; Reset restores exact baseline fingerprint
        r_undo = client.post("/api/builder/overlay/undo")
        assert r_undo.status_code == 200
        assert r_undo.json()["op_count"] == 5

        r_reset = client.post("/api/builder/overlay/reset")
        assert r_reset.status_code == 200
        assert r_reset.json()["op_count"] == 0
        assert r_reset.json()["blueprint_fingerprint"] == baseline_fp
    finally:
        svc.close()
        svc.runtime.close()


# ---------------------------------------------------------------------------
# 2. Physical Isolation, Disable Guard, Atomic Rollback & Auth Fail-Closed
# ---------------------------------------------------------------------------
def test_builder_live_edit_gates_rollback_and_mask_index_guard() -> None:
    # A) Surface isolation ("app",) -> 404 SURFACE_DISABLED
    svc_app = build_starship_console(demo_actor_switch=True)
    try:
        c_app = TestClient(create_console_app(svc_app, enabled_surfaces=("app",)))
        for method, path, body in (
            ("get", "/api/builder/overlay", None),
            ("post", "/api/builder/overlay/ops", {"op": "add_field", "object_type": "WarpCore", "label_zh": "X"}),
            ("post", "/api/builder/overlay/undo", None),
            ("post", "/api/builder/overlay/reset", None),
            ("get", "/api/builder/overlay/export-python", None),
            ("post", "/api/builder/expert/stream", {"message": "hi"}),
        ):
            resp = getattr(c_app, method)(path, json=body) if body is not None else getattr(c_app, method)(path)
            assert resp.status_code == 404, f"{path} expected 404, got {resp.status_code}"
            assert resp.json()["code"] == SURFACE_DISABLED
    finally:
        svc_app.close()
        svc_app.runtime.close()

    # B) allow_live_builder_edit=False -> 403 BUILDER_LIVE_EDIT_DISABLED
    svc_ro = build_console_service(mode="starship", allow_live_builder_edit=False)
    try:
        c_ro = TestClient(create_console_app(svc_ro))
        assert c_ro.get("/api/builder/overlay").json()["allow_live_edit"] is False
        for path, body in (
            ("/api/builder/overlay/ops", {"op": "add_field", "object_type": "WarpCore", "label_zh": "测试"}),
            ("/api/builder/overlay/undo", {}),
            ("/api/builder/overlay/reset", {}),
        ):
            r = c_ro.post(path, json=body)
            assert r.status_code == 403
            assert r.json()["error_code"] == BUILDER_LIVE_EDIT_DISABLED
    finally:
        svc_ro.close()
        svc_ro.runtime.close()

    # C) Unauthenticated request fails closed when demo_actor_switch=False
    svc_auth = build_console_service(mode="standalone", demo_actor_switch=False)
    try:
        c_auth = TestClient(create_console_app(svc_auth))
        assert c_auth.get("/api/builder/overlay").status_code in (401, 403)
        assert c_auth.post("/api/builder/expert/stream", json={"message": "hi"}).status_code in (401, 403)
    finally:
        svc_auth.close()
        svc_auth.runtime.close()

    # D) Masking an indexed field fails with MASKED_FIELD_INDEX_FORBIDDEN and atomically rolls back
    spec_idx = OntologySpec()
    spec_idx.role("admin", "Admin")

    @spec_idx.object_type
    class IndexedWidget(ObjectType):
        __primary_key__: ClassVar[str] = "widget_id"
        __indexed_fields__: ClassVar[tuple[str, ...]] = ("secret_code",)
        widget_id: str
        secret_code: str = "S-1"

    rt_idx = OntologyRuntime(spec_idx, db_path=":memory:")
    svc_idx = ConsoleService(rt_idx, demo_actor_switch=True)
    try:
        c_idx = TestClient(create_console_app(svc_idx))
        fp_before = c_idx.get("/api/blueprint").json()["blueprint_fingerprint"]
        r_bad = c_idx.post(
            "/api/builder/overlay/ops",
            json={
                "op": "set_field_masking",
                "object_type": "IndexedWidget",
                "field_name": "secret_code",
                "allowed_roles": ["admin"],
            },
        )
        assert r_bad.status_code == 400
        assert r_bad.json()["error_code"] == "MASKED_FIELD_INDEX_FORBIDDEN"
        assert svc_idx.builder_workspace.list_ops() == []
        assert c_idx.get("/api/blueprint").json()["blueprint_fingerprint"] == fp_before
    finally:
        svc_idx.close()
        rt_idx.close()


# ---------------------------------------------------------------------------
# 3. Dual SSE Streaming Endpoints & Customer Error Sanitization
# ---------------------------------------------------------------------------
def test_sse_streaming_endpoints_expert_and_customer_assistant() -> None:
    def _mock_stream_expert(req: dict[str, Any]) -> dict[str, Any]:
        outs = [json.loads(m["content"]) for m in req["messages"] if m.get("role") == "tool"]
        if not outs:
            return _tc(
                "tc-add",
                "add_entity_field",
                {
                    "object_type": "WarpCore",
                    "label_zh": "生产批次",
                    "field_name": "batch",
                    "field_type": "str",
                    "default": "B-2026",
                },
            )
        assert outs[0]["ok"] is True
        return _text_reply("已经帮您在曲速核心上增加了「生产批次」字段，历史核心默认值为 B-2026，现在即可查看并支持随时撤销。")

    svc = build_console_service(
        mode="starship",
        demo_actor_switch=True,
        assistant_llm_client=_mock_stream_expert,
    )
    try:
        prompt = svc._build_m1_expert_system_prompt(svc.default_actor)
        assert "说人话" in prompt
        assert "Git PR" not in prompt
        assert "LSP" not in prompt

        client = TestClient(create_console_app(svc))
        r_sse = client.post(
            "/api/builder/expert/stream",
            json={"message": "请帮我给曲速核心加一个生产批次字段，默认 B-2026"},
        )
        assert r_sse.status_code == 200
        assert "text/event-stream" in r_sse.headers["content-type"]

        frames = _parse_sse_events(r_sse.text)
        ev_names = [e for e, _ in frames]
        assert "tool" in ev_names
        assert ev_names.count("delta") >= 2
        assert ev_names[-1] == "done"

        done_payload = frames[-1][1]
        assert done_payload["ok"] is True
        assert done_payload["model_mutated"] is True
        assert done_payload["applied_changes"][0]["field_name"] == "x_batch"

        # Immediately readable on live objects
        cores = client.get("/api/objects/WarpCore").json()["items"]
        assert cores[0]["properties"]["x_batch"] == "B-2026"
    finally:
        svc.close()
        svc.runtime.close()

    # Assistant stream in customer `/app` surface sanitizes errors cleanly
    def _failing_llm(_req: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("P2pPurchaseOrder ObjectType InvariantError Traceback PO-999")

    svc_cust = build_console_service(
        mode="standalone",
        demo_actor_switch=True,
        assistant_llm_client=_failing_llm,
    )
    try:
        c_cust = TestClient(create_console_app(svc_cust))
        r_asst = c_cust.post(
            "/api/assistant/chat/stream",
            headers={"X-Surface": "app", "X-Actor-Id": "act-cfo"},
            json={"message": "帮我看下异常"},
        )
        assert r_asst.status_code == 200
        assert "text/event-stream" in r_asst.headers["content-type"]
        frames = _parse_sse_events(r_asst.text)
        assert frames[-1][0] == "done"
        joined = r_asst.text
        for leaked in ("P2pPurchaseOrder", "ObjectType", "InvariantError", "Traceback", "PO-999"):
            assert leaked not in joined
    finally:
        svc_cust.close()
        svc_cust.runtime.close()


# ---------------------------------------------------------------------------
# 4. Headless Chromium Playwright E2E on Starship /builder/model
# ---------------------------------------------------------------------------
def test_playwright_builder_live_modeling_and_streaming_e2e() -> None:
    pw = pytest.importorskip("playwright.sync_api")

    svc = build_starship_console(demo_actor_switch=True)
    handle = start_console_server(
        svc,
        host="127.0.0.1",
        port=0,
        static_dir=ROOT / "web" / "dist",
    )
    try:
        with pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()

            console_errors: list[str] = []
            page_errors: list[str] = []
            bad_responses: list[str] = []
            page.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            page.on(
                "response",
                lambda resp: bad_responses.append(f"{resp.status} {resp.url}")
                if resp.status >= 400
                else None,
            )

            page.goto(f"{handle.base_url}/builder/model", wait_until="networkidle")
            page.wait_for_selector('[data-testid="builder-live-overlay-bar"]')
            assert "已扩展 0 项" in page.inner_text('[data-testid="builder-overlay-op-count"]')

            # Select WarpCore and add field "供应商" via inline UI form
            page.click('[data-testid="blueprint-node-WarpCore"]')
            page.wait_for_selector('[data-testid="inspector-add-field-btn"]')
            assert page.inner_text('[data-testid="inspector-add-field-btn"]').strip() == "添加字段"
            page.click('[data-testid="inspector-add-field-btn"]')
            page.fill('[data-testid="inspector-field-label-input"]', "供应商")
            page.fill('[data-testid="inspector-field-default-input"]', "星际动力")
            page.click('[data-testid="inspector-field-submit-btn"]')

            page.wait_for_function(
                "() => document.querySelector('[data-testid=\"blueprint-object-inspector\"]')?.textContent?.includes('供应商')"
            )
            assert "已扩展 1 项" in page.inner_text('[data-testid="builder-overlay-op-count"]')
            assert page.locator('[data-testid="fsm-empty-state"]').is_visible()

            # Export deterministic Python code modal
            page.click('[data-testid="builder-export-python-btn"]')
            page.wait_for_selector('[data-testid="builder-export-python-modal"]')
            exported = page.inner_text('[data-testid="builder-export-python-code"]')
            assert "from open_ontology.overlay import OverlayBuilder" in exported
            assert "def apply_builder_overlay" in exported
            page.click('[data-testid="builder-close-python-modal"]')

            # Open streaming business-friendly AI Modeling Assistant drawer
            page.click('[data-testid="open-ontology-expert-btn"]')
            page.wait_for_selector('[data-testid="ontology-expert-drawer"]')
            drawer_welcome = page.inner_text('[data-testid="ontology-expert-drawer"]')
            for banned in ("Code-First", "Git PR", "LSP", "TBox", "ABox"):
                assert banned not in drawer_welcome
            page.fill('[data-testid="expert-input"]', "体检当前模型")
            page.click('[data-testid="expert-send-btn"]')
            page.wait_for_selector('[data-testid="expert-tool-trace"]')
            page.wait_for_selector('[data-testid="expert-static-badge"]')
            assert "HEALTHY" in page.inner_text('[data-testid="expert-static-badge"]')
            page.click('[data-testid="close-ontology-expert-drawer"]')

            # Undo live change -> "供应商" disappears cleanly
            page.click('[data-testid="builder-overlay-undo-btn"]')
            page.wait_for_function(
                "() => document.querySelector('[data-testid=\"builder-overlay-op-count\"]')?.textContent?.includes('已扩展 0 项')"
            )
            assert "供应商" not in page.inner_text('[data-testid="blueprint-object-inspector"]')

            # Check 1440x900 and 1280x800 zero horizontal overflow
            for width, height in ((1440, 900), (1280, 800)):
                page.set_viewport_size({"width": width, "height": height})
                overflow = page.evaluate(
                    "() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })"
                )
                assert overflow["sw"] <= overflow["iw"], f"/builder/model@{width}: {overflow}"

            assert console_errors == []
            assert page_errors == []
            assert bad_responses == []
            browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


# ---------------------------------------------------------------------------
# 5. M0 Assistant Deduplicates Identical Read-Only Tool Calls & Localizes
# ---------------------------------------------------------------------------
def test_m0_assistant_deduplicates_identical_readonly_tool_calls_and_localizes_prompt() -> None:
    turn_state = {"calls": 0}

    def _dup_tool_mock(req: dict[str, Any]) -> dict[str, Any]:
        turn_state["calls"] += 1
        outs = [m for m in req["messages"] if m.get("role") == "tool"]
        if len(outs) == 0:
            # First round issues two identical list_objects calls in parallel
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
                                        "name": "list_objects",
                                        "arguments": json.dumps({"object_type": "Starship"}),
                                    },
                                },
                                {
                                    "id": "tc-2",
                                    "type": "function",
                                    "function": {
                                        "name": "list_objects",
                                        "arguments": json.dumps({"object_type": "Starship"}),
                                    },
                                },
                            ],
                        }
                    }
                ]
            }
        if turn_state["calls"] == 2:
            # Next round repeats identical call once more before answering
            return _tc("tc-3", "list_objects", {"object_type": "Starship"})
        return _text_reply(
            "### 舰队汇总\n- **Enterprise** 运行正常\n| 编号 | 状态 |\n| --- | --- |\n| SS-01 | 执勤中 |"
        )

    svc = build_console_service(
        mode="starship",
        demo_actor_switch=True,
        assistant_llm_client=_dup_tool_mock,
    )
    try:
        sys_prompt = svc._build_m2_llm_system_prompt(
            svc.default_actor, None, customer_surface=True
        )
        assert "role_dictionary" in sys_prompt
        assert "actor_directory" in sys_prompt
        assert "严禁在回复正文中暴露" in sys_prompt

        client = TestClient(create_console_app(svc))

        # Synchronous endpoint deduplicates tool_trace & unique object highlight
        r_sync = client.post("/api/assistant/chat", json={"message": "统计所有战舰"})
        assert r_sync.status_code == 200
        j_sync = r_sync.json()
        assert len(j_sync["tool_trace"]) == 1
        assert {"label": "已检索对象", "value": "2"} in j_sync["highlights"]

        # Reset mock counter and check SSE streaming emits only 1 `event: tool`
        turn_state["calls"] = 0
        r_sse = client.post(
            "/api/assistant/chat/stream",
            headers={"X-Surface": "app"},
            json={"message": "流式统计所有战舰"},
        )
        assert r_sse.status_code == 200
        frames = _parse_sse_events(r_sse.text)
        tool_events = [p for ev, p in frames if ev == "tool"]
        assert len(tool_events) == 1
        assert frames[-1][0] == "done"
        assert len(frames[-1][1]["tool_trace"]) == 1
    finally:
        svc.close()
        svc.runtime.close()

    # Also check enterprise customer WorkCard card subtitle localization (no raw snake_case action/role)
    def _wc_mock(req: dict[str, Any]) -> dict[str, Any]:
        outs = [m for m in req["messages"] if m.get("role") == "tool"]
        if not outs:
            return _tc("tc-wc", "list_objects", {"object_type": "WorkCard"})
        return _text_reply("当前有待审协同事项等待处理。")

    svc_ent = build_console_service(
        mode="standalone",
        demo_actor_switch=True,
        assistant_llm_client=_wc_mock,
    )
    try:
        c_ent = TestClient(create_console_app(svc_ent))
        res_ent = c_ent.post(
            "/api/assistant/chat",
            headers={"X-Surface": "app", "X-Actor-Id": "act-cfo"},
            json={"message": "有什么待办"},
        ).json()
        assert res_ent["cards"]
        sub = res_ent["cards"][0]["subtitle"]
        assert "操作：" in sub
        assert "负责岗位：" in sub
        assert "finance_director" not in sub
        assert "post_journal_entry" not in sub
    finally:
        svc_ent.close()
        svc_ent.runtime.close()

