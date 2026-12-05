"""Pure M2 domain-agnostic HTTP/JSON console server over ``OntologyRuntime``.

Provides the L1 control-plane transport surface without binding to any concrete
domain schema or external vendor protocol:
- Actor authentication via SHA-256 Bearer tokens (``OrgDirectory`` or token registry)
  or optional controlled demo persona switching (``demo_actor_switch=True``).
- Read-only TBox, behavior, invariant, and RLS-filtered object + lineage inspection.
- Counterfactual parallel sandboxes backed by ``runtime.fork()`` with live
  primary-vs-sandbox comparison and policy-governed promotion.
- Runtime action simulation and submission governed by ``AutonomyRampController``
  (``SHADOW`` / ``COPILOT_ESCALATE`` / ``AUTO_UNDER_CEILING``).
- Controlled admin diagnostics and autonomy policy tuning (role-gated).
- RLS-scoped natural-language assistant queries and static SPA hosting.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http import HTTPStatus
import json
import mimetypes
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from typing import Any, Callable, Iterable, Iterator, Mapping, Sequence
import urllib.error
import urllib.request
import uuid

from fastapi import Body, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
import uvicorn

from .aspects import SecurityAndAuthorityAspect
from .autonomy import ActionAutonomyRule, AutonomyMode, AutonomyPolicy, AutonomyRampController
from .builder_workspace import BUILDER_LIVE_EDIT_DISABLED, BuilderWorkspace
from .console_surfaces import (
    VALID_SURFACES,
    GradientLedger,
    SurfaceId,
    create_surface_guard_middleware,
    create_surfaces_router,
    is_customer_app_request,
    normalize_enabled_surfaces,
    resolve_default_surface,
    translate_customer_error,
)
from .actor_adapters import ActorAdapterRegistry
from .drivers import DeviceDriverRegistry
from .inbox import (
    allowed_work_item_inbox_ops,
    assert_external_actor_boundary,
    cascade_settle_escalated_parent,
    infer_work_item_descriptor,
)
from .model_views import describe_behavior, describe_tbox
from .org_authority import ORG_MEMBER_INACTIVE, ORG_MEMBER_NOT_FOUND, OrgAuthorityError, OrgDirectory
from .role_agent import RoleAgentRegistry
from .runtime import OntologyRuntime, SimulationResult
from .sandbox import ObjectDiff
from .simulation_test import create_simulation_test_router
from .spec import (
    ActionNotFoundError,
    Actor,
    FunctionNotFoundError,
    InvariantError,
    ObjectNotFoundError,
    OpenOntologyError,
    PermissionDeniedError,
    UnknownObjectTypeError,
)

def resolve_agy_cli_binary() -> str:
    override = (os.environ.get("OPEN_ONTOLOGY_AGY_BIN") or "").strip()
    if override:
        return override
    return shutil.which("agy") or ""


def check_agy_cli_auth(agy_bin: str | None = None, timeout_s: float = 25.0) -> tuple[bool, str]:
    """Verify whether Antigravity CLI (`agy`) is signed in to a Google/Gemini subscription."""
    exe = agy_bin or resolve_agy_cli_binary()
    if not exe:
        return (False, "未找到 `agy` CLI（Google Antigravity CLI），无法通过 Gemini 订阅调用 Claude Opus 5.5。")
    last_msg = ""
    for attempt in range(5):
        if attempt > 0:
            time.sleep(1.5 * attempt)
        try:
            proc = subprocess.run(
                [exe, "models"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
        except Exception as exc:
            last_msg = f"调用 `agy models` 失败：{exc}"
            continue
        combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        low = combined.lower()
        if proc.returncode == 0 and ("gemini-4-neon" in low or "claude-opus-5-5" in low):
            return (True, combined)
        if "please sign in" in low or "not signed in" in low:
            last_msg = "Antigravity CLI (`agy`) 尚未登录 Google/Gemini 订阅账号。请先在终端运行 `agy` 完成登录，再执行 Gemini 4 Neon 主观裁判。"
            continue
        last_msg = f"`agy models` 返回异常（exit={proc.returncode}）：{combined[:240]}"
    return (False, last_msg)


def _run_agy_cli_print(
    model_label: str,
    prompt: str,
    *,
    agy_bin: str | None = None,
    conversation_id: str | None = None,
    image_path: str | os.PathLike[str] | None = None,
    work_dir: str | os.PathLike[str] | None = None,
    timeout_s: float = 120.0,
) -> tuple[str, str | None, str | None]:
    """Transport adapter invoking `agy --print --output-format json` in an isolated workspace."""
    exe = agy_bin or resolve_agy_cli_binary()
    if not exe:
        return ("", conversation_id, "未找到 `agy` CLI。")

    has_image = bool(image_path and os.path.isfile(os.fspath(image_path)))
    img_filename = os.path.basename(os.fspath(image_path)) if has_image else ""

    cmd = [
        exe,
        "--output-format",
        "json",
        "--disable-slash-commands",
        "--model",
        str(model_label or "gemini-4-neon-high"),
        "--print-timeout",
        f"{max(30, int(timeout_s))}s",
    ]
    if has_image:
        cmd.append("--dangerously-skip-permissions")
    if conversation_id:
        cmd.extend(["--conversation", conversation_id])
    cmd.append(f"--print={prompt}")

    last_err: str | None = None
    for attempt in range(5):
        if attempt > 0:
            time.sleep(1.5 * attempt)
        try:
            tmp_ctx = (
                None
                if work_dir is not None
                else tempfile.TemporaryDirectory(prefix="oo-agy-judge-")
            )
            run_cwd = os.fspath(work_dir) if work_dir is not None else tmp_ctx.name
            try:
                os.makedirs(run_cwd, exist_ok=True)
                if has_image and image_path is not None:
                    dst_img = os.path.join(run_cwd, img_filename)
                    if os.path.abspath(os.fspath(image_path)) != os.path.abspath(dst_img):
                        shutil.copy2(os.fspath(image_path), dst_img)
                proc = subprocess.run(
                    cmd,
                    cwd=run_cwd,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=timeout_s + 15.0,
                )
            finally:
                if tmp_ctx is not None:
                    tmp_ctx.cleanup()
        except Exception as exc:
            last_err = f"`agy --print` 调用异常：{exc}"
            continue

        stdout = (proc.stdout or "").strip()
        stderr = (proc.stderr or "").strip()
        combined_low = (stdout + "\n" + stderr).lower()
        if "please sign in" in combined_low or "not signed in" in combined_low:
            return (
                "",
                conversation_id,
                "Antigravity CLI (`agy`) 尚未登录 Google/Gemini 订阅账号。请先在终端运行 `agy` 完成登录，再使用 Claude Opus 5.5 主观裁判。",
            )

        new_conv_id = conversation_id
        raw_text = stdout
        if stdout:
            try:
                env_obj = json.loads(stdout)
                if isinstance(env_obj, Mapping):
                    if isinstance(env_obj.get("conversation_id"), str) and env_obj["conversation_id"].strip():
                        new_conv_id = env_obj["conversation_id"].strip()
                    so = env_obj.get("structured_output")
                    if isinstance(so, Mapping):
                        return (json.dumps(dict(so), ensure_ascii=False), new_conv_id, None)
                    if isinstance(env_obj.get("response"), str):
                        raw_text = env_obj["response"]
                    elif isinstance(env_obj.get("result"), str):
                        raw_text = env_obj["result"]
                    elif isinstance(env_obj.get("text"), str):
                        raw_text = env_obj["text"]
            except Exception:
                pass

        if proc.returncode == 0 and raw_text:
            return (raw_text, new_conv_id, None)
        detail = (stderr or stdout)[:300]
        last_err = f"`agy` 退出码={proc.returncode}：{detail}"
        if any(w in combined_low for w in ("eof", "connection reset", "timeout", "temporarily unavailable", "503", "429")):
            continue
        return (raw_text, new_conv_id, last_err)
    return ("", conversation_id, last_err)


__all__ = [
    "DemoActorProfile",
    "WorkQueueBinding",
    "ConsoleService",
    "ConsoleServerHandle",
    "create_console_app",
    "start_console_server",
]

_DEFAULT_ADMIN_ROLES: frozenset[str] = frozenset(
    {"admin", "steward", "finance_director", "hr_director"}
)

_MAX_SANDBOXES = 32

_STATUS_ZH: dict[str, str] = {
    "OPEN": "待处理",
    "CLAIMED": "已认领",
    "ESCALATED": "待人工核准",
    "IN_PROGRESS": "处理中",
    "COMPLETED": "已完成",
    "REJECTED": "已驳回",
    "SLA_BREACHED": "已超时",
    "CANCELLED": "已取消",
    "COMMITTED": "已执行",
    "REVERTED": "已撤回",
    "SHADOW_RECORDED": "影子演练",
    "SHADOW_WOULD_REJECT": "影子拦截",
    "ESCALATED_COMMITTED": "转人工签批",
    "ESCALATION_REQUIRED": "需人工复核",
    "AUTO_COMMITTED": "自动放行",
    "AUTO_REJECTED": "红线拦截",
    "COPILOT_REJECTED": "红线拦截",
    "VALID": "校验通过",
    "MOUNTED": "已连接",
    "CONNECTED": "已连接",
    "DEGRADED": "降级运行",
    "UNPLUGGED": "已断开",
    "draft": "草稿",
    "confirmed": "已确认",
    "released": "已下达",
    "in_progress": "进行中",
    "completed": "已完成",
    "cancelled": "已取消",
    "active": "启用中",
    "archived": "已归档",
    "verified": "已核验",
    "pending": "待处理",
    "recorded": "已记录",
    "agreed": "已生效",
    "passed": "合格",
    "HIGH": "高优",
    "MEDIUM": "中等",
    "LOW": "常规",
}

_ERROR_ZH: dict[str, str] = {
    "PERMISSION_DENIED": "当前角色没有权限执行该操作，已安全拦截。",
    "AUTH_TOKEN_MISSING": "缺少身份认证凭据，请重新登录或选择演示账号。",
    "AUTH_TOKEN_INVALID": "身份凭据无效或已过期。",
    "SOD_SELF_APPROVAL_FORBIDDEN": "触发职责分离红线：发起人不得审批自己提交的事项。",
    "UNBOUND_SOURCE_BRIDGE": "外部系统连接器未挂载或已断开，已阻止对真实系统的写入。",
    "DEVICE_STATE_MISMATCH": "外部系统回读状态与预期不一致，本事务已安全中止并保持零脏写。",
    "ILLEGAL_DOCUMENT_TRANSITION": "当前对象状态不允许直接跃迁到目标状态。",
    "WORK_CARD_ASSIGNEE_MISMATCH": "当前账号角色与该待办事项的指派审批角色不匹配。",
    "WORK_CARD_NOT_ACTIVE": "该待办事项已结束处理，不能重复操作。",
    "EMERGENCY_HALTED": "已触发急停熔断策略，当前自动执行写入已被安全暂停。",
    "REJECT_REASON_REQUIRED": "请填写明确的驳回原因，系统将沉淀该反馈用于改进业务规则。",
    "EXTERNAL_ROLE_DIRECT_MUTATION_FORBIDDEN": "外部角色禁止直接调用业务对象修改动作，仅允许通过 RoleInbox 收发协同事项。",
    "EXTERNAL_TARGET_ROLE_FORBIDDEN": "外部角色只能将消息投递给允许的对外前台窗口岗位，严禁越过窗口直投后台岗位。",
    "EXTERNAL_ROLE_AGENT_FORBIDDEN": "系统边界外部角色不支持招募为内部常驻岗位数字员工。",
}

_SENSITIVE_FIELDS: frozenset[str] = frozenset({"auth_token_hash", "password", "secret"})


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _load_base_display() -> dict[str, Any]:
    display_path = Path(__file__).with_name("ui_display.json")
    if not display_path.is_file():
        return {}
    try:
        raw = json.loads(display_path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _merge_display(base: Mapping[str, Any], extra: Mapping[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for bucket in (
        "ontologies",
        "categories",
        "objects",
        "object_properties",
        "fields",
        "field_overrides",
        "actions",
        "functions",
        "automations",
        "interfaces",
        "roles",
        "statuses",
        "values",
        "cardinalities",
        "kinds",
        "invariants",
        "errors",
    ):
        left = base.get(bucket) or {}
        right = extra.get(bucket) or {}
        if isinstance(left, Mapping) and isinstance(right, Mapping):
            merged[bucket] = {**dict(left), **dict(right)}
        elif isinstance(right, Mapping):
            merged[bucket] = dict(right)
        elif isinstance(left, Mapping):
            merged[bucket] = dict(left)
        else:
            merged[bucket] = {}
    merged["statuses"] = {**_STATUS_ZH, **merged.get("statuses", {})}
    for key, val in extra.items():
        if key not in merged:
            merged[key] = val
    return merged


def _walk_param_enums(node: Any, out: dict[str, list[Any]]) -> None:
    if not isinstance(node, Mapping):
        return
    op = node.get("op")
    if op == "and":
        for sub in node.get("args") or ():
            _walk_param_enums(sub, out)
        return
    if op == "in":
        left = node.get("left")
        right = node.get("right")
        if (
            isinstance(left, Mapping)
            and isinstance(left.get("ref"), str)
            and left["ref"].startswith("param.")
            and isinstance(right, Mapping)
            and isinstance(right.get("lit"), list)
            and len(right["lit"]) > 0
            and all(isinstance(v, (str, int, float, bool)) for v in right["lit"])
        ):
            pname = left["ref"][len("param.") :]
            if pname and "." not in pname:
                out.setdefault(pname, list(right["lit"]))


def _enrich_action_params_schema(
    act_def: Any,
    base_schema: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    if base_schema is not None:
        schema = copy.deepcopy(dict(base_schema))
    elif act_def is not None and getattr(act_def, "params", None) is not None:
        schema = act_def.params.model_json_schema()
    else:
        return {}
    props = schema.get("properties")
    if not isinstance(props, dict):
        return schema
    for pschema in props.values():
        if not isinstance(pschema, dict) or "enum" in pschema:
            continue
        branches = [
            b
            for b in (pschema.get("anyOf") or ())
            if isinstance(b, Mapping) and b.get("type") != "null"
        ]
        if len(branches) == 1:
            br = branches[0]
            if isinstance(br.get("enum"), list):
                pschema["enum"] = list(br["enum"])
            if br.get("format") in ("date", "date-time", "time") and not pschema.get("format"):
                pschema["format"] = br["format"]
            if br.get("property_kind") == "actor_ref" and not pschema.get("property_kind"):
                pschema["property_kind"] = "actor_ref"
                if br.get("actor_role") and not pschema.get("actor_role"):
                    pschema["actor_role"] = br["actor_role"]
    if act_def is not None and getattr(act_def, "implementation_kind", None) == "rule":
        param_enums: dict[str, list[Any]] = {}
        for rule in getattr(act_def, "submission_criteria", ()) or ():
            must_hold = (
                rule.get("must_hold")
                if isinstance(rule, Mapping)
                else getattr(rule, "must_hold", None)
            )
            _walk_param_enums(must_hold, param_enums)
        for pname, vals in param_enums.items():
            prop_schema = props.get(pname)
            if isinstance(prop_schema, dict) and "enum" not in prop_schema:
                prop_schema["enum"] = list(vals)
    return schema


def _format_validation_error_zh(
    exc: ValidationError | RequestValidationError,
    display: Mapping[str, Any] | None = None,
) -> str:
    fields_map = dict((display or {}).get("fields") or {})
    overrides_map = (display or {}).get("field_overrides") or {}
    parts: list[str] = []
    for err in exc.errors():
        loc_raw = [x for x in (err.get("loc") or ()) if str(x) not in ("body", "params")]
        str_parts = [x for x in loc_raw if isinstance(x, str)]
        fname = str_parts[-1] if str_parts else (str(loc_raw[-1]) if loc_raw else "")
        parent_name = str_parts[-2] if len(str_parts) >= 2 else ""
        child_label = str(
            (overrides_map.get(f"{parent_name}.{fname}") if parent_name else None)
            or (fields_map.get(f"{parent_name}.{fname}") if parent_name else None)
            or fields_map.get(fname)
            or fname
            or "输入参数"
        )
        parent_label = str(fields_map.get(parent_name) or "") if parent_name else ""
        if parent_label and parent_label != child_label:
            label = f"{parent_label} · {child_label}"
        else:
            label = child_label
        etype = str(err.get("type") or "")
        ctx = err.get("ctx") or {}
        if "missing" in etype:
            parts.append(f"「{label}」为必填项")
        elif etype == "greater_than_equal" and "ge" in ctx:
            parts.append(f"「{label}」不能小于 {ctx['ge']}")
        elif etype == "greater_than" and "gt" in ctx:
            parts.append(f"「{label}」必须大于 {ctx['gt']}")
        elif etype == "less_than_equal" and "le" in ctx:
            parts.append(f"「{label}」不能大于 {ctx['le']}")
        elif etype == "less_than" and "lt" in ctx:
            parts.append(f"「{label}」必须小于 {ctx['lt']}")
        elif etype == "string_too_short" and "min_length" in ctx:
            parts.append(f"「{label}」长度不能少于 {ctx['min_length']} 个字符")
        elif etype == "string_too_long" and "max_length" in ctx:
            parts.append(f"「{label}」长度不能超过 {ctx['max_length']} 个字符")
        elif any(k in etype for k in ("int", "float", "decimal")):
            parts.append(f"「{label}」须为有效数值")
        elif "bool" in etype:
            parts.append(f"「{label}」须为布尔值")
        elif "date" in etype or "time" in etype:
            parts.append(f"「{label}」日期时间格式有误")
        else:
            parts.append(f"「{label}」格式不符合要求")
    uniq = list(dict.fromkeys(parts))
    if not uniq:
        return "参数校验未通过，请核对必填字段与数值格式后重试。"
    return "参数校验未通过：" + "；".join(uniq) + "。"


def _translate_error_hint(
    error_code: str | None,
    error_message: str | None,
    display: Mapping[str, Any] | None = None,
) -> str:
    code = str(error_code or "").strip()
    msg = str(error_message or "").strip()
    if "errors.pydantic.dev" in msg or "validation error" in msg.lower():
        return "提交参数不完整或数值格式有误，请核对必填字段后重试。"
    if code in ("OBJECT_NOT_FOUND", "OBJECT_TYPE_NOT_FOUND") or "not found" in msg.lower():
        m = re.search(
            r"(?:[:\s'\"])([A-Za-z0-9][A-Za-z0-9_.-]{0,63})['\"]?\s+(?:not found|does not exist)",
            msg,
            re.IGNORECASE,
        )
        if m:
            return f"未找到编号为「{m.group(1)}」的目标记录，请核对编号后重试。"
        return "未找到指定的目标记录，请核对编号后重试。"
    custom_errors = (display or {}).get("errors") or {}
    if code and code in custom_errors:
        return str(custom_errors[code])
    if code in _ERROR_ZH:
        return _ERROR_ZH[code]
    if code.startswith("APPROVAL_REQUIRED_"):
        if msg:
            return f"未满足办理条件（{msg}），本次操作未生效，数据未发生任何变更。"
        return "超出当前岗位办理限额，需由授权审批岗位办理，本次操作未生效，数据未发生任何变更。"
    if msg:
        return f"未满足办理条件（{msg}），本次操作未生效，数据未发生任何变更。"
    return ""


def _default_numeric_extractor(
    params: Mapping[str, Any],
    sim: SimulationResult,
) -> float:
    for key in (
        "amount_total",
        "amount",
        "payment_amount",
        "settled_amount",
        "amount_cents",
        "total_amount",
        "cost_cells",
        "value",
    ):
        val = params.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return float(val) / 100.0 if key.endswith("_cents") else float(val)
    for change in sim.diff.object_changes:
        for snap in (change.after, change.before):
            if not isinstance(snap, Mapping):
                continue
            for key in (
                "amount_total",
                "amount",
                "amount_cents",
                "total_amount",
                "cost_cells",
            ):
                val = snap.get(key)
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    return float(val) / 100.0 if key.endswith("_cents") else float(val)
    return 0.0


def _intersect_clearance_tags(
    user_tags: Iterable[str],
    worker_tags: Iterable[str],
) -> set[str]:
    """Intersect user and worker clearance tags without privilege escalation."""
    u = {str(t).strip() for t in user_tags if str(t).strip()}
    w = {str(t).strip() for t in worker_tags if str(t).strip()}
    if "*" in u:
        return set(w)
    if "*" in w:
        return set(u)
    return u & w


def _diff_summary(
    diff: Mapping[str, Any],
    *,
    title_resolver: Callable[
        [str, str, Mapping[str, Any] | None, Mapping[str, Any] | None], str
    ]
    | None = None,
) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    for raw in diff.get("object_changes") or ():
        if not isinstance(raw, Mapping):
            continue
        ot = str(raw.get("object_type") or "")
        oid = str(raw.get("object_id") or "")
        before = raw.get("before") if isinstance(raw.get("before"), Mapping) else {}
        after = raw.get("after") if isinstance(raw.get("after"), Mapping) else {}
        field_deltas: list[dict[str, Any]] = []
        keys = sorted(set(before.keys()) | set(after.keys()))
        for key in keys:
            if before.get(key) != after.get(key):
                field_deltas.append(
                    {
                        "field": key,
                        "before": before.get(key),
                        "after": after.get(key),
                    }
                )
        obj_title = title_resolver(ot, oid, before, after) if title_resolver and ot and oid else ""
        changes.append(
            {
                "kind": raw.get("kind"),
                "object_type": ot,
                "object_id": oid,
                "object_title": obj_title,
                "before": dict(before) if before else None,
                "after": dict(after) if after else None,
                "field_deltas": field_deltas,
            }
        )
    return changes


def _extract_device_registry(runtime: OntologyRuntime) -> DeviceDriverRegistry | None:
    direct = getattr(runtime, "device_registry", None)
    if isinstance(direct, DeviceDriverRegistry):
        return direct
    sb = runtime.source_bridge
    if sb is None:
        return None
    sb_reg = getattr(sb, "device_registry", None)
    if isinstance(sb_reg, DeviceDriverRegistry):
        return sb_reg
    for fn in (sb.actuate, sb.observe):
        if fn is None:
            continue
        for cell in getattr(fn, "__closure__", None) or ():
            val = cell.cell_contents
            if isinstance(val, DeviceDriverRegistry):
                return val
    return None


@dataclass(frozen=True)
class DemoActorProfile:
    """Selectable demo identity mapped deterministically onto a scoped ``Actor``."""

    actor_id: str
    display_name: str
    role: str
    unit_id: str = ""
    unit_name: str = ""
    title: str = ""
    badge: str = ""
    clearance_tags: tuple[str, ...] = ()
    token: str = ""
    actor_kind: Literal["human", "agent", "service"] = "human"
    actor: Actor | None = None

    def to_actor(self, org_directory: OrgDirectory | None = None) -> Actor:
        if self.actor is not None:
            if self.actor.display_name:
                return self.actor
            return self.actor.model_copy(
                update={"display_name": self.display_name or self.actor.actor_id}
            )
        if org_directory is not None:
            try:
                return org_directory.resolve_actor(self.actor_id)
            except OrgAuthorityError:
                pass
        return Actor(
            actor_id=self.actor_id,
            role=self.role,
            clearance_tags=set(self.clearance_tags),
            display_name=self.display_name,
            actor_kind=self.actor_kind,
        )

    def to_public_dict(self, actor: Actor, *, admin_roles: Iterable[str]) -> dict[str, Any]:
        return {
            "actor_id": actor.actor_id,
            "role": actor.role,
            "display_name": self.display_name or actor.display_name or actor.actor_id,
            "actor_kind": actor.actor_kind,
            "unit_id": self.unit_id,
            "unit_name": self.unit_name,
            "title": self.title or self.display_name,
            "badge": self.badge,
            "clearance_tags": sorted(actor.clearance_tags),
            "is_admin_ops": actor.role in set(admin_roles),
        }


class WorkQueueBinding(BaseModel):
    """Pure M2 descriptor mapping any domain task/escalation object to inbox actions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    object_type: str
    id_field: str = "card_id"
    kind_field: str = "card_kind"
    status_field: str = "status"
    active_statuses: tuple[str, ...] = ("OPEN", "IN_PROGRESS", "SLA_BREACHED")
    target_type_field: str = "target_object_type"
    target_id_field: str = "target_object_id"
    intent_action_field: str = "requested_action"
    intent_params_field: str = "requested_params_json"
    requester_field: str = "requester_actor_id"
    assignee_role_field: str = "assignee_role"
    accept_op: str = ""
    decline_op: str = ""
    claim_op: str | None = None
    id_param: str = "card_id"
    note_param: str = "resolution_note"
    settled_run_param: str = "settled_run_id"


@dataclass
class _SandboxSession:
    sandbox_id: str
    fork_runtime: OntologyRuntime
    base_fingerprint: dict[str, Any]
    created_at: str
    created_by: str
    steps: list[dict[str, Any]] = field(default_factory=list)


class _SandboxSubmitStep(BaseModel):
    action: str
    params: dict[str, Any] = Field(default_factory=dict)
    actor_id: str | None = None


class _SandboxSubmitRequest(BaseModel):
    action: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    actor_id: str | None = None
    steps: list[_SandboxSubmitStep] | None = None


class _ActionPayload(BaseModel):
    action: str
    params: dict[str, Any] = Field(default_factory=dict)
    run_id: str | None = None


class _WorkQueueResolvePayload(BaseModel):
    decision: str
    note: str = ""
    item_type: str | None = None


class _AutonomyRulePayload(BaseModel):
    action: str = "*"
    roles: list[str] = Field(default_factory=list)
    actor_role: str | None = None
    mode: AutonomyMode = "SHADOW"
    ceiling_field: str | None = None
    max_value: float | None = None
    escalation_action: str | None = None
    escalation_assignee_role: str | None = None


class _AutonomyUpdatePayload(BaseModel):
    default_mode: AutonomyMode | None = None
    max_value: float | None = None
    ceiling_field: str | None = None
    escalation_action: str | None = None
    escalation_assignee_role: str | None = None
    rules: list[_AutonomyRulePayload] | None = None


@dataclass(frozen=True)
class _LlmEndpointConfig:
    """Resolved OpenAI-compatible LLM endpoint configuration."""

    provider: str
    api_key: str
    base_url: str
    model: str


def _normalize_llm_model_name(base_url: str, raw_model: str) -> str:
    """Normalize provider model aliases so official DeepSeek & OpenRouter APIs resolve cleanly."""
    model_str = str(raw_model or "").strip()
    low_base = str(base_url or "").lower()
    low_model = model_str.lower()
    if "api.deepseek.com" in low_base and low_model in (
        "deepseek",
        "deepseek-v4.1-flash",
        "deepseek/deepseek-v4.1-flash",
    ):
        return "deepseek-flash"
    if "openrouter.ai" in low_base and low_model in (
        "deepseek",
        "deepseek-flash",
        "deepseek-chat",
        "deepseek-v4.1-flash",
    ):
        return "deepseek/deepseek-v4.1-flash"
    return model_str


_OPENROUTER_KEYCHAIN_CACHE: str | None = None
_OPENROUTER_KEYCHAIN_PROBED: bool = False


def _read_openrouter_api_key() -> str:
    """Read OpenRouter API key from env or macOS Keychain ('openrouter-api-key'), cached in memory."""
    global _OPENROUTER_KEYCHAIN_CACHE, _OPENROUTER_KEYCHAIN_PROBED
    env_key = (os.environ.get("OPENROUTER_API_KEY") or "").strip()
    if env_key:
        return env_key
    if os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get(
        "OPEN_ONTOLOGY_ALLOW_KEYCHAIN_IN_TEST"
    ):
        return ""
    if _OPENROUTER_KEYCHAIN_PROBED:
        return _OPENROUTER_KEYCHAIN_CACHE or ""
    _OPENROUTER_KEYCHAIN_PROBED = True
    try:
        proc = subprocess.run(
            ["security", "find-generic-password", "-s", "openrouter-api-key", "-w"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            _OPENROUTER_KEYCHAIN_CACHE = proc.stdout.strip()
        else:
            _OPENROUTER_KEYCHAIN_CACHE = ""
    except Exception:
        _OPENROUTER_KEYCHAIN_CACHE = ""
    return _OPENROUTER_KEYCHAIN_CACHE or ""


def _resolve_llm_assistant_config(
    explicit_model: str | None = None,
    explicit_base_url: str | None = None,
) -> _LlmEndpointConfig | None:
    """Resolve OpenAI-compatible assistant credentials in priority order."""
    model_override = (
        str(explicit_model).strip()
        if explicit_model is not None and str(explicit_model).strip()
        else None
    )
    base_override = (
        str(explicit_base_url).strip()
        if explicit_base_url is not None and str(explicit_base_url).strip()
        else None
    )

    ds_key = (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    if ds_key:
        base_url = (
            base_override
            or os.environ.get("DEEPSEEK_BASE_URL")
            or "https://api.deepseek.com/v1"
        ).strip().rstrip("/")
        raw_model = (
            model_override
            or os.environ.get("OPEN_ONTOLOGY_ASSISTANT_MODEL")
            or os.environ.get("DEEPSEEK_MODEL")
            or "deepseek-flash"
        )
        return _LlmEndpointConfig(
            provider="deepseek",
            api_key=ds_key,
            base_url=base_url,
            model=_normalize_llm_model_name(base_url, raw_model),
        )

    or_key = _read_openrouter_api_key()
    if or_key:
        base_url = (
            base_override
            or os.environ.get("OPENROUTER_BASE_URL")
            or "https://openrouter.ai/api/v1"
        ).strip().rstrip("/")
        raw_model = (
            model_override
            or os.environ.get("OPEN_ONTOLOGY_ASSISTANT_MODEL")
            or "deepseek/deepseek-v4.1-flash"
        )
        return _LlmEndpointConfig(
            provider="openrouter",
            api_key=or_key,
            base_url=base_url,
            model=_normalize_llm_model_name(base_url, raw_model),
        )

    oa_key = (os.environ.get("OPENAI_API_KEY") or "").strip()
    if oa_key:
        base_url = (
            base_override
            or os.environ.get("OPENAI_BASE_URL")
            or "https://api.openai.com/v1"
        ).strip().rstrip("/")
        raw_model = (
            model_override
            or os.environ.get("OPEN_ONTOLOGY_ASSISTANT_MODEL")
            or "gpt-4o-mini"
        )
        return _LlmEndpointConfig(
            provider="openai",
            api_key=oa_key,
            base_url=base_url,
            model=_normalize_llm_model_name(base_url, raw_model),
        )

    return None


def _should_disable_deepseek_flash_thinking(
    cfg: Any,
    request_body: Mapping[str, Any],
) -> bool:
    base_low = str(getattr(cfg, "base_url", "") or "").lower()
    model_low = str(request_body.get("model") or getattr(cfg, "model", "") or "").strip().lower()
    return (
        "thinking" not in request_body
        and "api.deepseek.com" in base_low
        and model_low == "deepseek-flash"
    )


def _default_openai_compatible_chat(
    cfg: _LlmEndpointConfig,
    request_body: Mapping[str, Any],
    *,
    timeout_s: float = 25.0,
) -> dict[str, Any]:
    """Perform a single stdlib HTTP POST to an OpenAI-compatible chat/completions endpoint."""
    endpoint = f"{cfg.base_url.rstrip('/')}/chat/completions"
    inject_no_think = _should_disable_deepseek_flash_thinking(cfg, request_body)
    eff_body = (
        {**dict(request_body), "thinking": {"type": "disabled"}}
        if inject_no_think
        else dict(request_body)
    )

    def _post_once(body_dict: dict[str, Any]) -> dict[str, Any]:
        payload_bytes = json.dumps(body_dict, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            endpoint,
            data=payload_bytes,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Authorization": f"Bearer {cfg.api_key}",
            },
            method="POST",
        )
        is_direct_deepseek = (
            "api.deepseek.com" in endpoint.lower()
            or str(getattr(cfg, "provider", "") or "").lower() == "deepseek"
        )
        open_url = (
            urllib.request.build_opener(urllib.request.ProxyHandler({})).open
            if is_direct_deepseek
            else urllib.request.urlopen
        )
        try:
            with open_url(req, timeout=timeout_s) as resp:
                raw_text = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                detail = str(exc.reason or "")
            raise RuntimeError(f"LLM HTTP {exc.code}: {detail}") from None
        except urllib.error.URLError as exc:
            raise RuntimeError(f"LLM network error: {exc.reason}") from None
        parsed = json.loads(raw_text)
        if not isinstance(parsed, dict):
            raise RuntimeError("LLM response payload is not a JSON object")
        return parsed

    try:
        return _post_once(eff_body)
    except RuntimeError as err:
        if inject_no_think and "HTTP 400" in str(err):
            return _post_once(dict(request_body))
        raise


def _format_sse_event(event_name: str, payload: Mapping[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(dict(payload), ensure_ascii=False)}\n\n"


def _iter_text_chunks(text: str, *, chunk_size: int = 12) -> Iterator[str]:
    cleaned = str(text or "")
    if not cleaned:
        return
    step = max(1, int(chunk_size))
    for i in range(0, len(cleaned), step):
        yield cleaned[i : i + step]


def _default_openai_compatible_chat_stream(
    cfg: _LlmEndpointConfig,
    request_body: Mapping[str, Any],
    *,
    timeout_s: float = 45.0,
) -> Iterator[dict[str, Any]]:
    """Perform stdlib SSE streaming POST to an OpenAI-compatible chat/completions endpoint."""
    endpoint = f"{cfg.base_url.rstrip('/')}/chat/completions"
    inject_no_think = _should_disable_deepseek_flash_thinking(cfg, request_body)
    stream_body = {
        **dict(request_body),
        **({"thinking": {"type": "disabled"}} if inject_no_think else {}),
        "stream": True,
    }
    payload_bytes = json.dumps(stream_body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=payload_bytes,
        headers={
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "Authorization": f"Bearer {cfg.api_key}",
        },
        method="POST",
    )
    text_parts: list[str] = []
    reasoning_parts: list[str] = []
    tc_accum: dict[int, dict[str, Any]] = {}
    is_direct_deepseek = (
        "api.deepseek.com" in endpoint.lower()
        or str(getattr(cfg, "provider", "") or "").lower() == "deepseek"
    )
    open_url = (
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        if is_direct_deepseek
        else urllib.request.urlopen
    )
    try:
        with open_url(req, timeout=timeout_s) as resp:
            for raw_line in resp:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line or line.startswith(":"):
                    continue
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    chunk = json.loads(data_str)
                except json.JSONDecodeError:
                    continue
                if not isinstance(chunk, Mapping):
                    continue
                choices = chunk.get("choices") or []
                if not isinstance(choices, list) or not choices:
                    continue
                first = choices[0]
                if not isinstance(first, Mapping):
                    continue
                delta = first.get("delta")
                if not isinstance(delta, Mapping):
                    delta = first.get("message") or {}
                if not isinstance(delta, Mapping):
                    continue
                if delta.get("reasoning_content"):
                    reasoning_parts.append(str(delta["reasoning_content"]))
                content_piece = delta.get("content")
                if content_piece:
                    piece = str(content_piece)
                    text_parts.append(piece)
                    yield {"type": "delta", "text": piece}
                raw_tcs = delta.get("tool_calls") or []
                if isinstance(raw_tcs, list):
                    for tc in raw_tcs:
                        if not isinstance(tc, Mapping):
                            continue
                        idx = int(tc.get("index", 0))
                        entry = tc_accum.setdefault(
                            idx,
                            {
                                "id": f"tc-{idx}",
                                "type": "function",
                                "function": {"name": "", "arguments": ""},
                            },
                        )
                        if tc.get("id"):
                            entry["id"] = str(tc["id"])
                        if tc.get("type"):
                            entry["type"] = str(tc["type"])
                        fn_part = tc.get("function")
                        if isinstance(fn_part, Mapping):
                            if fn_part.get("name"):
                                entry["function"]["name"] += str(fn_part["name"])
                            if fn_part.get("arguments"):
                                entry["function"]["arguments"] += str(fn_part["arguments"])
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            detail = str(exc.reason or "")
        raise RuntimeError(f"LLM HTTP {exc.code}: {detail}") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"LLM network error: {exc.reason}") from None

    msg_out: dict[str, Any] = {
        "role": "assistant",
        "content": "".join(text_parts),
    }
    if reasoning_parts:
        msg_out["reasoning_content"] = "".join(reasoning_parts)
    if tc_accum:
        msg_out["tool_calls"] = [tc_accum[k] for k in sorted(tc_accum)]
    yield {"type": "message", "message": msg_out}


class _AssistantPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    message: str = ""
    question: str = ""
    sandbox_id: str | None = None
    history: list[dict[str, Any]] = Field(default_factory=list)


class _M1ExpertChatPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    message: str = ""
    history: list[dict[str, Any]] = Field(default_factory=list)


class _BlueprintStaticCheckPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    force_refresh: bool = False


class ConsoleService:
    """Thread-safe pure M2 backend service driving the console REST & SPA surface."""

    def __init__(
        self,
        runtime: OntologyRuntime,
        *,
        default_actor: Actor | None = None,
        org_directory: OrgDirectory | None = None,
        autonomy_controller: AutonomyRampController | None = None,
        actor_tokens: Mapping[str, Actor] | None = None,
        demo_actors: Sequence[DemoActorProfile] = (),
        demo_actor_switch: bool = False,
        app_title: str = "OpenOntology 数字孪生控制台",
        app_subtitle: str = "受治理本体运营工作台",
        pack_hint: str = "",
        work_queue_binding: WorkQueueBinding | None = None,
        sandbox_presets: Sequence[Mapping[str, Any]] = (),
        quick_prompts: Sequence[str] = (),
        assistant_welcome: str = "",
        value_unit_label: str = "",
        assistant_responder: Callable[
            [OntologyRuntime, Actor, str, Mapping[str, Any]], dict[str, Any]
        ]
        | None = None,
        assistant_llm_client: Callable[[Mapping[str, Any]], Mapping[str, Any]] | None = None,
        enable_llm_assistant: bool | None = None,
        assistant_model: str | None = None,
        assistant_base_url: str | None = None,
        admin_roles: Iterable[str] = _DEFAULT_ADMIN_ROLES,
        escalation_action: str | None = None,
        escalation_assignee_role: str | None = None,
        escalation_payload_builder: Callable[..., dict[str, Any]] | None = None,
        value_extractor: Callable[[Mapping[str, Any], SimulationResult], float | int | None]
        | None = None,
        enabled_surfaces: Sequence[SurfaceId] = VALID_SURFACES,
        gradient_ledger_path: Path | str | None = None,
        card_renderer: Callable[[Mapping[str, Any], list[dict[str, Any]]], dict[str, Any]]
        | None = None,
        allow_live_builder_edit: bool = True,
        role_agent_registry: Any | None = None,
        actor_adapters: ActorAdapterRegistry | None = None,
        quick_orders: Sequence[Mapping[str, Any]] = (),
        auto_start_workers: bool = False,
        archetype_packs: Mapping[str, tuple[OntologySpec, str]] | None = None,
    ) -> None:
        self.runtime = runtime
        self.org_directory = org_directory
        self.archetype_packs: dict[str, tuple[OntologySpec, str]] = dict(archetype_packs or {})
        self.demo_actor_switch = bool(demo_actor_switch)
        self.app_title = str(app_title)
        self.app_subtitle = str(app_subtitle)
        self.pack_hint = str(pack_hint)
        self.enabled_surfaces = normalize_enabled_surfaces(enabled_surfaces)
        self.default_surface = resolve_default_surface(self.enabled_surfaces)
        self.allow_live_builder_edit = bool(allow_live_builder_edit)
        self.role_agent_registry = (
            role_agent_registry if role_agent_registry is not None else RoleAgentRegistry()
        )
        self.actor_adapters: ActorAdapterRegistry = (
            actor_adapters if actor_adapters is not None else ActorAdapterRegistry()
        )
        self.quick_orders = [dict(item) for item in quick_orders]
        self.gradient_ledger = GradientLedger(path=gradient_ledger_path)
        self.card_renderer = card_renderer
        self.sandbox_presets = [dict(item) for item in sandbox_presets]
        self.quick_prompts = [str(item) for item in quick_prompts]
        self.assistant_welcome = str(assistant_welcome)
        self.value_unit_label = str(value_unit_label)
        self.assistant_responder = assistant_responder
        self.assistant_llm_client = assistant_llm_client
        self.enable_llm_assistant = enable_llm_assistant
        self.assistant_model = assistant_model
        self.assistant_base_url = assistant_base_url
        self.admin_roles = frozenset(admin_roles or _DEFAULT_ADMIN_ROLES)
        self._lock = threading.RLock()
        self._sandboxes: dict[str, _SandboxSession] = {}
        self._static_check_cache: dict[str, dict[str, Any]] = {}
        self._preview_cache: dict[tuple[Any, ...], dict[str, Any]] = {}

        self._demo_profiles: dict[str, DemoActorProfile] = {}
        self._demo_order: list[str] = []
        self._token_map: dict[str, Actor] = dict(actor_tokens or {})
        for prof in demo_actors:
            resolved = prof.to_actor(org_directory)
            self._demo_profiles[prof.actor_id] = prof
            self._demo_order.append(prof.actor_id)
            if prof.token:
                self._token_map[prof.token] = resolved

        if default_actor is not None:
            self.default_actor = default_actor
        elif self._demo_order:
            first_prof = self._demo_profiles[self._demo_order[0]]
            self.default_actor = first_prof.to_actor(org_directory)
        else:
            self.default_actor = Actor(actor_id="console-viewer", role="admin", clearance_tags={"*"})

        self.work_queue_binding = work_queue_binding or self._infer_work_queue_binding()

        if autonomy_controller is not None:
            self.autonomy_controller = autonomy_controller
            if self.autonomy_controller.value_extractor is None:
                self.autonomy_controller.value_extractor = (
                    value_extractor or _default_numeric_extractor
                )
        else:
            policy = AutonomyPolicy(
                default_mode="AUTO_UNDER_CEILING",
                default_escalation_action=escalation_action,
                default_escalation_assignee_role=escalation_assignee_role,
                rules=(
                    ActionAutonomyRule(
                        action="*",
                        mode="AUTO_UNDER_CEILING",
                        max_value=500_000.0,
                        escalation_action=escalation_action,
                        escalation_assignee_role=escalation_assignee_role,
                    ),
                ),
            )
            self.autonomy_controller = AutonomyRampController(
                policy,
                escalation_payload_builder=escalation_payload_builder,
                value_extractor=value_extractor or _default_numeric_extractor,
            )

        self.builder_workspace = BuilderWorkspace(
            self.runtime.spec,
            runtime=self.runtime,
            on_spec_activated=self._on_builder_spec_activated,
            static_checker=self._check_candidate_spec_health,
        )
        if auto_start_workers:
            self.start_worker_autopilot()

    def start_worker_autopilot(
        self,
        *,
        poll_interval_seconds: float | None = None,
        max_rounds_per_wake: int = 4,
    ) -> None:
        reg = getattr(self, "role_agent_registry", None)
        if reg is not None and callable(getattr(reg, "start_autopilot", None)):
            interval = 1.0 if poll_interval_seconds is None else poll_interval_seconds
            reg.start_autopilot(
                lambda: self.runtime,
                lambda: self.autonomy_controller,
                lock=self._lock,
                display_getter=self._merged_display,
                poll_interval_seconds=interval,
                max_rounds_per_wake=max_rounds_per_wake,
            )

    def stop_worker_autopilot(self, timeout: float = 2.0) -> None:
        reg = getattr(self, "role_agent_registry", None)
        if reg is not None and callable(getattr(reg, "stop_autopilot", None)):
            reg.stop_autopilot(timeout=timeout)

    def notify_workers(self) -> None:
        reg = getattr(self, "role_agent_registry", None)
        if reg is not None and callable(getattr(reg, "notify_work_changed", None)):
            reg.notify_work_changed()

    def _check_candidate_spec_health(self, candidate_spec: Any) -> dict[str, Any]:
        merged_disp = _merge_display(_load_base_display(), candidate_spec.display or {})
        _, _, _, fp = self._export_runtime_blueprint(
            merged_disp, spec_override=candidate_spec
        )
        return self._compute_static_health_unlocked(candidate_spec, fp, merged_disp)

    def _on_builder_spec_activated(self, new_spec: Any) -> None:
        self._static_check_cache.clear()
        self._preview_cache.clear()
        if self.work_queue_binding is None:
            self.work_queue_binding = self._infer_work_queue_binding()
        for sbx in self._sandboxes.values():
            prev_sbx_spec = sbx.fork_runtime.spec
            sbx.fork_runtime.spec = new_spec
            sbx.fork_runtime._store.ensure_spec_storage(new_spec)
            sbx.fork_runtime._sync_registry()
            BuilderWorkspace.prune_dropped_fields(sbx.fork_runtime, prev_sbx_spec, new_spec)

    def close(self) -> None:
        self.stop_worker_autopilot()
        with self._lock:
            for sbx in list(self._sandboxes.values()):
                try:
                    sbx.fork_runtime.close()
                except Exception:
                    pass
            self._sandboxes.clear()
            self._static_check_cache.clear()
            self._preview_cache.clear()

    def _infer_work_queue_binding(self) -> WorkQueueBinding | None:
        """Purely structural M2 detection delegating to ``infer_work_item_descriptor``."""
        desc = infer_work_item_descriptor(self.runtime.spec)
        if desc is None:
            return None
        return WorkQueueBinding(
            object_type=desc.object_type,
            id_field=desc.id_field,
            kind_field=desc.kind_field,
            status_field=desc.status_field,
            active_statuses=desc.active_statuses,
            target_type_field=desc.target_type_field,
            target_id_field=desc.target_id_field,
            intent_action_field=desc.intent_action_field,
            intent_params_field=desc.intent_params_field,
            requester_field=desc.requester_field,
            assignee_role_field=desc.assignee_role_field,
            accept_op=desc.accept_op,
            decline_op=desc.decline_op,
            claim_op=desc.claim_op,
            id_param=desc.id_param,
            note_param=desc.note_param,
            settled_run_param=desc.settled_run_param,
        )

    def _actor_profile(self, actor: Actor) -> dict[str, Any]:
        reg = getattr(self, "role_agent_registry", None)
        matched_worker = None
        if reg is not None and callable(getattr(reg, "list_workers", None)):
            for w in reg.list_workers():
                try:
                    if w.resolve_actor().actor_id == actor.actor_id:
                        matched_worker = w
                        break
                except Exception:
                    continue

        prof = self._demo_profiles.get(actor.actor_id)
        if prof is not None:
            out = prof.to_public_dict(actor, admin_roles=self.admin_roles)
            if matched_worker is not None:
                out["actor_kind"] = "agent"
                out["display_name"] = matched_worker.display_name or out["display_name"]
                out["worker_id"] = matched_worker.worker_id
            return out
        unit_id = ""
        unit_name = ""
        display_name = actor.display_name or actor.actor_id
        actor_kind = actor.actor_kind
        title = ""
        if self.org_directory is not None:
            try:
                member = self.org_directory.get_member(actor.actor_id)
                display_name = member.display_name or display_name
                actor_kind = member.participant_kind or actor_kind
                unit_id = member.unit_id
                title = member.title
                unit = self.org_directory.get_unit(unit_id)
                unit_name = unit.name
            except OrgAuthorityError:
                pass
        if matched_worker is not None:
            actor_kind = "agent"
            display_name = matched_worker.display_name or display_name
        return {
            "actor_id": actor.actor_id,
            "role": actor.role,
            "display_name": display_name,
            "actor_kind": actor_kind,
            "unit_id": unit_id,
            "unit_name": unit_name,
            "title": title,
            "badge": "",
            "clearance_tags": sorted(actor.clearance_tags),
            "is_admin_ops": actor.role in self.admin_roles,
        }

    def build_actor_directory(self) -> dict[str, dict[str, Any]]:
        """Build unified human + agent + service actor directory for UI & inbox resolution."""
        with self._lock:
            display = self._merged_display()
            role_labels = display.get("roles") or {}
            policy = self.autonomy_controller.policy
            halted_roles = set(policy.halted_roles)
            directory: dict[str, dict[str, Any]] = {}

            def _upsert(
                *,
                actor_id: str,
                display_name: str,
                actor_kind: str,
                role: str,
                title: str = "",
                worker_id: str | None = None,
                enabled: bool = True,
                status: str = "ONLINE",
            ) -> None:
                aid = str(actor_id or "").strip()
                if not aid:
                    return
                cur = directory.get(aid, {})
                role_val = str(role or cur.get("role") or "").strip()
                role_label = str(role_labels.get(role_val) or cur.get("role_label") or role_val)
                name_val = str(display_name or cur.get("display_name") or aid).strip()
                directory[aid] = {
                    "actor_id": aid,
                    "display_name": name_val,
                    "actor_kind": str(actor_kind or cur.get("actor_kind") or "human"),
                    "role": role_val,
                    "role_label": role_label,
                    "title": str(title or cur.get("title") or name_val),
                    "worker_id": worker_id if worker_id is not None else cur.get("worker_id"),
                    "enabled": bool(enabled),
                    "status": str(status or cur.get("status") or "ONLINE"),
                }

            if self.org_directory is not None:
                for member in self.org_directory.list_members():
                    _upsert(
                        actor_id=member.user_id,
                        display_name=member.display_name,
                        actor_kind=member.participant_kind,
                        role=member.role,
                        title=member.title,
                        enabled=bool(member.active),
                        status="ONLINE" if member.active else "INACTIVE",
                    )

            for aid in self._demo_order:
                prof = self._demo_profiles[aid]
                resolved = prof.to_actor(self.org_directory)
                _upsert(
                    actor_id=resolved.actor_id,
                    display_name=prof.display_name or resolved.display_name,
                    actor_kind=resolved.actor_kind,
                    role=resolved.role,
                    title=prof.title or prof.display_name,
                    enabled=True,
                    status="ONLINE",
                )

            reg = getattr(self, "role_agent_registry", None)
            if reg is not None and callable(getattr(reg, "list_workers", None)):
                for w in reg.list_workers():
                    try:
                        w_actor = w.resolve_actor()
                    except Exception:
                        continue
                    halted = bool(policy.emergency_halt or w_actor.role in halted_roles)
                    w_status = "PAUSED" if not w.enabled else ("HALTED" if halted else "ONLINE")
                    _upsert(
                        actor_id=w_actor.actor_id,
                        display_name=w.display_name or w_actor.display_name,
                        actor_kind="agent",
                        role=w_actor.role,
                        title=w.description or w.display_name,
                        worker_id=w.worker_id,
                        enabled=bool(w.enabled),
                        status=w_status,
                    )

            if self.default_actor.actor_id not in directory:
                _upsert(
                    actor_id=self.default_actor.actor_id,
                    display_name=self.default_actor.display_name or self.default_actor.actor_id,
                    actor_kind=self.default_actor.actor_kind,
                    role=self.default_actor.role,
                    title=self.default_actor.display_name or self.default_actor.role,
                    enabled=True,
                    status="ONLINE",
                )

            return directory

    def resolve_request_actor(
        self,
        headers: Mapping[str, str],
        *,
        query_actor_id: str | None = None,
    ) -> Actor:
        """Authenticate bearer token or controlled demo persona switch (fail-closed)."""
        norm_headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        auth_header = norm_headers.get("authorization", "").strip()
        if auth_header:
            parts = auth_header.split(None, 1)
            if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
                raise PermissionDeniedError("authorization header must use 'Bearer <token>' format")
            raw_token = parts[1].strip()
            if raw_token in self._token_map:
                return self._token_map[raw_token]
            if self.org_directory is not None:
                return self.org_directory.authenticate_token(raw_token)
            raise PermissionDeniedError("invalid or expired bearer token")

        requested_id = (
            (query_actor_id or "").strip()
            or norm_headers.get("x-actor-id", "").strip()
        )
        if requested_id:
            if not self.demo_actor_switch:
                raise PermissionDeniedError(
                    "demo_actor_switch is disabled; provide a valid Bearer token"
                )
            prof = self._demo_profiles.get(requested_id)
            if prof is not None:
                return prof.to_actor(self.org_directory)
            if self.org_directory is not None:
                return self.org_directory.resolve_actor(requested_id)
            if requested_id == self.default_actor.actor_id:
                return self.default_actor
            raise PermissionDeniedError(f"unknown demo actor_id {requested_id!r}")

        if not self.demo_actor_switch and (self._token_map or self.org_directory is not None):
            raise PermissionDeniedError("authentication required")
        return self.default_actor

    def _require_admin_ops(self, actor: Actor) -> None:
        if actor.role not in self.admin_roles:
            raise PermissionDeniedError(
                f"role {actor.role!r} is not permitted for admin operations endpoints"
            )

    def _merged_display(self) -> dict[str, Any]:
        return _merge_display(_load_base_display(), self.runtime.spec.display or {})

    @staticmethod
    def _sanitize_properties(props: Mapping[str, Any]) -> dict[str, Any]:
        return {
            str(k): v
            for k, v in props.items()
            if str(k) not in _SENSITIVE_FIELDS
        }

    def _serialize_instance(
        self,
        rt: OntologyRuntime,
        cls: type[Any],
        obj: Any,
    ) -> dict[str, Any]:
        oid = obj.primary_key_value()
        loaded = rt.load_object(cls.__name__, oid)
        props = self._sanitize_properties(obj.model_dump(mode="json"))
        return {
            "object_type": cls.__name__,
            "object_id": oid,
            "primary_key": cls.primary_key_name(),
            "title": obj.title_value() or oid,
            "version": int(loaded.version) if loaded is not None else 1,
            "security_tags": list(loaded.security_tags) if loaded is not None else [],
            "owned": bool(cls.owned_spec()),
            "read_only_source": bool(cls.is_read_only_source()),
            "properties": props,
        }

    def _visible_sandbox_presets(self, actor: Actor) -> list[dict[str, Any]]:
        is_privileged = actor.role in self.admin_roles or "*" in actor.clearance_tags
        out: list[dict[str, Any]] = []
        for raw in self.sandbox_presets:
            allowed_roles = tuple(raw.get("allowed_roles") or ())
            req_clear = tuple(raw.get("required_clearance") or ())
            if not is_privileged:
                if allowed_roles and actor.role not in allowed_roles:
                    continue
                if req_clear and not actor.has_access(list(req_clear)):
                    continue
            out.append(
                {
                    k: v
                    for k, v in raw.items()
                    if k not in ("allowed_roles", "required_clearance")
                }
            )
        return out

    def _actor_display_name(self, actor_id: str) -> str:
        Aid = str(actor_id or "").strip()
        if not Aid:
            return ""
        prof = self._demo_profiles.get(Aid)
        if prof is not None:
            return prof.display_name
        if self.org_directory is not None:
            try:
                return self.org_directory.get_member(Aid).display_name
            except OrgAuthorityError:
                pass
        return Aid

    def _resolve_object_title(
        self,
        ot: str,
        oid: str,
        before: Mapping[str, Any] | None = None,
        after: Mapping[str, Any] | None = None,
    ) -> str:
        loaded = self.runtime.load_object(ot, oid)
        if loaded is not None and loaded.title:
            return str(loaded.title)
        cls = self.runtime.spec.object_types.get(ot)
        title_field = getattr(cls, "__title__", None) if cls is not None else None
        for snap in (after, before):
            if isinstance(snap, Mapping):
                if title_field and snap.get(title_field):
                    return str(snap[title_field])
                for fallback_k in ("name", "title", "memo", "subject"):
                    if snap.get(fallback_k):
                        return str(snap[fallback_k])
        return ""

    def _resolve_llm_mode_and_cfg(
        self,
    ) -> tuple[bool, _LlmEndpointConfig | None, str | None]:
        if self.enable_llm_assistant is False:
            return False, None, None
        if self.assistant_llm_client is not None:
            model_name = _normalize_llm_model_name(
                self.assistant_base_url or "https://api.deepseek.com/v1",
                self.assistant_model or "deepseek-flash",
            )
            return True, None, model_name
        if os.environ.get("OPEN_ONTOLOGY_ASSISTANT_LLM", "").strip() == "0":
            return False, None, None
        if self.enable_llm_assistant is None and os.environ.get("PYTEST_CURRENT_TEST"):
            return False, None, None
        cfg = _resolve_llm_assistant_config(self.assistant_model, self.assistant_base_url)
        if cfg is None:
            return False, None, None
        return True, cfg, cfg.model

    def _llm_assistant_ready(self) -> bool:
        return self._resolve_llm_mode_and_cfg()[0]

    def _active_assistant_model_name(self) -> str | None:
        return self._resolve_llm_mode_and_cfg()[2]

    def _read_openrouter_api_key(self) -> str:
        return _read_openrouter_api_key()

    def _stream_llm_chat(
        self,
        cfg: _LlmEndpointConfig,
        request_body: Mapping[str, Any],
        *,
        timeout_s: float = 45.0,
    ) -> Iterator[dict[str, Any]]:
        return _default_openai_compatible_chat_stream(cfg, request_body, timeout_s=timeout_s)

    def _call_agy_cli_raw(
        self,
        model_label: str,
        prompt: str,
        *,
        agy_bin: str | None = None,
        conversation_id: str | None = None,
        image_path: str | os.PathLike[str] | None = None,
        work_dir: str | os.PathLike[str] | None = None,
        timeout_s: float = 120.0,
    ) -> tuple[str, str | None, str | None]:
        return _run_agy_cli_print(
            model_label,
            prompt,
            agy_bin=agy_bin,
            conversation_id=conversation_id,
            image_path=image_path,
            work_dir=work_dir,
            timeout_s=timeout_s,
        )

    # -- endpoints ---------------------------------------------------------
    def get_meta(self, actor: Actor) -> dict[str, Any]:
        with self._lock:
            display = self._merged_display()
            demo_list: list[dict[str, Any]] = []
            if self.demo_actor_switch:
                for aid in self._demo_order:
                    prof = self._demo_profiles[aid]
                    resolved = prof.to_actor(self.org_directory)
                    demo_list.append(
                        prof.to_public_dict(resolved, admin_roles=self.admin_roles)
                    )
            reg = _extract_device_registry(self.runtime)
            device_count = len(reg.list_devices()) if reg is not None else (1 if self.runtime.source_bridge else 0)
            actor_prof = self._actor_profile(actor)
            prompts = self.quick_prompts or [
                "当前有哪些待处理的协同事项？",
                "当前可见记录与状态分布如何？",
                "最近有哪些规则拦截或审计记录？",
                "我当前的权限可见范围是什么？",
            ]
            welcome_tpl = self.assistant_welcome or (
                "您好 {display_name}！我是运行在「{title}」权限视角内的智能助手，可为您检索可见记录、待办审批与平行沙盘推演。"
            )
            try:
                welcome_text = welcome_tpl.format(
                    display_name=actor_prof.get("display_name") or actor.actor_id,
                    title=actor_prof.get("title") or actor.role,
                )
            except Exception:
                welcome_text = welcome_tpl
            llm_ready, _, llm_model = self._resolve_llm_mode_and_cfg()
            return {
                "ok": True,
                "world_mode": self.runtime.world_mode,
                "enabled_surfaces": list(self.enabled_surfaces),
                "default_surface": self.default_surface,
                "app_title": self.app_title,
                "app_subtitle": self.app_subtitle,
                "pack_hint": self.pack_hint,
                "actor": actor_prof,
                "actor_directory": self.build_actor_directory(),
                "autopilot": (
                    self.role_agent_registry.autopilot_status()
                    if getattr(self, "role_agent_registry", None) is not None
                    and callable(getattr(self.role_agent_registry, "autopilot_status", None))
                    else None
                ),
                "demo_actor_switch": self.demo_actor_switch,
                "demo_actors": demo_list,
                "display": display,
                "work_queue": (
                    self.work_queue_binding.model_dump(mode="json")
                    if self.work_queue_binding is not None
                    else None
                ),
                "sandbox_presets": self._visible_sandbox_presets(actor),
                "quick_prompts": prompts,
                "assistant_welcome": welcome_text,
                "assistant_mode": "llm_sandbox" if llm_ready else "offline_fallback",
                "assistant_model": llm_model,
                "value_unit_label": self.value_unit_label,
                "autonomy_mode": self.autonomy_controller.policy.default_mode,
                "state_fingerprint": self.runtime.state_fingerprint(),
                "capabilities": {
                    "is_admin_ops": actor.role in self.admin_roles,
                    "has_org_directory": self.org_directory is not None,
                    "device_count": device_count,
                },
            }

    def _collect_invariants(
        self,
        display: Mapping[str, Any],
        *,
        spec_override: Any | None = None,
    ) -> list[dict[str, Any]]:
        target_spec = spec_override or self.runtime.spec
        inv_labels = display.get("invariants") or {}

        def _inv_desc(name: str, code: str, raw_desc: str) -> str:
            if inv_labels.get(name):
                return str(inv_labels[name])
            if inv_labels.get(code):
                return str(inv_labels[code])
            if raw_desc == "Status transitions must follow declared FSM edges.":
                return "对象状态流转必须严格遵循声明的状态机跃迁路径。"
            return raw_desc or name

        dedup_invs: dict[tuple[str, str], dict[str, Any]] = {}
        raw_invs = [
            ("state", inv.name, inv.code, _inv_desc(inv.name, inv.code, inv.description))
            for inv in sorted(target_spec.invariants.values(), key=lambda i: i.name)
        ] + [
            ("transition", tinv.name, tinv.code, _inv_desc(tinv.name, tinv.code, tinv.description))
            for tinv in sorted(
                target_spec.transition_invariants.values(), key=lambda i: i.name
            )
        ]
        for kind_v, name_v, code_v, desc_v in raw_invs:
            k_pair = (kind_v, code_v or name_v)
            if k_pair not in dedup_invs:
                dedup_invs[k_pair] = {
                    "kind": kind_v,
                    "name": name_v,
                    "code": code_v,
                    "description": desc_v,
                }
            else:
                existing_d = str(dedup_invs[k_pair]["description"])
                if desc_v and desc_v not in existing_d:
                    dedup_invs[k_pair]["description"] = f"{existing_d}；{desc_v}"

        return list(dedup_invs.values())

    def _export_runtime_blueprint(
        self,
        display: Mapping[str, Any],
        *,
        spec_override: Any | None = None,
    ) -> tuple[Any, str, str, str]:
        from .blueprint import blueprint_fingerprint, export_spec_blueprint

        target_spec = spec_override or self.runtime.spec
        ont_raw = target_spec.display.get("ontologies") or {}
        merged_ont = display.get("ontologies") or {}
        raw_id = getattr(target_spec, "name", None) or (
            str(list(ont_raw.keys())[-1]) if ont_raw else "model_under_proof"
        )
        safe_id = re.sub(r"[^A-Za-z0-9_]", "_", str(raw_id)).strip("_") or "model_under_proof"
        if safe_id[0].isdigit():
            safe_id = f"m_{safe_id}"
        spec_name = str(
            merged_ont.get(raw_id) or ont_raw.get(raw_id) or self.app_title or raw_id
        )
        spec_version = str(getattr(target_spec, "version", None) or "1.0")
        bp = export_spec_blueprint(target_spec, model_id=safe_id)
        return bp, spec_name, spec_version, blueprint_fingerprint(bp)

    def _describe_devices_by_object(
        self,
    ) -> tuple[dict[str, list[dict[str, str]]], set[str]]:
        reg = _extract_device_registry(self.runtime)
        by_type: dict[str, list[dict[str, str]]] = {}
        synced: set[str] = set()
        if reg is not None:
            for dev in reg.list_devices():
                if isinstance(dev, dict):
                    did = str(dev.get("device_id", ""))
                    name = str(dev.get("name", did))
                    kind = str(dev.get("kind", ""))
                    status = str(dev.get("status", ""))
                    owned_t = [str(x) for x in (dev.get("owned_object_types") or ())]
                    shared_t = [str(x) for x in (dev.get("shared_object_types") or ())]
                else:
                    did = dev.device_id
                    name = dev.name
                    kind = dev.kind
                    status = dev.status
                    owned_t = list(dev.owned_object_types)
                    shared_t = list(dev.shared_object_types)
                for ot_name in owned_t:
                    synced.add(ot_name)
                    by_type.setdefault(ot_name, []).append(
                        {
                            "device_id": did,
                            "name": name,
                            "kind": kind,
                            "status": status,
                            "binding": "owned",
                        }
                    )
                for ot_name in shared_t:
                    synced.add(ot_name)
                    by_type.setdefault(ot_name, []).append(
                        {
                            "device_id": did,
                            "name": name,
                            "kind": kind,
                            "status": status,
                            "binding": "shared",
                        }
                    )
        return by_type, synced

    def _resolve_action_autonomy_label(self, action_name: str, actor: Actor) -> str:
        rule = self.autonomy_controller.policy.resolve(action_name, actor.role)
        mode = str(rule.mode or "")
        if mode == "SHADOW":
            return "shadow"
        if mode == "COPILOT_ESCALATE":
            return "confirm"
        if mode in ("AUTO_UNDER_CEILING", "FULL_AUTO"):
            return "auto"
        return mode.lower() or "auto"

    def get_tbox(self, actor: Actor) -> dict[str, Any]:
        with self._lock:
            display = self._merged_display()
            obj_labels = display.get("objects") or {}
            field_labels = display.get("fields") or {}
            field_overrides = display.get("field_overrides") or {}
            act_labels = display.get("actions") or {}
            fn_labels = display.get("functions") or {}

            scoped_tbox = describe_tbox(self.runtime.spec, actor=actor)
            scoped_type_names = {ot["name"] for ot in scoped_tbox["object_types"]}
            tbox = describe_tbox(self.runtime.spec)
            behavior = describe_behavior(self.runtime.spec, actor=actor)

            enriched_types: list[dict[str, Any]] = []
            for ot in tbox["object_types"]:
                ot_name = ot["name"]
                cls = self.runtime.spec.get_object_type(ot_name)
                visible_count = len(self.runtime.query_objects(cls, actor))
                fields_out = []
                for fld in ot["fields"]:
                    fname = fld["name"]
                    flabel = field_overrides.get(f"{ot_name}.{fname}") or field_labels.get(fname) or fname
                    fields_out.append({**fld, "display_label": flabel})
                tdef = self.runtime.spec.get_object_type_def(ot_name)
                enriched_types.append(
                    {
                        **ot,
                        "display_label": obj_labels.get(ot_name) or ot_name,
                        "fields": fields_out,
                        "status_field": tdef.status_field,
                        "initial_statuses": list(tdef.initial_statuses or ()),
                        "transitions": {
                            str(k): list(v)
                            for k, v in tdef.transitions.items()
                        },
                        "in_role_scope": ot_name in scoped_type_names,
                        "visible_count": visible_count,
                    }
                )

            enriched_actions = []
            for act in behavior["actions"]:
                act_def = self.runtime.spec.actions.get(act["name"])
                enriched_actions.append(
                    {
                        **act,
                        "params": _enrich_action_params_schema(act_def, act.get("params")),
                        "display_label": act_labels.get(act["name"]) or act["name"],
                        "touched_object_types": (
                            list(act_def.touched_object_types) if act_def is not None else []
                        ),
                    }
                )

            enriched_functions = []
            for fn_meta in behavior["functions"]:
                fn_obj = self.runtime.spec.functions.get(fn_meta["name"])
                enriched_functions.append(
                    {
                        **fn_meta,
                        "display_label": fn_labels.get(fn_meta["name"]) or fn_meta["name"],
                        "params_schema": (
                            fn_obj.params.model_json_schema() if fn_obj is not None else {}
                        ),
                    }
                )

            invariants = self._collect_invariants(display)

            role_labels = display.get("roles") or {}
            roles_out = [
                {
                    **r_item,
                    "display_label": str(role_labels.get(r_item["name"]) or r_item["name"]),
                }
                for r_item in behavior["roles"]
            ]

            return {
                "ok": True,
                "object_types": enriched_types,
                "interfaces": tbox["interfaces"],
                "object_properties": tbox["object_properties"],
                "actions": enriched_actions,
                "functions": enriched_functions,
                "automations": behavior["automations"],
                "roles": roles_out,
                "invariants": invariants,
            }

    def _build_blueprint_from_spec(
        self,
        target_spec: Any,
        actor: Actor,
        *,
        draft_overlay: Any | None = None,
    ) -> dict[str, Any]:
        display = _merge_display(_load_base_display(), target_spec.display or {})
        obj_labels = display.get("objects") or {}
        field_labels = display.get("fields") or {}
        field_overrides = display.get("field_overrides") or {}
        act_labels = display.get("actions") or {}
        ef_labels = display.get("edit_functions") or {}
        fn_labels = display.get("functions") or {}
        link_labels = display.get("links") or display.get("object_properties") or {}
        card_labels = display.get("cardinalities") or {
            "many-to-one": "N:1",
            "one-to-many": "1:N",
            "many-to-many": "M:N",
            "one-to-one": "1:1",
        }

        bp, spec_name, spec_version, bp_fp = self._export_runtime_blueprint(
            display, spec_override=target_spec
        )
        bp_actions = {act_bp.name: act_bp for act_bp in bp.actions}
        bp_ot_map = {ot_bp.name: ot_bp for ot_bp in bp.object_types}
        bp_rel_map = {
            (ot_bp.name, rel.field): rel
            for ot_bp in bp.object_types
            for rel in ot_bp.relations
        }

        draft_added_types: set[str] = set()
        draft_modified_types: set[str] = set()
        draft_added_links: set[tuple[str, str]] = set()
        draft_added_actions: set[str] = set()
        draft_modified_actions: set[str] = set()
        draft_added_invs: set[str] = set()
        if draft_overlay is not None:
            for ot_bp in (*draft_overlay.add_object_types, *draft_overlay.derive_object_types):
                draft_added_types.add(ot_bp.name)
                for rel in ot_bp.relations:
                    draft_added_links.add((ot_bp.name, rel.field))
            draft_modified_types = (
                set(draft_overlay.add_fields.keys())
                | set(draft_overlay.add_relations.keys())
                | set(draft_overlay.update_transitions.keys())
            )
            for ot_n, rels in draft_overlay.add_relations.items():
                for rel in rels:
                    draft_added_links.add((ot_n, rel.field))
            draft_added_actions = {a.name for a in draft_overlay.add_actions}
            draft_modified_actions = (
                {a.name for a in draft_overlay.update_actions}
                | set(draft_overlay.add_action_preconditions.keys())
                | set(draft_overlay.restrict_allowed_roles.keys())
                | set(draft_overlay.update_revert_roles.keys())
            )
            draft_added_invs = {inv.name for inv in draft_overlay.add_invariants}

        scoped_tbox = describe_tbox(target_spec, actor=actor)
        scoped_type_names = {ot["name"] for ot in scoped_tbox["object_types"]}
        tbox = describe_tbox(target_spec)
        scoped_behavior = describe_behavior(target_spec, actor=actor)
        scoped_action_names = {a["name"] for a in scoped_behavior["actions"]}

        devices_by_type, device_synced_types = self._describe_devices_by_object()
        pk_to_type = {
            str(cls.primary_key_name()): name
            for name, cls in target_spec.object_types.items()
        }

        actions_out: list[dict[str, Any]] = []
        for act_def in sorted(target_spec.actions.values(), key=lambda a: a.name):
            aname = act_def.name
            touched = list(act_def.touched_object_types or ())
            if not touched and act_def.params is not None:
                inferred: list[str] = []
                for pname in getattr(act_def.params, "model_fields", {}):
                    mapped = pk_to_type.get(pname)
                    if mapped and mapped not in inferred:
                        inferred.append(mapped)
                touched = inferred

            act_status = (
                "draft_added"
                if aname in draft_added_actions
                else "draft_modified"
                if aname in draft_modified_actions
                else "base"
            )
            actions_out.append(
                {
                    "name": aname,
                    "display_label": str(act_labels.get(aname) or aname),
                    "description": str(act_def.description or ""),
                    "implementation_kind": str(act_def.implementation_kind),
                    "edit_function_name": act_def.edit_function,
                    "allowed_roles": list(act_def.allowed_roles),
                    "in_role_scope": aname in scoped_action_names,
                    "touched_object_types": touched,
                    "params_schema": _enrich_action_params_schema(act_def),
                    "rule_summary": None,
                    "contract": None,
                    "autonomy_mode": self._resolve_action_autonomy_label(aname, actor),
                    "draft_status": act_status,
                }
            )

        edit_functions_out: list[dict[str, Any]] = []
        for ef in sorted(target_spec.edit_functions.values(), key=lambda e: e.name):
            bound_actions = [
                a["name"]
                for a in actions_out
                if a["edit_function_name"] == ef.name
            ]
            ef_touched = list(ef.touched_object_types or ())
            if not ef_touched:
                seen_ef: list[str] = []
                for bname in bound_actions:
                    bact = next((x for x in actions_out if x["name"] == bname), None)
                    if bact:
                        for ot_t in bact["touched_object_types"]:
                            if ot_t not in seen_ef:
                                seen_ef.append(ot_t)
                ef_touched = seen_ef
            edit_functions_out.append(
                {
                    "name": ef.name,
                    "display_label": str(
                        ef_labels.get(ef.name) or act_labels.get(ef.name) or ef.name
                    ),
                    "description": str(ef.description or ""),
                    "touched_object_types": ef_touched,
                    "bound_actions": bound_actions,
                    "params_schema": (
                        ef.params.model_json_schema() if ef.params is not None else {}
                    ),
                }
            )

        functions_out: list[dict[str, Any]] = []
        for fn_def in sorted(target_spec.functions.values(), key=lambda f: f.name):
            functions_out.append(
                {
                    "name": fn_def.name,
                    "display_label": str(fn_labels.get(fn_def.name) or fn_def.name),
                    "description": str(fn_def.description or ""),
                    "read_only": bool(fn_def.read_only),
                    "params_schema": (
                        fn_def.params.model_json_schema()
                        if fn_def.params is not None
                        else {}
                    ),
                }
            )

        object_types_out: list[dict[str, Any]] = []
        base_doc = str(
            getattr(
                next(iter(target_spec.object_types.values())).__mro__[-3],
                "__doc__",
                "",
            )
            or ""
        ) if target_spec.object_types else ""

        for ot in sorted(tbox["object_types"], key=lambda o: str(o["name"])):
            ot_name = str(ot["name"])
            tdef = target_spec.get_object_type_def(ot_name)
            cls = tdef.model_cls
            if ot_name in self.runtime.spec.object_types:
                live_cls = self.runtime.spec.get_object_type(ot_name)
                visible_count = len(self.runtime.query_objects(live_cls, actor))
            else:
                visible_count = 0
            status_field = tdef.status_field
            initial_statuses = [
                str(s) for s in (tdef.initial_statuses or ())
            ]
            raw_transitions = tdef.transitions
            transitions: dict[str, list[str]] = {
                str(k): [str(dst) for dst in v]
                for k, v in raw_transitions.items()
            }
            terminal_statuses: list[str] = []
            if transitions:
                ordered_states: list[str] = []
                for st in initial_statuses:
                    if st not in ordered_states:
                        ordered_states.append(st)
                for src_s, dst_list in transitions.items():
                    if src_s not in ordered_states:
                        ordered_states.append(src_s)
                    for dst_s in dst_list:
                        if dst_s not in ordered_states:
                            ordered_states.append(dst_s)
                terminal_statuses = [
                    st
                    for st in ordered_states
                    if len(transitions.get(st, ())) == 0
                ]

            cls_doc = str(getattr(cls, "__doc__", "") or "").strip()
            clean_doc = ""
            if cls_doc and cls_doc != base_doc.strip():
                clean_doc = cls_doc.splitlines()[0].strip()

            owned_set = set(ot.get("owned_fields") or ())
            fully_owned = cls.is_fully_owned()
            type_is_synced = (
                ot_name in device_synced_types or cls.is_read_only_source()
            ) and not fully_owned

            fields_out: list[dict[str, Any]] = []
            for fld in ot["fields"]:
                fname = str(fld["name"])
                flabel = str(
                    field_overrides.get(f"{ot_name}.{fname}")
                    or field_labels.get(fname)
                    or fname
                )
                is_overlay_ext = (
                    (not fully_owned and fname in owned_set)
                    or fname.startswith("x_")
                )
                if is_overlay_ext:
                    ownership = "overlay_extension"
                elif type_is_synced:
                    ownership = "external_synced"
                else:
                    ownership = "ontology_owned"

                f_entry = {
                    "name": fname,
                    "display_label": flabel,
                    "type": str(fld.get("type", "Any")),
                    "required": bool(fld.get("required", False)),
                    "is_primary_key": fname == str(ot["primary_key"]),
                    "is_status_field": bool(status_field and fname == status_field),
                    "ownership": ownership,
                }
                if fld.get("value_type"):
                    f_entry["value_type"] = str(fld["value_type"])
                    f_entry["multiple"] = bool(fld.get("multiple", False))
                fields_out.append(f_entry)

            ot_status = (
                "draft_added"
                if ot_name in draft_added_types
                else "draft_modified"
                if ot_name in draft_modified_types
                else "base"
            )
            arch_name = next(
                (sc for sc in tdef.superclasses if sc in target_spec.abstract_type_defs),
                None,
            )
            object_types_out.append(
                {
                    "name": ot_name,
                    "display_label": str(obj_labels.get(ot_name) or ot_name),
                    "description": clean_doc,
                    "extends": bp_ot_map[ot_name].extends if ot_name in bp_ot_map else None,
                    "superclasses": list(tdef.superclasses),
                    "append_only": bool(tdef.append_only),
                    "archetype": arch_name,
                    "archetype_label": str(obj_labels.get(arch_name) or arch_name) if arch_name else "",
                    "primary_key": str(ot["primary_key"]),
                    "title_field": bp_ot_map[ot_name].title_field if ot_name in bp_ot_map else ot.get("title_field"),
                    "status_field": status_field,
                    "initial_statuses": initial_statuses,
                    "transitions": transitions,
                    "terminal_statuses": terminal_statuses,
                    "fields": fields_out,
                    "attached_devices": list(devices_by_type.get(ot_name, [])),
                    "touched_by_actions": [
                        a["name"]
                        for a in actions_out
                        if ot_name in a["touched_object_types"]
                    ],
                    "in_role_scope": ot_name in scoped_type_names,
                    "visible_count": visible_count,
                    "draft_status": ot_status,
                }
            )

        links_out: list[dict[str, Any]] = []
        for prop in sorted(
            tbox["object_properties"],
            key=lambda p: (str(p.get("domain", "")), str(p.get("field", ""))),
        ):
            pname = str(prop.get("name", ""))
            fname = str(prop.get("field", ""))
            card = str(prop.get("cardinality", "many-to-one"))
            src_name = str(prop.get("domain", ""))
            raw_label = (
                link_labels.get(pname)
                or field_overrides.get(pname)
                or field_overrides.get(f"{src_name}.{fname}")
                or field_labels.get(fname)
                or fname
                or pname
            )
            rel_meta = bp_rel_map.get((src_name, fname))
            lnk_status = (
                "draft_added"
                if (src_name, fname) in draft_added_links
                else "base"
            )
            links_out.append(
                {
                    "name": pname,
                    "field": fname,
                    "display_label": str(raw_label),
                    "source": src_name,
                    "target": str(prop.get("range", "")),
                    "cardinality": card,
                    "cardinality_label": str(card_labels.get(card, card)),
                    "min_cardinality": int(rel_meta.min_cardinality) if rel_meta is not None else 0,
                    "max_cardinality": rel_meta.max_cardinality if rel_meta is not None else None,
                    "required": bool(rel_meta.required) if rel_meta is not None else False,
                    "composition": bool(prop.get("composition", False)) or bool(getattr(rel_meta, "composition", False)),
                    "inverse_name": prop.get("inverse_name"),
                    "description": str(prop.get("description") or ""),
                    "draft_status": lnk_status,
                }
            )

        invariants_out = [
            {
                **inv,
                "draft_status": (
                    "draft_added"
                    if inv["name"] in draft_added_invs
                    else "base"
                ),
            }
            for inv in self._collect_invariants(display, spec_override=target_spec)
        ]
        rule_count = sum(
            1 for a in actions_out if a["implementation_kind"] == "rule"
        )
        ef_action_count = sum(
            1 for a in actions_out if a["implementation_kind"] == "edit_function"
        )
        fsm_object_count = sum(
            1 for o in object_types_out if o["transitions"]
        )

        role_labels = display.get("roles") or {}
        roles_out = [
            {
                "name": rb.name,
                "display_label": str(role_labels.get(rb.name) or rb.display_label or rb.name),
                "description": rb.description,
                "kind": rb.kind,
                "accepts_external": bool(rb.accepts_external),
                "allowed_target_roles": list(rb.allowed_target_roles),
            }
            for rb in bp.role_defs
        ]

        value_types_out = [
            {
                "name": vt.name,
                "display_label": vt.display_label,
                "description": vt.description,
                "nested_value_types": list(vt.nested_value_types),
                "fields": [
                    {
                        "name": vf.name,
                        "display_label": str(
                            field_overrides.get(f"{vt.name}.{vf.name}")
                            or field_labels.get(vf.name)
                            or vf.name
                        ),
                        "type": vf.field_type,
                        "required": bool(vf.required),
                        **({"value_type": vf.value_type, "multiple": bool(vf.multiple)} if vf.value_type else {}),
                    }
                    for vf in vt.fields
                ],
            }
            for vt in bp.value_types
        ]

        return {
            "ok": True,
            "spec_name": spec_name,
            "spec_version": spec_version,
            "blueprint_fingerprint": bp_fp,
            "summary": {
                "object_type_count": len(object_types_out),
                "link_count": len(links_out),
                "action_count": len(actions_out),
                "rule_action_count": rule_count,
                "edit_function_action_count": ef_action_count,
                "edit_function_count": len(edit_functions_out),
                "function_count": len(functions_out),
                "invariant_count": len(invariants_out),
                "fsm_object_count": fsm_object_count,
            },
            "roles": roles_out,
            "value_types": value_types_out,
            "object_types": object_types_out,
            "disjoint_types": [[a, b] for a, b in bp.disjoint_types],
            "links": links_out,
            "actions": actions_out,
            "edit_functions": edit_functions_out,
            "functions": functions_out,
            "invariants": invariants_out,
        }

    def get_blueprint(self, actor: Actor) -> dict[str, Any]:
        with self._lock:
            return self._build_blueprint_from_spec(self.runtime.spec, actor)

    @staticmethod
    def _compute_static_health_unlocked(
        target_spec: Any,
        blueprint_fingerprint: str,
        display: Mapping[str, Any],
        *,
        ops: Sequence[Mapping[str, Any]] = (),
    ) -> dict[str, Any]:
        """Deterministic static health check over an OntologySpec."""
        t0 = time.perf_counter()
        obj_labels = display.get("objects") or {}
        ot_map = dict(target_spec.object_types)
        declared_roles = set(target_spec.roles.keys())

        def _resolve_parent_name(cur_name: str, cur_cls: type[Any]) -> str | None:
            ext = getattr(cur_cls, "__extends_type__", None)
            if ext and ext != cur_name:
                return str(ext)
            for base in cur_cls.__mro__[1:]:
                if base.__name__ in ot_map and base.__name__ != cur_name:
                    return base.__name__
            return None

        # 1) Inheritance acyclicity & parent validity
        inh_issues: list[dict[str, Any]] = []
        for ot_name, cls in sorted(ot_map.items()):
            seen: set[str] = {ot_name}
            cur = _resolve_parent_name(ot_name, cls)
            while cur:
                if cur in seen:
                    inh_issues.append(
                        {
                            "target": ot_name,
                            "code": "INHERITANCE_CYCLE",
                            "detail": f"{ot_name} inheritance chain contains cycle at {cur}",
                        }
                    )
                    break
                seen.add(cur)
                if cur not in ot_map:
                    inh_issues.append(
                        {
                            "target": ot_name,
                            "code": "UNKNOWN_PARENT_TYPE",
                            "detail": f"{ot_name} references unregistered parent {cur}",
                        }
                    )
                    break
                cur = _resolve_parent_name(cur, ot_map[cur])

        # 2) Subtype LSP monotonicity
        lsp_issues: list[dict[str, Any]] = []
        for ot_name, cls in sorted(ot_map.items()):
            parent_name = _resolve_parent_name(ot_name, cls)
            parent_cls = ot_map.get(parent_name) if parent_name else None
            if parent_cls is None:
                continue
            if cls.primary_key_name() != parent_cls.primary_key_name():
                lsp_issues.append(
                    {
                        "target": ot_name,
                        "code": "LSP_PRIMARY_KEY_MISMATCH",
                        "detail": f"{ot_name} pk={cls.primary_key_name()!r} != parent {parent_cls.__name__} pk={parent_cls.primary_key_name()!r}",
                    }
                )
            missing_fields = set(parent_cls.model_fields.keys()) - set(cls.model_fields.keys())
            if missing_fields:
                lsp_issues.append(
                    {
                        "target": ot_name,
                        "code": "LSP_DROPPED_FIELDS",
                        "detail": f"{ot_name} dropped parent fields: {sorted(missing_fields)}",
                    }
                )
            p_def = target_spec.get_object_type_def(parent_cls.__name__)
            c_def = target_spec.get_object_type_def(ot_name)
            p_nn = set(p_def.non_negative_fields)
            c_nn = set(c_def.non_negative_fields)
            if not p_nn.issubset(c_nn):
                lsp_issues.append(
                    {
                        "target": ot_name,
                        "code": "LSP_RELAXED_NON_NEGATIVE",
                        "detail": f"{ot_name} relaxed non-negative fields: {sorted(p_nn - c_nn)}",
                    }
                )
            p_trans = p_def.transitions
            c_trans = c_def.transitions
            if p_trans and c_trans:
                for src_st, dsts in c_trans.items():
                    if src_st not in p_trans:
                        lsp_issues.append(
                            {
                                "target": ot_name,
                                "code": "LSP_WIDENED_FSM_STATE",
                                "detail": f"{ot_name} introduced FSM state {src_st!r} absent from {parent_cls.__name__}",
                            }
                        )
                    else:
                        extra_dsts = set(dsts) - set(p_trans[src_st])
                        if extra_dsts:
                            lsp_issues.append(
                                {
                                    "target": ot_name,
                                    "code": "LSP_WIDENED_FSM_EDGE",
                                    "detail": f"{ot_name} widened transitions from {src_st!r}: {sorted(extra_dsts)}",
                                }
                            )

        # 3) Semantic relation (ObjectProperty FK) target integrity
        rel_issues: list[dict[str, Any]] = []
        relation_count = 0
        tbox = describe_tbox(target_spec)
        for ot_desc in tbox.get("object_types", ()):
            ot_name = ot_desc["name"]
            for rel in ot_desc.get("relations", ()):
                relation_count += 1
                target_type = rel.get("target_type")
                if target_type and target_type not in ot_map and target_type not in target_spec.abstract_types:
                    rel_issues.append(
                        {
                            "target": f"{ot_name}.{rel.get('field')}",
                            "code": "UNKNOWN_RELATION_TARGET",
                            "detail": f"{ot_name}.{rel.get('field')} points to unknown type {target_type!r}",
                        }
                    )

        # 4) FSM completeness & BFS terminal reachability
        fsm_issues: list[dict[str, Any]] = []
        fsm_checked = 0
        fsm_live = 0
        fsm_details: list[dict[str, Any]] = []
        for ot_name, cls in sorted(ot_map.items()):
            tdef = target_spec.get_object_type_def(ot_name)
            transitions = tdef.transitions
            if not transitions:
                continue
            fsm_checked += 1
            all_states = set(transitions.keys())
            inits = tuple(tdef.initial_statuses or ())
            if not inits:
                st_field = tdef.status_field
                if st_field and st_field in cls.model_fields and isinstance(cls.model_fields[st_field].default, str):
                    inits = (cls.model_fields[st_field].default,)
            terminals = sorted(st for st, nxts in transitions.items() if not nxts)
            ot_problems: list[str] = []

            for st, nxts in transitions.items():
                for nxt in nxts:
                    if nxt not in all_states:
                        ot_problems.append(f"transition {st!r}->{nxt!r} targets undeclared state")

            for ini in inits:
                if ini not in all_states:
                    ot_problems.append(f"initial status {ini!r} not in transitions")

            reachable: set[str] = set()
            queue: list[str] = [s for s in inits if s in all_states]
            while queue:
                cur = queue.pop(0)
                if cur in reachable:
                    continue
                reachable.add(cur)
                for nxt in transitions.get(cur, ()):
                    if nxt in all_states and nxt not in reachable:
                        queue.append(nxt)

            parent_name = _resolve_parent_name(ot_name, cls)
            parent_states = (
                set(target_spec.get_object_type_def(parent_name).transitions.keys())
                if parent_name and parent_name in ot_map
                else set()
            )
            orphans = (
                sorted(s for s in (all_states - reachable) if s not in parent_states)
                if inits
                else []
            )
            if orphans:
                ot_problems.append(f"unreachable states: {orphans}")

            if terminals:
                can_finish: set[str] = set(terminals)
                changed = True
                while changed:
                    changed = False
                    for st, nxts in transitions.items():
                        if st not in can_finish and any(n in can_finish for n in nxts):
                            can_finish.add(st)
                            changed = True
                traps = sorted(s for s in reachable if s not in can_finish)
                if traps:
                    ot_problems.append(f"dead-end trap states cannot reach terminal {terminals}: {traps}")

            if ot_problems:
                fsm_issues.append(
                    {
                        "target": ot_name,
                        "display_label": obj_labels.get(ot_name) or ot_name,
                        "code": "FSM_INTEGRITY_ISSUE",
                        "detail": "; ".join(ot_problems),
                    }
                )
            else:
                fsm_live += 1
            fsm_details.append(
                {
                    "object_type": ot_name,
                    "display_label": obj_labels.get(ot_name) or ot_name,
                    "initial_statuses": list(inits),
                    "terminal_statuses": terminals,
                    "state_count": len(all_states),
                    "status": "PASS" if not ot_problems else "FAIL",
                    "detail": "; ".join(ot_problems) if ot_problems else f"{len(all_states)} 状态可达终态 {terminals or ['cycle']}",
                }
            )

        # 5) Action / EditFunction / Function / Role binding integrity + external role boundary
        binding_issues: list[dict[str, Any]] = []
        wi_ops = allowed_work_item_inbox_ops(target_spec)
        for act_name, act_def in sorted(target_spec.actions.items()):
            if declared_roles and act_def.allowed_roles:
                unknown_r = sorted(set(act_def.allowed_roles) - declared_roles)
                if unknown_r:
                    binding_issues.append(
                        {
                            "target": act_name,
                            "code": "UNKNOWN_ACTION_ROLE",
                            "detail": f"action {act_name!r} allows undeclared roles {unknown_r}",
                        }
                    )
            if act_name not in wi_ops and act_def.allowed_roles:
                ext_listed = sorted(
                    r
                    for r in act_def.allowed_roles
                    if target_spec.roles.get(r) is not None and target_spec.roles[r].kind == "external"
                )
                if ext_listed:
                    binding_issues.append(
                        {
                            "target": act_name,
                            "code": "EXTERNAL_ROLE_DIRECT_MUTATION_FORBIDDEN",
                            "detail": (
                                f"non-WorkItem action {act_name!r} explicitly allows external roles {ext_listed}; "
                                "external roles may only invoke RoleInbox WorkItem operations"
                            ),
                        }
                    )
            if act_def.implementation_kind == "edit_function":
                if not act_def.edit_function or act_def.edit_function not in target_spec.edit_functions:
                    binding_issues.append(
                        {
                            "target": act_name,
                            "code": "MISSING_EDIT_FUNCTION",
                            "detail": f"action {act_name!r} missing registered edit_function {act_def.edit_function!r}",
                        }
                    )
            for t_ot in act_def.touched_object_types or ():
                if t_ot not in ot_map and t_ot not in target_spec.abstract_types:
                    binding_issues.append(
                        {
                            "target": act_name,
                            "code": "UNKNOWN_TOUCHED_TYPE",
                            "detail": f"action {act_name!r} touches unknown object type {t_ot!r}",
                        }
                    )
        for fn_name, fn_def in sorted(target_spec.functions.items()):
            if not fn_def.read_only:
                binding_issues.append(
                    {
                        "target": fn_name,
                        "code": "NON_READONLY_FUNCTION",
                        "detail": f"function {fn_name!r} must be read_only=True",
                    }
                )

        checks = [
            {
                "id": "inheritance_acyclic",
                "label": "继承体系无环性校验",
                "status": "PASS" if not inh_issues else "FAIL",
                "detail": (
                    f"{len(ot_map)} 类实体继承链无环且父类定义完备"
                    if not inh_issues
                    else f"发现 {len(inh_issues)} 项继承结构异常"
                ),
                "issues": inh_issues,
            },
            {
                "id": "lsp_monotonicity",
                "label": "子类 Liskov 单调契约校验",
                "status": "PASS" if not lsp_issues else "FAIL",
                "detail": (
                    "全部派生子类严格继承主键、必填字段、非负约束与状态机子集"
                    if not lsp_issues
                    else f"发现 {len(lsp_issues)} 项 LSP 破坏"
                ),
                "issues": lsp_issues,
            },
            {
                "id": "relation_targets",
                "label": "语义外键引用完整性",
                "status": "PASS" if not rel_issues else "FAIL",
                "detail": (
                    f"{relation_count} 条结构化语义外键均指向已注册实体类型"
                    if not rel_issues
                    else f"发现 {len(rel_issues)} 条悬空外键"
                ),
                "issues": rel_issues,
            },
            {
                "id": "fsm_liveness",
                "label": "状态机完备性与 BFS 终态可达",
                "status": "PASS" if not fsm_issues else "FAIL",
                "detail": (
                    f"{fsm_live}/{fsm_checked} 个状态机初态可达终态且无孤立/陷阱状态"
                    if not fsm_issues
                    else f"{len(fsm_issues)} 个状态机存在不可达或死胡同状态"
                ),
                "issues": fsm_issues,
            },
            {
                "id": "action_bindings",
                "label": "动作角色、原语与只读函数绑定校验",
                "status": "PASS" if not binding_issues else "FAIL",
                "detail": (
                    f"{len(target_spec.actions)} 项治理动作、{len(target_spec.edit_functions)} 个写入原语与 {len(target_spec.functions)} 个只读函数绑定有效"
                    if not binding_issues
                    else f"发现 {len(binding_issues)} 项动作/角色绑定异常"
                ),
                "issues": binding_issues,
            },
        ]
        failed_checks = sum(1 for c in checks if c["status"] != "PASS")

        # Advisory warning check: guard-vs-masking visibility / oracle side-channel conflict
        advisory_warnings: list[dict[str, Any]] = []
        ops_list = list(ops or ())
        latest_act_ops: dict[str, Mapping[str, Any]] = {}
        for op_entry in ops_list:
            op_kind = str(op_entry.get("op") or "")
            if op_kind in ("add_transition_action", "add_update_action"):
                an = str(op_entry.get("action_name") or "").strip()
                if an:
                    latest_act_ops[an] = op_entry
            elif op_kind == "remove_action":
                an = str(op_entry.get("action_name") or op_entry.get("name") or "").strip()
                latest_act_ops.pop(an, None)

        disp_roles = dict((display or {}).get("roles") or {})
        disp_actions = dict((display or {}).get("actions") or {})
        disp_fields = dict((display or {}).get("fields") or {})
        disp_f_over = dict((display or {}).get("field_overrides") or {})
        for act_name, op_entry in sorted(latest_act_ops.items()):
            act_def = target_spec.actions.get(act_name)
            if act_def is None:
                continue
            ot_name = str(op_entry.get("object_type") or "")
            if ot_name not in ot_map:
                continue
            masked_map = target_spec.get_object_type_def(ot_name).masked_fields
            if not masked_map:
                continue
            act_roles = tuple(act_def.allowed_roles or ()) or tuple(
                rn for rn, rd in target_spec.roles.items() if rd.kind == "internal" and rn != "admin"
            )
            for gd in op_entry.get("guards") or ():
                if not isinstance(gd, Mapping):
                    continue
                gkind = str(gd.get("kind") or "")
                if gkind not in ("field_threshold", "field_non_empty"):
                    continue
                gfld = str(gd.get("field") or "").strip()
                if not gfld or gfld not in masked_map:
                    continue
                masked_allowed = set(masked_map.get(gfld) or ())
                bypass = set(gd.get("bypass_roles") or ())
                for rn in act_roles:
                    if rn in ("admin", "system") or rn in bypass:
                        continue
                    if rn not in masked_allowed:
                        r_zh = str(disp_roles.get(rn) or rn)
                        a_zh = str(disp_actions.get(act_name) or op_entry.get("label_zh") or act_name)
                        f_zh = str(disp_f_over.get(f"{ot_name}.{gfld}") or disp_fields.get(gfld) or gfld)
                        advisory_warnings.append(
                            {
                                "code": "GUARD_MASKING_ORACLE_CONFLICT",
                                "severity": "WARN",
                                "object_type": ot_name,
                                "action_name": act_name,
                                "role": rn,
                                "field": gfld,
                                "detail": (
                                    f"岗位「{r_zh}」有权执行「{a_zh}」并受字段「{f_zh}」门禁约束，"
                                    f"但「{f_zh}」对该岗位处于保密脱敏状态——既导致经办人看不到判定依据，"
                                    "也可借预演/提交门禁旁路探测保密数值。"
                                ),
                                "remediation_zh": (
                                    f"建议将「{f_zh}」的明文权限开放给「{r_zh}」，"
                                    f"或将「{a_zh}」收归可见该字段明文的岗位执行。"
                                ),
                            }
                        )

        disp_statuses = dict((display or {}).get("statuses") or {})
        for ot_name, cls in sorted(ot_map.items()):
            if ot_name == "WorkItem":
                continue
            tdef = target_spec.get_object_type_def(ot_name)
            ot_trans = tdef.transitions
            ot_inits = tdef.initial_statuses or ()
            seen_sts: list[str] = []
            for st in ot_inits:
                if st and str(st) not in seen_sts:
                    seen_sts.append(str(st))
            for src, dsts in ot_trans.items():
                if src and str(src) not in seen_sts:
                    seen_sts.append(str(src))
                for dst in dsts or ():
                    if dst and str(dst) not in seen_sts:
                        seen_sts.append(str(dst))
            raw_ascii_sts = [
                st
                for st in seen_sts
                if st.isascii()
                and any(ch.isalpha() for ch in st)
                and not (disp_statuses.get(st) and not str(disp_statuses[st]).isascii())
            ]
            if raw_ascii_sts:
                advisory_warnings.append(
                    {
                        "code": "UNTRANSLATED_ASCII_STATUS",
                        "severity": "WARN",
                        "object_type": ot_name,
                        "statuses": raw_ascii_sts,
                        "detail": (
                            f"对象「{ot_name}」存在未配置中文名称的英文状态码（{', '.join(raw_ascii_sts)}），"
                            "业务人员在流转图与台账中可能难以直观理解。"
                        ),
                        "remediation_zh": (
                            "建议在 add_object_type 中直接使用清晰中文状态名，或调用 "
                            "set_display_label(category='statuses', key=..., label_zh=...) 补齐中文显示名。"
                        ),
                    }
                )

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        total_invariants = len(target_spec.invariants) + len(target_spec.transition_invariants)
        return {
            "ok": True,
            "cached": False,
            "verdict": "HEALTHY" if failed_checks == 0 else "ISSUES_FOUND",
            "elapsed_ms": elapsed_ms,
            "blueprint_fingerprint": blueprint_fingerprint,
            "summary": {
                "total_checks": len(checks),
                "passed_checks": len(checks) - failed_checks,
                "failed_checks": failed_checks,
                "warning_count": len(advisory_warnings),
                "total_classes": len(ot_map),
                "fsm_checked_count": fsm_checked,
                "fsm_live_count": fsm_live,
                "total_actions": len(target_spec.actions),
                "total_relations": relation_count,
                "total_invariants": total_invariants,
            },
            "checks": checks,
            "advisory_warnings": advisory_warnings,
            "fsm_details": fsm_details,
        }

    def run_static_check(
        self,
        actor: Actor,
        *,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        del actor  # Authenticated by _resolve_actor before entry
        with self._lock:
            display = self._merged_display()
            _, _, _, bp_fp = self._export_runtime_blueprint(display)
            if not force_refresh and bp_fp in self._static_check_cache:
                cached_payload = copy.deepcopy(self._static_check_cache[bp_fp])
                cached_payload["cached"] = True
                return cached_payload
            ws_ops = (
                self.builder_workspace.list_ops()
                if getattr(self, "builder_workspace", None) is not None
                else ()
            )
            result = self._compute_static_health_unlocked(
                self.runtime.spec, bp_fp, display, ops=ws_ops
            )
            self._static_check_cache[bp_fp] = copy.deepcopy(result)
            return result

    def list_objects(
        self,
        object_type: str,
        actor: Actor,
        *,
        status: str | None = None,
        q: str | None = None,
        runtime_override: OntologyRuntime | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            rt = runtime_override or self.runtime
            cls = rt.spec.get_object_type(object_type)
            objs = rt.query_objects(cls, actor)
            items = [self._serialize_instance(rt, cls, obj) for obj in objs]
            if status:
                s_val = status.strip()
                st_field = rt.spec.get_object_type_def(cls).status_field or "status"
                items = [
                    it
                    for it in items
                    if str(it["properties"].get(st_field, ""))
                    == s_val
                ]
            if q:
                needle = q.strip().lower()
                items = [
                    it
                    for it in items
                    if needle in it["object_id"].lower()
                    or needle in str(it["title"]).lower()
                    or needle in json.dumps(it["properties"], ensure_ascii=False).lower()
                ]
            display = self._merged_display()
            return {
                "ok": True,
                "object_type": cls.__name__,
                "display_label": (display.get("objects") or {}).get(cls.__name__) or cls.__name__,
                "primary_key": cls.primary_key_name(),
                "count": len(items),
                "items": items,
                "objects": items,
            }

    def get_single_object(
        self,
        object_type: str,
        object_id: str,
        actor: Actor,
    ) -> dict[str, Any]:
        with self._lock:
            cls = self.runtime.spec.get_object_type(object_type)
            obj = self.runtime.get_object(cls, object_id, actor)
            return {
                "ok": True,
                "item": self._serialize_instance(self.runtime, cls, obj),
            }

    def _total_degree(self, ot: str, oid: str) -> int:
        row = self.runtime.connection.execute(
            "SELECT COUNT(*) AS n FROM ontology_links "
            "WHERE (source_type = ? AND source_id = ?) OR (target_type = ? AND target_id = ?)",
            (ot, oid, ot, oid),
        ).fetchone()
        return int(row["n"]) if row is not None else 0

    def _neighbor_edges(
        self,
        ot: str,
        oid: str,
        actor: Actor,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Collect 1-hop prerequisite (upstream) & follow-up (downstream) links strictly via RLS."""
        upstream: list[dict[str, Any]] = []
        downstream: list[dict[str, Any]] = []
        out_rows = self.runtime.connection.execute(
            "SELECT link_type, target_type, target_id FROM ontology_links "
            "WHERE source_type = ? AND source_id = ? ORDER BY link_type, target_type, target_id",
            (ot, oid),
        ).fetchall()
        for r in out_rows:
            t_type, t_id, l_type = str(r["target_type"]), str(r["target_id"]), str(r["link_type"])
            loaded = self.runtime.load_object(t_type, t_id)
            if loaded is None or not actor.has_access(loaded.security_tags):
                continue
            upstream.append(
                {
                    "direction": "upstream",
                    "link_type": l_type,
                    "source_type": ot,
                    "source_id": oid,
                    "target_type": t_type,
                    "target_id": t_id,
                    "peer_type": t_type,
                    "peer_id": t_id,
                }
            )

        in_rows = self.runtime.connection.execute(
            "SELECT link_type, source_type, source_id FROM ontology_links "
            "WHERE target_type = ? AND target_id = ? ORDER BY link_type, source_type, source_id",
            (ot, oid),
        ).fetchall()
        for r in in_rows:
            s_type, s_id, l_type = str(r["source_type"]), str(r["source_id"]), str(r["link_type"])
            loaded = self.runtime.load_object(s_type, s_id)
            if loaded is None or not actor.has_access(loaded.security_tags):
                continue
            downstream.append(
                {
                    "direction": "downstream",
                    "link_type": l_type,
                    "source_type": s_type,
                    "source_id": s_id,
                    "target_type": ot,
                    "target_id": oid,
                    "peer_type": s_type,
                    "peer_id": s_id,
                }
            )
        return upstream, downstream

    def get_object_lineage(
        self,
        object_type: str,
        object_id: str,
        actor: Actor,
    ) -> dict[str, Any]:
        with self._lock:
            root_cls = self.runtime.spec.get_object_type(object_type)
            root_obj = self.runtime.get_object(root_cls, object_id, actor)
            display = self._merged_display()
            obj_labels = display.get("objects") or {}

            nodes: dict[tuple[str, str], dict[str, Any]] = {}
            edges: list[dict[str, Any]] = []
            seen_edges: set[tuple[str, str, str, str, str]] = set()

            def _ensure_node(t_name: str, o_id: str, hop: int, rel_dir: str) -> None:
                key = (t_name, o_id)
                if key in nodes:
                    return
                cls = self.runtime.spec.get_object_type(t_name)
                obj = self.runtime.get_object(cls, o_id, actor)
                serialized = self._serialize_instance(self.runtime, cls, obj)
                nodes[key] = {
                    **serialized,
                    "display_label": obj_labels.get(t_name) or t_name,
                    "hop": hop,
                    "relation": rel_dir,
                }

            def _add_edge(edge: Mapping[str, Any]) -> None:
                sig = (
                    str(edge["link_type"]),
                    str(edge["source_type"]),
                    str(edge["source_id"]),
                    str(edge["target_type"]),
                    str(edge["target_id"]),
                )
                if sig in seen_edges:
                    return
                seen_edges.add(sig)
                edges.append(dict(edge))

            root_pk = root_obj.primary_key_value()
            _ensure_node(root_cls.__name__, root_pk, 0, "root")

            # Expand 2 hops upstream & downstream within RLS, skipping fan-out across high-degree hubs
            _HUB_DEGREE_LIMIT = 6
            frontier: list[tuple[str, str, int, str]] = [
                (root_cls.__name__, root_pk, 0, "root")
            ]
            visited_expand: set[tuple[str, str]] = set()
            while frontier:
                cur_type, cur_id, cur_hop, cur_dir = frontier.pop(0)
                if (cur_type, cur_id) in visited_expand or cur_hop >= 2:
                    continue
                visited_expand.add((cur_type, cur_id))
                up_list, down_list = self._neighbor_edges(cur_type, cur_id, actor)
                if cur_hop == 0:
                    candidate_edges = [*up_list, *down_list]
                elif cur_dir == "upstream":
                    candidate_edges = up_list
                else:
                    candidate_edges = down_list

                for edge in candidate_edges:
                    p_type = str(edge["peer_type"])
                    p_id = str(edge["peer_id"])
                    if (p_type, p_id) == (root_cls.__name__, root_pk):
                        continue
                    node_dir = str(edge["direction"]) if cur_hop == 0 else cur_dir
                    try:
                        _ensure_node(p_type, p_id, cur_hop + 1, node_dir)
                    except (ObjectNotFoundError, PermissionDeniedError, UnknownObjectTypeError):
                        continue
                    _add_edge(edge)
                    if cur_hop + 1 < 2 and self._total_degree(p_type, p_id) <= _HUB_DEGREE_LIMIT:
                        frontier.append((p_type, p_id, cur_hop + 1, node_dir))

            # Attach generic target-referencing items (if binding present)
            if self.work_queue_binding is not None:
                wb = self.work_queue_binding
                q_cls = self.runtime.spec.object_types.get(wb.object_type)
                if q_cls is not None:
                    for item_obj in self.runtime.query_objects(q_cls, actor):
                        props = item_obj.model_dump(mode="json")
                        if (
                            str(props.get(wb.target_type_field, "")) == root_cls.__name__
                            and str(props.get(wb.target_id_field, "")) == root_pk
                        ):
                            iid = item_obj.primary_key_value()
                            _ensure_node(wb.object_type, iid, 1, "downstream")
                            _add_edge(
                                {
                                    "direction": "downstream",
                                    "link_type": "governs_target",
                                    "source_type": wb.object_type,
                                    "source_id": iid,
                                    "target_type": root_cls.__name__,
                                    "target_id": root_pk,
                                    "peer_type": wb.object_type,
                                    "peer_id": iid,
                                }
                            )

            all_nodes = list(nodes.values())
            return {
                "ok": True,
                "root": nodes[(root_cls.__name__, root_obj.primary_key_value())],
                "nodes": all_nodes,
                "edges": edges,
                "hops": {
                    "upstream": [n for n in all_nodes if n["relation"] == "upstream"],
                    "downstream": [n for n in all_nodes if n["relation"] == "downstream"],
                },
            }

    def simulate_action(
        self,
        payload: _ActionPayload,
        actor: Actor,
    ) -> dict[str, Any]:
        with self._lock:
            display = self._merged_display()
            try:
                sim = self.runtime.simulate_action(payload.action, payload.params, actor)
                diff_dict = sim.diff.to_dict()
                return {
                    "ok": bool(sim.valid),
                    "valid": bool(sim.valid),
                    "status": "VALID" if sim.valid else "REJECTED",
                    "action": payload.action,
                    "read_versions": dict(sim.read_versions),
                    "diff": diff_dict,
                    "changes": _diff_summary(diff_dict, title_resolver=self._resolve_object_title),
                    "error_code": sim.error_code,
                    "error": sim.error,
                    "hint_zh": _translate_error_hint(sim.error_code, sim.error, display=display),
                    "zero_external_dirty_write": True,
                }
            except ValidationError as exc:
                hint = _format_validation_error_zh(exc, display)
                return {
                    "ok": False,
                    "valid": False,
                    "status": "REJECTED",
                    "action": payload.action,
                    "diff": {"object_changes": [], "link_changes": []},
                    "changes": [],
                    "error_code": "INVALID_PARAMETER",
                    "error": hint,
                    "hint_zh": hint,
                    "zero_external_dirty_write": True,
                }
            except InvariantError as exc:
                return {
                    "ok": False,
                    "valid": False,
                    "status": "REJECTED",
                    "action": payload.action,
                    "diff": {"object_changes": [], "link_changes": []},
                    "changes": [],
                    "error_code": exc.code,
                    "error": str(exc),
                    "hint_zh": _translate_error_hint(exc.code, str(exc), display=display),
                    "zero_external_dirty_write": True,
                }

    def submit_action(
        self,
        payload: _ActionPayload,
        actor: Actor,
    ) -> dict[str, Any]:
        with self._lock:
            assert_external_actor_boundary(self.runtime.spec, actor, payload.action)
            display = self._merged_display()
            run_id = (payload.run_id or "").strip() or f"RUN-{uuid.uuid4().hex[:12]}"
            try:
                decision = self.autonomy_controller.execute(
                    self.runtime,
                    actor,
                    run_id,
                    payload.action,
                    payload.params,
                )
            except ValidationError as exc:
                hint = _format_validation_error_zh(exc, display)
                return {
                    "ok": False,
                    "valid": False,
                    "committed": False,
                    "status": "REJECTED",
                    "outcome": "REJECTED",
                    "action": payload.action,
                    "run_id": run_id,
                    "diff": {"object_changes": [], "link_changes": []},
                    "changes": [],
                    "error_code": "INVALID_PARAMETER",
                    "error": hint,
                    "hint_zh": hint,
                    "zero_external_dirty_write": True,
                    "state_fingerprint": self.runtime.state_fingerprint(),
                }
            except InvariantError as exc:
                return {
                    "ok": False,
                    "valid": False,
                    "committed": False,
                    "status": "REJECTED",
                    "outcome": "REJECTED",
                    "action": payload.action,
                    "run_id": run_id,
                    "diff": {"object_changes": [], "link_changes": []},
                    "changes": [],
                    "error_code": exc.code,
                    "error": str(exc),
                    "hint_zh": _translate_error_hint(exc.code, str(exc), display=display),
                    "zero_external_dirty_write": True,
                    "state_fingerprint": self.runtime.state_fingerprint(),
                }

            sim_diff = decision.simulated.get("diff") or {"object_changes": [], "link_changes": []}
            run_obj = decision.run
            diff_dict = (run_obj.get("object_diff") if run_obj else None) or sim_diff
            ok = bool(decision.valid)
            if decision.committed or decision.outcome in (
                "ESCALATED_COMMITTED",
                "ESCALATION_REQUIRED",
            ):
                self.notify_workers()
            return {
                "ok": ok,
                "valid": bool(decision.valid),
                "committed": bool(decision.committed),
                "mode": decision.mode,
                "effective_mode": decision.effective_mode,
                "status": (
                    "COMMITTED"
                    if decision.committed
                    else (decision.outcome if ok else "REJECTED")
                ),
                "outcome": decision.outcome,
                "action": payload.action,
                "run_id": decision.run_id,
                "run": run_obj,
                "escalation": decision.escalation,
                "diff": diff_dict,
                "changes": _diff_summary(diff_dict, title_resolver=self._resolve_object_title),
                "evaluated_value": decision.evaluated_value,
                "max_value": decision.max_value,
                "error_code": decision.error_code,
                "error": decision.error_message,
                "hint_zh": (
                    _translate_error_hint(
                        decision.error_code,
                        decision.error_message,
                        display=display,
                    )
                    if not ok
                    else ""
                ),
                "zero_external_dirty_write": True,
                "state_fingerprint": self.runtime.state_fingerprint(),
            }

    def _blocked_fields_for_actor(self, object_type: str, actor: Actor) -> set[str]:
        """Return fields that must be redacted for ``actor`` on ``object_type``."""
        blocked: set[str] = set(_SENSITIVE_FIELDS)
        if object_type in self.runtime.spec.object_types and actor.role != "system":
            raw_masked = self.runtime.spec.get_object_type_def(object_type).masked_fields
            for fname, allowed_roles in raw_masked.items():
                if actor.role not in (allowed_roles or ()):
                    blocked.add(str(fname))
        return blocked

    def _mask_diff_changes(
        self,
        changes: list[dict[str, Any]],
        actor: Actor,
    ) -> list[dict[str, Any]]:
        """Redact _SENSITIVE_FIELDS and __masked_fields__ unauthorized for ``actor.role``."""
        masked_out: list[dict[str, Any]] = []
        for ch in changes:
            item = dict(ch)
            ot = str(item.get("object_type") or "")
            tdef = self.runtime.spec.get_object_type_def(ot) if ot in self.runtime.spec.object_types else None
            blocked = self._blocked_fields_for_actor(ot, actor)
            if tdef is not None and item.get("object_title"):
                title_field = tdef.title_field
                if title_field and str(title_field) in blocked:
                    item["object_title"] = "***"
            for snap_key in ("before", "after"):
                snap = item.get(snap_key)
                if isinstance(snap, Mapping):
                    item[snap_key] = {
                        str(k): ("***" if (str(k) in blocked and v is not None) else v)
                        for k, v in snap.items()
                    }
            raw_deltas = item.get("field_deltas")
            if isinstance(raw_deltas, list):
                new_deltas: list[dict[str, Any]] = []
                for delta in raw_deltas:
                    if not isinstance(delta, Mapping):
                        continue
                    d_out = dict(delta)
                    if str(d_out.get("field") or "") in blocked:
                        if d_out.get("before") is not None:
                            d_out["before"] = "***"
                        if d_out.get("after") is not None:
                            d_out["after"] = "***"
                    new_deltas.append(d_out)
                item["field_deltas"] = new_deltas
            masked_out.append(item)
        return masked_out

    def preview_work_queue_item(self, item_id: str, actor: Actor) -> dict[str, Any]:
        """Simulate the intended action of a work-queue item for diff preview."""
        with self._lock:
            wb = self.work_queue_binding
            if wb is None:
                raise ActionNotFoundError("no active work_queue_binding registered on this runtime")
            cls = self.runtime.spec.get_object_type(wb.object_type)
            item_obj = self.runtime.get_object(cls, item_id, actor)
            fp_key = json.dumps(
                self.runtime.state_fingerprint(),
                sort_keys=True,
                default=str,
            )
            reg = getattr(self, "role_agent_registry", None)
            has_workers_reg = reg is not None and callable(getattr(reg, "list_workers", None))
            workers_fp = (
                tuple(
                    (
                        w.worker_id,
                        wa.actor_id,
                        wa.role,
                        tuple(sorted(wa.clearance_tags)),
                        bool(w.enabled),
                    )
                    for w in reg.list_workers()
                    for wa in (w.resolve_actor(),)
                )
                if has_workers_reg
                else ()
            )
            cache_key = (fp_key, actor.actor_id, actor.role, item_id, workers_fp)
            cached = self._preview_cache.get(cache_key)
            if cached is not None:
                return dict(cached)
            props = item_obj.model_dump(mode="json")

            intent_action = str(props.get(wb.intent_action_field, "")).strip()
            raw_intent_json = str(props.get(wb.intent_params_field, "") or "{}").strip()
            try:
                intent_params = json.loads(raw_intent_json) if raw_intent_json else {}
            except json.JSONDecodeError:
                intent_params = {}
            if not isinstance(intent_params, dict):
                intent_params = {}

            target_ot = str(props.get(wb.target_type_field, "")).strip()
            target_oid = str(props.get(wb.target_id_field, "")).strip()
            item_kind = str(props.get(wb.kind_field, "")).strip()
            assignee_role = str(props.get(wb.assignee_role_field, "")).strip()
            requester_id = str(props.get(wb.requester_field, "")).strip()
            status_val = str(props.get(wb.status_field, "")).strip()

            display = self._merged_display()
            act_labels = display.get("actions") or {}
            obj_labels = display.get("objects") or {}
            role_labels = display.get("roles") or {}
            action_label = str(act_labels.get(intent_action) or intent_action)
            target_type_label = str(obj_labels.get(target_ot) or target_ot)
            target_title = (
                self._resolve_object_title(target_ot, target_oid)
                if target_ot and target_oid
                else ""
            )
            target_tdef = self.runtime.spec.get_object_type_def(target_ot) if target_ot in self.runtime.spec.object_types else None
            if target_tdef is not None and actor.role != "system" and target_title:
                title_field = target_tdef.title_field
                t_masked = target_tdef.masked_fields
                if (
                    title_field
                    and title_field in t_masked
                    and actor.role not in (t_masked[title_field] or ())
                ):
                    target_title = "***"
            target_label = (
                f"{target_type_label} · {target_title or target_oid}"
                if (target_ot or target_oid)
                else ""
            )
            status_label = str(_STATUS_ZH.get(status_val, status_val))
            assignee_label = str(role_labels.get(assignee_role) or assignee_role)

            changes: list[dict[str, Any]] = []
            valid = False
            error_code: str | None = None
            hint_zh = ""
            target_act = self.runtime.spec.actions.get(intent_action) if intent_action else None
            can_act_as_assignee = bool(
                actor.role == assignee_role or actor.role in self.admin_roles
            )
            assignee_worker = None
            worker_actor: Actor | None = None
            if has_workers_reg and assignee_role:
                for worker in reg.list_workers():
                    if not worker.enabled:
                        continue
                    wa = worker.resolve_actor()
                    if wa.role == assignee_role:
                        assignee_worker = worker
                        worker_actor = wa
                        break
            preview_actor = actor
            candidate_worker_actor: Actor | None = None
            if worker_actor is not None and actor.role != assignee_role:
                candidate_worker_actor = Actor(
                    actor_id=worker_actor.actor_id,
                    role=worker_actor.role,
                    clearance_tags=_intersect_clearance_tags(
                        actor.clearance_tags,
                        worker_actor.clearance_tags,
                    ),
                    display_name=worker_actor.label(),
                    actor_kind=worker_actor.actor_kind,
                )

            if target_act is not None:
                direct_actor = (
                    candidate_worker_actor
                    if (item_kind == "EXECUTION" and candidate_worker_actor is not None)
                    else actor
                )
                preview_actor = direct_actor
                try:
                    sim = self.runtime.simulate_action(
                        intent_action,
                        intent_params,
                        direct_actor,
                    )
                    if sim.valid:
                        valid = True
                        changes = _diff_summary(
                            sim.diff.to_dict(),
                            title_resolver=self._resolve_object_title,
                        )
                    else:
                        error_code = sim.error_code
                        hint_zh = translate_customer_error(
                            sim.error_code,
                            sim.error or "",
                            display=display,
                        )
                except (OpenOntologyError, ValidationError) as exc:
                    error_code = (
                        getattr(exc, "code", None)
                        or (
                            "PERMISSION_DENIED"
                            if isinstance(exc, PermissionDeniedError)
                            else "PREVIEW_UNAVAILABLE"
                        )
                    )
                    hint_zh = translate_customer_error(
                        error_code,
                        str(exc),
                        display=display,
                    )

                can_simulate_via_assignee = bool(
                    can_act_as_assignee
                    or (item_kind == "EXECUTION" and candidate_worker_actor is not None)
                )
                if not valid and can_simulate_via_assignee:
                    if candidate_worker_actor is not None and direct_actor == actor:
                        fallback_actor = candidate_worker_actor
                    else:
                        preview_role = (
                            assignee_role
                            if (actor.role in self.admin_roles and assignee_role)
                            else actor.role
                        )
                        fallback_actor = Actor(
                            actor_id=(
                                actor.actor_id
                                if actor.actor_id != requester_id
                                else f"preview-{preview_role}"
                            ),
                            role=preview_role,
                            clearance_tags=set(actor.clearance_tags),
                            display_name=str(
                                role_labels.get(preview_role)
                                or actor.label()
                                or preview_role
                            ),
                            actor_kind=actor.actor_kind,
                        )
                    if fallback_actor != direct_actor:
                        try:
                            direct_sim = self.runtime.simulate_action(
                                intent_action,
                                intent_params,
                                fallback_actor,
                            )
                            if direct_sim.valid:
                                valid = True
                                error_code = None
                                hint_zh = ""
                                preview_actor = fallback_actor
                                changes = _diff_summary(
                                    direct_sim.diff.to_dict(),
                                    title_resolver=self._resolve_object_title,
                                )
                        except (OpenOntologyError, ValidationError):
                            pass

                    if not valid and wb.accept_op:
                        fork_rt = self.runtime.fork()
                        try:
                            fork_params: dict[str, Any] = {
                                wb.id_param: item_id,
                                wb.note_param: "预演",
                            }
                            if item_kind == "APPROVAL" and wb.settled_run_param:
                                fork_params[wb.settled_run_param] = "PREVIEW"
                            fork_rt.submit_action(
                                f"PRV-{uuid.uuid4().hex[:10]}",
                                wb.accept_op,
                                fork_params,
                                fallback_actor,
                            )
                            fork_sim = fork_rt.simulate_action(
                                intent_action,
                                intent_params,
                                fallback_actor,
                            )
                            if fork_sim.valid:
                                valid = True
                                error_code = None
                                hint_zh = ""
                                preview_actor = fallback_actor
                                changes = _diff_summary(
                                    fork_sim.diff.to_dict(),
                                    title_resolver=self._resolve_object_title,
                                )
                        except (OpenOntologyError, ValidationError):
                            pass
                        finally:
                            fork_rt.close()

            changes = self._mask_diff_changes(changes, actor)
            preview_actor_id = preview_actor.actor_id
            preview_actor_name = preview_actor.label() or str(
                role_labels.get(preview_actor.role) or preview_actor.role
            )
            target_blocked = self._blocked_fields_for_actor(target_ot, actor)
            safe_params = {
                str(k): ("***" if str(k) in target_blocked and v is not None else v)
                for k, v in intent_params.items()
            }
            title_val = str(
                props.get("external_ref")
                or props.get("title")
                or props.get("subject")
                or props.get("summary")
                or item_id
            )
            card_context = {
                "item_id": item_id,
                "title": title_val,
                "subtitle": target_label or action_label,
                "status": status_val,
                "status_label": status_label,
                "target_object_type": target_ot,
                "target_object_id": target_oid,
                "target_label": target_label,
                "assignee_role": assignee_role,
                "assignee_label": assignee_label,
                "action": intent_action,
                "action_label": action_label,
                "requester_actor_id": requester_id,
                "preview_actor_id": preview_actor_id,
                "preview_actor_name": preview_actor_name,
                "params": safe_params,
            }
            result = {
                "ok": True,
                "valid": valid,
                "item_id": item_id,
                "action": intent_action,
                "action_label": action_label,
                "target_object_type": target_ot,
                "target_object_id": target_oid,
                "preview_actor_id": preview_actor_id,
                "preview_actor_name": preview_actor_name,
                "changes": changes,
                "error_code": error_code,
                "hint_zh": hint_zh,
                "card_context": card_context,
            }
            self._preview_cache[cache_key] = result
            return dict(result)

    def resolve_work_queue_item(
        self,
        item_id: str,
        payload: _WorkQueueResolvePayload,
        actor: Actor,
        *,
        customer_surface: bool = False,
    ) -> dict[str, Any]:
        """Human work-queue signoff executing RBAC, SoD, and $t_1$ invariants."""
        with self._lock:
            wb = self.work_queue_binding
            if wb is None:
                raise ActionNotFoundError("no active work_queue_binding registered on this runtime")
            type_name = (payload.item_type or wb.object_type).strip()
            cls = self.runtime.spec.get_object_type(type_name)
            item_obj = self.runtime.get_object(cls, item_id, actor)
            props = item_obj.model_dump(mode="json")

            decision_kind = payload.decision.strip().lower()
            if decision_kind not in ("approve", "accept", "reject", "decline"):
                raise ValueError("decision must be 'approve' or 'reject'")
            is_accept = decision_kind in ("approve", "accept")
            if not is_accept and customer_surface and not (payload.note or "").strip():
                raise InvariantError(
                    "请填写明确的驳回原因，系统将沉淀该反馈用于改进业务规则。",
                    code="REJECT_REASON_REQUIRED",
                )
            op_name = wb.accept_op if is_accept else wb.decline_op

            item_kind = str(props.get(wb.kind_field, "")).strip()
            intent_action = str(props.get(wb.intent_action_field, "")).strip()
            default_accept_note = (
                "核准通过"
                if item_kind.upper() == "APPROVAL"
                else ("已受理并落单" if intent_action else "已办结")
            )
            base_params: dict[str, Any] = {
                wb.id_param: item_id,
                wb.note_param: (payload.note or "").strip()
                or (default_accept_note if is_accept else "审核驳回"),
            }
            raw_intent_json = str(props.get(wb.intent_params_field, "") or "{}").strip()
            try:
                intent_params = json.loads(raw_intent_json) if raw_intent_json else {}
            except json.JSONDecodeError:
                intent_params = {}

            preflight_changes: list[dict[str, Any]] = []
            if not is_accept:
                try:
                    preflight_changes = list(
                        self.preview_work_queue_item(item_id, actor).get("changes") or ()
                    )
                except Exception:
                    preflight_changes = []

            parent_item_id = str(props.get("parent_order_id") or "").strip()
            wi_desc = infer_work_item_descriptor(self.runtime.spec, object_type=type_name)
            clean_note_str = (payload.note or "").strip() or (
                default_accept_note if is_accept else "审核驳回"
            )

            run_id = f"WQ-{uuid.uuid4().hex[:12]}"
            target_act = self.runtime.spec.actions.get(intent_action) if intent_action else None
            needs_followup = False
            if is_accept and item_kind == "APPROVAL" and target_act is not None and isinstance(intent_params, dict):
                preflight_params = (
                    {**base_params, wb.settled_run_param: "PREFLIGHT"}
                    if (target_act.affects_source and wb.settled_run_param)
                    else base_params
                )
                sim_accept = self.runtime.simulate_action(op_name, preflight_params, actor)
                if not sim_accept.valid:
                    return self._rejected_resolution(op_name, run_id, sim_accept.error_code, sim_accept.error)
                if target_act.affects_source:
                    # Source-coupled approvals settle the intent first, then finalize queue item with settled_run_id
                    act_rid = f"WQ-ACT-{uuid.uuid4().hex[:12]}"
                    try:
                        settled_run = self.runtime.submit_action(act_rid, intent_action, intent_params, actor)
                        comp_params = {
                            **base_params,
                            wb.settled_run_param: str(settled_run.get("run_id", act_rid)),
                        }
                        comp_run = self.runtime.submit_action(run_id, op_name, comp_params, actor)
                    except InvariantError as exc:
                        return self._rejected_resolution(intent_action, run_id, exc.code, str(exc))
                    casc_run = (
                        cascade_settle_escalated_parent(
                            self.runtime,
                            wi_desc,
                            resolved_item_id=item_id,
                            resolved_card_kind=item_kind,
                            parent_item_id=parent_item_id,
                            is_approved=True,
                            actor=actor,
                            settled_run_id=str(settled_run.get("run_id", act_rid)),
                        )
                        if wi_desc is not None
                        else None
                    )
                    return self._committed_resolution(
                        op_name, comp_run, follow_up_run=settled_run, cascaded_parent_run=casc_run
                    )

                touched_non_queue = any(
                    ch.object_type != wb.object_type for ch in sim_accept.diff.object_changes
                )
                if not touched_non_queue and intent_params:
                    needs_followup = True

            if needs_followup and target_act is not None:
                # Dry-run both steps in isolated fork so partial failure never leaves half-committed state
                fork_rt = self.runtime.fork()
                try:
                    fork_rt.submit_action(f"{run_id}-CHK-1", op_name, base_params, actor)
                    fork_rt.submit_action(f"{run_id}-CHK-2", intent_action, intent_params, actor)
                except InvariantError as exc:
                    return self._rejected_resolution(intent_action, run_id, exc.code, str(exc))
                finally:
                    fork_rt.close()

                comp_run = self.runtime.submit_action(run_id, op_name, base_params, actor)
                follow_run = self.runtime.submit_action(
                    f"{run_id}-INT-{uuid.uuid4().hex[:8]}",
                    intent_action,
                    intent_params,
                    actor,
                )
                casc_run = (
                    cascade_settle_escalated_parent(
                        self.runtime,
                        wi_desc,
                        resolved_item_id=item_id,
                        resolved_card_kind=item_kind,
                        parent_item_id=parent_item_id,
                        is_approved=True,
                        actor=actor,
                        settled_run_id=str(follow_run.get("run_id") or ""),
                    )
                    if wi_desc is not None
                    else None
                )
                return self._committed_resolution(
                    op_name, comp_run, follow_up_run=follow_run, cascaded_parent_run=casc_run
                )

            try:
                comp_run = self.runtime.submit_action(run_id, op_name, base_params, actor)
            except InvariantError as exc:
                return self._rejected_resolution(op_name, run_id, exc.code, str(exc))
            casc_run = (
                cascade_settle_escalated_parent(
                    self.runtime,
                    wi_desc,
                    resolved_item_id=item_id,
                    resolved_card_kind=item_kind,
                    parent_item_id=parent_item_id,
                    is_approved=is_accept,
                    actor=actor,
                    settled_run_id=str(comp_run.get("run_id") or "") if is_accept else "",
                    rejection_reason=clean_note_str,
                )
                if wi_desc is not None
                else None
            )
            res_payload = self._committed_resolution(
                op_name, comp_run, cascaded_parent_run=casc_run
            )
            if not is_accept:
                t_type = str(props.get(wb.target_type_field, "") or "")
                t_blocked = self._blocked_fields_for_actor(t_type, actor)
                safe_ledger_params = (
                    {
                        str(k): ("***" if str(k) in t_blocked and v is not None else v)
                        for k, v in intent_params.items()
                    }
                    if isinstance(intent_params, dict)
                    else {}
                )
                entry = self.gradient_ledger.record(
                    source="rejection",
                    actor_id=actor.actor_id,
                    actor_role=actor.role,
                    item_id=item_id,
                    action=intent_action or op_name,
                    target_object_type=t_type,
                    target_object_id=str(props.get(wb.target_id_field, "") or ""),
                    reason=(payload.note or "").strip() or "审核驳回",
                    params=safe_ledger_params,
                    diff_summary=[dict(c) for c in preflight_changes],
                )
                res_payload["gradient_entry_id"] = entry.entry_id
            return res_payload

    def _rejected_resolution(
        self,
        action_name: str,
        run_id: str,
        error_code: str | None,
        error_message: str | None,
    ) -> dict[str, Any]:
        return {
            "ok": False,
            "committed": False,
            "status": "REJECTED",
            "action": action_name,
            "run_id": run_id,
            "error_code": error_code,
            "error": error_message,
            "hint_zh": _translate_error_hint(
                error_code,
                error_message,
                display=self._merged_display(),
            ),
            "zero_external_dirty_write": True,
            "state_fingerprint": self.runtime.state_fingerprint(),
        }

    def _committed_resolution(
        self,
        action_name: str,
        run: dict[str, Any],
        *,
        follow_up_run: dict[str, Any] | None = None,
        cascaded_parent_run: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.notify_workers()
        base_diff = run.get("object_diff") or {"object_changes": [], "link_changes": []}
        merged_obj_changes = list(base_diff.get("object_changes") or ())
        merged_link_changes = list(base_diff.get("link_changes") or ())
        if isinstance(cascaded_parent_run, Mapping):
            c_diff = cascaded_parent_run.get("object_diff")
            if isinstance(c_diff, Mapping):
                merged_obj_changes.extend(c_diff.get("object_changes") or ())
                merged_link_changes.extend(c_diff.get("link_changes") or ())
        diff_dict = {
            "object_changes": merged_obj_changes,
            "link_changes": merged_link_changes,
        }
        return {
            "ok": True,
            "committed": True,
            "status": str(run.get("status", "COMMITTED")),
            "action": action_name,
            "run_id": run.get("run_id"),
            "run": run,
            "follow_up_run": follow_up_run,
            **({"cascaded_parent_run": cascaded_parent_run} if cascaded_parent_run is not None else {}),
            "diff": diff_dict,
            "changes": _diff_summary(diff_dict),
            "zero_external_dirty_write": True,
            "state_fingerprint": self.runtime.state_fingerprint(),
        }

    def call_function(
        self,
        fn_name: str,
        params: Mapping[str, Any] | None,
        actor: Actor,
    ) -> dict[str, Any]:
        with self._lock:
            result = self.runtime.call_function(fn_name, dict(params or {}), actor)
            return {
                "ok": True,
                "function": fn_name,
                "result": result,
            }

    # -- parallel sandboxes (runtime.fork) ---------------------------------
    def create_sandbox(self, actor: Actor) -> dict[str, Any]:
        with self._lock:
            while len(self._sandboxes) >= _MAX_SANDBOXES:
                oldest_sid = next(iter(self._sandboxes))
                oldest = self._sandboxes.pop(oldest_sid)
                try:
                    oldest.fork_runtime.close()
                except Exception:
                    pass
            sid = f"SBX-{uuid.uuid4().hex[:8].upper()}"
            fork_rt = self.runtime.fork()
            base_fp = self.runtime.state_fingerprint()
            self._sandboxes[sid] = _SandboxSession(
                sandbox_id=sid,
                fork_runtime=fork_rt,
                base_fingerprint=base_fp,
                created_at=_utc_now_iso(),
                created_by=actor.actor_id,
            )
            return {
                "ok": True,
                "sandbox_id": sid,
                "world_mode": fork_rt.world_mode,
                "base_fingerprint": base_fp,
                "steps": [],
            }

    def _require_sandbox(self, sid: str, actor: Actor) -> _SandboxSession:
        session = self._sandboxes.get(sid)
        if session is None:
            raise ObjectNotFoundError(f"sandbox {sid!r} not found")
        if session.created_by != actor.actor_id and actor.role not in self.admin_roles:
            raise PermissionDeniedError(
                f"actor {actor.actor_id!r} cannot access sandbox {sid!r}"
            )
        return session

    def _resolve_sandbox_step_actor(self, requested_actor_id: str | None, fallback: Actor) -> Actor:
        if not requested_actor_id:
            return fallback
        is_privileged = fallback.role in self.admin_roles or "*" in fallback.clearance_tags
        if is_privileged and self.demo_actor_switch and requested_actor_id in self._demo_profiles:
            return self._demo_profiles[requested_actor_id].to_actor(self.org_directory)
        return fallback

    def submit_sandbox_action(
        self,
        sid: str,
        payload: _SandboxSubmitRequest,
        actor: Actor,
    ) -> dict[str, Any]:
        with self._lock:
            display = self._merged_display()
            session = self._require_sandbox(sid, actor)
            steps = list(payload.steps or ())
            if not steps and payload.action:
                steps = [
                    _SandboxSubmitStep(
                        action=payload.action,
                        params=payload.params,
                        actor_id=payload.actor_id,
                    )
                ]
            if not steps:
                raise ValueError("sandbox submit requires 'action' or non-empty 'steps'")

            step_results: list[dict[str, Any]] = []
            final_error_code: str | None = None
            final_error_msg: str | None = None
            last_hint_zh = ""
            all_ok = True

            for idx, step in enumerate(steps, start=1):
                step_actor = self._resolve_sandbox_step_actor(step.actor_id, actor)
                step_run_id = f"{sid}-S{len(session.steps) + 1}-{idx}"
                try:
                    run = session.fork_runtime.submit_action(
                        step_run_id,
                        step.action,
                        step.params,
                        step_actor,
                    )
                    diff_dict = run.get("object_diff") or {"object_changes": [], "link_changes": []}
                    step_rec = {
                        "step_index": len(session.steps) + 1,
                        "action": step.action,
                        "params": dict(step.params),
                        "actor_id": step_actor.actor_id,
                        "run_id": step_run_id,
                        "status": str(run.get("status", "COMMITTED")),
                        "diff": diff_dict,
                        "changes": _diff_summary(
                            diff_dict,
                            title_resolver=self._resolve_object_title,
                        ),
                    }
                    session.steps.append(step_rec)
                    step_results.append({"ok": True, **step_rec})
                except ValidationError as exc:
                    all_ok = False
                    final_error_code = "INVALID_PARAMETER"
                    last_hint_zh = _format_validation_error_zh(exc, display)
                    final_error_msg = last_hint_zh
                    step_results.append(
                        {
                            "ok": False,
                            "action": step.action,
                            "params": dict(step.params),
                            "actor_id": step_actor.actor_id,
                            "status": "REJECTED",
                            "error_code": final_error_code,
                            "error": final_error_msg,
                            "hint_zh": last_hint_zh,
                        }
                    )
                    break
                except OpenOntologyError as exc:
                    all_ok = False
                    final_error_code = (
                        getattr(exc, "code", None)
                        or ("PERMISSION_DENIED" if isinstance(exc, PermissionDeniedError) else None)
                        or ("OBJECT_NOT_FOUND" if isinstance(exc, ObjectNotFoundError) else None)
                        or "SANDBOX_STEP_REJECTED"
                    )
                    final_error_msg = str(exc)
                    last_hint_zh = _translate_error_hint(
                        final_error_code,
                        final_error_msg,
                        display=display,
                    )
                    step_results.append(
                        {
                            "ok": False,
                            "action": step.action,
                            "params": dict(step.params),
                            "actor_id": step_actor.actor_id,
                            "status": "REJECTED",
                            "error_code": final_error_code,
                            "error": final_error_msg,
                            "hint_zh": last_hint_zh,
                        }
                    )
                    break

            current_primary_fp = self.runtime.state_fingerprint()
            return {
                "ok": all_ok,
                "sandbox_id": sid,
                "step_results": step_results,
                "steps": list(session.steps),
                "primary_fingerprint_unchanged": current_primary_fp == session.base_fingerprint,
                "base_fingerprint": session.base_fingerprint,
                "current_primary_fingerprint": current_primary_fp,
                "sandbox_fingerprint": session.fork_runtime.state_fingerprint(),
                "error_code": final_error_code,
                "error": final_error_msg,
                "hint_zh": last_hint_zh,
                "zero_external_dirty_write": True,
            }

    def compare_sandbox_function(
        self,
        sid: str,
        fn_name: str,
        params: Mapping[str, Any] | None,
        actor: Actor,
    ) -> dict[str, Any]:
        with self._lock:
            session = self._require_sandbox(sid, actor)
            p_dict = dict(params or {})

            def _invoke(rt: OntologyRuntime) -> Any:
                try:
                    return rt.call_function(fn_name, p_dict, actor)
                except OpenOntologyError as exc:
                    return {"error": str(exc), "error_code": getattr(exc, "code", None)}

            primary_res = _invoke(self.runtime)
            sandbox_res = _invoke(session.fork_runtime)
            return {
                "ok": True,
                "sandbox_id": sid,
                "function": fn_name,
                "primary": primary_res,
                "sandbox": sandbox_res,
            }

    def diff_sandbox(self, sid: str, actor: Actor) -> dict[str, Any]:
        with self._lock:
            session = self._require_sandbox(sid, actor)
            created: list[dict[str, Any]] = []
            updated: list[dict[str, Any]] = []
            deleted: list[dict[str, Any]] = []

            for ot_name, cls in self.runtime.spec.object_types.items():
                prim_map = {
                    obj.primary_key_value(): self._sanitize_properties(obj.model_dump(mode="json"))
                    for obj in self.runtime.query_objects(cls, actor)
                }
                sbx_map = {
                    obj.primary_key_value(): self._sanitize_properties(obj.model_dump(mode="json"))
                    for obj in session.fork_runtime.query_objects(cls, actor)
                }
                all_ids = sorted(set(prim_map.keys()) | set(sbx_map.keys()))
                for oid in all_ids:
                    p_props = prim_map.get(oid)
                    s_props = sbx_map.get(oid)
                    if p_props is None and s_props is not None:
                        created.append(
                            {
                                "object_type": ot_name,
                                "object_id": oid,
                                "object_title": self._resolve_object_title(ot_name, oid, None, s_props),
                                "after": s_props,
                            }
                        )
                    elif p_props is not None and s_props is None:
                        deleted.append(
                            {
                                "object_type": ot_name,
                                "object_id": oid,
                                "object_title": self._resolve_object_title(ot_name, oid, p_props, None),
                                "before": p_props,
                            }
                        )
                    elif p_props != s_props and p_props is not None and s_props is not None:
                        deltas = [
                            {
                                "field": k,
                                "primary": p_props.get(k),
                                "sandbox": s_props.get(k),
                            }
                            for k in sorted(set(p_props) | set(s_props))
                            if p_props.get(k) != s_props.get(k)
                        ]
                        updated.append(
                            {
                                "object_type": ot_name,
                                "object_id": oid,
                                "object_title": self._resolve_object_title(ot_name, oid, p_props, s_props),
                                "before": p_props,
                                "after": s_props,
                                "field_deltas": deltas,
                            }
                        )

            current_primary_fp = self.runtime.state_fingerprint()
            return {
                "ok": True,
                "sandbox_id": sid,
                "created": created,
                "updated": updated,
                "deleted": deleted,
                "total_changes": len(created) + len(updated) + len(deleted),
                "step_count": len(session.steps),
                "steps": list(session.steps),
                "primary_fingerprint_unchanged": current_primary_fp == session.base_fingerprint,
                "zero_external_dirty_write": True,
            }

    def promote_sandbox(self, sid: str, actor: Actor) -> dict[str, Any]:
        with self._lock:
            session = self._require_sandbox(sid, actor)
            if not session.steps:
                return {
                    "ok": True,
                    "sandbox_id": sid,
                    "promoted_count": 0,
                    "results": [],
                    "state_fingerprint": self.runtime.state_fingerprint(),
                }

            results: list[dict[str, Any]] = []
            all_ok = True
            for step in session.steps:
                res = self.submit_action(
                    _ActionPayload(
                        action=str(step["action"]),
                        params=dict(step.get("params") or {}),
                        run_id=f"PROMOTE-{sid}-{step['step_index']}-{uuid.uuid4().hex[:6]}",
                    ),
                    actor,
                )
                results.append(res)
                if not res.get("ok") or not res.get("committed"):
                    all_ok = False
                    break

            return {
                "ok": all_ok,
                "sandbox_id": sid,
                "promoted_count": sum(1 for r in results if r.get("committed")),
                "results": results,
                "zero_external_dirty_write": True,
                "state_fingerprint": self.runtime.state_fingerprint(),
            }

    def destroy_sandbox(self, sid: str, actor: Actor) -> dict[str, Any]:
        with self._lock:
            session = self._require_sandbox(sid, actor)
            session.fork_runtime.close()
            self._sandboxes.pop(sid, None)
            current_primary_fp = self.runtime.state_fingerprint()
            return {
                "ok": True,
                "sandbox_id": sid,
                "destroyed": True,
                "primary_fingerprint_unchanged": current_primary_fp == session.base_fingerprint,
                "state_fingerprint": current_primary_fp,
            }

    # -- pure-M2 audit / activity RLS filtering -----------------------------
    @staticmethod
    def _tags_from_snapshot(cls_or_def: Any, snap: Mapping[str, Any] | None) -> list[str]:
        if cls_or_def is None or not isinstance(snap, Mapping):
            return []
        sec_fields = (
            cls_or_def.security_tag_fields
            if hasattr(cls_or_def, "security_tag_fields")
            else (getattr(cls_or_def, "__security_tag_fields__", ()) or ())
        )
        tags: list[str] = []
        for fld in sec_fields:
            val = snap.get(fld)
            if isinstance(val, str):
                s = val.strip()
                if s:
                    tags.append(f"{fld}:{s}")
            elif isinstance(val, (list, tuple, set)):
                for elem in val:
                    s = str(elem).strip()
                    if s:
                        tags.append(f"{fld}:{s}")
        return tags

    def _is_activity_visible_to_actor(
        self,
        *,
        action_name: str,
        run_actor_id: str,
        params: Mapping[str, Any] | None,
        diff: Mapping[str, Any] | None,
        read_versions: Mapping[str, Any] | None,
        actor: Actor,
    ) -> bool:
        """Pure-M2 fail-closed RLS check for action runs and shadow ledger entries."""
        if actor.role in self.admin_roles or "*" in actor.clearance_tags:
            return True

        items_by_key: dict[tuple[str, str], tuple[Mapping[str, Any] | None, Mapping[str, Any] | None]] = {}
        queue: list[tuple[str, str, int]] = []
        enqueued_depth: dict[tuple[str, str], int] = {}

        def _add_item(
            ot: str,
            oid: str,
            before_m: Mapping[str, Any] | None,
            after_m: Mapping[str, Any] | None,
            depth: int,
        ) -> None:
            if not ot or not oid:
                return
            key = (ot, oid)
            prev_b, prev_a = items_by_key.get(key, (None, None))
            items_by_key[key] = (before_m or prev_b, after_m or prev_a)
            if key not in enqueued_depth or depth < enqueued_depth[key]:
                enqueued_depth[key] = depth
                queue.append((ot, oid, depth))

        for raw in (diff or {}).get("object_changes") or ():
            if not isinstance(raw, Mapping):
                continue
            ot = str(raw.get("object_type") or "")
            oid = str(raw.get("object_id") or "")
            b_m = raw.get("before") if isinstance(raw.get("before"), Mapping) else None
            a_m = raw.get("after") if isinstance(raw.get("after"), Mapping) else None
            _add_item(ot, oid, b_m, a_m, 0)

        for rk in (read_versions or {}).keys():
            if isinstance(rk, str) and ":" in rk:
                ot, _, oid = rk.partition(":")
                if ot in self.runtime.spec.object_types and oid:
                    _add_item(ot, oid, None, None, 0)

        if isinstance(params, Mapping):
            if self.work_queue_binding is not None:
                wb = self.work_queue_binding
                p_ot = params.get(wb.target_type_field)
                p_id = params.get(wb.target_id_field)
                if isinstance(p_ot, str) and p_ot and isinstance(p_id, str) and p_id:
                    _add_item(p_ot, p_id, None, None, 0)
            for val in params.values():
                if isinstance(val, str) and 0 < len(val) <= 128:
                    s_val = val.strip()
                    for ot_name in self.runtime.spec.object_types:
                        if self.runtime.load_object(ot_name, s_val) is not None:
                            _add_item(ot_name, s_val, None, None, 0)

        idx = 0
        while idx < len(queue):
            ot, oid, depth = queue[idx]
            idx += 1
            if depth >= 2:
                continue
            cls = self.runtime.spec.object_types.get(ot)
            loaded = self.runtime.load_object(ot, oid)
            before_m, after_m = items_by_key[(ot, oid)]
            cand_maps = [
                m
                for m in (before_m, after_m, loaded.data if loaded is not None else None)
                if isinstance(m, Mapping)
            ]
            if ot in self.runtime.spec.object_types:
                prop_map = self.runtime.spec.get_object_type_def(ot).object_properties
                for fname, decl in prop_map.items():
                    tgt_type = getattr(decl, "range", "")
                    if not tgt_type:
                        continue
                    for pmap in cand_maps:
                        raw_ref = pmap.get(fname)
                        if isinstance(raw_ref, str) and raw_ref:
                            _add_item(tgt_type, raw_ref, None, None, depth + 1)
                        elif isinstance(raw_ref, (list, tuple, set)):
                            for elem in raw_ref:
                                if isinstance(elem, str) and elem:
                                    _add_item(tgt_type, elem, None, None, depth + 1)
            if self.work_queue_binding is not None and ot == self.work_queue_binding.object_type:
                wb = self.work_queue_binding
                for pmap in cand_maps:
                    t_ot = pmap.get(wb.target_type_field)
                    t_id = pmap.get(wb.target_id_field)
                    if isinstance(t_ot, str) and t_ot and isinstance(t_id, str) and t_id:
                        _add_item(t_ot, t_id, None, None, depth + 1)

        has_accessible_tagged = False
        for (ot, oid), (before_m, after_m) in items_by_key.items():
            tdef = self.runtime.spec.get_object_type_def(ot) if ot in self.runtime.spec.object_types else None
            loaded = self.runtime.load_object(ot, oid)
            tag_sets: list[list[str]] = []
            b_tags = self._tags_from_snapshot(tdef, before_m)
            if b_tags:
                tag_sets.append(b_tags)
            a_tags = self._tags_from_snapshot(tdef, after_m)
            if a_tags:
                tag_sets.append(a_tags)
            if loaded is not None and loaded.security_tags:
                tag_sets.append(list(loaded.security_tags))
            for tag_list in tag_sets:
                if not actor.has_access(tag_list):
                    return False
                has_accessible_tagged = True

        if has_accessible_tagged:
            return True

        if run_actor_id and run_actor_id == actor.actor_id:
            return True

        if self.work_queue_binding is not None:
            wb = self.work_queue_binding
            if action_name in (wb.accept_op, wb.decline_op, wb.claim_op or "") or any(
                ot == wb.object_type for ot, _ in items_by_key
            ):
                assignee_roles: set[str] = set()
                requesters: set[str] = set()
                if isinstance(params, Mapping):
                    rv = params.get(wb.assignee_role_field)
                    if isinstance(rv, str) and rv:
                        assignee_roles.add(rv)
                    rq = params.get(wb.requester_field)
                    if isinstance(rq, str) and rq:
                        requesters.add(rq)
                for (ot, oid), (before_m, after_m) in items_by_key.items():
                    if ot != wb.object_type:
                        continue
                    loaded = self.runtime.load_object(ot, oid)
                    for pmap in (
                        before_m,
                        after_m,
                        loaded.data if loaded is not None else None,
                    ):
                        if not isinstance(pmap, Mapping):
                            continue
                        rv = pmap.get(wb.assignee_role_field)
                        if isinstance(rv, str) and rv:
                            assignee_roles.add(rv)
                        rq = pmap.get(wb.requester_field)
                        if isinstance(rq, str) and rq:
                            requesters.add(rq)
                return actor.actor_id in requesters or actor.role in assignee_roles

        act_def = self.runtime.spec.actions.get(action_name)
        if act_def is None:
            return False
        if act_def.allowed_roles:
            return actor.role in act_def.allowed_roles
        return not actor.clearance_tags or "*" in actor.clearance_tags

    def _filter_runs_for_actor(
        self,
        runs: Sequence[dict[str, Any]],
        actor: Actor,
    ) -> list[dict[str, Any]]:
        return [
            r
            for r in runs
            if self._is_activity_visible_to_actor(
                action_name=str(r.get("action_type", "")),
                run_actor_id=str(r.get("actor_id", "")),
                params=r.get("params") if isinstance(r.get("params"), Mapping) else None,
                diff=r.get("object_diff") if isinstance(r.get("object_diff"), Mapping) else None,
                read_versions=(
                    r.get("read_versions") if isinstance(r.get("read_versions"), Mapping) else None
                ),
                actor=actor,
            )
        ]

    def _filter_shadow_for_actor(
        self,
        entries: Sequence[Any],
        actor: Actor,
    ) -> list[Any]:
        return [
            entry
            for entry in entries
            if self._is_activity_visible_to_actor(
                action_name=str(entry.action),
                run_actor_id=str(entry.actor_id),
                params=entry.params if isinstance(entry.params, Mapping) else None,
                diff=entry.diff if isinstance(entry.diff, Mapping) else None,
                read_versions=None,
                actor=actor,
            )
        ]

    @staticmethod
    def _build_shadow_report(entries: Sequence[Any]) -> dict[str, Any]:
        shadow_entries = [e for e in entries if e.mode == "SHADOW"]
        shadow_ok = sum(1 for e in shadow_entries if e.outcome == "SHADOW_RECORDED")
        shadow_rej = sum(1 for e in shadow_entries if e.outcome == "SHADOW_WOULD_REJECT")
        error_dist: dict[str, int] = {}
        outcome_dist: dict[str, int] = {}
        for entry in entries:
            outcome_dist[entry.outcome] = outcome_dist.get(entry.outcome, 0) + 1
            if entry.error_code:
                error_dist[entry.error_code] = error_dist.get(entry.error_code, 0) + 1
        return {
            "total": len(entries),
            "shadow_total": len(shadow_entries),
            "shadow_would_approve": shadow_ok,
            "shadow_would_reject": shadow_rej,
            "shadow_would_approve_rate": (
                round(shadow_ok / len(shadow_entries), 4) if shadow_entries else 0.0
            ),
            "auto_committed": sum(1 for e in entries if e.outcome == "AUTO_COMMITTED"),
            "escalated": sum(
                1 for e in entries if e.outcome in ("ESCALATED_COMMITTED", "ESCALATION_REQUIRED")
            ),
            "error_code_distribution": error_dist,
            "outcome_distribution": outcome_dist,
        }

    # -- audit ledger ------------------------------------------------------
    def get_audit(
        self,
        actor: Actor,
        *,
        status: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            display = self._merged_display()
            act_labels = display.get("actions") or {}
            status_labels = display.get("statuses") or _STATUS_ZH
            status_arg = status.strip().upper() if status and status.strip().upper() in ("COMMITTED", "REJECTED", "REVERTED") else None
            runs = self._filter_runs_for_actor(
                self.runtime.list_action_runs(status_arg),
                actor,
            )
            visible_ledger = self._filter_shadow_for_actor(
                self.autonomy_controller.ledger,
                actor,
            )

            ledger_by_run = {entry.run_id: entry for entry in visible_ledger}
            enriched_runs: list[dict[str, Any]] = []
            for r in reversed(runs):
                rid = str(r["run_id"])
                led = ledger_by_run.get(rid)
                diff_obj = r.get("object_diff") or {}
                act_name = str(r.get("action_type", ""))
                err_code = r.get("error_code")
                err_msg = r.get("error_message")
                mode_tag = "auto"
                if led is not None:
                    if led.effective_mode == "SHADOW":
                        mode_tag = "shadow"
                    elif led.outcome in ("ESCALATED_COMMITTED", "ESCALATION_REQUIRED"):
                        mode_tag = "escalated"
                    elif led.outcome == "AUTO_COMMITTED":
                        mode_tag = "auto"
                elif r.get("approved_by") or act_name in (
                    self.work_queue_binding.accept_op if self.work_queue_binding else "",
                    self.work_queue_binding.decline_op if self.work_queue_binding else "",
                ):
                    mode_tag = "human"
                enriched_runs.append(
                    {
                        **r,
                        "action_label": act_labels.get(act_name) or act_name,
                        "actor_display_name": self._actor_display_name(str(r.get("actor_id", ""))),
                        "status_label": status_labels.get(str(r.get("status", "")), str(r.get("status", ""))),
                        "governance_channel": mode_tag,
                        "changes": _diff_summary(
                            diff_obj,
                            title_resolver=self._resolve_object_title,
                        ),
                        "hint_zh": (
                            _translate_error_hint(err_code, err_msg, display=display)
                            if err_code
                            else ""
                        ),
                        "external_dirty_writes": 0,
                    }
                )

            shadow_entries = [
                {
                    **entry.model_dump(mode="json"),
                    "action_label": act_labels.get(entry.action) or entry.action,
                    "actor_display_name": self._actor_display_name(entry.actor_id),
                    "status_label": status_labels.get(entry.outcome, entry.outcome),
                    "hint_zh": (
                        _translate_error_hint(
                            entry.error_code,
                            entry.error_message,
                            display=display,
                        )
                        if entry.error_code
                        else ""
                    ),
                    "external_dirty_writes": 0,
                }
                for entry in reversed(visible_ledger)
            ]

            return {
                "ok": True,
                "runs": enriched_runs,
                "shadow_entries": shadow_entries,
                "shadow_report": self._build_shadow_report(visible_ledger),
                "summary": {
                    "total_runs": len(runs),
                    "committed": sum(1 for r in runs if r["status"] == "COMMITTED"),
                    "rejected": sum(1 for r in runs if r["status"] == "REJECTED"),
                    "reverted": sum(1 for r in runs if r["status"] == "REVERTED"),
                    "external_dirty_writes": 0,
                },
            }

    # -- admin endpoints (strictly role-gated) -----------------------------
    def admin_devices(self, actor: Actor) -> dict[str, Any]:
        with self._lock:
            self._require_admin_ops(actor)
            display = self._merged_display()
            obj_labels = display.get("objects") or {}
            status_labels = display.get("statuses") or _STATUS_ZH
            reg = _extract_device_registry(self.runtime)

            devices: list[dict[str, Any]] = []
            coupled_types: set[str] = set()
            if reg is not None:
                for dev in reg.list_devices():
                    if isinstance(dev, dict):
                        item = {k: v for k, v in dev.items() if k != "bridge"}
                        owned_t = list(item.get("owned_object_types") or ())
                        shared_t = list(item.get("shared_object_types") or ())
                        coupled_types.update(owned_t)
                        devices.append({**item, "domain_mode": "coupled"})
                    else:
                        coupled_types.update(dev.owned_object_types)
                        devices.append(
                            {
                                "device_id": dev.device_id,
                                "name": dev.name,
                                "kind": dev.kind,
                                "endpoint": dev.endpoint,
                                "status": dev.status,
                                "status_label": status_labels.get(dev.status, dev.status),
                                "domain_mode": "coupled",
                                "owned_object_types": list(dev.owned_object_types),
                                "shared_object_types": list(dev.shared_object_types),
                                "handled_actions": list(dev.handled_actions),
                                "allow_source_revert": bool(dev.allow_source_revert),
                                "metadata": dict(dev.metadata or {}),
                            }
                        )
            elif self.runtime.source_bridge is not None:
                devices.append(
                    {
                        "device_id": "primary_source_bridge",
                        "name": "主外部系统连接桥",
                        "kind": "source_bridge",
                        "endpoint": "bound",
                        "status": "MOUNTED",
                        "status_label": "已连接",
                        "domain_mode": "coupled",
                        "owned_object_types": [],
                        "shared_object_types": [],
                        "handled_actions": [],
                        "allow_source_revert": bool(self.runtime.source_bridge.allow_source_revert),
                    }
                )

            standalone_domains = [
                {
                    "object_type": ot_name,
                    "display_label": obj_labels.get(ot_name) or ot_name,
                    "domain_mode": "standalone",
                    "owned": bool(cls.owned_spec()),
                }
                for ot_name, cls in self.runtime.spec.object_types.items()
                if ot_name not in coupled_types
            ]

            return {
                "ok": True,
                "world_mode": self.runtime.world_mode,
                "devices": devices,
                "standalone_object_types": standalone_domains,
                "coupled_object_types": sorted(coupled_types),
            }

    def admin_get_autonomy(self, actor: Actor) -> dict[str, Any]:
        with self._lock:
            self._require_admin_ops(actor)
            return {
                "ok": True,
                "policy": self.autonomy_controller.policy.to_dict(),
                "shadow_report": self.autonomy_controller.shadow_report(),
                "recent_ledger": [
                    entry.model_dump(mode="json")
                    for entry in reversed(self.autonomy_controller.ledger[-50:])
                ],
                "external_dirty_writes": 0,
            }

    def admin_update_autonomy(
        self,
        payload: _AutonomyUpdatePayload,
        actor: Actor,
    ) -> dict[str, Any]:
        with self._lock:
            self._require_admin_ops(actor)
            cur = self.autonomy_controller.policy
            new_default_mode = payload.default_mode or cur.default_mode
            new_esc_action = (
                payload.escalation_action
                if payload.escalation_action is not None
                else cur.default_escalation_action
            )
            new_esc_role = (
                payload.escalation_assignee_role
                if payload.escalation_assignee_role is not None
                else cur.default_escalation_assignee_role
            )

            if payload.rules is not None:
                new_rules = tuple(
                    ActionAutonomyRule(
                        action=r.action,
                        roles=tuple(r.roles),
                        actor_role=r.actor_role,
                        mode=r.mode,
                        ceiling_field=r.ceiling_field,
                        max_value=r.max_value,
                        escalation_action=r.escalation_action or new_esc_action,
                        escalation_assignee_role=r.escalation_assignee_role or new_esc_role,
                    )
                    for r in payload.rules
                )
            else:
                cur_wildcard = next(
                    (r for r in cur.rules if r.action == "*" and not r.actor_role and not r.roles),
                    None,
                )
                other_rules = [r for r in cur.rules if r is not cur_wildcard]
                eff_max = (
                    payload.max_value
                    if payload.max_value is not None
                    else (
                        cur_wildcard.max_value
                        if cur_wildcard and cur_wildcard.max_value is not None
                        else 500_000.0
                    )
                )
                eff_field = (
                    payload.ceiling_field
                    if payload.ceiling_field is not None
                    else (cur_wildcard.ceiling_field if cur_wildcard else None)
                )
                new_wildcard = ActionAutonomyRule(
                    action="*",
                    mode=new_default_mode,
                    ceiling_field=eff_field,
                    max_value=eff_max,
                    escalation_action=new_esc_action,
                    escalation_assignee_role=new_esc_role,
                )
                new_rules = (new_wildcard, *other_rules)

            updated_policy = AutonomyPolicy(
                default_mode=new_default_mode,
                default_escalation_action=new_esc_action,
                default_escalation_assignee_role=new_esc_role,
                emergency_halt=cur.emergency_halt,
                halted_roles=cur.halted_roles,
                halt_reason=cur.halt_reason,
                rules=new_rules,
            )
            self.autonomy_controller.policy = updated_policy
            return {
                "ok": True,
                "policy": updated_policy.to_dict(),
                "shadow_report": self.autonomy_controller.shadow_report(),
                "external_dirty_writes": 0,
            }

    def admin_org(self, actor: Actor) -> dict[str, Any]:
        with self._lock:
            self._require_admin_ops(actor)
            units_out: list[dict[str, Any]] = []
            members_out: list[dict[str, Any]] = []
            if self.org_directory is not None:
                units_out = [
                    {
                        "unit_id": u.unit_id,
                        "name": u.name,
                        "parent_id": u.parent_id,
                        "unit_kind": u.unit_kind,
                        "scope_tag": u.scope_tag,
                    }
                    for u in self.org_directory.list_units()
                ]
                for m in self.org_directory.list_members():
                    try:
                        resolved_actor = self.org_directory.resolve_actor(m.user_id)
                        eff_tags = sorted(resolved_actor.clearance_tags)
                    except OrgAuthorityError:
                        eff_tags = []
                    members_out.append(
                        {
                            "user_id": m.user_id,
                            "display_name": m.display_name,
                            "role": m.role,
                            "unit_id": m.unit_id,
                            "title": m.title,
                            "active": m.active,
                            "clearance_tags": eff_tags,
                        }
                    )

            behavior = describe_behavior(self.runtime.spec, actor=actor)
            return {
                "ok": True,
                "units": units_out,
                "members": members_out,
                "roles": behavior["roles"],
            }

    # -- NL assistant (Pure M2 LLM sandbox agent + offline fallback) -------
    @staticmethod
    def _build_m2_llm_tools() -> list[dict[str, Any]]:
        """Declare strictly read + isolated-sandbox tools (never primary write/promote)."""
        return [
            {
                "type": "function",
                "function": {
                    "name": "list_objects",
                    "description": "查询当前用户权限可见范围内的本体对象列表（可查主世界或当前平行沙盘）。执行任何修改动作前应先调用本工具匹配对象主键与当前字段。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "object_type": {
                                "type": "string",
                                "description": "本体对象类型名称",
                            },
                            "in_sandbox": {
                                "type": "boolean",
                                "description": "是否读取当前平行沙盘分支状态；默认 false 读主世界",
                            },
                        },
                        "required": ["object_type"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "run_sandbox_action",
                    "description": "在当前用户专属的隔离平行沙盘（runtime.fork）中试演一次受治理动作，绝不修改真实主世界。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "action_name": {
                                "type": "string",
                                "description": "要执行的动作内部名称",
                            },
                            "params": {
                                "type": "object",
                                "description": "传递给该动作的参数字典",
                            },
                        },
                        "required": ["action_name", "params"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_sandbox_diff",
                    "description": "获取当前平行沙盘相对真实主世界的全部对象新建/属性变更/删除差异。",
                    "parameters": {
                        "type": "object",
                        "properties": {},
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "run_function",
                    "description": "调用只读本体聚合或衍生查询函数（支持在主世界或当前沙盘运行）。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "fn_name": {
                                "type": "string",
                                "description": "只读函数内部名称",
                            },
                            "params": {
                                "type": "object",
                                "description": "函数参数字典",
                            },
                            "in_sandbox": {
                                "type": "boolean",
                                "description": "是否在当前平行沙盘中求值，默认 false",
                            },
                        },
                        "required": ["fn_name"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_audit_summary",
                    "description": "查询当前用户权限可见范围内的审计运行记录摘要与最近合规拦截情况。",
                    "parameters": {
                        "type": "object",
                        "properties": {},
                    },
                },
            },
        ]

    @staticmethod
    def _sanitize_llm_history(
        raw_history: Sequence[Mapping[str, Any]] | None,
    ) -> list[dict[str, str]]:
        cleaned: list[dict[str, str]] = []
        for entry in raw_history or ():
            if not isinstance(entry, Mapping):
                continue
            role = str(entry.get("role") or "").strip().lower()
            content = entry.get("content")
            if role in ("user", "assistant") and isinstance(content, str):
                text = content.strip()
                if text:
                    cleaned.append({"role": role, "content": text[:1200]})
        return cleaned[-8:]

    def _build_m2_llm_system_prompt(
        self,
        actor: Actor,
        active_sid: str | None,
        *,
        customer_surface: bool = False,
    ) -> str:
        """Build a 100% domain-agnostic system prompt purely from spec + merged display."""
        display = self._merged_display()
        obj_labels = display.get("objects") or {}
        act_labels = display.get("actions") or {}
        fn_labels = display.get("functions") or {}
        field_labels = display.get("fields") or {}
        status_labels = display.get("statuses") or {}
        value_labels = display.get("values") or {}
        role_labels = display.get("roles") or {}

        scoped_tbox = describe_tbox(self.runtime.spec, actor=actor)
        scoped_behavior = describe_behavior(self.runtime.spec, actor=actor)
        scoped_action_names = [a["name"] for a in scoped_behavior["actions"]]
        prof = self._actor_profile(actor)

        entities_info: list[dict[str, Any]] = []
        for ot_desc in scoped_tbox["object_types"]:
            ot_name = ot_desc["name"]
            cls = self.runtime.spec.object_types.get(ot_name)
            fields_brief = []
            for f in ot_desc.get("fields", ()):
                fname = f["name"]
                f_info: dict[str, Any] = {
                    "name": fname,
                    "label": field_labels.get(fname) or fname,
                    "type": f.get("type"),
                }
                if f.get("masked"):
                    f_info["masked"] = True
                if f.get("choices"):
                    f_info["choices"] = list(f["choices"])
                fields_brief.append(f_info)
            entities_info.append(
                {
                    "name": ot_name,
                    "display_label": obj_labels.get(ot_name) or ot_name,
                    "primary_key": ot_desc.get("primary_key"),
                    "status_field": ot_desc.get("status_field"),
                    "transitions": (
                        self.runtime.spec.get_object_type_def(ot_name).transitions
                        if ot_name in self.runtime.spec.object_types
                        else {}
                    ),
                    "fields": fields_brief,
                }
            )

        actions_info: list[dict[str, Any]] = []
        for aname in scoped_action_names:
            act_def = self.runtime.spec.actions.get(aname)
            if act_def is None:
                continue
            pschema = _enrich_action_params_schema(act_def)
            actions_info.append(
                {
                    "name": aname,
                    "display_label": act_labels.get(aname) or aname,
                    "description": str(act_def.description or ""),
                    "touched_object_types": list(act_def.touched_object_types or ()),
                    "params_schema": {
                        "properties": pschema.get("properties", {}),
                        "required": pschema.get("required", []),
                    },
                }
            )

        functions_info = [
            {
                "name": fn_name,
                "display_label": fn_labels.get(fn_name) or fn_name,
                "description": str(fn_def.description or ""),
            }
            for fn_name, fn_def in sorted(self.runtime.spec.functions.items())
        ]

        vocab_hints: dict[str, str] = {}
        for bucket in (value_labels, status_labels):
            for k, v in bucket.items():
                ks = str(k).strip()
                vs = str(v).strip()
                if ks and vs and ks not in vocab_hints:
                    vocab_hints[ks] = vs

        presets_hint = [
            {
                "title": p.get("title"),
                "steps": p.get("steps", []),
            }
            for p in self._visible_sandbox_presets(actor)[:6]
        ]

        catalog = {
            "actor": {
                "actor_id": actor.actor_id,
                "display_name": prof.get("display_name"),
                "role": actor.role,
                "role_label": role_labels.get(actor.role) or prof.get("title") or actor.role,
                "clearance_tags": sorted(actor.clearance_tags),
            },
            "active_sandbox_id": active_sid,
            "object_types": entities_info,
            "allowed_actions": actions_info,
            "read_only_functions": functions_info,
            "role_dictionary": dict(role_labels),
            "actor_directory": {
                aid: f"{p.display_name}（{p.title or role_labels.get(p.role, p.role)}）"
                for aid, p in self._demo_profiles.items()
            },
            "value_dictionary": dict(list(vocab_hints.items())[:40]),
            "sandbox_preset_examples": presets_hint,
        }
        catalog_json = json.dumps(catalog, ensure_ascii=False)
        surface_tone = (
            "6. **面向业务人员的纯中文人话表达**：回复正文中必须统一使用目录中的中文展示名"
            "（对象 display_label、动作 display_label、字段 label、岗位 role_dictionary、"
            "人员 actor_directory、状态与范围 value_dictionary），严禁在回复正文中暴露"
            "蛇形或驼峰英文代码标识（如英文动作标识、字段英文键名、岗位英文角色名、系统账号 ID 或权限标签），"
            "仅可保留业务编号；同时不要提及底层技术名词，始终以业务协同助手身份交流。\n\n"
            if customer_surface
            else "6. **全程使用中文业务名称**：回复正文中必须优先使用目录中的中文展示名"
            "（对象 display_label、动作 display_label、字段 label、岗位 role_dictionary、"
            "人员 actor_directory、状态与范围 value_dictionary），严禁在面向用户的摘要里"
            "直接裸露蛇形或驼峰英文代码标识，仅可保留业务编号。\n\n"
        )
        return (
            "你是运行在受治理智能控制台上的 AI 数字智能管家（沙盘推演与业务协同助手）。\n"
            "严格遵守以下运行规范：\n"
            "1. 当用户请求查询记录、执行操作、改变状态或进行假设推演时，先调用 `list_objects` 查看可见对象，依据标题、呼号或属性匹配真实主键编号（严禁臆测不存在的主键或字段值；相同参数的只读查询勿重复多次调用）。\n"
            "2. 所有状态变更只能通过 `run_sandbox_action` 在隔离平行沙盘中执行，绝对不会污染真实主世界；若用户未明确某个有参考示例或最小正值的参数，优先使用参数 schema 默认值或预设示例中的典型值（切忌传入越界或负值导致不必要的参数错误）。\n"
            "3. 将自然语言描述映射为对应类型和动作声明中的精确代码值（参考 `value_dictionary` 与字段可选项）。\n"
            "4. 若权限校验、行级隔离或业务规则护栏拒绝执行，请如实说明业务拦截原因，绝不编造成功结果。\n"
            "5. 成功在沙盘推演后，用简洁清晰的中文汇报动作结果与前后差异对比，明确指出真实数据零改动，并提示用户可点击下方卡片查看详情或进入演练核对。\n"
            f"{surface_tone}"
            f"当前权限作用域内的业务目录：\n{catalog_json}"
        )

    def _execute_m2_assistant_tool(
        self,
        tool_name: str,
        raw_args: Mapping[str, Any],
        actor: Actor,
        sandbox_holder: dict[str, Any],
        tool_trace: list[dict[str, Any]],
        discovered_objects: list[dict[str, Any]],
    ) -> dict[str, Any]:
        with self._lock:
            display = self._merged_display()
            obj_labels = display.get("objects") or {}
            act_labels = display.get("actions") or {}
            fn_labels = display.get("functions") or {}
            role_labels = display.get("roles") or {}
            status_labels = display.get("statuses") or {}
            value_labels = display.get("values") or {}
            active_sid: str | None = sandbox_holder.get("sid")

            if tool_name == "list_objects":
                ot_name = str(raw_args.get("object_type") or "").strip()
                in_sbx = bool(raw_args.get("in_sandbox", False))
                rt_override = None
                if in_sbx and active_sid:
                    rt_override = self._require_sandbox(active_sid, actor).fork_runtime
                ot_label = obj_labels.get(ot_name) or ot_name or "对象"
                try:
                    listed = self.list_objects(ot_name, actor, runtime_override=rt_override)
                except (OpenOntologyError, ValueError) as exc:
                    err_code = getattr(exc, "code", None) or "UNKNOWN_OBJECT_TYPE"
                    tool_trace.append(
                        {"tool": "list_objects", "summary": f"查询 {ot_label} 失败", "ok": False}
                    )
                    return {"ok": False, "error_code": err_code, "error": str(exc)}
                compact_items = [
                    {
                        "object_id": it["object_id"],
                        "title": it["title"],
                        "properties": it["properties"],
                    }
                    for it in listed["items"][:25]
                ]
                wq = self.work_queue_binding
                for it in compact_items[:6]:
                    props = it.get("properties") or {}
                    raw_title = str(it["title"] or it["object_id"])
                    title_zh = str(
                        act_labels.get(raw_title)
                        or obj_labels.get(raw_title)
                        or status_labels.get(raw_title)
                        or value_labels.get(raw_title)
                        or raw_title
                    )
                    subtitle = f"编号 {it['object_id']}"
                    if wq is not None and listed["object_type"] == wq.object_type and isinstance(props, Mapping):
                        req_act = str(props.get(wq.intent_action_field) or "").strip()
                        ass_role = str(props.get(wq.assignee_role_field) or "").strip()
                        st_val = str(props.get(wq.status_field) or "").strip()
                        parts: list[str] = []
                        if req_act:
                            parts.append(f"操作：{act_labels.get(req_act) or req_act}")
                        if ass_role:
                            parts.append(f"负责岗位：{role_labels.get(ass_role) or ass_role}")
                        if st_val:
                            parts.append(
                                f"状态：{status_labels.get(st_val) or value_labels.get(st_val) or st_val}"
                            )
                        if parts:
                            subtitle = " · ".join(parts)
                    elif isinstance(props, Mapping) and props.get("status"):
                        st_raw = str(props["status"])
                        st_zh = str(status_labels.get(st_raw) or value_labels.get(st_raw) or st_raw)
                        subtitle = f"编号 {it['object_id']} · 状态：{st_zh}"
                    discovered_objects.append(
                        {
                            "object_type": listed["object_type"],
                            "object_id": it["object_id"],
                            "title": f"{listed['display_label']} · {title_zh}",
                            "subtitle": subtitle,
                        }
                    )
                tool_trace.append(
                    {
                        "tool": "list_objects",
                        "summary": f"查询 {listed['display_label']}（{listed['count']} 条）",
                        "ok": True,
                    }
                )
                return {
                    "ok": True,
                    "object_type": listed["object_type"],
                    "display_label": listed["display_label"],
                    "primary_key": listed["primary_key"],
                    "count": listed["count"],
                    "in_sandbox": bool(in_sbx and active_sid),
                    "items": compact_items,
                }

            if tool_name == "run_sandbox_action":
                action_name = str(raw_args.get("action_name") or "").strip()
                raw_params = raw_args.get("params")
                params_dict = dict(raw_params) if isinstance(raw_params, Mapping) else {}
                act_label = act_labels.get(action_name) or action_name or "未知动作"

                if not active_sid:
                    created = self.create_sandbox(actor)
                    active_sid = str(created["sandbox_id"])
                    sandbox_holder["sid"] = active_sid
                else:
                    self._require_sandbox(active_sid, actor)

                try:
                    sub = self.submit_sandbox_action(
                        active_sid,
                        _SandboxSubmitRequest(
                            steps=[_SandboxSubmitStep(action=action_name, params=params_dict)]
                        ),
                        actor,
                    )
                except (OpenOntologyError, ValueError) as exc:
                    err_code = getattr(exc, "code", None) or "SANDBOX_STEP_REJECTED"
                    hint = _translate_error_hint(err_code, str(exc), display=display)
                    tool_trace.append(
                        {
                            "tool": "run_sandbox_action",
                            "summary": f"沙盘执行 {act_label}（拦截：{err_code}）",
                            "ok": False,
                        }
                    )
                    return {
                        "ok": False,
                        "sandbox_id": active_sid,
                        "error_code": err_code,
                        "error": str(exc),
                        "hint_zh": hint,
                    }

                diff = self.diff_sandbox(active_sid, actor)
                sandbox_holder["last_diff"] = diff
                if sub.get("ok"):
                    tool_trace.append(
                        {
                            "tool": "run_sandbox_action",
                            "summary": f"沙盘执行 {act_label}（{diff['total_changes']} 项变更）",
                            "ok": True,
                        }
                    )
                else:
                    err_code = str(sub.get("error_code") or "REJECTED")
                    tool_trace.append(
                        {
                            "tool": "run_sandbox_action",
                            "summary": f"沙盘执行 {act_label}（拦截：{err_code}）",
                            "ok": False,
                        }
                    )
                return {
                    "ok": bool(sub.get("ok")),
                    "sandbox_id": active_sid,
                    "step_results": sub.get("step_results", []),
                    "diff_summary": {
                        "step_count": diff["step_count"],
                        "total_changes": diff["total_changes"],
                        "updated": diff["updated"],
                        "created": diff["created"],
                        "deleted": diff["deleted"],
                    },
                    "error_code": sub.get("error_code"),
                    "error": sub.get("error"),
                    "hint_zh": sub.get("hint_zh"),
                    "primary_fingerprint_unchanged": sub.get("primary_fingerprint_unchanged", True),
                }

            if tool_name == "get_sandbox_diff":
                if not active_sid:
                    tool_trace.append(
                        {"tool": "get_sandbox_diff", "summary": "当前尚无沙盘改动", "ok": True}
                    )
                    return {
                        "ok": True,
                        "sandbox_id": None,
                        "step_count": 0,
                        "total_changes": 0,
                        "updated": [],
                        "created": [],
                        "deleted": [],
                    }
                diff = self.diff_sandbox(active_sid, actor)
                sandbox_holder["last_diff"] = diff
                tool_trace.append(
                    {
                        "tool": "get_sandbox_diff",
                        "summary": f"核对沙盘差异（{diff['step_count']} 步 · {diff['total_changes']} 项）",
                        "ok": True,
                    }
                )
                return diff

            if tool_name == "run_function":
                fn_name = str(raw_args.get("fn_name") or "").strip()
                raw_params = raw_args.get("params")
                params_dict = dict(raw_params) if isinstance(raw_params, Mapping) else {}
                in_sbx = bool(raw_args.get("in_sandbox", False))
                fn_label = fn_labels.get(fn_name) or fn_name or "函数"
                rt_target = self.runtime
                if in_sbx and active_sid:
                    rt_target = self._require_sandbox(active_sid, actor).fork_runtime
                try:
                    result = rt_target.call_function(fn_name, params_dict, actor)
                    tool_trace.append(
                        {"tool": "run_function", "summary": f"计算指标 {fn_label}", "ok": True}
                    )
                    return {
                        "ok": True,
                        "function": fn_name,
                        "in_sandbox": bool(in_sbx and active_sid),
                        "result": result,
                    }
                except (OpenOntologyError, ValidationError, ValueError) as exc:
                    err_code = getattr(exc, "code", None) or "FUNCTION_ERROR"
                    tool_trace.append(
                        {"tool": "run_function", "summary": f"计算 {fn_label} 失败", "ok": False}
                    )
                    return {"ok": False, "error_code": err_code, "error": str(exc)}

            if tool_name == "get_audit_summary":
                aud = self.get_audit(actor)
                tool_trace.append(
                    {
                        "tool": "get_audit_summary",
                        "summary": f"检索审计记录（{aud['summary']['total_runs']} 条）",
                        "ok": True,
                    }
                )
                compact_runs = [
                    {
                        "run_id": r["run_id"],
                        "action_type": r["action_type"],
                        "action_label": r["action_label"],
                        "status": r["status"],
                        "error_code": r.get("error_code"),
                        "hint_zh": r.get("hint_zh"),
                    }
                    for r in aud["runs"][:8]
                ]
                return {"ok": True, "summary": aud["summary"], "recent_runs": compact_runs}

            tool_trace.append(
                {"tool": tool_name, "summary": f"未知工具 {tool_name}", "ok": False}
            )
            return {
                "ok": False,
                "error_code": "UNKNOWN_TOOL",
                "error": f"unsupported tool {tool_name!r}",
            }

    def _iter_llm_sandbox_assistant_events(
        self,
        question: str,
        payload: _AssistantPayload,
        actor: Actor,
        *,
        initial_sid: str | None,
        cfg: _LlmEndpointConfig | None,
        model_label: str,
        emit_delta: bool = True,
        customer_surface: bool = False,
    ) -> Iterator[tuple[str, dict[str, Any]]]:
        """Run multi-round OpenAI tool-calling loop yielding real-time SSE events."""
        with self._lock:
            if initial_sid:
                self._require_sandbox(initial_sid, actor)
            sys_prompt = self._build_m2_llm_system_prompt(
                actor,
                initial_sid,
                customer_surface=customer_surface,
            )
        tools = self._build_m2_llm_tools()
        history = self._sanitize_llm_history(payload.history)

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": sys_prompt},
            *history,
            {"role": "user", "content": question},
        ]

        readonly_tools = frozenset(
            {"list_objects", "get_sandbox_diff", "run_function", "get_audit_summary"}
        )
        readonly_tool_cache: dict[tuple[str, str], dict[str, Any]] = {}
        sandbox_holder: dict[str, Any] = {"sid": initial_sid, "last_diff": None}
        tool_trace: list[dict[str, Any]] = []
        discovered_objects: list[dict[str, Any]] = []
        final_reply = ""
        llm_error_note = ""
        streamed_text = False

        def _invoke_once(body: Mapping[str, Any]) -> Iterator[tuple[str, Any]]:
            if self.assistant_llm_client is not None:
                resp = self.assistant_llm_client(dict(body))
                choices = resp.get("choices") if isinstance(resp, Mapping) else None
                if not isinstance(choices, list) or not choices:
                    raise RuntimeError("LLM returned empty choices")
                first = choices[0]
                msg = first.get("message") if isinstance(first, Mapping) else None
                if not isinstance(msg, Mapping):
                    raise RuntimeError("LLM returned invalid choice message")
                raw_tcs = msg.get("tool_calls") or []
                content_str = str(msg.get("content") or "")
                if not raw_tcs and content_str.strip() and emit_delta:
                    for ch in _iter_text_chunks(content_str.strip()):
                        yield ("delta", ch)
                yield ("message", msg)
                return

            assert cfg is not None
            for ev in _default_openai_compatible_chat_stream(cfg, body, timeout_s=45.0):
                if ev["type"] == "delta":
                    if emit_delta and ev.get("text"):
                        yield ("delta", str(ev["text"]))
                elif ev["type"] == "message":
                    yield ("message", ev["message"])

        try:
            for _ in range(5):
                msg: Mapping[str, Any] = {}
                for kind, item in _invoke_once(
                    {
                        "model": model_label,
                        "messages": messages,
                        "tools": tools,
                        "tool_choice": "auto",
                        "temperature": 0.1,
                    }
                ):
                    if kind == "delta":
                        streamed_text = True
                        yield ("tool_or_delta_marker" if False else "delta", {"text": item})
                    elif kind == "message":
                        msg = item
                raw_tool_calls = msg.get("tool_calls") or []
                if not raw_tool_calls:
                    final_reply = str(msg.get("content") or "").strip()
                    break

                assistant_turn: dict[str, Any] = {
                    "role": "assistant",
                    "content": msg.get("content") or "",
                    "tool_calls": [dict(tc) for tc in raw_tool_calls],
                }
                if msg.get("reasoning_content") is not None:
                    assistant_turn["reasoning_content"] = msg.get("reasoning_content")
                messages.append(assistant_turn)

                for tc in raw_tool_calls:
                    tc_id = str(tc.get("id") or f"tc-{uuid.uuid4().hex[:8]}")
                    fn_obj = tc.get("function") if isinstance(tc, Mapping) else None
                    t_name = str(fn_obj.get("name") or "") if isinstance(fn_obj, Mapping) else ""
                    raw_args_val = (
                        fn_obj.get("arguments") if isinstance(fn_obj, Mapping) else {}
                    )
                    parsed_args: dict[str, Any] = {}
                    if isinstance(raw_args_val, Mapping):
                        parsed_args = dict(raw_args_val)
                    elif isinstance(raw_args_val, str) and raw_args_val.strip():
                        try:
                            loaded = json.loads(raw_args_val)
                            if isinstance(loaded, Mapping):
                                parsed_args = dict(loaded)
                        except json.JSONDecodeError:
                            parsed_args = {}

                    cache_key = (
                        t_name,
                        json.dumps(
                            parsed_args,
                            ensure_ascii=False,
                            sort_keys=True,
                            default=str,
                        ),
                    )
                    if t_name in readonly_tools and cache_key in readonly_tool_cache:
                        t_res = copy.deepcopy(readonly_tool_cache[cache_key])
                    else:
                        t_res = self._execute_m2_assistant_tool(
                            t_name,
                            parsed_args,
                            actor,
                            sandbox_holder,
                            tool_trace,
                            discovered_objects,
                        )
                        if tool_trace:
                            yield ("tool", dict(tool_trace[-1]))
                        if t_name == "run_sandbox_action":
                            readonly_tool_cache.clear()
                        elif (
                            t_name in readonly_tools
                            and isinstance(t_res, Mapping)
                            and t_res.get("ok")
                        ):
                            readonly_tool_cache[cache_key] = copy.deepcopy(dict(t_res))
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc_id,
                            "content": json.dumps(t_res, ensure_ascii=False),
                        }
                    )

            if not final_reply and tool_trace:
                try:
                    s_msg: Mapping[str, Any] = {}
                    for kind, item in _invoke_once(
                        {
                            "model": model_label,
                            "messages": messages,
                            "temperature": 0.1,
                        }
                    ):
                        if kind == "delta":
                            streamed_text = True
                            yield ("delta", {"text": item})
                        elif kind == "message":
                            s_msg = item
                    final_reply = str(s_msg.get("content") or "").strip()
                except Exception:
                    final_reply = ""
        except Exception as exc:
            raw_err = f"大模型推演调用暂时不可用（{str(exc)[:160]}）。"
            llm_error_note = (
                translate_customer_error(
                    "ASSISTANT_UNAVAILABLE", raw_err, display=self._merged_display()
                )
                if customer_surface
                else raw_err
            )

        final_sid: str | None = sandbox_holder.get("sid")
        final_diff: dict[str, Any] | None = None
        if final_sid:
            with self._lock:
                try:
                    final_diff = self.diff_sandbox(final_sid, actor)
                except OpenOntologyError:
                    final_diff = None

        cards: list[dict[str, Any]] = []
        highlights: list[dict[str, str]] = []
        if final_sid and final_diff and int(final_diff.get("step_count", 0)) > 0:
            step_count = int(final_diff["step_count"])
            total_changes = int(final_diff["total_changes"])
            cards.append(
                {
                    "kind": "sandbox_session",
                    "title": "平行沙盘推演已就绪",
                    "subtitle": f"共 {step_count} 步推演 · {total_changes} 项变更（点击进入沙盘核对或晋升落盘）",
                    "sandbox_id": final_sid,
                    "route": "/sandbox",
                }
            )
            highlights = [
                {"label": "沙盘推演步数", "value": str(step_count)},
                {"label": "变更记录数", "value": str(total_changes)},
                {"label": "主世界脏写", "value": "0"},
            ]
        elif discovered_objects:
            unique_obj_count = len(
                {
                    (str(item["object_type"]), str(item["object_id"]))
                    for item in discovered_objects
                }
            )
            highlights = [
                {"label": "已检索对象", "value": str(unique_obj_count)},
                {"label": "主世界脏写", "value": "0"},
            ]

        seen_obj_keys: set[tuple[str, str]] = set()
        for item in discovered_objects:
            k = (str(item["object_type"]), str(item["object_id"]))
            if k in seen_obj_keys:
                continue
            seen_obj_keys.add(k)
            cards.append(
                {
                    "kind": "object",
                    "title": item["title"],
                    "subtitle": item["subtitle"],
                    "object_type": item["object_type"],
                    "object_id": item["object_id"],
                }
            )
            if len(cards) >= 6:
                break

        if llm_error_note:
            reply_text = llm_error_note
        elif final_reply:
            reply_text = final_reply
        elif final_diff and int(final_diff.get("step_count", 0)) > 0:
            reply_text = (
                f"已在隔离平行沙盘 {final_sid} 完成 {final_diff['step_count']} 步推演"
                f"（涉及 {final_diff['total_changes']} 项变更），主世界保持零脏写。"
            )
        else:
            reply_text = "已完成当前权限作用域内的检索分析。"

        if emit_delta and not streamed_text and reply_text:
            for ch in _iter_text_chunks(reply_text):
                yield ("delta", {"text": ch})

        done_payload = {
            "ok": True,
            "reply": reply_text,
            "highlights": highlights,
            "cards": cards,
            "assistant_mode": "llm_sandbox",
            "assistant_model": model_label,
            "sandbox_id": final_sid,
            "tool_trace": tool_trace,
            "rls_scope": sorted(actor.clearance_tags),
        }
        yield ("done", done_payload)

    def _run_llm_sandbox_assistant(
        self,
        question: str,
        payload: _AssistantPayload,
        actor: Actor,
        *,
        initial_sid: str | None,
        cfg: _LlmEndpointConfig | None,
        model_label: str,
        customer_surface: bool = False,
    ) -> dict[str, Any]:
        """Run synchronous OpenAI tool-calling loop by draining the shared SSE event stream."""
        done_result: dict[str, Any] = {}
        for ev_name, ev_data in self._iter_llm_sandbox_assistant_events(
            question,
            payload,
            actor,
            initial_sid=initial_sid,
            cfg=cfg,
            model_label=model_label,
            emit_delta=False,
            customer_surface=customer_surface,
        ):
            if ev_name == "done":
                done_result = ev_data
        return done_result

    def stream_assistant_chat(
        self,
        payload: _AssistantPayload,
        actor: Actor,
        *,
        customer_surface: bool = False,
    ) -> Iterator[str]:
        """Stream ``/api/assistant/chat/stream`` Server-Sent Events cleanly."""
        try:
            with self._lock:
                question = (payload.message or payload.question or "").strip()
                raw_sid = (payload.sandbox_id or "").strip() if payload.sandbox_id else ""
                if raw_sid:
                    self._require_sandbox(raw_sid, actor)
                llm_ready, cfg, model_label = self._resolve_llm_mode_and_cfg()

            if not question or not llm_ready:
                res = self.assistant_chat(payload, actor)
                for trace in res.get("tool_trace") or ():
                    yield _format_sse_event("tool", dict(trace))
                for ch in _iter_text_chunks(str(res.get("reply") or "")):
                    yield _format_sse_event("delta", {"text": ch})
                yield _format_sse_event("done", res)
                return

            for ev_name, ev_data in self._iter_llm_sandbox_assistant_events(
                question,
                payload,
                actor,
                initial_sid=raw_sid or None,
                cfg=cfg,
                model_label=model_label or "deepseek-flash",
                emit_delta=True,
                customer_surface=customer_surface,
            ):
                yield _format_sse_event(ev_name, ev_data)
        except Exception as exc:
            err_code = getattr(exc, "code", None) or "ASSISTANT_ERROR"
            msg = (
                translate_customer_error(
                    err_code, str(exc), display=self._merged_display()
                )
                if customer_surface
                else str(exc)
            )
            yield _format_sse_event("error", {"ok": False, "error_code": err_code, "message": msg})

    def assistant_chat(
        self,
        payload: _AssistantPayload,
        actor: Actor,
        *,
        customer_surface: bool = False,
    ) -> dict[str, Any]:
        with self._lock:
            question = (payload.message or payload.question or "").strip()
            raw_sid = (payload.sandbox_id or "").strip() if payload.sandbox_id else ""
            if raw_sid:
                self._require_sandbox(raw_sid, actor)

            llm_ready, cfg, model_label = self._resolve_llm_mode_and_cfg()
            if not question:
                return {
                    "ok": True,
                    "reply": "请输入您想查询的运行指标、记录异常、待办审批或假设推演问题。",
                    "highlights": [],
                    "cards": [],
                    "assistant_mode": "llm_sandbox" if llm_ready else "offline_fallback",
                    "assistant_model": model_label,
                    "sandbox_id": raw_sid or None,
                    "tool_trace": [],
                    "rls_scope": sorted(actor.clearance_tags),
                }

            if not llm_ready:
                if self.assistant_responder is not None:
                    visible_runs = self._filter_runs_for_actor(
                        self.runtime.list_action_runs(),
                        actor,
                    )
                    custom = self.assistant_responder(
                        self.runtime,
                        actor,
                        question,
                        {
                            "display": self._merged_display(),
                            "work_queue": (
                                self.work_queue_binding.model_dump(mode="json")
                                if self.work_queue_binding
                                else None
                            ),
                            "visible_presets": self._visible_sandbox_presets(actor),
                            "visible_runs": visible_runs,
                            "visible_rejected_runs": [
                                r for r in visible_runs if r.get("status") == "REJECTED"
                            ],
                        },
                    )
                    return {
                        "ok": True,
                        **custom,
                        "assistant_mode": "offline_fallback",
                        "assistant_model": None,
                        "sandbox_id": raw_sid or custom.get("sandbox_id"),
                        "tool_trace": custom.get("tool_trace", []),
                        "rls_scope": sorted(actor.clearance_tags),
                    }

                offline = self._generic_m2_assistant(question, actor)
                if raw_sid and not offline.get("sandbox_id"):
                    offline["sandbox_id"] = raw_sid
                return offline

        # Release self._lock before issuing external LLM network I/O
        return self._run_llm_sandbox_assistant(
            question,
            payload,
            actor,
            initial_sid=raw_sid or None,
            cfg=cfg,
            model_label=model_label or "deepseek-flash",
            customer_surface=customer_surface,
        )

    def _generic_m2_assistant(self, question: str, actor: Actor) -> dict[str, Any]:
        display = self._merged_display()
        obj_labels = display.get("objects") or {}
        role_labels = display.get("roles") or {}
        act_labels = display.get("actions") or {}
        type_summaries: list[str] = []
        matched_cards: list[dict[str, Any]] = []
        lower_q = question.lower()
        total_visible = 0

        for ot_name, cls in self.runtime.spec.object_types.items():
            visible = self.runtime.query_objects(cls, actor)
            total_visible += len(visible)
            ot_label = obj_labels.get(ot_name) or ot_name
            if visible:
                type_summaries.append(f"{ot_label} {len(visible)} 条")
            for obj in visible:
                oid = obj.primary_key_value()
                title = obj.title_value() or oid
                blob = f"{ot_name} {ot_label} {oid} {title} {obj.to_properties()}".lower()
                if any(tok in blob for tok in lower_q.split() if len(tok) >= 2):
                    matched_cards.append(
                        {
                            "kind": "object",
                            "title": f"{ot_label} · {title}",
                            "subtitle": f"编号 {oid}",
                            "object_type": ot_name,
                            "object_id": oid,
                        }
                    )
                elif ot_name.lower() in lower_q or ot_label.lower() in lower_q:
                    matched_cards.append(
                        {
                            "kind": "object",
                            "title": f"{ot_label} · {title}",
                            "subtitle": f"编号 {oid}",
                            "object_type": ot_name,
                            "object_id": oid,
                        }
                    )

        runs = self._filter_runs_for_actor(
            self.runtime.list_action_runs(),
            actor,
        )
        rejected = [r for r in runs if r["status"] == "REJECTED"]
        prof = self._actor_profile(actor)
        role_zh = role_labels.get(actor.role) or prof.get("title") or actor.role
        reply = (
            f"当前以「{prof['display_name']}（{role_zh}）」权限视角共检索到 "
            f"{total_visible} 条可见记录：" + ("、".join(type_summaries[:6]) or "暂无数据") + "。"
        )
        if rejected:
            last_rej = rejected[-1]
            act_zh = act_labels.get(last_rej["action_type"]) or last_rej["action_type"]
            err_zh = _translate_error_hint(
                last_rej.get("error_code"),
                last_rej.get("error_message"),
                display=display,
            )
            reply += (
                f" 最近一次红线拦截为「{act_zh}」"
                + (f"（{err_zh}）" if err_zh else "。")
            )

        action_intent_tokens = (
            "沙盘",
            "推演",
            "模拟",
            "试演",
            "执行",
            "修改",
            "更新",
            "变更",
            "跃迁",
            "创建",
            "删除",
            "sandbox",
            "execute",
        )
        mentions_action = any(tok in lower_q for tok in action_intent_tokens) or any(
            aname.lower() in lower_q or str(act_labels.get(aname) or "").lower() in lower_q
            for aname in self.runtime.spec.actions
            if len(aname) >= 2
        )
        if mentions_action:
            reply += (
                "（当前处于离线检索模式，未连接大模型推理引擎来自动执行动作；"
                "请在环境变量配置 DEEPSEEK_API_KEY 后重启控制台，或前往「平行沙盘推演」页面手动试演。）"
            )

        return {
            "ok": True,
            "reply": reply,
            "highlights": [
                {"label": "可见对象总数", "value": str(total_visible)},
                {"label": "累计审计记录", "value": str(len(runs))},
                {"label": "红线拦截次数", "value": str(len(rejected))},
            ],
            "cards": matched_cards[:6],
            "assistant_mode": "offline_fallback",
            "assistant_model": None,
            "sandbox_id": None,
            "tool_trace": [],
            "rls_scope": sorted(actor.clearance_tags),
        }

    # -- Business-Expert Live Modeling Assistant ---------------------------
    @staticmethod
    def _build_m1_expert_tools(*, allow_live_edit: bool = True) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = [
            {
                "type": "function",
                "function": {
                    "name": "inspect_m1_blueprint",
                    "description": "查看当前业务模型的实体、字段、关联关系、状态流转与业务规则。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "object_type": {
                                "type": "string",
                                "description": "可选：仅查看指定实体的详细字段、关联与流转规则。",
                            }
                        },
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "run_static_check",
                    "description": "对当前业务模型执行完整健康体检，核对结构完整性与状态流转闭环。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "force_refresh": {"type": "boolean"},
                        },
                    },
                },
            },
        ]
        if allow_live_edit:
            tools.extend(
                [
                    {
                        "type": "function",
                        "function": {
                            "name": "add_entity_field",
                            "description": "在线给指定业务实体新增属性字段并立即生效（自动赋默认值并生成字段设置动作，随时可撤销）。",
                            "parameters": {
                                "type": "object",
                                "properties": {
                                    "object_type": {"type": "string", "description": "实体名称"},
                                    "label_zh": {"type": "string", "description": "业务中文名称（必填）"},
                                    "field_name": {"type": "string", "description": "可选英文标识；留空将自动生成"},
                                    "field_type": {
                                        "type": "string",
                                        "enum": ["str", "int", "float", "bool"],
                                        "description": "字段数据类型，默认 str",
                                    },
                                    "default": {"description": "历史记录兼容默认值"},
                                    "non_negative": {"type": "boolean", "description": "数值字段是否禁止为负"},
                                    "masked_allowed_roles": {
                                        "type": "array",
                                        "items": {"type": "string"},
                                        "description": "可选：仅允许查看明文的岗位角色列表",
                                    },
                                },
                                "required": ["object_type", "label_zh"],
                            },
                        },
                    },
                    {
                        "type": "function",
                        "function": {
                            "name": "add_entity_type",
                            "description": "在线新增一种业务实体（支持字段列表与可选状态流转配置）。",
                            "parameters": {
                                "type": "object",
                                "properties": {
                                    "name": {"type": "string", "description": "实体类名（大驼峰，如 DispatchNote）"},
                                    "label_zh": {"type": "string", "description": "实体业务中文名"},
                                    "primary_key": {"type": "string", "description": "主键字段名，默认 id"},
                                    "extends": {"type": "string", "description": "可选：继承自已有实体类名"},
                                    "fields": {
                                        "type": "array",
                                        "items": {
                                            "type": "object",
                                            "properties": {
                                                "name": {"type": "string"},
                                                "label_zh": {"type": "string"},
                                                "field_type": {"type": "string", "enum": ["str", "int", "float", "bool"]},
                                                "default": {},
                                            },
                                            "required": ["name", "label_zh"],
                                        },
                                    },
                                    "initial_statuses": {
                                        "type": "array",
                                        "items": {"type": "string"},
                                    },
                                    "transitions": {"type": "object"},
                                },
                                "required": ["name", "label_zh"],
                            },
                        },
                    },
                    {
                        "type": "function",
                        "function": {
                            "name": "add_entity_link",
                            "description": "在线为实体新增指向另一类实体的关联关系字段并立即生效。",
                            "parameters": {
                                "type": "object",
                                "properties": {
                                    "object_type": {"type": "string", "description": "源实体类名"},
                                    "target_object_type": {"type": "string", "description": "目标实体类名"},
                                    "label_zh": {"type": "string", "description": "关联关系的中文名称"},
                                    "field_name": {"type": "string", "description": "可选英文字段标识"},
                                    "multiple": {"type": "boolean", "description": "是否允许一对多引用"},
                                },
                                "required": ["object_type", "target_object_type", "label_zh"],
                            },
                        },
                    },
                    {
                        "type": "function",
                        "function": {
                            "name": "add_role",
                            "description": "在线新增内部业务角色、对外窗口角色或系统边界外部角色（支持 allowed_target_roles 路由白名单）。",
                            "parameters": {
                                "type": "object",
                                "properties": {
                                    "name": {"type": "string", "description": "角色英文 snake_case 标识"},
                                    "label_zh": {"type": "string", "description": "角色中文名称"},
                                    "description": {"type": "string", "description": "岗位职责或外部主体描述"},
                                    "kind": {
                                        "type": "string",
                                        "enum": ["internal", "external"],
                                        "description": "internal=系统内部角色，external=系统边界外交互角色",
                                    },
                                    "accepts_external": {
                                        "type": "boolean",
                                        "description": "仅内部角色可设为 true，表示对外前台窗口岗",
                                    },
                                    "allowed_target_roles": {
                                        "type": "array",
                                        "items": {"type": "string"},
                                        "description": "外部角色允许投递的目标内部窗口岗列表",
                                    },
                                },
                                "required": ["name", "label_zh"],
                            },
                        },
                    },
                    {
                        "type": "function",
                        "function": {
                            "name": "set_field_masking",
                            "description": "为指定实体的敏感字段设置脱敏查看白名单角色。",
                            "parameters": {
                                "type": "object",
                                "properties": {
                                    "object_type": {"type": "string"},
                                    "field_name": {"type": "string"},
                                    "allowed_roles": {
                                        "type": "array",
                                        "items": {"type": "string"},
                                    },
                                },
                                "required": ["object_type", "field_name", "allowed_roles"],
                            },
                        },
                    },
                    {
                        "type": "function",
                        "function": {
                            "name": "undo_last_model_change",
                            "description": "撤销最近一次在线模型扩展变更并恢复先前结构。",
                            "parameters": {"type": "object", "properties": {}},
                        },
                    },
                ]
            )
        return tools

    def _build_m1_expert_system_prompt(self, actor: Actor) -> str:
        spec = self.runtime.spec
        disp = self._merged_display()
        obj_labels = disp.get("objects") or {}
        act_labels = disp.get("actions") or {}
        tbox = describe_tbox(spec)
        behavior = describe_behavior(spec)
        summary_json = json.dumps(
            {
                "actor_role": actor.role,
                "declared_roles": sorted(spec.roles.keys()),
                "object_types": [
                    {
                        "name": ot["name"],
                        "display_label": obj_labels.get(ot["name"]) or ot["name"],
                        "primary_key": ot["primary_key"],
                        "extends": getattr(spec.get_object_type(ot["name"]), "__extends_type__", None),
                        "fields": [f["name"] for f in ot.get("fields", ())],
                    }
                    for ot in tbox["object_types"]
                ],
                "actions": [
                    {
                        "name": a["name"],
                        "display_label": act_labels.get(a["name"]) or a["name"],
                    }
                    for a in behavior["actions"]
                ],
                "rules": sorted(
                    set(spec.invariants.keys()) | set(spec.transition_invariants.keys())
                ),
            },
            ensure_ascii=False,
        )
        live_cap = (
            "当前已开启在线建模写权限：当用户要求添加字段、新建业务实体、建立关联、"
            "设置脱敏可见范围或撤销上一步修改时，请直接调用对应建模工具使其立即生效，"
            "随后用通俗业务中文向用户汇报结果（新增了什么、已有记录默认如何兼容、可直接去业务端填写，以及随时可撤销）。"
            if self.allow_live_builder_edit
            else "当前为只读咨询模式：请仅调用模型查看与健康体检工具，基于真实模型内容回答业务专家的问题。"
        )
        return (
            "你是面向业务专家的 AI 业务建模助手，全程使用简洁、自然、接地气的中文业务语言交流。\n"
            "严格遵循以下原则：\n"
            "1. **直接说人话**：正常答复控制在 2～4 句（需要罗列时使用精简要点），先给结论。"
            "除非用户明确追问实现代码，严禁使用研发术语或输出大段代码和校验编码。\n"
            f"2. **行动导向建模**：{live_cap}\n"
            "3. **复杂规则坦诚协作**：遇到需要复杂跨对象公式（如阶梯返利、多级分摊、定制审批计算）的诉求时，"
            "温和说明该类规则需交由研发同学实现，并主动协助业务专家梳理清晰的需求描述（涉及哪类业务对象、触发时机、计算口径），"
            "严禁杜撰不存在的代码写法。\n"
            "4. **以模型事实为准**：解释实体、字段、关联、业务动作和校验规则前，可调用查看或体检工具核对最新状态。\n\n"
            f"当前模型概要：\n{summary_json}"
        )

    def _execute_m1_expert_tool(
        self,
        tool_name: str,
        raw_args: Mapping[str, Any],
        actor: Actor,
        tool_trace: list[dict[str, Any]],
        static_report_holder: list[dict[str, Any] | None],
        applied_changes: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if tool_name == "run_static_check":
            report = self.run_static_check(
                actor, force_refresh=bool(raw_args.get("force_refresh", False))
            )
            static_report_holder[0] = report
            verdict = report.get("verdict", "HEALTHY")
            tool_trace.append(
                {
                    "tool": "run_static_check",
                    "summary": (
                        f"模型健康体检通过（{report['summary']['passed_checks']}/{report['summary']['total_checks']} 项）"
                        if verdict == "HEALTHY"
                        else f"体检发现 {report['summary']['failed_checks']} 项结构异常"
                    ),
                    "ok": True,
                }
            )
            return report

        if tool_name == "inspect_m1_blueprint":
            with self._lock:
                bp_dict = self._build_blueprint_from_spec(self.runtime.spec, actor)
            ot_filter = str(raw_args.get("object_type") or "").strip()
            ots = bp_dict["object_types"]
            if ot_filter:
                ots = [o for o in ots if o["name"] == ot_filter]
            tool_trace.append(
                {
                    "tool": "inspect_m1_blueprint",
                    "summary": (
                        f"查看「{ots[0]['display_label'] if ots else ot_filter}」结构"
                        if ot_filter
                        else f"核对模型结构（{bp_dict['summary']['object_type_count']} 类实体 · {bp_dict['summary']['action_count']} 项动作）"
                    ),
                    "ok": True,
                }
            )
            return {
                "ok": True,
                "summary": bp_dict["summary"],
                "object_types": [
                    {
                        "name": o["name"],
                        "display_label": o["display_label"],
                        "extends": o.get("extends"),
                        "primary_key": o["primary_key"],
                        "fields": [f["name"] for f in o["fields"]],
                        "transitions": o["transitions"],
                    }
                    for o in ots
                ],
                "actions": [
                    {
                        "name": a["name"],
                        "display_label": a["display_label"],
                        "implementation_kind": a["implementation_kind"],
                        "allowed_roles": a["allowed_roles"],
                        "touched_object_types": a["touched_object_types"],
                    }
                    for a in bp_dict["actions"]
                ],
                "invariants": [
                    {"name": i["name"], "code": i["code"], "description": i["description"]}
                    for i in bp_dict["invariants"]
                ],
            }

        write_op_map = {
            "add_entity_field": "add_field",
            "add_entity_type": "add_object_type",
            "add_entity_link": "add_link",
            "add_role": "add_role",
            "set_field_masking": "set_field_masking",
        }
        if tool_name in write_op_map or tool_name == "undo_last_model_change":
            if not self.allow_live_builder_edit:
                tool_trace.append(
                    {
                        "tool": tool_name,
                        "summary": "当前已关闭在线建模写权限",
                        "ok": False,
                    }
                )
                return {
                    "ok": False,
                    "error_code": BUILDER_LIVE_EDIT_DISABLED,
                    "error": "当前环境已关闭在线建模写权限（只读模式）。",
                }
            try:
                if tool_name == "undo_last_model_change":
                    undone = self.builder_workspace.undo()
                    if undone is None:
                        tool_trace.append(
                            {"tool": tool_name, "summary": "暂无可撤销的扩展记录", "ok": True}
                        )
                        return {"ok": True, "undone": None, "op_count": 0}
                    if applied_changes is not None:
                        applied_changes.append({"op": "undo", "summary": f"已撤销：{undone.get('summary')}", **undone})
                    tool_trace.append(
                        {
                            "tool": tool_name,
                            "summary": f"已撤销：{undone.get('summary') or '上一步修改'}",
                            "ok": True,
                        }
                    )
                    return {
                        "ok": True,
                        "undone": undone,
                        **self.builder_workspace.get_state(),
                    }

                op_payload = {"op": write_op_map[tool_name], **dict(raw_args)}
                record = self.builder_workspace.apply_op(op_payload)
                if applied_changes is not None:
                    applied_changes.append(record)
                tool_trace.append(
                    {
                        "tool": tool_name,
                        "summary": str(record.get("summary") or f"已生效 {tool_name}"),
                        "ok": True,
                    }
                )
                return {
                    "ok": True,
                    "applied": record,
                    **self.builder_workspace.get_state(),
                }
            except OpenOntologyError as exc:
                err_code = getattr(exc, "code", None) or "BUILDER_OP_REJECTED"
                tool_trace.append(
                    {
                        "tool": tool_name,
                        "summary": f"校验未通过：{str(exc)[:60]}",
                        "ok": False,
                    }
                )
                return {"ok": False, "error_code": err_code, "error": str(exc)}

        tool_trace.append({"tool": tool_name, "summary": f"未识别工具 {tool_name}", "ok": False})
        return {"ok": False, "error_code": "UNKNOWN_TOOL", "error": f"unsupported tool {tool_name!r}"}

    def _iter_m1_ontology_expert_events(
        self,
        question: str,
        payload: _M1ExpertChatPayload,
        actor: Actor,
        *,
        cfg: _LlmEndpointConfig | None,
        model_label: str,
        emit_delta: bool = True,
    ) -> Iterator[tuple[str, dict[str, Any]]]:
        """Run bounded OpenAI tool-calling loop for business-friendly modeling & streaming."""
        with self._lock:
            sys_prompt = self._build_m1_expert_system_prompt(actor)
            tools = self._build_m1_expert_tools(allow_live_edit=self.allow_live_builder_edit)

        history = self._sanitize_llm_history(payload.history)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": sys_prompt},
            *history,
            {"role": "user", "content": question},
        ]

        tool_trace: list[dict[str, Any]] = []
        applied_changes: list[dict[str, Any]] = []
        static_report_holder: list[dict[str, Any] | None] = [None]
        final_reply = ""
        llm_error_note = ""
        streamed_text = False

        def _invoke_once(body: Mapping[str, Any]) -> Iterator[tuple[str, Any]]:
            if self.assistant_llm_client is not None:
                resp = self.assistant_llm_client(dict(body))
                choices = resp.get("choices") if isinstance(resp, Mapping) else None
                if not isinstance(choices, list) or not choices:
                    raise RuntimeError("LLM returned empty choices")
                msg = choices[0].get("message") if isinstance(choices[0], Mapping) else None
                if not isinstance(msg, Mapping):
                    raise RuntimeError("LLM returned invalid message")
                raw_tcs = msg.get("tool_calls") or []
                content_str = str(msg.get("content") or "")
                if not raw_tcs and content_str.strip() and emit_delta:
                    for ch in _iter_text_chunks(content_str.strip()):
                        yield ("delta", ch)
                yield ("message", msg)
                return

            assert cfg is not None
            for ev in _default_openai_compatible_chat_stream(cfg, body, timeout_s=45.0):
                if ev["type"] == "delta":
                    if emit_delta and ev.get("text"):
                        yield ("delta", str(ev["text"]))
                elif ev["type"] == "message":
                    yield ("message", ev["message"])

        try:
            for _ in range(4):
                msg: Mapping[str, Any] = {}
                for kind, item in _invoke_once(
                    {
                        "model": model_label,
                        "messages": messages,
                        "tools": tools,
                        "tool_choice": "auto",
                        "temperature": 0.1,
                    }
                ):
                    if kind == "delta":
                        streamed_text = True
                        yield ("delta", {"text": item})
                    elif kind == "message":
                        msg = item
                raw_tool_calls = msg.get("tool_calls") or []
                if not raw_tool_calls:
                    final_reply = str(msg.get("content") or "").strip()
                    break

                assistant_turn: dict[str, Any] = {
                    "role": "assistant",
                    "content": msg.get("content") or "",
                    "tool_calls": [dict(tc) for tc in raw_tool_calls],
                }
                if msg.get("reasoning_content") is not None:
                    assistant_turn["reasoning_content"] = msg.get("reasoning_content")
                messages.append(assistant_turn)

                for tc in raw_tool_calls:
                    fn_info = tc.get("function") or {}
                    t_name = str(fn_info.get("name") or "")
                    raw_arg_str = fn_info.get("arguments") or "{}"
                    try:
                        parsed_args = (
                            json.loads(raw_arg_str)
                            if isinstance(raw_arg_str, str)
                            else dict(raw_arg_str)
                        )
                    except Exception:
                        parsed_args = {}
                    result = self._execute_m1_expert_tool(
                        t_name,
                        parsed_args if isinstance(parsed_args, Mapping) else {},
                        actor,
                        tool_trace,
                        static_report_holder,
                        applied_changes,
                    )
                    if tool_trace:
                        yield ("tool", dict(tool_trace[-1]))
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": str(tc.get("id") or f"tc-{uuid.uuid4().hex[:8]}"),
                            "content": json.dumps(result, ensure_ascii=False),
                        }
                    )
        except Exception as exc:
            llm_error_note = f"业务建模助手调用异常：{exc}"

        reply_out = llm_error_note or final_reply or "已完成当前业务模型的检查与处理。"
        if emit_delta and not streamed_text and reply_out:
            for ch in _iter_text_chunks(reply_out):
                yield ("delta", {"text": ch})

        done_payload = {
            "ok": True,
            "reply": reply_out,
            "assistant_mode": "llm_sandbox",
            "assistant_model": model_label,
            "tool_trace": tool_trace,
            "static_report": static_report_holder[0],
            "applied_changes": applied_changes,
            "model_mutated": bool(applied_changes),
            "cards": [],
        }
        yield ("done", done_payload)

    def _run_m1_ontology_expert(
        self,
        question: str,
        payload: _M1ExpertChatPayload,
        actor: Actor,
        *,
        cfg: _LlmEndpointConfig | None,
        model_label: str,
    ) -> dict[str, Any]:
        """Run bounded OpenAI tool-calling loop by draining the shared SSE event stream."""
        done_result: dict[str, Any] = {}
        for ev_name, ev_data in self._iter_m1_ontology_expert_events(
            question,
            payload,
            actor,
            cfg=cfg,
            model_label=model_label,
            emit_delta=False,
        ):
            if ev_name == "done":
                done_result = ev_data
        return done_result

    def m1_expert_chat(
        self,
        payload: _M1ExpertChatPayload,
        actor: Actor,
    ) -> dict[str, Any]:
        with self._lock:
            question = (payload.message or "").strip()
            llm_ready, cfg, model_label = self._resolve_llm_mode_and_cfg()
            if not question:
                return {
                    "ok": True,
                    "reply": "您好！直接告诉我您想增加的业务字段、关联关系、新建业务对象或规则疑问即可，我来帮您安排妥当。",
                    "assistant_mode": "llm_sandbox" if llm_ready else "offline_fallback",
                    "assistant_model": model_label,
                    "tool_trace": [],
                    "static_report": None,
                    "applied_changes": [],
                    "model_mutated": False,
                    "cards": [],
                }
            if not llm_ready:
                report = self.run_static_check(actor)
                summary = report["summary"]
                return {
                    "ok": True,
                    "reply": (
                        f"当前处于离线协助模式。已完成模型健康检查："
                        f"{summary['passed_checks']}/{summary['total_checks']} 项全部正常，"
                        f"共包含 {summary['total_classes']} 类业务对象、{summary['total_actions']} 项动作与 {summary['total_invariants']} 条核心规则。"
                        "您也可以直接在页面右侧实体详情中点击「+ 添加字段」完成在线扩展。"
                    ),
                    "assistant_mode": "offline_fallback",
                    "assistant_model": None,
                    "tool_trace": [
                        {
                            "tool": "run_static_check",
                            "summary": f"离线模型体检（{summary['passed_checks']}/{summary['total_checks']} 项通过）",
                            "ok": True,
                        }
                    ],
                    "static_report": report,
                    "applied_changes": [],
                    "model_mutated": False,
                    "cards": [],
                }

        return self._run_m1_ontology_expert(
            question,
            payload,
            actor,
            cfg=cfg,
            model_label=model_label or "deepseek-flash",
        )

    def stream_m1_expert_chat(
        self,
        payload: _M1ExpertChatPayload,
        actor: Actor,
    ) -> Iterator[str]:
        """Stream ``/api/builder/expert/stream`` Server-Sent Events cleanly."""
        try:
            with self._lock:
                question = (payload.message or "").strip()
                llm_ready, cfg, model_label = self._resolve_llm_mode_and_cfg()

            if not question or not llm_ready:
                res = self.m1_expert_chat(payload, actor)
                for trace in res.get("tool_trace") or ():
                    yield _format_sse_event("tool", dict(trace))
                for ch in _iter_text_chunks(str(res.get("reply") or "")):
                    yield _format_sse_event("delta", {"text": ch})
                yield _format_sse_event("done", res)
                return

            for ev_name, ev_data in self._iter_m1_ontology_expert_events(
                question,
                payload,
                actor,
                cfg=cfg,
                model_label=model_label or "deepseek-flash",
                emit_delta=True,
            ):
                yield _format_sse_event(ev_name, ev_data)
        except Exception as exc:
            err_code = getattr(exc, "code", None) or "EXPERT_ERROR"
            yield _format_sse_event("error", {"ok": False, "error_code": err_code, "message": str(exc)})


def _status_for_error(exc: Exception) -> int:
    if isinstance(exc, PermissionDeniedError):
        return HTTPStatus.FORBIDDEN
    if isinstance(
        exc,
        (
            KeyError,
            ObjectNotFoundError,
            UnknownObjectTypeError,
            ActionNotFoundError,
            FunctionNotFoundError,
        ),
    ):
        return HTTPStatus.NOT_FOUND
    if isinstance(exc, (OpenOntologyError, ValueError)):
        return HTTPStatus.BAD_REQUEST
    return HTTPStatus.INTERNAL_SERVER_ERROR


def create_console_app(
    service: ConsoleService,
    *,
    static_dir: Path | str | None = None,
    enabled_surfaces: Sequence[SurfaceId] | None = None,
) -> FastAPI:
    """Create a FastAPI ASGI application wrapping ``ConsoleService`` + optional SPA bundle."""
    if enabled_surfaces is not None:
        service.enabled_surfaces = normalize_enabled_surfaces(enabled_surfaces)
        service.default_surface = resolve_default_surface(service.enabled_surfaces)
    app = FastAPI(title=service.app_title, docs_url=None, redoc_url=None)
    resolved_static = (
        Path(static_dir)
        if static_dir is not None
        else (Path(__file__).resolve().parent.parent / "web" / "dist")
    )

    def _safe_error_fields(
        req: Request,
        code: str,
        raw_msg: str,
        default_hint: str,
    ) -> dict[str, str]:
        if is_customer_app_request(
            req.url.path,
            req.headers,
            enabled_surfaces=service.enabled_surfaces,
        ):
            clean = translate_customer_error(
                code,
                raw_msg,
                display=service._merged_display(),
            )
            return {"error": clean, "message": clean, "hint_zh": clean}
        return {"error": raw_msg, "message": default_hint or raw_msg, "hint_zh": default_hint}

    @app.exception_handler(PermissionDeniedError)
    def _handle_perm(req: Request, exc: PermissionDeniedError) -> JSONResponse:
        code = getattr(exc, "code", None) or "PERMISSION_DENIED"
        raw_hint = _translate_error_hint(
            code,
            str(exc),
            display=service._merged_display(),
        )
        msg_fields = _safe_error_fields(req, code, str(exc), raw_hint)
        return JSONResponse(
            status_code=403,
            content={
                "ok": False,
                "status": "REJECTED",
                "error_code": code,
                **msg_fields,
                "zero_external_dirty_write": True,
            },
        )

    @app.exception_handler(OpenOntologyError)
    def _handle_ontology_err(req: Request, exc: OpenOntologyError) -> JSONResponse:
        code = getattr(exc, "code", None) or "ONTOLOGY_ERROR"
        raw_hint = _translate_error_hint(
            code,
            str(exc),
            display=service._merged_display(),
        )
        msg_fields = _safe_error_fields(req, code, str(exc), raw_hint)
        return JSONResponse(
            status_code=_status_for_error(exc),
            content={
                "ok": False,
                "status": "REJECTED",
                "error_code": code,
                **msg_fields,
                "zero_external_dirty_write": True,
            },
        )

    @app.exception_handler(RequestValidationError)
    def _handle_req_validation(req: Request, exc: RequestValidationError) -> JSONResponse:
        hint = _format_validation_error_zh(exc, service._merged_display())
        msg_fields = _safe_error_fields(req, "INVALID_PARAMETER", hint, hint)
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "status": "REJECTED",
                "error_code": "INVALID_PARAMETER",
                **msg_fields,
                "zero_external_dirty_write": True,
            },
        )

    @app.exception_handler(ValidationError)
    def _handle_pydantic_validation(req: Request, exc: ValidationError) -> JSONResponse:
        hint = _format_validation_error_zh(exc, service._merged_display())
        msg_fields = _safe_error_fields(req, "INVALID_PARAMETER", hint, hint)
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "status": "REJECTED",
                "error_code": "INVALID_PARAMETER",
                **msg_fields,
                "zero_external_dirty_write": True,
            },
        )

    @app.exception_handler(ValueError)
    def _handle_val_err(req: Request, exc: ValueError) -> JSONResponse:
        msg_fields = _safe_error_fields(req, "INVALID_PARAMETER", str(exc), str(exc))
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "status": "REJECTED",
                "error_code": "INVALID_PARAMETER",
                **msg_fields,
                "zero_external_dirty_write": True,
            },
        )

    create_surface_guard_middleware(app, service)
    app.include_router(create_surfaces_router(service))
    app.include_router(create_simulation_test_router(service))
    from .builder_mcp import create_builder_mcp_router

    app.include_router(create_builder_mcp_router(service))

    def _actor_from_request(req: Request) -> Actor:
        return service.resolve_request_actor(
            req.headers,
            query_actor_id=req.query_params.get("actor_id"),
        )

    @app.get("/api/health")
    def api_health() -> dict[str, Any]:
        return {"ok": True, "world_mode": service.runtime.world_mode}

    @app.get("/api/meta")
    def api_meta(req: Request) -> dict[str, Any]:
        return service.get_meta(_actor_from_request(req))

    @app.get("/api/console/bootstrap")
    def api_console_bootstrap(req: Request) -> dict[str, Any]:
        return service.get_meta(_actor_from_request(req))

    @app.get("/api/tbox")
    def api_tbox(req: Request) -> dict[str, Any]:
        return service.get_tbox(_actor_from_request(req))

    @app.get("/api/blueprint")
    def api_blueprint(req: Request) -> dict[str, Any]:
        return service.get_blueprint(_actor_from_request(req))

    @app.post("/api/blueprint/static-check")
    def api_blueprint_static_check(
        req: Request,
        payload: _BlueprintStaticCheckPayload | None = Body(default=None),
    ) -> dict[str, Any]:
        return service.run_static_check(
            _actor_from_request(req),
            force_refresh=bool(payload.force_refresh if payload is not None else False),
        )

    @app.get("/api/objects/{object_type}")
    def api_list_objects(
        object_type: str,
        req: Request,
        status: str | None = None,
        q: str | None = None,
    ) -> dict[str, Any]:
        return service.list_objects(
            object_type,
            _actor_from_request(req),
            status=status,
            q=q,
        )

    @app.get("/api/objects/{object_type}/{object_id}/lineage")
    def api_object_lineage(
        object_type: str,
        object_id: str,
        req: Request,
    ) -> dict[str, Any]:
        return service.get_object_lineage(
            object_type,
            object_id,
            _actor_from_request(req),
        )

    @app.get("/api/objects/{object_type}/{object_id}")
    def api_get_object(
        object_type: str,
        object_id: str,
        req: Request,
    ) -> dict[str, Any]:
        return service.get_single_object(
            object_type,
            object_id,
            _actor_from_request(req),
        )

    @app.post("/api/actions/simulate")
    def api_simulate_action(payload: _ActionPayload, req: Request) -> dict[str, Any]:
        return service.simulate_action(payload, _actor_from_request(req))

    @app.post("/api/actions/submit")
    def api_submit_action(payload: _ActionPayload, req: Request) -> dict[str, Any]:
        return service.submit_action(payload, _actor_from_request(req))

    @app.post("/api/work-queue/{item_id}/resolve")
    def api_resolve_work_queue(
        item_id: str,
        payload: _WorkQueueResolvePayload,
        req: Request,
    ) -> dict[str, Any]:
        return service.resolve_work_queue_item(
            item_id,
            payload,
            _actor_from_request(req),
            customer_surface=is_customer_app_request(
                req.url.path,
                req.headers,
                enabled_surfaces=service.enabled_surfaces,
            ),
        )

    def _unwrap_fn_params(body: dict[str, Any] | None) -> dict[str, Any]:
        if not body:
            return {}
        if set(body.keys()) == {"params"} and isinstance(body.get("params"), dict):
            return dict(body["params"])
        return dict(body)

    @app.post("/api/functions/{fn_name}")
    def api_call_function(
        fn_name: str,
        req: Request,
        body: dict[str, Any] | None = Body(default=None),
    ) -> dict[str, Any]:
        return service.call_function(
            fn_name,
            _unwrap_fn_params(body),
            _actor_from_request(req),
        )

    @app.post("/api/sandboxes")
    def api_create_sandbox(req: Request) -> dict[str, Any]:
        return service.create_sandbox(_actor_from_request(req))

    @app.post("/api/sandboxes/{sid}/submit")
    def api_sandbox_submit(
        sid: str,
        payload: _SandboxSubmitRequest,
        req: Request,
    ) -> dict[str, Any]:
        return service.submit_sandbox_action(sid, payload, _actor_from_request(req))

    @app.post("/api/sandboxes/{sid}/function/{fn_name}")
    def api_sandbox_function(
        sid: str,
        fn_name: str,
        req: Request,
        body: dict[str, Any] | None = Body(default=None),
    ) -> dict[str, Any]:
        return service.compare_sandbox_function(
            sid,
            fn_name,
            _unwrap_fn_params(body),
            _actor_from_request(req),
        )

    @app.get("/api/sandboxes/{sid}/objects/{object_type}")
    def api_sandbox_objects(
        sid: str,
        object_type: str,
        req: Request,
        status: str | None = None,
        q: str | None = None,
    ) -> dict[str, Any]:
        actor = _actor_from_request(req)
        with service._lock:
            sbx = service._require_sandbox(sid, actor)
            return service.list_objects(
                object_type,
                actor,
                status=status,
                q=q,
                runtime_override=sbx.fork_runtime,
            )

    @app.get("/api/sandboxes/{sid}/diff")
    def api_sandbox_diff(sid: str, req: Request) -> dict[str, Any]:
        return service.diff_sandbox(sid, _actor_from_request(req))

    @app.post("/api/sandboxes/{sid}/promote")
    def api_sandbox_promote(sid: str, req: Request) -> dict[str, Any]:
        return service.promote_sandbox(sid, _actor_from_request(req))

    @app.delete("/api/sandboxes/{sid}")
    def api_sandbox_destroy(sid: str, req: Request) -> dict[str, Any]:
        return service.destroy_sandbox(sid, _actor_from_request(req))

    @app.get("/api/audit")
    def api_audit(req: Request, status: str | None = None) -> dict[str, Any]:
        return service.get_audit(_actor_from_request(req), status=status)

    @app.get("/api/admin/devices")
    def api_admin_devices(req: Request) -> dict[str, Any]:
        return service.admin_devices(_actor_from_request(req))

    @app.get("/api/admin/autonomy")
    def api_admin_get_autonomy(req: Request) -> dict[str, Any]:
        return service.admin_get_autonomy(_actor_from_request(req))

    @app.put("/api/admin/autonomy")
    def api_admin_put_autonomy(
        payload: _AutonomyUpdatePayload,
        req: Request,
    ) -> dict[str, Any]:
        return service.admin_update_autonomy(payload, _actor_from_request(req))

    @app.get("/api/admin/org")
    def api_admin_org(req: Request) -> dict[str, Any]:
        return service.admin_org(_actor_from_request(req))

    @app.post("/api/blueprint/expert/chat")
    def api_blueprint_expert_chat(
        payload: _M1ExpertChatPayload,
        req: Request,
    ) -> dict[str, Any]:
        return service.m1_expert_chat(payload, _actor_from_request(req))

    @app.post("/api/builder/expert/stream")
    @app.post("/api/blueprint/expert/stream")
    def api_builder_expert_stream(
        payload: _M1ExpertChatPayload,
        req: Request,
    ) -> StreamingResponse:
        actor = _actor_from_request(req)
        return StreamingResponse(
            service.stream_m1_expert_chat(payload, actor),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/assistant/chat")
    def api_assistant_chat(payload: _AssistantPayload, req: Request) -> dict[str, Any]:
        customer_surface = is_customer_app_request(
            req.url.path,
            req.headers,
            enabled_surfaces=service.enabled_surfaces,
        )
        return service.assistant_chat(
            payload,
            _actor_from_request(req),
            customer_surface=customer_surface,
        )

    @app.post("/api/assistant/chat/stream")
    def api_assistant_chat_stream(
        payload: _AssistantPayload,
        req: Request,
    ) -> StreamingResponse:
        actor = _actor_from_request(req)
        customer_surface = is_customer_app_request(
            req.url.path,
            req.headers,
            enabled_surfaces=service.enabled_surfaces,
        )
        return StreamingResponse(
            service.stream_assistant_chat(
                payload,
                actor,
                customer_surface=customer_surface,
            ),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/{full_path:path}")
    def spa_fallback(full_path: str) -> Any:
        cleaned = (full_path or "").lstrip("/")
        if cleaned == "api" or cleaned.startswith("api/"):
            return JSONResponse(status_code=404, content={"ok": False, "error": "not found"})
        if resolved_static.is_dir():
            if cleaned:
                candidate = (resolved_static / cleaned).resolve()
                try:
                    candidate.relative_to(resolved_static.resolve())
                except ValueError:
                    return JSONResponse(status_code=404, content={"ok": False, "error": "forbidden"})
                if candidate.is_file():
                    media_type, _ = mimetypes.guess_type(str(candidate))
                    return FileResponse(candidate, media_type=media_type or "application/octet-stream")
            index_file = resolved_static / "index.html"
            if index_file.is_file():
                return FileResponse(index_file, media_type="text/html; charset=utf-8")
        return HTMLResponse(
            "<html><body><h3>OpenOntology Console API Running</h3>"
            "<p>Static frontend bundle not built at web/dist.</p></body></html>"
        )

    return app


@dataclass
class ConsoleServerHandle:
    """Running Uvicorn thread handle for programmatic & E2E verification."""

    service: ConsoleService
    app: FastAPI
    server: uvicorn.Server
    thread: threading.Thread
    sock: socket.socket
    host: str
    port: int

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5.0)
        try:
            self.sock.close()
        except OSError:
            pass
        self.service.close()


def start_console_server(
    service: ConsoleService,
    *,
    host: str = "127.0.0.1",
    port: int = 0,
    static_dir: Path | str | None = None,
    enabled_surfaces: Sequence[SurfaceId] | None = None,
) -> ConsoleServerHandle:
    """Start the pure M2 console ASGI server on a background thread and wait until ready."""
    app = create_console_app(
        service,
        static_dir=static_dir,
        enabled_surfaces=enabled_surfaces,
    )
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, port))
    sock.listen(128)
    actual_host, actual_port = sock.getsockname()[:2]

    config = uvicorn.Config(
        app,
        host=str(actual_host),
        port=int(actual_port),
        log_level="warning",
        access_log=False,
    )
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None  # type: ignore[method-assign]

    thread = threading.Thread(
        target=server.run,
        kwargs={"sockets": [sock]},
        name=f"open-ontology-console-{actual_port}",
        daemon=True,
    )
    thread.start()

    deadline = threading.Event()
    for _ in range(100):
        if server.started or not thread.is_alive():
            break
        deadline.wait(0.02)

    return ConsoleServerHandle(
        service=service,
        app=app,
        server=server,
        thread=thread,
        sock=sock,
        host=str(actual_host),
        port=int(actual_port),
    )
