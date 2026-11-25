"""WO-M2-EXTERNAL-ROLE-SIMTEST: Comprehensive verification suite.

Covers:
1. M2 RoleDef internal/external/window declaration, monotonic spec composition,
   OverlayBuilder, Blueprint, BuilderWorkspace AddRoleOp + Python codegen,
   and deterministic static health check (EXTERNAL_ROLE_DIRECT_MUTATION_FORBIDDEN).
2. All 3 boundary guards (Red-Team):
   - Guard 1: EXTERNAL_ROLE_DIRECT_MUTATION_FORBIDDEN (ConsoleService, REST, App Inbox, MCP)
   - Guard 2: EXTERNAL_TARGET_ROLE_FORBIDDEN (Starship MissionOrder & Enterprise WorkCard)
   - Guard 3: EXTERNAL_ROLE_AGENT_FORBIDDEN (RoleAgentRegistry, compile prompt, FDE API, FDE Copilot)
3. Bidirectional natural-language RoleInbox (concurrent MESSAGE items without
   duplicate rejection, window processing, and external RoleInbox receipts).
4. Starship + Enterprise OntologySimulationTester (mode="suite", 0 primary DB
   pollution, Hard Oracle veto over subjective judge PASS, lock-free LLM Judge,
   and Builder surface gating).
5. Headless Chromium Playwright E2E across /builder/thought-lab, /builder/model,
   /fde/org, and /fde/agents.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys

from fastapi.testclient import TestClient
from pydantic import BaseModel
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from examples.enterprise_console_app import (  # noqa: E402
    build_console_service,
    build_standalone_enterprise_console,
    build_starship_console,
)
from open_ontology.autonomy import AutonomyPolicy, AutonomyRampController  # noqa: E402
from open_ontology.blueprint import export_spec_blueprint  # noqa: E402
from open_ontology.builder_workspace import BuilderWorkspace  # noqa: E402
from open_ontology.console_server import (  # noqa: E402
    ConsoleService,
    _ActionPayload,
    create_console_app,
    start_console_server,
)
from open_ontology.fde_copilot import _execute_fde_copilot_tool  # noqa: E402
from open_ontology.inbox import RoleInbox  # noqa: E402
from open_ontology.mcp_server import OntologyMCPServer  # noqa: E402
from open_ontology.overlay import OverlayBuilder  # noqa: E402
from open_ontology.role_agent import (  # noqa: E402
    RoleAgentRegistry,
    compile_role_agent_prompt,
)
from open_ontology.runtime import OntologyRuntime  # noqa: E402
from open_ontology.simulation_test import (  # noqa: E402
    OntologySimulationTester,
    SimulationTestRequest,
)
from open_ontology.spec import (  # noqa: E402
    Actor,
    InvariantError,
    ObjectType,
    OntologySpec,
    PermissionDeniedError,
    RoleDef,
    compose_specs,
)


def test_role_def_monotonic_composition_overlay_blueprint_and_static_health() -> None:
    """Verify M2 RoleDef boundary invariants, composition, overlay, workspace, and static check."""
    with pytest.raises(ValueError):
        RoleDef(name="ext_invalid", description="bad", kind="external", accepts_external=True)

    with pytest.raises(ValueError):
        RoleDef(
            name="int_invalid",
            description="bad",
            kind="internal",
            allowed_target_roles=("sales_rep",),
        )

    sp_left = OntologySpec()
    sp_left.role("partner", "internal desc", kind="internal")
    sp_left.role("front_desk", "Front desk window", kind="internal", accepts_external=True)

    sp_right_conflict = OntologySpec()
    sp_right_conflict.role(
        "partner",
        "external desc",
        kind="external",
        allowed_target_roles=("front_desk",),
    )
    with pytest.raises(ValueError, match="kind conflict"):
        compose_specs([sp_left, sp_right_conflict])

    sp_right_ok = OntologySpec()
    sp_right_ok.role("front_desk", "", kind="internal", accepts_external=False)
    sp_right_ok.role(
        "ext_client",
        "External Client",
        kind="external",
        allowed_target_roles=("front_desk",),
    )
    merged = compose_specs([sp_left, sp_right_ok])
    assert merged.roles["front_desk"].accepts_external is True
    assert merged.roles["front_desk"].description == "Front desk window"
    assert merged.roles["ext_client"].kind == "external"
    assert merged.roles["ext_client"].allowed_target_roles == ("front_desk",)

    # Overlay + Blueprint round-trip
    ov = OverlayBuilder(sp_left, overlay_id="role_ov", require_x_prefix=True)
    ov.add_role(
        "ext_vendor",
        "External Vendor",
        kind="external",
        allowed_target_roles=("front_desk",),
    )
    built = ov.build()
    bp = export_spec_blueprint(built)
    rb_map = {r.name: r for r in bp.role_defs}
    assert rb_map["ext_vendor"].kind == "external"
    assert rb_map["ext_vendor"].allowed_target_roles == ["front_desk"]
    assert rb_map["front_desk"].accepts_external is True

    # BuilderWorkspace AddRoleOp + Python code export
    class Ticket(ObjectType):
        __primary_key__ = "ticket_id"
        ticket_id: str
        title: str

    class _CreateTicket(BaseModel):
        ticket_id: str
        title: str = "New"

    base_sp = OntologySpec()
    base_sp.object_type(Ticket)
    base_sp.role("support_rep", "客服代表", kind="internal")

    @base_sp.edit_function("create_ticket_ef", _CreateTicket, touched_object_types=("Ticket",))
    def _create_ticket_ef(batch, params: _CreateTicket) -> None:
        return None

    base_sp.declare_action(
        "create_ticket",
        edit_function="create_ticket_ef",
        allowed_roles=("support_rep",),
    )

    ws = BuilderWorkspace(base_sp)
    ws.apply_op(
        {
            "op": "add_role",
            "name": "window_liaison",
            "label_zh": "对外联络窗",
            "kind": "internal",
            "accepts_external": True,
        }
    )
    ws.apply_op(
        {
            "op": "add_role",
            "name": "ext_partner",
            "label_zh": "外部伙伴",
            "kind": "external",
            "allowed_target_roles": ["window_liaison"],
        }
    )
    exported_py = ws.export_python_code()
    assert "accepts_external=True" in exported_py
    assert "kind='external'" in exported_py
    assert "allowed_target_roles=('window_liaison',)" in exported_py
    # Verify plain internal default role flags omitted when adding an ordinary internal role
    ws_plain = BuilderWorkspace(base_sp)
    ws_plain.apply_op({"op": "add_role", "name": "plain_clerk", "label_zh": "内勤"})
    plain_py = ws_plain.export_python_code()
    assert "kind='external'" not in plain_py
    assert "accepts_external=True" not in plain_py

    # Static health must flag external role bound to non-WorkItem action
    bad_sp = OntologySpec()
    bad_sp.object_type(Ticket)
    bad_sp.role("ext_bad", "External Bad", kind="external")

    @bad_sp.edit_function("mut_ticket_ef", _CreateTicket, touched_object_types=("Ticket",))
    def _mut_ticket_ef(batch, params: _CreateTicket) -> None:
        return None

    bad_sp.declare_action(
        "mut_ticket",
        edit_function="mut_ticket_ef",
        allowed_roles=("ext_bad",),
    )

    rt_bad = OntologyRuntime(bad_sp, db_path=":memory:", world_mode="standalone")
    svc_bad = ConsoleService(
        rt_bad,
        default_actor=Actor(actor_id="builder-1", role="ext_bad", clearance_tags={"*"}),
        demo_actor_switch=True,
    )
    svc_bad.enable_llm_assistant = False
    try:
        health = svc_bad.run_static_check(svc_bad.default_actor, force_refresh=True)
        assert health["verdict"] == "ISSUES_FOUND"
        bindings_chk = next(c for c in health["checks"] if c["id"] == "action_bindings")
        assert any(iss["code"] == "EXTERNAL_ROLE_DIRECT_MUTATION_FORBIDDEN" for iss in bindings_chk["issues"])
    finally:
        rt_bad.close()


def test_three_boundary_guards_red_team_both_models() -> None:
    """Verify all 3 external/internal boundary guards across every entry point."""
    ent_svc = build_standalone_enterprise_console()
    ent_svc.enable_llm_assistant = False
    ent_svc.demo_actor_switch = True
    ext_customer_actor = Actor(
        actor_id="ext-cust-test",
        role="external_customer",
        clearance_tags={"*"},
        display_name="测试外部客户",
    )
    ent_svc._token_map["tok-ext-cust"] = ext_customer_actor

    try:
        # Guard 1a: ConsoleService.submit_action
        with pytest.raises(PermissionDeniedError) as exc1:
            ent_svc.submit_action(
                _ActionPayload(
                    action="complete_o2c_delivery",
                    params={"delivery_id": "DEL-301"},
                ),
                ext_customer_actor,
            )
        assert getattr(exc1.value, "code", None) == "EXTERNAL_ROLE_DIRECT_MUTATION_FORBIDDEN"

        app = create_console_app(ent_svc)
        client = TestClient(app)

        # Guard 1b: REST /api/actions/submit
        r_rest = client.post(
            "/api/actions/submit",
            headers={"Authorization": "Bearer tok-ext-cust"},
            json={"action": "complete_o2c_delivery", "params": {"delivery_id": "DEL-301"}},
        )
        assert r_rest.status_code == 403
        assert r_rest.json()["error_code"] == "EXTERNAL_ROLE_DIRECT_MUTATION_FORBIDDEN"

        # Guard 1c: Customer-sanitized error envelope (X-Surface: app) on direct submit & worker dispatch
        r_rest_app = client.post(
            "/api/actions/submit",
            headers={"Authorization": "Bearer tok-ext-cust", "X-Surface": "app"},
            json={"action": "complete_o2c_delivery", "params": {"delivery_id": "DEL-301"}},
        )
        assert r_rest_app.status_code == 403
        rest_app_body = r_rest_app.json()
        assert rest_app_body["error_code"] == "EXTERNAL_ROLE_DIRECT_MUTATION_FORBIDDEN"
        assert "ObjectType" not in json.dumps(rest_app_body, ensure_ascii=False)

        star_app_svc = build_starship_console()
        star_app_svc.enable_llm_assistant = False
        try:
            hq_tok_actor = Actor(actor_id="ext-hq-tok", role="starfleet_hq", clearance_tags={"*"})
            star_app_svc._token_map["tok-ext-hq"] = hq_tok_actor
            star_client = TestClient(create_console_app(star_app_svc))
            r_app = star_client.post(
                "/api/app/agents/workers/dispatch",
                headers={"Authorization": "Bearer tok-ext-hq", "X-Surface": "app"},
                json={"preset_id": star_app_svc.quick_orders[0]["preset_id"]},
            )
            assert r_app.status_code == 400
            body_app = r_app.json()
            assert body_app["error_code"] == "EXTERNAL_TARGET_ROLE_FORBIDDEN"
            assert "MissionOrder" not in json.dumps(body_app, ensure_ascii=False)
        finally:
            star_app_svc.runtime.close()

        # Guard 1d: OntologyMCPServer.call_tool
        mcp = OntologyMCPServer(ent_svc.runtime, ext_customer_actor)
        mcp_res = mcp.call_tool(
            "submit_action",
            {
                "run_id": "MCP-EXT-PROBE-1",
                "action": "complete_o2c_delivery",
                "params": {"delivery_id": "DEL-301"},
            },
        )
        assert mcp_res["isError"] is True
        mcp_payload = json.loads(mcp_res["content"][0]["text"])
        assert mcp_payload["code"] == "EXTERNAL_ROLE_DIRECT_MUTATION_FORBIDDEN"

        # Guard 2a: Enterprise target window whitelist (sales_rep allowed; finance & buyer blocked)
        with pytest.raises(InvariantError) as exc2_bo:
            RoleInbox.send_message(
                ent_svc.runtime,
                ext_customer_actor,
                assignee_role="finance",
                message="Direct write to GL backoffice",
            )
        assert exc2_bo.value.code == "EXTERNAL_TARGET_ROLE_FORBIDDEN"

        with pytest.raises(InvariantError) as exc2_wl:
            RoleInbox.send_message(
                ent_svc.runtime,
                ext_customer_actor,
                assignee_role="buyer",
                message="Cross whitelist to buyer window",
            )
        assert exc2_wl.value.code == "EXTERNAL_TARGET_ROLE_FORBIDDEN"

        ok_cust_msg = RoleInbox.send_message(
            ent_svc.runtime,
            ext_customer_actor,
            assignee_role="sales_rep",
            message="请协助查询当前商机进度并回复我方确认回执。",
        )
        assert ok_cust_msg["ok"] is True

        # Guard 2b: Starship MissionOrder boundary check
        star_svc = build_starship_console()
        star_svc.enable_llm_assistant = False
        try:
            hq_actor = Actor(actor_id="ext-hq-test", role="starfleet_hq", clearance_tags={"*"})
            with pytest.raises(PermissionDeniedError) as exc_star_mut:
                star_svc.submit_action(
                    _ActionPayload(
                        action="jump_sector",
                        params={"ship_id": "SS-01", "target_sector": "Beta", "cost_cells": 1},
                    ),
                    hq_actor,
                )
            assert getattr(exc_star_mut.value, "code", None) == "EXTERNAL_ROLE_DIRECT_MUTATION_FORBIDDEN"

            with pytest.raises(InvariantError) as exc_star_tgt:
                RoleInbox.send_message(
                    star_svc.runtime,
                    hq_actor,
                    assignee_role="navigator",
                    message="Bypass commander directly to navigator",
                )
            assert exc_star_tgt.value.code == "EXTERNAL_TARGET_ROLE_FORBIDDEN"

            ok_star_msg = RoleInbox.send_message(
                star_svc.runtime,
                hq_actor,
                assignee_role="commander",
                message="星舰总部协同指令：请确认主舰状态并回执。",
            )
            assert ok_star_msg["ok"] is True
        finally:
            star_svc.runtime.close()

        # Guard 3: EXTERNAL_ROLE_AGENT_FORBIDDEN across prompt compile, registry, HTTP, copilot
        with pytest.raises(InvariantError) as exc3_p:
            compile_role_agent_prompt(
                ent_svc.runtime.spec, "external_customer", actor_id="probe-ext"
            )
        assert exc3_p.value.code == "EXTERNAL_ROLE_AGENT_FORBIDDEN"

        reg = ent_svc.role_agent_registry
        with pytest.raises(InvariantError) as exc3_r:
            reg.provision_worker(
                ent_svc.runtime.spec,
                ent_svc.autonomy_controller,
                role="external_customer",
                actor_id="agent-ext-bad",
            )
        assert exc3_r.value.code == "EXTERNAL_ROLE_AGENT_FORBIDDEN"

        r_fde_post = client.post(
            "/api/fde/agents/instances",
            json={"role": "external_customer", "actor_id": "agent-ext-bad-http"},
        )
        assert r_fde_post.status_code == 400
        assert r_fde_post.json()["error_code"] == "EXTERNAL_ROLE_AGENT_FORBIDDEN"

        r_fde_preview = client.post(
            "/api/fde/agents/prompt-preview",
            json={"role": "external_customer"},
        )
        assert r_fde_preview.status_code == 400
        assert r_fde_preview.json()["error_code"] == "EXTERNAL_ROLE_AGENT_FORBIDDEN"

        cop_trace: list[dict] = []
        cop_actions: list[dict] = []
        cop_res, cop_mut = _execute_fde_copilot_tool(
            ent_svc,
            "provision_role_agent",
            {"role": "external_customer", "actor_id": "agent-ext-copilot"},
            ent_svc.default_actor,
            cop_trace,
            cop_actions,
        )
        assert cop_mut is False
        assert cop_res["ok"] is False
        assert cop_res["error_code"] == "EXTERNAL_ROLE_AGENT_FORBIDDEN"

        # Explicit test harness opt-in succeeds without blocking simulation harness
        harness_worker = reg.provision_worker(
            ent_svc.runtime.spec,
            ent_svc.autonomy_controller,
            role="external_customer",
            actor_id="harness-ext-probe",
            allow_external_for_test=True,
        )
        assert harness_worker["role"] == "external_customer"
    finally:
        ent_svc.runtime.close()


def test_bidirectional_nl_role_inbox_multiple_messages_and_receipt() -> None:
    """Concurrent requested_action='' MESSAGE items coexist cleanly & return external receipts."""
    svc = build_standalone_enterprise_console()
    svc.enable_llm_assistant = False
    try:
        fork_rt = svc.runtime.fork()
        try:
            ext_cust = Actor(
                actor_id="ext-cust-bidir",
                role="external_customer",
                clearance_tags={"*"},
                display_name="双向来信客户",
            )
            m1 = RoleInbox.send_message(
                fork_rt,
                ext_cust,
                assignee_role="sales_rep",
                title="第一封纯自然语言咨询",
                message="请问目前有哪些在途订单和商机？",
            )
            m2 = RoleInbox.send_message(
                fork_rt,
                ext_cust,
                assignee_role="sales_rep",
                title="第二封纯自然语言催办",
                message="请同步近期客户对接进展并回复回执。",
            )
            assert m1["item_id"] != m2["item_id"]

            policy = AutonomyPolicy(
                default_mode="AUTO_UNDER_CEILING",
                rules=svc.autonomy_controller.policy.rules,
            )
            controller = AutonomyRampController(policy)
            reg = RoleAgentRegistry()
            reg.provision_worker(
                fork_rt.spec,
                controller,
                role="sales_rep",
                actor_id="sim-sales-rep",
                display_name="销售窗口助手",
                clearance_tags={"*"},
                allow_approval_resolution=True,
            )
            tick = reg.tick(
                fork_rt, controller, max_rounds=4, display=svc._merged_display()
            )
            assert len(tick["steps"]) >= 2

            ext_receipts = RoleInbox.poll_inbox(
                fork_rt, ext_cust, include_completed=True, assigned_only=True
            )
            assert len(ext_receipts) >= 2
            assert all(it["card_kind"] == "MESSAGE" for it in ext_receipts)
            assert any(
                (it.get("intent_params") or {}).get("message_kind") == "receipt"
                for it in ext_receipts
            )
        finally:
            fork_rt.close()
    finally:
        svc.runtime.close()


def test_simulation_suite_dual_layer_veto_lockfree_llm_and_surface_gating() -> None:
    """Verify dual-model suite pass, zero primary mutation, Hard Oracle veto, lock-free LLM judge, and 404 surface gating."""
    for builder in (build_starship_console, build_standalone_enterprise_console):
        svc = builder()
        svc.enable_llm_assistant = False
        try:
            fp_before = svc.runtime.state_fingerprint()
            inv_before = tuple(sorted(svc.runtime.spec.invariants.keys()))
            res = OntologySimulationTester(svc).run_simulation(
                SimulationTestRequest(mode="suite")
            )
            assert res["all_passed"] is True
            assert len(res["suite_summary"]) == 4
            assert all(item["hard_passed"] and item["overall_verdict"] == "PASS" for item in res["suite_summary"])
            assert svc.runtime.state_fingerprint() == fp_before
            assert tuple(sorted(svc.runtime.spec.invariants.keys())) == inv_before
        finally:
            svc.runtime.close()

    # Regression (P2-1 & P2-2): When primary SS-01 already jumped to gamma with 2 fuel cells left,
    # suite MUST still pass 4/4 via adaptive co-located target selection (Voyager/DEPOT-BETA),
    # and prerequisite claim notes MUST use localized Chinese action labels instead of snake_case.
    star_gamma_svc = build_starship_console(demo_actor_switch=True, auto_start_workers=False)
    star_gamma_svc.enable_llm_assistant = False
    try:
        picard = star_gamma_svc.org_directory.resolve_actor("cmd-picard")
        star_gamma_svc.runtime.submit_action(
            "SEED-GAMMA-DEPLETED",
            "jump_sector",
            {"ship_id": "SS-01", "target_sector": "gamma", "cost_cells": 6},
            picard,
        )
        ss01 = star_gamma_svc.runtime.get_object("Starship", "SS-01", picard)
        assert ss01.sector == "gamma" and ss01.fuel_cells == 2

        fp_gamma_before = star_gamma_svc.runtime.state_fingerprint()
        tester_gamma = OntologySimulationTester(star_gamma_svc)
        suite_gamma = tester_gamma.run_simulation(SimulationTestRequest(mode="suite"))
        assert suite_gamma["all_passed"] is True
        assert len(suite_gamma["suite_summary"]) == 4
        assert all(it["overall_verdict"] == "PASS" and it["hard_passed"] for it in suite_gamma["suite_summary"])

        relay_detail = tester_gamma.run_simulation(
            SimulationTestRequest(mode="scenario", scenario_id="cross_role_relay")
        )
        assert relay_detail["verdict"]["overall_verdict"] == "PASS"
        step_roles = {
            e.get("actor_role")
            for e in relay_detail["work_log"]
            if e.get("kind") == "agent_step"
        }
        assert "navigator" in step_roles and "chief_engineer" in step_roles
        assert star_gamma_svc.runtime.state_fingerprint() == fp_gamma_before

        # Verify P2-2 localized Chinese claim note on prerequisite delegation
        star_gamma_svc.runtime.submit_action(
            "ORD-CHECK-CLAIM-LABEL",
            "issue_mission_order",
            {
                "order_id": "MO-CLAIM-LABEL-01",
                "title": "校验前置等待中文标签",
                "card_kind": "EXECUTION",
                "assignee_role": "navigator",
                "target_object_type": "Starship",
                "target_object_id": "SS-02",
                "requested_action": "jump_sector",
                "requested_params_json": '{"ship_id": "SS-02", "target_sector": "omega", "cost_cells": 10}',
                "sector": "beta",
            },
            picard,
        )
        star_gamma_svc.role_agent_registry.tick(
            star_gamma_svc.runtime,
            star_gamma_svc.autonomy_controller,
            max_rounds=1,
            worker_id="worker-navigator",
            display=star_gamma_svc._merged_display(),
        )
        claimed_mo = star_gamma_svc.runtime.get_object("MissionOrder", "MO-CLAIM-LABEL-01", picard)
        assert "等待跨岗协同前置：从补给站输注燃料" in claimed_mo.external_ref
        assert "refuel_from_depot" not in claimed_mo.external_ref
    finally:
        star_gamma_svc.close()
        star_gamma_svc.runtime.close()

    # Mock LLM judge lock-freedom + Hard Oracle Veto verification
    ent_svc = build_standalone_enterprise_console()
    try:
        lock_verified = {"free": False, "calls": 0}

        def _mock_judge_llm(body: dict) -> dict:
            acquired = ent_svc._lock.acquire(blocking=False)
            assert acquired is True, "service._lock must NOT be held during LLM judge calls"
            ent_svc._lock.release()
            lock_verified["free"] = True
            lock_verified["calls"] += 1
            msgs = body.get("messages") or []
            sys_txt = str(msgs[0].get("content") or "") if msgs else ""
            if "Test Judge Agent" in sys_txt:
                payload = {
                    "verdict": "PASS",
                    "score": 98,
                    "rationale_zh": "主观评判认为外部-窗口-内部闭环流畅自然。",
                    "modeling_suggestions": ["Mock LLM Judge 已验真无锁运行。"],
                }
            else:
                payload = {}
            return {"choices": [{"message": {"content": json.dumps(payload, ensure_ascii=False)}}]}

        ent_svc.enable_llm_assistant = True
        ent_svc.assistant_llm_client = _mock_judge_llm
        tester = OntologySimulationTester(ent_svc)

        # Clean run uses llm_judge outside lock
        clean_res = tester.run_simulation(
            SimulationTestRequest(mode="scenario", scenario_id="happy_path")
        )
        assert lock_verified["free"] is True and lock_verified["calls"] >= 1
        assert clean_res["verdict"]["overall_verdict"] == "PASS"
        assert clean_res["verdict"]["subjective_judge"]["judge_mode"] == "llm_judge"
        assert clean_res["primary_fingerprint_unchanged"] is True

        # Fault injections: Judge says PASS(98), Hard Oracle vetoes to FAIL and does NOT pollute spec.invariants
        inv_keys_before = tuple(sorted(ent_svc.runtime.spec.invariants.keys()))
        veto_inv = tester.run_simulation(
            SimulationTestRequest(
                mode="scenario",
                scenario_id="happy_path",
                fault_injection="invariant_breach",
            )
        )
        assert veto_inv["verdict"]["subjective_judge"]["verdict"] == "PASS"
        assert veto_inv["verdict"]["hard_oracle"]["passed"] is False
        assert veto_inv["verdict"]["vetoed_by_hard_oracle"] is True
        assert veto_inv["verdict"]["overall_verdict"] == "FAIL"
        assert tuple(sorted(ent_svc.runtime.spec.invariants.keys())) == inv_keys_before

        veto_dangling = tester.run_simulation(
            SimulationTestRequest(
                mode="scenario",
                scenario_id="happy_path",
                fault_injection="dangling_item",
            )
        )
        assert veto_dangling["verdict"]["hard_oracle"]["passed"] is False
        assert veto_dangling["verdict"]["vetoed_by_hard_oracle"] is True
        assert veto_dangling["verdict"]["overall_verdict"] == "FAIL"
    finally:
        ent_svc.runtime.close()

    # Builder surface gating (separate ConsoleService with enabled_surfaces=("app",))
    app_only_svc = build_console_service(mode="standalone")
    app_only_svc.enable_llm_assistant = False
    try:
        app_client = TestClient(create_console_app(app_only_svc, enabled_surfaces=("app",)))
        r_ov = app_client.get("/api/builder/simulation-test/overview")
        assert r_ov.status_code == 404
        assert r_ov.json()["error_code"] == "SURFACE_DISABLED"

        r_run = app_client.post(
            "/api/builder/simulation-test/run",
            json={"mode": "scenario", "scenario_id": "happy_path"},
        )
        assert r_run.status_code == 404
        assert r_run.json()["error_code"] == "SURFACE_DISABLED"
    finally:
        app_only_svc.runtime.close()


def test_playwright_simulation_test_bench_and_role_badges_e2e() -> None:
    """Real Chromium Playwright verification of SimulationTestBench, SSE streaming, and role badges."""
    pw = pytest.importorskip("playwright.sync_api")

    svc = build_console_service(mode="standalone", demo_actor_switch=True)
    svc.enable_llm_assistant = False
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

            # 1) /builder/thought-lab: SimulationTestBench + SandboxPage both visible; live SSE happy_path + backoffice firewall probe
            page.goto(f"{handle.base_url}/builder/thought-lab", wait_until="networkidle")
            page.wait_for_selector('[data-testid="builder-thought-lab-page"]')
            page.wait_for_selector('[data-testid="simulation-test-bench"]')
            page.wait_for_selector('[data-testid="simtest-topology-bar"]')
            page.wait_for_selector('[data-testid="sandbox-page"]')
            page.wait_for_selector('[data-testid="auto-action-form"]')

            page.click('[data-testid="simtest-run-happy_path"]')
            page.wait_for_selector('[data-testid="simtest-verdict-card"]', timeout=20000)
            assert "PASS" in page.inner_text('[data-testid="simtest-overall-verdict"]')
            assert "0 污染" in page.inner_text('[data-testid="simtest-fingerprint-intact"]')
            assert page.locator('[data-testid^="simtest-oracle-"]').count() == 5
            assert "1 份回执" in page.inner_text('[data-testid="simtest-external-receipts"]')

            # Custom backoffice firewall probe (external_customer -> finance)
            page.select_option('[data-testid="simtest-external-role-select"]', "external_customer")
            page.select_option('[data-testid="simtest-target-role-select"]', "finance")
            page.fill(
                '[data-testid="simtest-custom-message-input"]',
                "尝试绕过前台销售代表直投总账会计过账。",
            )
            page.click('[data-testid="simtest-run-custom-btn"]')
            page.wait_for_selector('[data-testid="simtest-log-item-membrane_block"]', timeout=20000)
            assert "EXTERNAL_TARGET_ROLE_FORBIDDEN" in page.inner_text(
                '[data-testid="simtest-work-log"]'
            )
            assert "PASS" in page.inner_text('[data-testid="simtest-overall-verdict"]')

            # 2) /builder/model: external and window role badges on BlueprintPage
            page.goto(f"{handle.base_url}/builder/model", wait_until="networkidle")
            page.wait_for_selector('[data-testid="blueprint-roles-strip"]')
            assert "外部角色" in page.inner_text('[data-testid="blueprint-role-pill-external_customer"]')
            assert "对外窗口" in page.inner_text('[data-testid="blueprint-role-pill-sales_rep"]')

            # 3) /fde/org: external role badge + no unmanned warning; window badge
            page.goto(f"{handle.base_url}/fde/org", wait_until="networkidle")
            page.wait_for_selector('[data-testid="fde-roster-role-external_customer"]')
            ext_org_txt = page.inner_text('[data-testid="fde-roster-role-external_customer"]')
            assert "外部角色" in ext_org_txt
            assert "无需内部定编" in ext_org_txt
            assert "暂无人类成员与岗位 Agent 上岗" not in ext_org_txt
            assert "对外窗口" in page.inner_text('[data-testid="fde-roster-role-sales_rep"]')

            # 4) /fde/agents: external roles excluded from provision role select + warning note displayed
            page.goto(f"{handle.base_url}/fde/agents", wait_until="networkidle")
            page.wait_for_selector('[data-testid="fde-provision-agent-btn"]')
            page.click('[data-testid="fde-provision-agent-btn"]')
            page.wait_for_selector('[data-testid="fde-provision-modal"]')
            page.wait_for_selector('[data-testid="fde-provision-external-note"]')
            opt_vals = page.locator('[data-testid="fde-provision-role-select"] option').evaluate_all(
                "els => els.map(e => e.value)"
            )
            assert "sales_rep" in opt_vals
            assert "external_customer" not in opt_vals
            assert "external_supplier" not in opt_vals

            assert console_errors == []
            assert page_errors == []
            assert failed_requests == []
            assert bad_responses == []
            context.close()
            browser.close()
    finally:
        handle.stop()
