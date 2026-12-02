#!/usr/bin/env python3
"""Generic OpenAI Agents SDK Multimodal Exploratory Common-Sense Judge.

Architecture (strictly test-layer, isolated from ``open_ontology/``):
- Loads a pure business-language exploration Skill/Charter Markdown file via ``--skill``
  (e.g. ``scripts/eval_skills/builder_qa.md``), completely decoupled from domain-agnostic
  evaluation principles.
- Drives a real headless Chromium browser (Playwright async_api) + live DSH Builder MCP
  server, reusing card capture and DOM inspection primitives from
  ``scripts/interactive_human_judge.py``.
- Uses OpenAI Agents SDK (``agents.Agent``, ``Runner``, ``OpenAIChatCompletionsModel``,
  ``RunConfig.call_model_input_filter``, ``StopAtTools``) backed by a multimodal
  vision model (defaulting to ``deepseek-flash`` / DeepSeek V4.1 Flash via direct
  official DeepSeek API, with OpenRouter ``google/gemini-4-neon`` also supported)
  so the explorer sees every live step screenshot in O(1) vision context and operates
  only real visible UI controls to test closed-loop end-user journeys.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import random
import socket
import sys
import tempfile
import threading
import time
from typing import Any, Callable, Literal
import urllib.request

import httpx
from openai import AsyncOpenAI
from pydantic import BaseModel
import uvicorn

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from agents import (  # noqa: E402
    Agent,
    OpenAIChatCompletionsModel,
    RunConfig,
    Runner,
    StopAtTools,
    function_tool,
)
from agents.exceptions import MaxTurnsExceeded  # noqa: E402
from agents.model_settings import ModelSettings  # noqa: E402
from agents.run import ModelInputData  # noqa: E402

from examples.enterprise_console_app import build_console_service  # noqa: E402
from open_ontology.console_server import create_console_app  # noqa: E402
from scripts.interactive_human_judge import (  # noqa: E402
    _MCPCardCaptureMiddleware,
    _SCREEN_INSPECT_JS,
    _build_interactive_shell_html,
    _send_builder_chat,
    _write_patch,
)

DEFAULT_SKILL_PATH = REPO_ROOT / "scripts" / "eval_skills" / "builder_qa.md"
DEFAULT_MODEL = "deepseek-flash"
DEFAULT_PROVIDER = "deepseek"

SCENARIO_POOL: dict[str, dict[str, str]] = {
    "repair": {
        "title_zh": "设备维保派工与脱敏",
        "brief_zh": (
            "你是一家商用设备维保服务公司的运营负责人。请用大白话请助手搭建："
            "客户在线提交设备报修申请（含设备名称、故障描述、联系人、联系电话、上门地址）→ 客服受理落单并派工给在岗工程师"
            "（休假或忙碌工程师不可选）→ 工程师开工维修与完工报验 → 主管验收结算（结算金额与成本仅主管可见，对客服和外部客户脱敏）。"
        ),
    },
    "procurement": {
        "title_zh": "企业采购多级金额审批与防自批",
        "brief_zh": (
            "你是一家成长型企业的行政采购负责人。请用大白话请助手搭建："
            "外部供应商/需求人发起物品申购报价单（含物品名称、数量、预估总价、用途说明、联系手机）→ 采购专员受理并核对明细"
            "（5,000 元及以内直接核准通过，超过 5,000 元必须转给财务主管终审拍板，且严禁申请人或采购专员自提自批高额采购）→ "
            "财务底价/预算余量仅财务主管可见。此外在测试中请重点验证高额单据流转及只读复核建议或人工最终拍板。"
        ),
    },
    "clinic": {
        "title_zh": "专科门诊在线预约与隐私隔离",
        "brief_zh": (
            "你是一家口腔/专科门诊的运营经理。请用大白话请助手搭建："
            "患者在线发起门诊预约（含患者姓名、联系手机、预约科室与医生、初诊症状说明、期望时段）→ 分诊台护士核查并落单确认预约 → "
            "接诊医生填写接诊记录与诊后完结。约束包括：停诊或休假医生不能被排班预约；患者病史摘要与联系电话仅分诊与主诊医生可见，对外与无关岗位脱敏。"
        ),
    },
    "inventory": {
        "title_zh": "连锁门店耗材领用与库存守恒",
        "brief_zh": (
            "你是一家连锁门店总仓的运营主管。请用大白话请助手搭建："
            "分店店长通过外部申领入口提交耗材/物料领用申请（含所属分店名、申领物资名称、申领数量、紧急说明、联系手机）→ "
            "总仓管理员审核出库（审批通过时必须一步扣减该物资的可用库存，且申领数量超过现有可用库存时必须拦截报错、严禁库存变成负数）→ "
            "物资采购单价与供应商底价仅主管可见；同时请探测不同分店之间的领用单据是否按分店互相隔离。"
        ),
    },
    "venue": {
        "title_zh": "场地与会议室预订及档期防冲突",
        "brief_zh": (
            "你是一家园区会议中心/共享场地的运营负责人。请用大白话请助手搭建："
            "外部客户或活动主办方提交场地预订申请（含场地名称、使用日期时段、预计人数、联系人与手机、用途备注）→ "
            "场馆运营专员审核确认并锁档、记录押金收取与活动结束后退还押金；如果申请取消预订则同步释放场地档期，且已被占用的档期/停用场地不可重复预订。"
        ),
    },
}


def resolve_scenario(scenario: str = "random") -> tuple[str, dict[str, str]]:
    """Resolve explicit scenario key or pick one cleanly from ``SCENARIO_POOL``."""
    clean = str(scenario or "random").strip().lower()
    if not clean or clean == "random":
        chosen = random.choice(sorted(SCENARIO_POOL.keys()))
        return chosen, dict(SCENARIO_POOL[chosen])
    if clean not in SCENARIO_POOL:
        valid = ", ".join(sorted(SCENARIO_POOL.keys()))
        raise ValueError(f"Unsupported scenario {scenario!r}; expected random or one of: {valid}")
    return clean, dict(SCENARIO_POOL[clean])


class JudgeDefect(BaseModel):
    severity: Literal["P0", "P1", "P2"]
    evidence: str
    why_unreasonable_zh: str


class ExploratoryJudgeReport(BaseModel):
    verdict: Literal["PASS", "FAIL"]
    journey_highlights_zh: list[str]
    defects: list[JudgeDefect]
    what_worked_well: list[str]
    rationale_zh: str


@dataclass
class LatestScreenshotState:
    """Holds only the latest live browser screenshot for O(1) vision context injection."""

    data_url: str | None = None
    step_label: str = ""
    path: Path | None = None


@dataclass
class JudgeSessionState:
    step_count: int = 0
    max_steps: int = 24
    builder_session_id: str | None = None
    mounted_count: int = 0
    active_card_idx: int = -1
    last_turn_new_card_start: int = -1
    page_errors: list[str] = field(default_factory=list)
    card_error_hits: list[str] = field(default_factory=list)
    transcript: list[dict[str, Any]] = field(default_factory=list)
    final_report: ExploratoryJudgeReport | None = None


def load_skill_charter(skill_path: Path) -> str:
    """Load an external exploratory QA charter Markdown file."""
    path = Path(skill_path)
    if not path.is_file():
        raise FileNotFoundError(f"Exploration QA skill charter not found: {path}")
    return path.read_text(encoding="utf-8").strip()


def compose_judge_instructions(
    charter_text: str,
    *,
    max_steps: int,
    scenario_key: str = "",
    scenario_spec: dict[str, str] | None = None,
) -> str:
    """Compose agent system instructions from the loaded charter, assigned scenario, and tool rules."""
    scenario_block = ""
    if scenario_spec:
        title_zh = str(scenario_spec.get("title_zh") or scenario_key).strip()
        brief_zh = str(scenario_spec.get("brief_zh") or "").strip()
        scenario_block = (
            "\n\n=== 本次指定业务场景（必须严格围绕该行业开展完整测试）===\n"
            f"- 场景标识：`{scenario_key}` · {title_zh}\n"
            f"- 场景背景与规则要求：{brief_zh}\n"
            "- 请不要套用其他无关行业样例；任务 A、B、C、D 全部围绕上述行业场景造真实数据与探针。"
        )
    return (
        "你是一名独立的黑盒探索评测 Agent。你必须严格站在真实终端用户的视角，亲手操作工具驱动浏览器界面与对话系统。\n\n"
        "=== 已加载的测试探索章程 ===\n"
        f"{charter_text}"
        f"{scenario_block}\n\n"
        "=== 探索工具使用纪律 ===\n"
        f"1. 你总共有约 {max_steps} 步探索预算；每次行动后工具会返回当前屏幕概览（含可点击元素编号 elem_id、下拉框索引 select_index、输入框索引 input_index、以及同步附带的最新高清截图）。\n"
        "2. 只能使用真实界面操作工具（`chat_with_assistant`, `focus_card`, `click_element`, `select_option`, `fill_form_fields`, `scroll_view`, `inspect_screen`），不得编造未看见的界面文字或按钮。\n"
        "3. 每看到系统提示新打开或推荐了一张卡片（例如业务蓝图、接待柜台、业务台账），请用 `focus_card` 切到对应卡片并结合截图检查。\n"
        "4. 当你完整走完章程要求的核心闭环（或发现明确 P0 阻断且已充分取证确认），**务必在步数耗尽前至少提前 2 步调用 `submit_final_review`** 提交最终结构化裁决与缺陷清单。\n"
        "5. 严禁客套粉饰：只要看到断头路（例如上游已提示成功但下游没有可见操作按钮或数据为空）、助手指引与真实 UI 不一致、开发黑话或排版严重遮挡，就必须如实定级为 P0 或 P1 并判 FAIL。\n"
    )


def make_latest_screenshot_filter(
    shot_state: LatestScreenshotState,
) -> Callable[[Any], ModelInputData]:
    """Build a ``RunConfig.call_model_input_filter`` injecting ONLY the latest screenshot."""

    def _filter(filter_data: Any) -> ModelInputData:
        md = filter_data.model_data
        items = list(md.input)
        if shot_state.data_url:
            items.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": f"[当前实时界面高清截图 · {shot_state.step_label or 'live'} — 请结合像素画面检查排版、按钮与可见数据]",
                        },
                        {
                            "type": "input_image",
                            "image_url": shot_state.data_url,
                            "detail": "high",
                        },
                    ],
                }
            )
        return ModelInputData(input=items, instructions=md.instructions)

    return _filter


def _normalize_judge_model(model: str, provider: str) -> str:
    """Normalize friendly aliases like ``deepseek-v4.1-flash`` onto provider-native model IDs."""
    clean_model = str(model or "").strip()
    low_model = clean_model.lower()
    clean_prov = str(provider or DEFAULT_PROVIDER).strip().lower()
    if clean_prov == "deepseek":
        if low_model in (
            "",
            "deepseek",
            "deepseek-flash",
            "deepseek-v4.1-flash",
            "deepseek/deepseek-v4.1-flash",
            "deepseek/deepseek-v4.1-flash-1017",
            "deepseek-v4.1-flash-1017",
        ):
            return "deepseek-flash"
        return clean_model
    if clean_prov == "openrouter":
        if low_model in ("", "deepseek", "deepseek-flash", "deepseek-v4.1-flash"):
            return "deepseek/deepseek-v4.1-flash"
        return clean_model
    return clean_model or DEFAULT_MODEL


def build_judge_model(
    *,
    model: str = DEFAULT_MODEL,
    provider: str = DEFAULT_PROVIDER,
    base_url: str | None = None,
) -> tuple[OpenAIChatCompletionsModel, AsyncOpenAI]:
    """Construct the OpenAI Agents SDK multimodal judge model client."""
    clean_provider = str(provider or DEFAULT_PROVIDER).strip().lower()
    eff_model = _normalize_judge_model(model, clean_provider)
    if clean_provider == "openrouter":
        api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("OPENROUTER_API_KEY is required when provider='openrouter'")
        eff_base = (base_url or "https://openrouter.ai/api/v1").rstrip("/")
        http_client = httpx.AsyncClient(trust_env=True, timeout=httpx.Timeout(120.0, connect=30.0))
    elif clean_provider == "deepseek":
        api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("DEEPSEEK_API_KEY is required when provider='deepseek'")
        eff_base = (base_url or os.environ.get("DEEPSEEK_BASE_URL") or "https://api.deepseek.com").rstrip("/")
        http_client = httpx.AsyncClient(trust_env=False, timeout=httpx.Timeout(120.0, connect=30.0))
    elif clean_provider == "openai":
        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is required when provider='openai'")
        eff_base = (base_url or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        http_client = httpx.AsyncClient(trust_env=True, timeout=httpx.Timeout(120.0, connect=30.0))
    else:
        raise ValueError(f"Unsupported judge provider {provider!r}; expected openrouter|deepseek|openai")

    client = AsyncOpenAI(
        api_key=api_key,
        base_url=eff_base,
        http_client=http_client,
        max_retries=6,
    )
    return OpenAIChatCompletionsModel(model=eff_model, openai_client=client), client


def build_exploratory_agent(
    *,
    charter_text: str,
    tools: list[Any],
    model: Any,
    max_steps: int = 48,
    scenario_key: str = "",
    scenario_spec: dict[str, str] | None = None,
) -> Agent[Any]:
    """Assemble the generic exploratory Agent with StopAtTools(['submit_final_review'])."""
    return Agent(
        name="ExploratoryCommonSenseJudge",
        instructions=compose_judge_instructions(
            charter_text,
            max_steps=max_steps,
            scenario_key=scenario_key,
            scenario_spec=scenario_spec,
        ),
        tools=list(tools),
        model=model,
        model_settings=ModelSettings(temperature=0.1, max_tokens=4096),
        tool_use_behavior=StopAtTools(stop_at_tool_names=["submit_final_review"]),
    )


def build_finalizer_agent(
    *,
    submit_tool: Any,
    model: Any,
    tool_choice: Literal["required", "auto"] = "required",
) -> Agent[Any]:
    """Assemble a single-tool finalizer agent to guarantee structured ``submit_final_review`` output."""
    return Agent(
        name="ExploratoryJudgeFinalizer",
        instructions=(
            "你的界面探索已经完成。现在请**严格只调用一次 `submit_final_review` 工具**，"
            "基于前序真实操作轨迹与截图证据，用普通人业务视角给出结构化的 PASS / FAIL 裁决与 P0/P1/P2 缺陷清单。"
            "严禁直接输出纯文本结束回复。"
        ),
        tools=[submit_tool],
        model=model,
        model_settings=ModelSettings(temperature=0.1, max_tokens=4096, tool_choice=tool_choice),
        tool_use_behavior=StopAtTools(stop_at_tool_names=["submit_final_review"]),
    )


def _format_observation(
    *,
    state: JudgeSessionState,
    event_note: str,
    screen_info: dict[str, Any],
) -> str:
    txt = str(screen_info.get("screen_text") or "").strip()
    if len(txt) > 3500:
        txt = txt[:3500] + "\n...（页面长文本已截断）"
    payload = {
        "step": state.step_count,
        "max_steps": state.max_steps,
        "remaining_steps": max(0, state.max_steps - state.step_count),
        "event_note": event_note,
        "card_count": screen_info.get("card_count", 0),
        "active_card_index": screen_info.get("active_card_index", -1),
        "all_cards": screen_info.get("all_cards", []),
        "visual_notes": screen_info.get("visual_notes", []),
        "clickables": screen_info.get("clickables", [])[:40],
        "selects": screen_info.get("selects", []),
        "inputs": screen_info.get("inputs", []),
        "scrollable_dirs": screen_info.get("scrollable_dirs", []),
        "visible_screen_text": txt,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


async def run_exploratory_agent_judge(
    *,
    skill_path: Path = DEFAULT_SKILL_PATH,
    model: str = DEFAULT_MODEL,
    provider: str = DEFAULT_PROVIDER,
    base_url: str | None = None,
    max_steps: int = 48,
    out_dir: Path | None = None,
    scenario: str = "random",
) -> dict[str, Any]:
    """Run an end-to-end live exploratory judge session against DSH Builder + Chromium cards."""
    from playwright.async_api import async_playwright

    eff_model = _normalize_judge_model(model, provider)
    eff_scenario, scenario_spec = resolve_scenario(scenario)
    charter_text = load_skill_charter(skill_path)
    judge_model, oai_client = build_judge_model(model=eff_model, provider=provider, base_url=base_url)

    with tempfile.TemporaryDirectory(prefix="oo-agent-judge-") as td:
        work = Path(td)
        ont_root = work / "ontologies"
        patch_path = work / "builder.patch.yml"
        captured_cards: list[dict[str, Any]] = []
        base_url_box: dict[str, str] = {}
        shots_dir = out_dir if out_dir is not None else (work / "shots")
        shots_dir.mkdir(parents=True, exist_ok=True)

        svc = build_console_service(mode="builder", ontologies_root=ont_root)
        app = create_console_app(svc, enabled_surfaces=("builder", "app"))
        app.add_middleware(_MCPCardCaptureMiddleware, sink=captured_cards, base_url_box=base_url_box)

        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        local_base = f"http://127.0.0.1:{port}"
        base_url_box["url"] = local_base
        _write_patch(patch_path, f"{local_base}/mcp/builder")

        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
        srv_thread = threading.Thread(target=server.run, daemon=True)
        srv_thread.start()

        try:
            for _ in range(50):
                try:
                    urllib.request.urlopen(f"{local_base}/api/builder/studio/state", timeout=1)
                    break
                except Exception:
                    await asyncio.sleep(0.1)

            client_js = (REPO_ROOT / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
            html_path = work / "live_browser.html"
            html_path.write_text(_build_interactive_shell_html(client_js), encoding="utf-8")

            state = JudgeSessionState(max_steps=max_steps)
            shot_state = LatestScreenshotState()

            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                page = await browser.new_page(viewport={"width": 1220, "height": 960})
                page.on("pageerror", lambda err: state.page_errors.append(str(err)))
                await page.goto(f"file://{html_path}", wait_until="load", timeout=25000)
                await page.wait_for_function(
                    "() => typeof window.__appendOoCard === 'function'", timeout=15000
                )
                await page.wait_for_timeout(350)

                async def _sync_new_cards() -> int:
                    start_idx = state.mounted_count
                    added = 0
                    while state.mounted_count < len(captured_cards):
                        card = captured_cards[state.mounted_count]
                        await page.evaluate("(c) => window.__appendOoCard(c)", card)
                        state.mounted_count += 1
                        added += 1
                    if added > 0:
                        state.last_turn_new_card_start = start_idx
                        state.active_card_idx = state.mounted_count - 1
                        await page.wait_for_timeout(700)
                    else:
                        state.last_turn_new_card_start = -1
                    return added

                async def _capture_and_read(event_note: str) -> str:
                    state.step_count += 1
                    info: dict[str, Any] = await page.evaluate(
                        _SCREEN_INSPECT_JS, [state.active_card_idx, state.last_turn_new_card_start]
                    )
                    err_texts = await page.locator('[data-oo-card-error="true"]').all_inner_texts()
                    for et in err_texts:
                        clean = et.strip()[:200]
                        if clean and clean not in state.card_error_hits:
                            state.card_error_hits.append(clean)
                            info.setdefault("visual_notes", []).append(f"卡片发生渲染错误：{clean}")
                    if int(info.get("card_count") or 0) > 0 and not str(info.get("screen_text") or "").strip():
                        miss_msg = f"第 {info.get('active_card_index')} 张卡片内容为空或意外崩溃消失"
                        if miss_msg not in state.card_error_hits:
                            state.card_error_hits.append(miss_msg)
                        info.setdefault("visual_notes", []).append(miss_msg)

                    shot_path: Path | None = None
                    if int(info.get("card_count") or 0) > 0:
                        shot_path = shots_dir / f"step_{state.step_count:02d}_view.png"
                        try:
                            if info.get("is_modal_open"):
                                await page.screenshot(path=str(shot_path), full_page=False)
                            else:
                                c_idx = int(info.get("active_card_index") or 0)
                                loc = page.locator(f"#chat-cards > div:nth-child({c_idx + 1})")
                                await loc.scroll_into_view_if_needed(timeout=3000)
                                await page.wait_for_timeout(120)
                                await loc.screenshot(path=str(shot_path), timeout=6000)
                        except Exception:
                            try:
                                await page.screenshot(path=str(shot_path), full_page=False)
                            except Exception:
                                shot_path = None
                    if shot_path is not None and shot_path.exists():
                        b64 = base64.b64encode(shot_path.read_bytes()).decode("ascii")
                        shot_state.data_url = f"data:image/png;base64,{b64}"
                        shot_state.step_label = f"Step {state.step_count}"
                        shot_state.path = shot_path
                    else:
                        shot_state.data_url = None
                        shot_state.step_label = f"Step {state.step_count} (no cards)"
                        shot_state.path = None

                    state.transcript.append(
                        {
                            "step": state.step_count,
                            "event_note": event_note,
                            "active_card_index": info.get("active_card_index"),
                            "card_count": info.get("card_count"),
                            "screenshot": str(shot_path) if shot_path else None,
                        }
                    )
                    return _format_observation(state=state, event_note=event_note, screen_info=info)

                @function_tool
                async def chat_with_assistant(message: str) -> str:
                    """向业务系统搭建助手发送自然语言消息（如提出需求、要求修改字段、打开柜台或台账、询问下一步怎么操作）。"""
                    sid, reply = await asyncio.to_thread(
                        _send_builder_chat,
                        patch_path,
                        str(message or "").strip(),
                        session_id=state.builder_session_id,
                    )
                    state.builder_session_id = sid
                    added = await _sync_new_cards()
                    await page.evaluate(
                        "() => window.dispatchEvent(new CustomEvent('oo:studio-state-changed'))"
                    )
                    await page.wait_for_timeout(250)
                    note = f"你发送消息：「{message}」\n助手回复：\n{reply}\n（本次对话新增 {added} 张界面卡片）"
                    return await _capture_and_read(note)

                @function_tool
                async def focus_card(card_index: int) -> str:
                    """切换当前聚焦查看并操作的屏幕卡片（card_index 为 all_cards 中的 0-based 编号）。"""
                    if state.mounted_count <= 0:
                        return await _capture_and_read("当前没有任何卡片可以切换。")
                    idx = max(0, min(int(card_index), state.mounted_count - 1))
                    state.active_card_idx = idx
                    await page.wait_for_timeout(200)
                    return await _capture_and_read(f"已切换聚焦到第 {idx} 张卡片。")

                async def _wait_until_not_busy(card_idx: int, max_polls: int = 70) -> None:
                    for _ in range(max_polls):
                        busy_btn = await page.evaluate(
                            """(cardIdx) => {
                                const isVis = (el) => {
                                    if (!el || el.nodeType !== 1) return false;
                                    const st = window.getComputedStyle(el);
                                    const r = el.getBoundingClientRect();
                                    return st.display !== 'none' && st.visibility !== 'hidden' && r.width > 0 && r.height > 0;
                                };
                                const overlays = Array.from(document.querySelectorAll('div')).filter((d) => {
                                    if (!isVis(d)) return false;
                                    const st = window.getComputedStyle(d);
                                    const r = d.getBoundingClientRect();
                                    return st.position === 'fixed' && r.width >= 400 && r.height >= 300;
                                });
                                const root = document.getElementById('chat-cards');
                                const scope = overlays.length ? overlays[overlays.length - 1] : (root && (root.children[cardIdx] || root.lastElementChild));
                                if (!scope) return false;
                                return Array.from(scope.querySelectorAll('button')).some((b) => {
                                    if (!isVis(b) || !b.disabled) return false;
                                    const txt = (b.innerText || '').trim();
                                    return /(?:处理中|提交中|办理中|发送中|保存中|执行中|核查中)/.test(txt);
                                });
                            }""",
                            card_idx,
                        )
                        if not busy_btn:
                            break
                        await page.wait_for_timeout(500)

                @function_tool
                async def click_element(target: str) -> str:
                    """点击当前聚焦卡片上的可交互元素（优先传入 clickables 中的 elem_id 如 'e5'，或按钮/链接的可见文字子串）。"""
                    if state.mounted_count <= 0:
                        return await _capture_and_read("当前没有任何卡片可供点击。")
                    idx = state.active_card_idx if state.active_card_idx >= 0 else state.mounted_count - 1
                    card_loc = page.locator(f"#chat-cards > div:nth-child({idx + 1})")
                    t_str = str(target or "").strip()
                    clicked_desc = t_str
                    ok_click = False
                    if t_str.startswith("e") and t_str[1:].isdigit():
                        elem_loc = page.locator(f'[data-oo-judge-id="{t_str}"]').first
                        if await elem_loc.count() > 0:
                            try:
                                clicked_desc = (await elem_loc.inner_text() or t_str).strip().splitlines()[0][:60]
                            except Exception:
                                clicked_desc = t_str
                            await elem_loc.scroll_into_view_if_needed(timeout=3000)
                            await elem_loc.click(timeout=5000)
                            ok_click = True
                    if not ok_click:
                        btn_loc = card_loc.locator("button:visible").filter(has_text=t_str).first
                        if await btn_loc.count() > 0:
                            await btn_loc.scroll_into_view_if_needed(timeout=3000)
                            await btn_loc.click(timeout=5000)
                            ok_click = True
                    if not ok_click:
                        any_loc = card_loc.get_by_text(t_str).first
                        if await any_loc.count() > 0:
                            await any_loc.scroll_into_view_if_needed(timeout=3000)
                            await any_loc.click(timeout=5000)
                            ok_click = True
                    await page.wait_for_timeout(600)
                    # Wait for async submission / AI reception / inbox dispatch buttons to settle
                    await _wait_until_not_busy(idx)
                    await page.wait_for_timeout(350)
                    await _sync_new_cards()
                    note = (
                        f"已点击界面元素「{clicked_desc}」（target={t_str}）。"
                        if ok_click
                        else f"未能找到或点击目标元素「{t_str}」，请核对当前页面的 clickables 清单。"
                    )
                    return await _capture_and_read(note)

                @function_tool
                async def select_option(select_index: int, option: str) -> str:
                    """在当前聚焦卡片的下拉选择框切换选项（select_index 为 selects 里的 idx，option 为选项可见文字或子串）。"""
                    if state.mounted_count <= 0:
                        return await _capture_and_read("当前没有卡片可操作下拉框。")
                    idx = state.active_card_idx if state.active_card_idx >= 0 else state.mounted_count - 1
                    res_sel = await page.evaluate(
                        """([cardIdx, selIdx, optText]) => {
                            const isVis = (el) => {
                                if (!el || el.nodeType !== 1) return false;
                                const st = window.getComputedStyle(el);
                                const r = el.getBoundingClientRect();
                                return st.display !== 'none' && st.visibility !== 'hidden' && r.width > 0 && r.height > 0;
                            };
                            const overlays = Array.from(document.querySelectorAll('div')).filter((d) => {
                                if (!isVis(d)) return false;
                                const st = window.getComputedStyle(d);
                                const r = d.getBoundingClientRect();
                                return st.position === 'fixed' && r.width >= 400 && r.height >= 300;
                            });
                            const root = document.getElementById('chat-cards');
                            const card = overlays.length ? overlays[overlays.length - 1] : (root && (root.children[cardIdx] || root.lastElementChild));
                            if (!card) return {ok: false, reason: 'card not found'};
                            const selects = Array.from(card.querySelectorAll('select')).filter(isVis);
                            const sel = selects[selIdx];
                            if (!sel) return {ok: false, reason: `select[${selIdx}] not visible`};
                            const q = String(optText || '').trim();
                            const opts = Array.from(sel.options);
                            const hit = opts.find((o) => !o.disabled && o.text.trim() === q)
                                || opts.find((o) => !o.disabled && o.text.trim().includes(q));
                            if (!hit) return {ok: false, reason: `option '${q}' not found among ${opts.map(o => o.text.trim()).join('|')}`};
                            const nativeSetter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
                            nativeSetter.call(sel, hit.value);
                            sel.dispatchEvent(new Event('input', {bubbles: true}));
                            sel.dispatchEvent(new Event('change', {bubbles: true}));
                            return {ok: true, selected: hit.text.trim()};
                        }""",
                        [idx, int(select_index), str(option or "")],
                    )
                    await page.wait_for_timeout(700)
                    note = (
                        f"已将第 {select_index} 个下拉框切换为「{res_sel.get('selected')}」。"
                        if res_sel.get("ok")
                        else f"切换下拉框失败：{res_sel.get('reason')}"
                    )
                    return await _capture_and_read(note)

                @function_tool
                async def fill_form_fields(fields_json: str) -> str:
                    """填写当前聚焦卡片上的可见输入框（fields_json 为 JSON 数组，如 `[{\"input_index\": 0, \"value\": \"张三\"}]`）。"""
                    if state.mounted_count <= 0:
                        return await _capture_and_read("当前没有卡片可填写表单。")
                    try:
                        parsed_fields = json.loads(fields_json)
                        if not isinstance(parsed_fields, list):
                            return await _capture_and_read("fields_json 必须是 JSON 数组。")
                    except Exception as exc:
                        return await _capture_and_read(f"fields_json 解析失败：{exc}")
                    idx = state.active_card_idx if state.active_card_idx >= 0 else state.mounted_count - 1
                    res_fill = await page.evaluate(
                        """([cardIdx, items]) => {
                            const isVis = (el) => {
                                if (!el || el.nodeType !== 1) return false;
                                const st = window.getComputedStyle(el);
                                const r = el.getBoundingClientRect();
                                return st.display !== 'none' && st.visibility !== 'hidden' && r.width > 0 && r.height > 0;
                            };
                            const overlays = Array.from(document.querySelectorAll('div')).filter((d) => {
                                if (!isVis(d)) return false;
                                const st = window.getComputedStyle(d);
                                const r = d.getBoundingClientRect();
                                return st.position === 'fixed' && r.width >= 400 && r.height >= 300;
                            });
                            const root = document.getElementById('chat-cards');
                            const card = overlays.length ? overlays[overlays.length - 1] : (root && (root.children[cardIdx] || root.lastElementChild));
                            if (!card) return {ok: false, reason: 'card not found'};
                            const inputs = Array.from(card.querySelectorAll('input, textarea')).filter(isVis);
                            const filled = [];
                            for (const it of items) {
                                const inp = inputs[Number(it.input_index)];
                                if (!inp) continue;
                                if (inp.type === 'checkbox') {
                                    const want = String(it.value).toLowerCase() === 'true' || it.value === true;
                                    if (inp.checked !== want) inp.click();
                                } else {
                                    const proto = inp.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
                                    const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
                                    setter.call(inp, String(it.value ?? ''));
                                    inp.dispatchEvent(new Event('input', {bubbles: true}));
                                    inp.dispatchEvent(new Event('change', {bubbles: true}));
                                }
                                filled.push(Number(it.input_index));
                            }
                            return {ok: filled.length > 0, filled};
                        }""",
                        [idx, parsed_fields],
                    )
                    await page.wait_for_timeout(350)
                    return await _capture_and_read(f"已填写输入框：{res_fill}")

                @function_tool
                async def scroll_view(direction: Literal["down", "up", "right", "left"]) -> str:
                    """滚动当前卡片中超长的表格、图表或聊天记录区域，检查被折叠/滚动裁切的内容。"""
                    if state.mounted_count <= 0:
                        return await _capture_and_read("当前没有卡片可滚动。")
                    idx = state.active_card_idx if state.active_card_idx >= 0 else state.mounted_count - 1
                    await page.evaluate(
                        """([cardIdx, dir]) => {
                            const cards = document.querySelectorAll('#chat-cards > div');
                            const card = cards[cardIdx];
                            if (!card) return;
                            const boxes = Array.from(card.querySelectorAll('div')).filter((d) => {
                                return (d.scrollWidth > d.clientWidth + 16) || (d.scrollHeight > d.clientHeight + 24);
                            });
                            for (const b of boxes) {
                                if (dir === 'right') b.scrollLeft += 320;
                                else if (dir === 'left') b.scrollLeft -= 320;
                                else if (dir === 'down') b.scrollTop += 320;
                                else if (dir === 'up') b.scrollTop -= 320;
                            }
                        }""",
                        [idx, direction],
                    )
                    await page.wait_for_timeout(250)
                    return await _capture_and_read(f"已向 {direction} 方向滚动当前卡片。")

                @function_tool
                async def inspect_screen() -> str:
                    """刷新并查看当前屏幕的完整状态、文字与高清截图。"""
                    if state.mounted_count > 0:
                        idx = state.active_card_idx if state.active_card_idx >= 0 else state.mounted_count - 1
                        await _wait_until_not_busy(idx)
                    await _sync_new_cards()
                    return await _capture_and_read("已重新刷新当前界面视图。")

                @function_tool
                async def submit_final_review(
                    verdict: Literal["PASS", "FAIL"],
                    journey_highlights_zh: list[str],
                    defects: list[JudgeDefect],
                    what_worked_well: list[str],
                    rationale_zh: str,
                ) -> str:
                    """结束黑盒探索并提交最终常识评审结果（PASS 或 FAIL + P0/P1/P2 缺陷清单）。"""
                    state.final_report = ExploratoryJudgeReport(
                        verdict=verdict,
                        journey_highlights_zh=list(journey_highlights_zh),
                        defects=list(defects),
                        what_worked_well=list(what_worked_well),
                        rationale_zh=str(rationale_zh or "").strip(),
                    )
                    return json.dumps(state.final_report.model_dump(mode="json"), ensure_ascii=False)

                agent = build_exploratory_agent(
                    charter_text=charter_text,
                    tools=[
                        chat_with_assistant,
                        focus_card,
                        click_element,
                        select_option,
                        fill_form_fields,
                        scroll_view,
                        inspect_screen,
                        submit_final_review,
                    ],
                    model=judge_model,
                    max_steps=max_steps,
                    scenario_key=eff_scenario,
                    scenario_spec=scenario_spec,
                )
                run_cfg = RunConfig(
                    tracing_disabled=True,
                    call_model_input_filter=make_latest_screenshot_filter(shot_state),
                )
                kickoff = (
                    f"本次指派你以「{scenario_spec['title_zh']}」企业负责人的真实视角进行端到端黑盒体验。"
                    "请严格按照章程与指定场景要求，先用 `chat_with_assistant` 发起第一步对话，"
                    "然后结合每张卡片与截图亲手走完业务闭环、演进改规则及越权探针，最后调用 `submit_final_review` 给出诚实裁决。"
                )
                run_res = None
                try:
                    run_res = await Runner.run(agent, kickoff, run_config=run_cfg, max_turns=max_steps + 4)
                except MaxTurnsExceeded:
                    run_res = None

                if state.final_report is None:
                    fin_prompt = (
                        "探索阶段已经结束，请立即调用 `submit_final_review` 工具提交本次盲评的最终结构化结论"
                        "（必须基于刚才实际操作看到的界面事实，严禁编造或直接输出纯文本）。"
                    )
                    if run_res is not None:
                        fin_input: Any = list(run_res.to_input_list()) + [{"role": "user", "content": fin_prompt}]
                    else:
                        digest_lines = [
                            f"- Step {t['step']} (card {t['active_card_index']}/{t['card_count']}): {str(t['event_note'])[:280]}"
                            for t in state.transcript[-25:]
                        ]
                        fin_input = fin_prompt + "\n\n近期真实探索轨迹摘要：\n" + "\n".join(digest_lines)
                    for tc in ("required", "auto"):
                        if state.final_report is not None:
                            break
                        try:
                            fin_agent = build_finalizer_agent(
                                submit_tool=submit_final_review,
                                model=judge_model,
                                tool_choice=tc,  # type: ignore[arg-type]
                            )
                            await Runner.run(
                                fin_agent,
                                fin_input,
                                run_config=RunConfig(
                                    tracing_disabled=True,
                                    call_model_input_filter=make_latest_screenshot_filter(shot_state),
                                ),
                                max_turns=3,
                            )
                        except Exception:
                            if tc == "required":
                                continue
                            break

                await browser.close()

            raw_final_out = str(getattr(run_res, "final_output", "") or "").strip() if run_res is not None else ""
            if state.final_report is None:
                fallback = ExploratoryJudgeReport(
                    verdict="FAIL",
                    journey_highlights_zh=[
                        f"步数达到上限（{state.step_count}/{max_steps}），探索未完成主动收尾。"
                    ],
                    defects=[
                        JudgeDefect(
                            severity="P1",
                            evidence=f"step {state.step_count}",
                            why_unreasonable_zh="未在限定探索步数内顺利走完闭环或主动收口提交评审。",
                        )
                    ],
                    what_worked_well=[],
                    rationale_zh="探索超时未调用 submit_final_review，保守判 FAIL。",
                )
            else:
                fallback = state.final_report

            result_payload = {
                **fallback.model_dump(mode="json"),
                "executed_at": datetime.now(timezone.utc).isoformat(),
                "judge_model": eff_model,
                "judge_provider": provider,
                "scenario": eff_scenario,
                "scenario_title_zh": scenario_spec["title_zh"],
                "skill_path": str(skill_path),
                "steps_taken": state.step_count,
                "cards_seen_count": state.mounted_count,
                "page_errors": state.page_errors,
                "card_error_hits": state.card_error_hits,
                "raw_final_output": raw_final_out[:1200] if state.final_report is None else "",
                "transcript": state.transcript,
                "screenshots_dir": str(shots_dir),
            }
            if out_dir is not None:
                (out_dir / "report.json").write_text(
                    json.dumps(result_payload, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                md_lines = [
                    f"# Exploratory Agent Judge Report ({eff_model})",
                    f"- Verdict: **{result_payload['verdict']}**",
                    f"- Scenario: `{eff_scenario}` ({scenario_spec['title_zh']})",
                    f"- Skill Charter: `{skill_path}`",
                    f"- Steps: {state.step_count}/{max_steps} · Cards: {state.mounted_count}",
                    f"- Page Errors: {len(state.page_errors)} · Card Errors: {len(state.card_error_hits)}",
                    "",
                    "## Rationale",
                    result_payload["rationale_zh"],
                    "",
                    "## Journey Highlights",
                    *[f"- {h}" for h in result_payload["journey_highlights_zh"]],
                    "",
                    "## Defects",
                ]
                if not result_payload["defects"]:
                    md_lines.append("- None")
                else:
                    for d in result_payload["defects"]:
                        md_lines.append(f"- **[{d['severity']}]** ({d['evidence']}): {d['why_unreasonable_zh']}")
                md_lines += ["", "## What Worked Well", *[f"- {w}" for w in result_payload["what_worked_well"]]]
                (out_dir / "transcript.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
            return result_payload
        finally:
            await oai_client.close()
            server.should_exit = True
            srv_thread.join(timeout=5)
            svc.close()
            svc.runtime.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="OpenAI Agents SDK Multimodal Exploratory Common-Sense Judge")
    parser.add_argument("--skill", type=Path, default=DEFAULT_SKILL_PATH, help="Path to exploratory QA skill charter")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Multimodal judge model id or alias (default: deepseek-flash)")
    parser.add_argument("--provider", default=DEFAULT_PROVIDER, help="deepseek | openrouter | openai (default: deepseek)")
    parser.add_argument("--base-url", default=None, help="Optional custom OpenAI-compatible base URL")
    parser.add_argument("--max-steps", type=int, default=48, help="Exploration step budget")
    parser.add_argument(
        "--scenario",
        default="random",
        help="Scenario key from SCENARIO_POOL or 'random' (random | repair | procurement | clinic | inventory | venue)",
    )
    parser.add_argument("--out-dir", type=Path, default=None, help="Directory to save report.json, transcript.md, screenshots")
    args = parser.parse_args()
    out = asyncio.run(
        run_exploratory_agent_judge(
            skill_path=args.skill,
            model=args.model,
            provider=args.provider,
            base_url=args.base_url,
            max_steps=args.max_steps,
            out_dir=args.out_dir,
            scenario=args.scenario,
        )
    )
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out.get("verdict") == "PASS" and not out.get("page_errors") else 1


if __name__ == "__main__":
    raise SystemExit(main())
