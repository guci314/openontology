"""验收测试：Agent 代理人类作为价值函数，在符号反事实空间（fork()）推演与闭环执行。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from examples.agent_value_mcts_demo import (
    CEO_LONG_TERM_CHARTER,
    CFO_CASHFLOW_CHARTER,
    DISPATCHER,
    VALUE_CRITIC_ACTOR,
    AgentProxyValueFunction,
    CallableAgentValueBackend,
    CharterRubricBackend,
    build_crisis_world,
    crisis_candidate_generator,
    initial_snapshot_data,
    main,
    run_closed_loop_agent_mpc,
    run_comparison_experiment,
)
from open_ontology import (
    ClosedLoopMPCController,
    InvariantError,
    MPC_GOAL_REACHED,
    OntologyMCTSPlanner,
    PermissionDeniedError,
    state_fingerprint,
)


def test_symbolic_world_model_enforces_cold_chain_and_exclusivity_invariants() -> None:
    world = build_crisis_world()
    try:
        with pytest.raises(InvariantError) as exc_cold:
            world.submit_action(
                "INV-1",
                "dispatch_truck",
                {"order_id": "ORD-2-ICU", "truck_id": "TRK-STD"},
                DISPATCHER,
            )
        assert exc_cold.value.code == "COLD_CHAIN_SPEC_VIOLATION"

        world.submit_action(
            "OK-1",
            "dispatch_truck",
            {"order_id": "ORD-2-ICU", "truck_id": "TRK-CRYO"},
            DISPATCHER,
        )
        with pytest.raises(InvariantError) as exc_dup:
            world.submit_action(
                "INV-2",
                "dispatch_truck",
                {"order_id": "ORD-1-LUX", "truck_id": "TRK-CRYO"},
                DISPATCHER,
            )
        assert exc_dup.value.code == "TRUCK_UNAVAILABLE"
    finally:
        world.close()


def test_value_critic_actor_is_strictly_read_only_and_column_masked() -> None:
    world = build_crisis_world()
    try:
        critic = AgentProxyValueFunction(
            charter=CEO_LONG_TERM_CHARTER,
            backend=CharterRubricBackend(),
        )
        report = critic.inspect_via_osdk(world)
        for row in report["unfulfilled_orders"]:
            assert row["internal_rebate_secret"] == "***REDACTED***"

        # 代理价值评估角色严禁直接执行写动作
        with pytest.raises(PermissionDeniedError):
            world.submit_action(
                "FORBIDDEN-WRITE",
                "defer_order",
                {"order_id": "ORD-1-LUX"},
                VALUE_CRITIC_ACTOR,
            )
    finally:
        world.close()


def test_book_profit_vs_delegated_agent_charters_select_distinct_optimal_futures() -> None:
    res = run_comparison_experiment(backend=CharterRubricBackend(), simulations=60)
    assert res["world_untouched_during_search"] is True

    # 1. 硬编码财务算术函数贪图 +49,300 账面最高利润，牺牲 ICU 救命血浆单
    book = res["book_regime"]
    assert book.best_plan_labels == [
        "ORD-1-LUX->TRK-CRYO",
        "ORD-2-ICU->DEFER",
        "ORD-3-STRAT->TRK-STD",
    ]
    assert book.book_profit == 49300.0
    assert book.pruned_illegal_nodes > 0

    # 2. 长期主义 CEO 宪章：第 0 步两车空闲时主动暂缓医美高毛利单，保住救命血浆 + 1200 万战略续约
    ceo = res["ceo_regime"]
    assert ceo.best_plan_labels == [
        "ORD-1-LUX->DEFER",
        "ORD-2-ICU->TRK-CRYO",
        "ORD-3-STRAT->TRK-STD",
    ]
    assert ceo.book_profit == 25300.0
    assert ceo.agent_evaluations <= 10
    assert ceo.cache_hits >= 50

    # 3. 现金流救急 CFO 宪章：零业务代码改动，自动切换为保救命血浆 + 保 32,300 元现结净现金流
    cfo = res["cfo_regime"]
    assert cfo.best_plan_labels == [
        "ORD-1-LUX->TRK-STD",
        "ORD-2-ICU->TRK-CRYO",
        "ORD-3-STRAT->DEFER",
    ]
    assert cfo.net_cash_inflow == 32300.0
    assert cfo.agent_evaluations <= 10
    assert cfo.cache_hits >= 50


def test_custom_llm_agent_callback_drives_counterfactual_mcts_with_memoization() -> None:
    """模拟外部 LLM Agent 读取定性 strategic_context 返回 JSON 评分，验证缓存与零污染。"""
    llm_calls: list[dict[str, Any]] = []

    def mock_llm_critic(charter: str, outcome: dict[str, Any]) -> dict[str, Any]:
        llm_calls.append({"charter": charter, "outcome": outcome})
        dispatched_ids = {r["order_id"] for r in outcome["dispatched_orders"]}
        # 自定义委托人偏好：要求同时保住医院 ICU 与医美现结客户关系
        if "ORD-2-ICU" not in dispatched_ids:
            return {"score": -95.0, "rationale": "LLM Critic: 危重患儿抢救血浆断供，否决"}
        if "ORD-1-LUX" in dispatched_ids:
            return {"score": 88.0, "rationale": "LLM Critic: 兼顾医疗底线与高现金流医美订单"}
        if "ORD-3-STRAT" in dispatched_ids:
            return {"score": 60.0, "rationale": "LLM Critic: 保住医疗与战略单，但现金流偏弱"}
        return {"score": 10.0, "rationale": "LLM Critic: 运力浪费"}

    world = build_crisis_world()
    fp_before = state_fingerprint(world)
    try:
        critic = AgentProxyValueFunction(
            charter="自定义混合偏好宪章",
            backend=CallableAgentValueBackend(mock_llm_critic, name="mock-llm-v1"),
        )
        with OntologyMCTSPlanner(
            world,
            DISPATCHER,
            candidate_generator=crisis_candidate_generator,
            value_fn=critic,
            simulations=50,
            value_scale=100.0,
            max_steps=3,
        ) as planner:
            plan = planner.search()

        assert plan.best_plan_labels == [
            "ORD-1-LUX->TRK-STD",
            "ORD-2-ICU->TRK-CRYO",
            "ORD-3-STRAT->DEFER",
        ]
        # 50 次树搜索模拟中，每个唯一反事实终局最多调用 1 次外部 LLM
        assert len(llm_calls) == critic.agent_evaluations
        assert 1 <= len(llm_calls) <= 10
        assert critic.cache_hits == 50 - len(llm_calls) + 1  # +1 来自 _replay_value
        assert state_fingerprint(world) == fp_before
    finally:
        world.close()


def test_closed_loop_mpc_stages_intentions_and_reconciles_external_phenomenon() -> None:
    mpc_res, settled, critic = run_closed_loop_agent_mpc(
        charter=CEO_LONG_TERM_CHARTER,
        backend=CharterRubricBackend(),
        simulations=40,
    )
    assert mpc_res.status == MPC_GOAL_REACHED
    assert mpc_res.goal_reached is True
    assert mpc_res.steps_committed == 3
    assert mpc_res.replans_used == 0
    assert [s.action_type for s in mpc_res.trajectory] == [
        "defer_order",
        "dispatch_truck",
        "dispatch_truck",
    ]
    dispatched_map = {
        r["order_id"]: r["truck_id"] for r in settled["dispatched_orders"]
    }
    assert dispatched_map == {
        "ORD-2-ICU": "TRK-CRYO",
        "ORD-3-STRAT": "TRK-STD",
    }
    assert critic.agent_evaluations > 0


def test_closed_loop_mpc_replans_when_external_world_rejects_staged_intention() -> None:
    """当外部世界发生意外扰动（如 TRK-STD 临时故障未能派车），经现象回读发现失配并在线重规划。"""
    external_world = initial_snapshot_data()
    trucks_by_id = {t["truck_id"]: t for t in external_world["ColdChainTruck"]}
    orders_by_id = {o["order_id"]: o for o in external_world["CrisisOrder"]}
    injected_fault_once = {"done": False}

    def act_with_external_disturbance(move: dict[str, Any]) -> None:
        action_type = move["action_type"]
        params = move["params"]
        order = orders_by_id[params["order_id"]]
        if (
            action_type == "dispatch_truck"
            and params["truck_id"] == "TRK-STD"
            and not injected_fault_once["done"]
        ):
            # 模拟外生扰动：外租冷藏车 TRK-STD 临时抛锚变为不可用，外部现场拒绝该次派车！
            injected_fault_once["done"] = True
            trucks_by_id["TRK-STD"]["status"] = "dispatched"
            return
        if action_type == "dispatch_truck":
            truck = trucks_by_id[params["truck_id"]]
            order["status"] = "dispatched"
            order["assigned_truck"] = truck["truck_id"]
            truck["status"] = "dispatched"
        elif action_type == "defer_order":
            order["status"] = "deferred"
            order["assigned_truck"] = None

    def observe_external() -> dict[str, list[dict[str, Any]]]:
        return json.loads(json.dumps(external_world))

    world = build_crisis_world()
    critic = AgentProxyValueFunction(
        charter=CEO_LONG_TERM_CHARTER,
        backend=CharterRubricBackend(),
    )
    try:
        controller = ClosedLoopMPCController(
            world,
            DISPATCHER,
            goal_fn="all_orders_decided",
            candidate_generator=crisis_candidate_generator,
            value_fn=critic,
            simulations=40,
            value_scale=100.0,
            horizon=3,
            act_fn=act_with_external_disturbance,
            observe_fn=observe_external,
            max_steps=6,
            max_replans=2,
        )
        res = controller.run()
        assert res.status == MPC_GOAL_REACHED
        assert res.replans_used == 1
        assert res.snapshots_refreshed == 1
        # 重规划后保住了 ORD-2-ICU 救命血浆，并将失去 TRK-STD 的 ORD-3-STRAT 干净收口为 deferred
        orders = {
            o.order_id: o
            for o in world.query_objects("CrisisOrder", actor=DISPATCHER)
        }
        assert orders["ORD-2-ICU"].status == "dispatched"
        assert orders["ORD-2-ICU"].assigned_truck == "TRK-CRYO"
        assert orders["ORD-3-STRAT"].status == "deferred"
    finally:
        world.close()


def test_cli_main_runs_cleanly_in_offline_mode() -> None:
    rc = main(["--offline", "--simulations", "30"])
    assert rc == 0
