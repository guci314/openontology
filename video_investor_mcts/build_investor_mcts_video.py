"""构建全中文、零英文字母的投资人路演视频 #4：蒙特卡洛沙盘多步推演演示 (1920x1080 H.264/AAC)。

真实调用 examples.mcts_world_model_demo 与 open_ontology.ClosedLoopMPCController 采集全部实验事实：
1. 显式业务价值函数 evaluate_world_value（总履约收入 − 派车总运费 − 未送达断供重罚）逐分支拆解；
2. 短视贪心亏损 -55,400 元 vs 蒙特卡洛树搜索 80 轮推演最优可达净值 +44,600 元（逆转十万元）；
3. 闭环滚动时域控制器（看 3 步落 1 步 → 看 2 步落 1 步 → 看 1 步落 1 步）应对无概率现场扰动；
渲染 7 幕高对比度零英文可视化大屏，经机器正则断言 [A-Za-z]+ 零命中与防遮挡几何断言后合成高清配音 MP4。
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

ROOT = Path("/Users/guci/work/open-ontology")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from examples import mcts_world_model_demo as m  # noqa: E402
from open_ontology import ClosedLoopMPCController, OntologyRuntime  # noqa: E402

VIDEO_DIR = ROOT / "video_investor_mcts"
FRAME_DIR = VIDEO_DIR / "frames"
AUDIO_DIR = VIDEO_DIR / "audio"
OUTPUT_MP4 = VIDEO_DIR / "mcts_investor_demo.mp4"
PACK_MP4 = ROOT / "路演视频合集" / "04-蒙特卡洛沙盘推演演示.mp4"

EDGE_TTS = "/Users/guci/.local/bin/edge-tts"
FFMPEG = "/opt/homebrew/bin/ffmpeg"
FFPROBE = "/opt/homebrew/bin/ffprobe"
VOICE = "zh-CN-YunxiNeural"
PAD_SECONDS = 0.45

ORDER_CN = {
    "ORD-1": ("一单 · 普通胰岛素补货", "常规药品"),
    "ORD-2": ("二单 · 移植器官与血浆急单", "救命急件"),
    "ORD-3": ("三单 · 郊区冷链疫苗配送", "时效疫苗"),
}
TRUCK_CN = {
    "TRK-FAST": ("王牌超低温快车", "二挡超低温 · 极速"),
    "TRK-MID": ("中型标准冷链车", "一挡冷藏 · 中速"),
    "TRK-HEAVY": ("长途重型冷链车", "一挡冷藏 · 慢速"),
}
COLD_CN = {1: "一挡常规冷藏", 2: "二挡超低温冷冻"}


def _yuan(val: float, signed: bool = False) -> str:
    n = int(round(abs(val)))
    if val < 0:
        return f"-¥{n:,}"
    if signed and val > 0:
        return f"+¥{n:,}"
    return f"¥{n:,}"


def _best_leaf(node: m.MCTSNode) -> m.MCTSNode:
    cur = node
    while cur.children:
        cur = max(cur.children.values(), key=lambda c: (c.visits, c.mean_value))
    return cur


def collect_live_facts() -> dict[str, Any]:
    demo = m.build_demo()
    rt = demo.runtime
    fp_before = m.state_fingerprint(rt)

    orders = [
        {
            "key": o.order_id,
            "name": ORDER_CN[o.order_id][0],
            "tag": ORDER_CN[o.order_id][1],
            "value": o.base_value,
            "eta": o.max_eta_hours,
            "cold": COLD_CN[o.min_cold_level],
            "penalty": o.penalty,
        }
        for o in sorted(rt.query_objects(m.EmergencyOrder, m.DISPATCHER), key=lambda x: x.order_id)
    ]
    trucks = [
        {
            "key": t.truck_id,
            "name": TRUCK_CN[t.truck_id][0],
            "tag": TRUCK_CN[t.truck_id][1],
            "eta": t.eta_hours,
            "cold": COLD_CN[t.cold_level],
            "cost": t.freight_cost,
        }
        for t in sorted(rt.query_objects(m.ColdTruck, m.DISPATCHER), key=lambda x: x.freight_cost)
    ]

    g_fork = m.fork_runtime(rt)
    try:
        g_steps, g_failed = m.run_greedy_policy(g_fork, m.DISPATCHER, demo.order_sequence)
        g_eval = g_fork.call_function("evaluate_world_value", {"label": "greedy"}, m.DISPATCHER)
    finally:
        g_fork.close()

    root_stats: dict[str, dict[str, Any]] = {}
    with m.OntologyMCTSPlanner(
        rt, m.DISPATCHER, order_sequence=demo.order_sequence, simulations=80, c_puct=1.414, seed=17
    ) as planner:
        rep = planner.search()
        for st in rep.root_actions:
            _, _, tk = st.label.partition("->")
            child_node = rep.root.children[st.label]
            leaf_node = _best_leaf(child_node)
            assert leaf_node.state is not None
            leaf_eval = leaf_node.state.call_function(
                "evaluate_world_value", {"label": tk}, m.DISPATCHER
            )
            root_stats[tk] = {
                "truck_name": TRUCK_CN[tk][0],
                "prior_pct": round(st.prior * 100),
                "visits": st.visits,
                "q_mean": st.mean_value,
                "best_reachable_value": leaf_eval["total_value"],
                "revenue": leaf_eval["revenue"],
                "freight": leaf_eval["freight_cost"],
                "penalty": leaf_eval["penalty"],
                "fulfilled": leaf_eval["fulfilled"],
            }

    fp_after = m.state_fingerprint(rt)
    assert fp_before == fp_after, "Search mutated main memory board!"

    # 使用真实闭环滚动时域控制器（ClosedLoopMPCController + SourceBridge + 独立传感器回读）落子执行
    ext_orders = {
        o.order_id: o.model_dump()
        for o in rt.query_objects(m.EmergencyOrder, m.DISPATCHER)
    }
    ext_trucks = {
        t.truck_id: t.model_dump()
        for t in rt.query_objects(m.ColdTruck, m.DISPATCHER)
    }
    ext_serves: list[tuple[str, str]] = []

    def _act_fn(move: dict[str, Any]) -> dict[str, Any]:
        oid = move["params"]["order_id"]
        tid = move["params"]["truck_id"]
        ext_orders[oid]["status"] = "assigned"
        ext_orders[oid]["assigned_truck_id"] = tid
        ext_trucks[tid]["status"] = "assigned"
        ext_serves.append((tid, oid))
        return {"dispatched": True}

    def _observe_fn() -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[tuple[str, str]]]]:
        return (
            {
                "EmergencyOrder": list(ext_orders.values()),
                "ColdTruck": list(ext_trucks.values()),
            },
            {"serves": list(ext_serves)},
        )

    def _goal_fn(r: OntologyRuntime) -> bool:
        return all(
            o.status == "assigned"
            for o in r.query_objects(m.EmergencyOrder, m.DISPATCHER)
        )

    def _plan_fn(r: OntologyRuntime, actor: Any) -> m.MCTSReport:
        with m.OntologyMCTSPlanner(
            r, actor, simulations=80, c_puct=1.414, seed=17
        ) as pl:
            return pl.search()

    mpc = ClosedLoopMPCController(
        rt,
        m.DISPATCHER,
        goal_fn=_goal_fn,
        plan_fn=_plan_fn,
        act_fn=_act_fn,
        observe_fn=_observe_fn,
        run_id_prefix="MPC-PLAN",
    )
    mpc_res = mpc.run()
    assert mpc_res.goal_reached and mpc_res.steps_committed == 3

    committed_eval = rt.call_function("evaluate_world_value", {"label": "final"}, m.DISPATCHER)
    mpc_steps = [
        {
            "round_no": idx,
            "horizon": rec.planned_horizon,
            "order_name": ORDER_CN[rec.params["order_id"]][0],
            "truck_name": TRUCK_CN[rec.params["truck_id"]][0],
            "run_id": rec.run_id,
        }
        for idx, rec in enumerate(mpc_res.trajectory, start=1)
    ]

    last_run_id = mpc_res.trajectory[-1].run_id
    rt.revert_action(last_run_id, f"{last_run_id}-REV", m.DISPATCHER)
    ord3_after_rev = rt.get_object(m.EmergencyOrder, "ORD-3", m.DISPATCHER)
    trk_mid_after_rev = rt.get_object(m.ColdTruck, "TRK-MID", m.DISPATCHER)
    assert ord3_after_rev.status == "pending" and trk_mid_after_rev.status == "available"

    return {
        "orders": orders,
        "trucks": trucks,
        "greedy": {
            "first_truck": TRUCK_CN[g_steps[0].truck_id][0],
            "failed_order": ORDER_CN[g_failed][0],
            "value": g_eval["total_value"],
            "revenue": g_eval["revenue"],
            "freight": g_eval["freight_cost"],
            "fulfilled": g_eval["fulfilled"],
            "penalty": g_eval["penalty"],
        },
        "mcts": {
            "simulations": rep.simulations,
            "forks": rep.forks_created,
            "sandbox_writes": rep.sandbox_writes,
            "pruned": rep.pruned_illegal_nodes,
            "explored": rep.explored_nodes,
            "main_writes": 0,
            "root_stats": root_stats,
            "best_value": rep.best_value,
            "revenue": committed_eval["revenue"],
            "freight": committed_eval["freight_cost"],
            "swing": rep.best_value - g_eval["total_value"],
        },
        "mpc": {
            "plans_generated": mpc_res.plans_generated,
            "steps_committed": mpc_res.steps_committed,
            "steps": mpc_steps,
        },
        "revert": {
            "ord3_pending": ord3_after_rev.status == "pending",
            "trk_mid_free": trk_mid_after_rev.status == "available",
        },
    }


@dataclass
class Scene:
    index: int
    slug: str
    badge: str
    title: str
    narration: str
    body_html: str


def build_scenes(f: dict[str, Any]) -> list[Scene]:
    rs_fast = f["mcts"]["root_stats"]["TRK-FAST"]
    rs_mid = f["mcts"]["root_stats"]["TRK-MID"]
    rs_heavy = f["mcts"]["root_stats"]["TRK-HEAVY"]

    # 第 1 幕：开场困局
    ords_html = "".join(
        f"""<div class="card">
              <div class="card-head"><span class="pill blue">{o['tag']}</span><b>{o['name']}</b></div>
              <div class="kv-row"><span>履约收益：<b>{_yuan(o['value'])}</b></span><span>时限红线：<b>不超过 {o['eta']:.1f} 小时</b></span></div>
              <div class="kv-row"><span>温控红线：<b>{o['cold']}</b></span><span class="danger-txt">断供违约重罚：<b>{_yuan(o['penalty'])}</b></span></div>
            </div>"""
        for o in f["orders"]
    )
    trks_html = "".join(
        f"""<div class="card {'bait' if idx == 0 else ''}">
              <div class="card-head"><span class="pill {'amber' if idx == 0 else 'teal'}">{'低价诱饵' if idx == 0 else '备选运力'}</span><b>{t['name']}</b></div>
              <div class="kv-row"><span>单程耗时：<b>{t['eta']:.1f} 小时</b></span><span>温控能力：<b>{t['cold']}</b></span></div>
              <div class="kv-row"><span>单趟运费：<b class="hi-num">{_yuan(t['cost'])}</b></span><span>当前状态：<b>待命可用</b></span></div>
            </div>"""
        for idx, t in enumerate(f["trucks"])
    )
    s1_html = f"""
    <div class="grid-2">
      <div class="panel">
        <div class="panel-title">待派发的三张急救冷链运单（微缩教学局 · 放大后即指数级组合爆炸）</div>
        {ords_html}
      </div>
      <div class="panel">
        <div class="panel-title">车队仅有的三辆可用冷链专车（每车限送一单 · 共享紧缺运力）</div>
        {trks_html}
      </div>
    </div>"""

    # 第 2 幕：贪心死局
    s2_html = f"""
    <div class="grid-2">
      <div class="panel danger-border">
        <div class="panel-title">传统只看眼前一步的“短视贪心派单”翻车实录</div>
        <div class="step-box ok flex-card">
          <div class="step-tag">第一步 · 局部看似省钱合规</div>
          <div class="step-main">一单（普通胰岛素） ➔ 抢走【{f['greedy']['first_truck']}】（贪图 ¥400 最低运费）</div>
          <div class="step-sub">单看第一步完全符合四小时时限与温控要求，不往前推演的智能助手毫不犹豫直接派发。</div>
        </div>
        <div class="step-box bad flex-card">
          <div class="step-tag bad-bg">第二步 · 撞死在业务硬红线上</div>
          <div class="step-main">{f['greedy']['failed_order']} ➔ 剩余两车全部超时且温控不达标，当场锁死！</div>
          <div class="step-sub">二单要求一点五小时内送达且必须二挡超低温，唯一救命快车已被一单占走，触发五万元违约重罚。</div>
        </div>
        <div class="step-box bad flex-card">
          <div class="step-tag bad-bg">第三步 · 连环崩盘全面断供</div>
          <div class="step-main">三单（郊区冷链疫苗） ➔ 调度流程已在第二步熔断停摆，再赔一万五千元！</div>
          <div class="step-sub">短视策略缺乏全局沙盘前瞻，一步错导致后续两张急单连环断供，违约罚金累计高达六万五千元。</div>
        </div>
      </div>
      <div class="panel center-panel danger-border">
        <div class="big-label">短视贪心策略终局结算净值</div>
        <div class="huge-num red">{_yuan(f['greedy']['value'])}</div>
        <div class="stat-grid-3">
          <div class="stat-item"><span>履约总收入（仅 1 单）</span><b>{_yuan(f['greedy']['revenue'])}</b></div>
          <div class="stat-item"><span>派车总运费</span><b>-{_yuan(f['greedy']['freight'])}</b></div>
          <div class="stat-item"><span>断供违约重罚（2 单）</span><b class="danger-txt">-{_yuan(f['greedy']['penalty'])}</b></div>
        </div>
        <div class="callout-red no-auto">教训：不具备多步沙盘推演与价值函数评估的智能体，第一步省下七百元运费，终局倒赔五万五千四百元！</div>
      </div>
    </div>"""

    # 第 3 幕（核心新增）：显式业务价值函数与规划方法论纠偏
    s3_html = f"""
    <div class="vf-layout">
      <div class="formula-banner">
        <div class="formula-tag">本体内置只读价值函数（全局寻优唯一标尺）</div>
        <div class="formula-eq">
          <span class="eq-lhs">终局业务净值</span>
          <span class="eq-op">＝</span>
          <span class="eq-plus">∑ 已送达履约收入</span>
          <span class="eq-op">−</span>
          <span class="eq-cost">∑ 派车总运费</span>
          <span class="eq-op">−</span>
          <span class="eq-pen">∑ 未送达断供违约重罚</span>
        </div>
      </div>
      <div class="grid-2">
        <div class="panel">
          <div class="panel-title">硬红线管死活剪枝 · 价值函数管优劣打分（实测三套开局账本）</div>
          <div class="dual-pillars">
            <div class="pillar-chip"><b class="amber-txt">硬红线裁判（管死活）</b><span>超时、温控不符、一车多派当场剪枝</span></div>
            <div class="pillar-chip"><b class="green-txt">只读价值函数（管高下）</b><span>对存活合法路线做确定性财务净值精算</span></div>
          </div>
          <table class="vf-table">
            <thead>
              <tr><th>首步派车开局</th><th>送达单数</th><th>履约总收入</th><th>总运费</th><th>断供违约罚金</th><th>最优可达净值</th></tr>
            </thead>
            <tbody>
              <tr class="row-bad">
                <td><b>王牌快车开局</b></td><td>{rs_fast['fulfilled']} / 3 单</td>
                <td>{_yuan(rs_fast['revenue'])}</td><td>-{_yuan(rs_fast['freight'])}</td>
                <td class="danger-txt">-{_yuan(rs_fast['penalty'])}</td><td class="danger-txt"><b>{_yuan(rs_fast['best_reachable_value'])}</b></td>
              </tr>
              <tr class="row-mid">
                <td><b>中型冷链车开局</b></td><td>{rs_mid['fulfilled']} / 3 单</td>
                <td>{_yuan(rs_mid['revenue'])}</td><td>-{_yuan(rs_mid['freight'])}</td>
                <td class="amber-txt">-{_yuan(rs_mid['penalty'])}</td><td class="amber-txt"><b>{_yuan(rs_mid['best_reachable_value'], True)}</b></td>
              </tr>
              <tr class="row-good">
                <td><b>长途重型车开局 ★</b></td><td>{rs_heavy['fulfilled']} / 3 单</td>
                <td>{_yuan(rs_heavy['revenue'])}</td><td>-{_yuan(rs_heavy['freight'])}</td>
                <td class="green-txt">{_yuan(0)}</td><td class="green-txt"><b>{_yuan(rs_heavy['best_reachable_value'], True)}</b></td>
              </tr>
            </tbody>
          </table>
          <div class="callout-blue">没有价值函数，搜索就失去了优化目标；由本体算子做确定性财务精算，绝不让大模型拍脑袋心算！</div>
        </div>
        <div class="panel">
          <div class="panel-title">方法论严辨：为什么绝不“瞎编外部概率求算术平均”？</div>
          <div class="method-box bad-m">
            <div class="m-head"><span class="pill red">伪科学陷阱</span><b>无概率却模拟一千种意外求算术平均 ＝ 捏造均匀分布</b></div>
            <div class="m-desc">企业现场往往没有外部意外的精确概率分布。强行随机盲猜再求平均，既暗中捏造了等权假概率，更会把断供黑天鹅平均掩盖掉。</div>
          </div>
          <div class="method-box good-m">
            <div class="m-head"><span class="pill green">沙盘正解一</span><b>确定性规则下搜索我方决策组合 · 取最优可达净值</b></div>
            <div class="m-desc">树搜索采样的是我方后续多步可控派单组合；后续怎么走由我方自选，因此首步动作真值取最佳合法子路径的可达最高净值，而非好棋臭棋混算平均。</div>
          </div>
          <div class="method-box blue-m">
            <div class="m-head"><span class="pill blue">沙盘正解二</span><b>外部未知突发扰动 · 靠闭环滚动重算而非拍脑袋算命</b></div>
            <div class="m-desc">推演多步但每次只落一步，靠独立传感器回读真实现场；一旦遇堵车或插单立刻刷新重算，用高频反馈闭环替代假概率。</div>
          </div>
        </div>
      </div>
    </div>"""

    # 第 4 幕：平行草稿分叉与四阶段循环
    s4_html = f"""
    <div class="grid-2">
      <div class="panel">
        <div class="panel-title">推演棋盘（内存草稿层）闪电分叉搜索实测指标</div>
        <div class="metric-cards">
          <div class="m-card"><div class="m-num purple">{f['mcts']['simulations']} 轮</div><div class="m-lbl">多步决策组合向前试走</div></div>
          <div class="m-card"><div class="m-num blue">{f['mcts']['forks']} 个</div><div class="m-lbl">毫秒级复制平行草稿宇宙</div></div>
          <div class="m-card"><div class="m-num amber">{f['mcts']['pruned']} 处</div><div class="m-lbl">业务硬红线当场剪除死路</div></div>
          <div class="m-card"><div class="m-num green">{f['mcts']['main_writes']} 次</div><div class="m-lbl">搜索期间改动确认账次数</div></div>
        </div>
        <div class="callout-blue">推演棋盘与记忆棋盘结构完全同构：草稿区累计试写 {f['mcts']['sandbox_writes']} 次，内部确认账与外部生产软件零写入、零污染。</div>
      </div>
      <div class="panel">
        <div class="panel-title">四阶段符号沙盘蒙特卡洛树搜索循环</div>
        <div class="phase-list">
          <div class="phase-row"><span class="p-idx">一 · 启发选择</span><span>综合候选直觉偏好与历史搜索估值，优先展开高潜力决策分支</span></div>
          <div class="phase-row"><span class="p-idx">二 · 红线剪枝</span><span>在隔离草稿里真跑派单规矩，超时或温控违规立刻由裁判当场剪除</span></div>
          <div class="phase-row hi-phase"><span class="p-idx">三 · 价值函数</span><span>推演到底后调用本体只读价值函数，精确算出收入、运费与违约净值</span></div>
          <div class="phase-row"><span class="p-idx">四 · 回传寻优</span><span>沿搜索路径回传终局净值与访问热度，把算力聚焦并锁定全局最高值路线</span></div>
        </div>
      </div>
    </div>"""

    # 第 5 幕：全中文搜索树 SVG（修正为“最优可达净值”+ 价值函数明细）
    s5_html = f"""
    <div class="panel full-panel">
      <div class="panel-title">多步推演决策树：硬红线剪除死路 + 价值函数精算，重兵锁定长途车开局</div>
      <svg viewBox="0 0 1680 530" style="width:100%;height:490px;display:block;">
        <!-- 连线 -->
        <path d="M 270 265 C 400 265, 410 100, 520 100" stroke="#ef4444" stroke-width="4" fill="none" stroke-dasharray="10,6"/>
        <path d="M 270 265 L 520 265" stroke="#f59e0b" stroke-width="4" fill="none"/>
        <path d="M 270 265 C 400 265, 410 430, 520 430" stroke="#10b981" stroke-width="7" fill="none"/>

        <path d="M 980 100 L 1130 100" stroke="#ef4444" stroke-width="4" fill="none" stroke-dasharray="8,6"/>
        <path d="M 980 265 L 1130 265" stroke="#f59e0b" stroke-width="4" fill="none"/>
        <path d="M 980 430 L 1130 430" stroke="#10b981" stroke-width="7" fill="none"/>

        <!-- 根节点 -->
        <rect x="24" y="195" width="246" height="140" rx="16" fill="#1e293b" stroke="#38bdf8" stroke-width="3"/>
        <text x="147" y="238" text-anchor="middle" fill="#bae6fd" font-size="20" font-weight="700">当前初始局势</text>
        <text x="147" y="272" text-anchor="middle" fill="#f8fafc" font-size="18">累计推演 {f['mcts']['simulations']} 轮</text>
        <text x="147" y="304" text-anchor="middle" fill="#94a3b8" font-size="16">三单待派 · 三车待命</text>

        <!-- 分支 1：贪心陷阱 -->
        <rect x="520" y="35" width="460" height="130" rx="16" fill="#3b1219" stroke="#ef4444" stroke-width="3"/>
        <text x="750" y="73" text-anchor="middle" fill="#fca5a5" font-size="20" font-weight="700">分支甲：一单派【{rs_fast['truck_name']}】</text>
        <text x="750" y="107" text-anchor="middle" fill="#fecaca" font-size="17">初始偏好 {rs_fast['prior_pct']}% · 仅试走 {rs_fast['visits']} 次即识破死局陷阱</text>
        <text x="750" y="142" text-anchor="middle" fill="#f87171" font-size="19" font-weight="700">最优可达净值：{_yuan(rs_fast['best_reachable_value'])}（淘汰）</text>

        <rect x="1130" y="42" width="525" height="116" rx="14" fill="#2a0e13" stroke="#ef4444" stroke-width="2"/>
        <text x="1392" y="86" text-anchor="middle" fill="#fca5a5" font-size="19" font-weight="700">第二步救命器官无车可用 · 红线当场剪枝</text>
        <text x="1392" y="124" text-anchor="middle" fill="#fda4af" font-size="17">价值函数：收入 ¥10,000 − 运费 ¥400 − 违约罚 ¥65,000</text>

        <!-- 分支 2：次优 -->
        <rect x="520" y="200" width="460" height="130" rx="16" fill="#36260b" stroke="#f59e0b" stroke-width="3"/>
        <text x="750" y="238" text-anchor="middle" fill="#fde68a" font-size="20" font-weight="700">分支乙：一单派【{rs_mid['truck_name']}】</text>
        <text x="750" y="272" text-anchor="middle" fill="#fef3c7" font-size="17">初始偏好 {rs_mid['prior_pct']}% · 搜索试走 {rs_mid['visits']} 次探明上限</text>
        <text x="750" y="307" text-anchor="middle" fill="#fbbf24" font-size="19" font-weight="700">最优可达净值：{_yuan(rs_mid['best_reachable_value'], True)}（次优）</text>

        <rect x="1130" y="207" width="525" height="116" rx="14" fill="#291d08" stroke="#f59e0b" stroke-width="2"/>
        <text x="1392" y="251" text-anchor="middle" fill="#fde68a" font-size="19" font-weight="700">二单器官保住，但三单疫苗超时半小时违约</text>
        <text x="1392" y="289" text-anchor="middle" fill="#fcd34d" font-size="17">价值函数：收入 ¥35,000 − 运费 ¥1,300 − 违约罚 ¥15,000</text>

        <!-- 分支 3：全局最优 -->
        <rect x="520" y="365" width="460" height="135" rx="16" fill="#083326" stroke="#10b981" stroke-width="4"/>
        <text x="750" y="403" text-anchor="middle" fill="#6ee7b7" font-size="21" font-weight="700">分支丙：一单派【{rs_heavy['truck_name']}】★锁定</text>
        <text x="750" y="438" text-anchor="middle" fill="#d1fae5" font-size="17">初始偏好仅 {rs_heavy['prior_pct']}% · 树搜索重兵聚焦 {rs_heavy['visits']} 次验证</text>
        <text x="750" y="475" text-anchor="middle" fill="#34d399" font-size="21" font-weight="700">最优可达净值：{_yuan(rs_heavy['best_reachable_value'], True)}（全局最优）</text>

        <rect x="1130" y="372" width="525" height="122" rx="14" fill="#06281e" stroke="#10b981" stroke-width="3"/>
        <text x="1392" y="416" text-anchor="middle" fill="#6ee7b7" font-size="20" font-weight="700">二单派王牌快车 + 三单派中型车 · 三单全胜！</text>
        <text x="1392" y="455" text-anchor="middle" fill="#a7f3d0" font-size="17">价值函数：总收入 ¥47,000 − 总运费 ¥2,400 − 违约罚 ¥0</text>
      </svg>
    </div>"""

    # 第 6 幕：十万元收益逆转对照 + 闭环滚动时域控制（MPC 看多步只落一步）
    mpc_rows = "".join(
        f"""<div class="plan-row">
              <span class="pill green">第 {s['round_no']} 轮滚动 · 向前看 {s['horizon']} 步</span>
              <b>仅落子：{s['order_name']} ➔ <span class="green-txt">{s['truck_name']}</span></b>
            </div>"""
        for s in f["mpc"]["steps"]
    )
    s6_html = f"""
    <div class="grid-2">
      <div class="panel center-panel success-border">
        <div class="big-label">单次连环调度净收益逆转差额</div>
        <div class="huge-num green">{_yuan(f['mcts']['swing'], True)}</div>
        <div class="vs-bar">
          <div class="vs-col bad-col"><span>短视贪心盲操</span><b>{_yuan(f['greedy']['value'])}</b></div>
          <div class="vs-col good-col"><span>价值函数引导树搜索</span><b>{_yuan(f['mcts']['best_value'], True)}</b></div>
        </div>
        <div class="callout-green no-auto">三张急单百分之百达标履约：总收入 {_yuan(f['mcts']['revenue'])}，扣除总运费 {_yuan(f['mcts']['freight'])}，违约金清零，净赚 {_yuan(f['mcts']['best_value'])}！</div>
      </div>
      <div class="panel">
        <div class="panel-title">闭环滚动控制器：推演多步 · 每次只落一步 · 无惧现场未知意外</div>
        <div class="mpc-stack">{mpc_rows}</div>
        <div class="callout-blue">如何应对没有概率分布的突发堵车或临时插单？每次在推演棋盘看远多步，但只把第一步写入行动棋盘并经独立回读核实；一旦现场生变立刻刷新记忆棋盘重新规划！</div>
      </div>
    </div>"""

    # 第 7 幕：时光机撤回与三位一体控制论收口
    s7_html = f"""
    <div class="grid-2">
      <div class="panel">
        <div class="panel-title">一秒时光机无损悔棋（现场临时变卦随时冲正撤回）</div>
        <div class="step-box ok flex-card">
          <div class="step-tag">逆向冲正已生效</div>
          <div class="step-main">一键撤回“第三轮 · 郊区冷链疫苗派单”</div>
          <div class="step-sub">三单状态瞬间恢复为“待派发”，【中型标准冷链车】同步恢复“待命可用”，随时可改派新方案。</div>
        </div>
        <div class="step-box flex-card">
          <div class="step-tag">只增不删审计留痕</div>
          <div class="step-main">原派单标记“已冲正” · 自动追加对称冲正凭证</div>
          <div class="step-sub">不篡改、不抹除任何历史动作记录，是谁在何时落子、何时悔棋、改了哪些业务对象，全程一清二楚。</div>
        </div>
        <div class="callout-blue no-auto">为什么单靠语言模型算不出这盘棋？因为语言模型只有概率直觉，既没有确定性的业务价值函数，也无法在脑中无损维护多步资源占用与红线剪枝。</div>
      </div>
      <div class="panel center-panel">
        <div class="big-label">企业智能规划的三位一体黄金分工</div>
        <div class="role-split">
          <div class="role-card"><b>智能对话模型（出候选直觉）</b><span>提供启发式搜索方向，绝不拍脑袋心算财务账、绝不直碰生产真库</span></div>
          <div class="role-card hi"><b>本体红线与价值函数（定生死与标尺）</b><span>硬红线当场剪除违规死路，只读价值函数精确核算每一分履约净利</span></div>
          <div class="role-card hi-green"><b>平行沙盘与滚动闭环（算全局抗风浪）</b><span>树搜索锁定最优可达路线，看多步落一步、独立回读重算抵御未知意外</span></div>
        </div>
      </div>
    </div>"""

    return [
        Scene(
            1,
            "problem_setup",
            "开场困局 · 三单连环冷链急救调度",
            "三张限时急单争抢三辆冷链专车 · 第一步暗藏低价诱饵陷阱",
            "为什么单靠大模型直觉做企业排产调度，往往第一步看似省钱，后面却满盘皆输？来看这局浓缩版冷链急救调度：手头连续到达普通胰岛素、救命移植器官和郊区疫苗三张急单，车队只有三辆可用冷链车。真实业务里几十单配几十车面临天文数字般的组合爆炸，而眼下第一步四百元最低运费的王牌快车，恰恰是个致命诱饵。",
            s1_html,
        ),
        Scene(
            2,
            "greedy_dead_end",
            "反面对照 · 只看一步的短视贪心惨败",
            "第一步贪便宜抢走唯一超低温快车 · 第二步器官急单无车可用净亏五万五千四百元",
            "先看传统智能助手只看眼前一步的贪心派单：第一步给普通胰岛素派车时，它贪图四百元最低运费，把唯一的王牌超低温快车派了出去。结果第二步救命器官急单到达时，剩下两辆车既达不到超低温又赶不上时限，当场撞死在业务红线上，触发六万五千元违约重罚，终局净亏五万五千四百元。",
            s2_html,
        ),
        Scene(
            3,
            "value_function_foundation",
            "规划基石 · 显式业务价值函数与方法论严辨",
            "硬红线管死活剪枝 · 价值函数管全局寻优 · 绝不瞎编外部概率求算术平均",
            "做严肃规划，光有红线剪枝还不够，必须把显式价值函数刻进业务本体：终局业务净值等于已送达履约收入，减去派车总运费，再减去未送达断供重罚。更要严辨一个常见误区：企业现场没有外部意外的精确概率，绝不能瞎编一千种随机情况求算术平均；树搜索探索的是我方后续可控决策组合，取的是最佳合法路径的最优可达净值，而未知突发意外靠滚动闭环重算来化解。",
            s3_html,
        ),
        Scene(
            4,
            "mcts_sandbox_forks",
            "沙盘引擎 · 推演棋盘闪电分叉与四阶段树搜索",
            "毫秒级复制二十三个平行草稿宇宙 · 红线剪枝与价值函数联动且真账零污染",
            "启动业务本体沙盘的蒙特卡洛树搜索：推演棋盘毫秒级复制出二十三个互不干扰的平行草稿宇宙，向前推演八十轮决策组合。每一轮都严格走完启发选择、业务红线剪枝、本体价值函数精算和路径回传四步循环，当场剪掉十二处违规死路；整个搜索期间，内部确认账零写入、零污染。",
            s4_html,
        ),
        Scene(
            5,
            "search_tree_reveal",
            "搜索树揭秘 · 为什么第一步选最贵慢车反而赢麻了？",
            "价值函数逐项核算三套开局 · 六十四次重兵锁定长途车开局的最优可达净值",
            "展开决策树就能看清价值函数如何一锤定音：初始偏好高达百分之五十五的王牌快车开局，试走六次就被算出会倒赔五万五千四百元；中型车开局会让第三单疫苗超时违约，最优可达净值只有一万八千七百元；唯独运费最贵的长途车开局，被沙盘聚焦验证六十四次，把王牌快车留给救命器官，锁定四万四千六百元全局最高净值。",
            s5_html,
        ),
        Scene(
            6,
            "mpc_closed_loop",
            "终局战果与滚动闭环 · 逆转十万元收益，看多步只落一步",
            "从巨亏五万五千四百元逆转为净赚四万四千六百元 · 滚动落子回读抵御未知意外",
            "对比终局账单，单次连环调度实现十万元净收益大逆转！落子执行时，更由闭环滚动控制器接管：第一轮向前看三步，只把第一步派单写入行动棋盘核实入账；随后依次看两步落第二步、看一步落第三步。哪怕中途突发堵车或临时插单，无需事先编造概率模型，独立回读一旦发现偏差便立刻刷新记忆棋盘重新推演。",
            s6_html,
        ),
        Scene(
            7,
            "revert_and_takeaway",
            "时光机悔棋与总结 · 三位一体的企业智能规划架构",
            "一秒原样撤回已落派单 · 大模型出直觉、价值函数定标尺、滚动沙盘算全局",
            "即便派单入账后现场临时变卦，也支持一秒时光机冲正撤回、释放车辆，审计总账全程留痕。这就是企业智能规划的三位一体黄金分工：让大模型只出候选直觉，用本体硬红线与显式价值函数立规矩定标尺，再靠平行沙盘树搜索与滚动闭环控制算赢全局、稳抗风浪。",
            s7_html,
        ),
    ]


def render_page_html(scene: Scene, total_scenes: int) -> str:
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<title>业务本体沙盘 · 蒙特卡洛多步推演演示</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    width: 1920px; height: 1080px; overflow: hidden;
    background: radial-gradient(circle at 20% 10%, #0f172a, #020617 75%);
    color: #f8fafc;
    font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
    padding: 28px 46px 168px;
    display: flex; flex-direction: column; gap: 18px;
  }}
  .top-bar {{
    display: flex; justify-content: space-between; align-items: center;
    padding: 14px 26px; border-radius: 16px;
    background: rgba(30, 41, 59, 0.76); border: 1px solid rgba(56, 189, 248, 0.35);
    flex-shrink: 0;
  }}
  .brand {{ font-size: 25px; font-weight: 800; color: #f8fafc; letter-spacing: 0.5px; }}
  .brand-sub {{ font-size: 16px; color: #94a3b8; margin-left: 16px; font-weight: 500; }}
  .scene-pill {{
    background: linear-gradient(90deg, #0284c7, #2563eb);
    padding: 7px 18px; border-radius: 999px; font-size: 17px; font-weight: 700; color: #fff;
  }}
  .main-stage {{ flex: 1; min-height: 0; display: flex; flex-direction: column; }}
  .grid-2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 24px; flex: 1; min-height: 0; }}
  .vf-layout {{ display: flex; flex-direction: column; gap: 16px; flex: 1; min-height: 0; }}
  .formula-banner {{
    background: linear-gradient(90deg, rgba(12, 74, 110, 0.72), rgba(30, 41, 59, 0.88));
    border: 2px solid #38bdf8; border-radius: 16px; padding: 14px 26px;
    display: flex; align-items: center; justify-content: space-between; gap: 20px;
    flex-shrink: 0;
  }}
  .formula-tag {{
    background: #0284c7; color: #fff; padding: 6px 16px; border-radius: 999px;
    font-size: 17px; font-weight: 800; white-space: nowrap;
  }}
  .formula-eq {{ display: flex; align-items: center; gap: 14px; font-size: 23px; font-weight: 800; flex-wrap: nowrap; }}
  .eq-lhs {{ color: #fde047; }}
  .eq-op {{ color: #94a3b8; font-weight: 900; }}
  .eq-plus {{ color: #34d399; background: rgba(6,78,59,0.55); padding: 5px 13px; border-radius: 10px; border: 1px solid #10b981; }}
  .eq-cost {{ color: #fcd34d; background: rgba(120,53,15,0.5); padding: 5px 13px; border-radius: 10px; border: 1px solid #f59e0b; }}
  .eq-pen {{ color: #fca5a5; background: rgba(127,29,29,0.5); padding: 5px 13px; border-radius: 10px; border: 1px solid #ef4444; }}
  .panel {{
    background: rgba(15, 23, 42, 0.86); border: 1px solid rgba(148, 163, 184, 0.24);
    border-radius: 20px; padding: 22px 26px; display: flex; flex-direction: column; gap: 14px;
    min-height: 0;
  }}
  .full-panel {{ flex: 1; justify-content: center; }}
  .danger-border {{ border-color: rgba(239, 68, 68, 0.6); }}
  .success-border {{ border-color: rgba(16, 185, 129, 0.65); }}
  .center-panel {{ justify-content: center; align-items: center; text-align: center; }}
  .panel-title {{ font-size: 21px; font-weight: 700; color: #bae6fd; border-bottom: 1px solid rgba(148,163,184,0.18); padding-bottom: 10px; }}
  .card {{
    background: rgba(30, 41, 59, 0.75); border: 1px solid rgba(148,163,184,0.22);
    border-radius: 14px; padding: 15px 20px; display: flex; flex-direction: column; gap: 9px; flex: 1; justify-content: center;
  }}
  .card.bait {{ border-color: #f59e0b; background: rgba(69, 26, 3, 0.35); }}
  .card-head {{ display: flex; align-items: center; gap: 12px; font-size: 20px; }}
  .kv-row {{ display: flex; justify-content: space-between; font-size: 17px; color: #cbd5e1; }}
  .pill {{ padding: 3px 11px; border-radius: 999px; font-size: 14px; font-weight: 700; white-space: nowrap; }}
  .pill.blue {{ background: rgba(2,132,199,0.28); color: #7dd3fc; border: 1px solid #0284c7; }}
  .pill.amber {{ background: rgba(245,158,11,0.25); color: #fcd34d; border: 1px solid #f59e0b; }}
  .pill.teal {{ background: rgba(20,184,166,0.22); color: #5eead4; border: 1px solid #14b8a6; }}
  .pill.green {{ background: rgba(16,185,129,0.25); color: #6ee7b7; border: 1px solid #10b981; }}
  .pill.red {{ background: rgba(239,68,68,0.25); color: #fca5a5; border: 1px solid #ef4444; }}
  .danger-txt {{ color: #fca5a5; }}
  .amber-txt {{ color: #fcd34d; }}
  .green-txt {{ color: #34d399; }}
  .hi-num {{ color: #fde047; font-size: 19px; }}
  .dual-pillars {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }}
  .pillar-chip {{ background: rgba(30,41,59,0.78); border: 1px solid rgba(148,163,184,0.24); border-radius: 12px; padding: 12px 14px; display: flex; flex-direction: column; gap: 4px; font-size: 15px; color: #cbd5e1; }}
  .pillar-chip b {{ font-size: 16.5px; }}
  .vf-table {{ width: 100%; border-collapse: collapse; font-size: 16px; margin-top: 2px; flex: 1; }}
  .vf-table th {{ text-align: left; padding: 11px 10px; color: #94a3b8; border-bottom: 1px solid rgba(148,163,184,0.3); font-size: 15px; }}
  .vf-table td {{ padding: 16px 10px; border-bottom: 1px solid rgba(148,163,184,0.14); }}
  .row-bad {{ background: rgba(69, 10, 10, 0.36); }}
  .row-mid {{ background: rgba(69, 26, 3, 0.32); }}
  .row-good {{ background: rgba(6, 78, 59, 0.42); }}
  .method-box {{ border-radius: 13px; padding: 13px 16px; display: flex; flex-direction: column; gap: 6px; flex: 1; justify-content: center; }}
  .method-box.bad-m {{ background: rgba(69,10,10,0.45); border: 1px solid rgba(239,68,68,0.55); }}
  .method-box.good-m {{ background: rgba(6,78,59,0.42); border: 1px solid rgba(16,185,129,0.55); }}
  .method-box.blue-m {{ background: rgba(12,74,110,0.42); border: 1px solid rgba(56,189,248,0.55); }}
  .m-head {{ display: flex; align-items: center; gap: 10px; font-size: 17px; color: #f8fafc; }}
  .m-desc {{ font-size: 15.5px; color: #cbd5e1; line-height: 1.45; }}
  .step-box {{ border-radius: 16px; padding: 17px 20px; display: flex; flex-direction: column; gap: 8px; background: rgba(30,41,59,0.75); border: 1px solid rgba(56,189,248,0.35); }}
  .step-box.flex-card {{ flex: 1; justify-content: center; }}
  .step-box.bad {{ background: rgba(69,10,10,0.55); border-color: #ef4444; }}
  .step-tag {{ align-self: flex-start; background: #0284c7; color: #fff; padding: 4px 13px; border-radius: 8px; font-size: 15px; font-weight: 700; }}
  .step-tag.bad-bg {{ background: #dc2626; }}
  .step-main {{ font-size: 20px; font-weight: 700; color: #f8fafc; }}
  .step-sub {{ font-size: 16.5px; color: #cbd5e1; line-height: 1.45; }}
  .big-label {{ font-size: 24px; color: #94a3b8; font-weight: 600; }}
  .huge-num {{ font-size: 76px; font-weight: 900; letter-spacing: 1px; margin: 8px 0; }}
  .huge-num.red {{ color: #f87171; }}
  .huge-num.green {{ color: #34d399; }}
  .stat-grid-3 {{ display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 16px; width: 100%; margin: 12px 0; }}
  .stat-item {{ background: rgba(30,41,59,0.7); padding: 18px 14px; border-radius: 12px; display: flex; flex-direction: column; gap: 8px; font-size: 16px; }}
  .stat-item b {{ font-size: 24px; }}
  .callout-red {{ background: rgba(127,29,29,0.45); border: 1px solid #ef4444; padding: 15px 18px; border-radius: 12px; font-size: 17.5px; color: #fecaca; line-height: 1.48; width: 100%; margin-top: auto; }}
  .callout-blue {{ background: rgba(12,74,110,0.45); border: 1px solid #38bdf8; padding: 15px 18px; border-radius: 12px; font-size: 17.5px; color: #e0f2fe; line-height: 1.48; margin-top: auto; }}
  .callout-green {{ background: rgba(6,78,59,0.45); border: 1px solid #10b981; padding: 15px 18px; border-radius: 12px; font-size: 17.5px; color: #d1fae5; line-height: 1.48; margin-top: auto; width: 100%; }}
  .no-auto {{ margin-top: 12px; }}
  .metric-cards {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; flex: 1; }}
  .m-card {{ background: rgba(30,41,59,0.78); border-radius: 16px; padding: 18px; display: flex; flex-direction: column; justify-content: center; align-items: center; gap: 8px; border: 1px solid rgba(148,163,184,0.2); }}
  .m-num {{ font-size: 44px; font-weight: 800; }}
  .m-num.purple {{ color: #c084fc; }} .m-num.blue {{ color: #38bdf8; }} .m-num.amber {{ color: #fbbf24; }} .m-num.green {{ color: #34d399; }}
  .m-lbl {{ font-size: 17px; color: #cbd5e1; }}
  .phase-list {{ display: flex; flex-direction: column; gap: 16px; flex: 1; justify-content: center; }}
  .phase-row {{ flex: 1; background: rgba(30,41,59,0.75); padding: 18px 22px; border-radius: 14px; display: flex; align-items: center; gap: 18px; font-size: 18.5px; color: #e2e8f0; border-left: 4px solid #38bdf8; }}
  .phase-row.hi-phase {{ background: rgba(6,78,59,0.48); border-left: 5px solid #10b981; border-top: 1px solid rgba(16,185,129,0.45); border-right: 1px solid rgba(16,185,129,0.45); border-bottom: 1px solid rgba(16,185,129,0.45); }}
  .p-idx {{ font-weight: 800; color: #7dd3fc; min-width: 145px; font-size: 19.5px; }}
  .phase-row.hi-phase .p-idx {{ color: #6ee7b7; }}
  .vs-bar {{ display: grid; grid-template-columns: 1fr 1fr; gap: 18px; width: 100%; margin: 14px 0; }}
  .vs-col {{ padding: 22px 18px; border-radius: 14px; display: flex; flex-direction: column; gap: 8px; font-size: 18px; }}
  .vs-col b {{ font-size: 32px; }}
  .bad-col {{ background: rgba(127,29,29,0.45); border: 1px solid #ef4444; color: #fecaca; }}
  .good-col {{ background: rgba(6,78,59,0.5); border: 1px solid #10b981; color: #d1fae5; }}
  .mpc-stack {{ display: flex; flex-direction: column; gap: 14px; flex: 1; justify-content: center; }}
  .plan-row {{ flex: 1; background: rgba(30,41,59,0.78); padding: 18px 22px; border-radius: 14px; display: flex; align-items: center; justify-content: space-between; font-size: 19px; border: 1px solid rgba(16,185,129,0.35); }}
  .role-split {{ display: flex; flex-direction: column; gap: 14px; width: 100%; margin-top: 10px; flex: 1; justify-content: center; }}
  .role-card {{ background: rgba(30,41,59,0.78); padding: 18px 22px; border-radius: 15px; display: flex; flex-direction: column; gap: 6px; font-size: 17.5px; border: 1px solid rgba(148,163,184,0.28); text-align: left; }}
  .role-card.hi {{ border: 2px solid #38bdf8; background: rgba(12,74,110,0.42); }}
  .role-card.hi-green {{ border: 2px solid #10b981; background: rgba(6,78,59,0.42); }}
  .role-card b {{ font-size: 21px; color: #bae6fd; }}
  .role-card.hi-green b {{ color: #6ee7b7; }}
  .sub-bar {{
    position: fixed; left: 0; right: 0; bottom: 0;
    padding: 13px 54px 18px;
    background: linear-gradient(180deg, rgba(2,6,23,0.95), rgba(2,6,23,0.99));
    border-top: 3px solid #38bdf8;
    display: flex; flex-direction: column; align-items: center; gap: 5px;
  }}
  .sub-top {{ display: flex; align-items: center; gap: 12px; }}
  .sub-badge {{ background: #0284c7; color: #fff; padding: 3px 13px; border-radius: 999px; font-size: 14.5px; font-weight: 700; }}
  .sub-title {{ color: #bae6fd; font-size: 17.5px; font-weight: 700; }}
  .sub-text {{ color: #f8fafc; font-size: 18.5px; line-height: 1.44; font-weight: 500; text-align: center; max-width: 1780px; }}
</style>
</head>
<body>
  <div class="top-bar">
    <div><span class="brand">业务本体沙盘 · 蒙特卡洛多步推演实证</span><span class="brand-sub">显式价值函数 · 红线剪枝 · 滚动闭环控制</span></div>
    <div class="scene-pill">第 {scene.index} 幕 / 共 {total_scenes} 幕</div>
  </div>
  <div class="main-stage">{scene.body_html}</div>
  <div class="sub-bar">
    <div class="sub-top"><span class="sub-badge">{scene.badge}</span><span class="sub-title">{scene.title}</span></div>
    <div class="sub-text">{scene.narration}</div>
  </div>
</body>
</html>"""


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, check=True)


def _probe_duration(p: Path) -> float:
    out = _run(
        [FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(p)]
    ).stdout.strip()
    return float(out)


def main() -> None:
    facts = collect_live_facts()
    scenes = build_scenes(facts)
    total_scenes = len(scenes)

    for sub in (FRAME_DIR, AUDIO_DIR / "segments"):
        if sub.exists():
            shutil.rmtree(sub)
    OUTPUT_MP4.unlink(missing_ok=True)
    FRAME_DIR.mkdir(parents=True, exist_ok=True)
    (AUDIO_DIR / "segments").mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1920, "height": 1080}, device_scale_factor=1)
        for scene in scenes:
            for fname, val in (("badge", scene.badge), ("title", scene.title), ("narration", scene.narration)):
                hits = re.findall(r"[A-Za-z]+", val)
                assert not hits, f"Scene {scene.index} {fname} has English: {hits}"
            page.set_content(render_page_html(scene, total_scenes), wait_until="load")
            page.wait_for_timeout(150)
            dom_txt = page.evaluate("() => document.title + '\\n' + document.body.innerText")
            dom_hits = re.findall(r"[A-Za-z]+", dom_txt)
            assert not dom_hits, f"Scene {scene.index} visible DOM has English: {dom_hits}"

            geom = page.evaluate(
                """() => {
                    const stage = document.querySelector('.main-stage').getBoundingClientRect();
                    const sub = document.querySelector('.sub-bar').getBoundingClientRect();
                    return {
                        scrollH: document.documentElement.scrollHeight,
                        stageBottom: stage.bottom,
                        subTop: sub.top,
                        subBottom: sub.bottom
                    };
                }"""
            )
            assert geom["scrollH"] <= 1080, f"Scene {scene.index} scroll overflow: {geom}"
            assert geom["stageBottom"] <= geom["subTop"] - 4, f"Scene {scene.index} stage overlaps subtitle bar: {geom}"

            page.screenshot(path=str(FRAME_DIR / f"scene_{scene.index:02d}.png"))
        browser.close()

    concat_lines: list[str] = []
    for scene in scenes:
        mp3 = AUDIO_DIR / f"scene_{scene.index:02d}.mp3"
        txt = AUDIO_DIR / f"scene_{scene.index:02d}.txt"
        seg = AUDIO_DIR / "segments" / f"seg_{scene.index:02d}.mp4"
        frame = FRAME_DIR / f"scene_{scene.index:02d}.png"
        if not (mp3.exists() and (not txt.exists() or txt.read_text(encoding="utf-8") == scene.narration)):
            try:
                _run([EDGE_TTS, "--voice", VOICE, "--text", scene.narration, "--write-media", str(mp3)])
            except Exception:
                aiff = AUDIO_DIR / f"scene_{scene.index:02d}.aiff"
                _run(["/usr/bin/say", "-v", "Tingting", "-o", str(aiff), scene.narration])
                _run([FFMPEG, "-y", "-i", str(aiff), str(mp3)])
        txt.write_text(scene.narration, encoding="utf-8")

        dur = _probe_duration(mp3) + PAD_SECONDS
        _run(
            [
                FFMPEG,
                "-y",
                "-loop",
                "1",
                "-framerate",
                "30",
                "-t",
                f"{dur:.3f}",
                "-i",
                str(frame),
                "-i",
                str(mp3),
                "-filter_complex",
                f"[1:a]apad=pad_dur={PAD_SECONDS}[aout]",
                "-map",
                "0:v",
                "-map",
                "[aout]",
                "-t",
                f"{dur:.3f}",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-r",
                "30",
                "-c:a",
                "aac",
                "-ac",
                "2",
                "-ar",
                "44100",
                "-shortest",
                str(seg),
            ]
        )
        concat_lines.append(f"file '{seg}'")

    concat_list = AUDIO_DIR / "concat.txt"
    concat_list.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")
    _run(
        [
            FFMPEG,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list),
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(OUTPUT_MP4),
        ]
    )
    PACK_MP4.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(OUTPUT_MP4, PACK_MP4)
    total_dur = _probe_duration(OUTPUT_MP4)
    print(f"BUILT {PACK_MP4} duration={total_dur:.2f}s bytes={PACK_MP4.stat().st_size}")


if __name__ == "__main__":
    main()
