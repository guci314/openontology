"""Pure M2 WorkItem interface contract and stateless RoleInbox execution protocol.

Treats asynchronous delegation, execution queues, and human signoffs as first-class
M1 ``ObjectType`` records stored inside ``ontology_objects`` while giving consoles,
MCP clients, and role agents a single domain-agnostic contract:

* ``WORK_ITEM_INTERFACE`` / ``register_work_item_interface`` / ``discover_work_item_types``
* ``WorkItemDescriptor`` / ``infer_work_item_descriptor``
* ``RoleInbox`` (``poll_inbox``, ``resolve_item``) enforcing RLS, RBAC, SoD,
  counterfactual simulation, autonomy policy limits, and circuit-breaker halts.
"""

from __future__ import annotations

import json
from typing import Any, Iterable, Mapping, Sequence
import uuid

from pydantic import BaseModel, ConfigDict

from .autonomy import AutonomyRampController
from .runtime import OntologyRuntime
from .spec import (
    Actor,
    InterfaceType,
    InvariantError,
    ObjectNotFoundError,
    ObjectType,
    OntologySpec,
    PermissionDeniedError,
)

WORK_ITEM_INTERFACE_NAME = "WorkItem"

WORK_ITEM_REQUIRED_FIELDS: tuple[str, ...] = (
    "status",
    "assignee_role",
    "requester_actor_id",
    "requested_action",
    "requested_params_json",
)

WORK_ITEM_OPTIONAL_FIELDS: tuple[str, ...] = (
    "target_object_type",
    "target_object_id",
    "card_kind",
    "claimed_by_actor_id",
    "resolved_by_actor_id",
    "resolution_note",
    "settled_run_id",
    "title",
    "external_ref",
    "parent_order_id",
)

WORK_ITEM_INTERFACE = InterfaceType(
    name=WORK_ITEM_INTERFACE_NAME,
    required_fields=WORK_ITEM_REQUIRED_FIELDS,
    description=(
        "Standard M2 asynchronous role-delegation, execution queue, and "
        "separation-of-duties signoff contract."
    ),
)

_DEFAULT_ACTIVE_STATUSES: tuple[str, ...] = (
    "OPEN",
    "CLAIMED",
    "IN_PROGRESS",
    "SLA_BREACHED",
)


def register_work_item_interface(
    spec: OntologySpec,
    *,
    bind_object_types: Sequence[str] = (),
) -> InterfaceType:
    """Register the standard ``WorkItem`` interface and optionally bind object types."""
    iface = spec.add_interface(WORK_ITEM_INTERFACE)
    for ot_name in bind_object_types:
        if ot_name not in spec.object_types:
            continue
        cls = spec.object_types[ot_name]
        existing = tuple(getattr(cls, "__interfaces__", ()) or ())
        if WORK_ITEM_INTERFACE_NAME not in existing:
            cls.__interfaces__ = (*existing, WORK_ITEM_INTERFACE_NAME)
        spec._validate_interfaces(cls)
    return iface


def discover_work_item_types(spec: OntologySpec) -> list[type[ObjectType]]:
    """Discover M1 ``ObjectType`` classes implementing the M2 ``WorkItem`` contract.

    Prioritizes classes explicitly declaring ``__interfaces__ = ("WorkItem", ...)``
    and falls back to structural matching on ``WORK_ITEM_REQUIRED_FIELDS`` so existing
    models remain compatible without requiring schema rewrites.
    """
    explicit: list[type[ObjectType]] = []
    seen_names: set[str] = set()
    for ot_name, cls in spec.object_types.items():
        if WORK_ITEM_INTERFACE_NAME in (getattr(cls, "__interfaces__", ()) or ()):
            explicit.append(cls)
            seen_names.add(ot_name)

    required_set = set(WORK_ITEM_REQUIRED_FIELDS)
    structural: list[type[ObjectType]] = []
    for ot_name, cls in spec.object_types.items():
        if ot_name in seen_names:
            continue
        fnames = set(cls.model_fields.keys())
        if required_set <= fnames and (
            "target_object_type" in fnames or "target_object_id" in fnames
        ):
            structural.append(cls)

    return [*explicit, *structural]


class WorkItemDescriptor(BaseModel):
    """Pure M2 structural descriptor mapping an M1 ``WorkItem`` schema to operations."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    object_type: str
    id_field: str
    kind_field: str = "card_kind"
    status_field: str = "status"
    active_statuses: tuple[str, ...] = _DEFAULT_ACTIVE_STATUSES
    target_type_field: str = "target_object_type"
    target_id_field: str = "target_object_id"
    intent_action_field: str = "requested_action"
    intent_params_field: str = "requested_params_json"
    requester_field: str = "requester_actor_id"
    assignee_role_field: str = "assignee_role"
    claimed_by_field: str = "claimed_by_actor_id"
    resolved_by_field: str = "resolved_by_actor_id"
    resolution_note_field: str = "resolution_note"
    settled_run_field: str = "settled_run_id"
    parent_id_field: str = "parent_order_id"
    create_op: str = ""
    claim_op: str | None = None
    accept_op: str = ""
    decline_op: str = ""
    escalate_op: str | None = None
    id_param: str
    note_param: str = "resolution_note"
    settled_run_param: str = "settled_run_id"


def _pick_first_present(field_names: set[str], candidates: Sequence[str], default: str) -> str:
    for cand in candidates:
        if cand in field_names:
            return cand
    return default


def infer_work_item_descriptor(
    spec: OntologySpec,
    *,
    object_type: str | None = None,
) -> WorkItemDescriptor | None:
    """Infer a :class:`WorkItemDescriptor` structurally from registered types & actions."""
    candidates = discover_work_item_types(spec)
    if object_type:
        candidates = [cls for cls in candidates if cls.__name__ == object_type]
    if not candidates:
        return None

    for cls in candidates:
        ot_name = cls.__name__
        fnames = set(cls.model_fields.keys())
        pk_name = cls.primary_key_name()

        raw_trans = getattr(cls, "__transitions__", None) or {}
        if raw_trans:
            inferred_active = tuple(
                str(st)
                for st, nxts in raw_trans.items()
                if nxts and str(st) != "ESCALATED"
            )
            if "OPEN" in raw_trans and "OPEN" not in inferred_active:
                inferred_active = ("OPEN", *inferred_active)
            active_statuses = inferred_active or _DEFAULT_ACTIVE_STATUSES
        else:
            active_statuses = _DEFAULT_ACTIVE_STATUSES

        create_op = ""
        claim_op: str | None = None
        accept_op = ""
        decline_op = ""
        escalate_op: str | None = None
        note_param = "resolution_note"
        settled_run_param = "settled_run_id"

        for act_name, act_def in spec.actions.items():
            if ot_name not in act_def.touched_object_types:
                continue
            param_keys = set(act_def.params.model_fields.keys())
            lower_name = act_name.lower()

            if (
                not create_op
                and "requested_action" in param_keys
                and "assignee_role" in param_keys
            ):
                create_op = act_name
                continue

            if pk_name not in param_keys:
                continue

            if "sla" in lower_name or "cancel" in lower_name:
                continue

            if "escalat" in lower_name:
                escalate_op = act_name
                continue

            if lower_name.startswith(("claim_", "take_", "assign_")) or (
                "external_ref" in param_keys
                and "resolution_note" not in param_keys
                and "settled_run_id" not in param_keys
            ):
                claim_op = act_name
                continue

            if (
                "settled_run_id" in param_keys
                or lower_name.startswith(("complete_", "accept_", "finish_", "settle_"))
            ):
                accept_op = act_name
                if "resolution_note" in param_keys:
                    note_param = "resolution_note"
                elif "note" in param_keys:
                    note_param = "note"
                if "settled_run_id" in param_keys:
                    settled_run_param = "settled_run_id"
                continue

            if lower_name.startswith(("reject_", "decline_")) or (
                "resolution_note" in param_keys and "settled_run_id" not in param_keys
            ):
                decline_op = act_name

        if not (accept_op and decline_op):
            continue

        return WorkItemDescriptor(
            object_type=ot_name,
            id_field=pk_name,
            kind_field=_pick_first_present(fnames, ("card_kind", "item_kind", "kind"), "card_kind"),
            status_field=_pick_first_present(fnames, ("status",), "status"),
            active_statuses=active_statuses,
            target_type_field=_pick_first_present(fnames, ("target_object_type",), "target_object_type"),
            target_id_field=_pick_first_present(fnames, ("target_object_id",), "target_object_id"),
            intent_action_field=_pick_first_present(fnames, ("requested_action",), "requested_action"),
            intent_params_field=_pick_first_present(fnames, ("requested_params_json",), "requested_params_json"),
            requester_field=_pick_first_present(fnames, ("requester_actor_id",), "requester_actor_id"),
            assignee_role_field=_pick_first_present(fnames, ("assignee_role",), "assignee_role"),
            claimed_by_field=_pick_first_present(fnames, ("claimed_by_actor_id",), "claimed_by_actor_id"),
            resolved_by_field=_pick_first_present(fnames, ("resolved_by_actor_id",), "resolved_by_actor_id"),
            resolution_note_field=_pick_first_present(fnames, ("resolution_note",), "resolution_note"),
            settled_run_field=_pick_first_present(fnames, ("settled_run_id",), "settled_run_id"),
            parent_id_field=_pick_first_present(fnames, ("parent_order_id", "parent_item_id"), "parent_order_id"),
            create_op=create_op,
            claim_op=claim_op,
            accept_op=accept_op,
            decline_op=decline_op,
            escalate_op=escalate_op,
            id_param=pk_name,
            note_param=note_param,
            settled_run_param=settled_run_param,
        )
    return None


def _parse_intent_params(raw_json: Any) -> dict[str, Any]:
    if isinstance(raw_json, Mapping):
        return dict(raw_json)
    raw = str(raw_json or "{}").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return dict(parsed) if isinstance(parsed, Mapping) else {}
    except json.JSONDecodeError:
        return {}


def _normalize_work_item(
    obj: ObjectType,
    desc: WorkItemDescriptor,
) -> dict[str, Any]:
    props = obj.model_dump(mode="json")
    item_id = str(props.get(desc.id_field) or obj.primary_key_value())
    title = str(
        props.get("title")
        or props.get("external_ref")
        or obj.title_value()
        or item_id
    )
    intent_action = str(props.get(desc.intent_action_field) or "").strip()
    intent_params = _parse_intent_params(props.get(desc.intent_params_field))
    target_ot = str(props.get(desc.target_type_field) or "").strip()
    target_oid = str(props.get(desc.target_id_field) or "").strip()
    return {
        "item_id": item_id,
        "object_type": desc.object_type,
        "title": title,
        "card_kind": str(props.get(desc.kind_field) or "EXECUTION").strip() or "EXECUTION",
        "status": str(props.get(desc.status_field) or "").strip(),
        "assignee_role": str(props.get(desc.assignee_role_field) or "").strip(),
        "requester_actor_id": str(props.get(desc.requester_field) or "").strip(),
        "claimed_by_actor_id": str(props.get(desc.claimed_by_field) or "").strip(),
        "resolved_by_actor_id": str(props.get(desc.resolved_by_field) or "").strip(),
        "intent_action": intent_action,
        "intent_params": intent_params,
        "target": {
            "object_type": target_ot,
            "object_id": target_oid,
        },
        "target_object_type": target_ot,
        "target_object_id": target_oid,
        "parent_order_id": str(props.get(desc.parent_id_field) or "").strip(),
        "resolution_note": str(props.get(desc.resolution_note_field) or "").strip(),
        "settled_run_id": str(props.get(desc.settled_run_field) or "").strip(),
        "security_tags": obj.security_tags(),
        "properties": props,
    }


def _check_circuit_breaker(
    autonomy_controller: AutonomyRampController | None,
    actor: Actor,
    *,
    runtime: OntologyRuntime | None = None,
    action: str = "work_item_dispatch",
    params: Mapping[str, Any] | None = None,
    run_id: str | None = None,
) -> dict[str, Any] | None:
    if autonomy_controller is None:
        return None
    policy = autonomy_controller.policy
    if not policy.emergency_halt and actor.role not in policy.halted_roles:
        return None
    if runtime is not None and action in runtime.spec.actions:
        dec = autonomy_controller.execute(
            runtime,
            actor,
            run_id or f"HALT-{uuid.uuid4().hex[:10]}",
            action,
            params or {},
        )
        return {
            "ok": False,
            "committed": False,
            "outcome": dec.outcome,
            "status": "EMERGENCY_HALTED",
            "error_code": dec.error_code or "EMERGENCY_HALTED",
            "error": dec.error_message or "global emergency halt active",
            "decision": dec.to_dict(),
        }
    halt_msg = policy.halt_reason or (
        f"role {actor.role!r} is halted"
        if actor.role in policy.halted_roles
        else "global emergency halt active"
    )
    return {
        "ok": False,
        "committed": False,
        "outcome": "EMERGENCY_HALTED",
        "status": "EMERGENCY_HALTED",
        "error_code": "EMERGENCY_HALTED",
        "error": halt_msg,
    }


class RoleInbox:
    """Stateless M2 Role Inbox protocol operating directly over ``OntologyRuntime``."""

    @staticmethod
    def poll_inbox(
        runtime: OntologyRuntime,
        actor: Actor,
        *,
        include_completed: bool = False,
        assigned_only: bool = True,
        object_type: str | None = None,
    ) -> list[dict[str, Any]]:
        """Query visible ``WorkItem`` records for ``actor`` enforcing RLS clearance tags."""
        descriptors: list[WorkItemDescriptor] = []
        if object_type:
            desc = infer_work_item_descriptor(runtime.spec, object_type=object_type)
            if desc is not None:
                descriptors.append(desc)
        else:
            for cls in discover_work_item_types(runtime.spec):
                desc = infer_work_item_descriptor(runtime.spec, object_type=cls.__name__)
                if desc is not None:
                    descriptors.append(desc)

        items: list[dict[str, Any]] = []
        for desc in descriptors:
            cls = runtime.spec.get_object_type(desc.object_type)
            visible_objs = runtime.query_objects(cls, actor)
            active_set = set(desc.active_statuses)
            for obj in visible_objs:
                normalized = _normalize_work_item(obj, desc)
                is_active = normalized["status"] in active_set
                if not include_completed and not is_active:
                    continue
                if assigned_only and normalized["assignee_role"]:
                    if normalized["assignee_role"] != actor.role:
                        continue
                normalized["is_active"] = is_active
                items.append(normalized)
        items.sort(key=lambda it: (str(it["status"]), str(it["item_id"])))
        return items

    @staticmethod
    def resolve_item(
        runtime: OntologyRuntime,
        item_id: str,
        *,
        decision: str,
        note: str = "",
        actor: Actor,
        autonomy_controller: AutonomyRampController | None = None,
        item_type: str | None = None,
        admin_roles: Iterable[str] = ("admin", "commander"),
    ) -> dict[str, Any]:
        """Claim, execute, complete, reject, or escalate one ``WorkItem`` via M2 rules."""
        desc = infer_work_item_descriptor(runtime.spec, object_type=item_type)
        if desc is None:
            raise ObjectNotFoundError("no WorkItem type registered on runtime spec")
        cls = runtime.spec.get_object_type(desc.object_type)
        item_obj = runtime.get_object(cls, item_id, actor)
        norm = _normalize_work_item(item_obj, desc)

        clean_decision = str(decision or "").strip().lower()
        if clean_decision not in (
            "approve",
            "accept",
            "complete",
            "reject",
            "decline",
            "claim",
            "escalate",
        ):
            raise ValueError(
                "decision must be one of 'approve', 'accept', 'complete', 'reject', 'decline', 'claim', 'escalate'"
            )

        admin_set = set(admin_roles or ("admin",))
        assignee_role = norm["assignee_role"]
        requester_id = norm["requester_actor_id"]
        card_kind = norm["card_kind"]
        intent_action = norm["intent_action"]
        intent_params = dict(norm["intent_params"])
        status_val = norm["status"]

        halted = _check_circuit_breaker(
            autonomy_controller,
            actor,
            runtime=runtime,
            action=intent_action or desc.accept_op,
            params=intent_params,
        )
        if halted is not None:
            return {**halted, "item_id": item_id, "object_type": desc.object_type}

        if assignee_role and actor.role != assignee_role and actor.role not in admin_set:
            raise PermissionDeniedError(
                f"actor {actor.actor_id!r} role {actor.role!r} cannot handle "
                f"WorkItem:{item_id} assigned to {assignee_role!r}"
            )

        if clean_decision in ("approve", "accept", "complete", "reject", "decline"):
            if card_kind == "APPROVAL" and requester_id and actor.actor_id == requester_id:
                raise InvariantError(
                    f"SoD violation: requester {actor.actor_id!r} cannot self-resolve APPROVAL {desc.object_type}:{item_id}",
                    code="SOD_SELF_APPROVAL_FORBIDDEN",
                )

        if status_val not in set(desc.active_statuses) and not (
            status_val == "ESCALATED" and clean_decision in ("approve", "accept", "reject", "decline")
        ):
            raise InvariantError(
                f"{desc.object_type}:{item_id} status={status_val!r} is not actionable",
                code="ILLEGAL_DOCUMENT_TRANSITION",
            )

        clean_note = str(note or "").strip()

        if clean_decision == "claim":
            if not desc.claim_op:
                raise ValueError(f"{desc.object_type} has no claim action")
            claim_params = _build_op_params(
                runtime.spec,
                desc.claim_op,
                id_param=desc.id_param,
                item_id=item_id,
                note_param=desc.note_param,
                note=clean_note or f"claimed by {actor.actor_id}",
            )
            run = runtime.submit_action(
                f"INBOX-CLAIM-{uuid.uuid4().hex[:10]}",
                desc.claim_op,
                claim_params,
                actor,
            )
            return {
                "ok": True,
                "committed": True,
                "outcome": "CLAIMED",
                "status": "CLAIMED",
                "item_id": item_id,
                "object_type": desc.object_type,
                "item_run": run,
            }

        if clean_decision == "escalate":
            if not desc.escalate_op:
                raise ValueError(f"{desc.object_type} has no escalate action")
            esc_params = _build_op_params(
                runtime.spec,
                desc.escalate_op,
                id_param=desc.id_param,
                item_id=item_id,
                note_param=desc.note_param,
                note=clean_note or "escalated for manual review",
            )
            run = runtime.submit_action(
                f"INBOX-ESC-{uuid.uuid4().hex[:10]}",
                desc.escalate_op,
                esc_params,
                actor,
            )
            return {
                "ok": True,
                "committed": True,
                "outcome": "ESCALATED",
                "status": "ESCALATED",
                "item_id": item_id,
                "object_type": desc.object_type,
                "item_run": run,
            }

        if clean_decision in ("reject", "decline"):
            rej_params = _build_op_params(
                runtime.spec,
                desc.decline_op,
                id_param=desc.id_param,
                item_id=item_id,
                note_param=desc.note_param,
                note=clean_note or "rejected",
            )
            run = runtime.submit_action(
                f"INBOX-REJ-{uuid.uuid4().hex[:10]}",
                desc.decline_op,
                rej_params,
                actor,
            )
            return {
                "ok": True,
                "committed": True,
                "outcome": "REJECTED",
                "status": "REJECTED",
                "item_id": item_id,
                "object_type": desc.object_type,
                "item_run": run,
            }

        # Accept / Approve / Complete
        target_act = runtime.spec.actions.get(intent_action) if intent_action else None

        # Autonomous / worker execution path (non-APPROVAL items governed by AutonomyRampController)
        if (
            card_kind != "APPROVAL"
            and target_act is not None
            and autonomy_controller is not None
        ):
            act_run_id = f"INBOX-ACT-{uuid.uuid4().hex[:10]}"
            dec = autonomy_controller.execute(
                runtime,
                actor,
                act_run_id,
                intent_action,
                intent_params,
            )
            if dec.outcome == "AUTO_COMMITTED" and dec.committed:
                comp_params = _build_op_params(
                    runtime.spec,
                    desc.accept_op,
                    id_param=desc.id_param,
                    item_id=item_id,
                    note_param=desc.note_param,
                    note=clean_note or f"completed {intent_action}",
                    settled_run_param=desc.settled_run_param,
                    settled_run_id=str((dec.run or {}).get("run_id") or act_run_id),
                )
                comp_run = runtime.submit_action(
                    f"INBOX-DONE-{uuid.uuid4().hex[:10]}",
                    desc.accept_op,
                    comp_params,
                    actor,
                )
                return {
                    "ok": True,
                    "committed": True,
                    "outcome": "COMPLETED",
                    "status": "COMPLETED",
                    "item_id": item_id,
                    "object_type": desc.object_type,
                    "action": intent_action,
                    "action_decision": dec.to_dict(),
                    "action_run": dec.run,
                    "item_run": comp_run,
                }

            if dec.outcome in ("ESCALATED_COMMITTED", "ESCALATION_REQUIRED"):
                esc_run = None
                if desc.escalate_op:
                    esc_params = _build_op_params(
                        runtime.spec,
                        desc.escalate_op,
                        id_param=desc.id_param,
                        item_id=item_id,
                        note_param=desc.note_param,
                        note=clean_note or "超出自动执行限额，已转人工审批",
                    )
                    esc_run = runtime.submit_action(
                        f"INBOX-ESC-{uuid.uuid4().hex[:10]}",
                        desc.escalate_op,
                        esc_params,
                        actor,
                    )
                return {
                    "ok": True,
                    "committed": False,
                    "outcome": dec.outcome,
                    "status": "ESCALATED" if esc_run is not None else dec.outcome,
                    "item_id": item_id,
                    "object_type": desc.object_type,
                    "action": intent_action,
                    "action_decision": dec.to_dict(),
                    "escalation": dec.escalation,
                    "escalation_item_run": esc_run,
                }

            return {
                "ok": bool(dec.valid),
                "committed": False,
                "outcome": dec.outcome,
                "status": dec.outcome,
                "item_id": item_id,
                "object_type": desc.object_type,
                "action": intent_action,
                "error_code": dec.error_code,
                "error": dec.error_message,
                "action_decision": dec.to_dict(),
            }

        # Direct atomic approval / completion path
        base_comp_params = _build_op_params(
            runtime.spec,
            desc.accept_op,
            id_param=desc.id_param,
            item_id=item_id,
            note_param=desc.note_param,
            note=clean_note or "核准通过",
        )
        if target_act is not None and intent_params:
            accept_def = runtime.spec.get_action(desc.accept_op)
            accept_keys = set(accept_def.params.model_fields.keys())
            preflight_params = dict(base_comp_params)
            if target_act.affects_source and desc.settled_run_param in accept_keys:
                preflight_params[desc.settled_run_param] = "PREFLIGHT"
            sim_accept = runtime.simulate_action(desc.accept_op, preflight_params, actor)
            if not sim_accept.valid:
                raise InvariantError(
                    sim_accept.error or f"{desc.accept_op} rejected",
                    code=sim_accept.error_code or "INVARIANT_VIOLATION",
                )
            if target_act.affects_source and desc.settled_run_param in accept_keys:
                settled_run = runtime.submit_action(
                    f"INBOX-SRC-{uuid.uuid4().hex[:10]}",
                    intent_action,
                    intent_params,
                    actor,
                )
                fin_params = _build_op_params(
                    runtime.spec,
                    desc.accept_op,
                    id_param=desc.id_param,
                    item_id=item_id,
                    note_param=desc.note_param,
                    note=clean_note or "核准通过",
                    settled_run_param=desc.settled_run_param,
                    settled_run_id=str(settled_run.get("run_id") or ""),
                )
                comp_run = runtime.submit_action(
                    f"INBOX-DONE-{uuid.uuid4().hex[:10]}",
                    desc.accept_op,
                    fin_params,
                    actor,
                )
                return {
                    "ok": True,
                    "committed": True,
                    "outcome": "COMPLETED",
                    "status": "COMPLETED",
                    "item_id": item_id,
                    "object_type": desc.object_type,
                    "action": intent_action,
                    "action_run": settled_run,
                    "item_run": comp_run,
                }

            touched_non_queue = any(
                ch.object_type != desc.object_type for ch in sim_accept.diff.object_changes
            )
            if not touched_non_queue:
                fork_rt = runtime.fork()
                try:
                    fork_rt.submit_action(
                        f"PRV-1-{uuid.uuid4().hex[:6]}",
                        desc.accept_op,
                        base_comp_params,
                        actor,
                    )
                    fork_rt.submit_action(
                        f"PRV-2-{uuid.uuid4().hex[:6]}",
                        intent_action,
                        intent_params,
                        actor,
                    )
                finally:
                    fork_rt.close()
                comp_run = runtime.submit_action(
                    f"INBOX-DONE-{uuid.uuid4().hex[:10]}",
                    desc.accept_op,
                    base_comp_params,
                    actor,
                )
                follow_run = runtime.submit_action(
                    f"INBOX-ACT-{uuid.uuid4().hex[:10]}",
                    intent_action,
                    intent_params,
                    actor,
                )
                return {
                    "ok": True,
                    "committed": True,
                    "outcome": "COMPLETED",
                    "status": "COMPLETED",
                    "item_id": item_id,
                    "object_type": desc.object_type,
                    "action": intent_action,
                    "action_run": follow_run,
                    "item_run": comp_run,
                }

        comp_run = runtime.submit_action(
            f"INBOX-DONE-{uuid.uuid4().hex[:10]}",
            desc.accept_op,
            base_comp_params,
            actor,
        )
        return {
            "ok": True,
            "committed": True,
            "outcome": "COMPLETED",
            "status": "COMPLETED",
            "item_id": item_id,
            "object_type": desc.object_type,
            "action": intent_action or desc.accept_op,
            "item_run": comp_run,
        }


def _build_op_params(
    spec: OntologySpec,
    op_name: str,
    *,
    id_param: str,
    item_id: str,
    note_param: str = "resolution_note",
    note: str = "",
    settled_run_param: str = "settled_run_id",
    settled_run_id: str = "",
) -> dict[str, Any]:
    act_def = spec.get_action(op_name)
    fields = set(act_def.params.model_fields.keys())
    params: dict[str, Any] = {id_param: item_id}
    if note_param in fields:
        params[note_param] = note
    elif "resolution_note" in fields:
        params["resolution_note"] = note
    elif "external_ref" in fields and note:
        params["external_ref"] = note
    if settled_run_id and settled_run_param in fields:
        params[settled_run_param] = settled_run_id
    return params


__all__ = [
    "WORK_ITEM_INTERFACE",
    "WORK_ITEM_INTERFACE_NAME",
    "WORK_ITEM_OPTIONAL_FIELDS",
    "WORK_ITEM_REQUIRED_FIELDS",
    "RoleInbox",
    "WorkItemDescriptor",
    "discover_work_item_types",
    "infer_work_item_descriptor",
    "register_work_item_interface",
]
