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

        # Ratchet #6: Localized proposal summary uses Chinese object label without raw StarBerth:ID@v1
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
        assert "星港泊位 SB-201" in t_prop.proposal.summary_text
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
                assert "李明远（D001）" in rc.locator('[data-oo-counter-proposal="true"]').inner_text()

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



