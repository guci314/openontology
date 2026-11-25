"""Code-First Read-Only M1 Ontology Advisor & M0/M1 Dual-Route Isolation Verification Suite."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest

from examples.enterprise_console_app import (
    DEMO_TOKEN_SECRET,
    build_console_service,
    build_starship_console,
)
from open_ontology.console_server import create_console_app, start_console_server

ROOT = Path(__file__).resolve().parents[1]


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


def _text(content: str) -> dict[str, Any]:
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


def test_1_m1_advisor_readonly_tools_static_check_and_zero_hot_mutation() -> None:
    seen_tool_names: list[list[str]] = []

    def _mock_advisor(req: dict[str, Any]) -> dict[str, Any]:
        tool_names = [t["function"]["name"] for t in req.get("tools", ())]
        seen_tool_names.append(tool_names)
        assert set(tool_names) == {"inspect_m1_blueprint", "run_static_check"}
        outs = [json.loads(m["content"]) for m in req["messages"] if m.get("role") == "tool"]
        if not outs:
            return _tc("t-insp", "inspect_m1_blueprint", {"object_type": "Starship"})
        if len(outs) == 1:
            assert outs[0]["ok"] is True
            assert outs[0]["object_types"][0]["name"] == "Starship"
            return _tc("t-chk", "run_static_check", {"force_refresh": True})
        assert outs[1]["verdict"] == "HEALTHY"
        return _text(
            "已完成 Starship 蓝图检查与 5/5 静态体检。建议在仓库中通过 Python `OverlayBuilder` 添加 `x_tier` 字段并走 Git PR 发布。"
        )

    svc = build_console_service(
        mode="starship",
        demo_actor_switch=True,
        assistant_llm_client=_mock_advisor,
    )
    try:
        client = TestClient(create_console_app(svc))
        fp_before = client.get("/api/blueprint").json()["blueprint_fingerprint"]

        resp = client.post(
            "/api/blueprint/expert/chat",
            json={"message": "检查 Starship 结构并给出增加 x_tier 字段的 Python 扩展建议"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert body["assistant_mode"] == "llm_sandbox"
        assert [t["tool"] for t in body["tool_trace"]] == [
            "inspect_m1_blueprint",
            "run_static_check",
        ]
        assert body["static_report"]["verdict"] == "HEALTHY"
        assert "OverlayBuilder" in body["reply"]

        # Primary runtime blueprint is strictly untouched
        assert client.get("/api/blueprint").json()["blueprint_fingerprint"] == fp_before

        # Retired Web hot-apply JSON draft endpoints must be gone
        assert client.get("/api/blueprint/drafts/M1D-0001").status_code == 404
        assert client.post("/api/blueprint/drafts/M1D-0001/apply").status_code in (404, 405)
        assert client.delete("/api/blueprint/drafts/M1D-0001").status_code in (404, 405)
    finally:
        svc.close()
        svc.runtime.close()


def test_2_m1_advisor_offline_fallback_and_fail_closed_auth() -> None:
    svc = build_console_service(
        mode="standalone",
        demo_actor_switch=False,
        enable_llm_assistant=False,
    )
    try:
        client = TestClient(create_console_app(svc))
        unauth = client.post("/api/blueprint/expert/chat", json={"message": "check"})
        assert unauth.status_code in (401, 403)

        cfo_headers = {"Authorization": f"Bearer {DEMO_TOKEN_SECRET['act-cfo']}"}
        resp = client.post(
            "/api/blueprint/expert/chat",
            headers=cfo_headers,
            json={"message": "静态体检"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert body["assistant_mode"] == "offline_fallback"
        assert body["static_report"]["verdict"] == "HEALTHY"
        assert "Git PR" in body["reply"]
    finally:
        svc.close()
        svc.runtime.close()


def test_3_playwright_m0_m1_dual_agent_route_isolation_and_static_check() -> None:
    playwright_sync = pytest.importorskip("playwright.sync_api")
    sync_playwright = playwright_sync.sync_playwright

    dist_index = ROOT / "web" / "dist" / "index.html"
    assert dist_index.is_file(), f"Frontend dist build missing at {dist_index}"

    svc = build_starship_console(demo_actor_switch=True)
    handle = start_console_server(svc, host="127.0.0.1", port=0, static_dir=ROOT / "web" / "dist")
    console_errors: list[str] = []
    page_errors: list[str] = []
    bad_responses: list[str] = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 800})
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

            # M0 view shows Assistant button, hides M1 Ontology Advisor
            page.goto(f"{handle.base_url}/legacy", wait_until="networkidle")
            page.wait_for_selector('[data-testid="open-assistant-btn"]')
            assert page.locator('[data-testid="open-ontology-expert-btn"]').count() == 0

            # M1 /blueprint view hides M0 Assistant, shows M1 Ontology Advisor
            page.click('[data-testid="nav-blueprint"]')
            page.wait_for_selector('[data-testid="blueprint-page"]')
            page.wait_for_selector('[data-testid="open-ontology-expert-btn"]')
            assert page.locator('[data-testid="open-assistant-btn"]').count() == 0

            # Open M1 Advisor drawer and run offline static check prompt
            page.click('[data-testid="open-ontology-expert-btn"]')
            page.wait_for_selector('[data-testid="ontology-expert-drawer"]')
            page.fill('[data-testid="expert-input"]', "检查模型健康状态")
            page.click('[data-testid="expert-send-btn"]')
            page.wait_for_selector('[data-testid="expert-static-badge"]')
            assert "HEALTHY" in page.inner_text('[data-testid="expert-static-badge"]')
            # Zero DOAL hot-apply buttons exist
            assert page.locator('[data-testid="apply-doal-draft-btn"]').count() == 0
            assert page.locator('[data-testid="export-doal-btn"]').count() == 0

            browser.close()

        assert console_errors == []
        assert page_errors == []
        assert bad_responses == []
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()
