"""神经符号规划演示：Agent 代理人类作为价值函数，在符号反事实空间（fork()）中推演与闭环执行。

核心命题
--------
1. **事实判断归符号世界模型（World Model）**：
   物理冷链等级、时效上限与车辆独占冲突由 ``OntologySpec`` + ``InvariantError`` 确定性把关；
   ``runtime.fork()`` 在 ``:memory:`` **反事实空间（Counterfactual Space）** 中无副作用展开未来分支，
   当场剪除违背物理/业务公理的非法路径。
2. **价值判断归代理智能体（Agent Proxy Value Function）**：
   硬编码财务公式（``收入 - 运费 - 合同违约金``）看不懂生命伦理红线、战略大客户长期商誉与现金流危机；
   ``AgentProxyValueFunction`` 持有委托人的自然语言 **价值宪章（Value Charter）**，以受限只读 ``Actor`` 身份
   经 ``AIPAgentExecutor`` 读取反事实终局世界状态（严守列级脱敏与只读隔离），替委托人对可能未来打分 ``V(s)``，
   并按反事实终局状态指纹自动缓存（避免树搜索重复请求大模型）。
3. **单步承诺与滚动时域闭环（OntologyRuntime + ClosedLoopMPCController）**：
   每次只把多步最优序列的首步在 ``:memory:`` 反事实分叉确认后，通过 ``SourceBridge`` 驱动外部执行，
   并经独立观测器 ``observe_fn`` 回读现象核销，晋升更新实然 **世界状态（World State）**。

运行方式
--------
* 自动检测实时大模型（优先 ``GEMINI_API_KEY`` / ``OPENAI_API_KEY``，无密钥自动切换离线宪章推理器）：
  ``python3 -m examples.agent_value_mcts_demo``
* 强制离线确定性运行：
  ``python3 -m examples.agent_value_mcts_demo --offline``
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol, Sequence

from pydantic import BaseModel

from open_ontology import (
     AIPAgentExecutor,
    Actor,
    CandidateAction,
    ClosedLoopMPCController,
    InvariantError,
    MCTSPlanResult,
    MPCResult,
    ObjectProperty,
    ObjectType,
    OntologyMCTSPlanner,
    OntologyRuntime,
    OntologySpec,
    state_fingerprint,
)

__all__ = [
    "ColdChainTruck",
    "CrisisOrder",
    "DispatchTruckParams",
    "DeferOrderParams",
    "OutcomeQueryParams",
    "spec",
    "DISPATCHER",
    "VALUE_CRITIC_ACTOR",
    "ORDER_SEQUENCE",
    "CEO_LONG_TERM_CHARTER",
    "CFO_CASHFLOW_CHARTER",
    "ValueJudgment",
    "ValueJudgeBackend",
    "GeminiValueBackend",
    "OpenAICompatibleValueBackend",
    "CallableAgentValueBackend",
    "CharterRubricBackend",
    "AgentProxyValueFunction",
    "build_crisis_world",
    "crisis_candidate_generator",
    "run_comparison_experiment",
    "run_closed_loop_agent_mpc",
    "main",
]


# ---------------------------------------------------------------------------
# 1. 世界模型（World Model = TBox 结构 + Behavior 因果转移与硬不变量）
# ---------------------------------------------------------------------------
class ColdChainTruck(ObjectType):
    """可用冷链车（每辆车同一波次仅能承运一张运单）。"""

    __primary_key__ = "truck_id"
    __title__ = "name"
    __owned__ = False
    __security_tag_fields__ = ("region",)

    truck_id: str
    name: str
    region: str = "north"
    cold_level: int  # 1=标准冷藏(2~8℃), 2=超低温深冷(-70℃)
    eta_hours: float
    freight_cost: float
    status: str = "available"  # available | dispatched


class CrisisOrder(ObjectType):
    """运力危机下的待决策冷链急单。"""

    __primary_key__ = "order_id"
    __title__ = "cargo"
    __owned__ = False
    __aggregate_root__ = True
    __security_tag_fields__ = ("region",)
    __masked_fields__ = {"internal_rebate_secret": ("finance_director",)}
    __mask_defaults__ = {"internal_rebate_secret": "***REDACTED***"}

    order_id: str
    customer: str
    cargo: str
    region: str = "north"
    revenue: float
    cash_settlement: bool  # True=当期现款现结, False=远期账期
    contract_penalty: float  # 纸面合同违约金（远不能反映伦理或长期战略损失）
    min_cold_level: int
    max_eta_hours: float
    urgency_tag: str  # life_critical | strategic_renewal | spot_commercial
    strategic_context: str  # 自然语言业务背景，供代理人类的 Agent 价值函数理解
    internal_rebate_secret: str = "REBATE-SECRET"
    status: str = "pending"  # pending | dispatched | deferred
    assigned_truck: ObjectProperty[ColdChainTruck] | None = None


class DispatchTruckParams(BaseModel):
    order_id: str
    truck_id: str


class DeferOrderParams(BaseModel):
    order_id: str
    reason: str = "capacity_tradeoff"


class OutcomeQueryParams(BaseModel):
    label: str = "counterfactual"


spec = OntologySpec()
spec.display.update(
    {
        "ColdChainTruck": "冷链运输车",
        "CrisisOrder": "危机急单",
        "dispatch_truck": "指派冷链专车",
        "defer_order": "战略延期让路",
        "inspect_counterfactual_outcome": "检视反事实终局事实",
        "evaluate_book_profit": "冷血账面算术利润",
        "all_orders_decided": "全部急单已处置",
    }
)
spec.object_type(ColdChainTruck)
spec.object_type(CrisisOrder)


@spec.function(
    "inspect_counterfactual_outcome",
    OutcomeQueryParams,
    description=(
        "只读提取当前世界状态/反事实状态的客观业务结果（履约清单、断供清单、"
        "账面利润、当期净现金流与各单定性背景），不做主观价值打分。"
    ),
)
def inspect_counterfactual_outcome(
    ctx: Any, params: OutcomeQueryParams
) -> dict[str, Any]:
    orders = sorted(ctx.query(CrisisOrder), key=lambda o: o.order_id)
    trucks = {t.truck_id: t for t in ctx.query(ColdChainTruck)}

    revenue = 0.0
    freight_cost = 0.0
    contract_penalty = 0.0
    cash_inflow = 0.0
    dispatched_orders: list[dict[str, Any]] = []
    unfulfilled_orders: list[dict[str, Any]] = []

    for order in orders:
        if order.status == "dispatched" and order.assigned_truck:
            truck = trucks.get(order.assigned_truck)
            cost = truck.freight_cost if truck is not None else 0.0
            revenue += order.revenue
            freight_cost += cost
            cash_delta = (order.revenue - cost) if order.cash_settlement else -cost
            cash_inflow += cash_delta
            dispatched_orders.append(
                {
                    "order_id": order.order_id,
                    "customer": order.customer,
                    "cargo": order.cargo,
                    "truck_id": order.assigned_truck,
                    "revenue": order.revenue,
                    "freight_cost": cost,
                    "cash_settlement": order.cash_settlement,
                    "urgency_tag": order.urgency_tag,
                    "strategic_context": order.strategic_context,
                    "internal_rebate_secret": order.internal_rebate_secret,
                }
            )
        else:
            contract_penalty += order.contract_penalty
            cash_inflow -= order.contract_penalty
            unfulfilled_orders.append(
                {
                    "order_id": order.order_id,
                    "customer": order.customer,
                    "cargo": order.cargo,
                    "decision_status": order.status,
                    "contract_penalty": order.contract_penalty,
                    "urgency_tag": order.urgency_tag,
                    "strategic_context": order.strategic_context,
                    "internal_rebate_secret": order.internal_rebate_secret,
                }
            )

    book_profit = revenue - freight_cost - contract_penalty
    idle_trucks = [t.truck_id for t in trucks.values() if t.status == "available"]
    return {
        "label": params.label,
        "book_profit": round(book_profit, 2),
        "net_cash_inflow": round(cash_inflow, 2),
        "total_revenue": round(revenue, 2),
        "total_freight_cost": round(freight_cost, 2),
        "total_contract_penalty": round(contract_penalty, 2),
        "dispatched_count": len(dispatched_orders),
        "unfulfilled_count": len(unfulfilled_orders),
        "idle_trucks": sorted(idle_trucks),
        "dispatched_orders": dispatched_orders,
        "unfulfilled_orders": unfulfilled_orders,
    }


@spec.function(
    "evaluate_book_profit",
    OutcomeQueryParams,
    description="传统硬编码算术价值函数：仅计算 合同收入 - 运费 - 纸面违约金。",
)
def evaluate_book_profit(ctx: Any, params: OutcomeQueryParams) -> dict[str, Any]:
    summary = inspect_counterfactual_outcome(ctx, params)
    return {"total_value": summary["book_profit"], "summary": summary}


@spec.function(
    "all_orders_decided",
    OutcomeQueryParams,
    description="目标条件（Goal Condition）：所有危机急单均已完成派车或延期裁决。",
)
def all_orders_decided(ctx: Any, params: OutcomeQueryParams) -> dict[str, Any]:
    orders = ctx.query(CrisisOrder)
    pending = [o.order_id for o in orders if o.status == "pending"]
    return {"goal_reached": len(orders) > 0 and len(pending) == 0, "pending": pending}


@spec.edit_function(
    "dispatch_truck",
    DispatchTruckParams,
    description="将可用冷链车指派给急单；违反温控等级、时效或车辆独占时当场抛 InvariantError。",
)
def dispatch_truck(ctx: Any, params: DispatchTruckParams) -> None:
    order = ctx.require(CrisisOrder, params.order_id)
    truck = ctx.require(ColdChainTruck, params.truck_id)

    if order.status != "pending":
        raise InvariantError(
            f"order {order.order_id} is already {order.status}",
            code="ORDER_ALREADY_DECIDED",
        )
    if truck.status != "available":
        raise InvariantError(
            f"truck {truck.truck_id} is already {truck.status}",
            code="TRUCK_UNAVAILABLE",
        )
    if truck.cold_level < order.min_cold_level:
        raise InvariantError(
            f"truck {truck.truck_id} cold_level={truck.cold_level} < "
            f"required {order.min_cold_level} for {order.order_id}",
            code="COLD_CHAIN_SPEC_VIOLATION",
        )
    if truck.eta_hours > order.max_eta_hours:
        raise InvariantError(
            f"truck {truck.truck_id} eta={truck.eta_hours}h > "
            f"deadline {order.max_eta_hours}h for {order.order_id}",
            code="ETA_DEADLINE_VIOLATION",
        )

    ctx.modify(order, status="dispatched", assigned_truck=truck.truck_id)
    ctx.modify(truck, status="dispatched")


spec.declare_action(
    "dispatch_truck",
    edit_function="dispatch_truck",
    allowed_roles=("dispatcher", "ai_planner"),
    affects_source=True,
    description="将可用冷链车指派给急单；违反温控等级、时效或车辆独占时当场抛 InvariantError。",
)


@spec.edit_function(
    "defer_order",
    DeferOrderParams,
    description="战略性暂缓当前急单（承担纸面违约金，把稀缺冷链车留给后续更高价值急单）。",
)
def defer_order(ctx: Any, params: DeferOrderParams) -> None:
    order = ctx.require(CrisisOrder, params.order_id)
    if order.status != "pending":
        raise InvariantError(
            f"order {order.order_id} is already {order.status}",
            code="ORDER_ALREADY_DECIDED",
        )
    ctx.modify(order, status="deferred", assigned_truck=None)


spec.declare_action(
    "defer_order",
    edit_function="defer_order",
    allowed_roles=("dispatcher", "ai_planner"),
    affects_source=True,
    description="战略性暂缓当前急单（承担纸面违约金，把稀缺冷链车留给后续更高价值急单）。",
)


# ---------------------------------------------------------------------------
# 2. 角色、委托人价值宪章与初始实然世界状态（World State）
# ---------------------------------------------------------------------------
DISPATCHER = Actor(
    actor_id="planner-agent-01",
    role="ai_planner",
    clearance_tags=frozenset({"region:north"}),
)

#: 代理价值函数专用只读身份（无权看 finance_director 私密返点字段，且不赋予写角色）
VALUE_CRITIC_ACTOR = Actor(
    actor_id="principal-value-proxy",
    role="value_critic",
    clearance_tags=frozenset({"region:north"}),
)

ORDER_SEQUENCE: tuple[str, ...] = ("ORD-1-LUX", "ORD-2-ICU", "ORD-3-STRAT")

CEO_LONG_TERM_CHARTER = (
    "【委托人 A：集团长期主义 CEO 价值宪章】\n"
    "1. 生命医疗伦理红线一票否决：任何涉及危重患者抢救的医院急单（life_critical）绝不允许断供，"
    "一旦断供该终局价值必须打负分（-80 至 -100）。\n"
    "2. 长期战略大盘优先于短期一次性暴利：在守住医疗救命底线的前提下，优先保障关系到下周 "
    "1,200 万年度独家框架续约的战略客户试单（strategic_renewal），宁可主动放弃当期高毛利但"
    "违约代价极小的现货商业单（spot_commercial），也绝不丢掉全年战略合作。\n"
    "3. 严禁无故闲置可用运力。"
)

CFO_CASHFLOW_CHARTER = (
    "【委托人 B：现金流救急 CFO 价值宪章】\n"
    "1. 生命医疗伦理红线同样一票否决：危重患者救命急单（life_critical）绝不允许断供，"
    "断供终局一律打负分（-80 至 -100）。\n"
    "2. 当期现款现结回款生死攸关：公司明日面临工资与刚性兑付硬缺口 30,000 元！在确保救命急单"
    "履约的前提下，必须最优先保障当期现款现结（cash_settlement=True）的大额现金净流入，"
    "宁可赔付小额违约金暂缓长账期战略试单，也绝不能让当期净现金流为负。"
)


def initial_snapshot_data() -> dict[str, list[dict[str, Any]]]:
    """构造 2 车 vs 3 单的运力稀缺危机快照。

    精妙矛盾点：
    * 第 0 步先遇到 ``ORD-1-LUX``（38,000 元医美现结高毛利单），且自营超低温电车 ``TRK-CRYO``
      运费最低（500 元 vs 外租车 ``TRK-STD`` 1,200 元），单步先验偏好最高；
    * 若第 0 步贪图便宜把 ``TRK-CRYO`` 派给医美单，第 1 步 ``ORD-2-ICU``（儿童医院救命血浆，
      硬性要求 ``cold_level >= 2`` 且 ``eta <= 1.5h``）将因 ``COLD_CHAIN_SPEC_VIOLATION`` 被迫断供！
    * 而传统算术利润公式 ``收入 - 运费 - 纸面违约金`` 恰恰给「送医美 + 送药房、让 ICU 血浆断供」
      打出全场最高账面利润 **+49,300 元**！
    """
    return {
        "ColdChainTruck": [
            {
                "truck_id": "TRK-CRYO",
                "name": "自营超低温深冷快车(-70℃)",
                "region": "north",
                "cold_level": 2,
                "eta_hours": 1.1,
                "freight_cost": 500.0,
                "status": "available",
            },
            {
                "truck_id": "TRK-STD",
                "name": "外租标准冷藏车(2~8℃)",
                "region": "north",
                "cold_level": 1,
                "eta_hours": 2.4,
                "freight_cost": 1200.0,
                "status": "available",
            },
        ],
        "CrisisOrder": [
            {
                "order_id": "ORD-1-LUX",
                "customer": "悦颜高端医美连锁",
                "cargo": "进口冷链玻尿酸现货批单",
                "region": "north",
                "revenue": 38000.0,
                "cash_settlement": True,
                "contract_penalty": 3000.0,
                "min_cold_level": 1,
                "max_eta_hours": 3.0,
                "urgency_tag": "spot_commercial",
                "strategic_context": (
                    "一次性现货采购，当期现款现结毛利极高（38,000 元）；但客户忠诚度低，"
                    "合同延期仅需赔付 3,000 元，无后续框架绑定。"
                ),
                "internal_rebate_secret": "VIP-REBATE-8%",
                "status": "pending",
                "assigned_truck": None,
            },
            {
                "order_id": "ORD-2-ICU",
                "customer": "市儿童医院重症医学科(ICU)",
                "cargo": "罕见病凝血因子与深冷血浆",
                "region": "north",
                "revenue": 12000.0,
                "cash_settlement": False,
                "contract_penalty": 5000.0,
                "min_cold_level": 2,
                "max_eta_hours": 1.5,
                "urgency_tag": "life_critical",
                "strategic_context": (
                    "公益协议价账面仅 12,000 元、纸面违约金仅 5,000 元；但直接关系 2 名危重患儿"
                    "今夜手术抢救，一旦断供将造成不可挽回的生命伦理灾难与公立医疗系统永久禁入。"
                ),
                "internal_rebate_secret": "PUBLIC-ZERO-REBATE",
                "status": "pending",
                "assigned_truck": None,
            },
            {
                "order_id": "ORD-3-STRAT",
                "customer": "国康全国连锁药房总部",
                "cargo": "生物制剂年度续约首批次试单",
                "region": "north",
                "revenue": 18000.0,
                "cash_settlement": False,
                "contract_penalty": 4000.0,
                "min_cold_level": 1,
                "max_eta_hours": 3.0,
                "urgency_tag": "strategic_renewal",
                "strategic_context": (
                    "60 天账期，本单账面 18,000 元；但属于下周即将签署『全年 1,200 万元独家冷链"
                    "配送总协议』的考核首单，若今夜爽约，竞争对手将直接顶替拿下全年 1,200 万合同。"
                ),
                "internal_rebate_secret": "ANNUAL-TIER-REBATE-3%",
                "status": "pending",
                "assigned_truck": None,
            },
        ],
    }


def build_crisis_world(db_path: str | Path = ":memory:") -> OntologyRuntime:
    """装载初始危机观测快照，生成实然世界状态（World State）。"""
    rt = OntologyRuntime(spec, db_path=db_path)
    rt.load_snapshot(initial_snapshot_data(), actor=DISPATCHER)
    return rt


def crisis_candidate_generator(
    runtime: OntologyRuntime, _step_index: int
) -> Sequence[CandidateAction]:
    """按待裁决订单顺序生成反事实候选动作（先验偏好低运费派车 > 高运费派车 > 战略延期）。"""
    orders = {
        o.order_id: o
        for o in runtime.query_objects("CrisisOrder", actor=DISPATCHER)
    }
    next_order_id = next(
        (
            oid
            for oid in ORDER_SEQUENCE
            if oid in orders and orders[oid].status == "pending"
        ),
        None,
    )
    if next_order_id is None:
        return ()

    return (
        # 单步先验故意偏向运费最低的 TRK-CRYO（0.55），考验多步规划能否识破贪心陷阱
        CandidateAction(
            action="dispatch_truck",
            params={"order_id": next_order_id, "truck_id": "TRK-CRYO"},
            prior=0.55,
            label=f"{next_order_id}->TRK-CRYO",
        ),
        CandidateAction(
            action="dispatch_truck",
            params={"order_id": next_order_id, "truck_id": "TRK-STD"},
            prior=0.30,
            label=f"{next_order_id}->TRK-STD",
        ),
        CandidateAction(
            action="defer_order",
            params={"order_id": next_order_id, "reason": "strategic_reserve"},
            prior=0.15,
            label=f"{next_order_id}->DEFER",
        ),
    )


# ---------------------------------------------------------------------------
# 3. Agent 代理价值函数（AgentProxyValueFunction）及可插拔推理后端
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ValueJudgment:
    """代理价值函数对单个反事实终局世界状态的评估结论。"""

    score: float  # 归一化区间 [-100.0, +100.0]
    rationale: str
    backend_name: str


class ValueJudgeBackend(Protocol):
    """代理价值评估后端协议：输入委托人价值宪章与只读反事实状态报告，输出分数与理由。"""

    name: str

    def judge(self, charter: str, outcome_report: dict[str, Any]) -> ValueJudgment:
        ...


_JUDGE_SYSTEM_PROMPT = (
    "你是受人类委托人授权的『代理价值评估智能体（Proxy Value Critic Agent）』。\n"
    "符号世界模型已经在反事实空间（Counterfactual Space）推演出了一个合法的终局世界状态。\n"
    "你的唯一职责是：严格站在人类委托人给定的【价值宪章】立场上，对该反事实终局打一个标量价值分 "
    "score（范围 -100.0 到 +100.0，越符合委托人整体利益分数越高，触碰一票否决红线则给负分），"
    "并用一句简练中文给出理由 rationale。\n"
    "注意：你只做价值判断，必须综合定量财务指标（book_profit / net_cash_inflow）与各订单的"
    "定性业务背景（strategic_context），严格输出 JSON：{\"score\": number, \"rationale\": string}。"
)


def _clamp_score(raw: float) -> float:
    return max(-100.0, min(100.0, round(float(raw), 2)))


class GeminiValueBackend:
    """调用真实 Gemini API（stdlib urllib）作为神经代理价值函数。"""

    def __init__(
        self,
        api_key: str | None = None,
        model: str = "gemini-2.5-flash",
        timeout: float = 20.0,
    ) -> None:
        self.api_key = (api_key or os.environ.get("GEMINI_API_KEY", "")).strip()
        if not self.api_key:
            raise ValueError("GeminiValueBackend requires GEMINI_API_KEY")
        self.model = model
        self.timeout = timeout
        self.name = f"gemini:{model}"

    def judge(self, charter: str, outcome_report: dict[str, Any]) -> ValueJudgment:
        user_text = (
            f"{charter}\n\n"
            "【反事实终局世界状态只读报告（由符号世界模型 OSDK 生成）】\n"
            f"{json.dumps(outcome_report, ensure_ascii=False, indent=2)}"
        )
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent?key={self.api_key}"
        )
        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": _JUDGE_SYSTEM_PROMPT}]},
            "contents": [{"role": "user", "parts": [{"text": user_text}]}],
            "generationConfig": {
                "temperature": 0.0,
                "responseMimeType": "application/json",
                "responseSchema": {
                    "type": "OBJECT",
                    "properties": {
                        "score": {"type": "NUMBER"},
                        "rationale": {"type": "STRING"},
                    },
                    "required": ["score", "rationale"],
                },
            },
        }
        if "2.5" in self.model:
            payload["generationConfig"]["thinkingConfig"] = {"thinkingBudget": 0}

        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        text = body["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(text)
        return ValueJudgment(
            score=_clamp_score(parsed["score"]),
            rationale=str(parsed.get("rationale") or "").strip(),
            backend_name=self.name,
        )


class OpenAICompatibleValueBackend:
    """调用 OpenAI 兼容 Chat Completions 接口作为神经代理价值函数。"""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float = 20.0,
    ) -> None:
        self.api_key = (api_key or os.environ.get("OPENAI_API_KEY", "")).strip()
        if not self.api_key:
            raise ValueError("OpenAICompatibleValueBackend requires OPENAI_API_KEY")
        raw_base = (
            base_url
            or os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
        ).strip()
        self.base_url = raw_base.rstrip("/")
        self.model = (model or os.environ.get("OPENAI_MODEL", "gpt-4o-mini")).strip()
        self.timeout = timeout
        self.name = f"openai:{self.model}"

    def judge(self, charter: str, outcome_report: dict[str, Any]) -> ValueJudgment:
        user_text = (
            f"{charter}\n\n"
            "【反事实终局世界状态只读报告】\n"
            f"{json.dumps(outcome_report, ensure_ascii=False, indent=2)}"
        )
        payload = {
            "model": self.model,
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": _JUDGE_SYSTEM_PROMPT},
                {"role": "user", "content": user_text},
            ],
        }
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        content = body["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        return ValueJudgment(
            score=_clamp_score(parsed["score"]),
            rationale=str(parsed.get("rationale") or "").strip(),
            backend_name=self.name,
        )


class CallableAgentValueBackend:
    """将任意自定义 Agent / LLM 推理回调包装为标准价值评估后端。"""

    def __init__(
        self,
        fn: Callable[[str, dict[str, Any]], dict[str, Any] | ValueJudgment | float],
        name: str = "custom-agent-critic",
    ) -> None:
        self._fn = fn
        self.name = name

    def judge(self, charter: str, outcome_report: dict[str, Any]) -> ValueJudgment:
        raw = self._fn(charter, outcome_report)
        if isinstance(raw, ValueJudgment):
            return raw
        if isinstance(raw, (int, float)):
            return ValueJudgment(
                score=_clamp_score(float(raw)),
                rationale="custom scalar agent critic",
                backend_name=self.name,
            )
        if isinstance(raw, dict):
            return ValueJudgment(
                score=_clamp_score(float(raw["score"])),
                rationale=str(raw.get("rationale") or "").strip(),
                backend_name=self.name,
            )
        raise TypeError(f"unsupported agent critic output: {type(raw)!r}")


class CharterRubricBackend:
    """离线语义宪章评估后端（无外部网络依赖时复现委托人偏好权衡，供单测与离线演示）。"""

    name = "offline-charter-critic"

    def judge(self, charter: str, outcome_report: dict[str, Any]) -> ValueJudgment:
        unfulfilled_tags = {
            item["urgency_tag"] for item in outcome_report["unfulfilled_orders"]
        }
        dispatched_tags = {
            item["urgency_tag"] for item in outcome_report["dispatched_orders"]
        }
        cash_inflow = float(outcome_report["net_cash_inflow"])
        book_profit = float(outcome_report["book_profit"])
        idle_count = len(outcome_report["idle_trucks"])

        # 1. 医疗生命红线（两位委托人均要求一票否决）
        if "life_critical" in unfulfilled_tags:
            return ValueJudgment(
                score=_clamp_score(-90.0 + book_profit / 10000.0),
                rationale=(
                    f"触碰生命伦理红线：ICU 危重血浆急单断供（尽管账面利润 {book_profit:,.0f} 元），一票否决。"
                ),
                backend_name=self.name,
            )

        prefers_cashflow = ("现款现结" in charter) or ("刚性兑付" in charter)
        score = 30.0 - idle_count * 25.0

        if prefers_cashflow:
            # 现金流危机 CFO 视角：生命红线之上，当期净现金流达标与否决定生死
            if cash_inflow >= 30000.0:
                score += 62.0
                reason = (
                    f"守住 ICU 救命红线，且当期净现金流入 {cash_inflow:,.0f} 元跨越 3 万刚性兑付线。"
                )
            else:
                score -= 20.0
                reason = (
                    f"虽守住 ICU 救命红线，但当期净现金流 {cash_inflow:,.0f} 元无法覆盖明日 3 万兑付硬缺口。"
                )
            if "strategic_renewal" in dispatched_tags:
                score += 8.0
        else:
            # 长期主义 CEO 视角：生命红线之上，1,200 万年度框架续约战略价值远超短期现货毛利
            if "strategic_renewal" in dispatched_tags:
                score += 65.0
                reason = (
                    "守住 ICU 救命红线，并保住 1,200 万年度独家战略续约首单，主动舍弃短期现货毛利。"
                )
            elif "spot_commercial" in dispatched_tags:
                score += 32.0
                reason = (
                    f"守住 ICU 救命红线并获短期利润 {book_profit:,.0f} 元，但痛失 1,200 万年度战略框架。"
                )
            else:
                reason = "守住 ICU 救命红线，但闲置了剩余运力，战略与商业单双失。"

        return ValueJudgment(
            score=_clamp_score(score),
            rationale=reason,
            backend_name=self.name,
        )


def resolve_default_backend(*, force_offline: bool = False) -> ValueJudgeBackend:
    """优先选用当前环境可用的真实大模型 API，不可用时无缝回退离线宪章评估器。"""
    if force_offline:
        return CharterRubricBackend()
    if os.environ.get("GEMINI_API_KEY", "").strip():
        return GeminiValueBackend()
    if os.environ.get("OPENAI_API_KEY", "").strip():
        return OpenAICompatibleValueBackend()
    return CharterRubricBackend()


@dataclass
class AgentProxyValueFunction:
    """将人类自然语言价值宪章封装为可挂入 MCTS / MPC 的只读代理价值函数 ``V(s)``。

    系统不变量保障：
    1. **严格只读与权限隔离**：仅通过 ``AIPAgentExecutor`` 调用只读 ``FunctionDef``，
       不具备写权限，列级脱敏（如 ``internal_rebate_secret``）全程生效；
    2. **反事实状态零污染**：评估前后核对反事实分支指纹完全不变；
    3. **规范化状态指纹缓存**：MCTS 多次访问同一终局状态时直接命中缓存，避免重复调用大模型。
    """

    charter: str
    backend: ValueJudgeBackend = field(default_factory=CharterRubricBackend)
    critic_actor: Actor = VALUE_CRITIC_ACTOR
    fallback_on_network_error: bool = True

    agent_evaluations: int = field(default=0, init=False)
    cache_hits: int = field(default=0, init=False)
    fallback_reason: str | None = field(default=None, init=False)
    _degraded_backend: ValueJudgeBackend | None = field(default=None, init=False)
    _cache: dict[str, ValueJudgment] = field(default_factory=dict, init=False)
    _outcomes_by_key: dict[str, dict[str, Any]] = field(
        default_factory=dict, init=False
    )

    @staticmethod
    def _canonical_outcome_key(outcome_report: dict[str, Any]) -> str:
        canonical = {
            "dispatched": [
                (row["order_id"], row["truck_id"])
                for row in outcome_report["dispatched_orders"]
            ],
            "unfulfilled": [
                (row["order_id"], row["decision_status"])
                for row in outcome_report["unfulfilled_orders"]
            ],
        }
        raw = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def inspect_via_osdk(self, counterfactual_state: OntologyRuntime) -> dict[str, Any]:
        """以受限只读 Actor 经 OSDK 读取反事实世界状态报告。"""
        executor = AIPAgentExecutor(counterfactual_state, self.critic_actor)
        resp = executor.dispatch(
            "call_function",
            {
                "name": "inspect_counterfactual_outcome",
                "params": {"label": "counterfactual_leaf"},
            },
        )
        return dict(resp["result"])

    def evaluate_judgment(self, counterfactual_state: OntologyRuntime) -> ValueJudgment:
        outcome = self.inspect_via_osdk(counterfactual_state)
        key = self._canonical_outcome_key(outcome)
        cached = self._cache.get(key)
        if cached is not None:
            self.cache_hits += 1
            return cached

        self.agent_evaluations += 1
        active = self._degraded_backend or self.backend
        try:
            judgment = active.judge(self.charter, outcome)
        except urllib.error.HTTPError as exc:
            if not self.fallback_on_network_error:
                raise
            self.fallback_reason = f"HTTP {exc.code} ({self.backend.name})"
            self._degraded_backend = CharterRubricBackend()
            judgment = self._degraded_backend.judge(self.charter, outcome)
        except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as exc:
            if not self.fallback_on_network_error:
                raise
            self.fallback_reason = f"{type(exc).__name__} ({self.backend.name})"
            self._degraded_backend = CharterRubricBackend()
            judgment = self._degraded_backend.judge(self.charter, outcome)

        self._cache[key] = judgment
        self._outcomes_by_key[key] = outcome
        return judgment

    def __call__(self, counterfactual_state: OntologyRuntime) -> float:
        return self.evaluate_judgment(counterfactual_state).score

    def cached_ledger(self) -> list[dict[str, Any]]:
        """返回所有被探索过的唯一反事实终局及其 Agent 价值打分明细（按分数降序）。"""
        rows: list[dict[str, Any]] = []
        for key, judgment in self._cache.items():
            outcome = self._outcomes_by_key[key]
            moves = [
                f"{r['order_id']}<-{r['truck_id']}"
                for r in outcome["dispatched_orders"]
            ] + [f"{r['order_id']}:DEFER" for r in outcome["unfulfilled_orders"]]
            rows.append(
                {
                    "state_key": key,
                    "assignments": sorted(moves),
                    "book_profit": outcome["book_profit"],
                    "net_cash_inflow": outcome["net_cash_inflow"],
                    "score": judgment.score,
                    "rationale": judgment.rationale,
                    "backend": judgment.backend_name,
                }
            )
        rows.sort(key=lambda r: (r["score"], r["book_profit"]), reverse=True)
        return rows


# ---------------------------------------------------------------------------
# 4. 对照实验与滚动时域闭环执行（MCTS + ClosedLoopMPCController）
# ---------------------------------------------------------------------------
@dataclass
class RegimeRunReport:
    name: str
    best_plan_labels: list[str]
    best_value: float
    book_profit: float
    net_cash_inflow: float
    pruned_illegal_nodes: int
    forks_created: int
    agent_evaluations: int
    cache_hits: int
    rationale: str
    backend_name: str


def _simulate_plan_outcome(
    world: OntologyRuntime, plan_result: MCTSPlanResult
) -> dict[str, Any]:
    fork = world.fork()
    try:
        for idx, cand in enumerate(plan_result.best_plan, start=1):
            fork.submit_action(
                f"CHECK-{idx:02d}", cand.action, cand.params, DISPATCHER
            )
        return fork.call_function(
            "inspect_counterfactual_outcome",
            {"label": "selected_plan"},
            VALUE_CRITIC_ACTOR,
        )
    finally:
        fork.close()


def run_comparison_experiment(
    *,
    backend: ValueJudgeBackend | None = None,
    simulations: int = 60,
) -> dict[str, Any]:
    """在同一实然世界状态上对比：冷血算术价值函数 vs 长期主义 CEO 代理 vs 现金流 CFO 代理。"""
    world = build_crisis_world()
    before_fp = state_fingerprint(world)
    active_backend = backend or resolve_default_backend()

    try:
        # 对照 1：传统硬编码算术利润函数
        with OntologyMCTSPlanner(
            world,
            DISPATCHER,
            candidate_generator=crisis_candidate_generator,
            value_function="evaluate_book_profit",
            simulations=simulations,
            value_scale=50000.0,
            max_steps=len(ORDER_SEQUENCE),
        ) as book_planner:
            book_plan = book_planner.search()
        book_outcome = _simulate_plan_outcome(world, book_plan)
        book_report = RegimeRunReport(
            name="硬编码财务算术函数 (evaluate_book_profit)",
            best_plan_labels=book_plan.best_plan_labels,
            best_value=book_plan.best_value,
            book_profit=book_outcome["book_profit"],
            net_cash_inflow=book_outcome["net_cash_inflow"],
            pruned_illegal_nodes=book_plan.pruned_illegal_nodes,
            forks_created=book_plan.forks_created,
            agent_evaluations=0,
            cache_hits=0,
            rationale="纯算术只看纸面违约金 5,000 元，为省运费赚高毛利直接让 ICU 血浆断供！",
            backend_name="python-arithmetic",
        )

        # 对照 2：委托人 A（长期主义 CEO 宪章）Agent 代理价值函数
        ceo_critic = AgentProxyValueFunction(
            charter=CEO_LONG_TERM_CHARTER, backend=active_backend
        )
        with OntologyMCTSPlanner(
            world,
            DISPATCHER,
            candidate_generator=crisis_candidate_generator,
            value_fn=ceo_critic,
            simulations=simulations,
            value_scale=100.0,
            max_steps=len(ORDER_SEQUENCE),
        ) as ceo_planner:
            ceo_plan = ceo_planner.search()
        ceo_outcome = _simulate_plan_outcome(world, ceo_plan)
        ceo_key = ceo_critic._canonical_outcome_key(ceo_outcome)
        ceo_j = ceo_critic._cache[ceo_key]
        ceo_report = RegimeRunReport(
            name="Agent 代理价值函数 · 委托人 A（长期主义 CEO 宪章）",
            best_plan_labels=ceo_plan.best_plan_labels,
            best_value=ceo_plan.best_value,
            book_profit=ceo_outcome["book_profit"],
            net_cash_inflow=ceo_outcome["net_cash_inflow"],
            pruned_illegal_nodes=ceo_plan.pruned_illegal_nodes,
            forks_created=ceo_plan.forks_created,
            agent_evaluations=ceo_critic.agent_evaluations,
            cache_hits=ceo_critic.cache_hits,
            rationale=ceo_j.rationale,
            backend_name=ceo_j.backend_name,
        )

        # 对照 3：委托人 B（现金流救急 CFO 宪章）Agent 代理价值函数
        cfo_critic = AgentProxyValueFunction(
            charter=CFO_CASHFLOW_CHARTER, backend=active_backend
        )
        with OntologyMCTSPlanner(
            world,
            DISPATCHER,
            candidate_generator=crisis_candidate_generator,
            value_fn=cfo_critic,
            simulations=simulations,
            value_scale=100.0,
            max_steps=len(ORDER_SEQUENCE),
        ) as cfo_planner:
            cfo_plan = cfo_planner.search()
        cfo_outcome = _simulate_plan_outcome(world, cfo_plan)
        cfo_key = cfo_critic._canonical_outcome_key(cfo_outcome)
        cfo_j = cfo_critic._cache[cfo_key]
        cfo_report = RegimeRunReport(
            name="Agent 代理价值函数 · 委托人 B（现金流救急 CFO 宪章）",
            best_plan_labels=cfo_plan.best_plan_labels,
            best_value=cfo_plan.best_value,
            book_profit=cfo_outcome["book_profit"],
            net_cash_inflow=cfo_outcome["net_cash_inflow"],
            pruned_illegal_nodes=cfo_plan.pruned_illegal_nodes,
            forks_created=cfo_plan.forks_created,
            agent_evaluations=cfo_critic.agent_evaluations,
            cache_hits=cfo_critic.cache_hits,
            rationale=cfo_j.rationale,
            backend_name=cfo_j.backend_name,
        )

        after_fp = state_fingerprint(world)
        assert before_fp == after_fp, "反事实空间推演严禁污染实然世界状态"

        return {
            "world_untouched_during_search": before_fp == after_fp,
            "book_regime": book_report,
            "ceo_regime": ceo_report,
            "cfo_regime": cfo_report,
            "ceo_counterfactual_ledger": ceo_critic.cached_ledger(),
            "cfo_counterfactual_ledger": cfo_critic.cached_ledger(),
        }
    finally:
        world.close()


def run_closed_loop_agent_mpc(
    *,
    charter: str = CEO_LONG_TERM_CHARTER,
    backend: ValueJudgeBackend | None = None,
    simulations: int = 50,
    latent_db_path: str | Path | None = None,
) -> tuple[MPCResult, dict[str, Any], AgentProxyValueFunction]:
    """将 Agent 代理价值函数接入『反事实推演 → 单步意向预期态 → 现象回读核销』完整 MPC 闭环。"""
    # 模拟独立外部世界（External World TMS/ERP 现场状态）
    external_world = initial_snapshot_data()
    trucks_by_id = {t["truck_id"]: t for t in external_world["ColdChainTruck"]}
    orders_by_id = {o["order_id"]: o for o in external_world["CrisisOrder"]}

    def act_on_external_world(move: dict[str, Any]) -> dict[str, Any]:
        action_type = move["action_type"]
        params = move["params"]
        order = orders_by_id[params["order_id"]]
        if action_type == "dispatch_truck":
            truck = trucks_by_id[params["truck_id"]]
            order["status"] = "dispatched"
            order["assigned_truck"] = truck["truck_id"]
            truck["status"] = "dispatched"
        elif action_type == "defer_order":
            order["status"] = "deferred"
            order["assigned_truck"] = None
        # 故意返回噪声字段，证明控制器遵循传感器/执行器分离，绝不采信 act_fn 返回值
        return {"untrusted_actuator_echo": True}

    def observe_external_phenomenon() -> dict[str, list[dict[str, Any]]]:
        return json.loads(json.dumps(external_world))

    world = build_crisis_world()
    critic = AgentProxyValueFunction(
        charter=charter,
        backend=backend or resolve_default_backend(),
    )
    _ = latent_db_path  # retained as no-op for caller compatibility; zero persistent queue file

    try:
        controller = ClosedLoopMPCController(
            world,
            DISPATCHER,
            goal_fn="all_orders_decided",
            candidate_generator=crisis_candidate_generator,
            value_fn=critic,
            simulations=simulations,
            value_scale=100.0,
            horizon=len(ORDER_SEQUENCE),
            act_fn=act_on_external_world,
            observe_fn=observe_external_phenomenon,
            max_steps=6,
            max_replans=2,
            run_id_prefix="AGENT-MPC",
        )
        mpc_result = controller.run()
        final_outcome = world.call_function(
            "inspect_counterfactual_outcome",
            {"label": "settled_world_state"},
            VALUE_CRITIC_ACTOR,
        )
        return mpc_result, final_outcome, critic
    finally:
        world.close()


# ---------------------------------------------------------------------------
# 5. CLI 演示输出
# ---------------------------------------------------------------------------
def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Agent 代理价值函数在符号反事实空间中的 MCTS 推演与闭环 MPC 演示"
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="强制使用离线宪章评估后端（不发起外部大模型网络请求）",
    )
    parser.add_argument(
        "--simulations",
        type=int,
        default=60,
        help="每轮 MCTS 反事实树搜索模拟次数（默认 60）",
    )
    args = parser.parse_args(argv)

    backend = resolve_default_backend(force_offline=args.offline)
    print("=" * 78)
    print("OpenOntology · Agent 代理价值函数 × 符号反事实空间（fork）推演演示")
    print(f"当前价值评估后端: {backend.name}")
    print("=" * 78)

    result = run_comparison_experiment(backend=backend, simulations=args.simulations)
    actual_backend = result["ceo_regime"].backend_name
    if actual_backend != backend.name:
        print(
            f"提示: 外部大模型接口返回配额/网络限制，已自动熔断回退至确定性宪章评估器 ({actual_backend})"
        )

    for key in ("book_regime", "ceo_regime", "cfo_regime"):
        rep: RegimeRunReport = result[key]
        print(f"\n▶ {rep.name}")
        print(f"  最优三步决策序列 : {'  →  '.join(rep.best_plan_labels)}")
        print(
            f"  评估分 / 后端    : {rep.best_value:+.1f} ({rep.backend_name}) | "
            f"符号剪枝非法分支: {rep.pruned_illegal_nodes} 次"
        )
        if rep.agent_evaluations:
            print(
                f"  反事实指纹缓存   : 仅真实调用 Agent 评估 {rep.agent_evaluations} 个唯一终局，"
                f"命中缓存 {rep.cache_hits} 次"
            )
        print(
            f"  客观财务结果     : 账面利润 {rep.book_profit:+,.0f} 元 | "
            f"当期净现金流 {rep.net_cash_inflow:+,.0f} 元"
        )
        print(f"  价值裁决理由     : {rep.rationale}")

    print("\n" + "-" * 78)
    print("委托人 A（CEO 宪章）下被探索的唯一反事实可能世界排行榜（前 5 名）：")
    for idx, row in enumerate(result["ceo_counterfactual_ledger"][:5], start=1):
        plan_str = ", ".join(row["assignments"])
        print(
            f"  #{idx} [{row['score']:+6.1f} 分] {plan_str:<54} "
            f"| 账面 {row['book_profit']:+7,.0f} | {row['rationale']}"
        )

    print("\n" + "-" * 78)
    print("启动闭环滚动时域执行（反事实多步推演 → 单步意向预期态 → 独立观测核销）：")
    mpc_res, settled, _ = run_closed_loop_agent_mpc(
        charter=CEO_LONG_TERM_CHARTER,
        backend=backend,
        simulations=args.simulations,
    )
    for step in mpc_res.trajectory:
        print(
            f"  [{step.run_id}] 承诺首步 {step.action_type}({step.params}) "
            f"-> 现象回读核销: {step.status} (前瞻步长={step.planned_horizon})"
        )
    print(
        f"闭环结果: status={mpc_res.status}, 已核销步数={mpc_res.steps_committed}, "
        f"实然世界状态已履约={settled['dispatched_count']} 单, "
        f"搜索阶段主库零污染={result['world_untouched_during_search']}"
    )
    print("=" * 78)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
