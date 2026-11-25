"""Pure M2 autonomous RoleAgentWorker and RoleAgentRegistry over ``RoleInbox``.

A Role Agent binds a declarative岗位/role ``Actor`` identity to a stateless
``RoleInbox`` polling loop, counterfactual preflight (``simulate_action``),
optional remediation planning (delegating prerequisite ``WorkItem`` subtasks to
peer roles), and governed execution through ``AutonomyRampController`` (strictly
respecting autonomy ceilings, escalations, and global/role emergency halts).
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import threading
from typing import Any, Callable, Literal, Mapping, Sequence
import uuid

from pydantic import BaseModel, ConfigDict, Field

from .autonomy import AutonomyRampController
from .inbox import RoleInbox, WorkItemDescriptor, discover_work_item_types, infer_work_item_descriptor
from .runtime import OntologyRuntime, SimulationResult
from .spec import Actor, ObjectNotFoundError, OpenOntologyError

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
    ) -> None:
        self.worker_id = str(worker_id)
        self.display_name = str(display_name)
        self._actor_or_factory = actor
        self.description = str(description or "")
        self.remediation_planner = remediation_planner

    def resolve_actor(self) -> Actor:
        if callable(self._actor_or_factory):
            return self._actor_or_factory()
        return self._actor_or_factory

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
        eligible = [
            it
            for it in pending_items
            if it.get("card_kind") != "APPROVAL"
            and (allowed_item_ids is None or it["item_id"] in allowed_item_ids)
        ]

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

            plan = (
                self.remediation_planner(runtime, actor, item, sim)
                if self.remediation_planner is not None
                else None
            )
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
                    summary_zh=f"{self.display_name} 预演「{act_label}」受规则护栏拦截（{sim.error_code}），已保持零写入。",
                )
            )

        return reports


class RoleAgentRegistry:
    """Thread-safe registry coordinating autonomous ``RoleAgentWorker`` ticks."""

    def __init__(self, workers: Sequence[RoleAgentWorker] = ()) -> None:
        self._lock = threading.RLock()
        self._workers: list[RoleAgentWorker] = list(workers)
        self._recent_runs: list[WorkerStepReport] = []

    def list_workers(self) -> list[RoleAgentWorker]:
        with self._lock:
            return list(self._workers)

    def register(self, worker: RoleAgentWorker) -> None:
        with self._lock:
            self._workers = [w for w in self._workers if w.worker_id != worker.worker_id]
            self._workers.append(worker)

    def snapshot(
        self,
        runtime: OntologyRuntime,
        autonomy_controller: AutonomyRampController,
        *,
        display: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            policy = autonomy_controller.policy
            halted_roles = set(policy.halted_roles)
            role_labels = (display or {}).get("roles") or {}
            act_labels = (display or {}).get("actions") or {}
            work_item_types = [cls.__name__ for cls in discover_work_item_types(runtime.spec)]

            workers_out: list[dict[str, Any]] = []
            for w in self._workers:
                actor = w.resolve_actor()
                rule = policy.resolve("*", actor.role)
                pending = RoleInbox.poll_inbox(
                    runtime,
                    actor,
                    include_completed=False,
                    assigned_only=True,
                )
                exec_pending = [it for it in pending if it.get("card_kind") != "APPROVAL"]
                workers_out.append(
                    {
                        "worker_id": w.worker_id,
                        "display_name": w.display_name,
                        "description": w.description,
                        "actor_id": actor.actor_id,
                        "role": actor.role,
                        "role_label": str(role_labels.get(actor.role) or actor.role),
                        "clearance_tags": sorted(actor.clearance_tags),
                        "pending_count": len(exec_pending),
                        "total_inbox_count": len(pending),
                        "autonomy_mode": rule.mode,
                        "max_value": rule.max_value,
                        "halted": bool(policy.emergency_halt or actor.role in halted_roles),
                        "emergency_halt": bool(policy.emergency_halt),
                    }
                )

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
                "work_item_types": work_item_types,
                "emergency_halt": bool(policy.emergency_halt),
                "halt_reason": str(policy.halt_reason or ""),
                "workers": workers_out,
                "recent_runs": runs_out,
            }

    def tick(
        self,
        runtime: OntologyRuntime,
        autonomy_controller: AutonomyRampController,
        *,
        max_rounds: int = 3,
        worker_id: str | None = None,
        display: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run up to ``max_rounds`` deterministic poll-simulate-execute/relay rounds."""
        with self._lock:
            targets = [
                w
                for w in self._workers
                if not worker_id or w.worker_id == worker_id
            ]
            if worker_id and not targets:
                exc = ObjectNotFoundError(f"unknown worker_id {worker_id!r}")
                exc.code = "OBJECT_NOT_FOUND"  # type: ignore[attr-defined]
                raise exc

            steps: list[WorkerStepReport] = []
            rounds_executed = 0
            eff_rounds = 1 if autonomy_controller.policy.emergency_halt else max(1, min(int(max_rounds), 10))

            for round_idx in range(1, eff_rounds + 1):
                rounds_executed = round_idx
                # Snapshot active IDs at round start so delegations settle cleanly in the next round
                round_start_ids: dict[str, set[str]] = {}
                for w in targets:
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
                    }

                round_steps: list[WorkerStepReport] = []
                for w in targets:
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

            if not steps and targets:
                for w in targets:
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

            self._recent_runs.extend(steps)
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
]
