"""Pure M2 console surface partitioning, physical route gating, customer error translation,
per-role autonomy controls, JSONL gradient ledger, and SQL-backed ROI summaries.

Separates the three top-level control surfaces while sharing a single ``ConsoleService`` core:
- ``app``: Customer business operation surface (plain business Chinese only, zero ontology jargon).
- ``builder``: Semantic model engineering, parallel counterfactual lab, and feedback triage surface.
- ``fde``: Deployment, external system adapters, role sightlines, and deviation diagnostics.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading
from typing import Any, Iterable, Literal, Mapping
import uuid

from fastapi import APIRouter, FastAPI, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from .autonomy import AutonomyMode
from .builder_workspace import BUILDER_LIVE_EDIT_DISABLED
from .inbox import (
    RoleInbox,
    assert_external_actor_boundary,
    discover_work_item_types,
    infer_work_item_descriptor,
)
from .spec import Actor, ObjectNotFoundError, OpenOntologyError, PermissionDeniedError
from .sql_shell import OntologySqlShell

SurfaceId = Literal["app", "builder", "fde"]
VALID_SURFACES: tuple[SurfaceId, ...] = ("app", "builder", "fde")
SURFACE_DISABLED = "SURFACE_DISABLED"
GradientSource = Literal["rejection", "shadow_deviation", "manual_override"]
GradientTriageStatus = Literal["OPEN", "ADOPTED_FOR_M1", "KEPT_AS_OVERLAY", "DISMISSED"]

__all__ = [
    "SurfaceId",
    "VALID_SURFACES",
    "SURFACE_DISABLED",
    "GradientSource",
    "GradientTriageStatus",
    "GradientEntry",
    "GradientLedger",
    "normalize_enabled_surfaces",
    "resolve_default_surface",
    "required_surface_for_api_path",
    "is_customer_app_request",
    "translate_customer_error",
    "create_surfaces_router",
    "create_surface_guard_middleware",
]

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_CAMEL_CLASS_RE = re.compile(r"\b[A-Z][A-Za-z0-9]*[a-z][A-Za-z0-9_]*\b")
_CLASS_ID_COLON_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*:[A-Za-z0-9_.-]+")
_TECH_EN_RE = re.compile(
    r"(?i)\b(ontology|openontology|tbox|abox|overlay|invariant|invarianterror|"
    r"pydantic|traceback|exception|objecttype|object_type|actiondef|action_def|"
    r"editfunction|edit_function|state_fingerprint|sourcebridge|source_bridge|"
    r"permissiondenied|objectnotfound)\b"
)
_TECH_ZH_RE = re.compile(r"(本体|不变量|状态机|沙盘内核|耦合模式|模型蓝图)")

_GENERIC_CUSTOMER_FALLBACK = "当前操作未满足业务校验条件，请核对单据状态与填写内容后重试（系统数据保持零改动）。"

_CUSTOMER_ERROR_MAP: dict[str, str] = {
    "PERMISSION_DENIED": "当前账号暂无执行该业务操作的权限，请联系主管或切换有权限的岗位账号。",
    "AUTH_TOKEN_MISSING": "尚未登录或登录凭据缺失，请重新登录后再试。",
    "AUTH_TOKEN_INVALID": "登录凭据已失效，请重新登录后再试。",
    "SOD_SELF_APPROVAL_FORBIDDEN": "为符合内控职责分离要求，本人提交的申请不能由本人审批通过。",
    "UNBOUND_SOURCE_BRIDGE": "外部业务系统连接尚未就绪，本次操作已安全中止，未写入任何数据。",
    "DEVICE_STATE_MISMATCH": "外部业务系统当前单据状态与待办记录不一致，请刷新页面核对最新状态。",
    "ILLEGAL_DOCUMENT_TRANSITION": "当前单据状态不支持该操作，请先完成前序流程或确认当前状态。",
    "ILLEGAL_STATE_TRANSITION": "当前单据状态不支持该操作，请确认前序流程已办理完成。",
    "INVALID_TRANSITION": "当前单据状态不支持此流转操作，请核对单据当前进度。",
    "OBJECT_NOT_FOUND": "未找到对应的业务单据记录，请核对单据编号后重试。",
    "OBJECT_TYPE_NOT_FOUND": "请求的业务单据类型不存在或当前不可用。",
    "INVALID_PARAMETER": "提交的业务参数不完整或格式有误，请检查必填项与数值范围后重试。",
    "ACTION_NOT_FOUND": "当前业务操作不存在或暂未开放。",
    "DUPLICATE_OBJECT": "相同编号的业务记录已存在，请勿重复创建。",
    "CONCURRENCY_CONFLICT": "该单据刚刚已被其他成员更新，请刷新页面确认最新内容后重试。",
    "APPEND_ONLY_VIOLATION": "该类凭证属于不可篡改历史台账，禁止修改或删除已有记录。",
    "READ_ONLY_SOURCE": "该业务数据由外部系统同步只读展示，不能在此直接改写。",
    "SURFACE_DISABLED": "当前运行环境未启用所请求的界面入口。",
    "EMERGENCY_HALTED": "系统已开启全员一键急停（熔断保护），数字员工已暂停办理业务，请等待恢复后再试。",
    "REJECT_REASON_REQUIRED": "请填写驳回原因，您的反馈将用于改进数字员工业务规则。",
    "DISPATCH_ACTION_NOT_ALLOWED": "该派单入口仅允许下发预设任务或创建待办工单，不能直接跳过策略执行业务动作。",
    "EXTERNAL_ROLE_DIRECT_MUTATION_FORBIDDEN": "外部角色无权直接执行内部业务修改动作，请通过对外窗口收件箱发起协作申请。",
    "EXTERNAL_TARGET_ROLE_FORBIDDEN": "外部协同消息仅允许投递给指定的对外前台窗口岗位，不能直接发送至内部后台岗位。",
    "EXTERNAL_ROLE_AGENT_FORBIDDEN": "系统边界外部角色不支持招募为内部常驻数字员工。",
}


def _not_found(message: str) -> ObjectNotFoundError:
    exc = ObjectNotFoundError(message)
    exc.code = "OBJECT_NOT_FOUND"  # type: ignore[attr-defined]
    return exc


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_enabled_surfaces(
    enabled_surfaces: Iterable[str] | None = None,
) -> tuple[SurfaceId, ...]:
    """Validate and deduplicate configured console surfaces while preserving order."""
    if enabled_surfaces is None:
        return VALID_SURFACES
    seen: list[SurfaceId] = []
    valid_set = set(VALID_SURFACES)
    for raw in enabled_surfaces:
        item = str(raw).strip().lower()
        if item not in valid_set:
            raise ValueError(
                f"invalid console surface {raw!r}; expected one of {VALID_SURFACES}"
            )
        surf: SurfaceId = item  # type: ignore[assignment]
        if surf not in seen:
            seen.append(surf)
    if not seen:
        raise ValueError("enabled_surfaces must contain at least one valid surface")
    return tuple(seen)


def resolve_default_surface(
    enabled_surfaces: Iterable[str] | None = None,
) -> SurfaceId:
    """Resolve the default landing surface for the configured enabled surfaces."""
    normalized = normalize_enabled_surfaces(enabled_surfaces)
    if normalized == ("app",):
        return "app"
    return normalized[0]


def required_surface_for_api_path(path: str) -> SurfaceId | None:
    """Return the required surface for surface-scoped API routes, or ``None`` for shared APIs."""
    cleaned = str(path or "").split("?", 1)[0]
    if cleaned == "/api/app" or cleaned.startswith("/api/app/"):
        return "app"
    if (
        cleaned == "/api/blueprint"
        or cleaned.startswith("/api/blueprint/")
        or cleaned == "/api/builder"
        or cleaned.startswith("/api/builder/")
    ):
        return "builder"
    if cleaned == "/api/fde" or cleaned.startswith("/api/fde/"):
        return "fde"
    return None


def is_customer_app_request(
    path: str,
    headers: Mapping[str, str] | None = None,
    *,
    enabled_surfaces: Iterable[str] | None = None,
) -> bool:
    """Return True when the caller targets the customer ``app`` surface or runs app-only."""
    if enabled_surfaces is not None and tuple(enabled_surfaces) == ("app",):
        return True
    cleaned = str(path or "").split("?", 1)[0]
    if cleaned == "/api/app" or cleaned.startswith("/api/app/"):
        return True
    if headers:
        for k, v in headers.items():
            if str(k).lower() == "x-surface" and str(v).strip().lower() == "app":
                return True
    return False


def _is_customer_safe_chinese(text: str) -> bool:
    candidate = str(text or "").strip()
    if not candidate or not _CJK_RE.search(candidate):
        return False
    if _CAMEL_CLASS_RE.search(candidate):
        return False
    if _CLASS_ID_COLON_RE.search(candidate):
        return False
    if _TECH_EN_RE.search(candidate):
        return False
    if _TECH_ZH_RE.search(candidate):
        return False
    if "_" in candidate:
        return False
    return True


def _sanitize_for_customer_text(text: str) -> str:
    cleaned = str(text or "").strip()
    if _is_customer_safe_chinese(cleaned):
        return cleaned
    return _GENERIC_CUSTOMER_FALLBACK


def translate_customer_error(
    code: str,
    message: str,
    *,
    display: Mapping[str, Any] | None = None,
) -> str:
    """Translate any internal runtime error into safe, plain business Chinese for ``/app/*``."""
    norm_code = str(code or "").strip()
    norm_msg = str(message or "").strip()

    if "errors.pydantic.dev" in norm_msg or "validation error" in norm_msg.lower():
        return _CUSTOMER_ERROR_MAP["INVALID_PARAMETER"]

    if norm_code:
        custom_errors = (display or {}).get("errors") or {}
        if norm_code in custom_errors:
            custom_text = str(custom_errors[norm_code]).strip()
            if _is_customer_safe_chinese(custom_text):
                return custom_text
        if norm_code in _CUSTOMER_ERROR_MAP:
            return _CUSTOMER_ERROR_MAP[norm_code]
        if norm_code.startswith("APPROVAL_REQUIRED_"):
            return "该笔业务金额或风险等级已超出自动办理限额，请提交主管审批后再执行。"
        if "ASSIGNEE_MISMATCH" in norm_code:
            return "当前账号与该待办事项的指定审批岗位不一致，请切换至对应负责人账号办理。"
        if "NOT_ACTIVE" in norm_code:
            return "该审批事项已办结关闭，无需重复操作。"

    if _is_customer_safe_chinese(norm_msg):
        return _sanitize_for_customer_text(norm_msg)
    return _GENERIC_CUSTOMER_FALLBACK


# ---------------------------------------------------------------------------
# Orthogonal JSONL Gradient Ledger (Never touches the 6 relational tables)
# ---------------------------------------------------------------------------
class GradientEntry(BaseModel):
    """Structured customer exception / deviation signal routed back for model triage."""

    model_config = ConfigDict(extra="forbid")

    entry_id: str
    created_at: str
    source: GradientSource
    actor_id: str
    actor_role: str
    item_id: str = ""
    action: str = ""
    target_object_type: str = ""
    target_object_id: str = ""
    reason: str = ""
    params: dict[str, Any] = Field(default_factory=dict)
    diff_summary: list[dict[str, Any]] = Field(default_factory=list)
    triage_status: GradientTriageStatus = "OPEN"
    triage_note: str = ""
    triaged_by: str | None = None
    triaged_at: str | None = None


class GradientLedger:
    """Thread-safe in-memory + optional JSONL feedback ledger outside core ABox tables."""

    def __init__(self, *, path: Path | str | None = None) -> None:
        self.path = Path(path) if path is not None else None
        self._lock = threading.RLock()
        self._entries: list[GradientEntry] = []
        self._load_existing()

    def _load_existing(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        by_id: dict[str, GradientEntry] = {}
        order: list[str] = []
        for raw_line in self.path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            try:
                entry = GradientEntry.model_validate(json.loads(line))
            except Exception:
                continue
            if entry.entry_id not in by_id:
                order.append(entry.entry_id)
            by_id[entry.entry_id] = entry
        self._entries = [by_id[eid] for eid in order]

    def _write_all(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            json.dumps(e.model_dump(mode="json"), ensure_ascii=False)
            for e in self._entries
        ]
        self.path.write_text(("\n".join(lines) + "\n") if lines else "", encoding="utf-8")

    def record(
        self,
        *,
        source: GradientSource,
        actor_id: str,
        actor_role: str,
        item_id: str = "",
        action: str = "",
        target_object_type: str = "",
        target_object_id: str = "",
        reason: str = "",
        params: Mapping[str, Any] | None = None,
        diff_summary: list[dict[str, Any]] | None = None,
    ) -> GradientEntry:
        with self._lock:
            entry = GradientEntry(
                entry_id=f"GRD-{uuid.uuid4().hex[:10].upper()}",
                created_at=_utc_now_iso(),
                source=source,
                actor_id=str(actor_id),
                actor_role=str(actor_role),
                item_id=str(item_id or ""),
                action=str(action or ""),
                target_object_type=str(target_object_type or ""),
                target_object_id=str(target_object_id or ""),
                reason=str(reason or "").strip(),
                params=dict(params or {}),
                diff_summary=[dict(c) for c in (diff_summary or ())],
            )
            self._entries.append(entry)
            if self.path is not None:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(entry.model_dump(mode="json"), ensure_ascii=False) + "\n")
            return entry

    def list_entries(
        self,
        *,
        status: str | None = None,
        source: str | None = None,
    ) -> list[GradientEntry]:
        with self._lock:
            out = list(reversed(self._entries))
            if status:
                target_st = str(status).strip().upper()
                out = [e for e in out if e.triage_status == target_st]
            if source:
                target_src = str(source).strip().lower()
                out = [e for e in out if e.source == target_src]
            return out

    def triage(
        self,
        entry_id: str,
        *,
        status: GradientTriageStatus,
        note: str = "",
        actor_id: str = "",
    ) -> GradientEntry:
        with self._lock:
            for idx, entry in enumerate(self._entries):
                if entry.entry_id == entry_id:
                    updated = entry.model_copy(
                        update={
                            "triage_status": status,
                            "triage_note": str(note or "").strip(),
                            "triaged_by": str(actor_id or ""),
                            "triaged_at": _utc_now_iso(),
                        }
                    )
                    self._entries[idx] = updated
                    self._write_all()
                    return updated
            raise ObjectNotFoundError(f"gradient entry {entry_id!r} not found")


# ---------------------------------------------------------------------------
# Request Payloads & Shared Surface Service Helpers
# ---------------------------------------------------------------------------
class _WorkforcePolicyPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    emergency_halt: bool | None = None
    halt_reason: str | None = None
    role: str | None = None
    halted: bool | None = None
    mode: AutonomyMode | None = None
    max_value: float | None = None


class _FeedbackTriagePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: GradientTriageStatus
    note: str = ""


class _WorkersTickPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_rounds: int = 3
    worker_id: str | None = None


class _AutopilotTogglePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    running: bool
    poll_interval_seconds: float | None = None


class _QuickOrderDispatchPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preset_id: str | None = None
    action: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    run_id: str | None = None


def _caller_can_access_work_item_entry(
    service: Any,
    caller_actor: Actor,
    entry: Mapping[str, Any],
) -> bool:
    """Enforce caller RLS on both the WorkItem record and its target record."""
    if not caller_actor.has_access(entry.get("security_tags") or ()):
        return False
    obj_type = str(entry.get("object_type") or "").strip()
    item_id = str(entry.get("item_id") or "").strip()
    if obj_type and item_id:
        loaded = service.runtime.load_object(obj_type, item_id)
        if loaded is not None and not caller_actor.has_access(loaded.security_tags):
            return False
    target_type = str(entry.get("target_object_type") or "").strip()
    target_id = str(entry.get("target_object_id") or "").strip()
    if target_type and target_id:
        t_loaded = service.runtime.load_object(target_type, target_id)
        if t_loaded is not None and not caller_actor.has_access(t_loaded.security_tags):
            return False
    return True


def _caller_can_access_item_id(
    service: Any,
    caller_actor: Actor,
    item_id: str | None,
) -> bool:
    """Return True if ``item_id`` is empty or visible (along with its target) to ``caller_actor``."""
    clean_id = str(item_id or "").strip()
    if not clean_id:
        return True
    for cls in discover_work_item_types(service.runtime.spec):
        loaded = service.runtime.load_object(cls.__name__, clean_id)
        if loaded is None:
            continue
        if not caller_actor.has_access(loaded.security_tags):
            return False
        desc = infer_work_item_descriptor(service.runtime.spec, object_type=cls.__name__)
        if desc is not None:
            props = loaded.data or {}
            t_type = str(props.get(desc.target_type_field) or "").strip()
            t_id = str(props.get(desc.target_id_field) or "").strip()
            if t_type and t_id:
                t_loaded = service.runtime.load_object(t_type, t_id)
                if t_loaded is not None and not caller_actor.has_access(t_loaded.security_tags):
                    return False
        return True
    return True


def _filter_workers_payload_for_caller(
    payload: Mapping[str, Any],
    service: Any,
    caller_actor: Actor,
) -> dict[str, Any]:
    """Filter worker snapshots & execution steps strictly through ``caller_actor`` RLS."""
    from .console_server import _intersect_clearance_tags

    out = dict(payload)
    filtered_workers: list[dict[str, Any]] = []
    for raw_w in payload.get("workers") or ():
        w = dict(raw_w)
        visible_items: list[dict[str, Any]] = []
        for entry in w.get("work_items") or ():
            if not _caller_can_access_work_item_entry(service, caller_actor, entry):
                continue
            clean_entry = dict(entry)
            clean_entry.pop("security_tags", None)
            visible_items.append(clean_entry)
        w["work_items"] = visible_items
        w["active_item_count"] = sum(1 for it in visible_items if it.get("is_active"))
        w["completed_item_count"] = sum(
            1 for it in visible_items if not it.get("is_active") and it.get("status") == "COMPLETED"
        )

        w_actor_id = str(w.get("actor_id") or "")
        w_role = str(w.get("role") or "")
        scoped_actor = Actor(
            actor_id=w_actor_id,
            role=w_role,
            clearance_tags=_intersect_clearance_tags(
                caller_actor.clearance_tags,
                w.get("clearance_tags") or (),
            ),
        )
        raw_pending = RoleInbox.poll_inbox(
            service.runtime,
            scoped_actor,
            include_completed=False,
            assigned_only=True,
        )
        caller_pending = [
            it
            for it in raw_pending
            if _caller_can_access_work_item_entry(service, caller_actor, it)
        ]
        w["total_inbox_count"] = len(caller_pending)
        w["pending_count"] = sum(
            1
            for it in caller_pending
            if it.get("card_kind") != "APPROVAL"
            and (
                not str(it.get("claimed_by_actor_id") or "").strip()
                or str(it.get("claimed_by_actor_id") or "").strip() == w_actor_id
            )
        )
        filtered_workers.append(w)

    out["workers"] = filtered_workers
    if "recent_runs" in out:
        out["recent_runs"] = [
            dict(s)
            for s in (out.get("recent_runs") or ())
            if _caller_can_access_item_id(service, caller_actor, s.get("item_id"))
            and _caller_can_access_item_id(service, caller_actor, s.get("spawned_item_id"))
        ]
    if "steps" in out:
        out["steps"] = [
            dict(s)
            for s in (out.get("steps") or ())
            if _caller_can_access_item_id(service, caller_actor, s.get("item_id"))
            and _caller_can_access_item_id(service, caller_actor, s.get("spawned_item_id"))
        ]
    return out


def _build_role_workers_snapshot(service: Any, actor: Any) -> dict[str, Any]:
    reg = getattr(service, "role_agent_registry", None)
    display = service._merged_display()
    quick_orders = [dict(q) for q in (getattr(service, "quick_orders", None) or ())]
    llm_ready, _, llm_model = service._resolve_llm_mode_and_cfg()
    eff_worker_model = str(llm_model or "deterministic") if llm_ready else "deterministic"
    if reg is None:
        return {
            "ok": True,
            "enabled": False,
            "worker_llm_ready": bool(llm_ready),
            "worker_llm_model": eff_worker_model,
            "work_item_types": [],
            "emergency_halt": bool(service.autonomy_controller.policy.emergency_halt),
            "halt_reason": str(service.autonomy_controller.policy.halt_reason or ""),
            "can_dispatch": bool(
                service.work_queue_binding is not None
                and actor.role in service.admin_roles
            ),
            "workers": [],
            "quick_orders": quick_orders,
            "recent_runs": [],
            "autopilot": {
                "running": False,
                "poll_interval_seconds": 1.0,
                "last_tick_at": None,
                "total_auto_rounds": 0,
                "fault_note": None,
            },
        }

    snap = reg.snapshot(
        service.runtime,
        service.autonomy_controller,
        display=display,
    )
    return _filter_workers_payload_for_caller(
        {
            **snap,
            "worker_llm_ready": bool(llm_ready),
            "worker_llm_model": eff_worker_model,
            "can_dispatch": True,
            "quick_orders": quick_orders,
        },
        service,
        actor,
    )


def _build_workforce_snapshot(service: Any, actor: Any) -> dict[str, Any]:
    display = service._merged_display()
    role_labels = display.get("roles") or {}
    ctrl = service.autonomy_controller
    policy = ctrl.policy
    ledger = list(ctrl.ledger)
    runs = service.runtime.list_action_runs()

    role_stats: dict[str, dict[str, int]] = {}

    def _bucket(role_name: str) -> dict[str, int]:
        return role_stats.setdefault(
            role_name,
            {
                "auto_committed": 0,
                "escalated": 0,
                "intercepted": 0,
                "halted": 0,
            },
        )

    for entry in ledger:
        b = _bucket(str(entry.actor_role or ""))
        if entry.outcome == "AUTO_COMMITTED":
            b["auto_committed"] += 1
        elif entry.outcome in ("ESCALATED_COMMITTED", "ESCALATION_REQUIRED"):
            b["escalated"] += 1
        elif entry.outcome == "EMERGENCY_HALTED":
            b["halted"] += 1
        elif not entry.valid:
            b["intercepted"] += 1

    # Also include rejected direct runtime runs not captured in shadow ledger
    ledger_run_ids = {str(e.run_id) for e in ledger}
    for run in runs:
        rid = str(run.get("run_id", ""))
        if rid in ledger_run_ids:
            continue
        r_role = str(run.get("actor_role") or "")
        st = str(run.get("status") or "")
        if st == "REJECTED":
            _bucket(r_role)["intercepted"] += 1

    masked_counts_by_role: dict[str, int] = {}
    for ot_cls in service.runtime.spec.object_types.values():
        masked_map = getattr(ot_cls, "__masked_fields__", {}) or {}
        for allowed in masked_map.values():
            allowed_set = set(allowed or ())
            for rname in service.runtime.spec.roles:
                if rname == "system":
                    continue
                if rname not in allowed_set and "*" not in allowed_set:
                    masked_counts_by_role[rname] = masked_counts_by_role.get(rname, 0) + 1

    halted_set = set(policy.halted_roles)
    roles_out: list[dict[str, Any]] = []
    for role_name, role_def in service.runtime.spec.roles.items():
        if role_name == "system":
            continue
        resolved_rule = policy.resolve("*", role_name)
        allowed_actions = [
            aname
            for aname, adef in service.runtime.spec.actions.items()
            if not adef.allowed_roles or role_name in adef.allowed_roles
        ]
        stats = role_stats.get(
            role_name,
            {"auto_committed": 0, "escalated": 0, "intercepted": 0, "halted": 0},
        )
        roles_out.append(
            {
                "role": role_name,
                "display_name": str(role_labels.get(role_name) or role_name),
                "mode": resolved_rule.mode,
                "max_value": resolved_rule.max_value,
                "halted": role_name in halted_set,
                "allowed_action_count": len(allowed_actions),
                "allowed_actions": sorted(allowed_actions),
                "masked_field_count": masked_counts_by_role.get(role_name, 0),
                "auto_committed_count": stats["auto_committed"],
                "escalated_count": stats["escalated"],
                "intercepted_count": stats["intercepted"],
                "halted_count": stats["halted"],
            }
        )

    return {
        "ok": True,
        "emergency_halt": bool(policy.emergency_halt),
        "halt_reason": str(policy.halt_reason or ""),
        "halted_roles": list(policy.halted_roles),
        "default_mode": policy.default_mode,
        "can_manage": actor.role in service.admin_roles,
        "roles": roles_out,
    }


def _build_sql_roi_summary(service: Any, actor: Any) -> dict[str, Any]:
    display = service._merged_display()
    obj_labels = display.get("objects") or {}
    sql_shell = OntologySqlShell(service.runtime)
    schema_info = sql_shell.describe_schema(actor)
    tables = list(schema_info.get("tables") or ())

    object_summaries: list[dict[str, Any]] = []
    total_visible_records = 0
    sql_queries_executed = 0

    for tbl in tables:
        ot_name = str(tbl.get("table") or tbl.get("object_type") or "")
        if not ot_name:
            continue
        cols = list(tbl.get("columns") or ())
        sum_col: str | None = None
        for c in cols:
            cname = str(c.get("name") or "")
            ctype = str(c.get("type") or "")
            is_masked = bool(c.get("masked"))
            if is_masked:
                continue
            if ctype in ("int", "float", "number", "integer") and (
                cname in ("amount_total", "amount", "total_amount", "payment_amount")
                or cname.endswith("_cents")
            ):
                sum_col = cname
                break

        try:
            if sum_col is not None:
                sql = (
                    f'SELECT COUNT(*) AS record_count, SUM("{sum_col}") AS total_metric '
                    f'FROM "{ot_name}"'
                )
            else:
                sql = f'SELECT COUNT(*) AS record_count FROM "{ot_name}"'
            res = sql_shell.query(sql, actor)
            sql_queries_executed += 1
            row = res.rows[0] if res.rows else {}
            cnt = int(row.get("record_count") or 0)
            raw_sum = row.get("total_metric")
            metric_val: float | None = None
            if raw_sum is not None:
                metric_val = float(raw_sum) / 100.0 if sum_col and sum_col.endswith("_cents") else float(raw_sum)
            total_visible_records += cnt
            object_summaries.append(
                {
                    "object_type": ot_name,
                    "display_label": str(obj_labels.get(ot_name) or ot_name),
                    "record_count": cnt,
                    "metric_field": sum_col,
                    "metric_total": round(metric_val, 2) if metric_val is not None else None,
                }
            )
        except OpenOntologyError:
            continue

    runs = service._filter_runs_for_actor(service.runtime.list_action_runs(), actor)
    ledger = service._filter_shadow_for_actor(service.autonomy_controller.ledger, actor)
    committed_count = sum(1 for r in runs if r.get("status") == "COMMITTED")
    rejected_count = sum(1 for r in runs if r.get("status") == "REJECTED")
    reverted_count = sum(1 for r in runs if r.get("status") == "REVERTED")
    auto_committed = sum(1 for e in ledger if e.outcome == "AUTO_COMMITTED")
    escalated_count = sum(
        1 for e in ledger if e.outcome in ("ESCALATED_COMMITTED", "ESCALATION_REQUIRED")
    )
    halted_count = sum(1 for e in ledger if e.outcome == "EMERGENCY_HALTED")

    return {
        "ok": True,
        "actor_id": actor.actor_id,
        "actor_role": actor.role,
        "emergency_halt": bool(service.autonomy_controller.policy.emergency_halt),
        "sql_queries_executed": sql_queries_executed,
        "summary": {
            "total_visible_records": total_visible_records,
            "visible_categories": sum(1 for s in object_summaries if s["record_count"] > 0),
            "committed_count": committed_count,
            "auto_committed_count": auto_committed,
            "escalated_count": escalated_count,
            "rejected_count": rejected_count,
            "reverted_count": reverted_count,
            "halted_count": halted_count,
            "external_dirty_writes": 0,
        },
        "object_summaries": sorted(
            [s for s in object_summaries if s["record_count"] > 0],
            key=lambda item: (-item["record_count"], item["object_type"]),
        ),
    }


def _default_card_payload(
    item_ctx: Mapping[str, Any],
    changes: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build a strictly domain-agnostic, vendor-free interactive approval card payload."""
    item_id = str(item_ctx.get("item_id") or "")
    title = str(item_ctx.get("title") or item_id)
    status_label = str(item_ctx.get("status_label") or item_ctx.get("status") or "")
    return {
        "schema_version": "1.0",
        "card_type": "work_item_approval",
        "item_id": item_id,
        "header": {
            "title": title,
            "subtitle": str(item_ctx.get("subtitle") or ""),
            "status": status_label,
        },
        "body": {
            "target_label": str(item_ctx.get("target_label") or ""),
            "assignee_label": str(item_ctx.get("assignee_label") or ""),
            "action_label": str(item_ctx.get("action_label") or ""),
            "diff_changes": list(changes),
        },
        "actions": [
            {"id": "approve", "label": "批准并执行", "style": "primary"},
            {"id": "reject", "label": "驳回并反馈原因", "style": "danger"},
        ],
    }


def create_surfaces_router(service: Any) -> APIRouter:
    """Create thin surface router shared across app, builder, and fde console deployments."""
    router = APIRouter()

    def _actor(req: Request) -> Any:
        return service.resolve_request_actor(
            req.headers,
            query_actor_id=req.query_params.get("actor_id"),
        )

    @router.get("/api/app/health")
    def api_app_health() -> dict[str, Any]:
        return {"ok": True, "surface": "app", "status": "online"}

    @router.get("/api/builder/health")
    def api_builder_health() -> dict[str, Any]:
        return {"ok": True, "surface": "builder", "status": "online"}

    @router.get("/api/fde/health")
    def api_fde_health() -> dict[str, Any]:
        return {"ok": True, "surface": "fde", "status": "online"}

    @router.get("/api/blueprint/export")
    def api_blueprint_export(req: Request) -> dict[str, Any]:
        return service.get_blueprint(_actor(req))

    # -- Phase 2 Customer Workforce & Circuit Breaker ----------------------
    @router.get("/api/app/workforce")
    def api_app_workforce(req: Request) -> dict[str, Any]:
        actor = _actor(req)
        with service._lock:
            return _build_workforce_snapshot(service, actor)

    @router.post("/api/app/workforce/policy")
    def api_app_update_workforce_policy(
        payload: _WorkforcePolicyPayload,
        req: Request,
    ) -> dict[str, Any]:
        actor = _actor(req)
        with service._lock:
            service._require_admin_ops(actor)
            ctrl = service.autonomy_controller
            if payload.emergency_halt is not None:
                ctrl.set_emergency_halt(
                    payload.emergency_halt,
                    reason=payload.halt_reason or "",
                )
            if payload.role:
                if payload.halted is not None:
                    ctrl.set_role_halted(payload.role, payload.halted)
                if payload.mode is not None:
                    ctrl.upsert_role_rule(
                        payload.role,
                        payload.mode,
                        max_value=payload.max_value,
                    )
            service.notify_workers()
            return _build_workforce_snapshot(service, actor)

    # -- Phase 2 Customer Work-Queue Preview & Generic Interactive Card ----
    @router.get("/api/app/agents/status")
    def api_app_agents_status(req: Request) -> dict[str, Any]:
        actor = _actor(req)
        with service._lock:
            snap = _build_role_workers_snapshot(service, actor)
            return {
                "ok": True,
                "worker_llm_ready": snap["worker_llm_ready"],
                "worker_llm_model": snap["worker_llm_model"],
                "active_worker_count": int(snap.get("active_worker_count") or 0),
                "emergency_halt": bool(snap.get("emergency_halt")),
            }

    @router.get("/api/app/agents/workers")
    def api_app_list_workers(req: Request) -> dict[str, Any]:
        actor = _actor(req)
        with service._lock:
            return _build_role_workers_snapshot(service, actor)

    @router.post("/api/app/agents/workers/tick")
    def api_app_tick_workers(
        payload: _WorkersTickPayload,
        req: Request,
    ) -> dict[str, Any]:
        actor = _actor(req)
        with service._lock:
            reg = getattr(service, "role_agent_registry", None)
            if reg is None:
                if payload.worker_id:
                    raise _not_found(f"unknown worker_id {payload.worker_id!r}")
                return {
                    **_build_role_workers_snapshot(service, actor),
                    "rounds_executed": 0,
                    "steps": [],
                }
            res = reg.tick(
                service.runtime,
                service.autonomy_controller,
                max_rounds=payload.max_rounds,
                worker_id=payload.worker_id,
                display=service._merged_display(),
            )
            return _filter_workers_payload_for_caller(
                {
                    **res,
                    "can_dispatch": True,
                    "quick_orders": [dict(q) for q in (getattr(service, "quick_orders", None) or ())],
                },
                service,
                actor,
            )

    @router.post("/api/app/agents/autopilot")
    def api_app_toggle_workers_autopilot(
        payload: _AutopilotTogglePayload,
        req: Request,
    ) -> dict[str, Any]:
        actor = _actor(req)
        with service._lock:
            service._require_admin_ops(actor)
            if payload.running:
                service.start_worker_autopilot(
                    poll_interval_seconds=payload.poll_interval_seconds,
                )
            else:
                service.stop_worker_autopilot()
            service.notify_workers()
            return _build_role_workers_snapshot(service, actor)

    @router.post("/api/app/agents/workers/dispatch")
    def api_app_dispatch_quick_order(
        payload: _QuickOrderDispatchPayload,
        req: Request,
    ) -> dict[str, Any]:
        actor = _actor(req)
        with service._lock:
            preset_match: dict[str, Any] | None = None
            preset_id = str(payload.preset_id or "").strip()
            if preset_id:
                for q in getattr(service, "quick_orders", None) or ():
                    if str(q.get("preset_id") or "") == preset_id:
                        preset_match = dict(q)
                        break
                if preset_match is None:
                    raise _not_found(f"quick_order preset {preset_id!r} not found")
                act_name = str(preset_match.get("action") or "").strip()
                if not act_name:
                    raise ValueError(f"quick_order preset {preset_id!r} has no action")
                act_params = dict(preset_match.get("params") or {})
                preset_title = str(preset_match.get("title") or act_name)
            else:
                act_name = str(payload.action or "").strip()
                if not act_name:
                    raise ValueError("action or valid preset_id is required")
                allowed_create_ops: set[str] = set()
                for wi_cls in discover_work_item_types(service.runtime.spec):
                    desc = infer_work_item_descriptor(
                        service.runtime.spec,
                        object_type=wi_cls.__name__,
                    )
                    if desc is not None and desc.create_op:
                        allowed_create_ops.add(desc.create_op)
                if act_name not in allowed_create_ops:
                    denied = PermissionDeniedError(
                        f"action {act_name!r} is not permitted on worker dispatch; "
                        "only whitelisted quick_orders or WorkItem creation actions are allowed"
                    )
                    denied.code = "DISPATCH_ACTION_NOT_ALLOWED"  # type: ignore[attr-defined]
                    raise denied
                act_params = dict(payload.params or {})
                preset_title = act_name

            dispatch_actor = actor
            desired_aid = str((preset_match or {}).get("actor_id") or "").strip()
            if desired_aid and actor.role in service.admin_roles:
                prof = service._demo_profiles.get(desired_aid)
                if prof is not None:
                    dispatch_actor = prof.to_actor(service.org_directory)
                elif service.org_directory is not None:
                    try:
                        dispatch_actor = service.org_directory.resolve_actor(desired_aid)
                    except OpenOntologyError:
                        dispatch_actor = actor

            rid = (payload.run_id or "").strip() or f"ORD-{uuid.uuid4().hex[:10].upper()}"
            assert_external_actor_boundary(service.runtime.spec, dispatch_actor, act_name)
            run = service.runtime.submit_action(rid, act_name, act_params, dispatch_actor)
            service.notify_workers()
            order_id: str | None = None
            for ch in (run.get("object_diff") or {}).get("object_changes") or ():
                if ch.get("kind") == "create" and ch.get("object_id"):
                    order_id = str(ch["object_id"])
                    break

            snap = _build_role_workers_snapshot(service, actor)
            return {
                **snap,
                "dispatched": True,
                "preset_id": payload.preset_id,
                "order_id": order_id,
                "run_id": run.get("run_id") or rid,
                "message": (
                    f"已下达「{preset_title}」（指令单 {order_id}）"
                    if order_id
                    else f"已下达「{preset_title}」"
                ),
            }

    @router.get("/api/app/work-queue/{item_id}/preview")
    def api_app_work_queue_preview(item_id: str, req: Request) -> dict[str, Any]:
        return service.preview_work_queue_item(item_id, _actor(req))

    @router.get("/api/app/work-queue/{item_id}/card-payload")
    def api_app_work_queue_card_payload(item_id: str, req: Request) -> dict[str, Any]:
        actor = _actor(req)
        preview = service.preview_work_queue_item(item_id, actor)
        item_ctx = dict(preview.get("card_context") or {})
        changes = list(preview.get("changes") or ())
        if service.card_renderer is not None:
            rendered = service.card_renderer(item_ctx, changes)
        else:
            rendered = _default_card_payload(item_ctx, changes)
        return {
            "ok": True,
            "item_id": item_id,
            "card": rendered,
        }

    # -- Phase 2 Customer ROI Summary backed by OntologySqlShell -----------
    @router.get("/api/app/roi-summary")
    def api_app_roi_summary(req: Request) -> dict[str, Any]:
        actor = _actor(req)
        with service._lock:
            return _build_sql_roi_summary(service, actor)

    # -- Phase 2 Builder Feedback & Triage over GradientLedger -------------
    @router.get("/api/builder/feedback")
    def api_builder_feedback(
        req: Request,
        status: str | None = Query(default=None),
        source: str | None = Query(default=None),
    ) -> dict[str, Any]:
        _actor(req)
        with service._lock:
            display = service._merged_display()
            act_labels = display.get("actions") or {}
            obj_labels = display.get("objects") or {}
            role_labels = display.get("roles") or {}
            all_entries = service.gradient_ledger.list_entries()
            filtered = service.gradient_ledger.list_entries(status=status, source=source)
            items = [
                {
                    **e.model_dump(mode="json"),
                    "action_label": str(act_labels.get(e.action) or e.action),
                    "target_object_label": str(
                        obj_labels.get(e.target_object_type) or e.target_object_type
                    ),
                    "actor_role_label": str(role_labels.get(e.actor_role) or e.actor_role),
                }
                for e in filtered
            ]
            return {
                "ok": True,
                "items": items,
                "summary": {
                    "total_count": len(all_entries),
                    "open_count": sum(1 for e in all_entries if e.triage_status == "OPEN"),
                    "adopted_count": sum(
                        1 for e in all_entries if e.triage_status == "ADOPTED_FOR_M1"
                    ),
                    "overlay_count": sum(
                        1 for e in all_entries if e.triage_status == "KEPT_AS_OVERLAY"
                    ),
                    "dismissed_count": sum(1 for e in all_entries if e.triage_status == "DISMISSED"),
                },
            }

    @router.post("/api/builder/feedback/{entry_id}/triage")
    def api_builder_triage_feedback(
        entry_id: str,
        payload: _FeedbackTriagePayload,
        req: Request,
    ) -> dict[str, Any]:
        actor = _actor(req)
        with service._lock:
            updated = service.gradient_ledger.triage(
                entry_id,
                status=payload.status,
                note=payload.note,
                actor_id=actor.actor_id,
            )
            dumped = updated.model_dump(mode="json")
            return {
                "ok": True,
                "entry": dumped,
                "item": dumped,
            }

    # -- Phase 4 Live Builder Workspace Overlays (/api/builder/overlay/*) --
    @router.get("/api/builder/overlay")
    def api_builder_get_overlay(req: Request) -> dict[str, Any]:
        _actor(req)
        state = service.builder_workspace.get_state()
        return {
            "ok": True,
            "allow_live_edit": bool(service.allow_live_builder_edit),
            **state,
        }

    def _live_edit_disabled_response() -> JSONResponse:
        return JSONResponse(
            status_code=403,
            content={
                "ok": False,
                "status": "REJECTED",
                "code": BUILDER_LIVE_EDIT_DISABLED,
                "error_code": BUILDER_LIVE_EDIT_DISABLED,
                "message": "当前环境已关闭在线建模写权限（只读蓝图模式）。",
                "error": "live builder edit is disabled",
            },
        )

    @router.post("/api/builder/overlay/ops")
    def api_builder_apply_overlay_op(
        payload: dict[str, Any],
        req: Request,
    ) -> Response:
        actor = _actor(req)
        if not service.allow_live_builder_edit:
            return _live_edit_disabled_response()
        op_record = service.builder_workspace.apply_op(payload)
        state = service.builder_workspace.get_state()
        blueprint = service.get_blueprint(actor)
        return JSONResponse(
            status_code=200,
            content={
                "ok": True,
                "applied": op_record,
                "allow_live_edit": bool(service.allow_live_builder_edit),
                **state,
                "blueprint_fingerprint": blueprint["blueprint_fingerprint"],
            },
        )

    @router.post("/api/builder/overlay/undo")
    def api_builder_undo_overlay(req: Request) -> Response:
        actor = _actor(req)
        if not service.allow_live_builder_edit:
            return _live_edit_disabled_response()
        removed = service.builder_workspace.undo()
        state = service.builder_workspace.get_state()
        blueprint = service.get_blueprint(actor)
        return JSONResponse(
            status_code=200,
            content={
                "ok": True,
                "undone": removed,
                "allow_live_edit": bool(service.allow_live_builder_edit),
                **state,
                "blueprint_fingerprint": blueprint["blueprint_fingerprint"],
            },
        )

    @router.post("/api/builder/overlay/reset")
    def api_builder_reset_overlay(req: Request) -> Response:
        actor = _actor(req)
        if not service.allow_live_builder_edit:
            return _live_edit_disabled_response()
        cleared = service.builder_workspace.reset()
        state = service.builder_workspace.get_state()
        blueprint = service.get_blueprint(actor)
        return JSONResponse(
            status_code=200,
            content={
                "ok": True,
                "cleared_count": len(cleared),
                "allow_live_edit": bool(service.allow_live_builder_edit),
                **state,
                "blueprint_fingerprint": blueprint["blueprint_fingerprint"],
            },
        )

    @router.get("/api/builder/overlay/export-python")
    def api_builder_export_python(req: Request) -> dict[str, Any]:
        _actor(req)
        code = service.builder_workspace.export_python_code()
        state = service.builder_workspace.get_state()
        return {
            "ok": True,
            "filename": "builder_live_overlay.py",
            "op_count": state["op_count"],
            "code": code,
        }

    from .fde_copilot import create_fde_copilot_router
    from .fde_surfaces import create_fde_router
    from .role_agent_chat import create_role_agent_chat_router

    router.include_router(create_fde_router(service))
    router.include_router(create_fde_copilot_router(service))
    router.include_router(create_role_agent_chat_router(service))
    return router


def create_surface_guard_middleware(app: FastAPI, service: Any) -> None:
    """Attach physical surface gating (404 SURFACE_DISABLED) and app-surface error sanitization."""

    @app.middleware("http")
    async def _surface_guard_middleware(req: Request, call_next: Any) -> Response:
        req_surface = required_surface_for_api_path(req.url.path)
        if req_surface is not None and req_surface not in service.enabled_surfaces:
            return JSONResponse(
                status_code=404,
                content={
                    "ok": False,
                    "code": SURFACE_DISABLED,
                    "error_code": SURFACE_DISABLED,
                    "surface": req_surface,
                    "message": _CUSTOMER_ERROR_MAP[SURFACE_DISABLED],
                    "error": _CUSTOMER_ERROR_MAP[SURFACE_DISABLED],
                    "hint_zh": _CUSTOMER_ERROR_MAP[SURFACE_DISABLED],
                },
            )

        resp: Response = await call_next(req)
        if not is_customer_app_request(
            req.url.path,
            req.headers,
            enabled_surfaces=service.enabled_surfaces,
        ):
            return resp

        content_type = (resp.headers.get("content-type") or "").lower()
        if "application/json" not in content_type:
            return resp

        body_chunks: list[bytes] = []
        async for chunk in resp.body_iterator:
            if isinstance(chunk, (bytes, bytearray)):
                body_chunks.append(bytes(chunk))
            else:
                body_chunks.append(str(chunk).encode("utf-8"))
        raw_body = b"".join(body_chunks)

        if not raw_body:
            headers = {
                k: v for k, v in resp.headers.items() if k.lower() != "content-length"
            }
            return Response(
                content=raw_body,
                status_code=resp.status_code,
                headers=headers,
                media_type=resp.media_type,
            )

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception:
            headers = {
                k: v for k, v in resp.headers.items() if k.lower() != "content-length"
            }
            return Response(
                content=raw_body,
                status_code=resp.status_code,
                headers=headers,
                media_type=resp.media_type,
            )

        if isinstance(payload, dict):
            payload.pop("state_fingerprint", None)
            is_err = (
                resp.status_code >= 400
                or payload.get("ok") is False
                or payload.get("valid") is False
                or str(payload.get("status") or "").upper() == "REJECTED"
            )
            if is_err and payload.get("code") != SURFACE_DISABLED:
                err_code = str(payload.get("error_code") or payload.get("code") or "")
                raw_msg = str(
                    payload.get("error")
                    or payload.get("message")
                    or payload.get("hint_zh")
                    or payload.get("detail")
                    or ""
                )
                clean_msg = translate_customer_error(
                    err_code,
                    raw_msg,
                    display=service._merged_display(),
                )
                payload["message"] = clean_msg
                payload["error"] = clean_msg
                payload["hint_zh"] = clean_msg
                if isinstance(payload.get("detail"), str):
                    payload["detail"] = clean_msg

            headers = {
                k: v for k, v in resp.headers.items() if k.lower() != "content-length"
            }
            return JSONResponse(
                status_code=resp.status_code,
                content=payload,
                headers=headers,
            )

        headers = {
            k: v for k, v in resp.headers.items() if k.lower() != "content-length"
        }
        return Response(
            content=raw_body,
            status_code=resp.status_code,
            headers=headers,
            media_type=resp.media_type,
        )
