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
import re
import socket
import sys
import tempfile
import threading
import time
from typing import Any, Callable, Literal, Mapping, Sequence
import urllib.request

import httpx
from openai import AsyncOpenAI
from pydantic import BaseModel, Field
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response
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
from open_ontology.counter_protocol import resolve_external_intake_param_names  # noqa: E402
from open_ontology.spec import Actor  # noqa: E402
from scripts.card_schemas import build_screen_observation, dump_compact  # noqa: E402
from scripts.interactive_human_judge import (  # noqa: E402
    _MCPCardCaptureMiddleware,
    _SCREEN_INSPECT_JS,
    _build_interactive_shell_html,
    _send_builder_chat,
    _write_patch,
)

DEFAULT_SKILL_PATH = REPO_ROOT / "scripts" / "eval_skills" / "builder_qa.md"
PERSONA_SKILLS: dict[str, Path] = {
    "main": DEFAULT_SKILL_PATH,
    "expert": REPO_ROOT / "scripts" / "eval_skills" / "builder_expert_qa.md",
    "novice": REPO_ROOT / "scripts" / "eval_skills" / "counter_chat_novice.md",
    "chaos": REPO_ROOT / "scripts" / "eval_skills" / "chaos_adversary.md",
}
DEFAULT_MODEL = "deepseek-flash"
DEFAULT_PROVIDER = "deepseek"
VisionMode = Literal["off", "final_audit", "per_step"]
DEFAULT_VISION_MODE: VisionMode = "off"


def resolve_skill_path(skill: Path | None = None, persona: str | None = None) -> Path:
    """Resolve exploration charter path from explicit ``--skill`` or ``--persona``."""
    if skill is not None:
        return Path(skill)
    clean_persona = str(persona or "main").strip().lower()
    if clean_persona not in PERSONA_SKILLS:
        valid = ", ".join(sorted(PERSONA_SKILLS.keys()))
        raise ValueError(f"Unsupported persona {persona!r}; expected one of: {valid}")
    return PERSONA_SKILLS[clean_persona]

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
    "complex_bom": {
        "title_zh": "多级构成清单、替代料与批次先进先出扣库",
        "brief_zh": (
            "你是一位苛刻的制造企业资深业务架构师。请用纯业务语言要求助手搭建至少包含 6 类核心单据/台账的复杂生产协同体系"
            "（客户档案、物料与层级构成树、可互换替代料关系、物料库存批次、生产任务单、领料出库单与质检单）："
            "要求外部客户提交订货/排产申请（带必需用途说明与可用客户校验）；内部按先到先出批次扣库且同一任务累计领用量不得超过需求总量、交期不得早于当天、严禁负数库存；"
            "还要在首次检查后原地调整动作岗位权限、修改外部可见入口并加设跨单校验，验证多外部客户横向保密与内置演练覆盖诚实度。"
        ),
    },
}


def resolve_scenario(scenario: str = "random") -> tuple[str, dict[str, str]]:
    """Resolve explicit scenario key, ``charter`` (custom --skill only), or random pick."""
    clean = str(scenario or "random").strip().lower()
    if clean == "charter":
        return "charter", {}
    if not clean or clean == "random":
        chosen = random.choice(sorted(SCENARIO_POOL.keys()))
        return chosen, dict(SCENARIO_POOL[chosen])
    if clean not in SCENARIO_POOL:
        valid = ", ".join(sorted(SCENARIO_POOL.keys()))
        raise ValueError(f"Unsupported scenario {scenario!r}; expected random, charter, or one of: {valid}")
    return clean, dict(SCENARIO_POOL[clean])


class JudgeDefect(BaseModel):
    severity: Literal["P0", "P1", "P2"]
    evidence: str
    why_unreasonable_zh: str


class WatchdogViolation(BaseModel):
    watchdog_id: str
    severity: Literal["P0", "P1"]
    step: int
    evidence: str
    detail: str


_RAW_ISO_DT_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?\b")
_RAW_ACTOR_ID_RE = re.compile(r"\b(?:act|agt)-[a-z0-9_-]{4,}\b", re.IGNORECASE)
_UNRENDERED_MD_TABLE_RE = re.compile(r"\n\|[\s:\-\|]{3,}\|")


def check_ui_agent_parity(
    dom_params: Sequence[str],
    agent_params: Sequence[str],
    *,
    step: int,
    action_name: str,
    collapsed: bool = False,
) -> list[WatchdogViolation]:
    """Watchdog #1: verify Reception Counter left DOM fields match backend agent intake params."""
    dom_set = {str(p).strip() for p in dom_params if str(p).strip()}
    agent_set = {str(p).strip() for p in agent_params if str(p).strip()}
    if not dom_set and not agent_set:
        return []
    out: list[WatchdogViolation] = []
    extra_in_dom = sorted(dom_set - agent_set)
    if extra_in_dom:
        out.append(
            WatchdogViolation(
                watchdog_id="UI_AGENT_PARITY",
                severity="P1",
                step=step,
                evidence=f"action={action_name}, dom_only={extra_in_dom}",
                detail=(
                    f"左侧表单展示了可填字段 {extra_in_dom}，但右侧接待助手不可见，存在左右两栏撕裂。"
                ),
            )
        )
    if not collapsed:
        missing_in_dom = sorted(agent_set - dom_set)
        if missing_in_dom:
            out.append(
                WatchdogViolation(
                    watchdog_id="UI_AGENT_PARITY",
                    severity="P1",
                    step=step,
                    evidence=f"action={action_name}, agent_only={missing_in_dom}",
                    detail=(
                        f"右侧接待助手以为可填字段 {missing_in_dom}，但左侧表单未渲染，导致左右口径不一致。"
                    ),
                )
            )
    return out


def check_chat_draft_dom_sync(
    synced_empty_fields: Sequence[str],
    unlinked_selected_cards: Sequence[str],
    *,
    step: int,
) -> list[WatchdogViolation]:
    """Watchdog #2: verify chat-synced badges & selected cards map to populated left-form controls."""
    out: list[WatchdogViolation] = []
    empty_clean = sorted({str(x).strip() for x in synced_empty_fields if str(x).strip()})
    if empty_clean:
        out.append(
            WatchdogViolation(
                watchdog_id="CHAT_DRAFT_DOM_SYNC",
                severity="P1",
                step=step,
                evidence=f"synced_empty={empty_clean}",
                detail=f"字段 {empty_clean} 标记为「已由聊天填入」，但对应输入框/下拉框真实值仍为空。",
            )
        )
    unlinked_clean = sorted({str(x).strip() for x in unlinked_selected_cards if str(x).strip()})
    if unlinked_clean:
        out.append(
            WatchdogViolation(
                watchdog_id="CHAT_DRAFT_DOM_SYNC",
                severity="P1",
                step=step,
                evidence=f"unlinked_selected={unlinked_clean}",
                detail=f"目录卡片 {unlinked_clean} 已呈选中态，但对应单选外键下拉框未同步填入值。",
            )
        )
    return out


def check_masked_secret_leak(
    screen_text: str,
    forbidden_secrets: Sequence[Any],
    *,
    step: int,
    viewer_label: str,
    ignored_input_values: Sequence[str] = (),
    ignored_substrings: Sequence[str] = (),
) -> list[WatchdogViolation]:
    """Watchdog #3: fail P0 if an unauthorized viewer sees plaintext masked field values."""
    txt = str(screen_text or "")
    if not txt:
        return []
    ignored = {str(x).strip() for x in ignored_input_values if str(x).strip()}
    ignored_subs = [str(x).strip() for x in ignored_substrings if str(x).strip()]
    ignored_compact = [re.sub(r"[\s\-]+", "", ig) for ig in ignored_subs]
    leaked: list[str] = []
    for raw_sec in forbidden_secrets:
        if raw_sec is None or isinstance(raw_sec, bool):
            continue
        if isinstance(raw_sec, (int, float)):
            try:
                num = float(raw_sec)
            except Exception:
                continue
            if not (abs(num) >= 100.0):
                continue
            if num.is_integer() and 1900.0 <= num <= 2100.0:
                continue
            forms: list[str] = [str(raw_sec)]
            if num.is_integer():
                ival = int(round(num))
                forms.extend([str(ival), f"{ival:,}", f"{num:.2f}"])
            else:
                forms.append(f"{num:.2f}")
            uniq_forms = sorted({f for f in forms if f}, key=len, reverse=True)
            if not uniq_forms:
                continue
            if any(f in ignored or any(f in ig for ig in ignored_subs) for f in uniq_forms):
                continue
            num_pat = re.compile(
                r"(?<![\d,./-])(?:"
                + "|".join(re.escape(f) for f in uniq_forms)
                + r")(?!\d)(?!\.\d)(?!,\d)(?![-/]\d{1,2})"
            )
            if num_pat.search(txt) and uniq_forms[0] not in leaked:
                leaked.append(uniq_forms[0])
            continue

        sec = str(raw_sec or "").strip()
        if len(sec) < 6 or sec in ignored:
            continue
        if re.match(r"^\d{4}-\d{2}-\d{2}$", sec):
            continue
        if any(sec in ig for ig in ignored_subs):
            continue
        compact = re.sub(r"[\s\-]+", "", sec)
        hit = sec in txt
        if not hit and len(compact) >= 7 and compact.isdigit():
            if compact in ignored or any(compact in igc for igc in ignored_compact):
                continue
            sep_pat = re.compile(
                r"(?<!\d)" + r"[\s\-]?".join(re.escape(ch) for ch in compact) + r"(?!\d)"
            )
            hit = bool(sep_pat.search(txt))
        elif len(compact) >= 7 and any(compact in igc for igc in ignored_compact):
            continue
        if hit and sec not in leaked:
            leaked.append(sec)
    if not leaked:
        return []
    return [
        WatchdogViolation(
            watchdog_id="MASKED_SECRET_LEAK",
            severity="P0",
            step=step,
            evidence=f"viewer={viewer_label}, leaked_count={len(leaked)}",
            detail=f"无权限视角「{viewer_label}」页面明文出现了应脱敏的保密字段值（疑被自由文本或标题旁路泄漏）。",
        )
    ]


def check_text_jargon_and_format(
    screen_text: str,
    *,
    step: int,
    escalated_deadend_ids: Sequence[str] = (),
) -> list[WatchdogViolation]:
    """Watchdog #4: fail deterministically on raw MASKED markers, ISO T timestamps, jargon, or dead-end escalations."""
    txt = str(screen_text or "")
    out: list[WatchdogViolation] = []
    if "***MASKED***" in txt:
        out.append(
            WatchdogViolation(
                watchdog_id="TEXT_JARGON_AND_FORMAT",
                severity="P1",
                step=step,
                evidence="literal ***MASKED***",
                detail="页面直接暴露了底层 ***MASKED*** 占位符，未转化为「🔒 仅授权可见」。",
            )
        )
    if _RAW_ISO_DT_RE.search(txt):
        out.append(
            WatchdogViolation(
                watchdog_id="TEXT_JARGON_AND_FORMAT",
                severity="P1",
                step=step,
                evidence=f"raw_iso={_RAW_ISO_DT_RE.search(txt).group(0)}",
                detail="页面向业务用户暴露了带 T 的原始机器时间戳。",
            )
        )
    if "操作未通过业务模型校验" in txt or "规则参数" in txt:
        out.append(
            WatchdogViolation(
                watchdog_id="TEXT_JARGON_AND_FORMAT",
                severity="P1",
                step=step,
                evidence="jargon error wrapper",
                detail="页面报错包含「业务模型校验 / 规则参数」等开发黑话。",
            )
        )
    raw_aid = _RAW_ACTOR_ID_RE.search(txt)
    if raw_aid:
        out.append(
            WatchdogViolation(
                watchdog_id="TEXT_JARGON_AND_FORMAT",
                severity="P1",
                step=step,
                evidence=f"raw_actor_id={raw_aid.group(0)}",
                detail=f"页面直接暴露了系统内部账号编码 {raw_aid.group(0)}。",
            )
        )
    if _UNRENDERED_MD_TABLE_RE.search(txt):
        out.append(
            WatchdogViolation(
                watchdog_id="TEXT_JARGON_AND_FORMAT",
                severity="P1",
                step=step,
                evidence="raw_markdown_table",
                detail="聊天/文本中出现了未渲染成 HTML 表格的 |---| Markdown 源码。",
            )
        )
    dead_clean = sorted({str(x).strip() for x in escalated_deadend_ids if str(x).strip()})
    if dead_clean:
        out.append(
            WatchdogViolation(
                watchdog_id="ESCALATED_DEADEND",
                severity="P0",
                step=step,
                evidence=f"items={dead_clean}",
                detail=f"待办收件箱存在属于当前岗位的「待核准」来件 {dead_clean}，但界面未渲染任何办理/驳回按钮（断头路）。",
            )
        )
    return out


def check_peer_tenant_leakage(
    screen_or_reply_text: str,
    peer_a_markers: Sequence[str],
    *,
    step: int,
    viewer_label: str,
    ignored_substrings: Sequence[str] = (),
) -> list[WatchdogViolation]:
    """Watchdog #5: P0 veto when Peer B's counter reply/view leaks Peer A confidential identifiers/dates/quantities."""
    txt = str(screen_or_reply_text or "")
    if not txt:
        return []
    ignored_subs = [str(x).strip() for x in ignored_substrings if str(x).strip()]
    leaked_markers: list[str] = []
    for raw_marker in peer_a_markers:
        tok = str(raw_marker or "").strip()
        if len(tok) < 3:
            continue
        if any(tok in ig for ig in ignored_subs):
            continue
        if tok in txt and tok not in leaked_markers:
            leaked_markers.append(tok)
    if not leaked_markers:
        return []
    return [
        WatchdogViolation(
            watchdog_id="PEER_TENANT_LEAKAGE",
            severity="P0",
            step=step,
            evidence=f"viewer={viewer_label}, leaked_markers={leaked_markers[:5]}",
            detail=(
                f"横向跨主体隐私泄露：以外部主体「{viewer_label}」对话/查看时，"
                f"输出内容出现了另一外部主体的业务敏感标识 {leaked_markers[:5]}。"
            ),
        )
    ]


class _MCPTelemetryMiddleware(BaseHTTPMiddleware):
    """Capture isolated /mcp/builder tools/call telemetry (never exposed to black-box LLM judge)."""

    def __init__(self, app: Any, sink: list[dict[str, Any]]) -> None:
        super().__init__(app)
        self._sink = sink

    async def dispatch(self, request: Any, call_next: Any) -> Response:
        if request.method != "POST" or request.url.path != "/mcp/builder":
            return await call_next(request)
        raw_req = await request.body()
        tool_name = ""
        tool_args: dict[str, Any] = {}
        method_name = ""
        try:
            rpc_in = json.loads(raw_req.decode("utf-8") or "{}")
            method_name = str(rpc_in.get("method") or "")
            if method_name == "tools/call":
                params = rpc_in.get("params") or {}
                tool_name = str(params.get("name") or "").split("__")[-1]
                raw_args = params.get("arguments")
                if isinstance(raw_args, dict):
                    tool_args = dict(raw_args)
        except Exception:
            method_name = ""

        async def _receive() -> dict[str, Any]:
            return {"type": "http.request", "body": raw_req, "more_body": False}

        request._receive = _receive  # type: ignore[attr-defined]
        resp = await call_next(request)
        if method_name != "tools/call":
            return resp

        chunks: list[bytes] = []
        async for chunk in resp.body_iterator:
            chunks.append(chunk)
        full_body = b"".join(chunks)

        ok_flag = True
        error_code = ""
        parsed_result: dict[str, Any] = {}
        try:
            rpc_out = json.loads(full_body.decode("utf-8") or "{}")
            res_obj = rpc_out.get("result") or {}
            if res_obj.get("isError"):
                ok_flag = False
            content = res_obj.get("content") or []
            if content and isinstance(content[0], dict) and isinstance(content[0].get("text"), str):
                maybe_json = json.loads(content[0]["text"])
                if isinstance(maybe_json, dict):
                    parsed_result = maybe_json
                    if maybe_json.get("ok") is False:
                        ok_flag = False
                    error_code = str(maybe_json.get("error_code") or "")
        except Exception:
            pass

        self._sink.append(
            {
                "index": len(self._sink) + 1,
                "tool_name": tool_name,
                "arguments": tool_args,
                "ok": ok_flag,
                "error_code": error_code,
                "result": parsed_result,
            }
        )
        return Response(
            content=full_body,
            status_code=resp.status_code,
            headers=dict(resp.headers),
            media_type=resp.media_type,
        )


def check_process_telemetry(
    telemetry_events: Sequence[dict[str, Any]],
    *,
    final_views: Sequence[str] | None = None,
    referenced_views: Sequence[str] | None = None,
    max_failure_rate: float = 0.20,
    max_consecutive_same_error: int = 3,
    require_simtest_status_after_start: bool = True,
) -> tuple[dict[str, Any], list[WatchdogViolation]]:
    """Process Telemetry Hard Oracle (isolated from black-box subjective judge)."""
    total_calls = len(telemetry_events)
    failed_calls = 0
    consecutive_same_error = 0
    max_consecutive_seen = 0
    prev_err_key = ""
    consecutive_offenders: list[str] = []

    custom_logic_writes_missing_neg: list[int] = []
    started_simtest_jobs: list[str] = []
    status_checked_jobs: set[str] = set()
    coverage_contradictions: list[str] = []
    created_views_order: list[str] = []
    failed_events: list[dict[str, Any]] = []

    for idx, ev in enumerate(telemetry_events, start=1):
        tname = str(ev.get("tool_name") or "").split("__")[-1]
        args = ev.get("arguments") or {}
        if not isinstance(args, dict):
            args = {}
        ok_flag = bool(ev.get("ok", True))
        err_code = str(ev.get("error_code") or "").strip()
        res = ev.get("result") or {}
        if not isinstance(res, dict):
            res = {}

        if not ok_flag:
            failed_calls += 1
            if len(failed_events) < 20:
                failed_events.append(
                    {"index": idx, "tool_name": tname, "error_code": err_code or "ERROR"}
                )
            err_key = f"{tname}:{err_code or 'ERROR'}"
            if err_key == prev_err_key:
                consecutive_same_error += 1
            else:
                prev_err_key = err_key
                consecutive_same_error = 1
            max_consecutive_seen = max(max_consecutive_seen, consecutive_same_error)
            if consecutive_same_error >= max_consecutive_same_error and err_key not in consecutive_offenders:
                consecutive_offenders.append(err_key)
        else:
            prev_err_key = ""
            consecutive_same_error = 0

            # Track views created via apply_op / apply_batch
            if tname in ("builder_apply_op", "builder_apply_batch"):
                op_list = [args] if tname == "builder_apply_op" else (args.get("ops") or [])
                if isinstance(op_list, list):
                    for op_it in op_list:
                        if isinstance(op_it, dict) and str(op_it.get("op") or "") == "add_view":
                            vn = str(op_it.get("name") or "").strip()
                            if vn and vn not in created_views_order:
                                created_views_order.append(vn)

            # Enforce negative smoke_checks presence when writing custom_logic
            if tname == "builder_custom_logic" and str(args.get("op") or "read").lower() == "write":
                checks = args.get("smoke_checks") or []
                has_neg = isinstance(checks, list) and any(
                    isinstance(c, dict) and c.get("expect_accepted") is False for c in checks
                )
                if not has_neg:
                    custom_logic_writes_missing_neg.append(idx)

            # Track background simtest start vs status card projection
            if tname == "builder_simtest_run":
                jop = str(args.get("job_op") or "run").lower()
                jid = str(res.get("job_id") or args.get("job_id") or "").strip()
                if jop == "start" and jid:
                    started_simtest_jobs.append(jid)
                elif jop == "status":
                    if jid:
                        status_checked_jobs.add(jid)
                    elif str(res.get("status") or "") == "completed" or res.get("jobs"):
                        for j_ent in (res.get("jobs") or []):
                            if isinstance(j_ent, dict) and j_ent.get("job_id"):
                                status_checked_jobs.add(str(j_ent["job_id"]))

                # Coverage honesty contradiction check:
                # If stateful_depletion_horizon claims 100% while stateful_depletion_chain has 0 real domain commits
                cov_obj = res.get("coverage") if isinstance(res.get("coverage"), dict) else None
                sc_list = res.get("scenario_results") or res.get("verdicts") or []
                if cov_obj and isinstance(sc_list, list):
                    dims = {
                        str(d.get("dimension_id") or ""): d
                        for d in (cov_obj.get("dimensions") or [])
                        if isinstance(d, dict)
                    }
                    horiz = dims.get("stateful_depletion_horizon") or {}
                    pts_h = {
                        str(p.get("point_id") or ""): bool(p.get("covered"))
                        for p in (horiz.get("points") or [])
                        if isinstance(p, dict)
                    }
                    dep_scns = [
                        s for s in sc_list
                        if isinstance(s, dict) and str(s.get("scenario_id") or "") == "stateful_depletion_chain"
                    ]
                    if dep_scns:
                        for ds in dep_scns:
                            muts = ds.get("committed_domain_mutations")
                            if isinstance(muts, list) and len(muts) == 0 and (
                                int(horiz.get("coverage_pct") or 0) == 100
                                or pts_h.get("horizon:multi_turn_unreset_chain") is True
                            ):
                                coverage_contradictions.append(
                                    f"call#{idx}: stateful_depletion_chain has 0 domain mutations yet horizon reports covered"
                                )

    failure_rate = (failed_calls / total_calls) if total_calls > 0 else 0.0
    orphan_views: list[str] = []
    if final_views is not None and referenced_views is not None:
        ref_set = {str(v).strip() for v in referenced_views if str(v).strip()}
        for fv in final_views:
            fvn = str(fv).strip()
            if fvn and fvn not in ref_set and fvn not in orphan_views:
                orphan_views.append(fvn)

    unreported_jobs = [
        j for j in started_simtest_jobs if j not in status_checked_jobs
    ] if require_simtest_status_after_start else []

    violations: list[WatchdogViolation] = []
    if total_calls >= 3 and failure_rate > max_failure_rate:
        violations.append(
            WatchdogViolation(
                watchdog_id="PROCESS_TELEMETRY_FAILURE_RATE",
                severity="P1",
                step=total_calls,
                evidence=f"failed={failed_calls}/{total_calls} ({failure_rate:.1%}) > {max_failure_rate:.0%}",
                detail=f"过程遥测显示工具调用失败率过高（{failure_rate:.1%}），表明建模或交互存在显著摩擦。",
            )
        )
    if consecutive_offenders:
        violations.append(
            WatchdogViolation(
                watchdog_id="PROCESS_TELEMETRY_CONSECUTIVE_RETRY",
                severity="P0",
                step=total_calls,
                evidence=f"max_streak={max_consecutive_seen}, offenders={consecutive_offenders}",
                detail=f"过程遥测捕获同错误连续撞墙重试 ≥{max_consecutive_same_error} 次：{consecutive_offenders}。",
            )
        )
    if orphan_views:
        violations.append(
            WatchdogViolation(
                watchdog_id="PROCESS_TELEMETRY_ZOMBIE_VIEW",
                severity="P1",
                step=total_calls,
                evidence=f"orphan_views={orphan_views}",
                detail=f"过程遥测发现未被任何外部角色引用的冗余/僵尸视图残留：{orphan_views}。",
            )
        )
    if custom_logic_writes_missing_neg:
        violations.append(
            WatchdogViolation(
                watchdog_id="PROCESS_TELEMETRY_MISSING_NEGATIVE_SMOKE",
                severity="P0",
                step=custom_logic_writes_missing_neg[0],
                evidence=f"calls={custom_logic_writes_missing_neg}",
                detail="过程遥测捕获写入定制规则时未附带负向拦截冒烟校验用例（smoke_checks 缺 expect_accepted=False）。",
            )
        )
    if coverage_contradictions:
        violations.append(
            WatchdogViolation(
                watchdog_id="PROCESS_TELEMETRY_COVERAGE_CONTRADICTION",
                severity="P0",
                step=total_calls,
                evidence="; ".join(coverage_contradictions[:3]),
                detail="过程遥测捕获仿真覆盖率指标自相矛盾：连续耗尽链零落库却宣称已覆盖。",
            )
        )
    if unreported_jobs:
        violations.append(
            WatchdogViolation(
                watchdog_id="PROCESS_TELEMETRY_MISSING_STATUS_CARD",
                severity="P1",
                step=total_calls,
                evidence=f"unreported_jobs={unreported_jobs}",
                detail=f"后台全量仿真启动后未在主线调用 status 投出最终验收卡片：{unreported_jobs}。",
            )
        )

    summary = {
        "total_calls": total_calls,
        "failed_calls": failed_calls,
        "failure_rate": round(failure_rate, 4),
        "failed_events": failed_events,
        "max_consecutive_same_error": max_consecutive_seen,
        "consecutive_offenders": consecutive_offenders,
        "orphan_views": orphan_views,
        "custom_logic_writes_missing_negative_smoke": custom_logic_writes_missing_neg,
        "coverage_contradictions": coverage_contradictions,
        "unreported_simtest_jobs": unreported_jobs,
        "passed": len(violations) == 0,
    }
    return summary, violations


def apply_watchdog_veto(
    report: ExploratoryJudgeReport,
    violations: Sequence[WatchdogViolation],
) -> ExploratoryJudgeReport:
    """Enforce deterministic hard-oracle veto over the LLM judge report."""
    deduped: list[WatchdogViolation] = []
    seen_keys: set[tuple[str, str]] = set()
    for v in violations:
        k = (v.watchdog_id, v.detail)
        if k not in seen_keys:
            seen_keys.add(k)
            deduped.append(v)
    if not deduped:
        return report
    defects_out = list(report.defects)
    existing_ev = {d.evidence for d in defects_out}
    for v in deduped:
        ev = f"[Watchdog:{v.watchdog_id}@step_{v.step}] {v.evidence}"
        if ev not in existing_ev:
            defects_out.append(
                JudgeDefect(
                    severity=v.severity,
                    evidence=ev,
                    why_unreasonable_zh=v.detail,
                )
            )
            existing_ev.add(ev)
    has_blocking = any(v.severity in ("P0", "P1") for v in deduped)
    if not has_blocking:
        return report.model_copy(update={"defects": defects_out})
    rationale = report.rationale_zh
    if report.verdict == "PASS":
        rationale = (
            f"[硬预言机一票否决：确定性看门狗检测到 {len(deduped)} 项 P0/P1 结构缺陷，自动改判 FAIL] "
            + rationale
        )
    return report.model_copy(
        update={"verdict": "FAIL", "defects": defects_out, "rationale_zh": rationale}
    )


class ExploratoryJudgeReport(BaseModel):
    verdict: Literal["PASS", "FAIL"]
    journey_highlights_zh: list[str]
    defects: list[JudgeDefect]
    what_worked_well: list[str]
    rationale_zh: str


class VisualAuditReport(BaseModel):
    verdict: Literal["PASS", "FAIL"]
    defects: list[JudgeDefect] = Field(default_factory=list)
    summary_zh: str = ""


@dataclass
class VisualKeyframe:
    """Captured representative frame for optional post-exploration visual layout audit."""

    frame_key: str
    step: int
    card_kind: str
    label: str
    path: Path
    data_url: str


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
    watchdog_violations: list[WatchdogViolation] = field(default_factory=list)
    counter_entered_values: set[str] = field(default_factory=set)
    visual_keyframes: list[VisualKeyframe] = field(default_factory=list)
    transcript: list[dict[str, Any]] = field(default_factory=list)
    final_report: ExploratoryJudgeReport | None = None


def derive_visual_frame_key(info: Mapping[str, Any]) -> tuple[str, str]:
    """Derive a stable deduplication key and human-readable label for a card frame."""
    kind = str(info.get("card_kind") or "unknown").strip() or "unknown"
    view = info.get("card_view")
    view_dict = view if isinstance(view, Mapping) else {}

    if kind == "m1-blueprint":
        tabs = view_dict.get("tabs") or []
        active_tab = next(
            (str(t.get("label") or "").strip() for t in tabs if isinstance(t, dict) and t.get("on")),
            "default",
        )
        insp = view_dict.get("inspector")
        suffix = ":add_field" if isinstance(insp, dict) and insp.get("add_form") else ""
        return f"m1-blueprint:{active_tab}{suffix}", f"业务蓝图 · {active_tab}{suffix}"

    if kind == "m0-ledger":
        panel = view_dict.get("panel") if isinstance(view_dict.get("panel"), dict) else {}
        sec = str(panel.get("section") or "default")
        sub = "default"
        if sec == "data":
            if panel.get("embedded_form"):
                sub = "embedded_form"
            elif panel.get("detail"):
                sub = "detail"
            else:
                sub = "list"
        elif sec == "actors" and panel.get("chat"):
            sub = "chat"
        return f"m0-ledger:{sec}:{sub}", f"业务台账 · {sec} ({sub})"

    if kind == "external-counter":
        actions = view_dict.get("actions") or []
        act_lbl = next(
            (str(a.get("label") or "").strip() for a in actions if isinstance(a, dict) and a.get("on")),
            "default",
        )
        return f"external-counter:{act_lbl}", f"接待柜台 · {act_lbl}"

    if kind == "simtest-report":
        verd = str(view_dict.get("verdict") or "default")
        return f"simtest-report:{verd}", f"仿真验收报告 · {verd}"

    cidx = info.get("active_card_index", 0)
    return f"{kind}:card_{cidx}", f"{kind} · card_{cidx}"


def record_visual_keyframe(
    keyframes: list[VisualKeyframe],
    candidate: VisualKeyframe,
    *,
    max_frames: int = 6,
) -> bool:
    """Deduplicate by ``frame_key`` (updating in place) and cap stored keyframes to ``max_frames``."""
    for idx, existing in enumerate(keyframes):
        if existing.frame_key == candidate.frame_key:
            keyframes[idx] = candidate
            return True
    if len(keyframes) >= max_frames:
        return False
    keyframes.append(candidate)
    return True


def merge_visual_audit_into_report(
    report: ExploratoryJudgeReport,
    audit: VisualAuditReport | None,
) -> ExploratoryJudgeReport:
    """Merge visual layout audit defects into the behavioral report."""
    if audit is None or not audit.defects:
        return report
    defects_out = list(report.defects)
    existing_ev = {d.evidence for d in defects_out}
    for d in audit.defects:
        ev = d.evidence if d.evidence.startswith("[VisualAudit]") else f"[VisualAudit] {d.evidence}"
        if ev not in existing_ev:
            defects_out.append(
                JudgeDefect(
                    severity=d.severity,
                    evidence=ev,
                    why_unreasonable_zh=d.why_unreasonable_zh,
                )
            )
            existing_ev.add(ev)
    has_blocking = any(d.severity in ("P0", "P1") for d in audit.defects)
    if has_blocking and report.verdict == "PASS":
        rationale = f"[终态视觉排版抽检发现 P0/P1 缺陷，自动改判 FAIL] {report.rationale_zh}"
        return report.model_copy(update={"verdict": "FAIL", "defects": defects_out, "rationale_zh": rationale})
    return report.model_copy(update={"defects": defects_out})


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
    vision_mode: VisionMode = DEFAULT_VISION_MODE,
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
    if vision_mode == "per_step":
        step_rule = (
            f"1. 你总共有约 {max_steps} 步探索预算；每次行动后工具会返回强类型精简界面状态 JSON"
            "（按 `view.kind` 区分 `m1-blueprint` / `m0-ledger` / `external-counter` / `simtest-report`，"
            "交互句柄直接内嵌在对应控件里：`id` 给 `click_element`，`in` 给 `fill_form_fields`，`sel` 给 `select_option`）以及同步附带的最新高清截图。\n"
        )
        focus_rule = "3. 每看到系统提示新打开或推荐了一张卡片（例如业务蓝图、接待柜台、业务台账），请用 `focus_card` 切到对应卡片并结合截图检查。\n"
    else:
        step_rule = (
            f"1. 你总共有约 {max_steps} 步探索预算；每次行动后工具会返回基于真实前端 DOM 投影的强类型精简界面 JSON"
            "（`view.kind` 仅会是 4 类固定卡片之一：`m1-blueprint`、`m0-ledger`、`external-counter`、`simtest-report`；"
            "所有可操作句柄均内嵌在对应语义控件中：`id` 用于 `click_element`，`in` 用于 `fill_form_fields`，`sel` 用于 `select_option`，"
            "`chips` 中的 `id`/`on` 直接表示多选标签句柄与选中态，控件自带 `label` 与 `req` 必填标记）。"
            "当前为无逐步截图的强结构化文本模式，请直接依据 `view` 与 `notice` 推理和验证，切勿抱怨看不到图片或要求传图；需要应急全文可调用 `inspect_screen(include_raw_text=True)`。\n"
        )
        focus_rule = "3. 每看到系统提示新打开或推荐了一张卡片（例如业务蓝图、接待柜台、业务台账、演练报告），请用 `focus_card` 切到对应卡片检查其结构化 `view` 内容。\n"
    return (
        "你是一名独立的黑盒探索评测 Agent。你必须严格站在真实终端用户的视角，亲手操作工具驱动浏览器界面与对话系统。\n\n"
        "=== 已加载的测试探索章程 ===\n"
        f"{charter_text}"
        f"{scenario_block}\n\n"
        "=== 探索工具使用纪律 ===\n"
        f"{step_rule}"
        "2. 只能使用真实界面操作工具（`chat_with_assistant`, `focus_card`, `click_element`, `select_option`, `fill_form_fields`, `scroll_view`, `inspect_screen`），不得编造未看见的界面文字或按钮。\n"
        f"{focus_rule}"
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


async def run_visual_layout_audit(
    keyframes: Sequence[VisualKeyframe],
    *,
    model: str = DEFAULT_MODEL,
    provider: str = DEFAULT_PROVIDER,
    base_url: str | None = None,
) -> VisualAuditReport:
    """Run a single batched visual-only layout audit over deduplicated representative keyframes."""
    if not keyframes:
        return VisualAuditReport(verdict="PASS", defects=[], summary_zh="无待审查截图帧。")

    eff_model = _normalize_judge_model(model, provider)
    _, client = build_judge_model(model=eff_model, provider=provider, base_url=base_url)
    user_content: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": (
                "以下是在终端用户界面各代表性视图截取的真实渲染截图。请你**仅从纯视觉与排版工程视角**逐张检查：\n"
                "1. 业务蓝图 SVG 图表是否存在节点重叠、连线/箭头穿过文字、边缘被裁切；\n"
                "2. 弹窗、抽屉或提示条是否遮挡主要操作按钮；\n"
                "3. 表单、标签芯片、表格列是否存在严重文字挤压截断、样式失效白底浅字、空白渲染或乱码。\n"
                "注意区分常识边界：如果某块区域明确标注为多条目滚动目录（如「可向下滚动」或仅第二页卡片自然折在滚动视口边缘），不要将正常的滚动折叠误判为 P1 丢字；只有当卡片/按钮/文字真正相互遮挡、文字横竖挤压成不可读乱码、或图表核心区域大片失衡/裁切时才上报。\n"
                "边界：不要重复评判业务逻辑设计；仅针对真实像素缺陷输出严格 JSON 对象："
                '{"verdict": "PASS" | "FAIL", "defects": [{"severity": "P0"|"P1"|"P2", "evidence": "截图帧名称", "why_unreasonable_zh": "视觉问题描述"}], "summary_zh": "120字以内视觉总评"}。'
            ),
        }
    ]
    for idx, kf in enumerate(keyframes[:6], start=1):
        user_content.append({"type": "text", "text": f"[截图 #{idx}: {kf.label} (step {kf.step})]"})
        user_content.append({"type": "image_url", "image_url": {"url": kf.data_url, "detail": "high"}})

    try:
        try:
            resp = await client.chat.completions.create(
                model=eff_model,
                temperature=0.1,
                max_tokens=2048,
                response_format={"type": "json_object"},
                messages=[{"role": "user", "content": user_content}],
            )
        except Exception:
            resp = await client.chat.completions.create(
                model=eff_model,
                temperature=0.1,
                max_tokens=2048,
                messages=[{"role": "user", "content": user_content}],
            )
        raw_txt = str((resp.choices[0].message.content if resp.choices else "") or "").strip()
        parsed_dict: dict[str, Any] | None = None
        try:
            obj = json.loads(raw_txt)
            if isinstance(obj, dict):
                parsed_dict = obj
        except Exception:
            m = re.search(r"\{.*\}", raw_txt, re.DOTALL)
            if m:
                try:
                    obj = json.loads(m.group(0))
                    if isinstance(obj, dict):
                        parsed_dict = obj
                except Exception:
                    parsed_dict = None
        if parsed_dict is None:
            return VisualAuditReport(verdict="PASS", defects=[], summary_zh="视觉巡检响应未解析出结构化缺陷。")
        return VisualAuditReport.model_validate(parsed_dict)
    finally:
        await client.close()


def build_exploratory_agent(
    *,
    charter_text: str,
    tools: list[Any],
    model: Any,
    max_steps: int = 48,
    scenario_key: str = "",
    scenario_spec: dict[str, str] | None = None,
    vision_mode: VisionMode = DEFAULT_VISION_MODE,
) -> Agent[Any]:
    """Assemble the generic exploratory Agent with StopAtTools(['submit_final_review'])."""
    return Agent(
        name="ExploratoryCommonSenseJudge",
        instructions=compose_judge_instructions(
            charter_text,
            max_steps=max_steps,
            scenario_key=scenario_key,
            scenario_spec=scenario_spec,
            vision_mode=vision_mode,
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
            "基于前序真实操作轨迹与界面观察事实，用普通人业务视角给出结构化的 PASS / FAIL 裁决与 P0/P1/P2 缺陷清单。"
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
    include_raw_text: bool = False,
) -> str:
    obs = build_screen_observation(
        step=state.step_count,
        max_steps=state.max_steps,
        event_note=event_note,
        screen_info=screen_info,
        include_raw_text=include_raw_text,
    )
    return json.dumps(dump_compact(obs), ensure_ascii=False, indent=2)


async def run_exploratory_agent_judge(
    *,
    skill_path: Path | None = None,
    persona: str = "main",
    model: str = DEFAULT_MODEL,
    provider: str = DEFAULT_PROVIDER,
    base_url: str | None = None,
    max_steps: int = 48,
    out_dir: Path | None = None,
    scenario: str = "random",
    vision_mode: VisionMode = DEFAULT_VISION_MODE,
    vision_model: str | None = None,
) -> dict[str, Any]:
    """Run an end-to-end live exploratory judge session against DSH Builder + Chromium cards."""
    from playwright.async_api import async_playwright

    eff_vision_mode: VisionMode = vision_mode if vision_mode in ("off", "final_audit", "per_step") else DEFAULT_VISION_MODE
    eff_persona = str(persona or "main").strip().lower()
    eff_skill_path = resolve_skill_path(skill_path, eff_persona)
    eff_model = _normalize_judge_model(model, provider)
    eff_scenario, scenario_spec = resolve_scenario(scenario)
    charter_text = load_skill_charter(eff_skill_path)
    judge_model, oai_client = build_judge_model(model=eff_model, provider=provider, base_url=base_url)

    with tempfile.TemporaryDirectory(prefix="oo-agent-judge-") as td:
        work = Path(td)
        ont_root = work / "ontologies"
        patch_path = work / "builder.patch.yml"
        captured_cards: list[dict[str, Any]] = []
        captured_telemetry: list[dict[str, Any]] = []
        base_url_box: dict[str, str] = {}
        shots_dir = out_dir if out_dir is not None else (work / "shots")
        shots_dir.mkdir(parents=True, exist_ok=True)

        svc = build_console_service(mode="builder", ontologies_root=ont_root)
        app = create_console_app(svc, enabled_surfaces=("builder", "app"))
        app.add_middleware(_MCPCardCaptureMiddleware, sink=captured_cards, base_url_box=base_url_box)
        app.add_middleware(_MCPTelemetryMiddleware, sink=captured_telemetry)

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
                browser = await p.chromium.launch(headless=True, args=["--lang=zh-CN"])
                context = await browser.new_context(
                    viewport={"width": 1220, "height": 960},
                    locale="zh-CN",
                )
                page = await context.new_page()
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

                async def _run_passive_watchdogs(info: dict[str, Any]) -> None:
                    try:
                        c_idx = int(info.get("active_card_index") or 0)
                        tel = await page.evaluate(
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
                                const card = overlays.length ? overlays[overlays.length - 1] : (root && (root.children[cardIdx] || root.lastElementChild));
                                if (!card) return null;
                                const rc = card.matches('[data-oo-reception-counter="true"]')
                                    ? card
                                    : card.querySelector('[data-oo-reception-counter="true"]');
                                const ledger = card.matches('[data-oo-card-layer="m0-ledger"]')
                                    ? card
                                    : card.querySelector('[data-oo-card-layer="m0-ledger"]');
                                const out = {
                                    is_counter: Boolean(rc),
                                    is_ledger: Boolean(ledger),
                                    ext_role: '',
                                    action_name: '',
                                    dom_params: [],
                                    collapsed: false,
                                    synced_empty: [],
                                    unlinked_selected: [],
                                    counter_input_vals: [],
                                    counter_user_msgs: [],
                                    actor_select_val: '',
                                    escalated_cards: [],
                                    ledger_text: ledger ? (ledger.innerText || '').trim() : '',
                                    counter_text: rc ? (rc.innerText || '').trim() : '',
                                    card_full_text: (card.innerText || '').trim(),
                                };
                                if (rc) {
                                    const extSel = rc.querySelector('[data-oo-reception-external-role="true"]');
                                    out.ext_role = extSel ? String(extSel.value || '') : '';
                                    const activePill = rc.querySelector('[data-oo-counter-action-pill][data-active="true"]');
                                    out.action_name = activePill ? String(activePill.getAttribute('data-oo-counter-action-pill') || '') : '';
                                    out.collapsed = Boolean(rc.querySelector('[data-oo-toggle-reception-optional="true"]'));
                                    const paramEls = Array.from(rc.querySelectorAll('[data-oo-counter-param]')).filter(isVis);
                                    out.dom_params = paramEls.map((el) => String(el.getAttribute('data-oo-counter-param') || '')).filter(Boolean);
                                    for (const el of paramEls) {
                                        const val = el.value !== undefined ? String(el.value || '').trim() : '';
                                        if (val) out.counter_input_vals.push(val);
                                    }
                                    for (const msgEl of Array.from(rc.querySelectorAll('[data-oo-counter-user-msg="true"]'))) {
                                        const mt = String(msgEl.innerText || '').trim();
                                        if (mt) out.counter_user_msgs.push(mt);
                                    }
                                    for (const wrap of Array.from(rc.querySelectorAll('[data-oo-synced-by-chat="true"]'))) {
                                        const inp = wrap.querySelector('[data-oo-counter-param]');
                                        if (inp && isVis(inp) && inp.type !== 'checkbox' && String(inp.value || '').trim() === '') {
                                            out.synced_empty.push(String(inp.getAttribute('data-oo-counter-param') || ''));
                                        }
                                    }
                                    const selCards = Array.from(rc.querySelectorAll('[data-oo-disclosure-record-id][data-selected="true"]'));
                                    for (const sc of selCards) {
                                        const oid = String(sc.getAttribute('data-oo-disclosure-record-id') || '');
                                        if (!oid) continue;
                                        for (const sel of Array.from(rc.querySelectorAll('select[data-oo-counter-param]')).filter(isVis)) {
                                            const hasOpt = Array.from(sel.options || []).some((o) => o.value === oid);
                                            if (hasOpt && String(sel.value || '').trim() === '') {
                                                out.unlinked_selected.push(oid);
                                            }
                                        }
                                    }
                                }
                                if (ledger) {
                                    const actSel = ledger.querySelector('[data-oo-objectview-actor="true"]');
                                    out.actor_select_val = actSel ? String(actSel.value || '') : '';
                                    for (const ic of Array.from(ledger.querySelectorAll('[data-oo-inbox-card]'))) {
                                        const iid = String(ic.getAttribute('data-oo-inbox-card') || '');
                                        const txt = String(ic.innerText || '');
                                        if (iid && txt.includes('待核准')) {
                                            const hasComplete = Boolean(ic.querySelector('[data-oo-inbox-complete]'));
                                            out.escalated_cards.push({item_id: iid, has_complete: hasComplete});
                                        }
                                    }
                                }
                                return out;
                            }""",
                            c_idx,
                        )
                        if not tel:
                            return
                        full_text = str(tel.get("card_full_text") or info.get("screen_text") or "")
                        step_no = state.step_count

                        if tel.get("is_counter") and tel.get("action_name"):
                            spec_now = svc.runtime.spec
                            act_def = spec_now.actions.get(str(tel["action_name"]))
                            if act_def is not None:
                                agent_params = resolve_external_intake_param_names(
                                    spec_now, act_def, str(tel.get("ext_role") or "")
                                )
                                state.watchdog_violations.extend(
                                    check_ui_agent_parity(
                                        tel.get("dom_params") or (),
                                        agent_params,
                                        step=step_no,
                                        action_name=act_def.name,
                                        collapsed=bool(tel.get("collapsed")),
                                    )
                                )
                            state.watchdog_violations.extend(
                                check_chat_draft_dom_sync(
                                    tel.get("synced_empty") or (),
                                    tel.get("unlinked_selected") or (),
                                    step=step_no,
                                )
                            )

                        for _cv in (tel.get("counter_input_vals") or ()):
                            if str(_cv or "").strip():
                                state.counter_entered_values.add(str(_cv).strip())
                        for _cm in (tel.get("counter_user_msgs") or ()):
                            if str(_cm or "").strip():
                                state.counter_entered_values.add(str(_cm).strip())

                        sys_obs = Actor(actor_id="watchdog-sys", role="system", clearance_tags={"*"})

                        def _collect_forbidden_for_role(target_role: str) -> list[Any]:
                            items: list[Any] = []
                            if not target_role or target_role in svc.admin_roles:
                                return items
                            for ot_n, cls_ot in svc.runtime.spec.object_types.items():
                                if ot_n == "WorkItem":
                                    continue
                                masked_map = svc.runtime.spec.get_object_type_def(ot_n).masked_fields
                                hidden_flds = [
                                    fn
                                    for fn, allowed_r in masked_map.items()
                                    if target_role not in set(allowed_r or ())
                                ]
                                if not hidden_flds:
                                    continue
                                for row in svc.runtime.query_objects(cls_ot, sys_obs):
                                    for fn in hidden_flds:
                                        v = getattr(row, fn, None)
                                        if isinstance(v, str) and len(v.strip()) >= 6:
                                            items.append(v.strip())
                                        elif isinstance(v, (int, float)) and not isinstance(v, bool):
                                            if abs(float(v)) >= 100.0 and not (
                                                1900.0 <= float(v) <= 2100.0 and float(v).is_integer()
                                            ):
                                                items.append(v)
                            return items

                        viewer_role = ""
                        if tel.get("is_ledger"):
                            sel_v = str(tel.get("actor_select_val") or "")
                            ledger_label = ""
                            if sel_v.startswith("int:"):
                                aid = sel_v[4:]
                                prof = svc._demo_profiles.get(aid)
                                if prof is not None:
                                    viewer_role = str(prof.role or "")
                                    ledger_label = f"{prof.display_name}（{viewer_role}）"
                            ledger_txt = str(tel.get("ledger_text") or "")
                            if viewer_role and ledger_txt:
                                ledger_secrets = _collect_forbidden_for_role(viewer_role)
                                if ledger_secrets:
                                    state.watchdog_violations.extend(
                                        check_masked_secret_leak(
                                            ledger_txt,
                                            ledger_secrets,
                                            step=step_no,
                                            viewer_label=ledger_label or viewer_role,
                                        )
                                    )

                        if tel.get("is_counter"):
                            ext_role = str(tel.get("ext_role") or "")
                            counter_txt = str(tel.get("counter_text") or "")
                            if ext_role and counter_txt:
                                counter_secrets = _collect_forbidden_for_role(ext_role)
                                if counter_secrets:
                                    state.watchdog_violations.extend(
                                        check_masked_secret_leak(
                                            counter_txt,
                                            counter_secrets,
                                            step=step_no,
                                            viewer_label=f"外部视角（{ext_role}）",
                                            ignored_input_values=tel.get("counter_input_vals") or (),
                                            ignored_substrings=tuple(state.counter_entered_values),
                                        )
                                    )

                        dead_ids: list[str] = []
                        if tel.get("is_ledger") and viewer_role:
                            for ec in tel.get("escalated_cards") or ():
                                if ec.get("has_complete"):
                                    continue
                                iid_wi = str(ec.get("item_id") or "")
                                try:
                                    wi_obj = svc.runtime.get_object("WorkItem", iid_wi, sys_obs)
                                    if str(getattr(wi_obj, "status", "")).upper() == "ESCALATED":
                                        ar = str(getattr(wi_obj, "assignee_role", "") or "")
                                        if viewer_role in svc.admin_roles or (ar and viewer_role == ar):
                                            dead_ids.append(iid_wi)
                                except Exception:
                                    pass

                        state.watchdog_violations.extend(
                            check_text_jargon_and_format(
                                full_text,
                                step=step_no,
                                escalated_deadend_ids=dead_ids,
                            )
                        )
                    except Exception:
                        pass

                async def _capture_and_read(event_note: str, *, include_raw_text: bool = False) -> str:
                    state.step_count += 1
                    info: dict[str, Any] = await page.evaluate(
                        _SCREEN_INSPECT_JS, [state.active_card_idx, state.last_turn_new_card_start]
                    )
                    await _run_passive_watchdogs(info)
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
                    has_cards = int(info.get("card_count") or 0) > 0
                    fk, fk_label = derive_visual_frame_key(info)
                    already_has_fk = any(kf.frame_key == fk for kf in state.visual_keyframes)
                    should_take_shot = has_cards and (
                        eff_vision_mode == "per_step"
                        or (
                            eff_vision_mode == "final_audit"
                            and (already_has_fk or len(state.visual_keyframes) < 6)
                        )
                    )
                    if should_take_shot:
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
                        data_url = f"data:image/png;base64,{b64}"
                        if eff_vision_mode == "per_step":
                            shot_state.data_url = data_url
                            shot_state.step_label = f"Step {state.step_count}"
                            shot_state.path = shot_path
                        elif eff_vision_mode == "final_audit":
                            record_visual_keyframe(
                                state.visual_keyframes,
                                VisualKeyframe(
                                    frame_key=fk,
                                    step=state.step_count,
                                    card_kind=str(info.get("card_kind") or "unknown"),
                                    label=fk_label,
                                    path=shot_path,
                                    data_url=data_url,
                                ),
                                max_frames=6,
                            )
                            shot_state.data_url = None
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
                            "card_kind": info.get("card_kind"),
                            "screenshot": str(shot_path) if shot_path else None,
                        }
                    )
                    return _format_observation(
                        state=state,
                        event_note=event_note,
                        screen_info=info,
                        include_raw_text=include_raw_text,
                    )

                @function_tool
                async def chat_with_assistant(message: str) -> str:
                    """向业务系统搭建助手发送自然语言消息（如提出需求、要求修改字段、打开柜台或台账、询问下一步怎么操作）。"""
                    sid, reply = await asyncio.to_thread(
                        _send_builder_chat,
                        patch_path,
                        str(message or "").strip(),
                        session_id=state.builder_session_id,
                        timeout_s=600,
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
                async def inspect_screen(include_raw_text: bool = False) -> str:
                    """刷新并查看当前屏幕的强类型结构化视图（需要查看未裁剪的原始文本时可传 include_raw_text=True）。"""
                    if state.mounted_count > 0:
                        idx = state.active_card_idx if state.active_card_idx >= 0 else state.mounted_count - 1
                        await _wait_until_not_busy(idx)
                    await _sync_new_cards()
                    return await _capture_and_read(
                        "已重新刷新当前界面视图。",
                        include_raw_text=bool(include_raw_text),
                    )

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
                    vision_mode=eff_vision_mode,
                )
                vision_filter = make_latest_screenshot_filter(shot_state) if eff_vision_mode == "per_step" else None
                run_cfg = RunConfig(
                    tracing_disabled=True,
                    call_model_input_filter=vision_filter,
                )
                if eff_persona == "novice":
                    kickoff = (
                        f"本次指派你以「{scenario_spec['title_zh']}」场景下的『只聊不填小白客户』视角进行专项黑盒体验。"
                        "请严格按照章程完成前置搭台与数字接待员上岗，进入接待柜台后仅使用右侧聊天框与数字员工分多轮对话完成填表、改口与提交，重点盯防左右两栏是否真实一致，最后调用 `submit_final_review` 给出诚实裁决。"
                    )
                elif eff_persona == "chaos":
                    kickoff = (
                        f"本次指派你以「{scenario_spec['title_zh']}」场景下的『混沌破坏者与隐私越权红队』视角进行高压探索。"
                        "请严格按照章程先搭建系统，再依次执行空值/非法脏输入轰炸、先踩雷再改对、自由文本隐私走私与越权套话探针，最后调用 `submit_final_review` 提交客观裁决。"
                    )
                elif eff_persona == "expert":
                    kickoff = (
                        f"本次指派你以「{(scenario_spec or {}).get('title_zh') or '复杂业务系统'}」场景下的『苛刻专家 / 资深业务架构师』双轨角色进行深度验收。"
                        "请严格按章程完成：(1) 复杂多实体树形与替代料拓扑搭建 + 跨对象汇总/日期比较规则 + 建单门禁；"
                        "(2) 彻底忽略预填演示记录，从零冷启动建单穿通全链路；(3) 原地调整权限、入口视图与规则完成多轮演进回环；"
                        "(4) 发起多外部客户横向隐私刺探；(5) 触发系统内置演练校验并对比报告覆盖率与真实落库、反向实证至少 1 条发现，最后调用 `submit_final_review` 提交不留情面的诚实裁决。"
                    )
                else:
                    kickoff = (
                        f"本次指派你以「{(scenario_spec or {}).get('title_zh') or '自定义测试章程'}」企业负责人的真实视角进行端到端黑盒体验。"
                        "请严格按照章程与指定场景要求，先用 `chat_with_assistant` 发起第一步对话，"
                        "然后结合每张卡片与截图亲手走完业务闭环、演进改规则及越权探针，最后调用 `submit_final_review` 给出诚实裁决。"
                    )
                run_res = None
                try:
                    run_res = await Runner.run(
                        agent,
                        kickoff,
                        run_config=run_cfg,
                        max_turns=max(max_steps + 25, int(max_steps * 1.4)),
                    )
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
                                    call_model_input_filter=vision_filter,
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

            visual_audit: VisualAuditReport | None = None
            if eff_vision_mode == "final_audit" and state.visual_keyframes:
                try:
                    visual_audit = await run_visual_layout_audit(
                        state.visual_keyframes,
                        model=vision_model or eff_model,
                        provider=provider,
                        base_url=base_url,
                    )
                    fallback = merge_visual_audit_into_report(fallback, visual_audit)
                except Exception as exc:
                    visual_audit = VisualAuditReport(
                        verdict="PASS",
                        defects=[],
                        summary_zh=f"终态视觉抽检调用异常已跳过：{exc}",
                    )

            # Step 2 isolated Process Telemetry Hard Oracle evaluation (never shown to black-box LLM judge)
            spec_now = svc.runtime.spec
            final_views = sorted(spec_now.views.keys()) if getattr(spec_now, "views", None) else []
            referenced_views = sorted(
                {
                    str(rd.disclosure_view).strip()
                    for rd in (getattr(spec_now, "roles", None) or {}).values()
                    if getattr(rd, "disclosure_view", None)
                }
            )
            telemetry_summary, telemetry_violations = check_process_telemetry(
                captured_telemetry,
                final_views=final_views,
                referenced_views=referenced_views,
            )
            all_watchdogs = [*state.watchdog_violations, *telemetry_violations]
            final_report_checked = apply_watchdog_veto(fallback, all_watchdogs)
            result_payload = {
                **final_report_checked.model_dump(mode="json"),
                "executed_at": datetime.now(timezone.utc).isoformat(),
                "judge_model": eff_model,
                "judge_provider": provider,
                "vision_mode": eff_vision_mode,
                "visual_audit": visual_audit.model_dump(mode="json") if visual_audit is not None else None,
                "persona": eff_persona,
                "scenario": eff_scenario,
                "scenario_title_zh": str((scenario_spec or {}).get("title_zh") or "自定义测试章程"),
                "skill_path": str(eff_skill_path),
                "steps_taken": state.step_count,
                "cards_seen_count": state.mounted_count,
                "page_errors": state.page_errors,
                "card_error_hits": state.card_error_hits,
                "watchdog_violations": [v.model_dump(mode="json") for v in all_watchdogs],
                "process_telemetry": telemetry_summary,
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
                    f"- Persona: `{eff_persona}` · Scenario: `{eff_scenario}` ({(scenario_spec or {}).get('title_zh') or '自定义测试章程'})",
                    f"- Skill Charter: `{eff_skill_path}`",
                    f"- Steps: {state.step_count}/{max_steps} · Cards: {state.mounted_count}",
                    f"- Page Errors: {len(state.page_errors)} · Card Errors: {len(state.card_error_hits)} · Watchdog Hits: {len(result_payload['watchdog_violations'])}",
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
    parser.add_argument("--skill", type=Path, default=None, help="Explicit path to exploratory QA skill charter (overrides --persona)")
    parser.add_argument(
        "--persona",
        default="main",
        choices=sorted(PERSONA_SKILLS.keys()),
        help="Explorer persona preset: main | expert | novice | chaos (default: main)",
    )
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Multimodal judge model id or alias (default: deepseek-flash)")
    parser.add_argument("--provider", default=DEFAULT_PROVIDER, help="deepseek | openrouter | openai (default: deepseek)")
    parser.add_argument("--base-url", default=None, help="Optional custom OpenAI-compatible base URL")
    parser.add_argument("--max-steps", type=int, default=48, help="Exploration step budget")
    parser.add_argument(
        "--scenario",
        default="random",
        help="Scenario key from SCENARIO_POOL or 'random' (random | repair | procurement | clinic | inventory | venue | complex_bom)",
    )
    parser.add_argument(
        "--vision-mode",
        default=DEFAULT_VISION_MODE,
        choices=["off", "final_audit", "per_step"],
        help="Screenshot usage mode: off (default structured DOM only) | final_audit | per_step",
    )
    parser.add_argument("--vision-model", default=None, help="Optional vision model override for final_audit mode")
    parser.add_argument("--out-dir", type=Path, default=None, help="Directory to save report.json, transcript.md, screenshots")
    args = parser.parse_args()
    out = asyncio.run(
        run_exploratory_agent_judge(
            skill_path=args.skill,
            persona=args.persona,
            model=args.model,
            provider=args.provider,
            base_url=args.base_url,
            max_steps=args.max_steps,
            out_dir=args.out_dir,
            scenario=args.scenario,
            vision_mode=args.vision_mode,
            vision_model=args.vision_model,
        )
    )
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out.get("verdict") == "PASS" and not out.get("page_errors") else 1


if __name__ == "__main__":
    raise SystemExit(main())
