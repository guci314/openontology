"""华北钢贸集团 · 企业经营数字孪生（Executive Digital Twin Demo）。

在 M2 Pure Runtime（open_ontology）零改动前提下，于最外层叠加面向企业老板、
CIO 与信息化专家的“可执行中台 BI + 实时对象全景图 + What-if 反事实对照沙盘”外壳：

- 100% 由真实 ``OntologyRuntime`` + ``o2c_ontology`` + ``OntologyMCTSPlanner`` 驱动；
- 默认首屏零引擎黑话，直接呈现经营 KPI、异常预警、实时业务对象流向图与穿透台账；
- 支持「沙盘预演（``runtime.fork()`` + ``simulate_action``）」左右对照、
  「MCTS 多步经营规划」寻优对比、真实 ``WorkCard`` 人工价值裁决与底部工具闭环脉搏；
- 右上角提供「架构师透视模式」开关，一键展开状态指纹、不可删审计账本与底层规则码。

运行::

    python3 -m examples.executive_digital_twin_demo --port 8799
"""

from __future__ import annotations

import argparse
import html
import json
import threading
import time
import urllib.parse
import uuid
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from open_ontology import Actor, InvariantError, OntologyRuntime
from open_ontology.mcts import CandidateAction, OntologyMCTSPlanner

from .business_ontology import WorkCard, settle_work_card, submit_or_open_work_card
from .o2c_ontology import (
    AI_AGENT,
    Customer,
    Delivery,
    FINANCE_DIRECTOR,
    Invoice,
    ReceivableBalance,
    ReceivableVoucher,
    SALES_REP,
    SalesOrder,
    WAREHOUSE,
    ar_ledger_id,
    get_customer_ar_balance,
    spec as o2c_spec,
)

__all__ = ["ExecutiveDigitalTwinEngine", "start_digital_twin_server", "main"]

_SYSTEM_ACTOR = Actor(actor_id="twin-system", role="system", clearance_tags={"*"})
_FINANCE_ACTOR = Actor(actor_id="finance-01", role="finance", clearance_tags={"*"})
_OPS_ACTOR = Actor(actor_id="ops-manager-01", role="ops_manager", clearance_tags={"*"})

ROLE_PRESETS: dict[str, dict[str, Any]] = {
    "finance_director": {
        "actor": FINANCE_DIRECTOR,
        "label": "总经理 / 财务总监",
        "dept": "集团高管",
        "can_approve": True,
        "badge": "拥有超授信特批与最终裁决权",
    },
    "ai_agent": {
        "actor": AI_AGENT,
        "label": "AI 经营助理",
        "dept": "智能体编排层",
        "can_approve": False,
        "badge": "受铁律护栏约束，超限自动转人审批",
    },
    "sales_rep": {
        "actor": SALES_REP,
        "label": "华北销售经理",
        "dept": "销售一部",
        "can_approve": False,
        "badge": "可新建/确认额度内订单，不可自批超额",
    },
    "warehouse": {
        "actor": WAREHOUSE,
        "label": "仓储物流主管",
        "dept": "唐山中心仓",
        "can_approve": False,
        "badge": "负责物理拣货出库与交货核验（敏感风控字段自动脱敏）",
    },
}

# 客户扩展业务画像（纯展示补充：所属区域、行业标签、客户经理）
CUSTOMER_PROFILES: dict[str, dict[str, str]] = {
    "CUST-HBJG": {"region": "河北 · 石家庄", "sector": "基建总包", "rep": "张伟"},
    "CUST-TSZG": {"region": "河北 · 唐山", "sector": "重型装备", "rep": "李娜"},
    "CUST-CZGD": {"region": "河北 · 沧州", "sector": "油气管道", "rep": "王浩"},
    "CUST-TJGK": {"region": "天津 · 滨海", "sector": "港口物流", "rep": "赵敏"},
    "CUST-SJZDL": {"region": "河北 · 石家庄", "sector": "电力设备", "rep": "张伟"},
    "CUST-BDQC": {"region": "河北 · 保定", "sector": "汽车制造", "rep": "陈晨"},
    "CUST-HDGJ": {"region": "河北 · 邯郸", "sector": "钢构桥梁", "rep": "王浩"},
    "CUST-LFJZ": {"region": "河北 · 廊坊", "sector": "建材贸易", "rep": "李娜"},
    "CUST-BJGD": {"region": "北京 · 丰台", "sector": "轨道交通", "rep": "陈晨"},
    "CUST-QHDCM": {"region": "河北 · 秦皇岛", "sector": "船舶重工", "rep": "赵敏"},
}

ORDER_STATUS_CN: dict[str, str] = {
    "draft": "待确认",
    "confirmed": "待发货",
    "partially_shipped": "部分发货",
    "shipped": "已发待开票",
    "invoiced": "已开票待收",
    "paid": "已回款闭环",
    "refunded": "已红字退款",
    "cancelled": "已取消",
}

RISK_TIER_CN: dict[str, str] = {
    "NORMAL": "正常授信",
    "WATCHLIST": "重点关注",
    "BLOCKED": "信用冻结",
}

ACTION_CN: dict[str, str] = {
    "create_sales_order": "新建销售订单",
    "confirm_sales_order": "确认接单并下发仓库",
    "ship_order_delivery": "仓库确认出库",
    "issue_and_post_invoice": "财务开票过账",
    "record_customer_payment": "登记回款核销",
    "issue_credit_note_refund": "开具红字退款",
    "annotate_o2c_governance": "更新风控备注",
    "open_work_card": "签发人工审批工单",
    "complete_work_card": "批准并重算执行",
    "reject_work_card": "驳回审批工单",
}

ERROR_CN: dict[str, str] = {
    "APPROVAL_REQUIRED_CREDIT_LIMIT_EXCEEDED": "触发风控红线：累计应收 + 本单金额超出客户授信上限，已自动拦截并转交财务总监审批",
    "CANNOT_INVOICE_UNSHIPPED_ORDER": "触发财务铁律：该订单尚未完成仓库出库，严禁提前开具应收发票",
    "CUSTOMER_CREDIT_BLOCKED": "触发法务红线：该客户处于信用冻结状态，系统锁死一切新单确认",
    "ORDER_NOT_DRAFT": "该订单已过草稿阶段，不能重复确认",
    "ORDER_NOT_CONFIRMED": "该订单尚未确认或已全部发完，无法执行出库",
    "WORK_CARD_SOD_VIOLATION": "触发职责分离红线：禁止审批人批准自己发起的工单",
}


def _wan(cents: int) -> str:
    return f"¥{cents / 1_000_000:.1f}万"


def _rmb(cents: int) -> str:
    return f"¥{cents / 100:,.0f}"


def _now_hms() -> str:
    return datetime.now().strftime("%H:%M:%S")


class ExecutiveDigitalTwinEngine:
    """面向经营决策者的数字孪生后端引擎（纯外围外壳，零修改 M2 内核）。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.runtime: OntologyRuntime
        self.pulse_events: list[dict[str, Any]] = []
        self.last_mcts_plan: dict[str, Any] | None = None
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self.runtime = OntologyRuntime(o2c_spec)
            self.pulse_events = []
            self.last_mcts_plan = None
            self._seed_enterprise_world()

    def _record_pulse(
        self,
        *,
        kind: str,
        actor_label: str,
        summary: str,
        tool_chain: list[str],
        detail: str = "",
        run_id: str = "",
        code: str = "",
    ) -> None:
        self.pulse_events.insert(
            0,
            {
                "id": f"EVT-{len(self.pulse_events) + 1:03d}",
                "time": _now_hms(),
                "kind": kind,  # committed | blocked | simulated | approval | mcts
                "actor": actor_label,
                "summary": summary,
                "tool_chain": tool_chain,
                "detail": detail,
                "run_id": run_id,
                "code": code,
            },
        )
        del self.pulse_events[40:]

    def _seed_enterprise_world(self) -> None:
        rt = self.runtime
        customers = [
            Customer(
                customer_id="CUST-HBJG",
                name="华北建工集团",
                credit_limit_cents=300_000_000,  # 300万
                risk_tier="WATCHLIST",
                credit_hold_note="大项目回款周期偏长，应收接近红线，超授信新单须财务总监特批或先收回老账",
            ),
            Customer(
                customer_id="CUST-TSZG",
                name="唐山重工机械",
                credit_limit_cents=500_000_000,  # 500万
                risk_tier="NORMAL",
                credit_hold_note="核心战略客户，季度履约率 98.4%",
            ),
            Customer(
                customer_id="CUST-CZGD",
                name="沧州管道工程",
                credit_limit_cents=250_000_000,  # 250万
                risk_tier="NORMAL",
                credit_hold_note="按批交付结算，严格执行先出库后开票",
            ),
            Customer(
                customer_id="CUST-TJGK",
                name="天津港务物流",
                credit_limit_cents=450_000_000,  # 450万
                risk_tier="NORMAL",
                credit_hold_note="国企大客户，账期 45 天稳定回款",
            ),
            Customer(
                customer_id="CUST-SJZDL",
                name="石家庄电力设备",
                credit_limit_cents=280_000_000,  # 280万
                risk_tier="NORMAL",
                credit_hold_note="授信充裕，支持常规自动履约",
            ),
            Customer(
                customer_id="CUST-BDQC",
                name="保定汽车零部件",
                credit_limit_cents=600_000_000,  # 600万
                risk_tier="NORMAL",
                credit_hold_note="主机厂一级配套商，月度高频采买",
            ),
            Customer(
                customer_id="CUST-HDGJ",
                name="邯郸钢构桥梁",
                credit_limit_cents=180_000_000,  # 180万
                risk_tier="WATCHLIST",
                credit_hold_note="下游基建结算放缓，当前应收已占授信 83%",
            ),
            Customer(
                customer_id="CUST-LFJZ",
                name="廊坊精工建材",
                credit_limit_cents=120_000_000,  # 120万
                risk_tier="BLOCKED",
                credit_hold_note="【机密法务】历史货款逾期 96 天已发律师函，严禁任何新单放行",
            ),
            Customer(
                customer_id="CUST-BJGD",
                name="北京轨道交通物资",
                credit_limit_cents=800_000_000,  # 800万
                risk_tier="NORMAL",
                credit_hold_note="央企集采白名单，授信充足",
            ),
            Customer(
                customer_id="CUST-QHDCM",
                name="秦皇岛重型造船",
                credit_limit_cents=420_000_000,  # 420万
                risk_tier="NORMAL",
                credit_hold_note="船板按工期分批出库，现金流稳定",
            ),
        ]
        for c in customers:
            rt.put_object(c)
            rt.put_object(
                ReceivableBalance(
                    ledger_id=ar_ledger_id(c.customer_id),
                    customer=c.customer_id,
                    ar_balance_cents=0,
                )
            )

        # 通过真实受治理 Action 推进业务单据，保证账证守恒、关系三元组与审计日志 100% 真实
        def _advance(
            oid: str,
            cid: str,
            product: str,
            qty: int,
            unit_price_yuan: int,
            stage: str,
            partial_ship: int | None = None,
        ) -> None:
            rt.submit_action(
                f"SEED-CRT-{oid}",
                "create_sales_order",
                {
                    "order_id": oid,
                    "customer": cid,
                    "product_summary": product,
                    "quantity": qty,
                    "unit_price_cents": unit_price_yuan * 100,
                },
                SALES_REP,
            )
            if stage == "draft":
                return
            rt.submit_action(
                f"SEED-CFM-{oid}",
                "confirm_sales_order",
                {"order": oid},
                FINANCE_DIRECTOR,
            )
            if stage == "confirmed":
                return
            if stage == "partially_shipped":
                rt.submit_action(
                    f"SEED-SHP-{oid}",
                    "ship_order_delivery",
                    {"order": oid, "ship_quantity": partial_ship or max(1, qty // 2)},
                    WAREHOUSE,
                )
                return
            rt.submit_action(
                f"SEED-SHP-{oid}",
                "ship_order_delivery",
                {"order": oid},
                WAREHOUSE,
            )
            if stage == "shipped":
                return
            rt.submit_action(
                f"SEED-INV-{oid}",
                "issue_and_post_invoice",
                {"order": oid},
                _FINANCE_ACTOR,
            )
            if stage == "invoiced":
                return
            if stage == "paid":
                total_cents = qty * unit_price_yuan * 100
                rt.submit_action(
                    f"SEED-PAY-{oid}",
                    "record_customer_payment",
                    {"order": oid, "payment_cents": total_cents},
                    _FINANCE_ACTOR,
                )

        # 历史已回款闭环订单（形成真实经营底盘）
        _advance("SO-2026-002", "CUST-TSZG", "热轧卷板 Q235B (420吨)", 420, 4000, "paid")
        _advance("SO-2026-003", "CUST-CZGD", "直缝焊管 Q345B (200吨)", 200, 4400, "paid")
        _advance("SO-2026-004", "CUST-TJGK", "港口护舷钢板 (390吨)", 390, 5000, "paid")
        _advance("SO-2026-005", "CUST-SJZDL", "取向硅钢片 (180吨)", 180, 7000, "paid")
        _advance("SO-2026-006", "CUST-BDQC", "汽车冷轧板 DC01 (440吨)", 440, 6000, "paid")
        _advance("SO-2026-008", "CUST-BJGD", "重型钢轨 U71Mn (500吨)", 500, 6800, "paid")
        _advance("SO-2026-009", "CUST-QHDCM", "高强船用板 CCSB (430吨)", 430, 5000, "paid")

        # 已开票待回款订单（形成当前真实应收余额 AR）
        _advance("SO-2026-001", "CUST-HBJG", "抗震螺纹钢 HRB400E (550吨)", 550, 4000, "invoiced")  # 220万 AR
        _advance("SO-2026-101", "CUST-TJGK", "热轧槽钢 16# (300吨)", 300, 4500, "invoiced")       # 135万 AR
        _advance("SO-2026-103", "CUST-BDQC", "镀锌汽车板 DX51D (320吨)", 320, 5750, "invoiced")   # 184万 AR
        _advance("SO-2026-107", "CUST-HDGJ", "桥梁 H型钢 Q355B (300吨)", 300, 5000, "invoiced")   # 150万 AR

        # 廊坊精工先在 NORMAL 下留一笔历史逾期应收，再切回 BLOCKED 冻结
        rt.submit_action(
            "SEED-UNBLK-LFJZ",
            "annotate_o2c_governance",
            {"customer": "CUST-LFJZ", "risk_tier": "NORMAL"},
            FINANCE_DIRECTOR,
        )
        _advance("SO-2026-007", "CUST-LFJZ", "建筑盘螺 HRB400 (230吨)", 230, 4000, "invoiced")    # 92万 逾期AR
        rt.submit_action(
            "SEED-REBLK-LFJZ",
            "annotate_o2c_governance",
            {
                "customer": "CUST-LFJZ",
                "risk_tier": "BLOCKED",
                "credit_hold_note": "【机密法务】历史货款逾期 96 天已发律师函，严禁任何新单放行",
            },
            FINANCE_DIRECTOR,
        )

        # 已发货待开票订单
        _advance("SO-2026-102", "CUST-TSZG", "中厚钢板 Q355B (280吨)", 280, 4000, "shipped")      # 112万
        _advance("SO-2026-111", "CUST-BJGD", "地铁预埋钢构件 (350吨)", 350, 6000, "shipped")      # 210万

        # 部分发货在途订单
        _advance("SO-2026-105", "CUST-TSZG", "合金结构圆钢 40Cr (300吨)", 300, 5200, "partially_shipped", partial_ship=180)
        _advance("SO-2026-112", "CUST-QHDCM", "高强船板 AH36 (280吨)", 280, 6250, "partially_shipped", partial_ship=140)

        # 已确认待仓库出库订单（SO-2026-104 适合演示“未发货强行开票拦截”）
        _advance("SO-2026-104", "CUST-CZGD", "高压无缝钢管 20# (160吨)", 160, 6000, "confirmed")    # 96万
        _advance("SO-2026-106", "CUST-BDQC", "热轧酸洗板 SPHC (240吨)", 240, 5900, "confirmed")    # 141.6万

        # 待确认草稿订单（含 2 笔超授信危机单 + 1 笔正常待确认单）
        _advance("SO-2026-108", "CUST-HBJG", "紧急增补螺纹钢 HRB400E (350吨)", 350, 4000, "draft")  # 140万 (220+140=360 > 300 超60万!)
        _advance("SO-2026-109", "CUST-SJZDL", "无取向硅钢 50W470 (120吨)", 120, 6500, "draft")      # 78万 (额度充裕)
        _advance("SO-2026-110", "CUST-HDGJ", "桥梁追加 H型钢 (130吨)", 130, 5000, "draft")          # 65万 (150+65=215 > 180 超35万!)

        # 预埋 1 张真实待领导拍板工单（AI 助理试图确认邯郸钢构超授信单 SO-2026-110 被护栏自动拦截并开卡）
        submit_or_open_work_card(
            rt,
            "SEED-WC-110",
            "confirm_sales_order",
            {"order": "SO-2026-110"},
            AI_AGENT,
            target_object_type="SalesOrder",
            target_object_id="SO-2026-110",
            assignee_role="finance_director",
            assignee_dept="财务风控中心",
            card_id="WC-2026-001",
            external_ref="ERP-PEND-110",
        )

        self._record_pulse(
            kind="committed",
            actor_label="系统初始化",
            summary="已同步华夏 ERP / 唐山中心仓 / 财务总账实时快照（10 家客户 · 20 笔活跃单据）",
            tool_chain=["华夏 ERP", "数字孪生世界模型", "实时 BI"],
            detail="所有应收余额与账务凭证守恒核验通过",
        )
        self._record_pulse(
            kind="approval",
            actor_label="AI 经营助理",
            summary="尝试确认「邯郸钢构桥梁」SO-2026-110（¥65.0万）→ 超授信 ¥35.0万被拦截，已自动推送财务总监工单 WC-2026-001",
            tool_chain=["AI 助理", "本体风控护栏", "财务总监 WorkCard"],
            detail="当前应收 ¥150.0万 + 本单 ¥65.0万 > 授信上限 ¥180.0万",
            code="APPROVAL_REQUIRED_CREDIT_LIMIT_EXCEEDED",
        )

    def _actor_for(self, role_key: str) -> tuple[Actor, dict[str, Any]]:
        preset = ROLE_PRESETS.get(role_key) or ROLE_PRESETS["finance_director"]
        return preset["actor"], preset

    def _compute_metrics(self, rt: OntologyRuntime) -> dict[str, Any]:
        customers = rt.query_objects(Customer, _SYSTEM_ACTOR)
        orders = rt.query_objects(SalesOrder, _SYSTEM_ACTOR)
        deliveries = rt.query_objects(Delivery, _SYSTEM_ACTOR)
        invoices = rt.query_objects(Invoice, _SYSTEM_ACTOR)
        ledgers = rt.query_objects(ReceivableBalance, _SYSTEM_ACTOR)
        cards = rt.query_objects(WorkCard, _SYSTEM_ACTOR)
        runs = rt.list_action_runs()

        ar_by_cust = {l.customer: l.ar_balance_cents for l in ledgers}
        cust_by_id = {c.customer_id: c for c in customers}

        total_order_cents = sum(o.total_cents for o in orders if o.status != "cancelled")
        paid_cash_cents = sum(inv.paid_cents for inv in invoices)
        total_ar_cents = sum(l.ar_balance_cents for l in ledgers)
        invoiced_total_cents = sum(inv.amount_cents for inv in invoices)
        collection_rate = (
            round(paid_cash_cents * 100.0 / invoiced_total_cents, 1)
            if invoiced_total_cents > 0
            else 0.0
        )

        pending_ship_orders = [
            o for o in orders if o.status in ("confirmed", "partially_shipped")
        ]
        pending_invoice_orders = [o for o in orders if o.status == "shipped"]
        unpaid_invoice_orders = [o for o in orders if o.status == "invoiced"]
        over_limit_orders = []
        for o in orders:
            if o.status != "draft":
                continue
            c = cust_by_id.get(o.customer)
            if not c:
                continue
            ar = ar_by_cust.get(c.customer_id, 0)
            over = ar + o.total_cents - c.credit_limit_cents
            if over > 0 or c.risk_tier == "BLOCKED":
                over_limit_orders.append(
                    {
                        "order_id": o.order_id,
                        "customer_id": c.customer_id,
                        "customer_name": c.name,
                        "over_cents": max(0, over),
                        "blocked": c.risk_tier == "BLOCKED",
                    }
                )

        open_cards = [w for w in cards if w.status in ("OPEN", "IN_PROGRESS")]
        rejected_runs = [r for r in runs if r.get("status") == "REJECTED"]

        return {
            "total_order_cents": total_order_cents,
            "order_count": len(orders),
            "paid_cash_cents": paid_cash_cents,
            "collection_rate": collection_rate,
            "total_ar_cents": total_ar_cents,
            "pending_ship_count": len(pending_ship_orders),
            "pending_ship_cents": sum(o.total_cents for o in pending_ship_orders),
            "pending_invoice_count": len(pending_invoice_orders),
            "pending_invoice_cents": sum(o.total_cents for o in pending_invoice_orders),
            "unpaid_invoice_count": len(unpaid_invoice_orders),
            "over_limit_count": len(over_limit_orders),
            "over_limit_orders": over_limit_orders,
            "open_work_cards": len(open_cards),
            "rejected_guard_count": len(rejected_runs),
            "delivery_count": len(deliveries),
            "customer_count": len(customers),
        }

    def snapshot(self, role_key: str = "finance_director") -> dict[str, Any]:
        with self._lock:
            actor, preset = self._actor_for(role_key)
            rt = self.runtime
            metrics = self._compute_metrics(rt)

            # 按当前角色读取客户（真实触发列级脱敏 __masked_fields__！）
            customers_raw = rt.query_objects(Customer, actor)
            ledgers = rt.query_objects(ReceivableBalance, _SYSTEM_ACTOR)
            orders = rt.query_objects(SalesOrder, _SYSTEM_ACTOR)
            deliveries = rt.query_objects(Delivery, _SYSTEM_ACTOR)
            invoices = rt.query_objects(Invoice, _SYSTEM_ACTOR)
            vouchers = rt.query_objects(ReceivableVoucher, _SYSTEM_ACTOR)
            cards = rt.query_objects(WorkCard, _SYSTEM_ACTOR)
            runs = rt.list_action_runs()

            ar_by_cust = {l.customer: l.ar_balance_cents for l in ledgers}
            del_by_order = {d.order: d for d in deliveries}
            inv_by_order = {i.order: i for i in invoices}
            open_card_by_order = {
                w.target_object_id: w
                for w in cards
                if w.status in ("OPEN", "IN_PROGRESS")
            }

            cust_rows = []
            cust_name_map = {}
            for c in customers_raw:
                cust_name_map[c.customer_id] = c.name
                ar = ar_by_cust.get(c.customer_id, 0)
                util_pct = (
                    round(ar * 100.0 / c.credit_limit_cents, 1)
                    if c.credit_limit_cents > 0
                    else 100.0
                )
                c_orders = [o for o in orders if o.customer == c.customer_id]
                draft_over = any(
                    o.status == "draft" and (ar + o.total_cents > c.credit_limit_cents)
                    for o in c_orders
                )
                profile = CUSTOMER_PROFILES.get(
                    c.customer_id, {"region": "华北", "sector": "工业", "rep": "张伟"}
                )
                # 通过只读 @spec.function 触发真实列级脱敏投影
                credit_note = c.credit_hold_note
                if actor.role not in Customer.__masked_fields__.get("credit_hold_note", ()):
                    credit_note = "***（当前角色无权查看机密风控备注）"
                cust_rows.append(
                    {
                        "customer_id": c.customer_id,
                        "name": c.name,
                        "region": profile["region"],
                        "sector": profile["sector"],
                        "rep": profile["rep"],
                        "credit_limit_cents": c.credit_limit_cents,
                        "ar_balance_cents": ar,
                        "utilization_pct": util_pct,
                        "risk_tier": c.risk_tier,
                        "risk_tier_cn": RISK_TIER_CN.get(c.risk_tier, c.risk_tier),
                        "credit_hold_note": credit_note,
                        "order_count": len(c_orders),
                        "total_order_cents": sum(o.total_cents for o in c_orders),
                        "has_alert": c.risk_tier == "BLOCKED"
                        or draft_over
                        or util_pct >= 80.0,
                        "draft_over_limit": draft_over,
                    }
                )
            cust_rows.sort(
                key=lambda x: (
                    0 if x["draft_over_limit"] else (1 if x["risk_tier"] == "BLOCKED" else 2),
                    -x["utilization_pct"],
                )
            )

            cust_dict = {c["customer_id"]: c for c in cust_rows}
            order_rows = []
            for o in orders:
                c_info = cust_dict.get(o.customer, {})
                d = del_by_order.get(o.order_id)
                inv = inv_by_order.get(o.order_id)
                ar = ar_by_cust.get(o.customer, 0)
                limit_c = c_info.get("credit_limit_cents", 0)
                over_c = (
                    max(0, ar + o.total_cents - limit_c)
                    if o.status == "draft"
                    else 0
                )
                wc = open_card_by_order.get(o.order_id)
                actions = self._available_actions_for(o, c_info, d, inv, wc, actor)
                order_rows.append(
                    {
                        "order_id": o.order_id,
                        "customer_id": o.customer,
                        "customer_name": cust_name_map.get(o.customer, o.customer),
                        "customer_risk": c_info.get("risk_tier", "NORMAL"),
                        "product_summary": o.product_summary,
                        "quantity": o.quantity,
                        "unit_price_cents": o.unit_price_cents,
                        "total_cents": o.total_cents,
                        "status": o.status,
                        "status_cn": ORDER_STATUS_CN.get(o.status, o.status),
                        "over_limit_cents": over_c,
                        "delivery": (
                            {
                                "delivery_id": d.delivery_id,
                                "ordered_qty": d.ordered_qty,
                                "shipped_qty": d.shipped_qty,
                                "status": d.status,
                            }
                            if d
                            else None
                        ),
                        "invoice": (
                            {
                                "invoice_id": inv.invoice_id,
                                "amount_cents": inv.amount_cents,
                                "paid_cents": inv.paid_cents,
                                "status": inv.status,
                            }
                            if inv
                            else None
                        ),
                        "open_work_card_id": wc.card_id if wc else None,
                        "has_alert": over_c > 0
                        or c_info.get("risk_tier") == "BLOCKED"
                        or wc is not None,
                        "actions": actions,
                    }
                )
            status_rank = {
                "draft": 0,
                "confirmed": 1,
                "partially_shipped": 2,
                "shipped": 3,
                "invoiced": 4,
                "paid": 5,
            }
            order_rows.sort(
                key=lambda x: (
                    0 if x["has_alert"] else 1,
                    status_rank.get(x["status"], 9),
                    x["order_id"],
                )
            )

            card_rows = []
            for w in cards:
                o_obj = rt.get_object(SalesOrder, w.target_object_id, _SYSTEM_ACTOR)
                c_name = cust_name_map.get(o_obj.customer, "") if o_obj else ""
                c_ar = ar_by_cust.get(o_obj.customer, 0) if o_obj else 0
                c_lim = (
                    cust_dict.get(o_obj.customer, {}).get("credit_limit_cents", 0)
                    if o_obj
                    else 0
                )
                card_rows.append(
                    {
                        "card_id": w.card_id,
                        "status": w.status,
                        "target_order_id": w.target_object_id,
                        "customer_name": c_name,
                        "order_total_cents": o_obj.total_cents if o_obj else 0,
                        "current_ar_cents": c_ar,
                        "credit_limit_cents": c_lim,
                        "over_limit_cents": max(
                            0, (c_ar + (o_obj.total_cents if o_obj else 0)) - c_lim
                        ),
                        "requested_action": w.requested_action,
                        "requested_action_cn": ACTION_CN.get(
                            w.requested_action, w.requested_action
                        ),
                        "requested_by": w.requester_actor_id,
                        "assignee_role": w.assignee_role,
                        "assignee_dept": w.assignee_dept,
                        "reason_code": "APPROVAL_REQUIRED_CREDIT_LIMIT_EXCEEDED",
                        "reason_detail": w.external_ref,
                        "resolution_note": w.resolution_note,
                        "can_current_role_approve": actor.role == "finance_director"
                        and w.status in ("OPEN", "IN_PROGRESS")
                        and actor.actor_id != w.requester_actor_id,
                    }
                )
            card_rows.sort(key=lambda x: (0 if x["status"] == "OPEN" else 1, x["card_id"]))

            # 架构师透视数据（仅在用户打开开关时在前端展示）
            recent_runs = [
                {
                    "run_id": r.get("run_id"),
                    "action_name": r.get("action_name"),
                    "action_cn": ACTION_CN.get(
                        str(r.get("action_name")), str(r.get("action_name"))
                    ),
                    "actor_id": r.get("actor_id"),
                    "actor_role": r.get("actor_role"),
                    "status": r.get("status"),
                    "error_code": r.get("error_code"),
                    "error_message": r.get("error_message"),
                    "diff_summary": len((r.get("diff") or {}).get("objects", []))
                    if isinstance(r.get("diff"), dict)
                    else 0,
                }
                for r in list(reversed(runs))[:25]
            ]

            return {
                "company": "华北钢铁贸易集团",
                "subtitle": "经营数字孪生中枢 · 订单 × 仓储 × 财务 × 风控 实时一体",
                "active_role": role_key,
                "role_info": {
                    "label": preset["label"],
                    "dept": preset["dept"],
                    "can_approve": preset["can_approve"],
                    "badge": preset["badge"],
                },
                "roles": [
                    {
                        "key": k,
                        "label": v["label"],
                        "dept": v["dept"],
                        "badge": v["badge"],
                    }
                    for k, v in ROLE_PRESETS.items()
                ],
                "metrics": metrics,
                "customers": cust_rows,
                "orders": order_rows,
                "work_cards": card_rows,
                "pulse": self.pulse_events[:20],
                "last_mcts_plan": self.last_mcts_plan,
                "architect": {
                    "fingerprint": rt.state_fingerprint(),
                    "action_runs": recent_runs,
                    "voucher_count": len(vouchers),
                    "invariants": [
                        "未出库订单严禁开票（CANNOT_INVOICE_UNSHIPPED_ORDER）",
                        "客户超授信必须财务总监审批（APPROVAL_REQUIRED_CREDIT_LIMIT_EXCEEDED）",
                        "信用冻结客户严禁开单确认（CUSTOMER_CREDIT_BLOCKED）",
                        "应收余额与凭证流水恒等守恒（BalanceLedger）",
                    ],
                },
            }

    def _available_actions_for(
        self,
        order: SalesOrder,
        cust_info: dict[str, Any],
        delivery: Delivery | None,
        invoice: Invoice | None,
        wc: WorkCard | None,
        actor: Actor,
    ) -> list[dict[str, Any]]:
        actions: list[dict[str, Any]] = []
        if order.status == "draft":
            actions.append(
                {
                    "action": "confirm_sales_order",
                    "label": "确认接单并下发仓库",
                    "params": {"order": order.order_id},
                    "tone": "warn" if cust_info.get("draft_over_limit") else "primary",
                    "hint": "超授信将自动拦截并推送财务总监审批"
                    if cust_info.get("draft_over_limit")
                    else "确认订单并向仓库推送待发货交货单",
                }
            )
        elif order.status in ("confirmed", "partially_shipped"):
            rem = (
                (delivery.ordered_qty - delivery.shipped_qty)
                if delivery
                else order.quantity
            )
            actions.append(
                {
                    "action": "ship_order_delivery",
                    "label": f"仓库确认全部出库（剩 {rem} 吨）",
                    "params": {"order": order.order_id},
                    "tone": "primary",
                    "hint": "执行物理出库并更新交货单状态",
                }
            )
            # 故意提供一个“测试红线”按钮，让老板/CIO 现场测试未发货强行开票如何被铁律秒拦
            actions.append(
                {
                    "action": "issue_and_post_invoice",
                    "label": "测试护栏：未发货强行开票",
                    "params": {"order": order.order_id},
                    "tone": "danger",
                    "hint": "演练 AI 幻觉违规动作被本体铁律当场拒收、零账面污染",
                }
            )
        elif order.status == "shipped":
            actions.append(
                {
                    "action": "issue_and_post_invoice",
                    "label": f"财务开具并过账发票（{_wan(order.total_cents)}）",
                    "params": {"order": order.order_id},
                    "tone": "primary",
                    "hint": "生成应收发票、记账凭证并实时累加客户应收台账",
                }
            )
        elif order.status == "invoiced":
            rem_cents = (
                (invoice.amount_cents - invoice.paid_cents)
                if invoice
                else order.total_cents
            )
            actions.append(
                {
                    "action": "record_customer_payment",
                    "label": f"登记全额回款核销（{_wan(rem_cents)}）",
                    "params": {"order": order.order_id, "payment_cents": rem_cents},
                    "tone": "success",
                    "hint": "回款入账、冲减客户应收余额并立即释放授信额度",
                }
            )
        return actions

    def simulate_whatif(
        self, role_key: str, action: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        """在真实 ``runtime.fork()`` 反事实沙盘里推演，产出「当前实况 vs 推演结果」左右对照。"""
        with self._lock:
            actor, preset = self._actor_for(role_key)
            before_metrics = self._compute_metrics(self.runtime)
            order_id = str(params.get("order") or "")
            order_before = (
                self.runtime.get_object(SalesOrder, order_id, _SYSTEM_ACTOR)
                if order_id
                else None
            )
            cust_id = order_before.customer if order_before else ""
            cust_before = (
                self.runtime.get_object(Customer, cust_id, _SYSTEM_ACTOR)
                if cust_id
                else None
            )
            ar_before = (
                get_customer_ar_balance(self.runtime, cust_id) if cust_id else 0
            )

            # 真实克隆平行世界沙盘（world_mode="counterfactual"，主库零写入！）
            sandbox_rt = self.runtime.fork()
            ok = False
            error_code = ""
            error_msg = ""
            human_reason = ""
            diff_dict: dict[str, Any] = {}
            after_metrics = before_metrics
            ar_after = ar_before
            order_status_after = order_before.status if order_before else ""

            try:
                res = sandbox_rt.submit_action(
                    f"WHATIF-{uuid.uuid4().hex[:8]}", action, params, actor
                )
                ok = True
                diff_dict = res.get("diff") or {}
                after_metrics = self._compute_metrics(sandbox_rt)
                if cust_id:
                    ar_after = get_customer_ar_balance(sandbox_rt, cust_id)
                if order_id:
                    o_after = sandbox_rt.get_object(SalesOrder, order_id, _SYSTEM_ACTOR)
                    if o_after:
                        order_status_after = o_after.status
            except InvariantError as exc:
                error_code = str(exc.code or "INVARIANT_VIOLATION")
                error_msg = str(exc)
                human_reason = ERROR_CN.get(error_code, error_msg)
            except Exception as exc:
                error_code = type(exc).__name__
                error_msg = str(exc)
                human_reason = error_msg

            self._record_pulse(
                kind="simulated" if ok else "blocked",
                actor_label=preset["label"],
                summary=f"沙盘推演「{ACTION_CN.get(action, action)}」({order_id}) → "
                + ("推演通过，可安全提交" if ok else f"沙盘预警拦截：{human_reason}"),
                tool_chain=[preset["label"], "fork() 反事实沙盘", "规则校验引擎"],
                detail="主账本零写入、零污染",
                code=error_code,
            )

            return {
                "ok": ok,
                "action": action,
                "action_cn": ACTION_CN.get(action, action),
                "params": params,
                "order_id": order_id,
                "customer_name": cust_before.name if cust_before else "",
                "credit_limit_cents": cust_before.credit_limit_cents if cust_before else 0,
                "error_code": error_code,
                "error_message": error_msg,
                "human_reason": human_reason,
                "needs_approval": error_code.startswith("APPROVAL_REQUIRED_"),
                "before": {
                    "order_status_cn": ORDER_STATUS_CN.get(
                        order_before.status, order_before.status
                    )
                    if order_before
                    else "-",
                    "customer_ar_cents": ar_before,
                    "total_ar_cents": before_metrics["total_ar_cents"],
                    "paid_cash_cents": before_metrics["paid_cash_cents"],
                    "collection_rate": before_metrics["collection_rate"],
                    "pending_ship_count": before_metrics["pending_ship_count"],
                },
                "after": {
                    "order_status_cn": ORDER_STATUS_CN.get(
                        order_status_after, order_status_after
                    )
                    if order_status_after
                    else "-",
                    "customer_ar_cents": ar_after,
                    "total_ar_cents": after_metrics["total_ar_cents"],
                    "paid_cash_cents": after_metrics["paid_cash_cents"],
                    "collection_rate": after_metrics["collection_rate"],
                    "pending_ship_count": after_metrics["pending_ship_count"],
                },
                "diff": diff_dict,
            }

    def execute_action(
        self, role_key: str, action: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        """正式执行业务动作；若触发超授信审批，则自动签发真实 M1 ``WorkCard``。"""
        with self._lock:
            actor, preset = self._actor_for(role_key)
            order_id = str(params.get("order") or "")
            run_id = f"RUN-{uuid.uuid4().hex[:8].upper()}"

            try:
                res = submit_or_open_work_card(
                    self.runtime,
                    run_id,
                    action,
                    params,
                    actor,
                    target_object_type="SalesOrder",
                    target_object_id=order_id or "UNKNOWN",
                    assignee_role="finance_director",
                    assignee_dept="财务风控中心",
                    card_id=f"WC-{uuid.uuid4().hex[:6].upper()}",
                    external_ref=f"ERP-{order_id}",
                )
            except InvariantError as exc:
                code = str(exc.code or "INVARIANT_VIOLATION")
                human = ERROR_CN.get(code, str(exc))
                self._record_pulse(
                    kind="blocked",
                    actor_label=preset["label"],
                    summary=f"执行「{ACTION_CN.get(action, action)}」({order_id}) 被铁律拦截：{human}",
                    tool_chain=[preset["label"], "本体写门禁", "被拒审计账本"],
                    detail=str(exc),
                    run_id=run_id,
                    code=code,
                )
                return {
                    "status": "REJECTED",
                    "code": code,
                    "message": human,
                    "raw_error": str(exc),
                }
            except Exception as exc:
                return {
                    "status": "ERROR",
                    "code": type(exc).__name__,
                    "message": str(exc),
                }

            if res.get("status") == "AWAITING_WORK_CARD":
                card_id = res.get("card_id", "")
                self._record_pulse(
                    kind="approval",
                    actor_label=preset["label"],
                    summary=f"确认 {order_id} 触发超授信红线 → 自动签发财务总监待批工单 {card_id}",
                    tool_chain=[preset["label"], "本体风控拦截", "财务总监 WorkCard"],
                    detail=str(res.get("error_message", "")),
                    run_id=run_id,
                    code=str(res.get("error_code", "")),
                )
                return {
                    "status": "WORK_CARD_OPENED",
                    "card_id": card_id,
                    "message": f"超授信自动拦截，已生成财务总监待批工单 {card_id}（可切换「总经理/财务总监」角色审批）",
                }

            self._record_pulse(
                kind="committed",
                actor_label=preset["label"],
                summary=f"已执行「{ACTION_CN.get(action, action)}」({order_id})，ERP 同步回读确认并写入审计账本",
                tool_chain=[preset["label"], "本体同态结算", "华夏 ERP / 财务总账"],
                detail=f"run_id={run_id}",
                run_id=run_id,
            )
            return {
                "status": "COMMITTED",
                "run_id": run_id,
                "message": f"已正式执行「{ACTION_CN.get(action, action)}」({order_id}) 并完成回读核验。",
            }

    def resolve_work_card(
        self, role_key: str, card_id: str, decision: str, note: str = ""
    ) -> dict[str, Any]:
        """财务总监批准（在 $t_1$ 重算执行）或驳回 ``WorkCard``。"""
        with self._lock:
            actor, preset = self._actor_for(role_key)
            try:
                if decision == "approve":
                    res = settle_work_card(
                        self.runtime,
                        card_id,
                        actor,
                        resolution_note=note or "总经理/财务总监特批放行",
                        external_ref=f"APPROVE-{card_id}",
                    )
                    self._record_pulse(
                        kind="committed",
                        actor_label=preset["label"],
                        summary=f"已批准审批工单 {card_id} → 系统按最新实时状态重算校验通过，已落账并下发仓库",
                        tool_chain=["财务总监裁决", "t1 防幻读重算", "华夏 ERP / 仓库 WMS"],
                        detail=note or "特批放行",
                        run_id=str(res.get("action_run_id", "")),
                    )
                    return {
                        "status": "APPROVED",
                        "message": f"工单 {card_id} 已批准并按最新实况重算落账！",
                    }
                else:
                    self.runtime.submit_action(
                        f"REJ-{card_id}-{uuid.uuid4().hex[:6]}",
                        "reject_work_card",
                        {
                            "card_id": card_id,
                            "resolution_note": note or "授信风险偏高，请先催收老账再下单",
                        },
                        actor,
                    )
                    self._record_pulse(
                        kind="blocked",
                        actor_label=preset["label"],
                        summary=f"已驳回审批工单 {card_id}（{note or '请先收回老账'}），原账本零变更",
                        tool_chain=["财务总监裁决", "WorkCard 驳回", "销售回执"],
                        detail=note,
                    )
                    return {
                        "status": "REJECTED_CARD",
                        "message": f"工单 {card_id} 已驳回。",
                    }
            except InvariantError as exc:
                code = str(exc.code or "WORK_CARD_ERROR")
                human = ERROR_CN.get(code, str(exc))
                return {"status": "ERROR", "code": code, "message": human}
            except Exception as exc:
                return {"status": "ERROR", "code": type(exc).__name__, "message": str(exc)}

    def run_mcts_planning(self, customer_id: str = "CUST-HBJG") -> dict[str, Any]:
        """真实调用 ``OntologyMCTSPlanner`` 在反事实空间做多步经营决策规划！"""
        with self._lock:
            cust = self.runtime.get_object(Customer, customer_id, _SYSTEM_ACTOR)
            if cust is None:
                return {"ok": False, "message": f"未找到客户 {customer_id}"}

            def _gen_candidates(rt: OntologyRuntime, step_idx: int) -> list[CandidateAction]:
                c_orders = [
                    o
                    for o in rt.query_objects(SalesOrder, _SYSTEM_ACTOR)
                    if o.customer == customer_id
                ]
                invs = {
                    i.order: i
                    for i in rt.query_objects(Invoice, _SYSTEM_ACTOR)
                    if i.customer == customer_id
                }
                cands: list[CandidateAction] = []
                for o in c_orders:
                    if o.status == "invoiced":
                        inv = invs.get(o.order_id)
                        rem = (inv.amount_cents - inv.paid_cents) if inv else o.total_cents
                        if rem > 0:
                            cands.append(
                                CandidateAction(
                                    action="record_customer_payment",
                                    params={"order": o.order_id, "payment_cents": rem},
                                    prior=0.45,
                                    label=f"先催收老账 {o.order_id}（回笼 {_wan(rem)}，释放授信）",
                                )
                            )
                    elif o.status == "draft":
                        cands.append(
                            CandidateAction(
                                action="confirm_sales_order",
                                params={"order": o.order_id},
                                prior=0.35,
                                label=f"确认新单 {o.order_id}（{_wan(o.total_cents)}）",
                            )
                        )
                    elif o.status in ("confirmed", "partially_shipped"):
                        cands.append(
                            CandidateAction(
                                action="ship_order_delivery",
                                params={"order": o.order_id},
                                prior=0.5,
                                label=f"仓库发货出库 {o.order_id}",
                            )
                        )
                    elif o.status == "shipped":
                        cands.append(
                            CandidateAction(
                                action="issue_and_post_invoice",
                                params={"order": o.order_id},
                                prior=0.5,
                                label=f"开具发票入账 {o.order_id}",
                            )
                        )
                return cands

            def _value_fn(rt: OntologyRuntime) -> float:
                # 经营价值函数：已回款现金流 × 1.0 + 已发货/确认营收 × 0.45 - 未收应收风险 × 0.15
                c_orders = [
                    o
                    for o in rt.query_objects(SalesOrder, _SYSTEM_ACTOR)
                    if o.customer == customer_id
                ]
                invs = [
                    i
                    for i in rt.query_objects(Invoice, _SYSTEM_ACTOR)
                    if i.customer == customer_id
                ]
                paid = sum(i.paid_cents for i in invs)
                ar = get_customer_ar_balance(rt, customer_id)
                progressed = sum(
                    o.total_cents
                    for o in c_orders
                    if o.status in ("confirmed", "partially_shipped", "shipped", "invoiced", "paid")
                )
                return (paid * 1.0 + progressed * 0.45 - ar * 0.15) / 1_000_000.0

            with OntologyMCTSPlanner(
                self.runtime,
                AI_AGENT,
                candidate_generator=_gen_candidates,
                value_fn=_value_fn,
                simulations=48,
                max_steps=4,
                seed=42,
            ) as planner:
                result = planner.search()

            # 计算当前状态价值与最优方案落地后的财务对比
            before_val = _value_fn(self.runtime)
            before_ar = get_customer_ar_balance(self.runtime, customer_id)
            before_cash = sum(
                i.paid_cents
                for i in self.runtime.query_objects(Invoice, _SYSTEM_ACTOR)
                if i.customer == customer_id
            )
            sim_rt = self.runtime.fork()
            for idx, step in enumerate(result.best_plan):
                sim_rt.submit_action(
                    f"MCTS-PREVIEW-{idx}", step.action, step.params, AI_AGENT
                )
            after_ar = get_customer_ar_balance(sim_rt, customer_id)
            after_cash = sum(
                i.paid_cents
                for i in sim_rt.query_objects(Invoice, _SYSTEM_ACTOR)
                if i.customer == customer_id
            )

            plan_payload = {
                "ok": True,
                "customer_id": customer_id,
                "customer_name": cust.name,
                "simulations": result.simulations,
                "forks_created": result.forks_created,
                "pruned_illegal_nodes": result.pruned_illegal_nodes,
                "pruned_reasons": [
                    {
                        "label": e.get("label", ""),
                        "code": e.get("code", ""),
                        "human": ERROR_CN.get(str(e.get("code", "")), str(e.get("error", ""))),
                    }
                    for e in result.pruned_errors[:4]
                ],
                "best_plan": [
                    {
                        "step": i + 1,
                        "action": c.action,
                        "action_cn": ACTION_CN.get(c.action, c.action),
                        "params": c.params,
                        "label": c.label,
                    }
                    for i, c in enumerate(result.best_plan)
                ],
                "before": {
                    "value_score": round(before_val, 1),
                    "ar_cents": before_ar,
                    "cash_cents": before_cash,
                },
                "after": {
                    "value_score": round(result.best_value, 1),
                    "ar_cents": after_ar,
                    "cash_cents": after_cash,
                },
            }
            self.last_mcts_plan = plan_payload

            self._record_pulse(
                kind="mcts",
                actor_label="MCTS 经营规划引擎",
                summary=f"针对「{cust.name}」在纯内存沙盘完成 {result.simulations} 轮推演，自动剪除 {result.pruned_illegal_nodes} 条违规死局，产出 {len(result.best_plan)} 步最优合法路径",
                tool_chain=["AlphaGo MCTS", "fork() 反事实沙盘", "经营价值函数"],
                detail=f"预计回笼现金 {_wan(after_cash - before_cash)}，主库零污染",
            )
            return plan_payload

    def adopt_mcts_plan(self) -> dict[str, Any]:
        """一键采纳并按顺序正式提交最近一次 MCTS 推演出的最优合法路径。"""
        with self._lock:
            if not self.last_mcts_plan or not self.last_mcts_plan.get("best_plan"):
                return {"status": "ERROR", "message": "请先运行一次 AI 多步推演（MCTS）"}
            steps = self.last_mcts_plan["best_plan"]
            executed = []
            for st in steps:
                run_id = f"MCTS-EXEC-{uuid.uuid4().hex[:6].upper()}"
                self.runtime.submit_action(run_id, st["action"], st["params"], AI_AGENT)
                executed.append(st["label"])
            cname = self.last_mcts_plan["customer_name"]
            self._record_pulse(
                kind="committed",
                actor_label="总经理采纳 MCTS 方案",
                summary=f"已一键执行「{cname}」{len(executed)} 步最优路径（{' → '.join(executed)}），ERP/财务已闭环核验",
                tool_chain=["人类拍板采纳", "本体同态执行", "华夏 ERP / 仓库 / 财务"],
                detail="零违规、全量审计留痕",
            )
            self.last_mcts_plan = None
            return {
                "status": "COMMITTED",
                "message": f"已按最优路径顺序完成 {len(executed)} 步业务闭环！",
                "steps": executed,
            }


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>华北钢铁贸易集团 · 企业经营数字孪生中枢</title>
<style>
  :root {
    --bg: #080d18;
    --bg2: #0f172a;
    --panel: #111b2e;
    --panel-hover: #17233b;
    --line: #21304d;
    --line-strong: #32476d;
    --text: #e2e8f0;
    --muted: #8ea3bd;
    --dim: #64748b;
    --blue: #38bdf8;
    --blue-bg: rgba(56, 189, 248, 0.12);
    --green: #34d399;
    --green-bg: rgba(52, 211, 153, 0.12);
    --amber: #fbbf24;
    --amber-bg: rgba(251, 191, 36, 0.14);
    --red: #f87171;
    --red-bg: rgba(248, 113, 113, 0.14);
    --violet: #a78bfa;
    --violet-bg: rgba(167, 139, 250, 0.14);
    --radius: 10px;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    background: radial-gradient(circle at 20% 0%, #101c34 0%, var(--bg) 55%);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
    font-size: 13px;
    line-height: 1.5;
    min-height: 100vh;
  }
  .num { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-variant-numeric: tabular-nums; }
  /* Top Header */
  header {
    position: sticky; top: 0; z-index: 40;
    display: flex; align-items: center; justify-content: space-between; gap: 14px; flex-wrap: wrap;
    padding: 12px 20px;
    background: rgba(8, 13, 24, 0.92);
    backdrop-filter: blur(12px);
    border-bottom: 1px solid var(--line);
  }
  .brand { display: flex; align-items: center; gap: 12px; }
  .brand-mark {
    width: 34px; height: 34px; border-radius: 8px;
    background: linear-gradient(135deg, #0284c7, #6366f1);
    display: grid; place-items: center; font-weight: 800; color: #fff; font-size: 15px;
    box-shadow: 0 0 18px rgba(56, 189, 248, 0.25);
  }
  .brand h1 { font-size: 16px; font-weight: 700; letter-spacing: 0.3px; }
  .brand p { font-size: 11px; color: var(--muted); }
  .header-right { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .sys-pills { display: flex; gap: 6px; }
  .pill {
    display: inline-flex; align-items: center; gap: 5px;
    padding: 4px 9px; border-radius: 999px;
    font-size: 11px; border: 1px solid var(--line); background: var(--bg2); color: var(--muted);
  }
  .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--green); box-shadow: 0 0 8px var(--green); }
  .dot.amber { background: var(--amber); box-shadow: 0 0 8px var(--amber); }
  .dot.red { background: var(--red); box-shadow: 0 0 8px var(--red); animation: pulse 1.6s infinite; }
  @keyframes pulse { 0%,100% { opacity: 1; } 50% { opacity: 0.35; } }
  select, button {
    font: inherit; color: var(--text); background: var(--panel); border: 1px solid var(--line-strong);
    border-radius: 7px; padding: 6px 10px; cursor: pointer; transition: all .15s;
  }
  button:hover { background: var(--panel-hover); border-color: var(--blue); }
  button.primary { background: #0284c7; border-color: #38bdf8; color: #fff; font-weight: 600; }
  button.primary:hover { background: #0369a1; }
  button.violet { background: rgba(124, 58, 237, 0.25); border-color: var(--violet); color: #ddd6fe; font-weight: 600; }
  button.violet:hover { background: rgba(124, 58, 237, 0.4); }
  button.success { background: rgba(16, 185, 129, 0.22); border-color: var(--green); color: #a7f3d0; font-weight: 600; }
  button.warn { background: rgba(245, 158, 11, 0.2); border-color: var(--amber); color: #fde68a; font-weight: 600; }
  button.danger { background: rgba(239, 68, 68, 0.16); border-color: var(--red); color: #fecaca; }
  button.active-toggle { background: var(--violet-bg); border-color: var(--violet); color: #e9d5ff; }

  .container { max-width: 1580px; margin: 0 auto; padding: 16px 20px 28px; display: flex; flex-direction: column; gap: 16px; }

  /* KPI Strip */
  .kpi-grid { display: grid; grid-template-columns: repeat(6, 1fr); gap: 12px; }
  @media (max-width: 1200px) { .kpi-grid { grid-template-columns: repeat(3, 1fr); } }
  .kpi {
    background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius);
    padding: 13px 15px; cursor: pointer; transition: all .15s; position: relative; overflow: hidden;
  }
  .kpi:hover { border-color: var(--blue); transform: translateY(-1px); }
  .kpi.active { border-color: var(--blue); box-shadow: 0 0 0 1px var(--blue) inset; }
  .kpi.alert { border-color: rgba(248, 113, 113, 0.55); background: linear-gradient(180deg, rgba(248,113,113,0.08), var(--panel)); }
  .kpi.approval { border-color: rgba(251, 191, 36, 0.55); background: linear-gradient(180deg, rgba(251,191,36,0.08), var(--panel)); }
  .kpi-label { font-size: 11px; color: var(--muted); display: flex; justify-content: space-between; align-items: center; }
  .kpi-val { font-size: 22px; font-weight: 700; margin: 5px 0 2px; letter-spacing: -0.5px; }
  .kpi-sub { font-size: 11px; color: var(--dim); }

  /* Main Split */
  .main-grid { display: grid; grid-template-columns: 1.55fr 1fr; gap: 16px; align-items: start; }
  @media (max-width: 1120px) { .main-grid { grid-template-columns: 1fr; } }

  .card {
    background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius); overflow: hidden;
  }
  .card-hd {
    display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
    padding: 11px 15px; border-bottom: 1px solid var(--line); background: rgba(15, 23, 42, 0.65);
  }
  .card-hd h2 { font-size: 13.5px; font-weight: 700; display: flex; align-items: center; gap: 8px; }
  .card-hd small { font-size: 11px; color: var(--muted); }
  .card-bd { padding: 14px 15px; }

  /* Live Twin SVG */
  .twin-svg-wrap { width: 100%; overflow-x: auto; background: #0a101e; border-radius: 8px; border: 1px solid var(--line); }
  svg.twin-map { width: 100%; height: 390px; display: block; }
  .lane-title { fill: #64748b; font-size: 11px; font-weight: 600; letter-spacing: 0.6px; }
  .node-box { cursor: pointer; transition: opacity .15s; }
  .node-box:hover rect { stroke-width: 2px; filter: brightness(1.18); }

  /* Filter tabs & Table */
  .tabs { display: flex; gap: 6px; flex-wrap: wrap; }
  .tab {
    padding: 4px 10px; border-radius: 6px; font-size: 11.5px; background: transparent;
    border: 1px solid var(--line); color: var(--muted);
  }
  .tab.on { background: var(--blue-bg); border-color: var(--blue); color: #e0f2fe; font-weight: 600; }
  table { width: 100%; border-collapse: collapse; font-size: 12px; }
  th { text-align: left; color: var(--muted); font-weight: 600; padding: 8px 10px; border-bottom: 1px solid var(--line); font-size: 11px; }
  td { padding: 9px 10px; border-bottom: 1px solid rgba(33, 48, 77, 0.55); vertical-align: middle; }
  tr.row-click { cursor: pointer; }
  tr.row-click:hover { background: rgba(56, 189, 248, 0.06); }
  tr.row-selected { background: rgba(56, 189, 248, 0.13) !important; }
  .tag {
    display: inline-flex; align-items: center; gap: 4px; padding: 2px 7px; border-radius: 999px;
    font-size: 11px; font-weight: 600; white-space: nowrap;
  }
  .tag.green { background: var(--green-bg); color: var(--green); }
  .tag.blue { background: var(--blue-bg); color: var(--blue); }
  .tag.amber { background: var(--amber-bg); color: var(--amber); }
  .tag.red { background: var(--red-bg); color: var(--red); }
  .tag.violet { background: var(--violet-bg); color: var(--violet); }
  .tag.gray { background: rgba(148,163,184,0.14); color: #cbd5e1; }

  .bar-bg { width: 76px; height: 6px; background: #1e293b; border-radius: 999px; overflow: hidden; display: inline-block; vertical-align: middle; margin-right: 6px; }
  .bar-fill { height: 100%; border-radius: 999px; }

  /* Decision Drawer */
  .decision-stack { display: flex; flex-direction: column; gap: 14px; }
  .action-list { display: flex; flex-direction: column; gap: 8px; margin-top: 10px; }
  .action-row {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding: 9px 11px; border-radius: 8px; border: 1px solid var(--line); background: var(--bg2);
  }
  .action-row .meta { flex: 1; }
  .action-row .meta b { display: block; font-size: 12.5px; }
  .action-row .meta span { font-size: 11px; color: var(--muted); }
  .action-btns { display: flex; gap: 6px; flex-shrink: 0; }

  /* What-If Compare */
  .compare-box {
    display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 10px;
  }
  .cmp-col {
    border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px; background: #0c1424;
  }
  .cmp-col.after-ok { border-color: rgba(52, 211, 153, 0.55); background: rgba(16, 185, 129, 0.06); }
  .cmp-col.after-bad { border-color: rgba(248, 113, 113, 0.6); background: rgba(239, 68, 68, 0.08); }
  .cmp-col h4 { font-size: 11.5px; color: var(--muted); margin-bottom: 6px; }
  .kv { display: flex; justify-content: space-between; font-size: 12px; padding: 3px 0; border-bottom: 1px dashed rgba(33,48,77,0.5); }
  .kv:last-child { border-bottom: none; }

  /* WorkCard */
  .wc-item {
    border: 1px solid rgba(251, 191, 36, 0.45); background: rgba(251, 191, 36, 0.05);
    border-radius: 8px; padding: 11px 12px; margin-bottom: 10px;
  }
  .wc-item.done { border-color: var(--line); background: var(--bg2); opacity: 0.72; }

  /* MCTS Box */
  .mcts-step {
    display: flex; align-items: center; gap: 8px; padding: 7px 10px;
    border-radius: 7px; background: rgba(167, 139, 250, 0.09); border: 1px solid rgba(167, 139, 250, 0.3);
    margin-bottom: 6px; font-size: 12px;
  }
  .step-num {
    width: 20px; height: 20px; border-radius: 50%; background: var(--violet); color: #0f172a;
    font-weight: 800; display: grid; place-items: center; font-size: 11px; flex-shrink: 0;
  }

  /* Bottom Pulse */
  .pulse-list { display: flex; flex-direction: column; gap: 6px; max-height: 220px; overflow-y: auto; }
  .pulse-item {
    display: grid; grid-template-columns: 64px 104px 1fr auto; gap: 10px; align-items: center;
    padding: 7px 10px; border-radius: 7px; background: var(--bg2); border: 1px solid var(--line); font-size: 12px;
  }
  .chain { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; }
  .chain span { font-size: 10.5px; padding: 2px 6px; border-radius: 4px; background: #1e293b; color: #cbd5e1; }

  /* Architect Drawer (hidden by default!) */
  .arch-drawer {
    display: none; border: 1px dashed var(--violet); background: #0c1222; border-radius: var(--radius); padding: 14px 16px;
  }
  .arch-drawer.open { display: block; }
  pre.json-box {
    background: #070b14; border: 1px solid var(--line); border-radius: 7px; padding: 10px;
    font-size: 11px; color: #93c5fd; overflow-x: auto; max-height: 220px;
  }

  .toast {
    position: fixed; right: 20px; bottom: 20px; z-index: 90; max-width: 440px;
    padding: 11px 15px; border-radius: 9px; font-size: 12.5px; font-weight: 600;
    background: #1e293b; border: 1px solid var(--blue); color: #fff;
    box-shadow: 0 12px 32px rgba(0,0,0,0.45); display: none;
  }
  .toast.show { display: block; }
  .toast.ok { border-color: var(--green); }
  .toast.err { border-color: var(--red); }
  .toast.warn { border-color: var(--amber); }
</style>
</head>
<body>

<header>
  <div class="brand">
    <div class="brand-mark">孪</div>
    <div>
      <h1 id="company-title">华北钢铁贸易集团 · 经营数字孪生中枢</h1>
      <p id="company-sub">订单 × 仓储 × 财务 × 风控 实时一体 · 可分析 · 可反事实推演 · 可直接执行</p>
    </div>
  </div>
  <div class="header-right">
    <div class="sys-pills">
      <span class="pill"><span class="dot"></span>华夏 ERP · 实时对齐</span>
      <span class="pill"><span class="dot"></span>唐山中心仓 WMS</span>
      <span class="pill"><span class="dot amber"></span>审批协同 · 在线</span>
    </div>
    <label style="font-size:11.5px;color:var(--muted)">当前视角：
      <select id="roleSelect" onchange="onRoleChange()"></select>
    </label>
    <button id="archToggleBtn" onclick="toggleArchitect()">架构师透视：关</button>
    <button onclick="resetDemo()">重置演练场景</button>
  </div>
</header>

<div class="container">
  <!-- 1. Executive KPI Pulse -->
  <section class="kpi-grid" id="kpiGrid"></section>

  <!-- 2. Architect X-Ray (hidden by default so business users see zero engine jargon) -->
  <section class="arch-drawer" id="archDrawer">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px">
      <div>
        <strong style="color:#ddd6fe;font-size:13.5px">架构师透视层（M2 Pure Runtime 真实运行态）</strong>
        <span style="font-size:11.5px;color:var(--muted);margin-left:8px">证明本大屏 100% 由 OpenOntology 微内核 + 写门禁 + 追加式审计账本驱动，非前端模拟</span>
      </div>
      <span class="tag violet" id="archFpBadge"></span>
    </div>
    <div style="display:grid;grid-template-columns:1fr 1.6fr;gap:12px">
      <div>
        <div style="font-size:11.5px;color:var(--muted);margin-bottom:5px">生效中的业务铁律不变量（@spec.invariant）与状态指纹</div>
        <div id="archInvariants" style="margin-bottom:8px;display:flex;flex-direction:column;gap:4px"></div>
        <pre class="json-box" id="archFpJson"></pre>
      </div>
      <div>
        <div style="font-size:11.5px;color:var(--muted);margin-bottom:5px">不可删因果审计账本（ontology_action_runs · 最新 25 条）</div>
        <div style="max-height:245px;overflow-y:auto;border:1px solid var(--line);border-radius:7px">
          <table>
            <thead><tr><th>Run ID</th><th>动作</th><th>角色</th><th>状态</th><th>拦截码 / 变更对象数</th></tr></thead>
            <tbody id="archRunsBody"></tbody>
          </table>
        </div>
      </div>
    </div>
  </section>

  <!-- 3. Main Workspace: Left (Live Twin Map + Drilldown Table) | Right (Context Decision + What-if + MCTS + WorkCards) -->
  <div class="main-grid">
    <div style="display:flex;flex-direction:column;gap:16px">
      <!-- Live Enterprise Object Topology -->
      <section class="card">
        <div class="card-hd">
          <h2>实时企业经营全景图 <span class="tag blue">点击任意客户或订单节点，直接联动右侧沙盘</span></h2>
          <small>客户授信池 → 销售订单枢纽 → 仓库出库 / 财务开票 → 工具闭环</small>
        </div>
        <div class="card-bd">
          <div class="twin-svg-wrap">
            <svg class="twin-map" id="twinSvg" viewBox="0 0 920 390"></svg>
          </div>
        </div>
      </section>

      <!-- Drilldown BI Table -->
      <section class="card">
        <div class="card-hd">
          <div class="tabs" id="viewTabs">
            <button class="tab on" data-mode="orders" onclick="setListMode('orders')">订单履约明细</button>
            <button class="tab" data-mode="customers" onclick="setListMode('customers')">客户授信与应收台账</button>
          </div>
          <div class="tabs" id="filterTabs">
            <button class="tab on" data-f="all" onclick="setFilter('all')">全部</button>
            <button class="tab" data-f="alert" onclick="setFilter('alert')">仅看风险预警</button>
            <button class="tab" data-f="ship" onclick="setFilter('ship')">待发货履约</button>
            <button class="tab" data-f="invoice" onclick="setFilter('invoice')">待开票 / 催回款</button>
          </div>
        </div>
        <div class="card-bd" style="padding:0;max-height:380px;overflow-y:auto">
          <table>
            <thead id="tableHead"></thead>
            <tbody id="tableBody"></tbody>
          </table>
        </div>
      </section>
    </div>

    <!-- Right Column: Decision Workbench -->
    <div class="decision-stack">
      <!-- Pending Approvals (Human Value Network) -->
      <section class="card" id="approvalCard">
        <div class="card-hd">
          <h2>待领导拍板工单 <span class="tag amber" id="wcCountTag">0 待批</span></h2>
          <small>人类价值裁决 · 审批通过后按最新实况重算执行</small>
        </div>
        <div class="card-bd" id="workCardList"></div>
      </section>

      <!-- Context Action + What-if Counterfactual Sandbox -->
      <section class="card">
        <div class="card-hd">
          <h2 id="ctxTitle">单据决策与反事实沙盘</h2>
          <span class="tag gray" id="ctxBadge">请选择左侧订单或客户</span>
        </div>
        <div class="card-bd" id="ctxBody"></div>
      </section>

      <!-- AlphaGo MCTS Multi-Step Planner -->
      <section class="card">
        <div class="card-hd">
          <h2>AI 多步经营规划（MCTS 沙盘寻优）</h2>
          <button class="violet" onclick="runMcts()">针对当前风险客户推演最优路径</button>
        </div>
        <div class="card-bd" id="mctsBody">
          <p style="color:var(--muted);font-size:12px">
            例如面对「华北建工集团」超授信 60 万的紧急大单 <code>SO-2026-108</code>：直接硬推会被风控红线拦下；点击右上角按钮，系统会在纯内存反事实空间中做 48 轮蒙特卡洛树搜索，自动对比所有合法经营路径并算出最优解。
          </p>
        </div>
      </section>
    </div>
  </div>

  <!-- 4. Bottom Tool Loop Pulse -->
  <section class="card">
    <div class="card-hd">
      <h2>实时执行与工具闭环脉搏</h2>
      <small>AlphaGo 闭环实录：策略提议 → 本体沙盘推演 → 人类裁决 / 规则护栏 → ERP · 仓储 · 财务回读确认</small>
    </div>
    <div class="card-bd">
      <div class="pulse-list" id="pulseList"></div>
    </div>
  </section>
</div>

<div class="toast" id="toast"></div>

<script>
let STATE = null;
let ROLE = 'finance_director';
let LIST_MODE = 'orders';
let FILTER = 'all';
let SELECTED_ORDER_ID = 'SO-2026-108';
let SELECTED_CUST_ID = 'CUST-HBJG';
let LAST_WHATIF = null;
let ARCH_OPEN = false;

const wan = (cents) => '¥' + (Number(cents || 0) / 1000000).toFixed(1) + '万';
const esc = (s) => String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');

function showToast(msg, cls='ok') {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.className = 'toast show ' + cls;
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.remove('show'), 4200);
}

async function api(url, body=null) {
  const opt = body ? { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body) } : {};
  const res = await fetch(url, opt);
  return await res.json();
}

async function refresh() {
  STATE = await api('/api/snapshot?role=' + encodeURIComponent(ROLE));
  renderAll();
}

function onRoleChange() {
  ROLE = document.getElementById('roleSelect').value;
  LAST_WHATIF = null;
  refresh();
}

function toggleArchitect() {
  ARCH_OPEN = !ARCH_OPEN;
  document.getElementById('archDrawer').classList.toggle('open', ARCH_OPEN);
  const btn = document.getElementById('archToggleBtn');
  btn.textContent = ARCH_OPEN ? '架构师透视：开' : '架构师透视：关';
  btn.classList.toggle('active-toggle', ARCH_OPEN);
}

async function resetDemo() {
  await api('/api/reset', {});
  LAST_WHATIF = null;
  SELECTED_ORDER_ID = 'SO-2026-108';
  SELECTED_CUST_ID = 'CUST-HBJG';
  showToast('已重置为初始华北钢贸经营态势', 'ok');
  await refresh();
}

function setListMode(mode) {
  LIST_MODE = mode;
  document.querySelectorAll('#viewTabs .tab').forEach(b => b.classList.toggle('on', b.dataset.mode === mode));
  renderTable();
}

function setFilter(f) {
  FILTER = f;
  document.querySelectorAll('#filterTabs .tab').forEach(b => b.classList.toggle('on', b.dataset.f === f));
  renderTable();
}

function selectOrder(oid) {
  SELECTED_ORDER_ID = oid;
  const o = STATE.orders.find(x => x.order_id === oid);
  if (o) SELECTED_CUST_ID = o.customer_id;
  LAST_WHATIF = null;
  renderAll();
}

function selectCustomer(cid) {
  SELECTED_CUST_ID = cid;
  const o = STATE.orders.find(x => x.customer_id === cid && x.has_alert) || STATE.orders.find(x => x.customer_id === cid);
  if (o) SELECTED_ORDER_ID = o.order_id;
  LAST_WHATIF = null;
  renderAll();
}

function renderAll() {
  if (!STATE) return;
  const roleSel = document.getElementById('roleSelect');
  if (!roleSel.options.length) {
    roleSel.innerHTML = STATE.roles.map(r => `<option value="${esc(r.key)}">${esc(r.label)}（${esc(r.dept)}）</option>`).join('');
  }
  roleSel.value = ROLE;
  renderKpis();
  renderTwinSvg();
  renderTable();
  renderWorkCards();
  renderContextPanel();
  renderMctsPanel();
  renderPulse();
  renderArchitect();
}

function renderKpis() {
  const m = STATE.metrics;
  const cards = [
    { key:'all', cls:'', label:'在手订单总额', val: wan(m.total_order_cents), sub: `共 ${m.order_count} 笔活跃销售单` },
    { key:'invoice', cls:'', label:'已回款现金流', val: wan(m.paid_cash_cents), sub: `已开票回款率 ${m.collection_rate}%` },
    { key:'invoice', cls:'', label:'应收账款余额 (AR)', val: wan(m.total_ar_cents), sub: `${m.unpaid_invoice_count} 笔已开票待回款` },
    { key:'ship', cls:'', label:'待履约出库订单', val: `${m.pending_ship_count} 笔`, sub: `待发金额 ${wan(m.pending_ship_cents)}` },
    { key:'alert', cls: m.over_limit_count > 0 ? 'alert' : '', label:'风控拦截 / 超授信预警', val: `${m.over_limit_count} 笔预警`, sub: `累计护栏拦下 ${m.rejected_guard_count} 次违规` },
    { key:'alert', cls: m.open_work_cards > 0 ? 'approval' : '', label:'待领导拍板工单', val: `${m.open_work_cards} 张`, sub: m.open_work_cards > 0 ? '点击右侧直接审批放行' : '当前无阻塞审批' },
  ];
  document.getElementById('kpiGrid').innerHTML = cards.map(c => `
    <div class="kpi ${c.cls}" onclick="setListMode('orders');setFilter('${c.key}')">
      <div class="kpi-label"><span>${c.label}</span></div>
      <div class="kpi-val num">${c.val}</div>
      <div class="kpi-sub">${c.sub}</div>
    </div>
  `).join('');
}

function renderTwinSvg() {
  const svg = document.getElementById('twinSvg');
  // 选取 6 家代表性客户 + 其最关键的活跃订单，形成 4 泳道企业实况数字孪生流向图
  const featuredCusts = STATE.customers.slice(0, 6);
  const custPos = {};
  const ordPos = {};
  let parts = [];

  // 背景泳道标题
  const lanes = [
    { x: 18,  w: 210, title: '1. 核心客户与授信水位' },
    { x: 256, w: 230, title: '2. 活跃销售订单枢纽' },
    { x: 514, w: 196, title: '3. 仓储与财务履约节点' },
    { x: 738, w: 164, title: '4. 外部工具闭环' },
  ];
  lanes.forEach(l => {
    parts.push(`<rect x="${l.x}" y="12" width="${l.w}" height="366" rx="8" fill="#0d1526" stroke="#1b2944" />`);
    parts.push(`<text x="${l.x + 12}" y="31" class="lane-title">${l.title}</text>`);
  });

  // Lane 4: External Tools
  const tools = [
    { id:'T-ERP', y: 58,  label:'华夏 ERP 总账', sub:'账证守恒同步', color:'#34d399' },
    { id:'T-WMS', y: 138, label:'唐山中心仓 WMS', sub:'物理出库回读', color:'#38bdf8' },
    { id:'T-FIN', y: 218, label:'财税开票与回款', sub:'未发货禁开票', color:'#38bdf8' },
    { id:'T-MAN', y: 298, label:'领导审批 WorkCard', sub:`${STATE.metrics.open_work_cards} 张待拍板`, color: STATE.metrics.open_work_cards > 0 ? '#fbbf24' : '#34d399' },
  ];
  tools.forEach(t => {
    parts.push(`<g>
      <rect x="748" y="${t.y}" width="144" height="58" rx="7" fill="#111c32" stroke="${t.color}" stroke-opacity="0.7" />
      <circle cx="762" cy="${t.y + 21}" r="4" fill="${t.color}" />
      <text x="772" y="${t.y + 25}" fill="#e2e8f0" font-size="12" font-weight="600">${t.label}</text>
      <text x="760" y="${t.y + 44}" fill="#8ea3bd" font-size="10.5">${t.sub}</text>
    </g>`);
  });

  // Lane 3: Fulfillment Hubs
  const hubs = [
    { id:'H-APPROVE', y: 58,  label:'风控特批队列', val:`${STATE.metrics.over_limit_count} 笔超限`, color:'#f87171', targetY: 327 },
    { id:'H-SHIP',    y: 146, label:'待发交货单',   val:`${STATE.metrics.pending_ship_count} 笔待出库`, color:'#38bdf8', targetY: 167 },
    { id:'H-INV',     y: 234, label:'待开票订单',   val:`${STATE.metrics.pending_invoice_count} 笔已发待票`, color:'#fbbf24', targetY: 247 },
    { id:'H-AR',      y: 312, label:'应收核销池',   val:`AR ${wan(STATE.metrics.total_ar_cents)}`, color:'#34d399', targetY: 87 },
  ];
  hubs.forEach(h => {
    parts.push(`<path d="M 700 ${h.y + 26} C 722 ${h.y + 26}, 726 ${h.targetY}, 748 ${h.targetY}" fill="none" stroke="${h.color}" stroke-opacity="0.45" stroke-width="1.5" />`);
    parts.push(`<g>
      <rect x="524" y="${h.y}" width="176" height="52" rx="7" fill="#121e36" stroke="${h.color}" stroke-opacity="0.65" />
      <text x="536" y="${h.y + 21}" fill="#e2e8f0" font-size="12" font-weight="600">${h.label}</text>
      <text x="536" y="${h.y + 40}" fill="${h.color}" font-size="11" class="num">${h.val}</text>
    </g>`);
  });

  // Lane 1 & 2: Customers and their most critical active order
  featuredCusts.forEach((c, idx) => {
    const y = 46 + idx * 54;
    const selected = c.customer_id === SELECTED_CUST_ID;
    const stroke = c.risk_tier === 'BLOCKED' || c.draft_over_limit ? '#f87171' : (c.utilization_pct >= 80 ? '#fbbf24' : '#34d399');
    const barW = Math.min(100, c.utilization_pct) * 1.1;
    custPos[c.customer_id] = { x: 216, y: y + 23 };

    const ord = STATE.orders.find(o => o.customer_id === c.customer_id && o.status !== 'paid') || STATE.orders.find(o => o.customer_id === c.customer_id);
    if (ord) {
      const ordSelected = ord.order_id === SELECTED_ORDER_ID;
      const oStroke = ord.over_limit_cents > 0 ? '#f87171' : (ord.status === 'shipped' ? '#fbbf24' : (ord.status === 'paid' ? '#34d399' : '#38bdf8'));
      const hubY = ord.over_limit_cents > 0 ? 84 : (ord.status === 'confirmed' || ord.status === 'partially_shipped' ? 172 : (ord.status === 'shipped' ? 260 : 338));

      // Edge Customer -> Order
      parts.push(`<path d="M 218 ${y + 23} C 238 ${y + 23}, 244 ${y + 23}, 266 ${y + 23}" fill="none" stroke="${oStroke}" stroke-opacity="${ordSelected ? 0.95 : 0.45}" stroke-width="${ordSelected ? 2.4 : 1.4}" />`);
      // Edge Order -> Hub
      parts.push(`<path d="M 476 ${y + 23} C 498 ${y + 23}, 502 ${hubY}, 524 ${hubY}" fill="none" stroke="${oStroke}" stroke-opacity="${ordSelected ? 0.95 : 0.35}" stroke-width="${ordSelected ? 2.2 : 1.3}" />`);

      // Order Node
      parts.push(`<g class="node-box" onclick="selectOrder('${ord.order_id}')">
        <rect x="266" y="${y}" width="210" height="46" rx="7" fill="${ordSelected ? '#1a2b4c' : '#111b2e'}" stroke="${ordSelected ? '#38bdf8' : oStroke}" stroke-width="${ordSelected ? 2 : 1.1}" />
        <text x="276" y="${y + 18}" fill="#f8fafc" font-size="11.5" font-weight="600">${esc(ord.order_id)} · ${wan(ord.total_cents)}</text>
        <text x="276" y="${y + 35}" fill="${oStroke}" font-size="10.5">${esc(ord.status_cn)}${ord.over_limit_cents > 0 ? ' · 超授信 ' + wan(ord.over_limit_cents) : ''}</text>
      </g>`);
    }

    // Customer Node
    parts.push(`<g class="node-box" onclick="selectCustomer('${c.customer_id}')">
      <rect x="28" y="${y}" width="190" height="46" rx="7" fill="${selected ? '#192a47' : '#111b2e'}" stroke="${selected ? '#38bdf8' : stroke}" stroke-width="${selected ? 2 : 1.1}" />
      <text x="38" y="${y + 17}" fill="#f8fafc" font-size="12" font-weight="600">${esc(c.name)}</text>
      <rect x="38" y="${y + 27}" width="110" height="5" rx="2.5" fill="#1e293b" />
      <rect x="38" y="${y + 27}" width="${barW}" height="5" rx="2.5" fill="${stroke}" />
      <text x="154" y="${y + 33}" fill="${stroke}" font-size="10" class="num">${c.utilization_pct}%</text>
    </g>`);
  });

  svg.innerHTML = parts.join('');
}

function renderTable() {
  const thead = document.getElementById('tableHead');
  const tbody = document.getElementById('tableBody');
  if (LIST_MODE === 'customers') {
    thead.innerHTML = '<tr><th>客户名称</th><th>区域 / 行业</th><th>授信上限</th><th>当前应收 AR</th><th>额度占用</th><th>风控等级与备注</th></tr>';
    let rows = STATE.customers;
    if (FILTER === 'alert') rows = rows.filter(c => c.has_alert);
    tbody.innerHTML = rows.map(c => {
      const col = c.risk_tier === 'BLOCKED' || c.draft_over_limit ? 'var(--red)' : (c.utilization_pct >= 80 ? 'var(--amber)' : 'var(--green)');
      const tagCls = c.risk_tier === 'BLOCKED' ? 'red' : (c.risk_tier === 'WATCHLIST' ? 'amber' : 'green');
      return `<tr class="row-click ${c.customer_id === SELECTED_CUST_ID ? 'row-selected' : ''}" onclick="selectCustomer('${c.customer_id}')">
        <td><b>${esc(c.name)}</b><div style="font-size:10.5px;color:var(--dim)">${esc(c.customer_id)} · 负责：${esc(c.rep)}</div></td>
        <td>${esc(c.region)}<div style="font-size:10.5px;color:var(--dim)">${esc(c.sector)}</div></td>
        <td class="num">${wan(c.credit_limit_cents)}</td>
        <td class="num">${wan(c.ar_balance_cents)}</td>
        <td><span class="bar-bg"><span class="bar-fill" style="width:${Math.min(100,c.utilization_pct)}%;background:${col}"></span></span><span class="num">${c.utilization_pct}%</span></td>
        <td><span class="tag ${tagCls}">${esc(c.risk_tier_cn)}</span><div style="font-size:10.5px;color:var(--muted);margin-top:2px;max-width:230px">${esc(c.credit_hold_note || '-')}</div></td>
      </tr>`;
    }).join('');
  } else {
    thead.innerHTML = '<tr><th>订单编号</th><th>客户</th><th>货品规格</th><th>金额</th><th>状态 / 预警</th></tr>';
    let rows = STATE.orders;
    if (FILTER === 'alert') rows = rows.filter(o => o.has_alert);
    if (FILTER === 'ship') rows = rows.filter(o => o.status === 'confirmed' || o.status === 'partially_shipped');
    if (FILTER === 'invoice') rows = rows.filter(o => o.status === 'shipped' || o.status === 'invoiced');
    tbody.innerHTML = rows.map(o => {
      const stCls = o.over_limit_cents > 0 ? 'red' : (o.status === 'paid' ? 'green' : (o.status === 'shipped' || o.status === 'invoiced' ? 'amber' : 'blue'));
      return `<tr class="row-click ${o.order_id === SELECTED_ORDER_ID ? 'row-selected' : ''}" onclick="selectOrder('${o.order_id}')">
        <td class="num"><b>${esc(o.order_id)}</b></td>
        <td>${esc(o.customer_name)}</td>
        <td>${esc(o.product_summary)}</td>
        <td class="num"><b>${wan(o.total_cents)}</b></td>
        <td>
          <span class="tag ${stCls}">${esc(o.status_cn)}</span>
          ${o.over_limit_cents > 0 ? `<span class="tag red">超授信 ${wan(o.over_limit_cents)}</span>` : ''}
          ${o.open_work_card_id ? `<span class="tag amber">待批 ${esc(o.open_work_card_id)}</span>` : ''}
        </td>
      </tr>`;
    }).join('');
  }
}

function renderWorkCards() {
  const openCards = STATE.work_cards.filter(w => w.status === 'OPEN' || w.status === 'IN_PROGRESS');
  document.getElementById('wcCountTag').textContent = `${openCards.length} 待批`;
  const box = document.getElementById('workCardList');
  if (!STATE.work_cards.length) {
    box.innerHTML = '<div style="color:var(--muted);font-size:12px">暂无审批工单。</div>';
    return;
  }
  box.innerHTML = STATE.work_cards.slice(0, 4).map(w => {
    const isOpen = w.status === 'OPEN' || w.status === 'IN_PROGRESS';
    return `<div class="wc-item ${isOpen ? '' : 'done'}">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px">
        <b>${esc(w.card_id)} · ${esc(w.customer_name)} (${esc(w.target_order_id)})</b>
        <span class="tag ${isOpen ? 'amber' : (w.status === 'COMPLETED' ? 'green' : 'gray')}">${isOpen ? '等待拍板' : (w.status === 'COMPLETED' ? '已批准落账' : '已驳回')}</span>
      </div>
      <div style="font-size:11.5px;color:var(--muted);margin-bottom:6px">
        申请动作：${esc(w.requested_action_cn)}（金额 <b class="num" style="color:var(--text)">${wan(w.order_total_cents)}</b>）·
        当前应收 ${wan(w.current_ar_cents)} / 授信 ${wan(w.credit_limit_cents)}（超限 <b style="color:var(--red)">${wan(w.over_limit_cents)}</b>）
      </div>
      ${isOpen ? (w.can_current_role_approve ? `
        <div style="display:flex;gap:8px">
          <button class="success" onclick="resolveCard('${w.card_id}','approve')">批准并按最新实况重算执行</button>
          <button class="danger" onclick="resolveCard('${w.card_id}','reject')">驳回（先催老账）</button>
        </div>
      ` : `<div style="font-size:11px;color:var(--amber)">当前角色无审批权或受职责分离（SoD）约束，请在顶部切换「总经理 / 财务总监」拍板。</div>`)
      : `<div style="font-size:11px;color:var(--dim)">批复备注：${esc(w.resolution_note || '-')}</div>`}
    </div>`;
  }).join('');
}

function renderContextPanel() {
  const o = STATE.orders.find(x => x.order_id === SELECTED_ORDER_ID) || STATE.orders[0];
  if (!o) return;
  const c = STATE.customers.find(x => x.customer_id === o.customer_id);
  document.getElementById('ctxTitle').textContent = `${o.customer_name} · ${o.order_id}`;
  document.getElementById('ctxBadge').textContent = o.status_cn;
  document.getElementById('ctxBadge').className = 'tag ' + (o.over_limit_cents > 0 ? 'red' : 'blue');

  let html = `
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:10px">
      <div class="cmp-col">
        <h4>订单实况</h4>
        <div class="kv"><span>货品</span><b>${esc(o.product_summary)}</b></div>
        <div class="kv"><span>订单金额</span><b class="num">${wan(o.total_cents)}</b></div>
        <div class="kv"><span>出库进度</span><b class="num">${o.delivery ? (o.delivery.shipped_qty + ' / ' + o.delivery.ordered_qty + ' 吨') : '尚未生成交货单'}</b></div>
      </div>
      <div class="cmp-col">
        <h4>客户授信水位</h4>
        <div class="kv"><span>授信上限</span><b class="num">${c ? wan(c.credit_limit_cents) : '-'}</b></div>
        <div class="kv"><span>当前应收 AR</span><b class="num">${c ? wan(c.ar_balance_cents) : '-'}</b></div>
        <div class="kv"><span>风控状态</span><b>${c ? esc(c.risk_tier_cn) : '-'}</b></div>
      </div>
    </div>
    <div style="font-size:11.5px;color:var(--muted);margin-bottom:8px">风控备注：${c ? esc(c.credit_hold_note || '-') : '-'}</div>
  `;

  if (o.actions.length) {
    html += `<div class="action-list">` + o.actions.map((a, idx) => `
      <div class="action-row">
        <div class="meta"><b>${esc(a.label)}</b><span>${esc(a.hint)}</span></div>
        <div class="action-btns">
          <button onclick="runWhatIf(${idx})">沙盘推演</button>
          <button class="${esc(a.tone)}" onclick="runExecute(${idx})">正式执行</button>
        </div>
      </div>
    `).join('') + `</div>`;
  } else {
    html += `<div style="padding:10px;border-radius:8px;background:var(--green-bg);color:var(--green);font-size:12px">该订单已完成全流程履约与现金回笼闭环。</div>`;
  }

  if (LAST_WHATIF && LAST_WHATIF.order_id === o.order_id) {
    const w = LAST_WHATIF;
    html += `
      <div style="margin-top:12px;padding-top:10px;border-top:1px solid var(--line)">
        <div style="display:flex;justify-content:space-between;align-items:center">
          <b style="font-size:12.5px">What-if 反事实沙盘对照（${esc(w.action_cn)} · 主账本零写入）</b>
          <span class="tag ${w.ok ? 'green' : 'red'}">${w.ok ? '推演合法通过' : '规则铁律拦截'}</span>
        </div>
        ${!w.ok ? `<div style="margin-top:8px;padding:9px 11px;border-radius:7px;background:var(--red-bg);border:1px solid rgba(248,113,113,0.45);color:#fecaca;font-size:12px">
          <b>拦截说明：</b>${esc(w.human_reason)}
        </div>` : `
        <div class="compare-box">
          <div class="cmp-col">
            <h4>当前真实经营状态</h4>
            <div class="kv"><span>订单状态</span><b>${esc(w.before.order_status_cn)}</b></div>
            <div class="kv"><span>该客户应收 AR</span><b class="num">${wan(w.before.customer_ar_cents)}</b></div>
            <div class="kv"><span>集团现金回款</span><b class="num">${wan(w.before.paid_cash_cents)}</b></div>
            <div class="kv"><span>待发订单数</span><b class="num">${w.before.pending_ship_count} 笔</b></div>
          </div>
          <div class="cmp-col after-ok">
            <h4>沙盘推演后（预估终态）</h4>
            <div class="kv"><span>订单状态</span><b style="color:var(--green)">${esc(w.after.order_status_cn)}</b></div>
            <div class="kv"><span>该客户应收 AR</span><b class="num">${wan(w.after.customer_ar_cents)}</b></div>
            <div class="kv"><span>集团现金回款</span><b class="num" style="color:var(--green)">${wan(w.after.paid_cash_cents)}</b></div>
            <div class="kv"><span>待发订单数</span><b class="num">${w.after.pending_ship_count} 笔</b></div>
          </div>
        </div>`}
      </div>
    `;
  }
  document.getElementById('ctxBody').innerHTML = html;
}

function renderMctsPanel() {
  const p = STATE.last_mcts_plan;
  const el = document.getElementById('mctsBody');
  if (!p) return;
  const deltaCash = p.after.cash_cents - p.before.cash_cents;
  el.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
      <b>「${esc(p.customer_name)}」最优经营路径</b>
      <span class="tag violet">${p.simulations} 轮沙盘搜索 · 剪枝 ${p.pruned_illegal_nodes} 条违规死局</span>
    </div>
    <div class="compare-box" style="margin-bottom:10px">
      <div class="cmp-col">
        <h4>当前状态</h4>
        <div class="kv"><span>客户应收占用</span><b class="num">${wan(p.before.ar_cents)}</b></div>
        <div class="kv"><span>累计已收现金</span><b class="num">${wan(p.before.cash_cents)}</b></div>
        <div class="kv"><span>经营价值分</span><b class="num">${p.before.value_score}</b></div>
      </div>
      <div class="cmp-col after-ok">
        <h4>采纳 MCTS 最优方案后</h4>
        <div class="kv"><span>客户应收占用</span><b class="num">${wan(p.after.ar_cents)}</b></div>
        <div class="kv"><span>累计已收现金</span><b class="num" style="color:var(--green)">${wan(p.after.cash_cents)} (${deltaCash >= 0 ? '+' : ''}${wan(deltaCash)})</b></div>
        <div class="kv"><span>经营价值分</span><b class="num" style="color:var(--green)">${p.after.value_score}</b></div>
      </div>
    </div>
    ${p.best_plan.map(s => `<div class="mcts-step"><span class="step-num">${s.step}</span><span>${esc(s.label)}</span></div>`).join('')}
    ${p.pruned_reasons.length ? `<div style="font-size:11px;color:var(--red);margin:6px 0">已自动剪除的违规路径示例：${esc(p.pruned_reasons[0].label)}（${esc(p.pruned_reasons[0].human)}）</div>` : ''}
    <div style="margin-top:10px;display:flex;gap:8px">
      <button class="success" onclick="adoptMcts()">一键采纳并按顺序执行全部步骤</button>
    </div>
  `;
}

function renderPulse() {
  const mapTag = { committed:'green', blocked:'red', simulated:'blue', approval:'amber', mcts:'violet' };
  const mapTxt = { committed:'已落账回读', blocked:'护栏拦截', simulated:'沙盘预演', approval:'转人拍板', mcts:'MCTS 规划' };
  document.getElementById('pulseList').innerHTML = STATE.pulse.map(e => `
    <div class="pulse-item">
      <span class="num" style="color:var(--dim)">${esc(e.time)}</span>
      <span class="tag ${mapTag[e.kind] || 'gray'}">${mapTxt[e.kind] || e.kind}</span>
      <div><b>${esc(e.actor)}</b>：${esc(e.summary)}</div>
      <div class="chain">${(e.tool_chain || []).map(t => `<span>${esc(t)}</span>`).join('')}</div>
    </div>
  `).join('');
}

function renderArchitect() {
  const a = STATE.architect;
  document.getElementById('archFpBadge').textContent = `Objects=${a.fingerprint.objects} · Links=${a.fingerprint.links} · ActionRuns=${a.fingerprint.action_runs} · Vouchers=${a.voucher_count}`;
  document.getElementById('archInvariants').innerHTML = a.invariants.map(x => `<span class="tag violet">${esc(x)}</span>`).join('');
  document.getElementById('archFpJson').textContent = JSON.stringify(a.fingerprint, null, 2);
  document.getElementById('archRunsBody').innerHTML = a.action_runs.map(r => `
    <tr>
      <td class="num">${esc(r.run_id)}</td>
      <td>${esc(r.action_cn)}</td>
      <td>${esc(r.actor_role)}</td>
      <td><span class="tag ${r.status === 'COMMITTED' ? 'green' : 'red'}">${esc(r.status)}</span></td>
      <td style="font-size:11px;color:${r.error_code ? 'var(--red)' : 'var(--muted)'}">${esc(r.error_code || (r.diff_summary + ' objects updated'))}</td>
    </tr>
  `).join('');
}

async function runWhatIf(idx) {
  const o = STATE.orders.find(x => x.order_id === SELECTED_ORDER_ID);
  if (!o || !o.actions[idx]) return;
  const act = o.actions[idx];
  LAST_WHATIF = await api('/api/simulate', { role: ROLE, action: act.action, params: act.params });
  showToast(LAST_WHATIF.ok ? '沙盘推演通过，请核对左右经营指标对比' : '沙盘预警：' + LAST_WHATIF.human_reason, LAST_WHATIF.ok ? 'ok' : 'warn');
  await refresh();
}

async function runExecute(idx) {
  const o = STATE.orders.find(x => x.order_id === SELECTED_ORDER_ID);
  if (!o || !o.actions[idx]) return;
  const act = o.actions[idx];
  const res = await api('/api/execute', { role: ROLE, action: act.action, params: act.params });
  LAST_WHATIF = null;
  showToast(res.message, res.status === 'COMMITTED' ? 'ok' : (res.status === 'WORK_CARD_OPENED' ? 'warn' : 'err'));
  await refresh();
}

async function resolveCard(cardId, decision) {
  const res = await api('/api/workcard/resolve', { role: ROLE, card_id: cardId, decision });
  showToast(res.message, res.status === 'APPROVED' ? 'ok' : (res.status === 'REJECTED_CARD' ? 'warn' : 'err'));
  await refresh();
}

async function runMcts() {
  showToast('正在纯内存反事实空间执行 48 轮 MCTS 寻优...', 'ok');
  const res = await api('/api/mcts', { customer_id: SELECTED_CUST_ID || 'CUST-HBJG' });
  if (res.ok) showToast(`推演完成：找到 ${res.best_plan.length} 步最优合法路径，剪除 ${res.pruned_illegal_nodes} 条违规分支`, 'ok');
  else showToast(res.message || '推演失败', 'err');
  await refresh();
}

async function adoptMcts() {
  const res = await api('/api/mcts/adopt', {});
  showToast(res.message, res.status === 'COMMITTED' ? 'ok' : 'err');
  await refresh();
}

refresh();
</script>
</body>
</html>
"""


def start_digital_twin_server(
    host: str = "127.0.0.1", port: int = 8799
) -> tuple[ThreadingHTTPServer, ExecutiveDigitalTwinEngine]:
    engine = ExecutiveDigitalTwinEngine()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path in ("/", "/index.html"):
                raw = HTML_PAGE.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if parsed.path == "/api/snapshot":
                qs = urllib.parse.parse_qs(parsed.query)
                role = (qs.get("role") or ["finance_director"])[0]
                self._send_json(engine.snapshot(role))
                return
            self._send_json({"error": "not found"}, status=404)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            body = self._read_json()
            if parsed.path == "/api/simulate":
                self._send_json(
                    engine.simulate_whatif(
                        str(body.get("role") or "finance_director"),
                        str(body.get("action") or ""),
                        dict(body.get("params") or {}),
                    )
                )
                return
            if parsed.path == "/api/execute":
                self._send_json(
                    engine.execute_action(
                        str(body.get("role") or "finance_director"),
                        str(body.get("action") or ""),
                        dict(body.get("params") or {}),
                    )
                )
                return
            if parsed.path == "/api/workcard/resolve":
                self._send_json(
                    engine.resolve_work_card(
                        str(body.get("role") or "finance_director"),
                        str(body.get("card_id") or ""),
                        str(body.get("decision") or "approve"),
                        str(body.get("note") or ""),
                    )
                )
                return
            if parsed.path == "/api/mcts":
                self._send_json(
                    engine.run_mcts_planning(str(body.get("customer_id") or "CUST-HBJG"))
                )
                return
            if parsed.path == "/api/mcts/adopt":
                self._send_json(engine.adopt_mcts_plan())
                return
            if parsed.path == "/api/reset":
                engine.reset()
                self._send_json({"ok": True})
                return
            self._send_json({"error": "not found"}, status=404)

    server = ThreadingHTTPServer((host, port), Handler)
    return server, engine


def main() -> None:
    parser = argparse.ArgumentParser(description="华北钢贸集团 · 企业经营数字孪生 Demo")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8799)
    args = parser.parse_args()
    server, _ = start_digital_twin_server(args.host, args.port)
    print(f"企业经营数字孪生中枢已启动: http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
