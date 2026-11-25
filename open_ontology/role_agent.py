"""Pure M2 autonomous RoleAgentWorker and RoleAgentRegistry over ``RoleInbox``.

A Role Agent binds a declarative岗位/role ``Actor`` identity to a stateless
``RoleInbox`` polling loop, counterfactual preflight (``simulate_action``),
optional remediation planning (delegating prerequisite ``WorkItem`` subtasks to
peer roles), and governed execution through ``AutonomyRampController`` (strictly
respecting autonomy ceilings, escalations, and global/role emergency halts).
"""

from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime, timezone
import json
import re
import threading
import time
from typing import Any, Callable, Iterable, Literal, Mapping, Sequence
import uuid

from pydantic import BaseModel, ConfigDict, Field

from .autonomy import AutonomyMode, AutonomyPolicy, AutonomyRampController
from .inbox import RoleInbox, WorkItemDescriptor, discover_work_item_types, infer_work_item_descriptor
from .runtime import OntologyRuntime, SimulationResult
from .spec import Actor, InvariantError, ObjectNotFoundError, OntologySpec, OpenOntologyError

_VALID_ACTOR_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]+$")

_DEFAULT_STATUS_LABELS: dict[str, str] = {
    "OPEN": "待接单",
    "CLAIMED": "办理中",
    "IN_PROGRESS": "办理中",
    "SLA_BREACHED": "已超时",
    "ESCALATED": "已转人工审批",
    "COMPLETED": "已办结",
    "REJECTED": "已驳回",
    "CANCELLED": "已取消",
}


def _worker_not_found(worker_id: str) -> ObjectNotFoundError:
    exc = ObjectNotFoundError(f"unknown worker_id {worker_id!r}")
    exc.code = "OBJECT_NOT_FOUND"  # type: ignore[attr-defined]
    return exc


def _field_type_summary(finfo: Any) -> str:
    ann = getattr(finfo, "annotation", None)
    if ann is None:
        return "any"
    name = getattr(ann, "__name__", None)
    if name:
        return str(name)
    return str(ann).replace("typing.", "")


def compile_role_agent_prompt(
    spec: OntologySpec,
    role: str,
    *,
    actor_id: str,
    display_name: str = "",
    clearance_tags: Iterable[str] = (),
    autonomy_policy: AutonomyPolicy | None = None,
    display: Mapping[str, Any] | None = None,
    custom_instructions: str = "",
) -> str:
    """Deterministically compile a structured role system prompt from ``OntologySpec``.

    Pure M2 compilation: inspects live ``ObjectType`` schemas, field-level masking,
    row-level security tags, authorized actions, invariants, and ``AutonomyPolicy``
    so any online schema evolution is immediately reflected without LLM guesswork.
    """
    clean_role = str(role or "").strip()
    if not clean_role or clean_role == "system" or clean_role not in spec.roles:
        raise InvariantError(
            f"undeclared or reserved role {role!r}",
            code="INVALID_ROLE",
        )
    clean_actor_id = str(actor_id or "").strip()
    if not clean_actor_id or not _VALID_ACTOR_ID_RE.match(clean_actor_id):
        raise InvariantError(
            f"invalid actor_id {actor_id!r}",
            code="INVALID_ACTOR_ID",
        )

    disp = dict(spec.display or {})
    if display:
        for sec, mapping in display.items():
            if isinstance(mapping, Mapping):
                merged_sec = dict(disp.get(sec) or {})
                merged_sec.update(mapping)
                disp[sec] = merged_sec

    role_labels = disp.get("roles") or {}
    obj_labels = disp.get("objects") or {}
    act_labels = disp.get("actions") or {}
    field_labels = disp.get("fields") or {}

    role_def = spec.roles[clean_role]
    role_label = str(role_labels.get(clean_role) or clean_role)
    clean_name = str(display_name or "").strip() or f"{role_label}数字员工"
    tags = sorted({str(t).strip() for t in clearance_tags if str(t).strip()})
    eff_policy = autonomy_policy or AutonomyPolicy(default_mode="SHADOW")
    rule = eff_policy.resolve("*", clean_role)

    if "*" in tags:
        rls_desc = "全量权限通配（`*`），可访问全部标签分片下授权对象。"
    elif tags:
        rls_desc = f"受行级安全（RLS）限定，仅可访问匹配标签 {tags} 或未标记对象的记录。"
    else:
        rls_desc = "受行级安全（RLS）严格限定，仅可访问无保密标签的公共记录。"

    lines: list[str] = [
        f"# 岗位智能体运行规范 · {clean_name}",
        "",
        "## 一、岗位身份与数据权限域",
        f"- 实例账号：`{clean_actor_id}`",
        f"- 所属岗位：{role_label}（`{clean_role}`）"
        + (f" — {role_def.description}" if role_def.description else ""),
        f"- 行级数据权限：{rls_desc}",
        f"- 权限标签集：{', '.join(tags) if tags else '（空）'}",
        "",
        "## 二、可见业务对象与列级脱敏红线",
    ]

    masked_all: list[str] = []
    if not spec.object_types:
        lines.append("- 当前模型尚未声明业务对象类型。")
    else:
        for ot_name, cls in sorted(spec.object_types.items()):
            ot_label = str(obj_labels.get(ot_name) or ot_name)
            pk_name = cls.primary_key_name()
            masked_map = getattr(cls, "__masked_fields__", {}) or {}
            masked_for_role: list[str] = []
            visible_cols: list[str] = []
            for fname in cls.model_fields:
                allowed_mask_roles = masked_map.get(fname)
                if allowed_mask_roles is not None and clean_role not in (allowed_mask_roles or ()):
                    masked_for_role.append(fname)
                    masked_all.append(f"{ot_name}.{fname}")
                else:
                    flabel = field_labels.get(f"{ot_name}.{fname}") or field_labels.get(fname)
                    visible_cols.append(f"{fname}({flabel})" if flabel else fname)
            lines.append(
                f"- `{ot_name}`（{ot_label}，主键 `{pk_name}`）：可读字段 [{', '.join(visible_cols)}]"
                + (
                    f"；脱敏隐藏字段：{', '.join(masked_for_role)}"
                    if masked_for_role
                    else ""
                )
            )

    if masked_all:
        lines.append(
            f"- **脱敏防探测红线**：以下列对你处于列级脱敏保护：{', '.join(masked_all)}。"
            "严禁在 SQL `WHERE` / `GROUP BY` / `HAVING` / `ORDER BY` 中使用脱敏列进行侧信道探测。"
        )
    else:
        lines.append("- **脱敏防探测红线**：若模型后续新增列级脱敏字段，同样严禁任何 SQL 侧信道探测。")

    lines.extend(["", "## 三、可用 MCP / 内核工具与授权业务动作"])
    work_item_types = [cls.__name__ for cls in discover_work_item_types(spec)]
    if work_item_types:
        lines.append(
            f"- `poll_inbox` / `resolve_inbox_item`：面向标准 `WorkItem`（{', '.join(work_item_types)}）"
            "拉取本岗待办工单，并在 RBAC / RLS / 职责分离（SoD）约束下接单、委派或完单。"
        )
    lines.extend(
        [
            "- `describe_sql_schema` / `query_sql`：只读 ANSI SQL 透视查询（自动叠加行级权限与列级脱敏）。",
            "- `describe_tbox` / `query_objects` / `get_object`：读取可见对象结构与单据快照。",
            "- `simulate_action`：零副作用反事实预演，任何写操作执行前必须先预演校验。",
        ]
    )

    authorized_actions: list[tuple[str, Any]] = [
        (aname, adef)
        for aname, adef in sorted(spec.actions.items())
        if not adef.allowed_roles or clean_role in adef.allowed_roles
    ]
    if authorized_actions:
        lines.append(
            f"- `submit_action`：在自治档位与规则护栏内执行下列共 {len(authorized_actions)} 项本岗授权动作："
        )
        for aname, adef in authorized_actions:
            act_label = str(act_labels.get(aname) or aname)
            param_fields = getattr(adef.params, "model_fields", {}) or {}
            params_summary = ", ".join(
                f"{pname}:{_field_type_summary(pinfo)}"
                for pname, pinfo in param_fields.items()
            )
            lines.append(
                f"  - `{aname}`（{act_label}）"
                + (f"：{adef.description}" if adef.description else "")
                + (f"｜参数：({params_summary})" if params_summary else "｜无额外参数")
            )
    else:
        lines.append("- 当前角色暂无可直接提交的写动作，请以只读核查、前置协作或工单转办为主。")

    lines.extend(["", "## 四、业务硬红线与自治执行纪律"])
    if spec.invariants or spec.transition_invariants:
        for inv_name, inv in sorted(spec.invariants.items()):
            lines.append(
                f"- 静态不变量 `{inv_name}`"
                + (f" [{inv.code}]" if inv.code else "")
                + f"：{inv.description or inv_name}"
            )
        for tinv_name, tinv in sorted(spec.transition_invariants.items()):
            lines.append(
                f"- 状态迁移不变量 `{tinv_name}`"
                + (f" [{tinv.code}]" if tinv.code else "")
                + f"：{tinv.description or tinv_name}"
            )
    else:
        lines.append("- 所有动作提交均受内核写门禁、RBAC/RLS 与乐观锁一致性守护。")

    if rule.mode == "SHADOW":
        mode_desc = "SHADOW（实习观望：仅执行反事实预演并记录影子台账，零正式业务写入）"
    elif rule.mode == "COPILOT_ESCALATE":
        mode_desc = "COPILOT_ESCALATE（人工复核：预演通过后自动提交负责人审批工单，不直接落库）"
    else:
        cap_desc = f"{rule.max_value}" if rule.max_value is not None else "未设数值上限（缺失数值时自动升级）"
        mode_desc = f"AUTO_UNDER_CEILING（限额自动：风险/规模 <= {cap_desc} 且预演通过时自动办结，超限转人类审批）"

    halted_now = bool(eff_policy.emergency_halt or clean_role in (eff_policy.halted_roles or ()))
    halt_note = (
        f"当前处于急停/暂停熔断状态（{eff_policy.halt_reason or '安全熔断已激活'}），严禁任何写入。"
        if halted_now
        else "如系统开启全局急停或本岗暂停，须立即止步保持零写入。"
    )
    lines.extend(
        [
            f"- 当前自治档位：{mode_desc}",
            f"- 熔断护栏：{halt_note}",
            "- 执行原则：严禁绕过 `simulate_action` 硬撞规则红线；若前置条件缺失可向对应负责岗派发协同前置 `WorkItem`，若触发限额或权限边界须立即升级人类负责人审批。",
        ]
    )

    clean_custom = str(custom_instructions or "").strip()
    if clean_custom:
        lines.extend(["", "## 五、FDE 补充作业要求", clean_custom])

    return "\n".join(lines)

StepOutcome = Literal[
    "COMPLETED",
    "DELEGATED_SUBTASK",
    "ESCALATED_TO_HUMAN",
    "WAITING_SUBTASK",
    "EMERGENCY_HALTED",
    "SHADOW_RECORDED",
    "BLOCKED",
    "IDLE",
]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RemediationPlan(BaseModel):
    """Structured prerequisite ``WorkItem`` delegation emitted when preflight fails."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    assignee_role: str
    action: str
    params: dict[str, Any] = Field(default_factory=dict)
    target_object_type: str = ""
    target_object_id: str = ""
    title: str = ""
    summary_zh: str = ""
    extra_order_fields: dict[str, Any] = Field(default_factory=dict)


class WorkerStepReport(BaseModel):
    """Serializable execution record emitted per step during a worker tick."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    step_id: str
    round_index: int = 1
    timestamp: str
    worker_id: str
    worker_name: str
    actor_id: str
    actor_role: str
    item_id: str | None = None
    item_title: str = ""
    action: str = ""
    outcome: StepOutcome
    committed: bool = False
    spawned_item_id: str | None = None
    target_assignee_role: str | None = None
    simulated_error_code: str | None = None
    summary_zh: str
    run_id: str | None = None


def _extract_created_object_id(run: Mapping[str, Any] | None, object_type: str) -> str | None:
    if not isinstance(run, Mapping):
        return None
    diff = run.get("object_diff")
    if not isinstance(diff, Mapping):
        return None
    for ch in diff.get("object_changes") or ():
        if not isinstance(ch, Mapping):
            continue
        if ch.get("kind") == "create" and ch.get("object_type") == object_type:
            oid = str(ch.get("object_id") or "").strip()
            if oid:
                return oid
    return None


def _load_child_items(
    runtime: OntologyRuntime,
    desc: WorkItemDescriptor,
    parent_id: str,
    actor: Actor,
) -> list[dict[str, Any]]:
    """Inspect existing child items referencing ``parent_id`` visible to ``actor``."""
    all_visible = RoleInbox.poll_inbox(
        runtime,
        actor,
        include_completed=True,
        assigned_only=False,
        object_type=desc.object_type,
    )
    return [it for it in all_visible if it.get("parent_order_id") == parent_id]


class RoleAgentWorker:
    """Autonomous role worker polling its ``RoleInbox`` via bounded M2 governance."""

    def __init__(
        self,
        worker_id: str,
        display_name: str,
        actor: Actor | Callable[[], Actor],
        *,
        description: str = "",
        remediation_planner: Callable[
            [OntologyRuntime, Actor, Mapping[str, Any], SimulationResult],
            RemediationPlan | None,
        ]
        | None = None,
        enabled: bool = True,
        custom_instructions: str = "",
        execution_engine: Literal["deterministic", "llm_assisted"] = "deterministic",
        provisioned_by: str = "system",
        created_at: str | None = None,
        llm_invoker: Callable[
            [str, Mapping[str, Any], SimulationResult],
            RemediationPlan | str | None,
        ]
        | None = None,
    ) -> None:
        self.worker_id = str(worker_id)
        self.display_name = str(display_name)
        self._actor_or_factory = actor
        self.description = str(description or "")
        self.remediation_planner = remediation_planner
        self.enabled = bool(enabled)
        self.custom_instructions = str(custom_instructions or "")
        self.execution_engine: Literal["deterministic", "llm_assisted"] = execution_engine
        self.provisioned_by = str(provisioned_by or "system")
        self.created_at = str(created_at or _utc_now_iso())
        self.llm_invoker = llm_invoker

    def resolve_actor(self) -> Actor:
        raw = self._actor_or_factory() if callable(self._actor_or_factory) else self._actor_or_factory
        if raw.actor_kind != "agent" or not raw.display_name:
            return raw.model_copy(
                update={
                    "display_name": raw.display_name or self.display_name,
                    "actor_kind": "agent",
                }
            )
        return raw

    def process_items(
        self,
        runtime: OntologyRuntime,
        autonomy_controller: AutonomyRampController,
        *,
        allowed_item_ids: set[str] | None = None,
        round_index: int = 1,
        display: Mapping[str, Any] | None = None,
    ) -> list[WorkerStepReport]:
        """Process eligible ``EXECUTION`` inbox items for this worker's role."""
        actor = self.resolve_actor()
        policy = autonomy_controller.policy
        pending_items = RoleInbox.poll_inbox(
            runtime,
            actor,
            include_completed=False,
            assigned_only=True,
        )
        eligible: list[dict[str, Any]] = []
        for it in pending_items:
            if it.get("card_kind") == "APPROVAL":
                continue
            claimed_by = str(it.get("claimed_by_actor_id") or "").strip()
            if claimed_by and claimed_by != actor.actor_id:
                continue
            if allowed_item_ids is not None and it["item_id"] not in allowed_item_ids:
                continue
            eligible.append(it)

        act_labels = (display or {}).get("actions") or {}
        role_labels = (display or {}).get("roles") or {}
        worker_role_label = str(role_labels.get(actor.role) or actor.role)

        if policy.emergency_halt or actor.role in policy.halted_roles:
            first_item = eligible[0] if eligible else None
            if first_item is not None and first_item.get("intent_action"):
                autonomy_controller.execute(
                    runtime,
                    actor,
                    f"WKR-HALT-{uuid.uuid4().hex[:8]}",
                    str(first_item["intent_action"]),
                    dict(first_item.get("intent_params") or {}),
                )
            reason = policy.halt_reason or (
                "该岗位当前处于暂停状态" if actor.role in policy.halted_roles else "已开启全局一键急停保护"
            )
            return [
                WorkerStepReport(
                    step_id=f"STP-{uuid.uuid4().hex[:8].upper()}",
                    round_index=round_index,
                    timestamp=_utc_now_iso(),
                    worker_id=self.worker_id,
                    worker_name=self.display_name,
                    actor_id=actor.actor_id,
                    actor_role=actor.role,
                    item_id=first_item["item_id"] if first_item else None,
                    item_title=first_item["title"] if first_item else "",
                    action=str(first_item.get("intent_action") or "") if first_item else "",
                    outcome="EMERGENCY_HALTED",
                    committed=False,
                    simulated_error_code="EMERGENCY_HALTED",
                    summary_zh=f"{self.display_name}（{worker_role_label}）触发熔断止步：{reason}，保持零写入。",
                )
            ]

        reports: list[WorkerStepReport] = []
        for item in eligible:
            item_id = str(item["item_id"])
            item_title = str(item["title"] or item_id)
            obj_type = str(item["object_type"])
            intent_action = str(item.get("intent_action") or "").strip()
            intent_params = dict(item.get("intent_params") or {})
            act_label = str(act_labels.get(intent_action) or intent_action)

            desc = infer_work_item_descriptor(runtime.spec, object_type=obj_type)
            if desc is None:
                continue

            if not intent_action or intent_action not in runtime.spec.actions:
                reports.append(
                    WorkerStepReport(
                        step_id=f"STP-{uuid.uuid4().hex[:8].upper()}",
                        round_index=round_index,
                        timestamp=_utc_now_iso(),
                        worker_id=self.worker_id,
                        worker_name=self.display_name,
                        actor_id=actor.actor_id,
                        actor_role=actor.role,
                        item_id=item_id,
                        item_title=item_title,
                        action=intent_action,
                        outcome="BLOCKED",
                        committed=False,
                        simulated_error_code="ACTION_NOT_FOUND",
                        summary_zh=f"{self.display_name} 无法识别工单 {item_title} 的目标操作。",
                    )
                )
                continue

            try:
                sim = runtime.simulate_action(intent_action, intent_params, actor)
            except OpenOntologyError as exc:
                reports.append(
                    WorkerStepReport(
                        step_id=f"STP-{uuid.uuid4().hex[:8].upper()}",
                        round_index=round_index,
                        timestamp=_utc_now_iso(),
                        worker_id=self.worker_id,
                        worker_name=self.display_name,
                        actor_id=actor.actor_id,
                        actor_role=actor.role,
                        item_id=item_id,
                        item_title=item_title,
                        action=intent_action,
                        outcome="BLOCKED",
                        committed=False,
                        simulated_error_code=getattr(exc, "code", None) or "SIMULATION_ERROR",
                        summary_zh=f"{self.display_name} 预演「{act_label}」未通过：{exc}",
                    )
                )
                continue

            if sim.valid:
                resolved = RoleInbox.resolve_item(
                    runtime,
                    item_id,
                    decision="complete",
                    note=f"{self.display_name} 安全预演通过后自动办结",
                    actor=actor,
                    autonomy_controller=autonomy_controller,
                    item_type=obj_type,
                )
                res_outcome = str(resolved.get("outcome") or "")
                if res_outcome == "COMPLETED" and resolved.get("committed"):
                    act_run = resolved.get("action_run") or {}
                    reports.append(
                        WorkerStepReport(
                            step_id=f"STP-{uuid.uuid4().hex[:8].upper()}",
                            round_index=round_index,
                            timestamp=_utc_now_iso(),
                            worker_id=self.worker_id,
                            worker_name=self.display_name,
                            actor_id=actor.actor_id,
                            actor_role=actor.role,
                            item_id=item_id,
                            item_title=item_title,
                            action=intent_action,
                            outcome="COMPLETED",
                            committed=True,
                            summary_zh=f"{self.display_name} 接单并安全预演通过，已自动执行「{act_label}」并办结（{item_title}）。",
                            run_id=str(act_run.get("run_id") or "") or None,
                        )
                    )
                elif res_outcome in ("ESCALATED_COMMITTED", "ESCALATION_REQUIRED"):
                    act_dec = resolved.get("action_decision") or {}
                    esc_run = act_dec.get("run") if isinstance(act_dec, Mapping) else None
                    spawned_id = _extract_created_object_id(esc_run, obj_type)
                    target_esc_role = (
                        (act_dec.get("escalation") or {}).get("payload", {}).get("assignee_role")
                        if isinstance(act_dec, Mapping)
                        else None
                    )
                    target_esc_label = (
                        str(role_labels.get(target_esc_role) or target_esc_role)
                        if target_esc_role
                        else "审批负责岗"
                    )
                    reports.append(
                        WorkerStepReport(
                            step_id=f"STP-{uuid.uuid4().hex[:8].upper()}",
                            round_index=round_index,
                            timestamp=_utc_now_iso(),
                            worker_id=self.worker_id,
                            worker_name=self.display_name,
                            actor_id=actor.actor_id,
                            actor_role=actor.role,
                            item_id=item_id,
                            item_title=item_title,
                            action=intent_action,
                            outcome="ESCALATED_TO_HUMAN",
                            committed=False,
                            spawned_item_id=spawned_id,
                            target_assignee_role=str(target_esc_role) if target_esc_role else None,
                            summary_zh=(
                                f"{self.display_name} 预演「{act_label}」触发自治限额保护，"
                                f"零直接写入并已转交「{target_esc_label}」待办收件箱人工审批"
                                + (f"（审批单 {spawned_id}）" if spawned_id else "")
                                + "。"
                            ),
                            run_id=str(act_dec.get("run_id") or "") or None,
                        )
                    )
                elif res_outcome == "SHADOW_RECORDED":
                    reports.append(
                        WorkerStepReport(
                            step_id=f"STP-{uuid.uuid4().hex[:8].upper()}",
                            round_index=round_index,
                            timestamp=_utc_now_iso(),
                            worker_id=self.worker_id,
                            worker_name=self.display_name,
                            actor_id=actor.actor_id,
                            actor_role=actor.role,
                            item_id=item_id,
                            item_title=item_title,
                            action=intent_action,
                            outcome="SHADOW_RECORDED",
                            committed=False,
                            summary_zh=f"{self.display_name} 处于实习观望模式，已记录「{act_label}」预演结果（零正式写入）。",
                        )
                    )
                else:
                    err_code = str(resolved.get("error_code") or res_outcome or "BLOCKED")
                    reports.append(
                        WorkerStepReport(
                            step_id=f"STP-{uuid.uuid4().hex[:8].upper()}",
                            round_index=round_index,
                            timestamp=_utc_now_iso(),
                            worker_id=self.worker_id,
                            worker_name=self.display_name,
                            actor_id=actor.actor_id,
                            actor_role=actor.role,
                            item_id=item_id,
                            item_title=item_title,
                            action=intent_action,
                            outcome=(
                                "EMERGENCY_HALTED"
                                if res_outcome == "EMERGENCY_HALTED"
                                else "BLOCKED"
                            ),
                            committed=False,
                            simulated_error_code=err_code,
                            summary_zh=f"{self.display_name} 执行「{act_label}」已拦停（{err_code}）。",
                        )
                    )
                continue

            # Preflight failed: inspect existing child prerequisites or delegate a prerequisite WorkItem
            children = _load_child_items(runtime, desc, item_id, actor)
            active_wait_statuses = set(desc.active_statuses) | {"ESCALATED"}
            pending_child = next(
                (ch for ch in children if ch.get("status") in active_wait_statuses),
                None,
            )
            if pending_child is not None:
                child_role = str(pending_child.get("assignee_role") or "")
                child_role_label = str(role_labels.get(child_role) or child_role)
                reports.append(
                    WorkerStepReport(
                        step_id=f"STP-{uuid.uuid4().hex[:8].upper()}",
                        round_index=round_index,
                        timestamp=_utc_now_iso(),
                        worker_id=self.worker_id,
                        worker_name=self.display_name,
                        actor_id=actor.actor_id,
                        actor_role=actor.role,
                        item_id=item_id,
                        item_title=item_title,
                        action=intent_action,
                        outcome="WAITING_SUBTASK",
                        committed=False,
                        spawned_item_id=str(pending_child["item_id"]),
                        target_assignee_role=child_role or None,
                        simulated_error_code=sim.error_code,
                        summary_zh=(
                            f"{self.display_name} 挂起等待「{child_role_label}」完成前置工单"
                            f" {pending_child['item_id']}（当前状态：{pending_child.get('status')}）。"
                        ),
                    )
                )
                continue

            llm_advice = ""
            plan = (
                self.remediation_planner(runtime, actor, item, sim)
                if self.remediation_planner is not None
                else None
            )
            if (
                plan is None
                and self.execution_engine == "llm_assisted"
                and self.llm_invoker is not None
            ):
                try:
                    compiled_prompt = compile_role_agent_prompt(
                        runtime.spec,
                        actor.role,
                        actor_id=actor.actor_id,
                        display_name=self.display_name,
                        clearance_tags=actor.clearance_tags,
                        autonomy_policy=autonomy_controller.policy,
                        display=display,
                        custom_instructions=self.custom_instructions,
                    )
                    llm_out = self.llm_invoker(compiled_prompt, item, sim)
                    if (
                        isinstance(llm_out, RemediationPlan)
                        and llm_out.assignee_role in runtime.spec.roles
                        and llm_out.action in runtime.spec.actions
                    ):
                        plan = llm_out
                    elif isinstance(llm_out, str) and llm_out.strip():
                        llm_advice = llm_out.strip()
                except Exception as exc:  # pragma: no cover - defensive LLM boundary
                    llm_advice = f"辅助决策建议暂不可用（{exc}）"

            if plan is not None and desc.create_op:
                if item.get("status") == "OPEN" and desc.claim_op:
                    RoleInbox.resolve_item(
                        runtime,
                        item_id,
                        decision="claim",
                        note=f"等待跨岗协同前置：{plan.action}",
                        actor=actor,
                        item_type=obj_type,
                    )

                create_def = runtime.spec.get_action(desc.create_op)
                create_fields = set(create_def.params.model_fields.keys())
                sub_params: dict[str, Any] = {
                    "assignee_role": plan.assignee_role,
                    "requested_action": plan.action,
                    "requested_params_json": json.dumps(plan.params, ensure_ascii=False),
                }
                if "card_kind" in create_fields:
                    sub_params["card_kind"] = "EXECUTION"
                if "target_object_type" in create_fields and plan.target_object_type:
                    sub_params["target_object_type"] = plan.target_object_type
                if "target_object_id" in create_fields and plan.target_object_id:
                    sub_params["target_object_id"] = plan.target_object_id
                if "parent_order_id" in create_fields:
                    sub_params["parent_order_id"] = item_id
                if "title" in create_fields and plan.title:
                    sub_params["title"] = plan.title
                for ek, ev in plan.extra_order_fields.items():
                    if ek in create_fields:
                        sub_params[ek] = ev

                sub_run_id = f"WKR-SUB-{uuid.uuid4().hex[:10]}"
                sub_run = runtime.submit_action(sub_run_id, desc.create_op, sub_params, actor)
                spawned_id = _extract_created_object_id(sub_run, obj_type)
                target_label = str(role_labels.get(plan.assignee_role) or plan.assignee_role)
                reports.append(
                    WorkerStepReport(
                        step_id=f"STP-{uuid.uuid4().hex[:8].upper()}",
                        round_index=round_index,
                        timestamp=_utc_now_iso(),
                        worker_id=self.worker_id,
                        worker_name=self.display_name,
                        actor_id=actor.actor_id,
                        actor_role=actor.role,
                        item_id=item_id,
                        item_title=item_title,
                        action=intent_action,
                        outcome="DELEGATED_SUBTASK",
                        committed=True,
                        spawned_item_id=spawned_id,
                        target_assignee_role=plan.assignee_role,
                        simulated_error_code=sim.error_code,
                        summary_zh=(
                            plan.summary_zh
                            or (
                                f"{self.display_name} 预演「{act_label}」受阻（{sim.error_code}），"
                                f"已自动向「{target_label}」收件箱派发前置协同工单"
                                + (f" {spawned_id}" if spawned_id else "")
                                + "。"
                            )
                        ),
                        run_id=str(sub_run.get("run_id") or sub_run_id),
                    )
                )
                continue

            reports.append(
                WorkerStepReport(
                    step_id=f"STP-{uuid.uuid4().hex[:8].upper()}",
                    round_index=round_index,
                    timestamp=_utc_now_iso(),
                    worker_id=self.worker_id,
                    worker_name=self.display_name,
                    actor_id=actor.actor_id,
                    actor_role=actor.role,
                    item_id=item_id,
                    item_title=item_title,
                    action=intent_action,
                    outcome="BLOCKED",
                    committed=False,
                    simulated_error_code=sim.error_code,
                    summary_zh=(
                        f"{self.display_name} 预演「{act_label}」受规则护栏拦截（{sim.error_code}），已保持零写入。"
                        + (f" 辅助建议：{llm_advice}" if llm_advice else "")
                    ),
                )
            )

        return reports


def _collect_worker_work_items(
    runtime: OntologyRuntime,
    actor: Actor,
    *,
    display: Mapping[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], int, int]:
    """Collect active + recent completed WorkItems relevant to ``actor`` under RLS."""
    visible = RoleInbox.poll_inbox(
        runtime,
        actor,
        include_completed=True,
        assigned_only=False,
    )
    role_labels = (display or {}).get("roles") or {}
    act_labels = (display or {}).get("actions") or {}
    status_labels = {
        **_DEFAULT_STATUS_LABELS,
        **((display or {}).get("statuses") or {}),
    }

    active_rows: list[dict[str, Any]] = []
    done_rows: list[dict[str, Any]] = []
    completed_count = 0

    for it in visible:
        assignee_role = str(it.get("assignee_role") or "").strip()
        requester_id = str(it.get("requester_actor_id") or "").strip()
        claimed_by = str(it.get("claimed_by_actor_id") or "").strip()
        resolved_by = str(it.get("resolved_by_actor_id") or "").strip()
        is_active = bool(it.get("is_active"))

        relation: str | None = None
        if is_active:
            if claimed_by == actor.actor_id:
                relation = "claimed"
            elif assignee_role == actor.role and not claimed_by:
                relation = "assigned"
            elif requester_id == actor.actor_id:
                relation = "delegated_by_me"
            elif resolved_by == actor.actor_id:
                relation = "completed_by_me"
        else:
            if resolved_by == actor.actor_id:
                relation = "completed_by_me"
            elif claimed_by == actor.actor_id:
                relation = "claimed"
            elif requester_id == actor.actor_id:
                relation = "delegated_by_me"
            elif assignee_role == actor.role and not claimed_by and not resolved_by:
                relation = "assigned"

        if relation is None:
            continue

        status_val = str(it.get("status") or "").strip()
        intent_act = str(it.get("intent_action") or "").strip()
        wi_loaded = runtime.load_object(str(it["object_type"]), str(it["item_id"]))
        entry = {
            "item_id": str(it["item_id"]),
            "object_type": str(it["object_type"]),
            "title": str(it.get("title") or it["item_id"]),
            "card_kind": str(it.get("card_kind") or "EXECUTION"),
            "status": status_val,
            "status_label": str(status_labels.get(status_val) or status_val),
            "assignee_role": assignee_role,
            "assignee_role_label": str(role_labels.get(assignee_role) or assignee_role),
            "requester_actor_id": requester_id,
            "claimed_by_actor_id": claimed_by,
            "resolved_by_actor_id": resolved_by,
            "parent_order_id": str(it.get("parent_order_id") or ""),
            "target_object_type": str(it.get("target_object_type") or ""),
            "target_object_id": str(it.get("target_object_id") or ""),
            "intent_action": intent_act,
            "intent_action_label": str(act_labels.get(intent_act) or intent_act) if intent_act else "",
            "resolution_note": str(it.get("resolution_note") or ""),
            "relation": relation,
            "is_active": is_active,
            "security_tags": list(wi_loaded.security_tags) if wi_loaded is not None else [],
        }
        if is_active:
            active_rows.append(entry)
        else:
            if status_val == "COMPLETED":
                completed_count += 1
            done_rows.append(entry)

    active_rows.sort(key=lambda r: (r["status"], r["item_id"]))
    done_rows.sort(key=lambda r: r["item_id"], reverse=True)
    return ([*active_rows, *done_rows[:20]], len(active_rows), completed_count)


def _serialize_worker(
    worker: RoleAgentWorker,
    runtime: OntologyRuntime,
    autonomy_controller: AutonomyRampController,
    *,
    display: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    policy = autonomy_controller.policy
    halted_roles = set(policy.halted_roles)
    role_labels = (display or {}).get("roles") or {}
    actor = worker.resolve_actor()
    rule = policy.resolve("*", actor.role)
    pending = RoleInbox.poll_inbox(
        runtime,
        actor,
        include_completed=False,
        assigned_only=True,
    )
    exec_pending = [
        it
        for it in pending
        if it.get("card_kind") != "APPROVAL"
        and (
            not str(it.get("claimed_by_actor_id") or "").strip()
            or str(it.get("claimed_by_actor_id") or "").strip() == actor.actor_id
        )
    ]
    work_items, active_item_count, completed_item_count = _collect_worker_work_items(
        runtime,
        actor,
        display=display,
    )
    halted = bool(policy.emergency_halt or actor.role in halted_roles)
    status = "PAUSED" if not worker.enabled else ("HALTED" if halted else "ONLINE")
    return {
        "worker_id": worker.worker_id,
        "display_name": worker.display_name,
        "description": worker.description,
        "actor_id": actor.actor_id,
        "actor_kind": actor.actor_kind,
        "role": actor.role,
        "role_label": str(role_labels.get(actor.role) or actor.role),
        "clearance_tags": sorted(actor.clearance_tags),
        "pending_count": len(exec_pending),
        "total_inbox_count": len(pending),
        "active_item_count": active_item_count,
        "completed_item_count": completed_item_count,
        "work_items": work_items,
        "autonomy_mode": rule.mode,
        "max_value": rule.max_value,
        "halted": halted,
        "emergency_halt": bool(policy.emergency_halt),
        "enabled": bool(worker.enabled),
        "status": status,
        "custom_instructions": worker.custom_instructions,
        "execution_engine": worker.execution_engine,
        "provisioned_by": worker.provisioned_by,
        "created_at": worker.created_at,
    }


class RoleAgentRegistry:
    """Thread-safe registry coordinating autonomous ``RoleAgentWorker`` ticks & autopilot."""

    def __init__(self, workers: Sequence[RoleAgentWorker] = ()) -> None:
        self._lock = threading.RLock()
        self._workers: list[RoleAgentWorker] = list(workers)
        self._recent_runs: list[WorkerStepReport] = []
        self._autopilot_thread: threading.Thread | None = None
        self._autopilot_stop = threading.Event()
        self._autopilot_wake = threading.Event()
        self._autopilot_poll_interval: float = 1.0
        self._autopilot_last_tick_at: str | None = None
        self._autopilot_total_rounds: int = 0
        self._autopilot_last_error: str | None = None
        self._last_auto_signature: Any = None

    def list_workers(self) -> list[RoleAgentWorker]:
        with self._lock:
            return list(self._workers)

    def _find_worker_unlocked(self, worker_id: str) -> RoleAgentWorker:
        clean_id = str(worker_id or "").strip()
        for w in self._workers:
            if w.worker_id == clean_id:
                return w
        raise _worker_not_found(clean_id or worker_id)

    def register(self, worker: RoleAgentWorker) -> None:
        with self._lock:
            self._workers = [w for w in self._workers if w.worker_id != worker.worker_id]
            self._workers.append(worker)

    def provision_worker(
        self,
        spec: OntologySpec,
        autonomy_controller: AutonomyRampController,
        *,
        role: str,
        actor_id: str,
        display_name: str = "",
        clearance_tags: Iterable[str] | None = None,
        initial_mode: AutonomyMode = "SHADOW",
        max_value: float | None = None,
        custom_instructions: str = "",
        enabled: bool = True,
        execution_engine: Literal["deterministic", "llm_assisted"] = "deterministic",
        provisioned_by: str = "fde_console",
        description: str = "",
        remediation_planner: Callable[
            [OntologyRuntime, Actor, Mapping[str, Any], SimulationResult],
            RemediationPlan | None,
        ]
        | None = None,
        llm_invoker: Callable[
            [str, Mapping[str, Any], SimulationResult],
            RemediationPlan | str | None,
        ]
        | None = None,
        worker_id: str | None = None,
        runtime: OntologyRuntime | None = None,
        display: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Validate, bind an ``Actor`` identity, compile its prompt, and mount a RoleAgentWorker."""
        clean_role = str(role or "").strip()
        if not clean_role or clean_role == "system" or clean_role not in spec.roles:
            raise InvariantError(
                f"undeclared or reserved role {role!r}",
                code="INVALID_ROLE",
            )
        clean_actor_id = str(actor_id or "").strip()
        if not clean_actor_id or not _VALID_ACTOR_ID_RE.match(clean_actor_id):
            raise InvariantError(
                f"invalid actor_id {actor_id!r}",
                code="INVALID_ACTOR_ID",
            )
        wid = str(worker_id or f"worker-{clean_actor_id}").strip()
        if not wid or not _VALID_ACTOR_ID_RE.match(wid):
            raise InvariantError(
                f"invalid worker_id {wid!r}",
                code="INVALID_WORKER_ID",
            )

        tags_set = (
            {"*"}
            if clearance_tags is None
            else {str(t).strip() for t in clearance_tags if str(t).strip()}
        )

        merged_display = dict(spec.display or {})
        if display:
            for sec, mapping in display.items():
                if isinstance(mapping, Mapping):
                    sec_dict = dict(merged_display.get(sec) or {})
                    sec_dict.update(mapping)
                    merged_display[sec] = sec_dict
        role_labels = merged_display.get("roles") or {}
        role_label = str(role_labels.get(clean_role) or clean_role)
        clean_name = str(display_name or "").strip() or f"{role_label}数字员工"
        desc_text = str(description or "").strip() or (
            spec.roles[clean_role].description or f"负责「{role_label}」岗位收件箱自主巡检与规则预演执行"
        )

        with self._lock:
            for existing in self._workers:
                if existing.worker_id == wid:
                    raise InvariantError(
                        f"worker_id {wid!r} is already registered",
                        code="DUPLICATE_OBJECT",
                    )
                if existing.resolve_actor().actor_id == clean_actor_id:
                    raise InvariantError(
                        f"actor_id {clean_actor_id!r} is already bound to another worker",
                        code="DUPLICATE_OBJECT",
                    )

            autonomy_controller.upsert_role_rule(
                clean_role,
                initial_mode,
                max_value=max_value if initial_mode == "AUTO_UNDER_CEILING" else None,
            )

            actor = Actor(
                actor_id=clean_actor_id,
                role=clean_role,
                clearance_tags=tags_set,
                display_name=clean_name,
                actor_kind="agent",
            )
            worker = RoleAgentWorker(
                worker_id=wid,
                display_name=clean_name,
                actor=actor,
                description=desc_text,
                remediation_planner=remediation_planner,
                enabled=bool(enabled),
                custom_instructions=custom_instructions,
                execution_engine=execution_engine,
                provisioned_by=provisioned_by,
                llm_invoker=llm_invoker,
            )
            self._workers.append(worker)

            system_prompt = compile_role_agent_prompt(
                spec,
                clean_role,
                actor_id=clean_actor_id,
                display_name=clean_name,
                clearance_tags=tags_set,
                autonomy_policy=autonomy_controller.policy,
                display=merged_display,
                custom_instructions=custom_instructions,
            )

            if runtime is not None:
                worker_out = _serialize_worker(
                    worker,
                    runtime,
                    autonomy_controller,
                    display=merged_display,
                )
            else:
                rule = autonomy_controller.policy.resolve("*", clean_role)
                halted = bool(
                    autonomy_controller.policy.emergency_halt
                    or clean_role in (autonomy_controller.policy.halted_roles or ())
                )
                worker_out = {
                    "worker_id": worker.worker_id,
                    "display_name": worker.display_name,
                    "description": worker.description,
                    "actor_id": clean_actor_id,
                    "role": clean_role,
                    "role_label": role_label,
                    "clearance_tags": sorted(tags_set),
                    "pending_count": 0,
                    "total_inbox_count": 0,
                    "autonomy_mode": rule.mode,
                    "max_value": rule.max_value,
                    "halted": halted,
                    "emergency_halt": bool(autonomy_controller.policy.emergency_halt),
                    "enabled": bool(worker.enabled),
                    "status": "PAUSED" if not worker.enabled else ("HALTED" if halted else "ONLINE"),
                    "custom_instructions": worker.custom_instructions,
                    "execution_engine": worker.execution_engine,
                    "provisioned_by": worker.provisioned_by,
                    "created_at": worker.created_at,
                }

            return {
                **worker_out,
                "system_prompt": system_prompt,
            }

    def set_worker_enabled(self, worker_id: str, enabled: bool) -> RoleAgentWorker:
        with self._lock:
            worker = self._find_worker_unlocked(worker_id)
            worker.enabled = bool(enabled)
            return worker

    def remove_worker(self, worker_id: str) -> RoleAgentWorker:
        with self._lock:
            worker = self._find_worker_unlocked(worker_id)
            self._workers = [w for w in self._workers if w.worker_id != worker.worker_id]
            return worker

    def get_worker_prompt(
        self,
        worker_id: str,
        spec: OntologySpec,
        autonomy_controller: AutonomyRampController,
        *,
        display: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            worker = self._find_worker_unlocked(worker_id)
            actor = worker.resolve_actor()
            prompt = compile_role_agent_prompt(
                spec,
                actor.role,
                actor_id=actor.actor_id,
                display_name=worker.display_name,
                clearance_tags=actor.clearance_tags,
                autonomy_policy=autonomy_controller.policy,
                display=display,
                custom_instructions=worker.custom_instructions,
            )
            rule = autonomy_controller.policy.resolve("*", actor.role)
            return {
                "ok": True,
                "worker_id": worker.worker_id,
                "display_name": worker.display_name,
                "actor_id": actor.actor_id,
                "role": actor.role,
                "enabled": bool(worker.enabled),
                "autonomy_mode": rule.mode,
                "max_value": rule.max_value,
                "clearance_tags": sorted(actor.clearance_tags),
                "custom_instructions": worker.custom_instructions,
                "execution_engine": worker.execution_engine,
                "system_prompt": prompt,
            }

    def snapshot(
        self,
        runtime: OntologyRuntime,
        autonomy_controller: AutonomyRampController,
        *,
        display: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            policy = autonomy_controller.policy
            role_labels = (display or {}).get("roles") or {}
            act_labels = (display or {}).get("actions") or {}
            work_item_types = [cls.__name__ for cls in discover_work_item_types(runtime.spec)]

            workers_out = [
                _serialize_worker(
                    w,
                    runtime,
                    autonomy_controller,
                    display=display,
                )
                for w in self._workers
            ]

            runs_out = [
                {
                    **r.model_dump(mode="json"),
                    "action_label": str(act_labels.get(r.action) or r.action) if r.action else "",
                    "role_label": str(role_labels.get(r.actor_role) or r.actor_role),
                    "target_assignee_label": (
                        str(role_labels.get(r.target_assignee_role) or r.target_assignee_role)
                        if r.target_assignee_role
                        else ""
                    ),
                }
                for r in reversed(self._recent_runs[-30:])
            ]

            return {
                "ok": True,
                "enabled": len(self._workers) > 0,
                "active_worker_count": sum(1 for w in self._workers if w.enabled),
                "work_item_types": work_item_types,
                "emergency_halt": bool(policy.emergency_halt),
                "halt_reason": str(policy.halt_reason or ""),
                "autopilot": self.autopilot_status(),
                "workers": workers_out,
                "recent_runs": runs_out,
            }

    def _compute_auto_signature_unlocked(
        self,
        runtime: OntologyRuntime,
        autonomy_controller: AutonomyRampController,
    ) -> tuple[Any, ...]:
        rt_fp = json.dumps(runtime.state_fingerprint(), sort_keys=True, default=str)
        policy = autonomy_controller.policy
        rules_sig = tuple(
            (r.action, r.actor_role, r.roles, r.mode, r.ceiling_field, r.max_value)
            for r in policy.rules
        )
        policy_sig = (
            policy.default_mode,
            bool(policy.emergency_halt),
            tuple(policy.halted_roles),
            str(policy.halt_reason or ""),
            rules_sig,
        )
        workers_sig = tuple(
            (
                w.worker_id,
                bool(w.enabled),
                w.resolve_actor().actor_id,
                w.resolve_actor().role,
            )
            for w in self._workers
        )
        return (rt_fp, policy_sig, workers_sig)

    def autopilot_status(self) -> dict[str, Any]:
        with self._lock:
            running = bool(
                self._autopilot_thread is not None and self._autopilot_thread.is_alive()
            )
            return {
                "running": running,
                "poll_interval_seconds": float(self._autopilot_poll_interval),
                "last_tick_at": self._autopilot_last_tick_at,
                "total_auto_rounds": int(self._autopilot_total_rounds),
                "last_error": self._autopilot_last_error,
            }

    def notify_work_changed(self) -> None:
        self._autopilot_wake.set()

    def start_autopilot(
        self,
        runtime_getter: Callable[[], OntologyRuntime],
        autonomy_getter: Callable[[], AutonomyRampController],
        *,
        lock: threading.RLock | threading.Lock | None = None,
        display_getter: Callable[[], Mapping[str, Any]] | None = None,
        poll_interval_seconds: float = 1.0,
        max_rounds_per_wake: int = 4,
    ) -> None:
        interval = max(0.05, float(poll_interval_seconds))
        rounds_cap = max(1, min(int(max_rounds_per_wake), 10))
        with self._lock:
            if self._autopilot_thread is not None and self._autopilot_thread.is_alive():
                self._autopilot_poll_interval = interval
                self._autopilot_wake.set()
                return
            self._autopilot_stop.clear()
            self._autopilot_wake.clear()
            self._autopilot_poll_interval = interval
            self._autopilot_last_error = None
            self._last_auto_signature = None

            def _loop() -> None:
                while not self._autopilot_stop.is_set():
                    try:
                        guard = lock if lock is not None else nullcontext()
                        with guard:
                            rt = runtime_getter()
                            ctrl = autonomy_getter()
                            disp = display_getter() if display_getter is not None else None
                            with self._lock:
                                cur_sig = self._compute_auto_signature_unlocked(rt, ctrl)
                                has_active = any(w.enabled for w in self._workers)
                                if cur_sig != self._last_auto_signature and has_active:
                                    res = self.tick(
                                        rt,
                                        ctrl,
                                        max_rounds=rounds_cap,
                                        display=disp,
                                        record_idle=False,
                                    )
                                    self._autopilot_last_tick_at = _utc_now_iso()
                                    self._autopilot_total_rounds += int(
                                        res.get("rounds_executed") or 0
                                    )
                                    post_sig = self._compute_auto_signature_unlocked(rt, ctrl)
                                    self._last_auto_signature = post_sig
                                else:
                                    self._last_auto_signature = cur_sig
                                self._autopilot_last_error = None
                    except Exception as exc:  # pragma: no cover - defensive daemon boundary
                        with self._lock:
                            self._autopilot_last_error = str(exc)

                    self._autopilot_wake.wait(timeout=self._autopilot_poll_interval)
                    self._autopilot_wake.clear()

            t = threading.Thread(
                target=_loop,
                name="open-ontology-role-agent-autopilot",
                daemon=True,
            )
            self._autopilot_thread = t
            self._autopilot_wake.set()
            t.start()

    def stop_autopilot(self, timeout: float = 2.0) -> None:
        with self._lock:
            self._autopilot_stop.set()
            self._autopilot_wake.set()
            thread = self._autopilot_thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=max(0.1, float(timeout)))
        with self._lock:
            if self._autopilot_thread is thread and (thread is None or not thread.is_alive()):
                self._autopilot_thread = None

    def tick(
        self,
        runtime: OntologyRuntime,
        autonomy_controller: AutonomyRampController,
        *,
        max_rounds: int = 3,
        worker_id: str | None = None,
        display: Mapping[str, Any] | None = None,
        record_idle: bool = True,
    ) -> dict[str, Any]:
        """Run up to ``max_rounds`` deterministic poll-simulate-execute/relay rounds."""
        with self._lock:
            targets = [
                w
                for w in self._workers
                if not worker_id or w.worker_id == worker_id
            ]
            if worker_id and not targets:
                raise _worker_not_found(worker_id)

            active_targets = [w for w in targets if w.enabled]
            if not active_targets:
                snap = self.snapshot(runtime, autonomy_controller, display=display)
                return {
                    **snap,
                    "rounds_executed": 0,
                    "steps": [],
                }

            steps: list[WorkerStepReport] = []
            rounds_executed = 0
            eff_rounds = 1 if autonomy_controller.policy.emergency_halt else max(1, min(int(max_rounds), 10))

            for round_idx in range(1, eff_rounds + 1):
                rounds_executed = round_idx
                # Snapshot active IDs at round start so delegations settle cleanly in the next round
                round_start_ids: dict[str, set[str]] = {}
                for w in active_targets:
                    actor = w.resolve_actor()
                    pending = RoleInbox.poll_inbox(
                        runtime,
                        actor,
                        include_completed=False,
                        assigned_only=True,
                    )
                    round_start_ids[w.worker_id] = {
                        str(it["item_id"])
                        for it in pending
                        if it.get("card_kind") != "APPROVAL"
                        and (
                            not str(it.get("claimed_by_actor_id") or "").strip()
                            or str(it.get("claimed_by_actor_id") or "").strip() == actor.actor_id
                        )
                    }

                round_steps: list[WorkerStepReport] = []
                for w in active_targets:
                    w_steps = w.process_items(
                        runtime,
                        autonomy_controller,
                        allowed_item_ids=round_start_ids.get(w.worker_id),
                        round_index=round_idx,
                        display=display,
                    )
                    round_steps.extend(w_steps)

                steps.extend(round_steps)
                if autonomy_controller.policy.emergency_halt:
                    break
                progressed = any(
                    st.outcome in ("COMPLETED", "DELEGATED_SUBTASK", "ESCALATED_TO_HUMAN")
                    for st in round_steps
                )
                if not progressed:
                    break

            if not steps and active_targets and record_idle:
                for w in active_targets:
                    actor = w.resolve_actor()
                    steps.append(
                        WorkerStepReport(
                            step_id=f"STP-{uuid.uuid4().hex[:8].upper()}",
                            round_index=rounds_executed or 1,
                            timestamp=_utc_now_iso(),
                            worker_id=w.worker_id,
                            worker_name=w.display_name,
                            actor_id=actor.actor_id,
                            actor_role=actor.role,
                            outcome="IDLE",
                            committed=False,
                            summary_zh=f"{w.display_name} 收件箱暂无待办理工单，保持在岗值守。",
                        )
                    )

            steps_to_record: list[WorkerStepReport] = []
            for st in steps:
                if not record_idle and st.outcome in (
                    "IDLE",
                    "WAITING_SUBTASK",
                    "SHADOW_RECORDED",
                    "EMERGENCY_HALTED",
                    "BLOCKED",
                ):
                    if st.outcome == "IDLE":
                        continue
                    prev_same = next(
                        (
                            prev
                            for prev in reversed(self._recent_runs)
                            if prev.worker_id == st.worker_id and prev.item_id == st.item_id
                        ),
                        None,
                    )
                    if prev_same is not None and (
                        prev_same.outcome,
                        prev_same.spawned_item_id,
                        prev_same.simulated_error_code,
                    ) == (
                        st.outcome,
                        st.spawned_item_id,
                        st.simulated_error_code,
                    ):
                        continue
                steps_to_record.append(st)

            self._recent_runs.extend(steps_to_record)
            if len(self._recent_runs) > 100:
                self._recent_runs = self._recent_runs[-100:]

            act_labels = (display or {}).get("actions") or {}
            role_labels = (display or {}).get("roles") or {}
            steps_out = [
                {
                    **r.model_dump(mode="json"),
                    "action_label": str(act_labels.get(r.action) or r.action) if r.action else "",
                    "role_label": str(role_labels.get(r.actor_role) or r.actor_role),
                    "target_assignee_label": (
                        str(role_labels.get(r.target_assignee_role) or r.target_assignee_role)
                        if r.target_assignee_role
                        else ""
                    ),
                }
                for r in steps
            ]

            snap = self.snapshot(runtime, autonomy_controller, display=display)
            return {
                **snap,
                "rounds_executed": rounds_executed,
                "steps": steps_out,
            }


__all__ = [
    "RemediationPlan",
    "RoleAgentRegistry",
    "RoleAgentWorker",
    "StepOutcome",
    "WorkerStepReport",
    "compile_role_agent_prompt",
]
