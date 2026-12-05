"""Comprehensive TDD tests for Pure M2 ActorAdapter SPI, RoleDef.sop, FDE OpenAIActorAdapter & UI."""

from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from pydantic import BaseModel
import pytest

from adapters.openai_actor_adapter import OpenAIActorAdapter, register_openai_actor_adapter
from examples.enterprise_console_app import build_console_service
from open_ontology.actor_adapters import (
    ActorAdapterRegistry,
    describe_role_workbench,
    resolve_effective_capabilities,
)
from open_ontology.blueprint import export_spec_blueprint
from open_ontology.builder_workspace import BuilderWorkspace
from open_ontology.console_server import create_console_app
from open_ontology.counter_protocol import CounterNegotiationProtocol
from open_ontology.inbox import discover_work_item_types, register_work_item_primitives
from open_ontology.runtime import OntologyRuntime
from open_ontology.spec import (
    Actor,
    InvariantError,
    ObjectType,
    OntologySpec,
    RoleDef,
    ScopedViewSpec,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]


class _FakeResult:
    def __init__(self, final_output: str) -> None:
        self.final_output = final_output


async def _invoke_tool(agent: Any, tool_name: str, args_dict: dict[str, Any]) -> str:
    from agents.tool_context import ToolContext

    for tool in agent.tools:
        if getattr(tool, "name", "") == tool_name:
            raw_json = json.dumps(args_dict, ensure_ascii=False)
            ctx = ToolContext(context=None, tool_name=tool_name, tool_call_id="tc-1", tool_arguments=raw_json)
            return str(await tool.on_invoke_tool(ctx, raw_json))
    raise KeyError(f"tool {tool_name!r} not found on agent")


def _build_skyport_runtime() -> OntologyRuntime:
    class StarBerth(ObjectType):
        __primary_key__ = "berth_id"
        __title__ = "berth_title"
        __owned__ = True
        __masked_fields__ = {"internal_cost": ("dock_master",)}
        __mask_defaults__ = {"internal_cost": -1}

        berth_id: str
        berth_title: str = ""
        sector: str = ""
        internal_cost: int = 0
        status: str = "idle"

    class ReserveBerthParams(BaseModel):
        berth_id: str
        vessel_name: str
        urgency_note: str = ""

    class AuditCostParams(BaseModel):
        berth_id: str

    spec = OntologySpec()
    spec.object_type(StarBerth)
    spec.role("dock_master", "港务审批主管", kind="internal", sop="收到预约或特批审批工单时：\n1. 先查询对应 StarBerth 泊位现状；\n2. 若泊位状态为 idle 且理由充分（如科研/应急补给），调用 resolve_work_item 同意（complete）；\n3. 若泊位已被占用（booked），直接驳回（reject）并写明原因。")
    spec.role(
        "harbor_desk",
        "港务接待台",
        kind="internal",
        accepts_external=True,
        allowed_delegate_roles=("dock_master",),
        sop="1. 先查东区/西区空闲泊位。\n2. 优先向来访飞船推荐东区泊位。",
    )
    spec.role("copilot_auditor", "只读合规观察员", kind="internal", sop="只核查并留建议，不直接修改。")
    spec.role("visitor", "外部访客", kind="external", allowed_target_roles=("harbor_desk",))

    @spec.edit_function("reserve_berth", ReserveBerthParams, description="预约空闲泊位", touched_object_types=("StarBerth",))
    def _reserve_berth(ctx: Any, p: ReserveBerthParams) -> Any:
        obj = ctx.require(StarBerth, p.berth_id)
        ctx.modify(obj, status="booked")

    spec.declare_action(
        "reserve_berth",
        edit_function="reserve_berth",
        allowed_roles=("harbor_desk", "dock_master"),
        allow_external_origin=True,
        affects_source=False,
        description="为来访飞船预约泊位",
        touched_object_types=("StarBerth",),
    )

    @spec.function("count_idle_berths", AuditCostParams, description="查看指定泊位成本指标")
    def _count_idle_berths(ctx: Any, p: AuditCostParams) -> dict[str, Any]:
        obj = ctx.get(StarBerth, p.berth_id)
        return {"berth_id": obj.berth_id, "status": obj.status}

    spec.register_view(
        ScopedViewSpec(
            name="public_berths",
            roles=("visitor",),
            object_types=("StarBerth",),
            actions=("reserve_berth",),
            include_reachable_objects=False,
        )
    )
    spec.add_role(spec.roles["visitor"].model_copy(update={"disclosure_view": "public_berths"}))
    spec.update_display(
        {
            "roles": {
                "visitor": "来访船长",
                "harbor_desk": "港务接待台",
                "dock_master": "港务审批主管",
                "copilot_auditor": "合规观察员",
            },
            "objects": {"StarBerth": "星港泊位"},
            "actions": {"reserve_berth": "预约泊位"},
            "functions": {"count_idle_berths": "查询泊位状态"},
        }
    )
    register_work_item_primitives(spec)

    rt = OntologyRuntime(spec, db_path=":memory:")
    sys_act = Actor(actor_id="seed", role="dock_master", clearance_tags={"*"})
    rt.put_object(
        StarBerth(berth_id="SB-201", berth_title="星港东二号泊位", sector="东区", internal_cost=98765, status="idle"),
        actor=sys_act,
    )
    rt.put_object(
        StarBerth(berth_id="SB-202", berth_title="星港西三号泊位", sector="西区", internal_cost=55555, status="booked"),
        actor=sys_act,
    )
    return rt


def test_pure_ontology_modules_have_zero_ai_sdk_imports() -> None:
    forbidden = {"openai", "agents", "httpx", "anthropic", "adapters"}
    for fname in ("spec.py", "blueprint.py", "actor_adapters.py", "builder_mcp.py", "console_server.py"):
        src = (_REPO_ROOT / "open_ontology" / fname).read_text(encoding="utf-8")
        tree = ast.parse(src, filename=fname)
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imported.add(node.module.split(".")[0])
        assert not (imported & forbidden), f"{fname} imported forbidden SDK modules: {imported & forbidden}"


def test_role_def_sop_validation_inheritance_workspace_and_python_export() -> None:
    # External role cannot define sop
    with pytest.raises(ValueError, match="sop"):
        RoleDef(name="guest", kind="external", sop="外部不能写内部SOP")

    parent = OntologySpec()
    parent.role("clerk", "柜员", kind="internal", sop="规则A：核对证件")
    child = OntologySpec(extends=(parent,))
    assert child.roles["clerk"].sop == "规则A：核对证件"

    # BuilderWorkspace add_role + set_role_sop + export_python_code roundtrip
    rt = OntologyRuntime(OntologySpec(), db_path=":memory:")
    try:
        ws = BuilderWorkspace(OntologySpec(), runtime=rt, mode="greenfield", model_id="sop_demo", title_zh="SOP测试")
        ws.apply_batch(
            [
                {"op": "add_role", "name": "reviewer", "label_zh": "审核岗", "kind": "internal", "sop": "初版规程"},
                {"op": "set_role_sop", "role": "reviewer", "sop": "修订版：先核实再放行"},
            ]
        )
        assert rt.spec.roles["reviewer"].sop == "修订版：先核实再放行"
        bp = export_spec_blueprint(rt.spec)
        rev_bp = next(r for r in bp.role_defs if r.name == "reviewer")
        assert rev_bp.sop == "修订版：先核实再放行"
        py_code = ws.export_python_code()
        assert "修订版：先核实再放行" in py_code
        ast.parse(py_code)
    finally:
        rt.close()


def test_workbench_projection_monotonic_ceiling_and_option_validation(tmp_path) -> None:
    rt = _build_skyport_runtime()
    try:
        reg = ActorAdapterRegistry()
        register_openai_actor_adapter(reg, allow_in_pytest=False)

        wb_desk = describe_role_workbench(rt.spec, "harbor_desk")
        cap_ids = {c.capability_id for c in wb_desk.capabilities}
        assert {"search_public_catalog", "list_requestable_actions", "prepare_order_proposal", "query_objects", "list_inbox", "resolve_work_item", "open_work_item", "function:count_idle_berths", "action:reserve_berth"} <= cap_ids
        assert "先查东区/西区空闲泊位" in wb_desk.sop

        # Monotonic subset mount succeeds & persists
        mdir = tmp_path / "models" / "skyport"
        mounted = reg.mount_actor(
            spec=rt.spec,
            mdir=mdir,
            instance_id="main",
            role="harbor_desk",
            adapter_kind="openai_agents",
            display_name="港务小助手",
            allowed_capabilities=("search_public_catalog", "query_objects"),
            adapter_options={"mcp_servers": ["https://mcp.example.com/sse"]},
        )
        assert (mdir / "instances" / "main.actor_mounts.json").is_file()
        assert resolve_effective_capabilities(wb_desk, mounted) == ("search_public_catalog", "query_objects")

        # Out-of-ceiling capability MUST be rejected
        with pytest.raises(InvariantError) as exc_cap:
            reg.mount_actor(
                spec=rt.spec,
                mdir=mdir,
                instance_id="main",
                role="copilot_auditor",
                adapter_kind="openai_agents",
                allowed_capabilities=("action:reserve_berth",),
            )
        assert exc_cap.value.code == "CAPABILITY_EXCEEDS_ROLE_CEILING"

        # Non-HTTP MCP URL (stdio:) MUST be rejected by FDE adapter
        with pytest.raises(InvariantError) as exc_mcp:
            reg.mount_actor(
                spec=rt.spec,
                mdir=mdir,
                instance_id="main",
                role="dock_master",
                adapter_kind="openai_agents",
                adapter_options={"mcp_servers": ["stdio://local-cmd"]},
            )
        assert exc_mcp.value.code == "INVALID_PARAMETER"

        # Cleanup instance files
        reg.cleanup_instance(mdir, "main")
        assert not (mdir / "instances" / "main.actor_mounts.json").exists()
    finally:
        rt.close()


def test_inbox_auto_dispatch_approval_adjudication_sod_copilot_and_hop_breaker(tmp_path) -> None:
    rt = _build_skyport_runtime()
    try:
        reg = ActorAdapterRegistry(max_inbox_hops=5)
        llm_calls: list[str] = []

        async def _mock_runner(agent, prompt, session=None):
            llm_calls.append(agent.name)
            # 1) Direct WorkItem approval adjudication by dock_master
            if agent.name.startswith("RoleActor_dock_master") and "STUCK-TEST" in prompt:
                return _FakeResult("暂时信息不足，无法直接裁决。")
            if agent.name.startswith("RoleActor_dock_master") and "WI-" in prompt:
                # Extract item_id from JSON prompt
                wi_start = prompt.find("WI-")
                wi_id = prompt[wi_start : wi_start + 13].split('"')[0].strip()
                res = json.loads(
                    await _invoke_tool(
                        agent,
                        "resolve_work_item",
                        {
                            "item_id": wi_id,
                            "decision": "complete",
                            "resolution_note": "已核查 SB-201 状态为 idle，符合紧急科研停靠 SOP，同意放行。",
                        },
                    )
                )
                assert res["ok"] is True
                return _FakeResult("审批同意并办结。")

            # 2) COPILOT role inspects & logs advice without mutating
            if agent.name.startswith("RoleActor_copilot_auditor"):
                assert not any(getattr(t, "name", "") == "resolve_work_item" for t in agent.tools)
                wi_start = prompt.find("WI-")
                wi_id = prompt[wi_start : wi_start + 13].split('"')[0].strip()
                adv = json.loads(
                    await _invoke_tool(
                        agent,
                        "record_copilot_advice",
                        {"item_id": wi_id, "recommendation": "建议同意", "rationale": "泊位空闲"},
                    )
                )
                assert adv["ok"] is True
                return _FakeResult("已记录只读合规建议。")

            # 3) Loop test on harbor_desk -> keeps delegating to dock_master
            if agent.name.startswith("RoleActor_harbor_desk") and "WI-" in prompt:
                o = json.loads(
                    await _invoke_tool(
                        agent,
                        "open_work_item",
                        {"assignee_role": "harbor_desk", "title": "乒乓转派工单"},
                    )
                )
                assert o["ok"] is True
                return _FakeResult("已转派。")

            return _FakeResult("收到。")

        adp = register_openai_actor_adapter(
            reg,
            model_override="mock-model",
            runner_override=_mock_runner,
            allow_in_pytest=True,
        )
        mdir = tmp_path / "models" / "skyport"
        dm = reg.mount_actor(
            spec=rt.spec,
            mdir=mdir,
            instance_id="main",
            role="dock_master",
            actor_id="agt-dm-1",
            display_name="审批数字主管",
            autonomy_mode="AUTO",
        )
        cp = reg.mount_actor(
            spec=rt.spec,
            mdir=mdir,
            instance_id="main",
            role="copilot_auditor",
            actor_id="agt-cp-1",
            display_name="合规观察员Agent",
            autonomy_mode="COPILOT",
        )

        def _created_wi(res: dict[str, Any]) -> str:
            for chg in ((res.get("object_diff") or {}).get("object_changes") or ()):
                if chg.get("before") is None and chg.get("object_type") == "WorkItem" and chg.get("object_id"):
                    return str(chg["object_id"])
            raise AssertionError(f"no WorkItem created in {res}")

        # Case A: Requester (harbor_desk) opens an APPROVAL WorkItem for dock_master -> AUTO worker adjudicates & completes
        requester = Actor(actor_id="staff-front-1", role="harbor_desk", clearance_tags={"*"})
        open_res = rt.submit_action(
            "run-case-a",
            "open_work_item",
            {
                "title": "紧急科研停靠特批",
                "card_kind": "APPROVAL",
                "assignee_role": "dock_master",
                "target_object_type": "StarBerth",
                "target_object_id": "SB-201",
                "requested_action": "reserve_berth",
                "requested_params_json": json.dumps(
                    {"berth_id": "SB-201", "vessel_name": "科学探索号", "urgency_note": "紧急科研补给"},
                    ensure_ascii=False,
                ),
            },
            requester,
        )
        wi_id = _created_wi(open_res)

        out = asyncio.run(
            reg.dispatch_inbox_events(
                mdir=mdir,
                instance_id="main",
                run_with_runtime=lambda fn: fn(rt),
                seed_item_ids=[wi_id],
            )
        )
        assert out["processed_count"] == 1
        wi_cls = discover_work_item_types(rt.spec)[0]
        wi_after = rt.get_object(wi_cls, wi_id, requester)
        assert wi_after.status == "COMPLETED"
        assert "SB-201" in wi_after.resolution_note
        assert rt.get_object(rt.spec.object_types["StarBerth"], "SB-201", requester).status == "booked"
        # Check real OpenAI SQLiteSession file was persisted on disk!
        assert (mdir / "instances" / "main.openai_sessions.db").is_file()

        # Re-dispatching same WorkItem causes ZERO duplicate LLM calls
        calls_before = len(llm_calls)
        out_again = asyncio.run(
            reg.dispatch_inbox_events(
                mdir=mdir,
                instance_id="main",
                run_with_runtime=lambda fn: fn(rt),
                seed_item_ids=[wi_id],
            )
        )
        assert out_again["processed_count"] == 0
        assert len(llm_calls) == calls_before

        # Case B: Self-approval SoD check — if dock_master itself requested the APPROVAL item, M2 blocks resolution
        self_open = rt.submit_action(
            "run-case-b-open",
            "open_work_item",
            {
                "title": "自提审批",
                "card_kind": "APPROVAL",
                "assignee_role": "dock_master",
                "target_object_type": "StarBerth",
                "target_object_id": "SB-202",
                "requested_action": "reserve_berth",
                "requested_params_json": json.dumps(
                    {"berth_id": "SB-202", "vessel_name": "自提号"},
                    ensure_ascii=False,
                ),
            },
            dm.to_actor(),
        )
        self_wi = _created_wi(self_open)
        from open_ontology.spec import OpenOntologyError

        calls_before_sod = len(llm_calls)
        sod_dispatch = asyncio.run(
            reg.dispatch_inbox_events(
                mdir=mdir,
                instance_id="main",
                run_with_runtime=lambda fn: fn(rt),
                seed_item_ids=[self_wi],
            )
        )
        assert sod_dispatch["processed_count"] == 0
        assert len(llm_calls) == calls_before_sod
        assert any(
            r.get("skipped") is True and "SOD_SELF_APPROVAL_FORBIDDEN" in str(r.get("reason") or "")
            for r in sod_dispatch["processed"]
        )

        with pytest.raises(OpenOntologyError):
            rt.submit_action("run-case-b-claim", "claim_work_item", {"item_id": self_wi}, dm.to_actor())
            rt.submit_action(
                "run-case-b-complete",
                "complete_work_item",
                {"item_id": self_wi, "resolution_note": "试图自批"},
                dm.to_actor(),
            )

        # Case C: COPILOT worker leaves WorkItem OPEN & records advice only
        dm_human = Actor(actor_id="dm-human", role="dock_master", clearance_tags={"*"})
        cp_open = rt.submit_action(
            "run-case-c-open",
            "open_work_item",
            {"title": "合规抽检单", "card_kind": "EXECUTION", "assignee_role": "copilot_auditor"},
            dm_human,
        )
        cp_wi = _created_wi(cp_open)
        cp_out = asyncio.run(
            reg.dispatch_inbox_events(
                mdir=mdir,
                instance_id="main",
                run_with_runtime=lambda fn: fn(rt),
                seed_item_ids=[cp_wi],
            )
        )
        assert cp_out["processed_count"] == 1
        assert rt.get_object(wi_cls, cp_wi, requester).status == "OPEN"
        cp_saved = reg.get_mounted(mdir, "main", cp.actor_id)
        assert "建议同意" in cp_saved.handled_work_items[cp_wi]["summary"]

        # Case D: Cascade hop limit circuit breaker stops self-delegation loop cleanly at max_hops=3
        reg.set_status(mdir, "main", dm.actor_id, "PAUSED")
        reg.mount_actor(
            spec=rt.spec,
            mdir=mdir,
            instance_id="main",
            role="harbor_desk",
            actor_id="agt-hd-loop",
            display_name="转派测试员",
            autonomy_mode="AUTO",
        )
        loop_open = rt.submit_action(
            "run-case-d-open",
            "open_work_item",
            {"title": "递归测试单", "card_kind": "EXECUTION", "assignee_role": "harbor_desk"},
            Actor(actor_id="dm-human", role="dock_master", clearance_tags={"*"}),
        )
        loop_wi = _created_wi(loop_open)
        loop_out = asyncio.run(
            reg.dispatch_inbox_events(
                mdir=mdir,
                instance_id="main",
                run_with_runtime=lambda fn: fn(rt),
                seed_item_ids=[loop_wi],
                max_hops=3,
            )
        )
        assert loop_out["hop_limit_reached"] is True
        assert loop_out["processed_count"] == 3

        # Case E: Stuck-CLAIMED auto-escalation safety net when AUTO worker returns prose without resolving/delegating
        reg.set_status(mdir, "main", dm.actor_id, "ONLINE")
        stuck_open = rt.submit_action(
            "run-case-e-open",
            "open_work_item",
            {"title": "STUCK-TEST 停靠核查", "card_kind": "EXECUTION", "assignee_role": "dock_master"},
            requester,
        )
        stuck_wi = _created_wi(stuck_open)
        stuck_out = asyncio.run(
            reg.dispatch_inbox_events(
                mdir=mdir,
                instance_id="main",
                run_with_runtime=lambda fn: fn(rt),
                seed_item_ids=[stuck_wi],
            )
        )
        assert stuck_out["processed_count"] == 1
        assert stuck_out["processed"][0]["decision"] == "auto_escalated"
        stuck_after = rt.get_object(wi_cls, stuck_wi, requester)
        assert stuck_after.status == "ESCALATED"
        assert "未能自动完成本次办理" in stuck_after.resolution_note

        adp.cleanup_instance(instance_id="main", model_dir=mdir)
    finally:
        rt.close()


def test_counter_session_isolation_across_external_customers(tmp_path) -> None:
    rt = _build_skyport_runtime()
    try:
        reg = ActorAdapterRegistry()
        seen_sessions: list[tuple[str, str]] = []

        async def _mock_runner(agent, turn_input, session=None):
            seen_sessions.append((agent.name, str(turn_input)))
            return _FakeResult("东区有 SB-201 空闲，已记录您的需求。")

        register_openai_actor_adapter(
            reg,
            model_override="mock-model",
            runner_override=_mock_runner,
            allow_in_pytest=True,
        )
        mdir = tmp_path / "models" / "skyport"
        mounted = reg.mount_actor(
            spec=rt.spec,
            mdir=mdir,
            instance_id="main",
            role="harbor_desk",
            actor_id="agt-hd-1",
            display_name="星港客服",
        )
        proto = CounterNegotiationProtocol(default_max_turns=20)
        cust_a = Actor(actor_id="ext-a", role="visitor", clearance_tags={"*"})
        cust_b = Actor(actor_id="ext-b", role="visitor", clearance_tags={"*"})
        s_a = proto.open_session(rt, cust_a, "harbor_desk", "")
        s_b = proto.open_session(rt, cust_b, "harbor_desk", "")

        asyncio.run(
            reg.dispatch_counter_turn(
                protocol=proto,
                session_id=s_a.session_id,
                external_actor=cust_a,
                utterance="我是A船长，暗号阿尔法-999，查看泊位",
                run_with_runtime=lambda fn: fn(rt),
                mdir=mdir,
                instance_id="main",
            )
        )
        asyncio.run(
            reg.dispatch_counter_turn(
                protocol=proto,
                session_id=s_b.session_id,
                external_actor=cust_b,
                utterance="我是B船长，查看泊位",
                run_with_runtime=lambda fn: fn(rt),
                mdir=mdir,
                instance_id="main",
            )
        )
        adp = reg.get_adapter("openai_agents")
        assert isinstance(adp, OpenAIActorAdapter)
        hist_a = asyncio.run(
            adp.get_history(mounted, instance_id="main", model_dir=mdir, scope=f"neg:{s_a.session_id}")
        )
        hist_b = asyncio.run(
            adp.get_history(mounted, instance_id="main", model_dir=mdir, scope=f"neg:{s_b.session_id}")
        )
        # Check SQLiteSession stores per-customer isolation cleanly
        sess_a = adp._get_session(mdir, "main", f"oa:{mounted.actor_id}:neg:{s_a.session_id}")
        sess_b = adp._get_session(mdir, "main", f"oa:{mounted.actor_id}:neg:{s_b.session_id}")
        assert sess_a.session_id != sess_b.session_id
        assert len(seen_sessions) == 2
        assert "阿尔法-999" not in json.dumps(hist_b, ensure_ascii=False)
        assert isinstance(hist_a, list)

        # Masked fields must be completely omitted (not leaked with default 0 / -1 / field name) in DisclosurePacket
        from open_ontology.counter_protocol import build_disclosure_packet

        pkt_a = build_disclosure_packet(rt, cust_a)
        assert len(pkt_a.records) >= 1
        assert all("internal_cost" not in rec.fields for rec in pkt_a.records)

        # Ratchet #6: Localized proposal summary uses friendly label without raw PK, StarBerth:, or @v1
        t_prop = proto.exchange_turn(
            rt,
            s_a.session_id,
            cust_a,
            "帮我预约 SB-201 给海豚号",
            target_action="reserve_berth",
            proposed_params={"berth_id": "SB-201", "vessel_name": "海豚号", "urgency_note": "常规靠泊"},
            referenced_records=(("StarBerth", "SB-201", 1),),
        )
        assert t_prop.proposal is not None
        assert "星港东二号泊位" in t_prop.proposal.summary_text
        assert "SB-201" not in t_prop.proposal.summary_text
        assert "StarBerth:" not in t_prop.proposal.summary_text
        assert "@v1" not in t_prop.proposal.summary_text
    finally:
        rt.close()


def test_studio_http_and_playwright_pure_business_sop_and_actor_onboarding(tmp_path) -> None:
    pw = pytest.importorskip("playwright.sync_api")
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.console_server import start_console_server
    from scripts.judge_builder_ui_and_shell import _build_harness_html

    svc = build_console_service(mode="builder", ontologies_root=tmp_path / "ontologies")
    handle = start_console_server(svc, host="127.0.0.1", port=0, enabled_surfaces=("builder", "app"))
    base_url = handle.base_url.rstrip("/")
    try:
        async def _mock_runner(agent, prompt, session=None):
            return _FakeResult(
                "您好！我是窗口在岗数字员工，已核对本岗位全部能力：\n\n## 当前状态： | 泊位 | 状态 |\n|---|---|\n| SB-201 | 空闲 | 另外以上泊位可供预约。"
            )

        register_openai_actor_adapter(
            svc.actor_adapters,
            model_override="mock-model",
            runner_override=_mock_runner,
            allow_in_pytest=True,
        )
        srv = BuilderMCPServer(svc, preview_base_url=base_url)

        def _mcp(tool: str, args: dict[str, Any]) -> dict[str, Any]:
            res = srv.call_tool(tool, args, base_url=base_url)
            return json.loads(res["content"][0]["text"])

        assert _mcp("builder_create_ontology", {"model_id": "skyport_ui", "title_zh": "星港调度台", "starter": "blank_with_workcard"})["ok"]
        assert _mcp(
            "builder_apply_batch",
            {
                "ops": [
                    {"op": "add_role", "name": "dispatcher", "label_zh": "调度员", "kind": "internal", "sop": "收到停靠工单优先安排靠泊"},
                    {"op": "add_role", "name": "window_clerk", "label_zh": "窗口接待", "kind": "internal", "accepts_external": True, "allowed_delegate_roles": ["dispatcher"]},
                    {"op": "add_role", "name": "captain", "label_zh": "来访船长", "kind": "external", "allowed_target_roles": ["window_clerk"]},
                    {
                        "op": "add_object_type",
                        "name": "DockOrder",
                        "label_zh": "泊位预约单",
                        "primary_key": "order_id",
                        "fields": [
                            {"name": "vessel", "label_zh": "船名", "field_type": "str"},
                            {"name": "secret_cost", "label_zh": "内部成本", "field_type": "int", "default": 999},
                        ],
                        "initial_statuses": ["待确认"],
                        "transitions": {"待确认": ["已批准"]},
                    },
                    {
                        "op": "set_field_masking",
                        "object_type": "DockOrder",
                        "field_name": "secret_cost",
                        "allowed_roles": ["dispatcher"],
                    },
                    {
                        "op": "add_create_action",
                        "object_type": "DockOrder",
                        "action_name": "create_dock_order",
                        "label_zh": "新建泊位预约",
                        "allowed_roles": ["window_clerk", "dispatcher"],
                        "allow_external_origin": True,
                    },
                ]
            },
        )["ok"]

        diag_card = _mcp("builder_present_view", {"view_kind": "roles"})
        ledger_card = _mcp("builder_present_view", {"view_kind": "object_view", "instance_id": "main"})
        counter_card = _mcp("builder_present_view", {"view_kind": "reception_counter", "external_role": "captain", "instance_id": "main"})

        client_js_src = (_REPO_ROOT / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
        harness_html = _build_harness_html(
            client_js_src,
            [
                {
                    "label": "m1_roles",
                    "toolName": "mcp__openontology-builder__builder_present_view",
                    "result": diag_card,
                },
                {
                    "label": "m0_ledger",
                    "toolName": "mcp__openontology-builder__builder_present_view",
                    "result": ledger_card,
                },
                {
                    "label": "reception_counter",
                    "toolName": "mcp__openontology-builder__builder_present_view",
                    "result": counter_card,
                },
            ],
        )
        page_file = tmp_path / "actor_adapter_ui.html"
        page_file.write_text(harness_html, encoding="utf-8")

        page_errors: list[str] = []
        with pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1440, "height": 960})
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.goto(page_file.as_uri(), wait_until="load")
                page.wait_for_timeout(800)
                assert page_errors == [], f"JS pageerrors: {page_errors}"

                # 1) M1 业务蓝图 -> Edit Role SOP for window_clerk
                bp_card = page.locator('[data-oo-card-layer="m1-blueprint"]').first
                bp_card.locator('[data-oo-edit-role-sop="window_clerk"]').click()
                bp_card.locator('[data-oo-role-sop-input="true"]').fill("核对船名后再转交调度员审批。")
                bp_card.locator('[data-oo-save-role-sop="true"]').click()
                page.wait_for_timeout(400)
                assert svc.runtime.spec.roles["window_clerk"].sop == "核对船名后再转交调度员审批。"

                # 2) M0 业务台账 -> 👤 人员账号 -> Mount digital employee with monotonic capability checkboxes
                ledger = page.locator('[data-oo-card-layer="m0-ledger"]').first
                ledger.locator('[data-oo-objectview-actors-tab="true"]').click()
                ledger.locator('[data-oo-toggle-onboard="true"]').click()
                onboard_form_txt = ledger.locator('[data-oo-actor-onboard-form="true"]').inner_text()
                assert "全权履职" in onboard_form_txt
                assert "辅助预审" in onboard_form_txt
                assert "AUTO ·" not in onboard_form_txt
                assert "COPILOT ·" not in onboard_form_txt
                assert "* 或 字段:值" not in onboard_form_txt
                assert ledger.locator('[data-oo-onboard-tags="true"]').input_value() == ""
                ledger.locator('[data-oo-onboard-role="true"]').select_option("window_clerk")
                ledger.locator('[data-oo-onboard-name="true"]').fill("小星客服")
                # Uncheck one capability to verify monotonic narrowing works in UI
                ledger.locator('[data-oo-cap-checkbox="open_work_item"]').uncheck()
                ledger.locator('[data-oo-submit-onboard="true"]').click()
                page.wait_for_selector('[data-oo-mounted-actor-row]', timeout=10000)

                row_aid = ledger.locator('[data-oo-mounted-actor-row]').first.get_attribute("data-oo-mounted-actor-row")
                assert row_aid

                # Ratchet #4: Reception Counter duty banner updates LIVE across cards without page reload
                page.wait_for_function(
                    "() => { const b = document.querySelector('[data-oo-reception-isolation-banner=\"true\"]'); return b && b.innerText.includes('小星客服'); }",
                    timeout=8000,
                )

                # Ratchet #5 & Neon R1 P1#1: M1/M0 data-scope consistency & zero internal ID / code jargon in staff directory
                actors_txt = ledger.inner_text()
                assert "🔒 保密字段脱敏" in actors_txt
                assert "全部可见" not in actors_txt
                assert "账号编号" not in actors_txt
                assert "agt-" not in actors_txt
                assert "act-" not in actors_txt

                # 3) Chat directly with mounted digital employee inside M0台账
                ledger.locator(f'[data-oo-actor-chat-btn="{row_aid}"]').click()
                ledger.locator('[data-oo-actor-chat-input="true"]').fill("你好，请汇报状态")
                ledger.locator('[data-oo-actor-chat-send="true"]').click()
                ledger.locator('[data-oo-actor-chat-messages="true"] table td').first.wait_for(timeout=10000)
                page.wait_for_timeout(400)
                chat_msgs_txt = ledger.locator('[data-oo-actor-chat-messages="true"]').inner_text()
                assert "核对本岗位全部能力" in chat_msgs_txt
                # Ratchet #2 & #8: Real Markdown HTML table rendered (zero raw |---| pipes) AND zero vertical clipping on single Q&A
                assert "SB-201" in chat_msgs_txt
                assert "|---|" not in chat_msgs_txt
                chat_geom = ledger.locator('[data-oo-actor-chat-messages="true"]').evaluate(
                    "(el) => ({ scrollH: Math.ceil(el.scrollHeight), clientH: Math.ceil(el.clientHeight) })"
                )
                assert chat_geom["scrollH"] <= chat_geom["clientH"] + 2, f"Direct chat clipped on single Q&A: {chat_geom}"

                # Ratchet #8b: Confirmed Reception Counter hides raw 'CONFIRM' bubble & duplicate green reply bubble
                counter = page.locator('[data-oo-reception-counter="true"]').first
                counter.locator('[data-oo-counter-param="vessel"]').fill("极光号")
                counter.locator('[data-oo-send-negotiation-turn="true"]').click()
                counter.locator('[data-oo-confirm-proposal="true"]').wait_for(state="visible", timeout=10000)
                counter.locator('[data-oo-confirm-proposal="true"]').click()
                counter.locator('[data-oo-materialized-receipt="true"]').wait_for(state="visible", timeout=10000)
                turns_dom_txt = counter.locator('[data-oo-negotiation-turns="true"]').inner_text()
                assert "CONFIRM" not in turns_dom_txt
                assert "✅ 已核对并确认提交申请" in turns_dom_txt
                assert counter.locator('[data-oo-turn-phase="MATERIALIZED"]').count() == 0

                # Ratchet Neon R1 P1#2: Inline bullet lists in chat replies render as real <ul><li> elements
                ledger.locator('[data-oo-actor-chat-input="true"]').fill("再报一次列表")
                async def _bullet_mock(agent, prompt, session=None):
                    return _FakeResult("请核对以下要点： - 客户姓名：周大明\n- 联系电话：13966778899")
                adp_live = svc.actor_adapters._adapters["openai_agents"]
                old_runner = adp_live.runner_override
                adp_live.runner_override = _bullet_mock
                try:
                    ledger.locator('[data-oo-actor-chat-send="true"]').click()
                    ledger.locator('[data-oo-actor-chat-messages="true"] ul li').first.wait_for(timeout=10000)
                    li_texts = ledger.locator('[data-oo-actor-chat-messages="true"] ul li').all_inner_texts()
                    assert any("周大明" in t and not t.strip().startswith("-") for t in li_texts), li_texts
                finally:
                    adp_live.runner_override = old_runner

                # Ratchet #3: Seed resolved + rejected WorkItems and verify Inbox shows real resolution_note + green/red badges
                wc_actor = Actor(actor_id="wc-u", role="window_clerk", clearance_tags={"*"})
                disp_actor = Actor(actor_id="disp-u", role="dispatcher", clearance_tags={"*"})
                wi_res1 = svc.runtime.submit_action(
                    "r-ui-1",
                    "open_work_item",
                    {"title": "紧急停靠批复", "card_kind": "EXECUTION", "assignee_role": "dispatcher"},
                    wc_actor,
                )
                wi_res2 = svc.runtime.submit_action(
                    "r-ui-2",
                    "open_work_item",
                    {"title": "占用泊位拒绝", "card_kind": "EXECUTION", "assignee_role": "dispatcher"},
                    wc_actor,
                )
                wi_id1 = [c["object_id"] for c in wi_res1["object_diff"]["object_changes"] if c.get("object_type") == "WorkItem"][0]
                wi_id2 = [c["object_id"] for c in wi_res2["object_diff"]["object_changes"] if c.get("object_type") == "WorkItem"][0]
                svc.runtime.submit_action("r-ui-c1", "complete_work_item", {"item_id": wi_id1, "resolution_note": "SOP核查同意"}, disp_actor)
                svc.runtime.submit_action("r-ui-r2", "reject_work_item", {"item_id": wi_id2, "resolution_note": "泊位已占驳回"}, disp_actor)

                disp_opt_val = ledger.locator('[data-oo-objectview-actor="true"] option', has_text="调度员").first.get_attribute("value")
                assert disp_opt_val
                ledger.locator('[data-oo-objectview-actor="true"]').select_option(disp_opt_val)
                page.wait_for_timeout(500)
                ledger.locator('[data-oo-objectview-inbox-tab="true"]').click()
                page.wait_for_timeout(400)
                inbox_txt = ledger.inner_text()
                assert "SOP核查同意" in inbox_txt
                assert "泊位已占驳回" in inbox_txt
                assert ledger.locator('[data-oo-inbox-note="true"]').count() >= 2
                assert ledger.locator(".oo-badge-ok").count() >= 1
                assert ledger.locator(".oo-badge-err").count() >= 1

                # Ratchet #1: Case-insensitive zero SDK / adapter jargon in M1 & M0 UI
                combined_low = (bp_card.inner_text() + "\n" + ledger.inner_text()).lower()
                for tech_jargon in ("sqlitesession", "openai", "deepseek", "mcp_servers", "adapter_kind", "适配器"):
                    assert tech_jargon not in combined_low, f"Leaked technical jargon {tech_jargon!r} in pure ontology UI"
                assert page_errors == [], f"JS pageerrors: {page_errors}"
            finally:
                browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_session_history_collapses_intermediate_retry_and_query_objects_accepts_zh_label(tmp_path) -> None:
    from adapters.openai_actor_adapter import _normalize_session_items

    # Ratchet #7a: Intermediate assistant retry chatter collapsed to final assistant reply per turn
    normalized = _normalize_session_items(
        [
            {"role": "user", "content": "请查星港泊位情况"},
            {"role": "assistant", "content": "我先试探查询一下..."},
            {"role": "assistant", "content": "星港泊位目前仅 SB-201 空闲。"},
        ]
    )
    assert normalized == [
        {"role": "user", "content": "请查星港泊位情况"},
        {"role": "assistant", "content": "星港泊位目前仅 SB-201 空闲。"},
    ]

    # Ratchet #7b: query_objects resolves Chinese object label ('星港泊位') cleanly to StarBerth
    rt = _build_skyport_runtime()
    try:
        reg = ActorAdapterRegistry()
        adp = register_openai_actor_adapter(
            reg,
            model_override="mock-model",
            runner_override=lambda a, p, s=None: None,
            allow_in_pytest=True,
        )
        mdir = tmp_path / "models" / "skyport"
        dm = reg.mount_actor(
            spec=rt.spec,
            mdir=mdir,
            instance_id="main",
            role="dock_master",
            actor_id="agt-dm-zh",
            display_name="审批主管",
        )
        from adapters.openai_actor_adapter import _RoleRunState

        agent = adp._build_role_agent(
            mounted=dm,
            contract=describe_role_workbench(rt.spec, "dock_master", display=rt.spec.display),
            run_with_runtime=lambda fn: fn(rt),
            model="mock-model",
            run_state=_RoleRunState(),
        )
        assert "StarBerth" in agent.instructions and "星港泊位" in agent.instructions
        res = json.loads(asyncio.run(_invoke_tool(agent, "query_objects", {"object_type": "星港泊位"})))
        assert res["object_type"] == "StarBerth"
        assert res["count"] >= 2
    finally:
        rt.close()


def _http_get_json(url: str) -> tuple[int, dict[str, Any]]:
    import urllib.error
    import urllib.request

    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            return err.code, json.loads(raw)
        except Exception:
            return err.code, {"raw": raw}


def _http_post_json(url: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    import urllib.error
    import urllib.request

    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            return err.code, json.loads(raw)
        except Exception:
            return err.code, {"raw": raw}


def _setup_repair_studio_service(tmp_path: Path):
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.console_server import start_console_server

    svc = build_console_service(mode="builder", ontologies_root=tmp_path / "ontologies")
    handle = start_console_server(svc, host="127.0.0.1", port=0, enabled_surfaces=("builder", "app"))
    base_url = handle.base_url.rstrip("/")
    srv = BuilderMCPServer(svc, preview_base_url=base_url)

    def mcp(tool: str, args: dict[str, Any]) -> dict[str, Any]:
        return json.loads(srv.call_tool(tool, args, base_url=base_url)["content"][0]["text"])

    assert mcp(
        "builder_create_ontology",
        {"model_id": "repair_human_inbox", "title_zh": "报修测试台", "starter": "blank_with_workcard"},
    )["ok"]
    assert mcp(
        "builder_apply_batch",
        {
            "ops": [
                {"op": "add_role", "name": "cashier", "label_zh": "结算员", "kind": "internal"},
                {
                    "op": "add_role",
                    "name": "service_desk",
                    "label_zh": "维保受理窗口",
                    "kind": "internal",
                    "accepts_external": True,
                    "allowed_delegate_roles": ["cashier"],
                },
                {
                    "op": "add_role",
                    "name": "customer",
                    "label_zh": "客户",
                    "kind": "external",
                    "allowed_target_roles": ["service_desk"],
                },
                {
                    "op": "add_object_type",
                    "name": "RepairRequest",
                    "label_zh": "报修申请",
                    "primary_key": "request_id",
                    "fields": [
                        {"name": "customer_name", "label_zh": "客户名称", "field_type": "str"},
                        {"name": "fault_desc", "label_zh": "故障描述", "field_type": "str"},
                    ],
                    "initial_statuses": ["待受理"],
                    "transitions": {"待受理": ["已受理"], "已受理": []},
                },
                {
                    "op": "add_create_action",
                    "object_type": "RepairRequest",
                    "action_name": "submit_repair_request",
                    "label_zh": "客户提交报修",
                    "write_fields": ["customer_name", "fault_desc"],
                    "allowed_roles": ["service_desk"],
                    "allowed_external_roles": ["customer"],
                    "allow_external_origin": True,
                },
                {
                    "op": "add_transition_action",
                    "object_type": "RepairRequest",
                    "action_name": "accept_request",
                    "label_zh": "受理报修",
                    "from_statuses": ["待受理"],
                    "to_status": "已受理",
                    "allowed_roles": ["service_desk"],
                    "allow_external_origin": False,
                },
            ]
        },
    )["ok"]
    assert mcp(
        "builder_manage_actors",
        {
            "op": "add",
            "actors": [
                {"actor_id": "svc01", "display_name": "王受理", "role": "service_desk"},
                {"actor_id": "svc02", "display_name": "李受理", "role": "service_desk"},
                {"actor_id": "csh01", "display_name": "陈会计", "role": "cashier"},
            ],
        },
    )["ok"]
    assert mcp("builder_manage_instances", {"op": "clone", "source_instance_id": "main", "instance_id": "scratch", "kind": "scratch"})["ok"]
    assert mcp("builder_manage_instances", {"op": "switch", "instance_id": "scratch"})["ok"]
    assert mcp("builder_manage_instances", {"op": "reset_scratch", "instance_id": "scratch"})["ok"]
    return svc, handle, base_url, srv


def _submit_counter_request(base_url: str, *, customer_name: str, fault_desc: str, instance_id: str = "scratch") -> str:
    sc1, op_res = _http_post_json(
        f"{base_url}/api/builder/studio/negotiation/open",
        {"external_role": "customer", "counter_role": "service_desk"},
    )
    assert sc1 == 200 and op_res["ok"]
    sid = op_res["session"]["session_id"]
    sc2, ex_res = _http_post_json(
        f"{base_url}/api/builder/studio/negotiation/exchange",
        {
            "session_id": sid,
            "external_role": "customer",
            "target_action": "submit_repair_request",
            "proposed_params": {"customer_name": customer_name, "fault_desc": fault_desc},
            "utterance": f"报修：{customer_name}，{fault_desc}",
            "agent_mode": "deterministic_membrane",
            "instance_id": instance_id,
        },
    )
    assert sc2 == 200 and ex_res["ok"]
    prop = ex_res["session"]["active_proposal"]
    sc3, cf_res = _http_post_json(
        f"{base_url}/api/builder/studio/negotiation/confirm",
        {
            "session_id": sid,
            "proposal_id": prop["proposal_id"],
            "proposal_digest": prop["proposal_digest"],
            "instance_id": instance_id,
        },
    )
    assert sc3 == 200 and cf_res["result"]["materialized"] is True
    return str(cf_res["result"]["work_item_id"])


def test_studio_inbox_resolve_human_claim_complete_and_materialize_in_scratch(tmp_path) -> None:
    svc, handle, base_url, _srv = _setup_repair_studio_service(tmp_path)
    try:
        wi_id = _submit_counter_request(base_url, customer_name="谷词", fault_desc="洗衣机不工作", instance_id="scratch")

        # Exact reported state: Inbox has 1 OPEN WorkItem, RepairRequest table still 0
        sc_st1, st1 = _http_get_json(f"{base_url}/api/builder/studio/state?actor_id=svc01")
        assert sc_st1 == 200 and st1["ok"]
        assert st1["visible_counts_by_type"]["RepairRequest"] == 0
        assert len(st1["inbox_items"]) == 1
        item = st1["inbox_items"][0]
        assert item["item_id"] == wi_id
        assert item["can_claim"] is True
        assert item["can_complete"] is True
        assert item["can_reject"] is True
        assert item["requested_action_label"] == "客户提交报修"
        preview_map = {p["label"]: p["value"] for p in item["requested_params_preview"]}
        assert preview_map["客户名称"] == "谷词"
        assert preview_map["故障描述"] == "洗衣机不工作"

        # Step 1: Human claims item
        sc_clm, clm_res = _http_post_json(
            f"{base_url}/api/builder/studio/inbox/resolve",
            {"item_id": wi_id, "decision": "claim", "actor_id": "svc01", "instance_id": "scratch"},
        )
        assert sc_clm == 200 and clm_res["outcome"] == "CLAIMED"

        # Step 2: Human completes item -> materializes RR-0001 into scratch RepairRequest
        sc_cmp, cmp_res = _http_post_json(
            f"{base_url}/api/builder/studio/inbox/resolve",
            {"item_id": wi_id, "decision": "complete", "actor_id": "svc01", "instance_id": "scratch"},
        )
        assert sc_cmp == 200 and cmp_res["committed"] is True and cmp_res["outcome"] == "COMPLETED"
        assert any(c["object_type"] == "RepairRequest" and c["object_id"] == "RR-0001" for c in cmp_res["created"])

        # Verify RepairRequest is now visible in scratch Studio state
        sc_st2, st2 = _http_get_json(f"{base_url}/api/builder/studio/state?actor_id=svc01")
        assert sc_st2 == 200
        assert st2["visible_counts_by_type"]["RepairRequest"] == 1
        rr_row = st2["visible_records_by_type"]["RepairRequest"][0]
        assert rr_row["request_id"] == "RR-0001"
        assert rr_row["customer_name"] == "谷词"
        assert rr_row["status"] == "待受理"

        # Step 3: Downstream transition works cleanly on the newly materialized record
        sc_acc, acc_res = _http_post_json(
            f"{base_url}/api/builder/studio/roleplay",
            {
                "mode": "execute_action",
                "actor_id": "svc01",
                "action_name": "accept_request",
                "params": {"request_id": "RR-0001"},
                "instance_id": "scratch",
            },
        )
        assert sc_acc == 200 and acc_res["accepted"] is True
        sc_st3, st3 = _http_get_json(f"{base_url}/api/builder/studio/state?actor_id=svc01")
        assert sc_st3 == 200
        assert st3["visible_records_by_type"]["RepairRequest"][0]["status"] == "已受理"
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_studio_inbox_resolve_reject_and_guards(tmp_path) -> None:
    svc, handle, base_url, _srv = _setup_repair_studio_service(tmp_path)
    try:
        wi1 = _submit_counter_request(base_url, customer_name="张先生", fault_desc="异响", instance_id="scratch")
        # Guard 1: Wrong role (cashier) cannot resolve service_desk item
        sc_bad_role, _ = _http_post_json(
            f"{base_url}/api/builder/studio/inbox/resolve",
            {"item_id": wi1, "decision": "complete", "actor_id": "csh01", "instance_id": "scratch"},
        )
        assert sc_bad_role in (400, 403)

        # Guard 2: Claimed by svc01 -> peer svc02 cannot hijack or complete
        sc_clm, _ = _http_post_json(
            f"{base_url}/api/builder/studio/inbox/resolve",
            {"item_id": wi1, "decision": "claim", "actor_id": "svc01", "instance_id": "scratch"},
        )
        assert sc_clm == 200
        sc_hijack, hijack_body = _http_post_json(
            f"{base_url}/api/builder/studio/inbox/resolve",
            {"item_id": wi1, "decision": "complete", "actor_id": "svc02", "instance_id": "scratch"},
        )
        assert sc_hijack == 400 and hijack_body.get("error_code") == "WORK_ITEM_ALREADY_CLAIMED"

        # Guard 3: Reject creates 0 target objects and persists resolution_note
        sc_rej, rej_body = _http_post_json(
            f"{base_url}/api/builder/studio/inbox/resolve",
            {
                "item_id": wi1,
                "decision": "reject",
                "note": "资料不全，需补充型号",
                "actor_id": "svc01",
                "instance_id": "scratch",
            },
        )
        assert sc_rej == 200 and rej_body["outcome"] == "REJECTED"
        assert rej_body["created"] == []
        sc_st, st = _http_get_json(f"{base_url}/api/builder/studio/state?actor_id=svc01")
        assert st["visible_counts_by_type"]["RepairRequest"] == 0
        assert st["inbox_items"][0]["status"] == "REJECTED"
        assert st["inbox_items"][0]["resolution_note"] == "资料不全，需补充型号"

        # Guard 4: SoD self-approval on APPROVAL WorkItem forbidden
        svc_actor = Actor(actor_id="svc01", role="service_desk", clearance_tags={"*"})
        app_run = svc.runtime.submit_action(
            "run-sod-apr",
            "open_work_item",
            {
                "title": "自提自批越权单",
                "card_kind": "APPROVAL",
                "assignee_role": "service_desk",
                "requested_action": "submit_repair_request",
                "requested_params_json": json.dumps({"customer_name": "测试", "fault_desc": "测试"}),
            },
            svc_actor,
        )
        wi_apr = [
            c["object_id"]
            for c in app_run["object_diff"]["object_changes"]
            if c.get("object_type") == "WorkItem"
        ][0]
        sc_sod, sod_body = _http_post_json(
            f"{base_url}/api/builder/studio/inbox/resolve",
            {"item_id": wi_apr, "decision": "complete", "actor_id": "svc01", "instance_id": "scratch"},
        )
        assert sc_sod == 400 and sod_body.get("error_code") == "SOD_SELF_APPROVAL_FORBIDDEN"
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_dsh_client_inbox_renders_human_resolve_buttons_and_materializes_record(tmp_path) -> None:
    from playwright.sync_api import sync_playwright
    from scripts.judge_builder_ui_and_shell import _build_harness_html

    svc, handle, base_url, srv = _setup_repair_studio_service(tmp_path)
    try:
        wi_id = _submit_counter_request(base_url, customer_name="谷词", fault_desc="无法开机", instance_id="scratch")
        ledger_card = json.loads(
            srv.call_tool("builder_present_view", {"view_kind": "object_view", "instance_id": "scratch"}, base_url=base_url)["content"][0]["text"]
        )
        client_js = (_REPO_ROOT / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
        html_path = tmp_path / "human_inbox_harness.html"
        html_path.write_text(
            _build_harness_html(
                client_js,
                [
                    {
                        "label": "m0_ledger",
                        "toolName": "mcp__openontology-builder__builder_present_view",
                        "result": ledger_card,
                    }
                ],
            ),
            encoding="utf-8",
        )

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page_errors: list[str] = []
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.goto(html_path.as_uri(), wait_until="load")
                page.wait_for_timeout(600)

                ledger = page.locator('[data-oo-card-layer="m0-ledger"]').first
                svc_opt = ledger.locator('[data-oo-objectview-actor="true"] option', has_text="王受理").first.get_attribute("value")
                assert svc_opt
                ledger.locator('[data-oo-objectview-actor="true"]').select_option(svc_opt)
                page.wait_for_timeout(400)

                ledger.locator('[data-oo-objectview-inbox-tab="true"]').click()
                page.wait_for_timeout(300)
                complete_btn = ledger.locator(f'[data-oo-inbox-complete="{wi_id}"]').first
                complete_btn.wait_for(state="visible", timeout=5000)
                assert complete_btn.inner_text().strip() == "办理并落单"
                assert "客户名称：谷词" in ledger.inner_text()

                complete_btn.click()
                notice = ledger.locator('[data-oo-inbox-notice="true"]').first
                notice.wait_for(state="visible", timeout=5000)
                assert "RR-0001" in notice.inner_text()

                jump_btn = ledger.locator('[data-oo-inbox-jump-created="true"]').first
                jump_btn.wait_for(state="visible", timeout=5000)
                jump_btn.click()
                page.wait_for_timeout(500)

                biz_txt = ledger.inner_text()
                assert "RR-0001" in biz_txt
                assert "谷词" in biz_txt
                assert page_errors == [], f"JS pageerrors: {page_errors}"
            finally:
                browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_reception_counter_compact_intake_does_not_collapse_core_fields(tmp_path) -> None:
    """Ratchet Neon R1 P1#3: <= 8 non-downstream entry fields stay visible immediately on Reception Counter."""
    pw = pytest.importorskip("playwright.sync_api")
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.console_server import start_console_server
    from scripts.judge_builder_ui_and_shell import _build_harness_html

    svc = build_console_service(mode="builder", ontologies_root=tmp_path / "ontologies")
    handle = start_console_server(svc, host="127.0.0.1", port=0, enabled_surfaces=("builder", "app"))
    base_url = handle.base_url.rstrip("/")
    try:
        srv = BuilderMCPServer(svc, preview_base_url=base_url)
        assert json.loads(
            srv.call_tool("builder_create_ontology", {"model_id": "repair_intake_ui", "title_zh": "设备报修", "starter": "blank_with_workcard"}, base_url=base_url)["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_apply_batch",
                {
                    "ops": [
                        {"op": "add_role", "name": "service_desk", "label_zh": "客服专员", "kind": "internal", "accepts_external": True},
                        {"op": "add_role", "name": "customer", "label_zh": "客户", "kind": "external", "allowed_target_roles": ["service_desk"]},
                        {
                            "op": "add_object_type",
                            "name": "RepairTicket",
                            "label_zh": "报修单",
                            "primary_key": "ticket_id",
                            "fields": [
                                {"name": "customer_name", "label_zh": "客户姓名", "field_type": "str"},
                                {"name": "address", "label_zh": "上门地址", "field_type": "str"},
                                {"name": "model_no", "label_zh": "设备型号", "field_type": "str"},
                                {"name": "contact_phone", "label_zh": "联系电话", "field_type": "str", "default": ""},
                                {"name": "fault_desc", "label_zh": "故障描述", "field_type": "str", "default": ""},
                                {"name": "urgency", "label_zh": "紧急程度", "field_type": "str", "default": "普通"},
                            ],
                            "initial_statuses": ["待受理"],
                            "transitions": {"待受理": ["已受理"], "已受理": []},
                        },
                        {
                            "op": "add_create_action",
                            "object_type": "RepairTicket",
                            "action_name": "submit_ticket",
                            "label_zh": "提交报修申请",
                            "write_fields": ["customer_name", "address", "model_no", "contact_phone", "fault_desc", "urgency"],
                            "allowed_roles": ["service_desk"],
                            "allowed_external_roles": ["customer"],
                            "allow_external_origin": True,
                        },
                    ]
                },
                base_url=base_url,
            )["content"][0]["text"]
        )["ok"]
        counter_card = json.loads(
            srv.call_tool("builder_present_view", {"view_kind": "reception_counter", "external_role": "customer"}, base_url=base_url)["content"][0]["text"]
        )
        client_js = (_REPO_ROOT / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
        html_path = tmp_path / "compact_counter.html"
        html_path.write_text(
            _build_harness_html(
                client_js,
                [{"label": "counter", "toolName": "mcp__openontology-builder__builder_present_view", "result": counter_card}],
            ),
            encoding="utf-8",
        )
        with pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page.goto(html_path.as_uri(), wait_until="load")
                page.wait_for_timeout(500)
                counter = page.locator('[data-oo-reception-counter="true"]').first
                for pname in ("customer_name", "address", "model_no", "contact_phone", "fault_desc", "urgency"):
                    assert counter.locator(f'[data-oo-counter-param="{pname}"]').is_visible(), f"{pname} should be visible without expanding optional fields"
                assert counter.locator('[data-oo-toggle-reception-optional="true"]').count() == 0
            finally:
                browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_role_agent_excludes_counter_capabilities_and_atomically_materializes_execution_work_item(tmp_path) -> None:
    """Ratchet Neon R3 P0: role agent omits counter caps, localizes inbox statuses, and atomically executes EXECUTION WorkItems."""
    from open_ontology.spec import ObjectType, OntologySpec

    class RepairOrder(ObjectType):
        __primary_key__ = "order_id"
        __title__ = "customer_name"
        __owned__ = True
        order_id: str
        customer_name: str
        device_model: str
        status: str = "已受理"

    class CreateOrderParams(BaseModel):
        order_id: str
        customer_name: str
        device_model: str

    spec = OntologySpec()
    spec.object_type(RepairOrder)
    spec.role("customer", "客户", kind="external", allowed_target_roles=("service_desk",))
    spec.role(
        "service_desk",
        "客服受理",
        kind="internal",
        accepts_external=True,
        sop="核对客户与设备型号后直接办理并生成报修工单。",
    )

    @spec.edit_function("create_repair_order", CreateOrderParams, description="受理生成报修单", touched_object_types=("RepairOrder",))
    def _create_repair_order(ctx: Any, p: CreateOrderParams) -> None:
        ctx.create(
            RepairOrder(
                order_id=p.order_id,
                customer_name=p.customer_name,
                device_model=p.device_model,
            )
        )

    spec.declare_action(
        "create_repair_order",
        edit_function="create_repair_order",
        allowed_roles=("service_desk",),
        allowed_external_roles=("customer",),
        allow_external_origin=True,
        affects_source=False,
        description="受理生成报修单",
        touched_object_types=("RepairOrder",),
    )
    spec.update_display(
        {
            "objects": {"RepairOrder": "报修单"},
            "roles": {"customer": "客户", "service_desk": "客服受理"},
            "actions": {"create_repair_order": "受理生成报修单"},
        }
    )
    register_work_item_primitives(spec)

    rt = OntologyRuntime(spec, db_path=":memory:")
    try:
        cust = Actor(actor_id="cust-1", role="customer")
        staff = Actor(actor_id="staff-seed", role="service_desk", clearance_tags={"*"})
        rt.submit_action(
            "seed-wi-1",
            "open_work_item",
            {
                "item_id": "WI-EXEC-1",
                "title": "受理客户报修",
                "assignee_role": "service_desk",
                "card_kind": "EXECUTION",
                "target_object_type": "RepairOrder",
                "target_object_id": "RO-001",
                "requested_action": "create_repair_order",
                "requested_params_json": json.dumps(
                    {"order_id": "RO-001", "customer_name": "张三", "device_model": "X100"},
                    ensure_ascii=False,
                ),
            },
            cust,
        )
        rt.submit_action(
            "seed-wi-2",
            "open_work_item",
            {
                "item_id": "WI-EXEC-2",
                "title": "受理第二单报修",
                "assignee_role": "service_desk",
                "card_kind": "EXECUTION",
                "target_object_type": "RepairOrder",
                "target_object_id": "RO-002",
                "requested_action": "create_repair_order",
                "requested_params_json": json.dumps(
                    {"order_id": "RO-002", "customer_name": "李四", "device_model": "X200"},
                    ensure_ascii=False,
                ),
            },
            cust,
        )

        observed: list[dict[str, Any]] = []

        async def _fake_runner(agent: Any, prompt: str, **kwargs: Any) -> _FakeResult:
            for forbidden in ("list_requestable_actions", "search_public_catalog", "prepare_order_proposal"):
                assert forbidden not in agent.instructions
            assert "所写即所做铁律" in agent.instructions
            tool_names = {getattr(t, "name", "") for t in agent.tools}
            assert not (tool_names & {"list_requestable_actions", "search_public_catalog", "prepare_order_proposal"})

            inbox_res = json.loads(await _invoke_tool(agent, "list_inbox", {}))
            if "WI-EXEC-1" in prompt:
                statuses = {row["item_id"]: row["status"] for row in inbox_res["items"]}
                assert statuses.get("WI-EXEC-1") in {"待处理", "已认领"}
                res_json = json.loads(
                    await _invoke_tool(
                        agent,
                        "resolve_work_item",
                        {
                            "item_id": "WI-EXEC-1",
                            "decision": "complete",
                            "resolution_note": "客户信息与型号齐全，按规程办理并生成报修单。",
                        },
                    )
                )
                assert res_json["ok"] is True
                assert res_json["created_objects"] == [
                    {"object_type": "RepairOrder", "object_id": "RO-001", "status": "已受理"}
                ]
                observed.append(res_json)
            else:
                exec_res = json.loads(
                    await _invoke_tool(
                        agent,
                        "execute_ontology_action",
                        {
                            "action_name": "create_repair_order",
                            "params_json": json.dumps({"order_id": "RO-002", "customer_name": "李四", "device_model": "X200"}, ensure_ascii=False),
                        },
                    )
                )
                assert exec_res["ok"] is True
                res_json = json.loads(
                    await _invoke_tool(
                        agent,
                        "resolve_work_item",
                        {
                            "item_id": "WI-EXEC-2",
                            "decision": "complete",
                            "resolution_note": "已手动落单并办结。",
                        },
                    )
                )
                assert res_json["ok"] is True
                observed.append(res_json)
            return _FakeResult("已核对并办结。")

        reg = ActorAdapterRegistry()
        register_openai_actor_adapter(reg, model_override="mock-model", runner_override=_fake_runner, allow_in_pytest=True)
        mdir = tmp_path / "models" / "repair_atomic"
        mounted = reg.mount_actor(
            spec=spec,
            mdir=mdir,
            instance_id="main",
            role="service_desk",
            adapter_kind="openai_agents",
            display_name="王受理",
            autonomy_mode="AUTO",
            auto_inbox=True,
        )

        dispatch_res = asyncio.run(
            reg.dispatch_inbox_events(
                mdir=mdir,
                instance_id="main",
                run_with_runtime=lambda fn: fn(rt),
                seed_item_ids=["WI-EXEC-1", "WI-EXEC-2"],
            )
        )
        assert dispatch_res["processed_count"] == 2
        assert len(observed) == 2
        assert all(p.get("decision") == "complete" for p in dispatch_res["processed"])
        orders = {o.order_id: o for o in rt.query_objects(RepairOrder, staff)}
        assert set(orders.keys()) == {"RO-001", "RO-002"}

        wi_cls = spec.get_object_type("WorkItem")
        assert rt.get_object(wi_cls, "WI-EXEC-1", staff).status == "COMPLETED"
        assert rt.get_object(wi_cls, "WI-EXEC-2", staff).status == "COMPLETED"

        snap_rows = reg.serialize_for_snapshot(spec, mdir, "main")
        assert len(snap_rows) == 1
        assert snap_rows[0]["handled_count"] == 2
        assert snap_rows[0]["escalated_count"] == 0
    finally:
        rt.close()


def test_auto_escalated_item_excluded_from_handled_count_and_uses_clean_chinese_note(tmp_path) -> None:
    """Ratchet Neon R3 P1#1 & P1#2: stuck digital employee escalations must NOT inflate handled_count or leak raw tool errors."""
    rt = _build_skyport_runtime()
    try:
        visitor = Actor(actor_id="visitor-1", role="visitor")
        staff = Actor(actor_id="staff-seed", role="harbor_desk", clearance_tags={"*"})
        rt.submit_action(
            "seed-stuck-wi",
            "open_work_item",
            {
                "item_id": "WI-STUCK-1",
                "title": "待人工复核的异常请求",
                "assignee_role": "harbor_desk",
                "card_kind": "APPROVAL",
                "requested_action": "reserve_berth",
                "requested_params_json": json.dumps({"berth_id": "SB-201", "vessel_name": "晨曦号"}, ensure_ascii=False),
            },
            visitor,
        )

        async def _stuck_runner(agent: Any, prompt: str, **kwargs: Any) -> _FakeResult:
            return _FakeResult("Error: list_requestable_actions failed with TypeError in internal runner.")

        reg = ActorAdapterRegistry()
        register_openai_actor_adapter(reg, model_override="mock-model", runner_override=_stuck_runner, allow_in_pytest=True)
        mdir = tmp_path / "models" / "skyport_stuck"
        reg.mount_actor(
            spec=rt.spec,
            mdir=mdir,
            instance_id="main",
            role="harbor_desk",
            adapter_kind="openai_agents",
            display_name="小张",
            autonomy_mode="AUTO",
            auto_inbox=True,
        )

        dispatch_res = asyncio.run(
            reg.dispatch_inbox_events(
                mdir=mdir,
                instance_id="main",
                run_with_runtime=lambda fn: fn(rt),
                seed_item_ids=["WI-STUCK-1"],
            )
        )
        assert dispatch_res["processed_count"] == 1
        assert dispatch_res["processed"][0]["decision"] == "auto_escalated"

        wi_cls = rt.spec.get_object_type("WorkItem")
        wi_row = rt.get_object(wi_cls, "WI-STUCK-1", staff)
        assert wi_row.status == "ESCALATED"
        assert wi_row.resolution_note == "数字员工「小张」未能自动完成本次办理，已转交人工复核处理。"
        assert "list_requestable_actions" not in wi_row.resolution_note
        assert "TypeError" not in wi_row.resolution_note

        snap_rows = reg.serialize_for_snapshot(rt.spec, mdir, "main")
        assert len(snap_rows) == 1
        assert snap_rows[0]["handled_count"] == 0
        assert snap_rows[0]["escalated_count"] == 1
    finally:
        rt.close()


def test_actor_direct_chat_shows_optimistic_user_bubble_and_pending_indicator(tmp_path) -> None:
    """Ratchet Neon R4 P1: sending direct chat to digital employee must immediately show user bubble + pending indicator while in-flight."""
    from playwright.sync_api import sync_playwright
    from scripts.judge_builder_ui_and_shell import _build_harness_html

    svc, handle, base_url, srv = _setup_repair_studio_service(tmp_path)
    try:
        ledger_card = json.loads(
            srv.call_tool("builder_present_view", {"view_kind": "object_view", "instance_id": "scratch"}, base_url=base_url)["content"][0]["text"]
        )
        client_js = (_REPO_ROOT / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
        html_path = tmp_path / "direct_chat_optimistic.html"
        html_path.write_text(
            _build_harness_html(
                client_js,
                [
                    {
                        "label": "m0_ledger",
                        "toolName": "mcp__openontology-builder__builder_present_view",
                        "result": ledger_card,
                    }
                ],
            ),
            encoding="utf-8",
        )

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page_errors: list[str] = []
                page.on("pageerror", lambda err: page_errors.append(str(err)))

                held_routes: list[Any] = []

                def _hold_chat_route(route: Any) -> None:
                    held_routes.append(route)

                page.route("**/api/builder/studio/actors/chat", _hold_chat_route)
                page.goto(html_path.as_uri(), wait_until="load")
                page.wait_for_timeout(500)

                ledger = page.locator('[data-oo-card-layer="m0-ledger"]').first
                ledger.locator('[data-oo-objectview-actors-tab="true"]').click()
                ledger.locator('[data-oo-toggle-onboard="true"]').click()
                ledger.locator('[data-oo-onboard-role="true"]').select_option("service_desk")
                ledger.locator('[data-oo-onboard-name="true"]').fill("客服数字员工")
                ledger.locator('[data-oo-submit-onboard="true"]').click()
                ledger.locator('[data-oo-mounted-actor-row]').first.wait_for(state="visible", timeout=10000)
                aid = ledger.locator('[data-oo-mounted-actor-row]').first.get_attribute("data-oo-mounted-actor-row")
                assert aid

                ledger.locator(f'[data-oo-actor-chat-btn="{aid}"]').click()

                chat_input = ledger.locator('[data-oo-actor-chat-input="true"]')
                chat_input.fill("请帮我核查今日工单")
                ledger.locator('[data-oo-actor-chat-send="true"]').click()

                # While POST is still held in-flight, user bubble and pending indicator must already be visible!
                pending_loc = ledger.locator('[data-oo-actor-chat-pending="true"]')
                pending_loc.wait_for(state="visible", timeout=5000)
                assert len(held_routes) == 1
                msgs_loc = ledger.locator('[data-oo-actor-chat-messages="true"]')
                inflight_txt = msgs_loc.inner_text()
                assert "请帮我核查今日工单" in inflight_txt
                assert "可直接向该在岗数字员工" not in inflight_txt
                assert "处理中..." in ledger.locator('[data-oo-actor-chat-send="true"]').inner_text()

                # Now fulfill the backend response and verify clean final render
                held_routes[0].fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps(
                        {
                            "ok": True,
                            "reply": "核查完毕，当前一切正常。",
                            "history": [
                                {"role": "user", "content": "请帮我核查今日工单"},
                                {"role": "assistant", "content": "核查完毕，当前一切正常。"},
                            ],
                        },
                        ensure_ascii=False,
                    ),
                )
                pending_loc.wait_for(state="detached", timeout=5000)
                final_txt = msgs_loc.inner_text()
                assert "核查完毕，当前一切正常。" in final_txt
                assert "请帮我核查今日工单" in final_txt
                assert page_errors == [], f"JS pageerrors: {page_errors}"
            finally:
                browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_reception_counter_shows_masked_pii_intake_hides_financial_masked_and_uses_inbox_cards(tmp_path) -> None:
    """Ratchet DS R1 P1#2 & P2#2: customer create form keeps PII phone field, hides internal financial masked field, and inbox uses card layout."""
    from playwright.sync_api import sync_playwright
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.console_server import start_console_server
    from scripts.judge_builder_ui_and_shell import _build_harness_html

    svc = build_console_service(mode="builder", ontologies_root=tmp_path / "ontologies")
    handle = start_console_server(svc, host="127.0.0.1", port=0, enabled_surfaces=("builder", "app"))
    base_url = handle.base_url.rstrip("/")
    try:
        srv = BuilderMCPServer(svc, preview_base_url=base_url)
        assert json.loads(
            srv.call_tool("builder_create_ontology", {"model_id": "repair_pii_cards", "title_zh": "设备维保", "starter": "blank_with_workcard"}, base_url=base_url)["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_apply_batch",
                {
                    "ops": [
                        {"op": "add_role", "name": "supervisor", "label_zh": "主管", "kind": "internal"},
                        {"op": "add_role", "name": "service_desk", "label_zh": "服务顾问", "kind": "internal", "accepts_external": True, "allowed_delegate_roles": ["supervisor"]},
                        {"op": "add_role", "name": "customer", "label_zh": "客户", "kind": "external", "allowed_target_roles": ["service_desk"]},
                        {
                            "op": "add_object_type",
                            "name": "RepairTicket",
                            "label_zh": "维修工单",
                            "primary_key": "ticket_id",
                            "fields": [
                                {"name": "customer_name", "label_zh": "报修人", "field_type": "str"},
                                {"name": "device_address", "label_zh": "上门地址", "field_type": "str", "default": ""},
                            ],
                            "initial_statuses": ["待受理"],
                            "transitions": {"待受理": ["已受理"], "已受理": []},
                        },
                        {
                            "op": "add_field",
                            "object_type": "RepairTicket",
                            "field_name": "contact_phone",
                            "label_zh": "联系电话",
                            "field_type": "str",
                            "default": "",
                            "masked_allowed_roles": ["service_desk", "supervisor"],
                        },
                        {
                            "op": "add_field",
                            "object_type": "RepairTicket",
                            "field_name": "settlement_amount",
                            "label_zh": "结算金额",
                            "field_type": "int",
                            "default": 0,
                            "masked_allowed_roles": ["supervisor"],
                        },
                        {
                            "op": "add_create_action",
                            "object_type": "RepairTicket",
                            "action_name": "submit_repair",
                            "label_zh": "客户报修",
                            "write_fields": ["customer_name", "contact_phone", "device_address", "settlement_amount"],
                            "allowed_roles": ["service_desk"],
                            "allowed_external_roles": ["customer"],
                            "allow_external_origin": True,
                        },
                    ]
                },
                base_url=base_url,
            )["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_manage_actors",
                {"op": "add", "actors": [{"actor_id": "svc01", "display_name": "李静", "role": "service_desk", "clearance_tags": ["*"]}]},
                base_url=base_url,
            )["content"][0]["text"]
        )["ok"]
        cust = Actor(actor_id="cust-ext", role="customer")
        from open_ontology.inbox import RoleInbox
        RoleInbox.send_message(
            svc.runtime,
            cust,
            assignee_role="service_desk",
            title="【客户报修】王丽 · 杭州市西湖区文三路 88 号",
            message="报修人：王丽，联系电话：13957102266",
            requested_action="submit_repair",
            requested_params={"customer_name": "王丽", "contact_phone": "13957102266", "device_address": "杭州市西湖区文三路 88 号"},
        )
        counter_card = json.loads(
            srv.call_tool("builder_present_view", {"view_kind": "reception_counter", "external_role": "customer"}, base_url=base_url)["content"][0]["text"]
        )
        ledger_card = json.loads(
            srv.call_tool("builder_present_view", {"view_kind": "object_view"}, base_url=base_url)["content"][0]["text"]
        )
        client_js = (_REPO_ROOT / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
        html_path = tmp_path / "pii_and_inbox_cards.html"
        html_path.write_text(
            _build_harness_html(
                client_js,
                [
                    {"label": "counter", "toolName": "mcp__openontology-builder__builder_present_view", "result": counter_card},
                    {"label": "ledger", "toolName": "mcp__openontology-builder__builder_present_view", "result": ledger_card},
                ],
            ),
            encoding="utf-8",
        )
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page_errors: list[str] = []
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.goto(html_path.as_uri(), wait_until="load")
                page.wait_for_timeout(500)

                counter = page.locator('[data-oo-reception-counter="true"]').first
                assert counter.locator('[data-oo-counter-param="contact_phone"]').is_visible()
                assert counter.locator('[data-oo-counter-param="settlement_amount"]').count() == 0

                ledger = page.locator('[data-oo-card-layer="m0-ledger"]').first
                ledger.locator('[data-oo-objectview-inbox-tab="true"]').click()
                page.wait_for_timeout(300)
                assert ledger.locator('[data-oo-inbox-card]').count() >= 1
                assert ledger.locator('[data-oo-inbox-complete]').count() >= 1
                assert ledger.locator('table.oo-table').count() == 0
                assert page_errors == [], f"JS pageerrors: {page_errors}"
            finally:
                browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_mint_genesis_id_inherits_seed_prefix_and_work_item_title_avoids_midword_chop() -> None:
    """Ratchet DS R1 P2#3 & P2#4: auto-minted IDs inherit dominant seed prefix, and WorkItem titles avoid mid-word slicing."""
    from open_ontology.builder_workspace import _derive_genesis_prefix, _mint_genesis_id
    from open_ontology.counter_protocol import _format_work_item_title
    from open_ontology.spec import ObjectType, OntologySpec

    class Customer(ObjectType):
        __primary_key__ = "customer_id"
        customer_id: str
        name: str

    class RepairOrder(ObjectType):
        __primary_key__ = "order_id"
        order_id: str
        title: str

    class Ticket(ObjectType):
        __primary_key__ = "ticket_id"
        ticket_id: str
        note: str = ""

    spec = OntologySpec()
    spec.object_type(Customer)
    spec.object_type(RepairOrder)
    spec.object_type(Ticket)
    spec.update_display({"actions": {"submit_repair": "客户报修"}})

    rt = OntologyRuntime(spec, db_path=":memory:")
    try:
        sys_act = Actor(actor_id="seed", role="system", clearance_tags={"*"})
        for cid, nm in (("KH-1001", "刘先生"), ("KH-1002", "恒信物业"), ("KH-1003", "陈女士")):
            rt.put_object(Customer(customer_id=cid, name=nm), actor=sys_act)
        for oid in ("WX-2026-0001", "WX-2026-0002", "WX-2026-0003"):
            rt.put_object(RepairOrder(order_id=oid, title="历史工单"), actor=sys_act)

        class _MockCtx:
            def __init__(self, runtime: OntologyRuntime) -> None:
                self.loader = runtime

            def get(self, cls: Any, oid: str) -> Any:
                return None

        mctx = _MockCtx(rt)
        assert _mint_genesis_id(mctx, Customer, "Customer", _derive_genesis_prefix("Customer")) == "KH-1004"
        assert _mint_genesis_id(mctx, RepairOrder, "RepairOrder", _derive_genesis_prefix("RepairOrder")) == "WX-2026-0004"
        assert _mint_genesis_id(mctx, Ticket, "Ticket", _derive_genesis_prefix("Ticket")) == "TIC-0001"

        long_title = _format_work_item_title(
            spec,
            "submit_repair",
            {
                "customer_name": "张伟（阳光花园小区物业）",
                "address": "上海市浦东新区阳光花园 3 号楼 2 单元 501 室",
                "device": "格力商用多联机空调主机 GMV-H280",
                "desc": "压缩机异响导致制冷不足需要检修",
            },
            (),
        )
        assert long_title.startswith("【客户报修】")
        assert " · " in long_title
        assert "compressed" not in long_title
        assert long_title.count("…") >= 1
        assert "280" not in long_title  # truncated cleanly per-field instead of raw [:64] char chop
    finally:
        rt.close()


def test_counter_exchange_preserves_chinese_business_validation_error_without_modeling_jargon(tmp_path) -> None:
    """Ratchet DS R2 P1#1: customer counter errors preserve Chinese validation reasons and never mention 建模参数."""
    from open_ontology.builder_mcp import _business_hint_for

    hint_cn = _business_hint_for("INVALID_PARAMETER", "联系电话须为 11 位手机号，请核对后重新填写")
    assert hint_cn == "联系电话须为 11 位手机号，请核对后重新填写"
    assert "建模参数" not in hint_cn

    svc, handle, base_url, srv = _setup_repair_studio_service(tmp_path)
    try:
        from open_ontology.spec import InvariantError

        sc_open, open_body = _http_post_json(
            f"{base_url}/api/builder/studio/negotiation/open",
            {"external_role": "customer", "counter_role": "service_desk", "instance_id": "scratch"},
        )
        assert sc_open == 200 and open_body["ok"] is True
        sid = str(open_body["session"]["session_id"])

        def _fail_phone(*args: Any, **kwargs: Any) -> Any:
            raise InvariantError("联系电话须为 11 位手机号，请核对后重新填写", code="INVALID_PARAMETER")

        orig_dispatch = svc.actor_adapters.dispatch_counter_turn
        svc.actor_adapters.dispatch_counter_turn = _fail_phone  # type: ignore[method-assign]
        try:
            sc_ex, ex_body = _http_post_json(
                f"{base_url}/api/builder/studio/negotiation/exchange",
                {"session_id": sid, "utterance": "提交报修", "instance_id": "scratch"},
            )
            assert sc_ex == 400
            assert ex_body["business_hint"] == "联系电话须为 11 位手机号，请核对后重新填写"
            assert "建模参数" not in ex_body["business_hint"]
        finally:
            svc.actor_adapters.dispatch_counter_turn = orig_dispatch  # type: ignore[method-assign]

        # Generic non-Chinese validation error also never leaks "建模参数" on counter endpoints
        sc_bad, bad_body = _http_post_json(
            f"{base_url}/api/builder/studio/negotiation/exchange",
            {"utterance": "missing session", "instance_id": "scratch"},
        )
        assert sc_bad == 400
        assert "建模参数" not in str(bad_body.get("business_hint") or "")
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_staff_directory_deduplicates_mounted_digital_employees_and_live_syncs_split_pane(tmp_path) -> None:
    """Ratchet DS R2 P2#1 & P1#2: mounted digital employees appear once in staff directory and schema edits sync open views."""
    from playwright.sync_api import sync_playwright
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.console_server import start_console_server
    from scripts.judge_builder_ui_and_shell import _build_harness_html

    svc = build_console_service(mode="builder", ontologies_root=tmp_path / "ontologies")
    handle = start_console_server(svc, host="127.0.0.1", port=0, enabled_surfaces=("builder", "app"))
    base_url = handle.base_url.rstrip("/")
    try:
        srv = BuilderMCPServer(svc, preview_base_url=base_url)
        assert json.loads(
            srv.call_tool("builder_create_ontology", {"model_id": "dedup_sync", "title_zh": "设备维保", "starter": "blank_with_workcard"}, base_url=base_url)["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_apply_batch",
                {
                    "ops": [
                        {"op": "add_role", "name": "service_desk", "label_zh": "受理员", "kind": "internal", "accepts_external": True},
                        {"op": "add_role", "name": "customer", "label_zh": "客户", "kind": "external", "allowed_target_roles": ["service_desk"]},
                        {
                            "op": "add_object_type",
                            "name": "RepairTicket",
                            "label_zh": "维修工单",
                            "primary_key": "ticket_id",
                            "fields": [
                                {"name": "customer_name", "label_zh": "报修人", "field_type": "str"},
                                {"name": "report_channel", "label_zh": "报修渠道", "field_type": "str", "default": "手机报修"},
                            ],
                            "initial_statuses": ["待受理"],
                            "transitions": {"待受理": ["已受理"], "已受理": []},
                        },
                        {
                            "op": "add_create_action",
                            "object_type": "RepairTicket",
                            "action_name": "submit_repair",
                            "label_zh": "客户报修",
                            "write_fields": ["customer_name", "report_channel"],
                            "allowed_roles": ["service_desk"],
                            "allowed_external_roles": ["customer"],
                            "allow_external_origin": True,
                        },
                    ]
                },
                base_url=base_url,
            )["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_manage_actors",
                {"op": "add", "actors": [{"actor_id": "svc-human", "display_name": "王芳", "role": "service_desk", "clearance_tags": ["*"]}]},
                base_url=base_url,
            )["content"][0]["text"]
        )["ok"]

        ledger_card = json.loads(
            srv.call_tool("builder_present_view", {"view_kind": "object_view"}, base_url=base_url)["content"][0]["text"]
        )
        client_js = (_REPO_ROOT / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
        html_path = tmp_path / "dedup_staff_sync.html"
        html_path.write_text(
            _build_harness_html(
                client_js,
                [{"label": "ledger", "toolName": "mcp__openontology-builder__builder_present_view", "result": ledger_card}],
            ),
            encoding="utf-8",
        )

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page_errors: list[str] = []
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.goto(html_path.as_uri(), wait_until="load")
                page.wait_for_timeout(500)

                ledger = page.locator('[data-oo-card-layer="m0-ledger"]').first
                ledger.locator('[data-oo-objectview-actors-tab="true"]').click()
                ledger.locator('[data-oo-toggle-onboard="true"]').click()
                ledger.locator('[data-oo-onboard-role="true"]').select_option("service_desk")
                ledger.locator('[data-oo-onboard-name="true"]').fill("小捷")
                ledger.locator('[data-oo-submit-onboard="true"]').click()
                ledger.locator('[data-oo-mounted-actor-row]').first.wait_for(state="visible", timeout=10000)

                # Staff directory shows EXACTLY 1 mounted digital employee row + 1 human row (no duplicate 小捷 row!)
                assert ledger.locator('[data-oo-actors-table="true"] tbody tr').count() == 2
                actors_txt = ledger.inner_text()
                assert "1 名人类员工 · 1 名数字员工" in actors_txt
                assert actors_txt.count("小捷") >= 1 and ledger.locator('[data-oo-actors-table="true"] tbody tr', has_text="小捷").count() == 1

                # Remove field on server and fire oo:studio-state-changed -> open ledger updates cleanly
                assert json.loads(
                    srv.call_tool(
                        "builder_apply_batch",
                        {
                            "ops": [
                                {"op": "remove_field", "object_type": "RepairTicket", "field_name": "report_channel"},
                                {
                                    "op": "add_create_action",
                                    "object_type": "RepairTicket",
                                    "action_name": "submit_repair",
                                    "label_zh": "客户报修",
                                    "write_fields": ["customer_name"],
                                    "allowed_roles": ["service_desk"],
                                    "allowed_external_roles": ["customer"],
                                    "allow_external_origin": True,
                                    "replace": True,
                                },
                            ]
                        },
                        base_url=base_url,
                    )["content"][0]["text"]
                )["ok"]
                ledger.locator('[data-oo-objectview-data-tab="true"]').click()
                page.evaluate("window.dispatchEvent(new CustomEvent('oo:studio-state-changed'))")
                page.wait_for_timeout(500)
                assert "报修渠道" not in ledger.inner_text()
                assert page_errors == [], f"JS pageerrors: {page_errors}"
            finally:
                browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_role_contract_includes_param_hints_and_playwright_fk_dropdown_masked_caption_handoff_sop(tmp_path) -> None:
    """Ratchet Wave-1 fixes across all 5 industries:
    1) describe_role_workbench exposes exact parameter names + Chinese labels on action capabilities (e.g. deposit_amount).
    2) Reception Counter renders `<select>` for disclosed FK fields, `点击带入申请` populates FK field, and superseded failed errors clear on PROPOSED.
    3) `***MASKED***` renders purely as `🔒 仅授权可见` (zero `***MASKED***` leakage).
    4) OoInlineObjectViewCard drops stale role-specific caption on perspective switch & shows handoff banner for initiator roles.
    5) Role SOP editor has rows >= 6 and Roles table renders saved SOP preview.
    """
    from playwright.sync_api import sync_playwright
    from open_ontology.actor_adapters import describe_role_workbench
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.console_server import start_console_server
    from scripts.judge_builder_ui_and_shell import _build_harness_html

    svc = build_console_service(mode="builder", ontologies_root=tmp_path / "ontologies")
    handle = start_console_server(svc, host="127.0.0.1", port=0, enabled_surfaces=("builder", "app"))
    base_url = handle.base_url.rstrip("/")
    try:
        srv = BuilderMCPServer(svc, preview_base_url=base_url)
        assert json.loads(
            srv.call_tool("builder_create_ontology", {"model_id": "wave1_ui_ratchet", "title_zh": "门诊预约", "starter": "blank_with_workcard"}, base_url=base_url)["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_apply_batch",
                {
                    "ops": [
                        {"op": "add_role", "name": "nurse", "label_zh": "分诊护士", "kind": "internal", "accepts_external": True, "sop": "核查医生在岗后确认预约；手机号严禁外泄；第3条；第4条补充细则"},
                        {"op": "add_role", "name": "director", "label_zh": "门诊主任", "kind": "internal"},
                        {
                            "op": "add_role",
                            "name": "patient",
                            "label_zh": "患者",
                            "kind": "external",
                            "allowed_target_roles": ["nurse"],
                            "disclosure_view": "pub_doctors",
                        },
                        {
                            "op": "add_object_type",
                            "name": "Doctor",
                            "label_zh": "医生",
                            "primary_key": "doctor_id",
                            "fields": [{"name": "doctor_name", "label_zh": "姓名", "field_type": "str"}],
                            "initial_statuses": ["在岗", "休假"],
                            "transitions": {"在岗": ["休假"], "休假": ["在岗"]},
                        },
                        {
                            "op": "add_object_type",
                            "name": "Appt",
                            "label_zh": "预约单",
                            "primary_key": "appt_id",
                            "fields": [
                                {"name": "patient_name", "label_zh": "患者姓名", "field_type": "str"},
                                {"name": "phone", "label_zh": "联系手机", "field_type": "str"},
                                {"name": "visitor_count", "label_zh": "同行人数", "field_type": "int", "default": 1, "non_negative": True},
                                {"name": "deposit_amount", "label_zh": "预约押金", "field_type": "int", "default": 0},
                            ],
                            "initial_statuses": ["待分诊"],
                            "transitions": {"待分诊": ["已确认"], "已确认": []},
                        },
                        {"op": "add_link", "object_type": "Appt", "field_name": "doctor", "label_zh": "预约医生", "target_object_type": "Doctor"},
                        {"op": "set_field_masking", "object_type": "Appt", "field_name": "phone", "allowed_roles": ["nurse"]},
                        {
                            "op": "add_create_action",
                            "object_type": "Appt",
                            "action_name": "book_appt",
                            "label_zh": "提交预约",
                            "write_fields": ["doctor", "patient_name", "phone", "visitor_count"],
                            "allowed_roles": ["nurse", "director"],
                            "allowed_external_roles": ["patient"],
                            "allow_external_origin": True,
                        },
                        {
                            "op": "add_transition_action",
                            "object_type": "Appt",
                            "action_name": "confirm_appt",
                            "label_zh": "确认预约",
                            "from_statuses": ["待分诊"],
                            "to_status": "已确认",
                            "write_fields": ["deposit_amount"],
                            "allowed_roles": ["nurse"],
                            "allow_external_origin": False,
                        },
                        {
                            "op": "add_view",
                            "name": "pub_doctors",
                            "object_types": ["Doctor"],
                            "actions": ["book_appt"],
                            "include_reachable_objects": False,
                        },
                    ]
                },
                base_url=base_url,
            )["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_manage_actors",
                {
                    "op": "add",
                    "actors": [
                        {"actor_id": "act-nurse", "display_name": "王雅琴", "role": "nurse", "clearance_tags": ["*"]},
                        {"actor_id": "act-dir", "display_name": "张建国", "role": "director", "clearance_tags": ["*"]},
                    ],
                },
                base_url=base_url,
            )["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool("builder_seed_sample", {"object_type": "Doctor", "records": [{"doctor_id": "D001", "doctor_name": "李明远", "status": "在岗"}]}, base_url=base_url)["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool("builder_seed_sample", {"object_type": "Appt", "records": [{"appt_id": "A-001", "doctor": "D001", "patient_name": "刘思远", "phone": "13912345678", "status": "待分诊"}]}, base_url=base_url)["content"][0]["text"]
        )["ok"]

        # 1) Digital employee capability includes parameter hint (`deposit_amount(预约押金)`)
        contract = describe_role_workbench(svc.runtime.spec, "nurse", display=svc._merged_display(), model_title="门诊预约")
        confirm_cap = next(c for c in contract.capabilities if c.capability_id == "action:confirm_appt")
        assert "deposit_amount" in confirm_cap.description and "预约押金" in confirm_cap.description

        bp_card = json.loads(srv.call_tool("builder_present_view", {"view_kind": "roles"}, base_url=base_url)["content"][0]["text"])
        ledger_card = json.loads(srv.call_tool("builder_present_view", {"view_kind": "object_view", "object_type": "Appt", "actor_id": "act-nurse", "caption_zh": "分诊护士待办处理"}, base_url=base_url)["content"][0]["text"])
        counter_card = json.loads(srv.call_tool("builder_present_view", {"view_kind": "reception_counter"}, base_url=base_url)["content"][0]["text"])

        client_js = (_REPO_ROOT / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
        html_path = tmp_path / "wave1_ui_ratchet.html"
        html_path.write_text(
            _build_harness_html(
                client_js,
                [
                    {"label": "bp", "toolName": "mcp__openontology-builder__builder_present_view", "result": bp_card},
                    {"label": "ledger", "toolName": "mcp__openontology-builder__builder_present_view", "result": ledger_card},
                    {"label": "rc", "toolName": "mcp__openontology-builder__builder_present_view", "result": counter_card},
                ],
            ),
            encoding="utf-8",
        )

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1400, "height": 960})
                page_errors: list[str] = []
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.goto(html_path.as_uri(), wait_until="load")
                page.wait_for_timeout(800)

                # Roles SOP preview & rows >= 6 editor
                bp = page.locator('[data-oo-card-layer="m1-blueprint"]').first
                bp.locator('[data-oo-role-sop-preview="nurse"]').wait_for(state="visible", timeout=5000)
                bp.locator('[data-oo-edit-role-sop="nurse"]').click()
                sop_rows = bp.locator('[data-oo-role-sop-input="true"]').get_attribute("rows")
                assert int(sop_rows or "0") >= 6

                # Ledger perspective switch -> drops stale "分诊护士待办处理" title, hides ***MASKED***, shows handoff banner for director
                ov = page.locator('[data-oo-card-layer="m0-ledger"]').first
                ov.locator('[data-oo-objectview-actor="true"]').select_option("int:act-dir")
                page.wait_for_timeout(500)
                ov_title = ov.locator(".oo-card-title").first.inner_text()
                assert "分诊护士" not in ov_title, ov_title
                ov_txt = ov.inner_text()
                assert "***MASKED***" not in ov_txt
                assert "🔒 仅授权可见" in ov_txt
                assert "当前状态「待分诊」需由「分诊护士」办理" in ov_txt
                assert "当前记录暂无需进一步流转操作" not in ov_txt

                # Reception Counter: <select> rendered for disclosed Doctor, clicking card populates select, and clearing failed preflight turns on PROPOSED
                rc = page.locator('[data-oo-reception-counter="true"]').first
                doc_sel = rc.locator('select[data-oo-counter-param="doctor"]')
                doc_sel.wait_for(state="visible", timeout=10000)
                assert doc_sel.evaluate("el => Array.from(el.options).some(o => o.value === 'D001' && o.text.includes('李明远'))")
                rc.locator('[data-oo-disclosure-record-id="D001"]').click()
                assert doc_sel.input_value() == "D001"

                # Send invalid visitor_count=-1 first to generate a failed OPEN turn, then fix to 1 and succeed -> failed turn clears!
                rc.locator('[data-oo-counter-param="patient_name"]').fill("唐雅雯")
                rc.locator('[data-oo-counter-param="phone"]').fill("13800009999")
                rc.locator('[data-oo-counter-param="visitor_count"]').fill("-1")
                rc.locator('[data-oo-send-negotiation-turn="true"]').click()
                page.wait_for_timeout(400)
                assert "预演校验未通过" in rc.inner_text()

                rc.locator('[data-oo-counter-param="visitor_count"]').fill("1")
                rc.locator('[data-oo-send-negotiation-turn="true"]').click()
                rc.locator('[data-oo-counter-proposal="true"]').wait_for(state="visible", timeout=10000)
                assert "预演校验未通过" not in rc.inner_text()
                prop_txt = rc.locator('[data-oo-counter-proposal="true"]').inner_text()
                assert "预约医生：李明远" in prop_txt and "D001" not in prop_txt

                assert page_errors == [], f"JS pageerrors: {page_errors}"
            finally:
                browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_caller_aware_direct_chat_redaction_removed_field_inbox_pruning_and_chinese_invariant_labels(tmp_path) -> None:
    """Ratchet Wave-2 Round-3 fixes across clinic, procurement, and venue:
    1) dispatch_direct_message with unauthorized caller_actor (director chatting with nurse digital employee)
       warns the agent about hidden masked fields AND deterministically redacts plaintext secrets from reply & history;
       authorized caller (nurse) still sees plaintext.
    2) After remove_field('contact_phone'), existing WorkItem.requested_params_preview drops 'contact_phone' cleanly,
       and resolution_note redacts masked secrets from unauthorized viewers.
    3) _build_studio_snapshot invariants include Chinese display_label & Playwright renders Chinese name instead of raw snake_case.
    """
    from playwright.sync_api import sync_playwright
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.console_server import start_console_server
    from open_ontology.inbox import RoleInbox
    from scripts.judge_builder_ui_and_shell import _build_harness_html

    svc = build_console_service(mode="builder", ontologies_root=tmp_path / "ontologies")
    reg = svc.actor_adapters
    seen_instructions: list[tuple[str, str]] = []

    async def _mock_runner(agent, turn_input, session=None):
        seen_instructions.append((str(agent.instructions), str(turn_input)))
        return _FakeResult("核查陈嘉禾预约：联系手机 13957082316，当前状态已确认。")

    register_openai_actor_adapter(
        reg,
        model_override="mock-model",
        runner_override=_mock_runner,
        allow_in_pytest=True,
    )
    handle = start_console_server(svc, host="127.0.0.1", port=0, enabled_surfaces=("builder", "app"))
    base_url = handle.base_url.rstrip("/")
    try:
        srv = BuilderMCPServer(svc, preview_base_url=base_url)
        assert json.loads(
            srv.call_tool("builder_create_ontology", {"model_id": "w3_ratchet", "title_zh": "综合测试", "starter": "blank_with_workcard"}, base_url=base_url)["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_apply_batch",
                {
                    "ops": [
                        {"op": "add_role", "name": "nurse", "label_zh": "分诊护士", "kind": "internal", "accepts_external": True},
                        {"op": "add_role", "name": "director", "label_zh": "门诊主任", "kind": "internal"},
                        {"op": "add_role", "name": "patient", "label_zh": "患者", "kind": "external", "allowed_target_roles": ["nurse"]},
                        {
                            "op": "add_object_type",
                            "name": "Appt",
                            "label_zh": "预约单",
                            "primary_key": "appt_id",
                            "fields": [
                                {"name": "patient_name", "label_zh": "患者姓名", "field_type": "str"},
                                {"name": "phone", "label_zh": "联系手机", "field_type": "str"},
                                {"name": "contact_phone", "label_zh": "备用手机", "field_type": "str"},
                            ],
                            "initial_statuses": ["待分诊"],
                            "transitions": {"待分诊": ["已确认"], "已确认": []},
                        },
                        {"op": "set_field_masking", "object_type": "Appt", "field_name": "phone", "allowed_roles": ["nurse"]},
                        {
                            "op": "add_create_action",
                            "object_type": "Appt",
                            "action_name": "book_appt",
                            "label_zh": "提交预约",
                            "write_fields": ["patient_name", "phone", "contact_phone"],
                            "allowed_roles": ["nurse"],
                            "allowed_external_roles": ["patient"],
                            "allow_external_origin": True,
                        },
                    ]
                },
                base_url=base_url,
            )["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_custom_logic",
                {
                    "op": "write",
                    "code": (
                        "def register_custom_logic(ov):\n"
                        "    @ov.invariant(\n"
                        "        \"no_double_booking\",\n"
                        "        code=\"DOUBLE_BOOKING\",\n"
                        "        description=\"同一时段不允许重复预约。\",\n"
                        "    )\n"
                        "    def _check_no_double_booking(rt):\n"
                        "        return None\n"
                    ),
                },
                base_url=base_url,
            )["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_manage_actors",
                {
                    "op": "add",
                    "actors": [
                        {"actor_id": "act-nurse", "display_name": "王雅琴", "role": "nurse", "clearance_tags": ["*"]},
                        {"actor_id": "act-dir", "display_name": "赵宁", "role": "director", "clearance_tags": ["*"]},
                    ],
                },
                base_url=base_url,
            )["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool("builder_seed_sample", {"object_type": "Appt", "records": [{"appt_id": "A-01", "patient_name": "陈嘉禾", "phone": "13957082316", "contact_phone": "13800001111", "status": "待分诊"}]}, base_url=base_url)["content"][0]["text"]
        )["ok"]
        onboard_res = json.loads(
            srv.call_tool(
                "builder_manage_actors",
                {
                    "op": "mount",
                    "actor_id": "bot-nurse",
                    "display_name": "分诊小助手",
                    "role": "nurse",
                    "autonomy_mode": "AUTO",
                    "adapter_kind": "openai_agents",
                },
                base_url=base_url,
            )["content"][0]["text"]
        )
        assert onboard_res["ok"] is True

        # Seed a WorkItem with both `phone` and `contact_phone`, then remove `contact_phone`!
        ext_a = Actor(actor_id="ext-pat-1", role="patient", clearance_tags=set(), actor_kind="human")
        RoleInbox.send_message(
            svc.runtime,
            ext_a,
            assignee_role="nurse",
            title="陈嘉禾预约",
            message="请审核 13957082316",
            requested_action="book_appt",
            requested_params={"patient_name": "陈嘉禾", "phone": "13957082316", "contact_phone": "13800001111"},
        )
        assert json.loads(
            srv.call_tool(
                "builder_apply_batch",
                {
                    "ops": [
                        {
                            "op": "add_create_action",
                            "object_type": "Appt",
                            "action_name": "book_appt",
                            "label_zh": "提交预约",
                            "write_fields": ["patient_name", "phone"],
                            "allowed_roles": ["nurse"],
                            "allowed_external_roles": ["patient"],
                            "allow_external_origin": True,
                            "replace": True,
                        },
                        {"op": "remove_field", "object_type": "Appt", "field_name": "contact_phone"},
                    ]
                },
                base_url=base_url,
            )["content"][0]["text"]
        )["ok"]

        # 1) Direct chat as unauthorized `director` (`act-dir`) -> phone redacted from reply + history + warning in prompt
        chat_dir = asyncio.run(
            srv._studio_actors_chat_async(
                {"actor_id": "bot-nurse", "caller_actor_id": "act-dir", "message": "陈嘉禾手机号多少"}
            )
        )
        assert chat_dir["ok"] is True
        assert "13957082316" not in chat_dir["reply"]
        assert "（仅授权可见）" in chat_dir["reply"]
        assert "13957082316" not in json.dumps(chat_dir["history"], ensure_ascii=False)
        assert "联系手机" in seen_instructions[-1][0]

        # Authorized `nurse` (`act-nurse`) still gets plaintext!
        chat_nurse = asyncio.run(
            srv._studio_actors_chat_async(
                {"actor_id": "bot-nurse", "caller_actor_id": "act-nurse", "message": "陈嘉禾手机号多少"}
            )
        )
        assert "13957082316" in chat_nurse["reply"]

        # 2) Studio snapshot inbox_items prunes deleted `contact_phone` & invariants get Chinese `display_label`
        snap_dir = srv._build_studio_snapshot(Actor(actor_id="act-dir", role="director", clearance_tags={"*"}))
        inv = next(i for i in snap_dir["invariants"] if i["name"] == "no_double_booking")
        assert inv["display_label"] == "同一时段不允许重复预约"
        snap_nurse = srv._build_studio_snapshot(Actor(actor_id="act-nurse", role="nurse", clearance_tags={"*"}))
        wi_keys = [p["key"] for p in snap_nurse["inbox_items"][0]["requested_params_preview"]]
        assert "contact_phone" not in wi_keys

        # 3) Playwright check on Actions & Rules tab: renders Chinese `同一时段不允许重复预约` not `no_double_booking`
        bp_actions = json.loads(srv.call_tool("builder_present_view", {"view_kind": "actions"}, base_url=base_url)["content"][0]["text"])
        client_js = (_REPO_ROOT / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
        html_path = tmp_path / "w3_inv_label.html"
        html_path.write_text(
            _build_harness_html(client_js, [{"label": "bp", "toolName": "mcp__openontology-builder__builder_present_view", "result": bp_actions}]),
            encoding="utf-8",
        )
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page.goto(html_path.as_uri(), wait_until="load")
                page.wait_for_timeout(600)
                bp = page.locator('[data-oo-card-layer="m1-blueprint"]').first
                bp.locator("button", has_text="自动化与底线规则").click()
                page.wait_for_timeout(300)
                bp_txt = bp.inner_text()
                assert "同一时段不允许重复预约" in bp_txt
                assert "no_double_booking" not in bp_txt
            finally:
                browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_same_role_copilot_and_auto_workers_both_execute_in_order(tmp_path) -> None:
    """Ratchet venue P1: COPILOT and AUTO workers mounted on the same role run sequentially (COPILOT advice -> AUTO complete) and preserve both notes."""
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.inbox import RoleInbox

    svc = build_console_service(mode="builder", ontologies_root=tmp_path / "ontologies")
    try:
        call_order: list[str] = []
        wi_id_box = [""]

        async def _mock_runner(agent, prompt, session=None):
            tool_names = {getattr(t, "name", "") for t in agent.tools}
            item_id = wi_id_box[0]
            if "record_copilot_advice" in tool_names:
                call_order.append("copilot")
                await _invoke_tool(
                    agent,
                    "record_copilot_advice",
                    {
                        "item_id": item_id,
                        "recommendation": "建议同意",
                        "rationale": "容量与档期核查无冲突",
                    },
                )
                return _FakeResult("建议同意：容量与档期核查无冲突")
            call_order.append("auto")
            await _invoke_tool(
                agent,
                "execute_ontology_action",
                {"action_name": "create_dock_order", "params_json": json.dumps({"vessel": "海鸥号"})},
            )
            await _invoke_tool(
                agent,
                "resolve_work_item",
                {"item_id": item_id, "decision": "complete", "resolution_note": "已自动办理落单。"},
            )
            return _FakeResult("已自动办理落单。")

        register_openai_actor_adapter(
            svc.actor_adapters,
            model_override="mock-model",
            runner_override=_mock_runner,
            allow_in_pytest=True,
        )
        srv = BuilderMCPServer(svc)
        assert json.loads(
            srv.call_tool(
                "builder_create_ontology",
                {"model_id": "dual_worker", "title_zh": "双工人测试", "starter": "blank_with_workcard"},
            )["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_apply_batch",
                {
                    "ops": [
                        {"op": "add_role", "name": "desk", "label_zh": "接待专员", "kind": "internal", "accepts_external": True},
                        {"op": "add_role", "name": "guest", "label_zh": "外部客户", "kind": "external", "allowed_target_roles": ["desk"]},
                        {
                            "op": "add_object_type",
                            "name": "DockOrder",
                            "label_zh": "泊位预约",
                            "primary_key": "order_id",
                            "fields": [{"name": "vessel", "label_zh": "船名", "field_type": "str"}],
                            "initial_statuses": ["待审核"],
                            "transitions": {"待审核": []},
                        },
                        {
                            "op": "add_create_action",
                            "object_type": "DockOrder",
                            "action_name": "create_dock_order",
                            "label_zh": "提交预约",
                            "write_fields": ["vessel"],
                            "allowed_roles": ["desk"],
                            "allowed_external_roles": ["guest"],
                            "allow_external_origin": True,
                        },
                    ]
                },
            )["content"][0]["text"]
        )["ok"]
        # Deliberately mount AUTO before COPILOT to prove deterministic COPILOT -> AUTO ordering!
        assert json.loads(
            srv.call_tool(
                "builder_manage_actors",
                {"op": "mount", "actor_id": "bot-auto", "display_name": "自动专员", "role": "desk", "autonomy_mode": "AUTO"},
            )["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_manage_actors",
                {"op": "mount", "actor_id": "bot-copilot", "display_name": "复核专员", "role": "desk", "autonomy_mode": "COPILOT"},
            )["content"][0]["text"]
        )["ok"]

        wi = RoleInbox.send_message(
            svc.runtime,
            Actor(actor_id="ext-1", role="guest"),
            assignee_role="desk",
            title="海鸥号预约",
            message="船名：海鸥号",
            requested_action="create_dock_order",
            requested_params={"vessel": "海鸥号"},
        )
        wid = str(wi["item_id"])
        wi_id_box[0] = wid
        dispatch_res = asyncio.run(
            svc.actor_adapters.dispatch_inbox_events(
                mdir=srv._active_model_dir_unlocked(),
                instance_id="main",
                run_with_runtime=lambda fn: srv._run_with_active_or_instance_runtime("main", fn),
                seed_item_ids=[wid],
                allow_in_pytest=True,
            )
        )
        assert call_order == ["copilot", "auto"], dispatch_res
        snap = srv._build_studio_snapshot(Actor(actor_id="act-admin", role="admin", clearance_tags={"*"}))
        by_aid = {m["actor_id"]: m for m in snap["mounted_actors"]}
        assert by_aid["bot-copilot"]["handled_count"] == 1
        assert by_aid["bot-auto"]["handled_count"] == 1
        wi_snap = snap["inbox_items"][0]
        assert wi_snap["status"] == "COMPLETED"
        assert "容量与档期核查无冲突" in wi_snap["copilot_advice"]
        assert "已自动办理落单" in wi_snap["resolution_note"]
    finally:
        svc.close()
        svc.runtime.close()


def test_mount_actor_without_explicit_instance_syncs_main_and_scratch(tmp_path) -> None:
    """Ratchet venue P1: mounting an actor without explicit instance_id mirrors it onto existing main/scratch ledgers with matching actor_id."""
    from open_ontology.builder_mcp import BuilderMCPServer

    svc = build_console_service(mode="builder", ontologies_root=tmp_path / "ontologies")
    try:
        register_openai_actor_adapter(
            svc.actor_adapters,
            model_override="mock-model",
            allow_in_pytest=True,
        )
        srv = BuilderMCPServer(svc)
        assert json.loads(
            srv.call_tool(
                "builder_create_ontology",
                {"model_id": "sync_inst", "title_zh": "账本同步测试", "starter": "blank_with_workcard"},
            )["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_apply_op",
                {"op": "add_role", "name": "desk", "label_zh": "接待专员", "kind": "internal", "accepts_external": True},
            )["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_manage_instances",
                {"op": "clone", "source_instance_id": "main", "instance_id": "scratch", "kind": "scratch", "title_zh": "演练账本"},
            )["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool("builder_manage_instances", {"op": "switch", "instance_id": "main"})["content"][0]["text"]
        )["ok"]
        mnt = json.loads(
            srv.call_tool(
                "builder_manage_actors",
                {"op": "mount", "display_name": "客服助手", "role": "desk", "autonomy_mode": "AUTO"},
            )["content"][0]["text"]
        )
        assert mnt["ok"] is True
        aid_main = mnt["mounted"]["actor_id"]

        assert json.loads(
            srv.call_tool("builder_manage_instances", {"op": "switch", "instance_id": "scratch"})["content"][0]["text"]
        )["ok"]
        scratch_snap = srv._build_studio_snapshot(Actor(actor_id="act-admin", role="admin", clearance_tags={"*"}))
        scratch_aids = [m["actor_id"] for m in scratch_snap["mounted_actors"]]
        assert aid_main in scratch_aids
    finally:
        svc.close()
        svc.runtime.close()


def test_unmounted_digital_employee_retains_display_name_on_completed_work_item(tmp_path) -> None:
    """Ratchet inventory P1: unmounting a digital employee preserves its Chinese display_name on historical WorkItems."""
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.inbox import RoleInbox

    svc = build_console_service(mode="builder", ontologies_root=tmp_path / "ontologies")
    try:
        wi_id_box = [""]

        async def _auto_runner(agent, prompt, session=None):
            await _invoke_tool(
                agent,
                "resolve_work_item",
                {"item_id": wi_id_box[0], "decision": "complete", "resolution_note": "核对无误已自动落单"},
            )
            return _FakeResult("核对无误已自动落单")

        register_openai_actor_adapter(
            svc.actor_adapters,
            model_override="mock-model",
            runner_override=_auto_runner,
            allow_in_pytest=True,
        )
        srv = BuilderMCPServer(svc)
        assert json.loads(
            srv.call_tool(
                "builder_create_ontology",
                {"model_id": "unmount_hist", "title_zh": "历史办理人保留", "starter": "blank_with_workcard"},
            )["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_apply_batch",
                {
                    "ops": [
                        {"op": "add_role", "name": "warehouse_mgr", "label_zh": "总仓主管", "kind": "internal", "accepts_external": True},
                        {"op": "add_role", "name": "branch_staff", "label_zh": "门店店员", "kind": "external", "allowed_target_roles": ["warehouse_mgr"]},
                        {
                            "op": "add_object_type",
                            "name": "StockOrder",
                            "label_zh": "领用单",
                            "primary_key": "order_id",
                            "fields": [{"name": "item_name", "label_zh": "物料", "field_type": "str"}],
                            "initial_statuses": ["待出库"],
                            "transitions": {"待出库": []},
                        },
                        {
                            "op": "add_create_action",
                            "object_type": "StockOrder",
                            "action_name": "create_stock_order",
                            "label_zh": "提交领用单",
                            "write_fields": ["item_name"],
                            "allowed_roles": ["warehouse_mgr"],
                            "allowed_external_roles": ["branch_staff"],
                            "allow_external_origin": True,
                        },
                    ]
                },
            )["content"][0]["text"]
        )["ok"]
        mnt = json.loads(
            srv.call_tool(
                "builder_manage_actors",
                {
                    "op": "mount",
                    "actor_id": "agt-warehouse-mgr",
                    "display_name": "总仓受理小助手",
                    "role": "warehouse_mgr",
                    "autonomy_mode": "AUTO",
                },
            )["content"][0]["text"]
        )
        assert mnt["ok"] is True

        wi = RoleInbox.send_message(
            svc.runtime,
            Actor(actor_id="ext-1", role="branch_staff"),
            assignee_role="warehouse_mgr",
            title="申请领用打印纸",
            message="申领打印纸",
            requested_action="create_stock_order",
            requested_params={"item_name": "打印纸"},
        )
        wid = str(wi["item_id"])
        wi_id_box[0] = wid
        asyncio.run(
            svc.actor_adapters.dispatch_inbox_events(
                mdir=srv._active_model_dir_unlocked(),
                instance_id="main",
                run_with_runtime=lambda fn: srv._run_with_active_or_instance_runtime("main", fn),
                seed_item_ids=[wid],
                allow_in_pytest=True,
            )
        )
        # Unmount the digital employee and verify historical inbox label remains Chinese
        unm = json.loads(
            srv.call_tool(
                "builder_manage_actors",
                {"op": "unmount", "actor_id": "agt-warehouse-mgr"},
            )["content"][0]["text"]
        )
        assert unm["ok"] is True

        snap = srv._build_studio_snapshot(Actor(actor_id="act-admin", role="admin", clearance_tags={"*"}))
        assert len(snap["mounted_actors"]) == 0
        assert snap["inbox_items"][0]["resolved_by_actor_id"] == "agt-warehouse-mgr"
        assert snap["inbox_items"][0]["resolved_by_label"] == "总仓受理小助手"
    finally:
        svc.close()
        svc.runtime.close()


def test_title_field_prefers_name_over_job_rank_and_staff_actor_mirrors_domain_status(tmp_path) -> None:
    """Ratchet clinic P2 & repair P1: AddObjectTypeOp picks person name over job rank 'title', and demo_actors expose linked domain status."""
    from open_ontology.builder_mcp import BuilderMCPServer

    svc = build_console_service(mode="builder", ontologies_root=tmp_path / "ontologies")
    try:
        srv = BuilderMCPServer(svc)
        assert json.loads(
            srv.call_tool(
                "builder_create_ontology",
                {"model_id": "title_and_status", "title_zh": "标题与排班状态", "starter": "blank_with_workcard"},
            )["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_apply_batch",
                {
                    "ops": [
                        {"op": "add_role", "name": "specialist", "label_zh": "专科医师", "kind": "internal"},
                        {
                            "op": "add_object_type",
                            "name": "Specialist",
                            "label_zh": "专科医生",
                            "primary_key": "spec_id",
                            "fields": [
                                {"name": "title", "label_zh": "职称", "field_type": "str"},
                                {"name": "specialist_name", "label_zh": "医生姓名", "field_type": "str"},
                            ],
                            "initial_statuses": ["在诊", "停诊"],
                            "transitions": {"在诊": ["停诊"], "停诊": ["在诊"]},
                        },
                        {
                            "op": "add_object_type",
                            "name": "VisitRecord",
                            "label_zh": "接诊单",
                            "primary_key": "visit_id",
                            "fields": [{"name": "note", "label_zh": "备注", "field_type": "str", "default": ""}],
                            "initial_statuses": ["待诊"],
                            "transitions": {"待诊": []},
                        },
                        {
                            "op": "add_link",
                            "object_type": "VisitRecord",
                            "field_name": "specialist",
                            "label_zh": "主诊医生",
                            "target_object_type": "Specialist",
                            "is_security_tag": True,
                        },
                    ]
                },
            )["content"][0]["text"]
        )["ok"]
        tdef = svc.runtime.spec.get_object_type_def("Specialist")
        assert tdef.title_field == "specialist_name"

        assert json.loads(
            srv.call_tool(
                "builder_seed_sample",
                {
                    "object_type": "Specialist",
                    "records": [
                        {"spec_id": "SP-01", "title": "副主任医师", "specialist_name": "王海涛", "status": "停诊"},
                    ],
                },
            )["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_manage_actors",
                {
                    "op": "add",
                    "actors": [
                        {
                            "actor_id": "act-wang",
                            "display_name": "王海涛",
                            "role": "specialist",
                            "clearance_tags": ["specialist:SP-01"],
                        }
                    ],
                },
            )["content"][0]["text"]
        )["ok"]

        assert srv._resolve_friendly_title("Specialist", "SP-01") == "王海涛"
        snap = srv._build_studio_snapshot(Actor(actor_id="act-admin", role="admin", clearance_tags={"*"}))
        wang_entry = next(a for a in snap["demo_actors"] if a["actor_id"] == "act-wang")
        assert wang_entry.get("domain_status_label") == "停诊"
    finally:
        svc.close()
        svc.runtime.close()


def test_playwright_counter_dual_pane_chat_fills_form_and_field_help_button(tmp_path) -> None:
    """Verify dual-pane Reception Counter (left form + right chat), per-field `?` help without premature errors, and chat `update_form_draft` syncing back into left form."""
    pw = pytest.importorskip("playwright.sync_api")
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.console_server import start_console_server
    from scripts.judge_builder_ui_and_shell import _build_harness_html

    svc = build_console_service(mode="builder", ontologies_root=tmp_path / "ontologies")

    async def _dual_pane_runner(agent, prompt, session=None):
        if isinstance(prompt, list):
            user_text = str((prompt[-1] or {}).get("content") or "") if prompt else ""
        else:
            user_text = str(prompt or "")
        utter_line = user_text.splitlines()[0] if user_text else ""
        if "怎么填" in utter_line:
            return _FakeResult("请填写您的真实姓名或联系人称呼，并在左侧选择对应的服务套餐。")
        if "帮我选" in utter_line:
            upd = json.loads(
                await _invoke_tool(
                    agent,
                    "update_form_draft",
                    {
                        "action_name": "create_service_order",
                        "params_json": json.dumps({"item_id": "ITEM-01"}, ensure_ascii=False),
                    },
                )
            )
            assert upd["ok"] is True
            return _FakeResult("已帮您在左侧表单选好「标准养护套餐」，请再填写您的姓名后点击核验提交。")
        return _FakeResult("您好，请问想咨询哪项服务或哪一个填写字段？")

    register_openai_actor_adapter(
        svc.actor_adapters,
        model_override="mock-model",
        runner_override=_dual_pane_runner,
        allow_in_pytest=True,
    )
    handle = start_console_server(svc, host="127.0.0.1", port=0, enabled_surfaces=("builder", "app"))
    base_url = handle.base_url.rstrip("/")
    try:
        srv = BuilderMCPServer(svc, preview_base_url=base_url)
        assert json.loads(
            srv.call_tool(
                "builder_create_ontology",
                {"model_id": "dual_pane_counter", "title_zh": "服务预约中心", "starter": "blank_with_workcard"},
                base_url=base_url,
            )["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_apply_batch",
                {
                    "ops": [
                        {
                            "op": "add_role",
                            "name": "front_desk",
                            "label_zh": "前厅接待员",
                            "kind": "internal",
                            "accepts_external": True,
                        },
                        {
                            "op": "add_role",
                            "name": "guest",
                            "label_zh": "客户",
                            "kind": "external",
                            "allowed_target_roles": ["front_desk"],
                            "disclosure_view": "public_items",
                        },
                        {
                            "op": "add_object_type",
                            "name": "CatalogItem",
                            "label_zh": "服务套餐",
                            "primary_key": "item_id",
                            "fields": [
                                {"name": "item_name", "label_zh": "套餐名称", "field_type": "str"},
                                {"name": "spec_note", "label_zh": "服务说明", "field_type": "str", "default": ""},
                            ],
                            "initial_statuses": ["可预约", "已满额"],
                            "transitions": {"可预约": ["已满额"], "已满额": ["可预约"]},
                        },
                        {
                            "op": "add_object_type",
                            "name": "ServiceOrder",
                            "label_zh": "服务申请单",
                            "primary_key": "order_id",
                            "fields": [
                                {"name": "applicant_name", "label_zh": "申请人姓名", "field_type": "str"},
                            ],
                            "initial_statuses": ["待受理"],
                            "transitions": {"待受理": ["已完成"], "已完成": []},
                        },
                        {
                            "op": "add_link",
                            "object_type": "ServiceOrder",
                            "field_name": "item_id",
                            "label_zh": "服务套餐",
                            "target_object_type": "CatalogItem",
                        },
                        {
                            "op": "add_create_action",
                            "object_type": "ServiceOrder",
                            "action_name": "create_service_order",
                            "label_zh": "提交服务申请",
                            "write_fields": ["item_id", "applicant_name"],
                            "allowed_roles": ["front_desk"],
                            "allowed_external_roles": ["guest"],
                            "allow_external_origin": True,
                        },
                        {
                            "op": "add_view",
                            "name": "public_items",
                            "object_types": ["CatalogItem"],
                            "actions": ["create_service_order"],
                            "include_reachable_objects": False,
                        },
                    ]
                },
                base_url=base_url,
            )["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_manage_actors",
                {
                    "op": "add",
                    "actors": [
                        {"actor_id": "act-front", "display_name": "陈小芸", "role": "front_desk", "clearance_tags": ["*"]},
                    ],
                },
                base_url=base_url,
            )["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_seed_sample",
                {
                    "object_type": "CatalogItem",
                    "records": [
                        {"item_id": "ITEM-01", "item_name": "标准养护套餐", "spec_note": "基础检测与保养", "status": "可预约"},
                        {"item_id": "ITEM-02", "item_name": "深度巡检套餐", "spec_note": "全项诊断", "status": "可预约"},
                    ],
                },
                base_url=base_url,
            )["content"][0]["text"]
        )["ok"]

        counter_card = json.loads(
            srv.call_tool(
                "builder_present_view",
                {"view_kind": "reception_counter", "external_role": "guest"},
                base_url=base_url,
            )["content"][0]["text"]
        )
        client_js = (_REPO_ROOT / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
        html_path = tmp_path / "dual_pane_counter.html"
        html_path.write_text(
            _build_harness_html(
                client_js,
                [{"label": "counter", "toolName": "mcp__openontology-builder__builder_present_view", "result": counter_card}],
            ),
            encoding="utf-8",
        )
        page_errors: list[str] = []
        with pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 960})
                page.on("pageerror", lambda exc: page_errors.append(str(exc)))
                page.goto(html_path.as_uri(), wait_until="load")
                page.wait_for_timeout(600)

                counter = page.locator('[data-oo-reception-counter="true"]').first
                form_pane = counter.locator('[data-oo-counter-form-pane="true"]')
                chat_pane = counter.locator('[data-oo-counter-chat-pane="true"]')
                form_pane.wait_for(state="visible", timeout=8000)
                chat_pane.wait_for(state="visible", timeout=8000)

                form_box = form_pane.bounding_box()
                chat_box = chat_pane.bounding_box()
                assert form_box is not None and chat_box is not None
                assert form_box["x"] < chat_box["x"], f"Expected side-by-side panes, got form={form_box}, chat={chat_box}"
                assert form_box["x"] + form_box["width"] <= chat_box["x"] + 20

                # 1) Field `?` help asks chat without prematurely rejecting incomplete form
                counter.locator('[data-oo-field-help="applicant_name"]').click()
                turns_box = counter.locator('[data-oo-negotiation-turns="true"]')
                page.wait_for_function(
                    "() => { const el = document.querySelector('[data-oo-negotiation-turns=\"true\"]'); return el && el.innerText.includes('请填写您的真实姓名'); }",
                    timeout=10000,
                )
                assert "信息尚不完整" not in turns_box.inner_text()
                assert counter.locator('[data-oo-counter-proposal="true"]').count() == 0

                # 2) Chat consult + update_form_draft populates left form select and marks `已由聊天填入`
                counter.locator('[data-oo-reception-input="true"]').fill("帮我选标准养护套餐")
                counter.locator('[data-oo-send-negotiation-turn="true"]').click()
                page.wait_for_function(
                    "() => { const el = document.querySelector('[data-oo-negotiation-turns=\"true\"]'); return el && el.innerText.includes('已帮您在左侧表单选好'); }",
                    timeout=10000,
                )
                assert counter.locator('[data-oo-counter-param="item_id"]').input_value() == "ITEM-01"
                assert "已由聊天填入" in form_pane.inner_text()

                # 3) Complete remaining field on left form -> submit -> confirm -> materialized receipt
                counter.locator('[data-oo-counter-param="applicant_name"]').fill("林晓雯")
                counter.locator('[data-oo-submit-counter-form="true"]').click()
                counter.locator('[data-oo-counter-proposal="true"]').wait_for(state="visible", timeout=10000)
                counter.locator('[data-oo-confirm-proposal="true"]').click()
                counter.locator('[data-oo-materialized-receipt="true"]').wait_for(state="visible", timeout=10000)
                assert "对外接待岗" in counter.inner_text()
                assert page_errors == []
            finally:
                browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_playwright_strict_pydantic_forms_required_star_temporal_pickers_and_actor_ref_select(tmp_path) -> None:
    """Verify strict Pydantic-driven forms (zero regex fallback):
    1) Required fields show `.oo-req-star` (*); optional & auto-PK fields do NOT.
    2) Native date/datetime/time fields render native pickers on BOTH M0 form and Reception Counter; plain `str` with date/time keywords stays `<input type='text'>`.
    3) `actor_ref` field renders `<select data-oo-actor-ref-select='true'>` scoped by `actor_role`, submits canonical `actor_id`, renders Chinese `display_name` in M0 views, and is NOT exposed to external Reception Counter; plain `str` with assignee keywords stays `<input type='text'>`.
    """
    pw = pytest.importorskip("playwright.sync_api")
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.console_server import start_console_server
    from scripts.judge_builder_ui_and_shell import _build_harness_html

    svc = build_console_service(mode="builder", ontologies_root=tmp_path / "ontologies")
    handle = start_console_server(svc, host="127.0.0.1", port=0, enabled_surfaces=("builder", "app"))
    base_url = handle.base_url.rstrip("/")
    try:
        srv = BuilderMCPServer(svc, preview_base_url=base_url)
        assert json.loads(
            srv.call_tool(
                "builder_create_ontology",
                {"model_id": "strict_pydantic_ui", "title_zh": "设备维保中心", "starter": "blank_with_workcard"},
                base_url=base_url,
            )["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_apply_batch",
                {
                    "ops": [
                        {"op": "add_role", "name": "desk", "label_zh": "前厅接待员", "kind": "internal", "accepts_external": True},
                        {"op": "add_role", "name": "technician", "label_zh": "维修工程师", "kind": "internal"},
                        {
                            "op": "add_role",
                            "name": "customer",
                            "label_zh": "客户",
                            "kind": "external",
                            "allowed_target_roles": ["desk"],
                        },
                        {
                            "op": "add_object_type",
                            "name": "Ticket",
                            "label_zh": "维保工单",
                            "primary_key": "ticket_id",
                            "fields": [
                                {"name": "customer_name", "label_zh": "客户姓名", "field_type": "str"},
                                {"name": "service_date", "label_zh": "期望维保日期", "field_type": "date"},
                                {"name": "scheduled_at", "label_zh": "预约上门时间", "field_type": "datetime", "default": None},
                                {"name": "arrival_time", "label_zh": "期望到场时刻", "field_type": "time", "default": None},
                                {"name": "time_label", "label_zh": "预约时间口头标签", "field_type": "str", "default": ""},
                                {"name": "handler_label", "label_zh": "负责人口头标签", "field_type": "str", "default": ""},
                                {"name": "assigned_tech", "label_zh": "指派工程师", "field_type": "actor_ref", "actor_role": "technician", "default": None},
                                {"name": "optional_memo", "label_zh": "补充说明", "field_type": "str", "default": ""},
                            ],
                            "initial_statuses": ["待受理"],
                            "transitions": {"待受理": ["已派工"], "已派工": []},
                        },
                        {
                            "op": "add_create_action",
                            "object_type": "Ticket",
                            "action_name": "create_ticket",
                            "label_zh": "提交维保申请",
                            "write_fields": ["customer_name", "service_date", "scheduled_at", "arrival_time", "time_label", "handler_label", "optional_memo"],
                            "allowed_roles": ["desk"],
                            "allowed_external_roles": ["customer"],
                            "allow_external_origin": True,
                        },
                        {
                            "op": "add_transition_action",
                            "object_type": "Ticket",
                            "action_name": "assign_ticket",
                            "label_zh": "受理并指派工程师",
                            "from_statuses": ["待受理"],
                            "to_status": "已派工",
                            "write_fields": ["assigned_tech", "service_date"],
                            "allowed_roles": ["desk"],
                            "allow_external_origin": False,
                        },
                    ]
                },
                base_url=base_url,
            )["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_manage_actors",
                {
                    "op": "add",
                    "actors": [
                        {"actor_id": "act-desk-1", "display_name": "王接待", "role": "desk", "clearance_tags": ["*"]},
                        {"actor_id": "act-tech-1", "display_name": "张工", "role": "technician", "clearance_tags": ["*"]},
                    ],
                },
                base_url=base_url,
            )["content"][0]["text"]
        )["ok"]
        assert json.loads(
            srv.call_tool(
                "builder_seed_sample",
                {
                    "object_type": "Ticket",
                    "records": [
                        {
                            "ticket_id": "TK-101",
                            "customer_name": "李明",
                            "service_date": "2026-12-05",
                            "scheduled_at": "2026-12-05T10:30:00",
                            "arrival_time": "10:30:00",
                            "time_label": "上午方便",
                            "handler_label": "",
                            "assigned_tech": None,
                            "optional_memo": "",
                            "status": "待受理",
                        }
                    ],
                },
                base_url=base_url,
            )["content"][0]["text"]
        )["ok"]

        ledger_card = json.loads(
            srv.call_tool(
                "builder_present_view",
                {"view_kind": "object_view", "object_type": "Ticket", "actor_id": "act-desk-1"},
                base_url=base_url,
            )["content"][0]["text"]
        )
        counter_card = json.loads(
            srv.call_tool(
                "builder_present_view",
                {"view_kind": "reception_counter", "external_role": "customer"},
                base_url=base_url,
            )["content"][0]["text"]
        )
        client_js = (_REPO_ROOT / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
        html_path = tmp_path / "pydantic_forms.html"
        html_path.write_text(
            _build_harness_html(
                client_js,
                [
                    {"label": "ledger", "toolName": "mcp__openontology-builder__builder_present_view", "result": ledger_card},
                    {"label": "counter", "toolName": "mcp__openontology-builder__builder_present_view", "result": counter_card},
                ],
            ),
            encoding="utf-8",
        )
        page_errors: list[str] = []
        with pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 960})
                page.on("pageerror", lambda exc: page_errors.append(str(exc)))
                page.goto(html_path.as_uri(), wait_until="load")
                page.wait_for_timeout(700)

                # --- Part A: Reception Counter (strict Pydantic temporal pickers + stars + zero-trust ActorRef isolation) ---
                counter = page.locator('[data-oo-reception-counter="true"]').first
                counter.locator('[data-oo-counter-form-pane="true"]').wait_for(state="visible", timeout=8000)
                assert counter.locator('[data-oo-counter-param="service_date"]').get_attribute("type") == "date"
                assert counter.locator('[data-oo-counter-param="scheduled_at"]').get_attribute("type") == "datetime-local"
                assert counter.locator('[data-oo-counter-param="arrival_time"]').get_attribute("type") == "time"
                # Zero regex fallback: plain str fields stay `type="text"`, NOT date/time pickers or actor selects
                assert counter.locator('[data-oo-counter-param="time_label"]').get_attribute("type") == "text"
                assert counter.locator('[data-oo-counter-param="handler_label"]').get_attribute("type") == "text"
                assert counter.locator('[data-oo-counter-param="assigned_tech"]').count() == 0
                assert "act-tech-1" not in counter.inner_text()
                # Required star count matches required intake fields (`customer_name` + `service_date`)
                assert counter.locator('[data-oo-counter-form-pane="true"] .oo-req-star').count() == 2

                # --- Part B: Internal Ledger M0 Form ---
                ledger = page.locator('[data-oo-card-layer="m0-ledger"]').first
                ledger.locator("button", has_text="⚡ 执行动作").click()
                page.wait_for_timeout(300)

                # Inspect create action first (stars + native temporal pickers + zero regex on plain str)
                ledger.locator('button[data-oo-action-choice="create_ticket"]').click()
                page.wait_for_timeout(200)
                assert ledger.locator('.oo-field-box', has_text="客户姓名").locator(".oo-req-star").count() == 1
                assert ledger.locator('.oo-field-box', has_text="期望维保日期").locator(".oo-req-star").count() == 1
                assert ledger.locator('.oo-field-box', has_text="补充说明").locator(".oo-req-star").count() == 0
                assert ledger.locator('.oo-field-box', has_text="留空自动签发").locator(".oo-req-star").count() == 0
                assert ledger.locator('[data-oo-param-input="service_date"]').get_attribute("type") == "date"
                assert ledger.locator('[data-oo-param-input="scheduled_at"]').get_attribute("type") == "datetime-local"
                assert ledger.locator('[data-oo-param-input="arrival_time"]').get_attribute("type") == "time"
                assert ledger.locator('[data-oo-param-input="time_label"]').get_attribute("type") == "text"
                assert ledger.locator('[data-oo-param-input="handler_label"]').get_attribute("type") == "text"

                # Switch to transition action `assign_ticket` (`assigned_tech: ActorRef['technician']`)
                ledger.locator('button[data-oo-action-choice="assign_ticket"]').click()
                page.wait_for_timeout(200)
                tech_sel = ledger.locator('select[data-oo-param-input="assigned_tech"][data-oo-actor-ref-select="true"]')
                tech_sel.wait_for(state="visible", timeout=5000)
                opt_values = tech_sel.locator("option").evaluate_all("(els) => els.map((e) => e.value)")
                assert "act-tech-1" in opt_values
                assert "act-desk-1" not in opt_values  # strictly filtered to actor_role='technician'!
                assert "act-admin" not in opt_values

                # Submit `assign_ticket` via UI -> receipt + ledger render Chinese display name ("张工") instead of raw `act-tech-1`
                tech_sel.select_option("act-tech-1")
                ledger.locator('[data-oo-param-input="service_date"]').fill("2026-12-06")
                ledger.locator('[data-oo-submit-action="commit"]').click()
                ledger.locator('[data-oo-receipt="action"]').first.wait_for(state="visible", timeout=10000)
                receipt_txt = ledger.locator('[data-oo-receipt="action"]').first.inner_text()
                assert "张工" in receipt_txt
                assert "act-tech-1" not in receipt_txt
                ledger.locator("button", has_text="📋 业务数据").click()
                page.wait_for_timeout(300)
                data_txt = ledger.inner_text()
                assert "张工" in data_txt
                assert "act-tech-1" not in data_txt
                assert "2026-12-05 10:30" in data_txt
                assert "2026-12-05T10:30:00" not in data_txt
                # Verify no duplicate X（X） option rendered in ActorRef select
                ledger.locator("button", has_text="⚡ 执行动作").click()
                page.wait_for_timeout(200)
                ledger.locator('button[data-oo-action-choice="assign_ticket"]').click()
                page.wait_for_timeout(200)
                opt_texts = ledger.locator('select[data-oo-param-input="assigned_tech"] option').all_inner_texts()
                assert all("张工（张工）" not in t and "act-tech-1" not in t for t in opt_texts), opt_texts
                assert page_errors == []
            finally:
                browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()







def test_escalated_work_item_allows_same_role_human_takeover_and_masks_sibling_freetext(tmp_path) -> None:
    """Ratchet Round-6 clinic P0/P1:
    1) Escalated (ESCALATED) WorkItem claimed by digital employee allows same-role human takeover (can_complete/can_reject=True), while non-escalated CLAIMED items still block peer hijacking.
    2) Same-record masked secrets hidden from an actor are deterministically scrubbed from sibling free-text fields on read.
    3) Onboarding prose clearance_tags like ['门诊分诊台（全部预约业务）'] normalize to ['*'].
    """
    svc, handle, base_url, srv = _setup_repair_studio_service(tmp_path)
    try:
        mcp = lambda t, a: json.loads(srv.call_tool(t, a, base_url=base_url)["content"][0]["text"])
        assert mcp(
            "builder_apply_batch",
            {
                "ops": [
                    {
                        "op": "add_object_type",
                        "name": "RepairRequest",
                        "label_zh": "报修申请",
                        "primary_key": "request_id",
                        "fields": [
                            {"name": "customer_name", "label_zh": "客户名称", "field_type": "str"},
                            {"name": "phone", "label_zh": "联系手机", "field_type": "str", "default": ""},
                            {"name": "fault_desc", "label_zh": "故障描述", "field_type": "str", "default": ""},
                        ],
                        "initial_statuses": ["待受理"],
                        "transitions": {"待受理": ["已受理"], "已受理": []},
                        "replace": True,
                    },
                    {"op": "set_field_masking", "object_type": "RepairRequest", "field_name": "phone", "allowed_roles": ["service_desk"]},
                ]
            },
        )["ok"]

        # 1) Prose clearance_tags normalizes to ["*"] on digital-employee mount
        sc_m, body_m = _http_post_json(
            f"{base_url}/api/builder/studio/actors",
            {
                "op": "mount",
                "role": "service_desk",
                "display_name": "小维助手",
                "adapter_kind": "openai_agents",
                "autonomy_mode": "AUTO",
                "clearance_tags": ["门诊分诊台（全部预约业务）"],
            },
        )
        assert sc_m == 200 and body_m["ok"] is True
        bot_id = body_m["mounted"]["actor_id"]
        assert body_m["mounted"]["clearance_tags"] == ["*"]

        # 2) Submit item -> bot claims & escalates -> human colleague svc01 sees can_complete/can_reject=True and completes it!
        wi_esc = _submit_counter_request(base_url, customer_name="陈慧敏", fault_desc="联系电话13901234567请求处理", instance_id="scratch")
        bot_actor = Actor(actor_id=bot_id, role="service_desk", clearance_tags={"*"}, display_name="小维助手", actor_kind="agent")
        svc.runtime.submit_action("clm-bot", "claim_work_item", {"item_id": wi_esc}, bot_actor)

        # While still CLAIMED (not ESCALATED), svc01 must NOT be allowed to hijack it
        sc_st_clm, st_clm = _http_get_json(f"{base_url}/api/builder/studio/state?actor_id=svc01")
        assert sc_st_clm == 200
        row_clm = next(it for it in st_clm["inbox_items"] if it["item_id"] == wi_esc)
        assert row_clm["can_complete"] is False and row_clm["can_reject"] is False

        # Bot escalates -> status == ESCALATED -> human peer svc01 MUST have can_complete=True, can_reject=True and resolve it cleanly!
        svc.runtime.submit_action("esc-bot", "escalate_work_item", {"item_id": wi_esc, "resolution_note": "转人工核实"}, bot_actor)
        sc_st_esc, st_esc = _http_get_json(f"{base_url}/api/builder/studio/state?actor_id=svc01")
        assert sc_st_esc == 200
        row_esc = next(it for it in st_esc["inbox_items"] if it["item_id"] == wi_esc)
        assert row_esc["status"] == "ESCALATED"
        assert row_esc["can_complete"] is True and row_esc["can_reject"] is True

        sc_cmp, cmp_body = _http_post_json(
            f"{base_url}/api/builder/studio/inbox/resolve",
            {"item_id": wi_esc, "decision": "complete", "actor_id": "svc01", "instance_id": "scratch"},
        )
        assert sc_cmp == 200 and cmp_body["committed"] is True, cmp_body
        assert len(cmp_body["created"]) == 1

        # 3) Same-record free-text secret scrubbing for unauthorized role (`cashier`)
        assert mcp(
            "builder_seed_sample",
            {
                "object_type": "RepairRequest",
                "instance_id": "scratch",
                "records": [
                    {
                        "request_id": "RR-9001",
                        "customer_name": "周敏",
                        "phone": "13901234567",
                        "fault_desc": "已联系患者本人，手机13901234567接通并确认上门时间。",
                        "status": "待受理",
                    }
                ],
            },
        )["ok"]
        sc_cash, st_cash = _http_get_json(f"{base_url}/api/builder/studio/state?actor_id=csh01")
        assert sc_cash == 200
        rr_cash = next(r for r in st_cash["visible_records_by_type"]["RepairRequest"] if r["request_id"] == "RR-9001")
        assert rr_cash["phone"] == "***MASKED***"
        assert "13901234567" not in rr_cash["fault_desc"]
        assert "***MASKED***" in rr_cash["fault_desc"]

        sc_desk, st_desk = _http_get_json(f"{base_url}/api/builder/studio/state?actor_id=svc01")
        assert sc_desk == 200
        rr_desk = next(r for r in st_desk["visible_records_by_type"]["RepairRequest"] if r["request_id"] == "RR-9001")
        assert rr_desk["phone"] == "13901234567"
        assert "13901234567" in rr_desk["fault_desc"]
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_playwright_reception_counter_chat_fills_masked_pii_fields_and_matches_intake_parity(tmp_path) -> None:
    """Ratchet DOM-level UI-Agent parity & right-chat -> left-form sync on read-masked customer PII (`姓名`, `电话`)."""
    pw = pytest.importorskip("playwright.sync_api")
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.console_server import start_console_server
    from open_ontology.counter_protocol import resolve_external_intake_param_names
    from scripts.judge_builder_ui_and_shell import _build_harness_html

    svc = build_console_service(mode="builder", ontologies_root=tmp_path / "ontologies")
    handle = start_console_server(svc, host="127.0.0.1", port=0, enabled_surfaces=("builder", "app"))
    base_url = handle.base_url.rstrip("/")
    try:
        srv = BuilderMCPServer(svc, preview_base_url=base_url)
        mcp = lambda t, a: json.loads(srv.call_tool(t, a, base_url=base_url)["content"][0]["text"])
        assert mcp("builder_create_ontology", {"model_id": "repair_pii_sync", "title_zh": "设备报修", "starter": "blank_with_workcard"})["ok"]
        assert mcp(
            "builder_apply_batch",
            {
                "ops": [
                    {"op": "add_role", "name": "supervisor", "label_zh": "主管", "kind": "internal"},
                    {"op": "add_role", "name": "service_desk", "label_zh": "对外接待岗", "kind": "internal", "accepts_external": True, "allowed_delegate_roles": ["supervisor"]},
                    {"op": "add_role", "name": "customer", "label_zh": "客户", "kind": "external", "allowed_target_roles": ["service_desk"]},
                    {
                        "op": "add_object_type",
                        "name": "RepairTicket",
                        "label_zh": "报修单",
                        "primary_key": "ticket_id",
                        "fields": [
                            {"name": "customer_name", "label_zh": "姓名", "field_type": "str"},
                            {"name": "contact_phone", "label_zh": "电话", "field_type": "str"},
                            {"name": "fault_desc", "label_zh": "故障描述", "field_type": "str"},
                            {"name": "settlement_amount", "label_zh": "结算金额", "field_type": "int", "default": 0},
                        ],
                        "initial_statuses": ["待受理"],
                        "transitions": {"待受理": ["已受理"], "已受理": []},
                    },
                    {"op": "set_field_masking", "object_type": "RepairTicket", "field_name": "customer_name", "allowed_roles": ["service_desk", "supervisor"]},
                    {"op": "set_field_masking", "object_type": "RepairTicket", "field_name": "contact_phone", "allowed_roles": ["service_desk", "supervisor"]},
                    {"op": "set_field_masking", "object_type": "RepairTicket", "field_name": "settlement_amount", "allowed_roles": ["supervisor"]},
                    {
                        "op": "add_create_action",
                        "object_type": "RepairTicket",
                        "action_name": "submit_repair",
                        "label_zh": "提交报修",
                        "write_fields": ["customer_name", "contact_phone", "fault_desc", "settlement_amount"],
                        "allowed_roles": ["service_desk"],
                        "allowed_external_roles": ["customer"],
                        "allow_external_origin": True,
                    },
                ]
            },
        )["ok"]
        counter_card = mcp("builder_present_view", {"view_kind": "reception_counter", "external_role": "customer"})
        expected_intake = set(
            resolve_external_intake_param_names(
                svc.runtime.spec, svc.runtime.spec.get_action("submit_repair"), "customer"
            )
        )
        assert expected_intake == {"customer_name", "contact_phone", "fault_desc"}

        client_js = (_REPO_ROOT / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
        html_path = tmp_path / "pii_sync_parity.html"
        html_path.write_text(
            _build_harness_html(
                client_js,
                [{"label": "counter", "toolName": "mcp__openontology-builder__builder_present_view", "result": counter_card}],
            ),
            encoding="utf-8",
        )
        page_errors: list[str] = []
        with pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page.on("pageerror", lambda e: page_errors.append(str(e)))
                page.goto(html_path.as_uri(), wait_until="load")
                counter = page.locator('[data-oo-reception-counter="true"]').first
                counter.locator('[data-oo-counter-form-pane="true"]').wait_for(state="visible", timeout=8000)

                dom_params = set(
                    counter.locator('[data-oo-counter-param]').evaluate_all(
                        "(els) => els.map((e) => e.getAttribute('data-oo-counter-param')).filter(Boolean)"
                    )
                )
                assert dom_params == expected_intake

                # Intercept /exchange when invoked via right-side chat input & assert server draft updates left PII inputs
                seen_req: list[dict[str, Any]] = []
                def _on_exchange(route):
                    req_body = json.loads(route.request.post_data or "{}")
                    seen_req.append(req_body)
                    draft_params = {
                        "customer_name": "谷词",
                        "contact_phone": "18674048895",
                        "fault_desc": "小米手机无法启动",
                    }
                    route.fulfill(
                        status=200,
                        content_type="application/json",
                        body=json.dumps(
                            {
                                "ok": True,
                                "session": {
                                    "session_id": req_body["session_id"],
                                    "phase": "OPEN",
                                    "draft_target_action": "submit_repair",
                                    "draft_params": draft_params,
                                    "draft_referenced_records": [],
                                    "turns": [
                                        {
                                            "turn_index": 1,
                                            "session_id": req_body["session_id"],
                                            "phase": "OPEN",
                                            "utterance": req_body.get("utterance", ""),
                                            "counter_reply": "已为您填入，请核对：\n\n| 项目 | 内容 |\n|---|---|\n| 患者姓名 | 谷词 |\n| 联系电话 | 18674048895 |",
                                            "missing_fields": ["customer_name"],
                                            "updated_fields": ["customer_name", "contact_phone", "fault_desc"],
                                        }
                                    ],
                                },
                                "turn": {
                                    "turn_index": 1,
                                    "session_id": req_body["session_id"],
                                    "phase": "OPEN",
                                    "utterance": req_body.get("utterance", ""),
                                    "counter_reply": "已为您填入，请核对：\n\n| 项目 | 内容 |\n|---|---|\n| 患者姓名 | 谷词 |\n| 联系电话 | 18674048895 |",
                                    "missing_fields": ["customer_name"],
                                    "updated_fields": ["customer_name", "contact_phone", "fault_desc"],
                                },
                            },
                            ensure_ascii=False,
                        ),
                    )
                page.route("**/api/builder/studio/negotiation/exchange", _on_exchange)
                counter.locator('[data-oo-reception-input="true"]').fill("我叫谷词，电话18674048895，小米手机无法启动")
                counter.locator('[data-oo-send-negotiation-turn="true"]').click()
                page.wait_for_function(
                    "() => document.querySelector('[data-oo-counter-param=\"contact_phone\"]')?.value === '18674048895'",
                    timeout=6000,
                )
                assert counter.locator('[data-oo-counter-param="customer_name"]').input_value() == "谷词"
                assert counter.locator('[data-oo-counter-param="contact_phone"]').input_value() == "18674048895"
                assert "（待补充）" not in counter.locator('[data-oo-counter-form-pane="true"]').inner_text()
                first_td_ws = counter.locator("table.oo-table tbody tr td").first.evaluate(
                    "(el) => window.getComputedStyle(el).whiteSpace"
                )
                assert first_td_ws == "nowrap"
                assert page_errors == []
            finally:
                browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_column_masking_and_redact_text_scrub_normalized_floats_and_phones() -> None:
    from open_ontology.actor_adapters import redact_text_for_caller
    from open_ontology.aspects import MASKED_STRING, ColumnMaskingAspect

    class ServiceOrder(ObjectType):
        __primary_key__ = "order_id"
        __title__ = "device_name"
        __masked_fields__ = {
            "settlement_amount": ("supervisor",),
            "actual_cost": ("supervisor",),
            "backup_phone": ("supervisor",),
        }
        order_id: str
        device_name: str
        report_date: str = "2024-10-09"
        settlement_amount: float = 0.0
        actual_cost: float = 0.0
        backup_phone: str = ""
        acceptance_note: str = ""
        status: str = "已完成"

    spec = OntologySpec()
    spec.object_type(ServiceOrder)
    rt = OntologyRuntime(spec, db_path=":memory:")
    try:
        sup = Actor(actor_id="sup-1", role="supervisor", clearance_tags={"*"})
        cs = Actor(actor_id="cs-1", role="customer_service", clearance_tags={"*"})
        row = ServiceOrder(
            order_id="WX-2024004",
            device_name="工业冷水机",
            report_date="2024-10-09",
            settlement_amount=1860.0,
            actual_cost=720.0,
            backup_phone="137-2222-8899",
            acceptance_note="验收合格（2024-10-09，工单WX-2024004）：实收 1860 元，成本 720 元，备用手机 13722228899。",
        )
        rt.put_object(row, actor=sup)

        masked_row = ColumnMaskingAspect.apply_masking(row, cs, spec=rt.spec)
        assert masked_row.settlement_amount == 0.0
        assert masked_row.actual_cost == 0.0
        assert masked_row.backup_phone == MASKED_STRING
        assert "1860" not in masked_row.acceptance_note
        assert "720" not in masked_row.acceptance_note
        assert "13722228899" not in masked_row.acceptance_note
        assert "2024-10-09" in masked_row.acceptance_note
        assert "WX-2024004" in masked_row.acceptance_note

        sup_row = ColumnMaskingAspect.apply_masking(row, sup, spec=rt.spec)
        assert sup_row.settlement_amount == 1860.0
        assert "1860" in sup_row.acceptance_note

        redacted = redact_text_for_caller(
            rt,
            cs,
            "工单 WX-2024004 实收 1860 元，成本 720.00 元，备用联系 13722228899，日期 2024-10-09。",
        )
        assert "1860" not in redacted and "720" not in redacted and "13722228899" not in redacted
        assert "WX-2024004" in redacted and "2024-10-09" in redacted
    finally:
        rt.close()


def test_playwright_clearance_tags_zh_and_note_title_exclusion(tmp_path) -> None:
    """Ratchet: RLS clearance tags render deduplicated Chinese labels (no raw preferred_doctor:D002),
    and catalog card titles exclude long free-text note fields even when masked fields exist."""
    pw = pytest.importorskip("playwright.sync_api")
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.console_server import start_console_server
    from scripts.judge_builder_ui_and_shell import _build_harness_html

    svc = build_console_service(mode="builder", ontologies_root=tmp_path / "ontologies")
    handle = start_console_server(svc, host="127.0.0.1", port=0, enabled_surfaces=("builder", "app"))
    base_url = handle.base_url.rstrip("/")
    try:
        srv = BuilderMCPServer(svc, preview_base_url=base_url)
        mcp = lambda t, a: json.loads(srv.call_tool(t, a, base_url=base_url)["content"][0]["text"])
        assert mcp("builder_create_ontology", {"model_id": "clinic_tags", "title_zh": "门诊", "starter": "blank_with_workcard"})["ok"]
        assert mcp(
            "builder_apply_batch",
            {
                "ops": [
                    {"op": "add_role", "name": "doctor", "label_zh": "接诊医生", "kind": "internal"},
                    {"op": "add_role", "name": "billing", "label_zh": "收费岗", "kind": "internal"},
                    {
                        "op": "add_object_type",
                        "name": "Doctor",
                        "label_zh": "医生",
                        "primary_key": "doctor_id",
                        "fields": [{"name": "doctor_name", "label_zh": "医生姓名", "field_type": "str"}],
                        "initial_statuses": ["在岗"],
                        "transitions": {"在岗": []},
                    },
                    {
                        "op": "add_object_type",
                        "name": "Appt",
                        "label_zh": "门诊预约",
                        "primary_key": "appt_id",
                        "fields": [
                            {"name": "triage_note", "label_zh": "分诊核查备注", "field_type": "str"},
                            {"name": "symptom", "label_zh": "初诊症状说明", "field_type": "str"},
                        ],
                        "initial_statuses": ["待分诊"],
                        "transitions": {"待分诊": []},
                    },
                    {"op": "add_link", "object_type": "Appt", "field_name": "doctor_id", "label_zh": "预约医生", "target_object_type": "Doctor", "is_security_tag": True},
                    {"op": "set_field_masking", "object_type": "Appt", "field_name": "symptom", "allowed_roles": ["doctor"]},
                ]
            },
        )["ok"]
        assert mcp(
            "builder_seed_sample",
            {
                "object_type": "Doctor",
                "records": [{"doctor_id": "D002", "doctor_name": "李静"}],
            },
        )["ok"]
        assert mcp(
            "builder_seed_sample",
            {
                "object_type": "Appt",
                "records": [
                    {
                        "appt_id": "AP-01",
                        "doctor_id": "D002",
                        "triage_note": "长段分诊核查备注不应成标题",
                        "symptom": "右下牙疼",
                    }
                ],
            },
        )["ok"]
        assert mcp(
            "builder_manage_actors",
            {
                "op": "add",
                "actors": [
                    {
                        "actor_id": "act-doc-lijing",
                        "display_name": "李静",
                        "role": "doctor",
                        "clearance_tags": ["doctor_id:D002", "preferred_doctor:D002"],
                    },
                    {"actor_id": "act-bill", "display_name": "何丽", "role": "billing", "clearance_tags": ["*"]},
                ],
            },
        )["ok"]
        ov_card = mcp("builder_present_view", {"view_kind": "object_view", "object_type": "Appt"})
        client_js = (_REPO_ROOT / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
        html_path = tmp_path / "tags_ui.html"
        html_path.write_text(
            _build_harness_html(
                client_js,
                [{"label": "ledger", "toolName": "mcp__openontology-builder__builder_present_view", "result": ov_card}],
            ),
            encoding="utf-8",
        )

        with pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 960})
            page_errors: list[str] = []
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            try:
                page.goto(html_path.as_uri(), wait_until="load")
                ov = page.locator('[data-oo-card-layer="m0-ledger"]').first
                ov.wait_for(state="visible", timeout=10000)
                act_sel = ov.locator('[data-oo-objectview-actor="true"]')
                doc_opt_txt = act_sel.locator('option[value="int:act-doc-lijing"]').inner_text()
                assert "preferred_doctor" not in doc_opt_txt
                assert "D002" not in doc_opt_txt
                assert "预约医生：李静" in doc_opt_txt
                # Select card in Appt list -> card title is PK AP-01, NOT long triage_note
                cat_btn = ov.locator('[data-oo-catalog-item="AP-01"]')
                cat_btn.wait_for(state="visible", timeout=5000)
                first_title_span = cat_btn.locator("span").first.inner_text()
                assert first_title_span == "AP-01"
                assert page_errors == []
            finally:
                browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_simtest_inline_card_renders_fail_verdict_and_isolated_ledger_badges(tmp_path) -> None:
    """Ratchet: OoInlineSimtestCard must honor 'verdict' (e.g. FAIL) when 'overall_verdict' is absent,
    skip intermediate running job cards, and show full-mode & isolated sim ledger badges."""
    pw = pytest.importorskip("playwright.sync_api")
    from scripts.judge_builder_ui_and_shell import _build_harness_html

    client_js = (_REPO_ROOT / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
    running_payload = {
        "ok": True,
        "job_op": "start",
        "job_id": "simjob_run1",
        "status": "running",
        "mode": "full",
        "sim_instance_id": "sim_run1",
    }
    completed_payload = {
        "ok": True,
        "job_op": "status",
        "job_id": "simjob_done1",
        "status": "completed",
        "mode": "full",
        "verdict": "FAIL",
        "sim_instance_id": "sim_deadbeef",
        "elapsed_seconds": 12.5,
        "coverage_warning": "【覆盖不足告警】本次仿真总覆盖率仅 45%（未达 60% 充分门槛）",
        "db_execution_stats": {
            "committed_domain_actions": 4,
            "created_records": 3,
            "state_transitions": 2,
        },
        "coverage": {
            "covered_count": 30,
            "total_count": 40,
            "coverage_pct": 75,
            "dimensions": [
                {
                    "dimension_id": "fsm",
                    "title_zh": "1. 业务状态流转",
                    "covered_count": 10,
                    "total_count": 12,
                    "coverage_pct": 83,
                }
            ],
        },
        "scenario_results": [
            {
                "scenario_id": "cold_e2e",
                "title_zh": "全链路冷启动测试",
                "overall_verdict": "FAIL",
                "judge_score": 40,
                "rationale_zh": "依据 authority_ground_truth 检查，sales_counter 返回 WINDOW_SCOPE_REJECTED（PASS）；超限单据未正确拦停",
                "failed_hard_checks": [],
                "db_execution_stats": {"committed_domain_actions": 4, "created_records": 3, "state_transitions": 2},
            }
        ],
        "counterexamples": [
            {
                "scenario_id": "cold_e2e",
                "title_zh": "全链路冷启动测试",
                "verdict": "FAIL",
                "rationale_zh": "超限单据未正确拦停",
            }
        ],
    }
    html_path = tmp_path / "simtest_card_ui.html"
    html_path.write_text(
        _build_harness_html(
            client_js,
            [
                {
                    "label": "sim-start",
                    "toolName": "mcp__openontology-builder__builder_simtest_run",
                    "result": running_payload,
                },
                {
                    "label": "sim-done",
                    "toolName": "mcp__openontology-builder__builder_simtest_run",
                    "result": completed_payload,
                },
            ],
        ),
        encoding="utf-8",
    )

    with pw.sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 840})
        page_errors: list[str] = []
        page.on("pageerror", lambda exc: page_errors.append(str(exc)))
        try:
            page.goto(html_path.as_uri(), wait_until="load")
            cards = page.locator("[data-oo-simtest-card]")
            cards.first.wait_for(state="visible", timeout=10000)
            assert cards.count() == 1
            fail_card = page.locator('[data-oo-simtest-card="FAIL"]')
            fail_card.wait_for(state="visible", timeout=5000)
            card_text = fail_card.inner_text()
            assert "综合结论：未通过" in card_text
            assert "综合结论：FAIL" not in card_text
            assert fail_card.locator(".oo-badge-err").count() >= 1
            assert fail_card.locator('[data-oo-simtest-mode="full"]').inner_text() == "全量模式"
            assert fail_card.locator('[data-oo-simtest-ledger="sim_deadbeef"]').inner_text() == "独立仿真演练账套"
            assert "sim_deadbeef" not in card_text
            assert "真实落库：4 笔动作 · 新建 3 条 · 状态推进 2 次" in card_text
            assert "45%" in fail_card.locator('[data-oo-simtest-warning="true"]').inner_text()
            assert "全链路冷启动测试" in fail_card.locator('[data-oo-simtest-scenarios="true"]').inner_text()
            for leaked_tok in ("authority_ground_truth", "WINDOW_SCOPE_REJECTED", "sales_counter"):
                assert leaked_tok not in card_text, leaked_tok
            assert "超限单据未正确拦停" in fail_card.locator('[data-oo-simtest-counterexamples="true"]').inner_text()
            assert "耗时 12.5s" in card_text
            assert page_errors == []
        finally:
            browser.close()


def test_builder_command_dock_and_slash_commands_in_playwright(tmp_path) -> None:
    """Ratchet: DSH Builder plugin exposes visible quick command dock above composer and registers
    non-colliding native `/` slash commands, reflecting live-meta model & running simtest status."""
    pw = pytest.importorskip("playwright.sync_api")
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.console_server import start_console_server
    from scripts.judge_builder_ui_and_shell import _react_script_tags

    svc = build_console_service(mode="builder", ontologies_root=tmp_path / "ontologies")
    handle = start_console_server(svc, host="127.0.0.1", port=0, enabled_surfaces=("builder", "app"))
    base_url = handle.base_url.rstrip("/")
    try:
        srv = BuilderMCPServer(svc, preview_base_url=base_url)
        mcp = lambda t, a: json.loads(srv.call_tool(t, a, base_url=base_url)["content"][0]["text"])
        assert mcp(
            "builder_create_ontology",
            {"model_id": "cmd_dock_demo", "title_zh": "工单演示系统", "starter": "blank_with_workcard"},
        )["ok"]
        assert mcp(
            "builder_apply_batch",
            {
                "ops": [
                    {
                        "op": "add_role",
                        "name": "desk",
                        "label_zh": "接待台",
                        "kind": "internal",
                        "accepts_external": True,
                    },
                    {
                        "op": "add_role",
                        "name": "customer",
                        "label_zh": "客户",
                        "kind": "external",
                        "allowed_target_roles": ["desk"],
                    },
                ]
            },
        )["ok"]

        client_js = (_REPO_ROOT / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
        html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8"/>
  <title>OpenOntology Builder Dock Harness</title>
  {_react_script_tags()}
</head>
<body style="margin:24px;background:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC',sans-serif">
  <div id="dock-root" style="max-width:960px;margin:0 auto"></div>
  <script>
    window.__OO_BUILDER_BASE_URL__ = {json.dumps(base_url)};
    window.__sentPrompts = [];
    window.__registeredSlashCommands = [];
    const jsxRuntime = {{
      Fragment: React.Fragment,
      jsx: (type, props, key) => React.createElement(type, key !== undefined ? {{ ...props, key }} : props),
      jsxs: (type, props, key) => React.createElement(type, key !== undefined ? {{ ...props, key }} : props),
    }};
    window.__ModuleLoader__ = {{
      load(def) {{
        const mod = def.factory((name) => {{
          if (name === "react") return React;
          if (name === "react/jsx-runtime") return jsxRuntime;
          return {{}};
        }});
        window.__ooPlugin = mod.default || mod;
      }}
    }};
  </script>
  <script>{client_js}</script>
  <script>
    let dockSpec = null;
    let DockComp = null;
    const fakeSessions = {{
      scope(sid) {{
        return {{
          get(name) {{
            if (name === "conversation") {{
              return {{
                async send(text) {{
                  window.__sentPrompts.push({{ sid, text }});
                }}
              }};
            }}
            return undefined;
          }}
        }};
      }}
    }};
    const fakeCommandUi = {{
      register(contribution) {{
        window.__registeredSlashCommands.push(contribution);
        return () => {{}};
      }}
    }};
    const fakeSlots = {{
      inject(_slotName, fn) {{
        const res = fn();
        if (res && typeof res.next === "function") {{ for (const _ of res) {{}} }}
        return () => {{}};
      }},
      register(spec, Comp) {{
        if (spec.name === "conversation.input.dock" && spec.id === "oo-builder-commands") {{
          dockSpec = spec;
          DockComp = Comp;
        }}
        return () => {{}};
      }}
    }};
    const fakeCtx = {{
      effect(fn) {{ fn(); }},
      uiConversation: {{ events: {{ register() {{}} }} }},
      slots: fakeSlots,
      sessions: fakeSessions,
      commandUi: fakeCommandUi,
      get(key) {{
        if (key === "sessions") return fakeSessions;
        if (key === "commandUi") return fakeCommandUi;
        return undefined;
      }},
      inject(_deps, cb) {{
        cb(fakeCtx);
      }}
    }};
    window.__ooPlugin.apply(fakeCtx);
    const root = ReactDOM.createRoot(document.getElementById("dock-root"));
    const injectedProps = dockSpec.inject("sess-1");
    root.render(React.createElement(DockComp, {{ ...injectedProps, input: {{ disabled: false }} }}));
  </script>
</body>
</html>"""
        html_path = tmp_path / "cmd_dock_harness.html"
        html_path.write_text(html_doc, encoding="utf-8")

        with pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 840})
            page_errors: list[str] = []
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            try:
                page.goto(html_path.as_uri(), wait_until="load")
                dock = page.locator('[data-oo-command-dock="true"]')
                dock.wait_for(state="visible", timeout=10000)
                page.locator('[data-oo-dock-model="true"]').wait_for(state="visible", timeout=5000)
                page.wait_for_function(
                    """() => document.querySelector('[data-oo-dock-model="true"]')?.textContent?.includes('工单演示系统')""",
                    timeout=5000,
                )

                for primary_name in (
                    "blueprint",
                    "macro-view",
                    "ledger",
                    "counter",
                    "sim-quick",
                    "sim-full",
                    "health-check",
                ):
                    assert dock.locator(f'[data-oo-cmd-btn="{primary_name}"]').is_visible()

                # 1) Click blueprint, macro-view & sim-full primary pills
                dock.locator('[data-oo-cmd-btn="blueprint"]').click()
                dock.locator('[data-oo-cmd-btn="macro-view"]').click()
                dock.locator('[data-oo-cmd-btn="sim-full"]').click()

                # 2) Open More menu & click export-python
                dock.locator('[data-oo-cmd-more-btn="true"]').click()
                more_menu = dock.locator('[data-oo-cmd-more-menu="true"]')
                more_menu.wait_for(state="visible", timeout=5000)
                for sec_name in ("sim-status", "switch-model", "scratch-ledger", "export-python"):
                    assert more_menu.locator(f'[data-oo-cmd-btn="{sec_name}"]').is_visible()
                more_menu.locator('[data-oo-cmd-btn="export-python"]').click()
                assert more_menu.count() == 0

                # 3) Intercept live-meta to simulate active running full simulation
                page.route(
                    "**/api/builder/live-meta",
                    lambda route: route.fulfill(
                        status=200,
                        content_type="application/json",
                        headers={"Access-Control-Allow-Origin": "*"},
                        body=json.dumps(
                            {
                                "ok": True,
                                "model_id": "cmd_dock_demo",
                                "title_zh": "工单演示系统",
                                "active_instance_id": "scratch",
                                "has_external_roles": True,
                                "object_type_count": 2,
                                "active_simtest_count": 1,
                                "active_simtest_jobs": [
                                    {
                                        "job_id": "simjob_1",
                                        "mode": "full",
                                        "sim_instance_id": "sim_abcd1234",
                                        "completed_scenarios": 2,
                                        "total_scenarios": 8,
                                        "elapsed_seconds": 15.0,
                                    }
                                ],
                            },
                            ensure_ascii=False,
                        ),
                    ),
                )
                page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
                running_btn = dock.locator('[data-oo-cmd-btn="sim-full"][data-oo-cmd-running="true"]')
                running_btn.wait_for(state="visible", timeout=5000)
                assert "仿真中 (2/8)" in running_btn.inner_text()
                assert dock.locator('[data-oo-dock-scratch="true"]').inner_text() == "演练账本"
                running_btn.click()

                # 4) Verify commandUi slash command registrations and trigger sim-quick
                reg_names = page.evaluate(
                    """() => window.__registeredSlashCommands.map((c) => ({
                        name: c.name,
                        label: c.label(),
                        desc: c.description(),
                        availValid: c.available({ sessionId: 'sess-1' }),
                        availEmpty: c.available(null),
                    }))"""
                )
                assert len(reg_names) == 13
                builtins = {"file", "goal", "plan", "feedback", "compact", "permission", "model", "export", "record"}
                assert {r["name"] for r in reg_names}.isdisjoint(builtins)
                assert {"macro-view", "sim-derived", "sim-custom"} <= {r["name"] for r in reg_names}
                assert all(r["availValid"] is True and r["availEmpty"] is False for r in reg_names)
                page.evaluate(
                    """() => {
                        const cmd = window.__registeredSlashCommands.find((c) => c.name === 'sim-quick');
                        cmd.ui.run({ sessionId: 'sess-1' });
                    }"""
                )

                sent = page.evaluate("() => window.__sentPrompts")
                assert [item["text"] for item in sent] == [
                    "打开业务蓝图",
                    "请先读取当前最新业务蓝图，再以宏观视角输出一张按业务线 subgraph 分组的 Mermaid flowchart TD 全景图：标出各业务线核心动作、状态流转、关键审批门槛与自动联动效果，并用虚线箭头标出跨业务线协同依赖；仅输出该宏观全景图与简短解读，无需重复弹出业务蓝图卡片。",
                    "请用后台 subagent 在独立仿真账套运行全量仿真测试，完成后汇报覆盖率与反例",
                    "导出当前业务模型的独立 Python 本体代码",
                    "查看当前后台全量仿真的最新进度与结果",
                    "做快速仿真测试",
                ]

                # 5) Collapse and expand toggle
                dock.locator('[data-oo-command-dock-toggle="true"]').click()
                assert dock.locator('[data-oo-cmd-btn="blueprint"]').count() == 0
                dock.locator('[data-oo-command-dock-toggle="true"]').click()
                dock.locator('[data-oo-cmd-btn="blueprint"]').wait_for(state="visible", timeout=5000)

                assert page_errors == []
            finally:
                browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_blueprint_object_inspector_add_delete_fields_pydantic_types_in_playwright(tmp_path) -> None:
    """Ratchet: 业务对象详情 → 属性字段 allows adding/deleting fields via Pydantic primary type dropdown
    with explicit Required/Optional badges, historical backfill guard, and live DOM refresh."""
    pw = pytest.importorskip("playwright.sync_api")
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.console_server import start_console_server
    from scripts.judge_builder_ui_and_shell import _build_harness_html

    svc = build_console_service(mode="builder", ontologies_root=tmp_path / "ontologies")
    handle = start_console_server(svc, host="127.0.0.1", port=0, enabled_surfaces=("builder", "app"))
    base_url = handle.base_url.rstrip("/")
    try:
        srv = BuilderMCPServer(svc, preview_base_url=base_url)
        mcp = lambda t, a: json.loads(srv.call_tool(t, a, base_url=base_url)["content"][0]["text"])
        assert mcp(
            "builder_create_ontology",
            {"model_id": "inspector_fields_ui", "title_zh": "对象字段面板", "starter": "blank_with_workcard"},
        )["ok"]
        assert mcp(
            "builder_apply_batch",
            {
                "ops": [
                    {
                        "op": "add_role",
                        "name": "desk",
                        "label_zh": "受理台",
                        "kind": "internal",
                        "accepts_external": True,
                    },
                    {
                        "op": "add_role",
                        "name": "customer",
                        "label_zh": "客户",
                        "kind": "external",
                        "allowed_target_roles": ["desk"],
                    },
                    {
                        "op": "add_object_type",
                        "name": "Order",
                        "label_zh": "服务工单",
                        "primary_key": "order_id",
                        "fields": [
                            {"name": "title", "label_zh": "工单标题", "field_type": "str", "required": True},
                            {"name": "remark", "label_zh": "备注", "field_type": "str", "required": False},
                        ],
                        "initial_statuses": ["新建"],
                        "transitions": {"新建": ["完成"], "完成": []},
                    },
                    {
                        "op": "add_create_action",
                        "object_type": "Order",
                        "action_name": "create_order",
                        "label_zh": "创建服务工单",
                        "allowed_roles": ["desk"],
                        "allowed_external_roles": ["customer"],
                        "allow_external_origin": True,
                    },
                    {
                        "op": "add_transition_action",
                        "object_type": "Order",
                        "action_name": "finish_order",
                        "label_zh": "完成服务工单",
                        "from_statuses": ["新建"],
                        "to_status": "完成",
                        "allowed_roles": ["desk"],
                        "allow_external_origin": False,
                    },
                ]
            },
        )["ok"]
        assert mcp(
            "builder_seed_sample",
            {
                "object_type": "Order",
                "records": [{"order_id": "O-01", "title": "演示工单", "remark": "无", "status": "新建"}],
            },
        )["ok"]

        bp_card = mcp("builder_present_view", {"view_kind": "domain_graph"})
        client_js = (_REPO_ROOT / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
        html_path = tmp_path / "inspector_fields_ui.html"
        html_path.write_text(
            _build_harness_html(
                client_js,
                [
                    {
                        "label": "bp",
                        "toolName": "mcp__openontology-builder__builder_present_view",
                        "result": bp_card,
                    }
                ],
            ),
            encoding="utf-8",
        )

        with pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1360, "height": 900})
            page_errors: list[str] = []
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            try:
                page.goto(html_path.as_uri(), wait_until="load")
                bp = page.locator('[data-oo-card-layer="m1-blueprint"]').first
                bp.wait_for(state="visible", timeout=10000)
                bp.locator("svg g", has_text="服务工单").first.click()

                insp = bp.locator('[data-oo-domain-inspector="Order"]')
                insp.wait_for(state="visible", timeout=5000)
                insp.locator("button.oo-seg-btn", has_text="属性字段").click()

                # Existing Required / Optional badges & protected marks
                assert insp.locator('[data-oo-field-required="true"]').count() >= 2
                assert insp.locator('[data-oo-field-required="false"]').count() >= 1
                assert "受保护" in insp.inner_text()

                # Open add-field form & verify 13 Pydantic primary types in select dropdown
                insp.locator('[data-oo-open-add-field="true"]').click()
                type_sel = insp.locator('[data-oo-add-field-type="true"]')
                type_sel.wait_for(state="visible", timeout=5000)
                opt_vals = type_sel.locator("option").evaluate_all(
                    "els => els.map(e => e.getAttribute('value'))"
                )
                assert opt_vals == [
                    "str",
                    "int",
                    "float",
                    "Decimal",
                    "bool",
                    "date",
                    "datetime",
                    "time",
                    "UUID",
                    "AnyUrl",
                    "list[str]",
                    "dict[str, Any]",
                    "object_ref",
                    "object_ref_multi",
                    "child_detail",
                    "actor_ref",
                ]
                grp_labels = type_sel.locator("optgroup").evaluate_all(
                    "els => els.map(e => e.getAttribute('label'))"
                )
                assert grp_labels == [
                    "常用基础类型",
                    "关联其他业务对象",
                    "关联内部人员",
                ]

                # 1) Add required Decimal field (auto-backfills seeded row)
                insp.locator('[data-oo-add-field-label="true"]').fill("税率")
                insp.locator('[data-oo-add-field-name="true"]').fill("tax_rate")
                type_sel.select_option("Decimal")
                insp.locator('[data-oo-add-field-required-true="true"]').click()
                insp.locator('[data-oo-submit-add-field="true"]').click()
                insp.locator('[data-oo-delete-field="tax_rate"]').wait_for(state="visible", timeout=5000)
                insp_txt = insp.inner_text()
                assert "高精度小数" in insp_txt
                for jargon in ("Pydantic", "ActorRef", "(Decimal)", "(str)"):
                    assert jargon not in insp_txt

                # 2) Required date field without backfill shows clear error, then succeeds with valid date
                insp.locator('[data-oo-open-add-field="true"]').click()
                insp.locator('[data-oo-add-field-label="true"]').fill("交付日期")
                insp.locator('[data-oo-add-field-name="true"]').fill("due_date")
                insp.locator('[data-oo-add-field-type="true"]').select_option("date")
                insp.locator('[data-oo-submit-add-field="true"]').click()
                insp.locator('[data-oo-field-error="true"]').wait_for(state="visible", timeout=5000)
                assert "回填" in insp.locator('[data-oo-field-error="true"]').inner_text()

                insp.locator('[data-oo-add-field-backfill="true"]').fill("2026-12-03")
                insp.locator('[data-oo-submit-add-field="true"]').click()
                insp.locator('[data-oo-delete-field="due_date"]').wait_for(state="visible", timeout=5000)

                # 3) Add optional AnyUrl field, then delete it via two-step confirm
                insp.locator('[data-oo-open-add-field="true"]').click()
                insp.locator('[data-oo-add-field-label="true"]').fill("附件链接")
                insp.locator('[data-oo-add-field-name="true"]').fill("doc_url")
                insp.locator('[data-oo-add-field-type="true"]').select_option("AnyUrl")
                insp.locator('[data-oo-add-field-required-false="true"]').click()
                insp.locator('[data-oo-submit-add-field="true"]').click()
                insp.locator('[data-oo-delete-field="doc_url"]').wait_for(state="visible", timeout=5000)
                assert "网址链接" in insp.inner_text()

                insp.locator('[data-oo-delete-field="doc_url"]').click()
                insp.locator('[data-oo-confirm-delete-field="doc_url"]').click()
                insp.locator('[data-oo-delete-field="doc_url"]').wait_for(state="detached", timeout=5000)
                assert "doc_url" not in svc.runtime.spec.object_types["Order"].model_fields
                assert "tax_rate" in svc.runtime.spec.object_types["Order"].model_fields
                assert "due_date" in svc.runtime.spec.object_types["Order"].model_fields
                assert page_errors == []
            finally:
                browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_relationship_types_m1_inspector_and_m0_master_detail_multi_picker_e2e(tmp_path) -> None:
    """Browser E2E covering M1 relationship modeling + M0 multi-select picker + inline Master-Detail dossier."""
    pw = pytest.importorskip("playwright.sync_api")
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.console_server import start_console_server
    from scripts.judge_builder_ui_and_shell import _build_harness_html
    from examples.enterprise_console_app import build_console_service

    svc = build_console_service(mode="builder", ontologies_root=tmp_path / "ontologies")
    handle = start_console_server(svc, host="127.0.0.1", port=0, enabled_surfaces=("builder", "app"))
    base_url = handle.base_url.rstrip("/")
    try:
        srv = BuilderMCPServer(svc, preview_base_url=base_url)

        def mcp(tool: str, args: dict):
            return json.loads(srv.call_tool(tool, args, base_url=base_url)["content"][0]["text"])

        assert mcp(
            "builder_create_ontology",
            {"model_id": "rel_e2e", "title_zh": "主从明细演练", "starter": "blank_with_workcard"},
        )["ok"]
        assert mcp(
            "builder_apply_batch",
            {
                "ops": [
                    {"op": "add_role", "name": "clerk", "label_zh": "业务专员", "kind": "internal"},
                    {
                        "op": "add_object_type",
                        "name": "Product",
                        "label_zh": "物料产品",
                        "primary_key": "prod_id",
                        "fields": [{"name": "prod_name", "label_zh": "产品名称", "field_type": "str", "required": True}],
                    },
                    {
                        "op": "add_object_type",
                        "name": "Tag",
                        "label_zh": "分类标签",
                        "primary_key": "tag_id",
                        "fields": [{"name": "tag_name", "label_zh": "标签名", "field_type": "str", "required": True}],
                    },
                    {
                        "op": "add_object_type",
                        "name": "SalesOrder",
                        "label_zh": "销售订单",
                        "primary_key": "so_id",
                        "fields": [{"name": "customer", "label_zh": "客户名称", "field_type": "str", "required": True}],
                        "initial_statuses": ["草稿"],
                        "transitions": {"草稿": ["已确认"], "已确认": []},
                    },
                    {
                        "op": "add_create_action",
                        "object_type": "SalesOrder",
                        "action_name": "create_so",
                        "label_zh": "新建销售订单",
                        "allowed_roles": ["clerk"],
                    },
                ]
            },
        )["ok"]
        assert mcp(
            "builder_manage_actors",
            {"op": "add", "actors": [{"actor_id": "act-clerk-1", "display_name": "林敏", "role": "clerk", "clearance_tags": ["*"]}]},
        )["ok"]
        assert mcp(
            "builder_seed_sample",
            {
                "object_type": "Product",
                "records": [
                    {"prod_id": "P-01", "prod_name": "伺服电机"},
                    {"prod_id": "P-02", "prod_name": "行星减速机"},
                ],
            },
        )["ok"]
        assert mcp(
            "builder_seed_sample",
            {
                "object_type": "Tag",
                "records": [
                    {"tag_id": "T-1", "tag_name": "大客户"},
                    {"tag_id": "T-2", "tag_name": "优先交付"},
                ],
            },
        )["ok"]

        bp_card = mcp("builder_present_view", {"view_kind": "domain_graph"})
        client_js = (_REPO_ROOT / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
        m1_html = tmp_path / "rel_m1.html"
        m1_html.write_text(
            _build_harness_html(
                client_js,
                [{"label": "bp", "toolName": "mcp__openontology-builder__builder_present_view", "result": bp_card}],
            ),
            encoding="utf-8",
        )

        with pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1360, "height": 960})
            page_errors: list[str] = []
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            try:
                # --- Part A: M1 Relationship Modeling ---
                page.goto(m1_html.as_uri(), wait_until="load")
                bp = page.locator('[data-oo-card-layer="m1-blueprint"]').first
                bp.wait_for(state="visible", timeout=10000)
                bp.locator("svg g", has_text="销售订单").first.click()

                insp = bp.locator('[data-oo-domain-inspector="SalesOrder"]')
                insp.wait_for(state="visible", timeout=5000)
                insp_txt_init = insp.inner_text()
                for jargon in ("Association", "Aggregation", "Composition"):
                    assert jargon not in insp_txt_init
                insp.locator("button.oo-seg-btn", has_text="属性字段").click()

                # 1) Add required single object_ref (SalesOrder -> Product)
                insp.locator('[data-oo-open-add-field="true"]').click()
                insp.locator('[data-oo-add-field-type="true"]').select_option("object_ref")
                insp.locator('[data-oo-add-field-label="true"]').fill("主推物料")
                insp.locator('[data-oo-add-field-name="true"]').fill("main_prod")
                insp.locator('[data-oo-add-field-target-ot="true"]').select_option("Product")
                insp.locator('[data-oo-add-field-required-true="true"]').click()
                insp.locator('[data-oo-submit-add-field="true"]').click()
                insp.locator('[data-oo-delete-field="main_prod"]').wait_for(state="visible", timeout=5000)

                # 2) Add required multi object_ref_multi (SalesOrder -> Tag)
                insp.locator('[data-oo-open-add-field="true"]').click()
                insp.locator('[data-oo-add-field-type="true"]').select_option("object_ref_multi")
                insp.locator('[data-oo-add-field-label="true"]').fill("订单标签")
                insp.locator('[data-oo-add-field-name="true"]').fill("order_tags")
                insp.locator('[data-oo-add-field-target-ot="true"]').select_option("Tag")
                insp.locator('[data-oo-add-field-required-true="true"]').click()
                insp.locator('[data-oo-submit-add-field="true"]').click()
                insp.locator('[data-oo-delete-field="order_tags"]').wait_for(state="visible", timeout=5000)

                # 3) Add on-the-fly child_detail ("订单明细")
                insp.locator('[data-oo-open-add-field="true"]').click()
                assert "(RLS)" not in insp.inner_text()
                insp.locator('[data-oo-add-field-type="true"]').select_option("child_detail")
                insp.locator('[data-oo-child-mode-new="true"]').click()
                insp.locator('[data-oo-add-field-label="true"]').fill("订单明细")
                insp.locator('[data-oo-submit-add-field="true"]').click()
                insp.locator('[data-oo-child-detail-row="SalesOrderLine"]').wait_for(state="visible", timeout=5000)
                insp_txt_child = insp.inner_text()
                assert "子表外键" not in insp_txt_child
                assert "明细所属字段" in insp_txt_child

                # 3b) Create a secondary child detail ("交付附件") and Strategy A detach it via UI -> child ObjectType preserved!
                insp.locator('[data-oo-open-add-field="true"]').click()
                insp.locator('[data-oo-add-field-type="true"]').select_option("child_detail")
                insp.locator('[data-oo-child-mode-new="true"]').click()
                insp.locator('[data-oo-add-field-label="true"]').fill("交付附件")
                insp.locator('[data-oo-submit-add-field="true"]').click()
                insp.locator('[data-oo-child-detail-row="SalesOrderAttachment"]').wait_for(state="visible", timeout=5000)
                insp.locator('[data-oo-detach-child="SalesOrderAttachment"]').click()
                insp.locator('[data-oo-confirm-detach-child="SalesOrderAttachment"]').click()
                insp.locator('[data-oo-child-detail-row="SalesOrderAttachment"]').wait_for(state="detached", timeout=5000)
                detach_notice_txt = insp.inner_text()
                assert "仅移除了关联字段" in detach_notice_txt and "保留" in detach_notice_txt
                assert "SalesOrderAttachment" in svc.runtime.spec.object_types
                assert "sales_order_id" not in svc.runtime.spec.object_types["SalesOrderAttachment"].model_fields

                # Click 「去配字段 →」 to switch inspector to SalesOrderLine & add Decimal field
                insp.locator('[data-oo-goto-child-ot="SalesOrderLine"]').click()
                ch_insp = bp.locator('[data-oo-domain-inspector="SalesOrderLine"]')
                ch_insp.wait_for(state="visible", timeout=5000)
                ch_insp.locator("button.oo-seg-btn", has_text="属性字段").click()
                assert "归属主表 · 销售订单" in ch_insp.inner_text()

                ch_insp.locator('[data-oo-open-add-field="true"]').click()
                ch_insp.locator('[data-oo-add-field-label="true"]').fill("购买数量")
                ch_insp.locator('[data-oo-add-field-name="true"]').fill("qty")
                ch_insp.locator('[data-oo-add-field-type="true"]').select_option("int")
                ch_insp.locator('[data-oo-add-field-required-true="true"]').click()
                ch_insp.locator('[data-oo-submit-add-field="true"]').click()
                ch_insp.locator('[data-oo-delete-field="qty"]').wait_for(state="visible", timeout=5000)

                # --- Part B: M0 Multi-Picker + Multi-Badges + Inline Master-Detail ---
                ov_card = mcp("builder_present_view", {"view_kind": "object_view", "object_type": "SalesOrder"})
                m0_html = tmp_path / "rel_m0.html"
                m0_html.write_text(
                    _build_harness_html(
                        client_js,
                        [{"label": "ov", "toolName": "mcp__openontology-builder__builder_present_view", "result": ov_card}],
                    ),
                    encoding="utf-8",
                )
                page.goto(m0_html.as_uri(), wait_until="load")
                ov = page.locator('[data-oo-object-view="true"]').first
                ov.wait_for(state="visible", timeout=10000)

                # Launch create_so form from object view header ("＋ 新建销售订单")
                ov.locator('button[data-oo-launch-governed-action="create_so"]').click()
                form_wrap = ov.locator('[data-oo-embedded-workbench="true"]')
                form_wrap.wait_for(state="visible", timeout=5000)
                form_wrap.locator('input[data-oo-param-input="customer"]').fill("苏州智造厂")
                form_wrap.locator('select[data-oo-param-input="main_prod"]').select_option("P-02")

                # Multi-link picker required validation: submitting with 0 selected blocks cleanly
                form_wrap.locator('button[data-oo-submit-action="commit"]').click()
                assert "请至少选择一项" in form_wrap.inner_text()

                # Pick 2 tags in multi-link picker and submit
                form_wrap.locator('button[data-oo-multi-link-option="order_tags:T-1"]').click()
                form_wrap.locator('button[data-oo-multi-link-option="order_tags:T-2"]').click()
                form_wrap.locator('button[data-oo-submit-action="commit"]').click()

                # Verify Parent Dossier displays both Tag Chinese labels & inline Master-Detail section
                dossier = ov.locator('[data-oo-objectview-dossier="true"]')
                dossier.wait_for(state="visible", timeout=5000)
                dossier_txt = dossier.inner_text()
                assert "大客户" in dossier_txt and "优先交付" in dossier_txt
                assert "行星减速机" in dossier_txt

                md_sec = dossier.locator('[data-oo-master-detail-section="SalesOrderLine"]')
                md_sec.wait_for(state="visible", timeout=5000)
                enable_btn = md_sec.locator('[data-oo-enable-add-child-row="SalesOrderLine"]')
                assert "启用并新增" not in enable_btn.inner_text()
                assert "＋ 新增订单明细" in enable_btn.inner_text()
                enable_btn.click()

                child_form = ov.locator('[data-oo-embedded-workbench="true"]')
                child_form.locator('[data-oo-locked-param="sales_order_id"]').wait_for(state="visible", timeout=5000)
                assert "已绑定当前主表" in child_form.locator('[data-oo-locked-param="sales_order_id"]').inner_text()
                child_form.locator('input[data-oo-param-input="qty"]').fill("15")
                child_form.locator('button[data-oo-submit-action="commit"]').click()

                # Parent dossier stays focused and inline child subtable renders the newly added child row
                md_tbl = ov.locator('[data-oo-master-detail-table="SalesOrderLine"]')
                md_tbl.wait_for(state="visible", timeout=5000)
                assert "15" in md_tbl.inner_text()
                assert "📑 子明细 · 订单明细（1 条）" in md_sec.inner_text()

                # Ratchet: clicking ＋ 新增订单明细 for a 2nd consecutive child row MUST re-open locked form cleanly!
                md_sec.locator('[data-oo-add-child-row="SalesOrderLine"]').click()
                child_form.locator('[data-oo-locked-param="sales_order_id"]').wait_for(state="visible", timeout=5000)
                assert child_form.locator('input[data-oo-param-input="sales_order_line_id"]').input_value() == ""
                child_form.locator('input[data-oo-param-input="qty"]').fill("27")
                child_form.locator('button[data-oo-submit-action="commit"]').click()
                md_sec.get_by_text("📑 子明细 · 订单明细（2 条）").wait_for(state="visible", timeout=5000)
                assert "27" in md_tbl.inner_text()

                # Ratchet: opening child row exposes lazy update action & "← 返回销售订单"
                md_tbl.locator('[data-oo-open-child-row]').first.click()
                back_btn = ov.locator('[data-oo-back-to-parent="SalesOrder"]')
                back_btn.wait_for(state="visible", timeout=5000)
                assert "← 返回销售订单" in back_btn.inner_text()
                child_upd_btn = ov.locator('button[data-oo-launch-governed-action="update_sales_order_line"]')
                child_upd_btn.wait_for(state="visible", timeout=5000)
                assert "修改订单明细" in child_upd_btn.inner_text()
                back_btn.click()
                ov.locator('[data-oo-master-detail-section="SalesOrderLine"]').wait_for(state="visible", timeout=5000)

                # Ratchet: object with 0 mutate actions hides contradictory "如需变更，请通过下方业务动作办理" copy
                ov.locator("button", has_text="物料产品").first.click()
                prod_dossier = ov.locator('[data-oo-objectview-dossier="true"]')
                prod_dossier.wait_for(state="visible", timeout=5000)
                assert "如需变更，请通过下方业务动作办理" not in prod_dossier.inner_text()

                # Ratchet: DomainGraphSvg child link label uses plain "一对多 ·" (not "1:N"), never duplicates "明细" & regular ref never flips backwards
                bp_final = mcp("builder_present_view", {"view_kind": "domain_graph"})
                bp2_html = tmp_path / "rel_bp2.html"
                bp2_html.write_text(
                    _build_harness_html(
                        client_js,
                        [{"label": "bp2", "toolName": "mcp__openontology-builder__builder_present_view", "result": bp_final}],
                    ),
                    encoding="utf-8",
                )
                page.goto(bp2_html.as_uri(), wait_until="load")
                svg_txt = page.locator('[data-oo-card-layer="m1-blueprint"] svg').first.text_content() or ""
                assert "一对多 · 订单明细" in svg_txt
                assert "1:N ·" not in svg_txt
                assert "一对多 · 订单明细明细" not in svg_txt
                assert "关联订单明细" not in svg_txt

                # Ratchet: switching from an existing-record action onto a create action must leave create PK blank ""
                assert mcp(
                    "builder_apply_batch",
                    {
                        "ops": [
                            {
                                "op": "add_transition_action",
                                "object_type": "SalesOrder",
                                "action_name": "confirm_so",
                                "label_zh": "确认订单",
                                "from_statuses": ["草稿"],
                                "to_status": "已确认",
                                "allowed_roles": ["clerk"],
                            }
                        ]
                    },
                )["ok"]
                ov_pk_card = mcp("builder_present_view", {"view_kind": "object_view", "object_type": "SalesOrder"})
                ov_pk_html = tmp_path / "rel_ov_pk.html"
                ov_pk_html.write_text(
                    _build_harness_html(
                        client_js,
                        [{"label": "ov_pk", "toolName": "mcp__openontology-builder__builder_present_view", "result": ov_pk_card}],
                    ),
                    encoding="utf-8",
                )
                page.goto(ov_pk_html.as_uri(), wait_until="load")
                ov2 = page.locator('[data-oo-object-view="true"]').first
                ov2.wait_for(state="visible", timeout=5000)
                ov2.locator('[data-oo-objectview-actor="true"]').select_option("int:act-clerk-1")
                ov2.locator("button", has_text="⚡ 执行动作").click()
                ov2.locator("button", has_text="确认订单").click()
                ov2.locator('select[data-oo-param-input="so_id"]').wait_for(state="visible", timeout=5000)
                ov2.locator("button", has_text="新建销售订单").click()
                pk_inp = ov2.locator('input[data-oo-param-input="so_id"]')
                pk_inp.wait_for(state="visible", timeout=5000)
                assert pk_inp.input_value() == "", f"Stale PK leaked into create form: {pk_inp.input_value()!r}"

                # Ratchet: catalog card for objects without separate text title omits duplicate PK line
                ov2.locator("button", has_text="📋 业务数据").click()
                ov2.locator("button", has_text="订单明细").first.click()
                line_card = ov2.locator('[data-oo-catalog-item="SOL-0001"]').first
                line_card.wait_for(state="visible", timeout=5000)
                assert line_card.inner_text().count("SOL-0001") == 1

                # Ratchet: DomainGraphSvg keeps "所属..." label intact and truncates very long 1:N child pill without clipping nodes
                assert mcp("builder_apply_batch", {"ops": [
                    {"op": "add_object_type", "name": "OrderClause", "label_zh": "年度框架协议补充质量承诺条款明细", "primary_key": "cl_id", "fields": []},
                    {"op": "add_link", "object_type": "OrderClause", "field_name": "sales_order_id", "label_zh": "所属销售订单", "target_object_type": "SalesOrder", "multiple": False, "required": True, "composition": True},
                ]})["ok"]
                bp_long = mcp("builder_present_view", {"view_kind": "domain_graph"})
                bp3_html = tmp_path / "rel_bp3.html"
                bp3_html.write_text(
                    _build_harness_html(
                        client_js,
                        [{"label": "bp3", "toolName": "mcp__openontology-builder__builder_present_view", "result": bp_long}],
                    ),
                    encoding="utf-8",
                )
                page.goto(bp3_html.as_uri(), wait_until="load")
                svg3_txt = page.locator('[data-oo-card-layer="m1-blueprint"] svg').first.text_content() or ""
                assert "一对多 · 年度框架协议补充质量承诺条款明细" in svg3_txt  # via <title>
                assert "1:N ·" not in svg3_txt
                assert "…明细" in svg3_txt  # truncated visible pill text

                assert page_errors == [], page_errors
            finally:
                browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_round4_ratchets_actor_ref_title_pending_inbox_and_self_loop_svg(tmp_path: Path) -> None:
    """Ratchet: actor_ref must not become raw act-* title/link; inbox surfaces pending role tasks; self-ref renders loop."""
    pw = pytest.importorskip("playwright.sync_api")
    from examples.enterprise_console_app import build_console_service
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.console_server import start_console_server
    from scripts.judge_builder_ui_and_shell import _build_harness_html

    svc = build_console_service(mode="builder", ontologies_root=tmp_path / "ontologies")
    handle = start_console_server(svc, host="127.0.0.1", port=0, enabled_surfaces=("builder", "app"))
    base_url = handle.base_url.rstrip("/")
    try:
        srv = BuilderMCPServer(svc, preview_base_url=base_url)

        def mcp(tool: str, args: dict[str, Any]) -> dict[str, Any]:
            res = srv.call_tool(tool, args, base_url=base_url)
            return json.loads(res["content"][0]["text"])

        assert mcp(
            "builder_create_ontology",
            {"model_id": "r4_ratchet", "title_zh": "自关联与待办回归", "starter": "blank_with_workcard"},
        )["ok"]
        assert mcp(
            "builder_apply_batch",
            {
                "ops": [
                    {"op": "add_role", "name": "buyer", "label_zh": "采购员", "kind": "internal"},
                    {"op": "add_role", "name": "approver", "label_zh": "采购主管", "kind": "internal"},
                    {
                        "op": "add_object_type",
                        "name": "PurchaseOrder",
                        "label_zh": "采购单",
                        "primary_key": "po_id",
                        "fields": [
                            {"name": "buyer_actor", "label_zh": "采购员", "field_type": "actor_ref", "actor_role": "buyer", "required": True},
                            {"name": "urgency", "label_zh": "紧急程度", "field_type": "str", "required": False, "default": ""},
                            {"name": "approval_opinion", "label_zh": "核准意见", "field_type": "str", "required": False, "default": ""},
                        ],
                        "initial_statuses": ["待核准"],
                        "transitions": {"待核准": ["已核准"], "已核准": []},
                    },
                    {
                        "op": "add_link",
                        "object_type": "PurchaseOrder",
                        "field_name": "parent_po",
                        "label_zh": "关联上级采购单",
                        "target_object_type": "PurchaseOrder",
                        "multiple": False,
                        "required": False,
                    },
                    {
                        "op": "add_create_action",
                        "object_type": "PurchaseOrder",
                        "action_name": "create_po",
                        "label_zh": "建单提交",
                        "allowed_roles": ["buyer"],
                    },
                    {
                        "op": "add_transition_action",
                        "object_type": "PurchaseOrder",
                        "action_name": "approve_po",
                        "label_zh": "主管核准",
                        "from_statuses": ["待核准"],
                        "to_status": "已核准",
                        "allowed_roles": ["approver"],
                    },
                ]
            },
        )["ok"]
        assert mcp(
            "builder_manage_actors",
            {
                "op": "add",
                "actors": [
                    {"actor_id": "act-liwei", "display_name": "李伟", "role": "buyer", "clearance_tags": ["*"]},
                    {"actor_id": "act-wangqiang", "display_name": "王强", "role": "approver", "clearance_tags": ["*"]},
                ],
            },
        )["ok"]
        assert mcp(
            "builder_seed_sample",
            {
                "object_type": "PurchaseOrder",
                "records": [
                    {
                        "po_id": "PO-001",
                        "buyer_actor": "act-liwei",
                        "urgency": "加急",
                        "approval_opinion": "价格合理，同意采购",
                        "status": "待核准",
                    }
                ],
            },
        )["ok"]

        bp_card = mcp("builder_present_view", {"view_kind": "domain_graph"})
        ov_card = mcp("builder_present_view", {"view_kind": "object_view", "object_type": "PurchaseOrder"})
        client_js = (_REPO_ROOT / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
        html_path = tmp_path / "r4_ratchet.html"
        html_path.write_text(
            _build_harness_html(
                client_js,
                [
                    {"label": "bp", "toolName": "mcp__openontology-builder__builder_present_view", "result": bp_card},
                    {"label": "ov", "toolName": "mcp__openontology-builder__builder_present_view", "result": ov_card},
                ],
            ),
            encoding="utf-8",
        )

        with pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1360, "height": 960})
            page_errors: list[str] = []
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            try:
                page.goto(html_path.as_uri(), wait_until="load")
                bp = page.locator('[data-oo-card-layer="m1-blueprint"]').first
                bp.wait_for(state="visible", timeout=10000)
                assert bp.locator('[data-oo-self-loop="PurchaseOrder:parent_po"]').count() == 1
                svg_txt = bp.locator("svg").first.text_content() or ""
                assert "关联上级采购单" in svg_txt

                ov = page.locator('[data-oo-object-view="true"]').first
                ov.wait_for(state="visible", timeout=10000)
                ov.locator('[data-oo-objectview-actor="true"]').select_option("int:act-liwei")
                card = ov.locator('[data-oo-catalog-item="PO-001"]').first
                card.wait_for(state="visible", timeout=5000)
                card_txt = card.inner_text()
                assert "act-liwei" not in card_txt, f"Raw actor_id leaked into card: {card_txt!r}"
                assert "李伟" in card_txt
                card_title_el = card.locator("strong, span").first.inner_text()
                assert card_title_el == "PO-001", f"Non-title opinion/urgency hijacked card title: {card_title_el!r}"
                assert "📥 待办收件箱 (0)" in ov.locator('[data-oo-objectview-inbox-tab="true"]').inner_text()

                # Switch to approver: pending domain approval appears in inbox with count (1) and "立即办理 →"
                ov.locator('[data-oo-objectview-actor="true"]').select_option("int:act-wangqiang")
                inbox_tab = ov.locator('[data-oo-objectview-inbox-tab="true"]')
                inbox_tab.get_by_text("📥 待办收件箱 (1)").wait_for(state="visible", timeout=5000)
                inbox_tab.click()
                open_btn = ov.locator('[data-oo-pending-domain-open="PurchaseOrder:PO-001"]')
                open_btn.wait_for(state="visible", timeout=5000)
                inbox_txt = ov.locator('[data-oo-inbox-pending-domain="true"]').inner_text()
                assert "act-liwei" not in inbox_txt
                assert "PO-001" in inbox_txt and "加急" not in inbox_txt and "价格合理" not in inbox_txt
                open_btn.click()
                ov.locator('button[data-oo-launch-governed-action="approve_po"]').wait_for(state="visible", timeout=5000)
                assert page_errors == [], page_errors
            finally:
                browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_playwright_dock_custom_sim_composer_external_and_internal_modes(tmp_path) -> None:
    """Ratchet: More menu exposes sim-derived & sim-custom; composer builds both external messages[] and internal_steps[] prompts."""
    pw = pytest.importorskip("playwright.sync_api")
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.console_server import start_console_server
    from scripts.judge_builder_ui_and_shell import _react_script_tags

    svc = build_console_service(mode="builder", ontologies_root=tmp_path / "ontologies")
    handle = start_console_server(svc, host="127.0.0.1", port=0, enabled_surfaces=("builder", "app"))
    base_url = handle.base_url.rstrip("/")
    try:
        srv = BuilderMCPServer(svc, preview_base_url=base_url)
        created = json.loads(
            srv.call_tool(
                "builder_create_ontology",
                {"model_id": "custom_sim_ui", "title_zh": "自定义仿真演练", "starter": "blank_with_workcard"},
                base_url=base_url,
            )["content"][0]["text"]
        )
        assert created["ok"] is True
        client_js = (_REPO_ROOT / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
        html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="utf-8"/><title>Custom Sim Composer Harness</title>{_react_script_tags()}</head>
<body style="margin:24px;background:#f1f5f9">
  <div id="dock-root" style="max-width:960px;margin:420px auto 0"></div>
  <script>
    window.__OO_BUILDER_BASE_URL__ = {json.dumps(base_url)};
    window.__sentPrompts = [];
    const jsxRuntime = {{
      Fragment: React.Fragment,
      jsx: (type, props, key) => React.createElement(type, key !== undefined ? {{ ...props, key }} : props),
      jsxs: (type, props, key) => React.createElement(type, key !== undefined ? {{ ...props, key }} : props),
    }};
    window.__ModuleLoader__ = {{
      load(def) {{
        const mod = def.factory((name) => name === "react" ? React : (name === "react/jsx-runtime" ? jsxRuntime : {{}}));
        window.__ooPlugin = mod.default || mod;
      }}
    }};
  </script>
  <script>{client_js}</script>
  <script>
    let dockSpec = null;
    let DockComp = null;
    const fakeSessions = {{
      scope(sid) {{
        return {{
          get(name) {{
            if (name === "conversation") {{
              return {{ async send(text) {{ window.__sentPrompts.push({{ sid, text }}); }} }};
            }}
            return undefined;
          }}
        }};
      }}
    }};
    const fakeCommandUi = {{
      register() {{ return () => {{}}; }},
    }};
    const fakeSlots = {{
      inject(_slotName, fn) {{
        const res = fn();
        if (res && typeof res.next === "function") {{ for (const _ of res) {{}} }}
        return () => {{}};
      }},
      register(spec, Comp) {{
        if (spec.name === "conversation.input.dock" && spec.id === "oo-builder-commands") {{
          dockSpec = spec;
          DockComp = Comp;
        }}
        return () => {{}};
      }},
    }};
    const fakeCtx = {{
      effect(fn) {{ fn(); }},
      uiConversation: {{ events: {{ register() {{}} }} }},
      slots: fakeSlots,
      sessions: fakeSessions,
      commandUi: fakeCommandUi,
      get(key) {{
        if (key === "sessions") return fakeSessions;
        if (key === "commandUi") return fakeCommandUi;
        return undefined;
      }},
      inject(_deps, cb) {{ cb(fakeCtx); }}
    }};
    window.__ooPlugin.apply(fakeCtx);
    const root = ReactDOM.createRoot(document.getElementById("dock-root"));
    const injectedProps = dockSpec.inject("sess-custom");
    root.render(React.createElement(DockComp, {{ ...injectedProps, input: {{ disabled: false }} }}));
  </script>
</body>
</html>"""
        html_path = tmp_path / "custom_sim_composer.html"
        html_path.write_text(html_doc, encoding="utf-8")

        with pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            page_errors: list[str] = []
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            try:
                page.goto(html_path.as_uri(), wait_until="load")
                dock = page.locator('[data-oo-command-dock="true"]')
                dock.wait_for(state="visible", timeout=10000)
                page.wait_for_function(
                    """() => document.querySelector('[data-oo-dock-model="true"]')?.textContent?.includes('自定义仿真演练')""",
                    timeout=5000,
                )

                dock.locator('[data-oo-cmd-more-btn="true"]').click()
                menu = dock.locator('[data-oo-cmd-more-menu="true"]')
                menu.wait_for(state="visible", timeout=5000)
                assert menu.locator('[data-oo-cmd-btn="sim-derived"]').is_visible()
                assert menu.locator('[data-oo-cmd-btn="sim-custom"]').is_visible()
                menu.locator('[data-oo-cmd-btn="sim-custom"]').click()

                panel = dock.locator('[data-oo-custom-sim-panel="true"]')
                panel.wait_for(state="visible", timeout=5000)

                # 1) External multi-turn script submission
                panel.locator('[data-oo-custom-sim-title="true"]').fill("外部两轮核查")
                panel.locator('[data-oo-custom-sim-turn-input="0"]').fill("第1轮外部来信")
                panel.locator('[data-oo-custom-sim-add-turn="true"]').click()
                panel.locator('[data-oo-custom-sim-turn-input="1"]').fill("第2轮外部跟进")
                panel.locator('[data-oo-custom-sim-submit="true"]').click()
                assert panel.count() == 0

                # 2) Reopen & switch to internal action chain with expectation
                dock.locator('[data-oo-cmd-more-btn="true"]').click()
                dock.locator('[data-oo-cmd-more-menu="true"] [data-oo-cmd-btn="sim-custom"]').click()
                panel.wait_for(state="visible", timeout=5000)
                panel.locator('[data-oo-custom-sim-kind="internal"]').click()
                panel.locator('[data-oo-custom-sim-step-role="0"]').fill("captain")
                panel.locator('[data-oo-custom-sim-step-action="0"]').fill("dock_starship")
                panel.locator('[data-oo-custom-sim-step-params="0"]').fill('{"starship_id":"SS-01"}')
                panel.locator('[data-oo-custom-sim-step-errcode="0"]').fill("SECTOR_MISMATCH")
                panel.locator('[data-oo-custom-sim-exp-rej="true"]').fill("SECTOR_MISMATCH")
                panel.locator('[data-oo-custom-sim-forbid-mut="true"]').check()
                panel.locator('[data-oo-custom-sim-submit="true"]').click()

                sent = page.evaluate("() => window.__sentPrompts")
                assert len(sent) == 2
                assert '"messages": [\n        "第1轮外部来信",\n        "第2轮外部跟进"\n      ]' in sent[0]["text"]
                assert '"internal_steps": [' in sent[1]["text"]
                assert '"expect_error_code": "SECTOR_MISMATCH"' in sent[1]["text"]
                assert '"forbid_domain_mutations": true' in sent[1]["text"]
                assert page_errors == [], page_errors
            finally:
                browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_domain_graph_hierarchical_master_data_label_ratchet(tmp_path: Path) -> None:
    """Ratchet: DomainGraphSvg classifies hierarchical non-composition master data as 基础档案, composition children as 明细子表, and non-composition children as 关联记录/衍生记录."""
    pw = pytest.importorskip("playwright.sync_api")
    from examples.enterprise_console_app import build_console_service
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.console_server import start_console_server
    from scripts.judge_builder_ui_and_shell import _build_harness_html

    svc = build_console_service(mode="builder", ontologies_root=tmp_path / "ontologies")
    handle = start_console_server(svc, host="127.0.0.1", port=0, enabled_surfaces=("builder", "app"))
    base_url = handle.base_url.rstrip("/")
    try:
        srv = BuilderMCPServer(svc, preview_base_url=base_url)

        def mcp(tool: str, args: dict[str, Any]) -> dict[str, Any]:
            res = srv.call_tool(tool, args, base_url=base_url)
            return json.loads(res["content"][0]["text"])

        assert mcp(
            "builder_create_ontology",
            {"model_id": "hierarchical_master_ratchet", "title_zh": "分级主数据标签回归", "starter": "blank"},
        )["ok"]
        assert mcp(
            "builder_apply_batch",
            {
                "ops": [
                    {
                        "op": "add_object_type",
                        "name": "StarSector",
                        "label_zh": "星区",
                        "primary_key": "sector_id",
                        "fields": [{"name": "sector_name", "label_zh": "星区名称", "field_type": "str"}],
                        "initial_statuses": ["启用"],
                        "transitions": {"启用": ["停用"], "停用": []},
                    },
                    {
                        "op": "add_object_type",
                        "name": "DockCrew",
                        "label_zh": "泊位班组档案",
                        "primary_key": "crew_id",
                        "fields": [{"name": "crew_name", "label_zh": "班组名称", "field_type": "str"}],
                    },
                    {
                        "op": "add_link",
                        "object_type": "DockCrew",
                        "field_name": "sector",
                        "label_zh": "所属星区",
                        "target_object_type": "StarSector",
                        "multiple": False,
                        "composition": False,
                    },
                    {
                        "op": "add_object_type",
                        "name": "SectorNote",
                        "label_zh": "星区备注记录",
                        "primary_key": "note_id",
                        "fields": [{"name": "note_text", "label_zh": "备注内容", "field_type": "str"}],
                    },
                    {
                        "op": "add_link",
                        "object_type": "SectorNote",
                        "field_name": "sector",
                        "label_zh": "所属星区",
                        "target_object_type": "StarSector",
                        "multiple": False,
                        "composition": False,
                    },
                    {
                        "op": "add_object_type",
                        "name": "SectorZone",
                        "label_zh": "星区分区子表",
                        "primary_key": "zone_id",
                        "fields": [{"name": "zone_name", "label_zh": "分区名称", "field_type": "str"}],
                    },
                    {
                        "op": "add_link",
                        "object_type": "SectorZone",
                        "field_name": "sector",
                        "label_zh": "所属星区",
                        "target_object_type": "StarSector",
                        "multiple": False,
                        "composition": True,
                    },
                    {
                        "op": "add_object_type",
                        "name": "DockTicket",
                        "label_zh": "靠泊申请单",
                        "primary_key": "ticket_id",
                        "fields": [{"name": "summary", "label_zh": "申请摘要", "field_type": "str"}],
                        "initial_statuses": ["待受理"],
                        "transitions": {"待受理": ["已受理", "已驳回"], "已受理": ["已转派"], "已驳回": [], "已转派": []},
                    },
                    {
                        "op": "add_link",
                        "object_type": "DockTicket",
                        "field_name": "crew",
                        "label_zh": "班组",
                        "target_object_type": "DockCrew",
                        "multiple": False,
                        "composition": False,
                    },
                    {
                        "op": "add_link",
                        "object_type": "DockTicket",
                        "field_name": "zone",
                        "label_zh": "分区",
                        "target_object_type": "SectorZone",
                        "multiple": False,
                        "composition": False,
                    },
                    {
                        "op": "add_link",
                        "object_type": "DockTicket",
                        "field_name": "sector",
                        "label_zh": "星区",
                        "target_object_type": "StarSector",
                        "multiple": False,
                        "composition": False,
                    },
                    {
                        "op": "add_object_type",
                        "name": "TicketLog",
                        "label_zh": "靠泊日志",
                        "primary_key": "log_id",
                        "fields": [{"name": "detail", "label_zh": "日志详情", "field_type": "str"}],
                    },
                    {
                        "op": "add_link",
                        "object_type": "TicketLog",
                        "field_name": "ticket",
                        "label_zh": "所属申请单",
                        "target_object_type": "DockTicket",
                        "multiple": False,
                        "composition": False,
                    },
                ]
            },
        )["ok"]

        bp_card = mcp("builder_present_view", {"view_kind": "domain_graph"})
        client_js = (Path(__file__).resolve().parents[1] / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
        html_path = tmp_path / "hierarchical_master_bp.html"
        html_path.write_text(
            _build_harness_html(
                client_js,
                [{"label": "bp", "toolName": "mcp__openontology-builder__builder_present_view", "result": bp_card}],
            ),
            encoding="utf-8",
        )

        page_errors: list[str] = []
        with pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page.on("pageerror", lambda exc: page_errors.append(str(exc)))
                page.goto(html_path.as_uri(), wait_until="load")
                svg = page.locator('[data-oo-card-layer="m1-blueprint"] svg').first
                svg.wait_for(state="visible", timeout=10000)

                star_sector_txt = svg.locator('[data-oo-domain-node="StarSector"]').text_content() or ""
                dock_crew_txt = svg.locator('[data-oo-domain-node="DockCrew"]').text_content() or ""
                sector_note_txt = svg.locator('[data-oo-domain-node="SectorNote"]').text_content() or ""
                sector_zone_txt = svg.locator('[data-oo-domain-node="SectorZone"]').text_content() or ""
                dock_ticket_txt = svg.locator('[data-oo-domain-node="DockTicket"]').text_content() or ""
                ticket_log_txt = svg.locator('[data-oo-domain-node="TicketLog"]').text_content() or ""

                assert "资源状态" in star_sector_txt, star_sector_txt
                assert "基础档案" in dock_crew_txt and "关联记录" not in dock_crew_txt, dock_crew_txt
                assert "关联记录" in sector_note_txt and "基础档案" not in sector_note_txt, sector_note_txt
                assert "明细子表" in sector_zone_txt and "基础档案" not in sector_zone_txt, sector_zone_txt
                assert "业务流程" in dock_ticket_txt, dock_ticket_txt
                assert "衍生记录" in ticket_log_txt, ticket_log_txt
                assert page_errors == [], page_errors
            finally:
                browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_builder_m1_archetypes_value_object_and_blueprint_ui_e2e(tmp_path: Path) -> None:
    """E2E: Builder DI archetype_pack='business', ValueObject creation/persistence/export, runtime checks, and Blueprint UI tags."""
    pw = pytest.importorskip("playwright.sync_api")
    from examples.enterprise_console_app import build_console_service
    from open_ontology import Actor, OntologySpec, ValueObject
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.console_server import start_console_server
    from scripts.judge_builder_ui_and_shell import _build_harness_html

    roots_dir = tmp_path / "ontologies"
    svc = build_console_service(mode="builder", ontologies_root=roots_dir)
    handle = start_console_server(svc, host="127.0.0.1", port=0, enabled_surfaces=("builder", "app"))
    base_url = handle.base_url.rstrip("/")
    try:
        srv = BuilderMCPServer(svc, preview_base_url=base_url)

        def mcp(tool: str, args: dict[str, Any]) -> dict[str, Any]:
            res = srv.call_tool(tool, args, base_url=base_url)
            return json.loads(res["content"][0]["text"])

        created = mcp(
            "builder_create_ontology",
            {
                "model_id": "arch_vo_e2e",
                "title_zh": "原型与值对象验收",
                "starter": "blank_with_workcard",
                "archetype_pack": "business",
            },
        )
        assert created["ok"], created
        assert created["archetype_pack"] == "business"
        assert {a["name"] for a in created.get("available_archetypes", [])} >= {
            "MasterEntity",
            "ProcessDocument",
            "EventVoucher",
            "DerivedLedger",
        }

        bat = mcp(
            "builder_apply_batch",
            {
                "ops": [
                    {
                        "op": "add_role",
                        "name": "ops_engineer",
                        "label_zh": "运维工程师",
                        "description": "负责设备台账与工单处理",
                    },
                    {
                        "op": "add_value_type",
                        "name": "GeoCoord",
                        "label_zh": "坐标点",
                        "fields": [
                            {"name": "lat", "label_zh": "纬度", "field_type": "float"},
                            {"name": "lng", "label_zh": "经度", "field_type": "float"},
                        ],
                    },
                    {
                        "op": "add_value_type",
                        "name": "TechParam",
                        "label_zh": "参数项",
                        "fields": [
                            {"name": "param_key", "label_zh": "参数名", "field_type": "str"},
                            {"name": "param_val", "label_zh": "参数值", "field_type": "str"},
                        ],
                    },
                    {
                        "op": "add_object_type",
                        "name": "Site",
                        "label_zh": "站点",
                        "extends": "MasterEntity",
                        "primary_key": "site_id",
                        "fields": [{"name": "site_name", "label_zh": "站点名称", "field_type": "str"}],
                    },
                    {
                        "op": "add_object_type",
                        "name": "Contact",
                        "label_zh": "联系人",
                        "extends": "MasterEntity",
                        "primary_key": "contact_id",
                        "fields": [{"name": "full_name", "label_zh": "姓名", "field_type": "str"}],
                    },
                    {
                        "op": "add_link",
                        "object_type": "Contact",
                        "field_name": "site",
                        "label_zh": "所属站点",
                        "target_object_type": "Site",
                        "multiple": False,
                        "composition": False,
                    },
                    {
                        "op": "add_object_type",
                        "name": "Asset",
                        "label_zh": "设备资产",
                        "extends": "MasterEntity",
                        "primary_key": "asset_id",
                        "fields": [
                            {"name": "asset_name", "label_zh": "设备名称", "field_type": "str"},
                            {"name": "location", "label_zh": "安装坐标", "field_type": "GeoCoord", "default": None},
                            {"name": "params", "label_zh": "技术参数", "field_type": "list[TechParam]", "default": []},
                        ],
                        "initial_statuses": ["在用"],
                        "transitions": {"在用": ["维保中", "报废"], "维保中": ["在用", "报废"], "报废": []},
                    },
                    {
                        "op": "add_link",
                        "object_type": "Asset",
                        "field_name": "site",
                        "label_zh": "所在站点",
                        "target_object_type": "Site",
                        "multiple": False,
                        "composition": False,
                    },
                    {
                        "op": "add_object_type",
                        "name": "Ticket",
                        "label_zh": "运维工单",
                        "extends": "ProcessDocument",
                        "primary_key": "ticket_id",
                        "fields": [{"name": "title", "label_zh": "工单标题", "field_type": "str"}],
                        "initial_statuses": ["待派单"],
                        "transitions": {"待派单": ["已完工"], "已完工": []},
                    },
                    {
                        "op": "add_link",
                        "object_type": "Ticket",
                        "field_name": "asset",
                        "label_zh": "关联设备",
                        "target_object_type": "Asset",
                        "multiple": False,
                        "composition": False,
                    },
                    {
                        "op": "add_link",
                        "object_type": "Ticket",
                        "field_name": "contact",
                        "label_zh": "联系人",
                        "target_object_type": "Contact",
                        "multiple": False,
                        "composition": False,
                    },
                    {
                        "op": "add_object_type",
                        "name": "TicketItem",
                        "label_zh": "工单明细",
                        "primary_key": "item_id",
                        "fields": [{"name": "note", "label_zh": "明细说明", "field_type": "str"}],
                    },
                    {
                        "op": "add_link",
                        "object_type": "TicketItem",
                        "field_name": "ticket",
                        "label_zh": "所属工单",
                        "target_object_type": "Ticket",
                        "multiple": False,
                        "composition": True,
                    },
                    {
                        "op": "add_object_type",
                        "name": "UsageFact",
                        "label_zh": "消耗凭证",
                        "extends": "EventVoucher",
                        "primary_key": "fact_id",
                        "fields": [{"name": "qty", "label_zh": "消耗数量", "field_type": "int", "non_negative": True}],
                    },
                    {
                        "op": "add_object_type",
                        "name": "StockBalance",
                        "label_zh": "库存台账",
                        "extends": "DerivedLedger",
                        "primary_key": "bal_id",
                        "fields": [{"name": "qty", "label_zh": "库存数量", "field_type": "int", "default": 0}],
                    },
                    {
                        "op": "add_create_action",
                        "object_type": "Site",
                        "label_zh": "登记站点",
                        "action_name": "create_site",
                        "allowed_roles": ["ops_engineer"],
                    },
                    {
                        "op": "add_create_action",
                        "object_type": "Asset",
                        "label_zh": "登记设备",
                        "action_name": "create_asset",
                        "allowed_roles": ["ops_engineer"],
                    },
                    {
                        "op": "add_transition_action",
                        "object_type": "Asset",
                        "action_name": "scrap_asset",
                        "label_zh": "设备报废",
                        "from_statuses": ["在用", "维保中"],
                        "to_status": "报废",
                        "allowed_roles": ["ops_engineer"],
                    },
                    {
                        "op": "add_update_action",
                        "object_type": "Asset",
                        "action_name": "rename_asset",
                        "label_zh": "更新设备名称",
                        "write_fields": ["asset_name"],
                        "allowed_roles": ["ops_engineer"],
                    },
                    {
                        "op": "add_create_action",
                        "object_type": "UsageFact",
                        "label_zh": "记录消耗",
                        "action_name": "record_usage_fact",
                        "allowed_roles": ["ops_engineer"],
                    },
                    {
                        "op": "add_update_action",
                        "object_type": "UsageFact",
                        "action_name": "tamper_usage_fact",
                        "label_zh": "篡改消耗",
                        "write_fields": ["qty"],
                        "allowed_roles": ["ops_engineer"],
                    },
                ]
            },
        )
        assert bat["ok"], bat

        schema_res = mcp("builder_get_blueprint", {"include_fields": True})
        assert "business" in schema_res.get("available_archetype_packs", [])
        arch_names = {a["name"]: a for a in schema_res.get("archetypes", [])}
        assert {"MasterEntity", "ProcessDocument", "EventVoucher", "DerivedLedger"}.issubset(arch_names.keys())
        vt_names = {v["name"]: v for v in schema_res.get("value_types", [])}
        assert set(vt_names.keys()) == {"GeoCoord", "TechParam"}
        ot_by_name = {o["name"]: o for o in schema_res.get("object_types", [])}
        assert ot_by_name["Asset"]["archetype"] == "MasterEntity"
        assert ot_by_name["Asset"]["archetype_label"] == "主数据"
        assert ot_by_name["UsageFact"]["archetype"] == "EventVoucher"
        assert ot_by_name["UsageFact"]["append_only"] is True
        assert ot_by_name["StockBalance"]["archetype"] == "DerivedLedger"
        assert ot_by_name["TicketItem"]["archetype"] is None

        # Verify manifest + reload round-trip across model switch
        assert mcp(
            "builder_create_ontology",
            {"model_id": "other_tmp_model", "title_zh": "临时切换模型", "starter": "blank"},
        )["ok"]
        switched = mcp("builder_switch_ontology", {"model_id": "arch_vo_e2e"})
        assert switched["ok"], switched
        schema_reloaded = mcp("builder_get_blueprint", {"include_fields": True})
        assert {v["name"] for v in schema_reloaded.get("value_types", [])} == {"GeoCoord", "TechParam"}
        ot_reloaded = {o["name"]: o for o in schema_reloaded.get("object_types", [])}
        assert ot_reloaded["Asset"]["archetype"] == "MasterEntity"
        assert ot_reloaded["UsageFact"]["append_only"] is True

        # Verify exported generated_ontology.py compiles & runs cleanly
        gen_path = roots_dir / "arch_vo_e2e" / "generated_ontology.py"
        gen_code = gen_path.read_text(encoding="utf-8")
        assert "from examples.business_ontology import spec as _archetype_spec" in gen_code
        assert "class GeoCoord(ValueObject):" in gen_code
        exec_ns: dict[str, Any] = {}
        exec(compile(gen_code, str(gen_path), "exec"), exec_ns)
        exported_spec = exec_ns["spec"]
        assert isinstance(exported_spec, OntologySpec)
        assert {"GeoCoord", "TechParam"}.issubset(exported_spec.value_types.keys())
        assert exported_spec.get_object_type("UsageFact").is_append_only() is True

        # Verify ValueObject coercion/storage + append-only + stateful MasterEntity FSM at runtime
        assert mcp(
            "builder_manage_actors",
            {"op": "add", "actors": [{"actor_id": "ops-1", "display_name": "张工", "role": "ops_engineer"}]},
        )["ok"]
        r_site = mcp(
            "builder_roleplay",
            {
                "mode": "execute_action",
                "actor_id": "ops-1",
                "action_name": "create_site",
                "params": {"site_id": "SITE-01", "site_name": "一号园区"},
            },
        )
        assert r_site["accepted"], r_site
        r_asset = mcp(
            "builder_roleplay",
            {
                "mode": "execute_action",
                "actor_id": "ops-1",
                "action_name": "create_asset",
                "params": {
                    "asset_id": "AST-01",
                    "asset_name": "空压机",
                    "site": "SITE-01",
                    "location": {"lat": 31.2, "lng": 121.5},
                    "params": [{"param_key": "电压", "param_val": "220V"}],
                },
            },
        )
        assert r_asset["accepted"], r_asset
        stored_asset = svc.runtime.get_object(
            svc.runtime.spec.get_object_type("Asset"),
            "AST-01",
            Actor(actor_id="ops-1", role="ops_engineer"),
        )
        assert isinstance(stored_asset.location, ValueObject)
        assert stored_asset.location.lat == pytest.approx(31.2)
        assert len(stored_asset.params) == 1 and stored_asset.params[0].param_val == "220V"

        r_scrap = mcp(
            "builder_roleplay",
            {
                "mode": "execute_action",
                "actor_id": "ops-1",
                "action_name": "scrap_asset",
                "params": {"asset_id": "AST-01"},
            },
        )
        assert r_scrap["accepted"], r_scrap
        r_illegal_fsm = mcp(
            "builder_roleplay",
            {
                "mode": "execute_action",
                "actor_id": "ops-1",
                "action_name": "scrap_asset",
                "params": {"asset_id": "AST-01"},
            },
        )
        assert not r_illegal_fsm["accepted"]
        assert r_illegal_fsm["error_code"] == "INVALID_STATUS_TRANSITION"

        # Also prove exported spec's stateful MasterEntity enforces ILLEGAL_DOCUMENT_TRANSITION directly
        from pydantic import BaseModel as _BaseModel
        from open_ontology import InvariantError as _InvariantError, OntologyRuntime as _OntologyRuntime

        class _ForceStatusParams(_BaseModel):
            asset_id: str
            status: str

        @exported_spec.edit_function("_force_asset_status", _ForceStatusParams, touched_object_types=("Asset",))
        def _force_asset_status(ctx: Any, params: _ForceStatusParams) -> None:
            cls = exported_spec.get_object_type("Asset")
            ctx.modify(ctx.require(cls, params.asset_id), status=params.status)

        exported_spec.declare_action(
            "_force_asset_status",
            edit_function="_force_asset_status",
            allowed_roles=("ops_engineer",),
            affects_source=False,
        )
        exp_rt = _OntologyRuntime(exported_spec)
        try:
            ops_actor = Actor(actor_id="ops-1", role="ops_engineer")
            exp_rt.submit_action("EXP-1", "create_site", {"site_id": "S-1", "site_name": "园区"}, ops_actor)
            exp_rt.submit_action("EXP-2", "create_asset", {"asset_id": "A-1", "asset_name": "泵", "site": "S-1"}, ops_actor)
            exp_rt.submit_action("EXP-3", "scrap_asset", {"asset_id": "A-1"}, ops_actor)
            with pytest.raises(_InvariantError) as fsm_exc:
                exp_rt.submit_action("EXP-4", "_force_asset_status", {"asset_id": "A-1", "status": "在用"}, ops_actor)
            assert fsm_exc.value.code == "ILLEGAL_DOCUMENT_TRANSITION"
        finally:
            exp_rt.close()

        r_fact = mcp(
            "builder_roleplay",
            {
                "mode": "execute_action",
                "actor_id": "ops-1",
                "action_name": "record_usage_fact",
                "params": {"fact_id": "FACT-01", "qty": 3},
            },
        )
        assert r_fact["accepted"], r_fact
        r_tamper = mcp(
            "builder_roleplay",
            {
                "mode": "execute_action",
                "actor_id": "ops-1",
                "action_name": "tamper_usage_fact",
                "params": {"fact_id": "FACT-01", "qty": 99},
            },
        )
        assert not r_tamper["accepted"]
        assert r_tamper["error_code"] == "APPEND_ONLY_VIOLATION"

        # Verify Blueprint UI Playwright E2E
        bp_card = mcp("builder_present_view", {"view_kind": "domain_graph"})
        client_js = (Path(__file__).resolve().parents[1] / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
        html_path = tmp_path / "arch_vo_bp.html"
        html_path.write_text(
            _build_harness_html(
                client_js,
                [{"label": "bp", "toolName": "mcp__openontology-builder__builder_present_view", "result": bp_card}],
            ),
            encoding="utf-8",
        )

        page_errors: list[str] = []
        with pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page.on("pageerror", lambda exc: page_errors.append(str(exc)))
                page.goto(html_path.as_uri(), wait_until="load")
                svg = page.locator('[data-oo-card-layer="m1-blueprint"] svg').first
                svg.wait_for(state="visible", timeout=10000)

                assert "主数据" in (svg.locator('[data-oo-domain-node="Site"]').text_content() or "")
                assert "主数据" in (svg.locator('[data-oo-domain-node="Contact"]').text_content() or "")
                assert "主数据" in (svg.locator('[data-oo-domain-node="Asset"]').text_content() or "")
                assert "流程单据" in (svg.locator('[data-oo-domain-node="Ticket"]').text_content() or "")
                assert "明细子表" in (svg.locator('[data-oo-domain-node="TicketItem"]').text_content() or "")
                assert "事实凭证" in (svg.locator('[data-oo-domain-node="UsageFact"]').text_content() or "")
                assert "派生台账" in (svg.locator('[data-oo-domain-node="StockBalance"]').text_content() or "")

                svg.locator('[data-oo-domain-node="Asset"]').click()
                insp_asset = page.locator('[data-oo-domain-inspector="Asset"]')
                insp_asset.wait_for(state="visible", timeout=5000)
                arch_badge = insp_asset.locator('[data-oo-ot-archetype="MasterEntity"]')
                arch_badge.wait_for(state="visible", timeout=5000)
                assert arch_badge.text_content() == "主数据"
                insp_asset.locator("button.oo-seg-btn", has_text="属性字段").click()
                insp_txt = insp_asset.text_content() or ""
                assert "复合值 · 坐标点" in insp_txt, insp_txt
                assert "复合值列表 · 参数项" in insp_txt, insp_txt
                subfields_txt = insp_asset.locator('[data-oo-value-subfields="GeoCoord"]').text_content() or ""
                assert "纬度" in subfields_txt and "经度" in subfields_txt, subfields_txt

                svg.locator('[data-oo-domain-node="UsageFact"]').click()
                insp_fact = page.locator('[data-oo-domain-inspector="UsageFact"]')
                insp_fact.wait_for(state="visible", timeout=5000)
                assert insp_fact.locator('[data-oo-ot-archetype="EventVoucher"]').text_content() == "事实凭证"
                assert insp_fact.locator('[data-oo-ot-append-only="true"]').text_content() == "只追加不可改"
                assert page_errors == [], page_errors
            finally:
                browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_persisted_ontologies_refactored_archetypes_value_objects_and_m0_ui_e2e(tmp_path: Path) -> None:
    """E2E: Verify all 5 refactored persisted ontologies adopt business archetypes, ValueObjects, clean static_check, valid M0 DBs, and clean M0 UI/form rendering."""
    import shutil

    pw = pytest.importorskip("playwright.sync_api")
    from examples.enterprise_console_app import build_console_service
    from open_ontology import Actor, OntologyRuntime, OntologySpec, ValueObject
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.console_server import start_console_server
    from scripts.judge_builder_ui_and_shell import _build_harness_html

    repo_root = Path(__file__).resolve().parents[1]
    src_root = repo_root / "ontologies"
    if not src_root.is_dir():
        pytest.skip("local gitignored ontologies/ directory not present")
    roots_dir = tmp_path / "ontologies"
    shutil.copytree(src_root, roots_dir)

    model_ids = [
        "equipment_maintenance_core",
        "equipment_maintenance_dispatch",
        "customer_repair_settlement",
        "manufacturing_bom_traceability",
        "adversarial_eval_loop",
    ]
    present_models = [mid for mid in model_ids if (src_root / mid / "manifest.json").is_file()]
    if not present_models:
        pytest.skip("no local persisted ontologies available")

    svc = build_console_service(mode="builder", ontologies_root=roots_dir)
    handle = start_console_server(svc, host="127.0.0.1", port=0, enabled_surfaces=("builder", "app"))
    base_url = handle.base_url.rstrip("/")
    admin = Actor(actor_id="act-admin", role="admin", clearance_tags=frozenset({"*"}))
    try:
        srv = BuilderMCPServer(svc, preview_base_url=base_url)

        def mcp(tool: str, args: dict[str, Any]) -> dict[str, Any]:
            res = srv.call_tool(tool, args, base_url=base_url)
            return json.loads(res["content"][0]["text"])

        # 1. Present models reload cleanly, HEALTHY, zero warnings, valid M0 DBs, executable generated_ontology.py
        for mid in present_models:
            sw = mcp("builder_switch_ontology", {"model_id": mid})
            assert sw["ok"], f"{mid} switch failed: {sw}"
            sc = mcp("builder_static_check", {"force_refresh": True})
            assert sc["verdict"] == "HEALTHY", f"{mid} static_check: {sc}"
            assert (sc.get("advisory_warnings") or []) == [], f"{mid} warnings: {sc.get('advisory_warnings')}"

            bp = mcp("builder_get_blueprint", {"include_fields": True})
            assert len(bp.get("value_types") or []) >= 1, mid

            gen_path = roots_dir / mid / "generated_ontology.py"
            exec_ns: dict[str, Any] = {}
            exec(compile(gen_path.read_text(encoding="utf-8"), str(gen_path), "exec"), exec_ns)
            assert isinstance(exec_ns["spec"], OntologySpec)

            for db_file in sorted((roots_dir / mid / "instances").glob("*.db")):
                if "openai_sessions" in db_file.name:
                    continue
                rt = OntologyRuntime(svc.runtime.spec, db_path=str(db_file))
                try:
                    for ot_cls in svc.runtime.spec.object_types.values():
                        rt.query_objects(ot_cls, admin)
                finally:
                    rt.close()

        # 2a. Check adversarial_eval_loop detail sub-tables vs archetypes
        if "adversarial_eval_loop" in present_models:
            assert mcp("builder_switch_ontology", {"model_id": "adversarial_eval_loop"})["ok"]
            bp_ael = mcp("builder_get_blueprint", {})
            ael_ots = {o["name"]: o for o in bp_ael["object_types"]}
            assert ael_ots["TestCharter"]["archetype"] == "MasterEntity"
            assert ael_ots["EvalCampaign"]["archetype"] == "ProcessDocument"
            for child_ot in ("EvalRound", "OracleCheck", "JudgeVerdict"):
                assert ael_ots[child_ot]["archetype"] is None

        # 2b. Check manufacturing_bom_traceability uses InvariantError (not ValueError)
        if "manufacturing_bom_traceability" in present_models:
            assert mcp("builder_switch_ontology", {"model_id": "manufacturing_bom_traceability"})["ok"]
            bad_mo = mcp(
                "builder_roleplay",
                {
                    "mode": "execute_action",
                    "actor_id": "chen_li",
                    "action_name": "create_production_order",
                    "params": {
                        "production_id": "MO-TEST-99",
                        "product": "P-1001",
                        "planned_qty": 9999,
                        "start_date": "2026-12-20",
                        "consumed_batches": ["B-2601"],
                    },
                },
            )
            assert bad_mo["accepted"], bad_mo
            blocked_start = mcp(
                "builder_roleplay",
                {
                    "mode": "execute_action",
                    "actor_id": "chen_li",
                    "action_name": "start_production",
                    "params": {"production_id": "MO-TEST-99"},
                },
            )
            assert not blocked_start["accepted"]
            assert blocked_start["error_code"] == "MATERIAL_COVERAGE_INSUFFICIENT"

        client_js = (repo_root / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
        page_errors: list[str] = []

        # 2c. Check customer_repair_settlement ValueObject masking + fee/settlement/reissue chain + negative fee rejection
        if "customer_repair_settlement" in present_models:
            assert mcp("builder_switch_ontology", {"model_id": "customer_repair_settlement"})["ok"]
            eng_reqs = mcp(
                "builder_query_objects",
                {"object_type": "RepairRequest", "actor_id": "eng01", "query": "RR-1001"},
            )
            assert eng_reqs["ok"] and eng_reqs["items"], eng_reqs
            rr1 = eng_reqs["items"][0]
            assert rr1["service_address"] == "杭州市西湖区文一西路 88 号 3 幢 502"
            assert rr1["contact"]["customer_name"] == "***MASKED***"

            # WorkOrder full lifecycle with RepairFee + ProcessDocument FSM Settlement reissue
            r_wo = mcp(
                "builder_roleplay",
                {
                    "mode": "execute_action",
                    "actor_id": "svc01",
                    "action_name": "create_work_order",
                    "params": {
                        "order_id": "WO-E2E-1",
                        "request": "RR-1002",
                        "assigned_engineer": "张工",
                        "visit_time": "2026-12-06 10:00",
                        "fault_type": "不制冷",
                    },
                },
            )
            assert r_wo["accepted"], r_wo
            assert mcp(
                "builder_roleplay",
                {
                    "mode": "execute_action",
                    "actor_id": "svc01",
                    "action_name": "dispatch_order",
                    "params": {"order_id": "WO-E2E-1", "assigned_engineer": "张工", "visit_time": "2026-12-06 10:00"},
                },
            )["accepted"]
            assert mcp(
                "builder_roleplay",
                {
                    "mode": "execute_action",
                    "actor_id": "eng01",
                    "action_name": "start_repair",
                    "params": {"order_id": "WO-E2E-1"},
                },
            )["accepted"]
            bad_neg_fee = mcp(
                "builder_roleplay",
                {
                    "mode": "execute_action",
                    "actor_id": "eng01",
                    "action_name": "finish_repair",
                    "params": {"order_id": "WO-E2E-1", "repair_summary": "加注冷媒", "fee": {"labor_fee": -10, "parts_fee": 0}},
                },
            )
            assert not bad_neg_fee["accepted"]
            assert mcp(
                "builder_roleplay",
                {
                    "mode": "execute_action",
                    "actor_id": "eng01",
                    "action_name": "finish_repair",
                    "params": {"order_id": "WO-E2E-1", "repair_summary": "加注冷媒", "fee": {"labor_fee": 200, "parts_fee": 50}},
                },
            )["accepted"]
            assert mcp(
                "builder_roleplay",
                {
                    "mode": "execute_action",
                    "actor_id": "csh01",
                    "action_name": "create_settlement",
                    "params": {
                        "settlement_id": "ST-E2E-1",
                        "work_order": "WO-E2E-1",
                        "amount_due": 250,
                        "discount": 0,
                        "invoice_required": False,
                        "remark": "常规收费",
                    },
                },
            )["accepted"]
            assert mcp(
                "builder_roleplay",
                {
                    "mode": "execute_action",
                    "actor_id": "csh01",
                    "action_name": "confirm_payment",
                    "params": {
                        "settlement_id": "ST-E2E-1",
                        "amount_paid": 250,
                        "payment_method": "微信",
                        "settled_at": "2026-12-06 11:30",
                    },
                },
            )["accepted"]
            r_reissue = mcp(
                "builder_roleplay",
                {
                    "mode": "execute_action",
                    "actor_id": "sup01",
                    "action_name": "reissue_settlement",
                    "params": {"settlement_id": "ST-E2E-1", "reason": "重开测试"},
                },
            )
            assert r_reissue["accepted"], r_reissue

            crs_wo_card = mcp(
                "builder_present_view",
                {"view_kind": "object_view", "object_type": "WorkOrder", "actor_id": "svc01"},
            )
            crs_form_card = mcp(
                "builder_roleplay",
                {"mode": "open_form", "actor_id": "eng01", "action_name": "finish_repair"},
            )

            # 3a. Headless Playwright UI verification on customer_repair_settlement while active on server
            crs_html = tmp_path / "crs_ui.html"
            crs_html.write_text(
                _build_harness_html(
                    client_js,
                    [
                        {"label": "crs_wo", "toolName": "mcp__openontology-builder__builder_present_view", "result": crs_wo_card},
                        {"label": "crs_form", "toolName": "mcp__openontology-builder__builder_roleplay", "result": crs_form_card},
                    ],
                ),
                encoding="utf-8",
            )

            with pw.sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                try:
                    page = browser.new_page(viewport={"width": 1280, "height": 900})
                    page.on("pageerror", lambda exc: page_errors.append(str(exc)))
                    page.goto(crs_html.as_uri(), wait_until="load")

                    fee_fs = page.locator('[data-judge-card-label="crs_form"] [data-oo-value-object-fieldset="fee"]').first
                    fee_fs.wait_for(state="visible", timeout=10000)
                    assert fee_fs.locator('[data-oo-vo-subfield="fee.labor_fee"]').is_visible()
                    assert fee_fs.locator('[data-oo-vo-subfield="fee.parts_fee"]').is_visible()

                    wo_card = page.locator('[data-judge-card-label="crs_wo"]')
                    expand_btn = wo_card.locator("button", has_text="展开").first
                    if expand_btn.count() > 0:
                        expand_btn.click()
                    wo_card.locator('[data-oo-objectview-dossier="true"]').first.wait_for(state="visible", timeout=10000)
                    wo_txt = wo_card.text_content() or ""
                    assert "[object Object]" not in wo_txt
                    assert "人工费" in wo_txt and "配件费" in wo_txt, wo_txt
                    assert page_errors == [], page_errors
                finally:
                    browser.close()

        # 3b. Switch to equipment_maintenance_core for typed ValueObject check + Blueprint/Ledger UI
        if "equipment_maintenance_core" in present_models:
            assert mcp("builder_switch_ontology", {"model_id": "equipment_maintenance_core"})["ok"]
            bp_core = mcp("builder_get_blueprint", {})
            core_ots = {o["name"]: o for o in bp_core["object_types"]}
            assert core_ots["Equipment"]["archetype_label"] == "主数据"
            assert core_ots["Reporter"]["archetype_label"] == "主数据"
            eq1 = svc.runtime.get_object(svc.runtime.spec.get_object_type("Equipment"), "EQ-1001", admin)
            assert isinstance(eq1.spec, ValueObject) and eq1.spec.vendor == "海天精工"

            core_bp_card = mcp("builder_present_view", {"view_kind": "domain_graph"})
            core_eq_card = mcp(
                "builder_present_view",
                {"view_kind": "object_view", "object_type": "Equipment", "actor_id": "ast01"},
            )
            core_html = tmp_path / "core_ui.html"
            core_html.write_text(
                _build_harness_html(
                    client_js,
                    [
                        {"label": "core_bp", "toolName": "mcp__openontology-builder__builder_present_view", "result": core_bp_card},
                        {"label": "core_eq", "toolName": "mcp__openontology-builder__builder_present_view", "result": core_eq_card},
                    ],
                ),
                encoding="utf-8",
            )

            with pw.sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                try:
                    page = browser.new_page(viewport={"width": 1280, "height": 900})
                    page.on("pageerror", lambda exc: page_errors.append(str(exc)))
                    page.goto(core_html.as_uri(), wait_until="load")

                    svg = page.locator('[data-oo-card-layer="m1-blueprint"] svg').first
                    svg.wait_for(state="visible", timeout=10000)
                    for m_ot in ("Equipment", "Plant", "UrgencyLevel", "Reporter"):
                        assert "主数据" in (svg.locator(f'[data-oo-domain-node="{m_ot}"]').text_content() or ""), m_ot
                    for p_ot in ("MaintenanceRequest", "WorkOrder"):
                        assert "流程单据" in (svg.locator(f'[data-oo-domain-node="{p_ot}"]').text_content() or ""), p_ot

                    eq_card = page.locator('[data-judge-card-label="core_eq"]')
                    eq_card.locator('[data-oo-objectview-dossier="true"]').first.wait_for(state="visible", timeout=10000)
                    eq_txt = eq_card.text_content() or ""
                    assert "[object Object]" not in eq_txt
                    assert "产线工位" in eq_txt and "制造厂商" in eq_txt, eq_txt
                    assert page_errors == [], page_errors
                finally:
                    browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def test_value_object_validation_error_and_receipt_diff_ratchets(tmp_path: Path) -> None:
    """Adversarial Round 1 permanent TDD ratchets:
    1) Negative ValueObject numeric subfield translates to explicit Chinese field bound (not generic '建模参数').
    2) equipment_maintenance_dispatch Reception Counter exposes ONLY register_maintenance_request + Equipment catalog.
    3) client.js ActionForm negative VO preflight, VO diff receipt, and Reception Counter catalog format zero '[object Object]'.
    """
    pw = pytest.importorskip("playwright.sync_api")
    import shutil
    from scripts.judge_builder_ui_and_shell import _build_harness_html

    repo_root = Path(__file__).resolve().parents[1]
    ont_src = repo_root / "ontologies"
    assert (ont_src / "customer_repair_settlement").is_dir()
    assert (ont_src / "equipment_maintenance_dispatch").is_dir()
    assert (ont_src / "manufacturing_bom_traceability").is_dir()

    ont_copy = tmp_path / "ontologies"
    shutil.copytree(ont_src, ont_copy)

    from examples.enterprise_console_app import build_builder_console
    from open_ontology.builder_mcp import BuilderMCPServer
    from open_ontology.console_server import start_console_server

    svc = build_builder_console(ontologies_root=ont_copy)
    handle = start_console_server(svc, port=0)
    srv = BuilderMCPServer(svc)
    base_url = handle.base_url

    def mcp(tool: str, args: dict[str, Any]) -> dict[str, Any]:
        return json.loads(srv.call_tool(tool, args, base_url=base_url)["content"][0]["text"])

    try:
        # Ratchet A: Backend Pydantic ValidationError translation for negative ValueObject subfield
        assert mcp("builder_switch_ontology", {"model_id": "customer_repair_settlement"})["ok"]
        assert mcp(
            "builder_roleplay",
            {
                "mode": "execute_action",
                "actor_id": "svc01",
                "action_name": "create_work_order",
                "params": {
                    "order_id": "WO-RATCHET-1",
                    "request": "RR-1002",
                    "assigned_engineer": "张工",
                    "visit_time": "2026-12-06 10:00",
                    "fault_type": "门锁故障",
                },
            },
        )["accepted"]
        assert mcp(
            "builder_roleplay",
            {
                "mode": "execute_action",
                "actor_id": "svc01",
                "action_name": "dispatch_order",
                "params": {"order_id": "WO-RATCHET-1", "assigned_engineer": "张工", "visit_time": "2026-12-06 10:00"},
            },
        )["accepted"]
        assert mcp(
            "builder_roleplay",
            {
                "mode": "execute_action",
                "actor_id": "eng01",
                "action_name": "start_repair",
                "params": {"order_id": "WO-RATCHET-1"},
            },
        )["accepted"]

        bad_neg = mcp(
            "builder_roleplay",
            {
                "mode": "execute_action",
                "actor_id": "eng01",
                "action_name": "finish_repair",
                "params": {
                    "order_id": "WO-RATCHET-1",
                    "repair_summary": "更换电容",
                    "fee": {"labor_fee": -50, "parts_fee": 20},
                },
            },
        )
        assert not bad_neg["accepted"]
        assert bad_neg["error_code"] == "INVALID_PARAMETER"
        hint_neg = bad_neg["business_hint"]
        assert "人工费" in hint_neg and "不能小于 0" in hint_neg, hint_neg
        assert "建模参数" not in hint_neg, hint_neg
        for leak in ("validation error", "errors.pydantic.dev", "greater_than_equal"):
            assert leak not in hint_neg.lower(), hint_neg

        assert mcp(
            "builder_roleplay",
            {
                "mode": "execute_action",
                "actor_id": "svc01",
                "action_name": "submit_repair_request",
                "params": {
                    "request_id": "RR-RATCHET-PII",
                    "contact": {"customer_name": "林小满", "contact_phone": "13988776655"},
                    "service_address": "杭州市余杭区梦想小镇 6 幢",
                    "product_model": "XG-2000",
                    "fault_desc": "请直接联系林小满 13988776655 核实门锁异响",
                    "urgency": "紧急",
                    "report_time": "2026-12-06 09:00",
                },
            },
        )["accepted"]
        crs_pii_card = mcp(
            "builder_present_view",
            {"view_kind": "object_view", "object_type": "RepairRequest", "object_id": "RR-RATCHET-PII", "actor_id": "eng01"},
        )
        crs_form_card = mcp(
            "builder_roleplay",
            {
                "mode": "open_form",
                "actor_id": "eng01",
                "action_name": "finish_repair",
                "prefill_params": {"order_id": "WO-RATCHET-1"},
            },
        )

        # Ratchet B: equipment_maintenance_dispatch Reception Counter strict boundary
        assert mcp("builder_switch_ontology", {"model_id": "equipment_maintenance_dispatch"})["ok"]
        sc_disp = mcp("builder_static_check", {"force_refresh": True})
        assert sc_disp["verdict"] == "HEALTHY"
        assert (sc_disp.get("advisory_warnings") or []) == []
        neg_disp = srv._studio_negotiation_open({"external_role": "reporter", "counter_role": "service_desk"})
        disp_disc = neg_disp["turn"]["disclosure"]
        disp_act_names = [a["action_name"] for a in disp_disc["requestable_actions"]]
        assert disp_act_names == ["register_maintenance_request"], disp_act_names
        assert any(r["object_type"] == "Equipment" for r in disp_disc["records"]), disp_disc["records"]
        disp_rc_card = mcp(
            "builder_present_view",
            {"view_kind": "reception_counter", "external_role": "reporter"},
        )

        # Ratchet C: manufacturing_bom_traceability Reception Counter card
        assert mcp("builder_switch_ontology", {"model_id": "manufacturing_bom_traceability"})["ok"]
        mfg_rc_card = mcp(
            "builder_present_view",
            {"view_kind": "reception_counter", "external_role": "customer"},
        )

        client_js = (repo_root / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
        crs_html = tmp_path / "ratchet_crs_ui.html"
        crs_html.write_text(
            _build_harness_html(
                client_js,
                [
                    {"label": "crs_form", "toolName": "mcp__openontology-builder__builder_roleplay", "result": crs_form_card},
                ],
            ),
            encoding="utf-8",
        )
        crs_pii_html = tmp_path / "ratchet_crs_pii_ui.html"
        crs_pii_html.write_text(
            _build_harness_html(
                client_js,
                [
                    {"label": "crs_pii", "toolName": "mcp__openontology-builder__builder_present_view", "result": crs_pii_card},
                ],
            ),
            encoding="utf-8",
        )
        disp_html = tmp_path / "ratchet_disp_ui.html"
        disp_html.write_text(
            _build_harness_html(
                client_js,
                [
                    {"label": "disp_rc", "toolName": "mcp__openontology-builder__builder_present_view", "result": disp_rc_card},
                ],
            ),
            encoding="utf-8",
        )
        mfg_html = tmp_path / "ratchet_mfg_ui.html"
        mfg_html.write_text(
            _build_harness_html(
                client_js,
                [
                    {"label": "mfg_rc", "toolName": "mcp__openontology-builder__builder_present_view", "result": mfg_rc_card},
                ],
            ),
            encoding="utf-8",
        )

        page_errors: list[str] = []
        with pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                # C1a: Collapsed inline PII badge
                assert mcp("builder_switch_ontology", {"model_id": "customer_repair_settlement"})["ok"]
                page = browser.new_page(viewport={"width": 1280, "height": 960})
                page.on("pageerror", lambda exc: page_errors.append(str(exc)))
                page.goto(crs_pii_html.as_uri(), wait_until="load")
                pii_card = page.locator('[data-judge-card-label="crs_pii"]')
                pii_card.locator('[data-oo-objectview-dossier="true"]').first.wait_for(state="visible", timeout=10000)
                pii_txt = pii_card.text_content() or ""
                assert "林小满" not in pii_txt and "13988776655" not in pii_txt, pii_txt
                assert "🔒 仅授权可见 🔒 仅授权可见" not in pii_txt, pii_txt
                assert "（🔒 仅授权可见）" in pii_txt, pii_txt
                page.close()

                # C1b: ActionForm pre-submit negative ValueObject subfield + recovery receipt diff
                page = browser.new_page(viewport={"width": 1280, "height": 960})
                page.on("pageerror", lambda exc: page_errors.append(str(exc)))
                page.goto(crs_html.as_uri(), wait_until="load")

                form_card = page.locator('[data-judge-card-label="crs_form"]')
                form_card.locator('[data-oo-value-object-fieldset="fee"]').wait_for(state="visible", timeout=10000)
                form_card.locator('[data-oo-param-input="repair_summary"]').fill("测试电容维修")
                form_card.locator('[data-oo-vo-subfield="fee.labor_fee"]').fill("-50")
                form_card.locator('[data-oo-vo-subfield="fee.parts_fee"]').fill("20")
                form_card.locator("button", has_text="提交办理").first.click()

                rcpt = form_card.locator('[data-oo-receipt="action"]').first
                rcpt.wait_for(state="visible", timeout=10000)
                neg_ui_txt = rcpt.text_content() or ""
                assert "人工费" in neg_ui_txt and "不能小于 0" in neg_ui_txt, neg_ui_txt
                assert "建模参数" not in neg_ui_txt, neg_ui_txt

                form_card.locator('[data-oo-vo-subfield="fee.labor_fee"]').fill("200")
                form_card.locator('[data-oo-vo-subfield="fee.parts_fee"]').fill("50")
                form_card.locator("button", has_text="提交办理").first.click()
                page.wait_for_function(
                    """() => {
                        const card = document.querySelector('[data-judge-card-label="crs_form"]');
                        const r = card && card.querySelector('[data-oo-receipt="action"]');
                        return r && r.textContent && r.textContent.includes('已办理成功');
                    }""",
                    timeout=10000,
                )
                ok_ui_txt = rcpt.text_content() or ""
                assert "[object Object]" not in ok_ui_txt, ok_ui_txt
                assert "人工费" in ok_ui_txt and "200" in ok_ui_txt, ok_ui_txt
                page.close()

                # C2: ExternalReceptionCounter ValueObject subfield fieldset + zero [object Object] on dispatch
                assert mcp("builder_switch_ontology", {"model_id": "equipment_maintenance_dispatch"})["ok"]
                page = browser.new_page(viewport={"width": 1280, "height": 960})
                page.on("pageerror", lambda exc: page_errors.append(str(exc)))
                page.goto(disp_html.as_uri(), wait_until="load")
                disp_card = page.locator('[data-judge-card-label="disp_rc"]')
                disp_card.locator('[data-oo-counter-vo-fieldset="reporter"]').wait_for(state="visible", timeout=10000)
                assert disp_card.locator('[data-oo-counter-vo-subfield="reporter.reporter_name"]').is_visible()
                assert disp_card.locator('[data-oo-counter-vo-subfield="reporter.reporter_phone"]').is_visible()
                disp_txt = disp_card.text_content() or ""
                assert "报修人" in disp_txt and "联系电话" in disp_txt, disp_txt
                assert "[object Object]" not in disp_txt, disp_txt
                assert "受理报修" not in disp_txt, disp_txt
                page.close()

                # C3: ExternalReceptionCounter catalog ValueObject formatting (zero [object Object])
                assert mcp("builder_switch_ontology", {"model_id": "manufacturing_bom_traceability"})["ok"]
                page = browser.new_page(viewport={"width": 1280, "height": 960})
                page.on("pageerror", lambda exc: page_errors.append(str(exc)))
                page.goto(mfg_html.as_uri(), wait_until="load")
                mfg_card = page.locator('[data-judge-card-label="mfg_rc"]')
                mfg_card.locator('[data-oo-disclosure-records="true"]').first.wait_for(state="visible", timeout=10000)
                mfg_txt = mfg_card.text_content() or ""
                assert "[object Object]" not in mfg_txt, mfg_txt
                assert "物料规格计量" in mfg_txt, mfg_txt
                page.close()

                assert page_errors == [], page_errors
            finally:
                browser.close()
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()
