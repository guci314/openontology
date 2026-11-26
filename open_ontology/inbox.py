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
from typing import Any, Iterable, Mapping, Sequence, get_args, get_origin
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
    OpenOntologyError,
    PermissionDeniedError,
    validate_role_message_routing,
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


def allowed_work_item_inbox_ops(spec: OntologySpec) -> set[str]:
    """Return all registered WorkItem inbox operation names on ``spec``."""
    ops: set[str] = set()
    for cls in discover_work_item_types(spec):
        desc = infer_work_item_descriptor(spec, object_type=cls.__name__)
        if desc is None:
            continue
        for op_name in (
            desc.create_op,
            desc.claim_op,
            desc.accept_op,
            desc.decline_op,
            desc.escalate_op,
        ):
            if op_name:
                ops.add(op_name)
    return ops


def assert_external_actor_boundary(
    spec: OntologySpec,
    actor: Actor,
    action_name: str,
) -> None:
    """Block external actors from directly invoking non-WorkItem domain actions."""
    role_name = str(getattr(actor, "role", "") or "").strip()
    role_def = spec.roles.get(role_name)
    if role_def is None or role_def.kind != "external":
        return
    clean_action = str(action_name or "").strip()
    if clean_action in allowed_work_item_inbox_ops(spec):
        return
    exc = PermissionDeniedError(
        f"external role {role_name!r} may only interact through RoleInbox WorkItem operations, "
        f"not direct business action {clean_action!r}"
    )
    exc.code = "EXTERNAL_ROLE_DIRECT_MUTATION_FORBIDDEN"  # type: ignore[attr-defined]
    raise exc


def resolve_work_item_card_kind(
    spec: OntologySpec,
    create_op: str,
    *,
    is_message: bool = True,
) -> str:
    """Resolve the schema-supported ``card_kind`` literal for WorkItem creation."""
    act_def = spec.actions.get(create_op)
    fallback = "MESSAGE" if is_message else "HUMAN_TASK"
    if act_def is None or act_def.params is None:
        return fallback
    finfo = act_def.params.model_fields.get("card_kind")
    if finfo is None:
        return fallback
    choices = [str(v) for v in (get_args(finfo.annotation) or ())]
    prefs = (
        ("MESSAGE", "HUMAN_TASK", "EXECUTION", "DEPT_WORK")
        if is_message
        else ("EXECUTION", "HUMAN_TASK", "DEPT_WORK", "MESSAGE")
    )
    for cand in prefs:
        if cand in choices:
            return cand
    return choices[0] if choices else fallback


def _load_normalized_work_item(
    runtime: OntologyRuntime,
    desc: WorkItemDescriptor,
    item_id: str,
) -> dict[str, Any] | None:
    clean_id = str(item_id or "").strip()
    if not clean_id:
        return None
    loaded = runtime.load_object(desc.object_type, clean_id)
    if loaded is None:
        return None
    cls = runtime.spec.get_object_type(desc.object_type)
    try:
        obj = cls.model_validate(loaded.data)
        return _normalize_work_item(obj, desc)
    except Exception:
        data = dict(loaded.data or {})
        return {
            "item_id": clean_id,
            "object_type": desc.object_type,
            "card_kind": str(data.get(desc.kind_field) or "EXECUTION").strip() or "EXECUTION",
            "status": str(data.get(desc.status_field) or "").strip(),
            "assignee_role": str(data.get(desc.assignee_role_field) or "").strip(),
            "requester_actor_id": str(data.get(desc.requester_field) or "").strip(),
            "intent_action": str(data.get(desc.intent_action_field) or "").strip(),
            "intent_params": _parse_intent_params(data.get(desc.intent_params_field)),
            "parent_order_id": str(data.get(desc.parent_id_field) or "").strip(),
            "properties": data,
        }


def _resolve_work_item_sender_role(
    runtime: OntologyRuntime,
    item: Mapping[str, Any],
    desc: WorkItemDescriptor,
) -> str:
    params = dict(item.get("intent_params") or {})
    direct = str(params.get("sender_role") or "").strip()
    if direct and direct in runtime.spec.roles:
        return direct

    item_id = str(item.get("item_id") or "").strip()
    req_id = str(item.get("requester_actor_id") or "").strip()
    committed_runs = runtime.list_action_runs("COMMITTED")

    if item_id:
        for run in reversed(committed_runs):
            if desc.create_op and str(run.get("action") or "") != desc.create_op:
                continue
            diff = run.get("object_diff")
            if not isinstance(diff, Mapping):
                continue
            for ch in diff.get("object_changes") or ():
                if (
                    isinstance(ch, Mapping)
                    and ch.get("kind") == "create"
                    and ch.get("object_type") == desc.object_type
                    and str(ch.get("object_id") or "").strip() == item_id
                ):
                    rname = str(run.get("actor_role") or "").strip()
                    if rname and rname in runtime.spec.roles:
                        return rname

    if req_id:
        for run in reversed(committed_runs):
            if str(run.get("actor_id") or "").strip() == req_id:
                rname = str(run.get("actor_role") or "").strip()
                if rname and rname in runtime.spec.roles:
                    return rname
        for rname in runtime.spec.roles:
            if req_id == rname or req_id.endswith(f"-{rname}") or req_id.startswith(f"{rname}-"):
                return rname
    return ""


def trace_work_item_external_origin(
    runtime: OntologyRuntime,
    item_or_id: Mapping[str, Any] | str,
    desc: WorkItemDescriptor | None = None,
) -> str:
    """Walk ``parent_order_id`` to the root ``WorkItem`` and return its external role if external."""
    eff_desc = desc
    if eff_desc is None:
        ot_hint = (
            str(item_or_id.get("object_type") or "").strip()
            if isinstance(item_or_id, Mapping)
            else None
        )
        eff_desc = infer_work_item_descriptor(runtime.spec, object_type=ot_hint or None)
    if eff_desc is None:
        return ""

    if isinstance(item_or_id, str):
        cur_item = _load_normalized_work_item(runtime, eff_desc, item_or_id)
    elif isinstance(item_or_id, Mapping):
        if "intent_params" in item_or_id and "item_id" in item_or_id:
            cur_item = dict(item_or_id)
        else:
            raw_id = str(
                item_or_id.get(eff_desc.id_field) or item_or_id.get("item_id") or ""
            ).strip()
            cur_item = (
                _load_normalized_work_item(runtime, eff_desc, raw_id)
                if raw_id
                else dict(item_or_id)
            )
    else:
        return ""

    if cur_item is None:
        return ""

    visited: set[str] = set()
    while True:
        cid = str(cur_item.get("item_id") or "").strip()
        if cid:
            if cid in visited:
                break
            visited.add(cid)
        pid = str(cur_item.get("parent_order_id") or "").strip()
        if not pid or pid in visited:
            break
        parent_item = _load_normalized_work_item(runtime, eff_desc, pid)
        if parent_item is None:
            break
        cur_item = parent_item

    root_role = _resolve_work_item_sender_role(runtime, cur_item, eff_desc)
    role_def = runtime.spec.roles.get(root_role)
    if role_def is not None and role_def.kind == "external":
        return root_role
    return ""


def validate_action_external_origin(
    spec: OntologySpec,
    action_name: str,
    external_origin_role: str,
) -> None:
    """Enforce ``allow_external_origin`` and ``allowed_external_roles`` on an action."""
    ext_role = str(external_origin_role or "").strip()
    if not ext_role:
        return
    role_def = spec.roles.get(ext_role)
    if role_def is None or role_def.kind != "external":
        return
    clean_action = str(action_name or "").strip()
    if not clean_action or clean_action in allowed_work_item_inbox_ops(spec):
        return
    act_def = spec.actions.get(clean_action)
    if act_def is None:
        return
    if not act_def.allow_external_origin:
        raise InvariantError(
            f"action {clean_action!r} declares allow_external_origin=False and cannot be "
            f"originated by external role {ext_role!r}",
            code="EXTERNAL_ORIGIN_ACTION_FORBIDDEN",
        )
    if act_def.allowed_external_roles and ext_role not in act_def.allowed_external_roles:
        raise InvariantError(
            f"action {clean_action!r} restricts external origin to "
            f"{list(act_def.allowed_external_roles)}, rejecting external role {ext_role!r}",
            code="EXTERNAL_ORIGIN_ROLE_MISMATCH",
        )


def _resolve_message_card_kind(spec: OntologySpec, create_op: str) -> str:
    return resolve_work_item_card_kind(spec, create_op, is_message=True)


class RoleInbox:
    """Stateless M2 Role Inbox protocol operating directly over ``OntologyRuntime``."""

    @staticmethod
    def validate_message_routing(
        spec: OntologySpec,
        sender_actor: Actor,
        assignee_role: str,
        *,
        card_kind: str = "",
    ) -> None:
        """Validate external <-> internal front-desk window and internal delegation routing."""
        validate_role_message_routing(spec, sender_actor, assignee_role, card_kind=card_kind)

    @staticmethod
    def send_message(
        runtime: OntologyRuntime,
        sender_actor: Actor,
        *,
        assignee_role: str,
        message: str,
        title: str = "",
        target_object_type: str = "",
        target_object_id: str = "",
        parent_order_id: str = "",
        requested_action: str = "",
        requested_params: Mapping[str, Any] | None = None,
        extra_fields: Mapping[str, Any] | None = None,
        object_type: str | None = None,
    ) -> dict[str, Any]:
        """Deliver a structured or pure natural-language WorkItem to a target Role Inbox."""
        desc = infer_work_item_descriptor(runtime.spec, object_type=object_type)
        if desc is None or not desc.create_op:
            raise ObjectNotFoundError("no creatable WorkItem type registered on runtime spec")
        assert_external_actor_boundary(runtime.spec, sender_actor, desc.create_op)

        clean_msg = str(message or "").strip()
        clean_title = str(title or "").strip() or (clean_msg[:48] if clean_msg else f"协同消息 -> {assignee_role}")
        clean_req_action = str(requested_action or "").strip()
        create_def = runtime.spec.get_action(desc.create_op)
        fields = set(create_def.params.model_fields.keys())
        eff_card_kind = resolve_work_item_card_kind(
            runtime.spec,
            desc.create_op,
            is_message=(not clean_req_action),
        )
        if extra_fields and desc.kind_field in extra_fields:
            eff_card_kind = str(extra_fields[desc.kind_field] or eff_card_kind)
        RoleInbox.validate_message_routing(
            runtime.spec,
            sender_actor,
            assignee_role,
            card_kind=eff_card_kind,
        )

        payload_obj: dict[str, Any] = dict(requested_params or {})
        if clean_msg and not clean_req_action and "message" not in payload_obj:
            payload_obj["message"] = clean_msg
        if not clean_req_action:
            payload_obj.setdefault("sender_role", sender_actor.role)
            payload_obj.setdefault("sender_actor_id", sender_actor.actor_id)

        params: dict[str, Any] = {
            desc.assignee_role_field: str(assignee_role).strip(),
            desc.intent_action_field: clean_req_action,
            desc.intent_params_field: json.dumps(payload_obj, ensure_ascii=False),
        }
        if desc.kind_field in fields:
            params[desc.kind_field] = eff_card_kind
        if "title" in fields:
            params["title"] = clean_title
        if desc.target_type_field in fields and target_object_type:
            params[desc.target_type_field] = str(target_object_type).strip()
        if desc.target_id_field in fields and target_object_id:
            params[desc.target_id_field] = str(target_object_id).strip()
        if desc.parent_id_field in fields and parent_order_id:
            params[desc.parent_id_field] = str(parent_order_id).strip()
        if "external_ref" in fields and clean_msg:
            params["external_ref"] = clean_msg[:200]
        if extra_fields:
            for k, v in extra_fields.items():
                if k in fields and k not in (desc.assignee_role_field, desc.intent_action_field):
                    params[k] = v

        run_id = f"MSG-{uuid.uuid4().hex[:10].upper()}"
        run = runtime.submit_action(run_id, desc.create_op, params, sender_actor)
        created_id = ""
        for ch in (run.get("object_diff") or {}).get("object_changes") or ():
            if ch.get("kind") == "create" and ch.get("object_type") == desc.object_type:
                created_id = str(ch.get("object_id") or "").strip()
                if created_id:
                    break
        return {
            "ok": True,
            "committed": True,
            "item_id": created_id,
            "object_type": desc.object_type,
            "assignee_role": str(assignee_role).strip(),
            "sender_role": sender_actor.role,
            "sender_actor_id": sender_actor.actor_id,
            "title": clean_title,
            "message": clean_msg,
            "run_id": str(run.get("run_id") or run_id),
            "run": run,
        }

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

        existing_claimed_by = str(norm.get("claimed_by_actor_id") or "").strip()
        if (
            existing_claimed_by
            and existing_claimed_by != actor.actor_id
            and actor.role != "admin"
        ):
            raise InvariantError(
                f"{desc.object_type}:{item_id} is already claimed by {existing_claimed_by!r}, "
                f"cannot be hijacked or settled by peer actor {actor.actor_id!r}",
                code="WORK_ITEM_ALREADY_CLAIMED",
            )

        if clean_decision in ("approve", "accept", "complete", "reject", "decline", "claim"):
            if card_kind == "APPROVAL" and requester_id and actor.actor_id == requester_id:
                raise InvariantError(
                    f"SoD violation: requester {actor.actor_id!r} cannot self-resolve APPROVAL {desc.object_type}:{item_id}",
                    code="SOD_SELF_APPROVAL_FORBIDDEN",
                )

        if status_val not in set(desc.active_statuses) and not (
            status_val == "ESCALATED"
            and clean_decision in ("approve", "accept", "complete", "reject", "decline")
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
            casc_rej = cascade_settle_escalated_parent(
                runtime,
                desc,
                resolved_item_id=item_id,
                resolved_card_kind=card_kind,
                parent_item_id=str(norm.get("parent_order_id") or ""),
                is_approved=False,
                actor=actor,
                rejection_reason=clean_note or "审核驳回",
            )
            return {
                "ok": True,
                "committed": True,
                "outcome": "REJECTED",
                "status": "REJECTED",
                "item_id": item_id,
                "object_type": desc.object_type,
                "item_run": run,
                **({"cascaded_parent_run": casc_rej} if casc_rej is not None else {}),
            }

        # Accept / Approve / Complete
        target_act = runtime.spec.actions.get(intent_action) if intent_action else None
        if target_act is not None:
            ext_origin = trace_work_item_external_origin(runtime, norm, desc=desc)
            if ext_origin:
                validate_action_external_origin(runtime.spec, intent_action, ext_origin)

        # Autonomous / worker execution path (non-APPROVAL items governed by AutonomyRampController)
        if (
            card_kind != "APPROVAL"
            and target_act is not None
            and autonomy_controller is not None
        ):
            base_pre_params = _build_op_params(
                runtime.spec,
                desc.accept_op,
                id_param=desc.id_param,
                item_id=item_id,
                note_param=desc.note_param,
                note=clean_note or f"completed {intent_action}",
            )
            pre_sim = runtime.simulate_action(intent_action, intent_params, actor)
            if not pre_sim.valid and item_id in {str(v) for v in intent_params.values()}:
                fork_rt = runtime.fork()
                fork_auto = AutonomyRampController(
                    autonomy_controller.policy,
                    escalation_payload_builder=autonomy_controller.escalation_payload_builder,
                    value_extractor=autonomy_controller.value_extractor,
                )
                try:
                    fork_rt.submit_action(
                        f"INBOX-PRE-{uuid.uuid4().hex[:8]}",
                        desc.accept_op,
                        base_pre_params,
                        actor,
                    )
                    fork_dec = fork_auto.execute(
                        fork_rt,
                        actor,
                        f"INBOX-PRV-{uuid.uuid4().hex[:8]}",
                        intent_action,
                        intent_params,
                        parent_item_id=item_id,
                    )
                finally:
                    fork_rt.close()
                if fork_dec.outcome == "AUTO_COMMITTED" and fork_dec.committed:
                    comp_run = runtime.submit_action(
                        f"INBOX-DONE-{uuid.uuid4().hex[:10]}",
                        desc.accept_op,
                        base_pre_params,
                        actor,
                    )
                    act_dec = autonomy_controller.execute(
                        runtime,
                        actor,
                        f"INBOX-ACT-{uuid.uuid4().hex[:10]}",
                        intent_action,
                        intent_params,
                        parent_item_id=item_id,
                    )
                    return {
                        "ok": True,
                        "committed": True,
                        "outcome": "COMPLETED",
                        "status": "COMPLETED",
                        "item_id": item_id,
                        "object_type": desc.object_type,
                        "action": intent_action,
                        "action_decision": act_dec.to_dict(),
                        "action_run": act_dec.run,
                        "item_run": comp_run,
                    }
            act_run_id = f"INBOX-ACT-{uuid.uuid4().hex[:10]}"
            dec = autonomy_controller.execute(
                runtime,
                actor,
                act_run_id,
                intent_action,
                intent_params,
                parent_item_id=item_id,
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
                spawned_esc_id = _extract_created_work_item_id(dec.run, desc.object_type)
                if not spawned_esc_id and isinstance(dec.escalation, Mapping):
                    esc_pl = dec.escalation.get("payload")
                    if isinstance(esc_pl, Mapping):
                        spawned_esc_id = str(
                            esc_pl.get(desc.id_param)
                            or esc_pl.get("order_id")
                            or esc_pl.get("card_id")
                            or ""
                        ).strip()
                if dec.evaluated_value is not None and dec.max_value is not None:
                    esc_note = (
                        f"超出本岗自动上限（评估值 {dec.evaluated_value:g} > 上限 {dec.max_value:g}），"
                        + (
                            f"已升级生成审批单 {spawned_esc_id} 转交审批"
                            if spawned_esc_id
                            else "已转交人工审批"
                        )
                    )
                else:
                    esc_note = (
                        f"触发人工复核护栏，已升级生成审批单 {spawned_esc_id} 转交审批"
                        if spawned_esc_id
                        else "超出自动执行限额，已转人工审批"
                    )
                if desc.escalate_op:
                    esc_params = _build_op_params(
                        runtime.spec,
                        desc.escalate_op,
                        id_param=desc.id_param,
                        item_id=item_id,
                        note_param=desc.note_param,
                        note=esc_note,
                    )
                    esc_run = runtime.submit_action(
                        f"INBOX-ESC-{uuid.uuid4().hex[:10]}",
                        desc.escalate_op,
                        esc_params,
                        actor,
                    )
                elif desc.claim_op and str(norm.get("status") or "") == "OPEN":
                    claim_esc_params = _build_op_params(
                        runtime.spec,
                        desc.claim_op,
                        id_param=desc.id_param,
                        item_id=item_id,
                        note_param=desc.note_param,
                        note=esc_note,
                    )
                    try:
                        esc_run = runtime.submit_action(
                            f"INBOX-ESC-CLM-{uuid.uuid4().hex[:8]}",
                            desc.claim_op,
                            claim_esc_params,
                            actor,
                        )
                    except OpenOntologyError:
                        esc_run = None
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
                casc_src = cascade_settle_escalated_parent(
                    runtime,
                    desc,
                    resolved_item_id=item_id,
                    resolved_card_kind=card_kind,
                    parent_item_id=str(norm.get("parent_order_id") or ""),
                    is_approved=True,
                    actor=actor,
                    settled_run_id=str(settled_run.get("run_id") or ""),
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
                    **({"cascaded_parent_run": casc_src} if casc_src is not None else {}),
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
                casc_fol = cascade_settle_escalated_parent(
                    runtime,
                    desc,
                    resolved_item_id=item_id,
                    resolved_card_kind=card_kind,
                    parent_item_id=str(norm.get("parent_order_id") or ""),
                    is_approved=True,
                    actor=actor,
                    settled_run_id=str(follow_run.get("run_id") or ""),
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
                    **({"cascaded_parent_run": casc_fol} if casc_fol is not None else {}),
                }

        comp_run = runtime.submit_action(
            f"INBOX-DONE-{uuid.uuid4().hex[:10]}",
            desc.accept_op,
            base_comp_params,
            actor,
        )
        casc_done = cascade_settle_escalated_parent(
            runtime,
            desc,
            resolved_item_id=item_id,
            resolved_card_kind=card_kind,
            parent_item_id=str(norm.get("parent_order_id") or ""),
            is_approved=True,
            actor=actor,
            settled_run_id=str(comp_run.get("run_id") or ""),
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
            **({"cascaded_parent_run": casc_done} if casc_done is not None else {}),
        }


def _extract_created_work_item_id(run: Mapping[str, Any] | None, object_type: str) -> str:
    if not isinstance(run, Mapping):
        return ""
    diff = run.get("object_diff")
    if not isinstance(diff, Mapping):
        return ""
    for ch in diff.get("object_changes") or ():
        if (
            isinstance(ch, Mapping)
            and ch.get("kind") == "create"
            and ch.get("object_type") == object_type
        ):
            oid = str(ch.get("object_id") or "").strip()
            if oid:
                return oid
    return ""


def cascade_settle_escalated_parent(
    runtime: OntologyRuntime,
    desc: WorkItemDescriptor,
    *,
    resolved_item_id: str,
    resolved_card_kind: str,
    parent_item_id: str,
    is_approved: bool,
    actor: Actor,
    settled_run_id: str = "",
    rejection_reason: str = "",
) -> dict[str, Any] | None:
    """When an ``APPROVAL`` grandchild is approved or rejected, cascade settlement to its ``ESCALATED`` parent."""
    clean_parent = str(parent_item_id or "").strip()
    if resolved_card_kind != "APPROVAL" or not clean_parent:
        return None
    loaded = runtime.load_object(desc.object_type, clean_parent)
    if loaded is None:
        return None
    p_data = loaded.data or {}
    p_status = str(p_data.get(desc.status_field) or "").strip()
    p_kind = str(p_data.get(desc.kind_field) or "").strip()
    if p_status != "ESCALATED" and not (
        desc.escalate_op is None and p_status in ("OPEN", "IN_PROGRESS") and p_kind != "APPROVAL"
    ):
        return None

    op_name = desc.accept_op if is_approved else desc.decline_op
    if not op_name or op_name not in runtime.spec.actions:
        return None

    op_allowed = set(runtime.spec.get_action(op_name).allowed_roles or ())
    p_assignee = str(p_data.get(desc.assignee_role_field) or "").strip()
    p_requester = str(p_data.get(desc.requester_field) or "").strip()
    p_claimed_by = str(p_data.get(desc.claimed_by_field) or "").strip()
    if not op_allowed or "admin" in op_allowed:
        eff_role = "admin"
    elif p_assignee and p_assignee in op_allowed:
        eff_role = p_assignee
    else:
        eff_role = actor.role
    if eff_role != "admin" and p_claimed_by and p_claimed_by != p_requester:
        eff_actor_id = p_claimed_by
    else:
        eff_actor_id = (
            actor.actor_id
            if not p_requester or actor.actor_id != p_requester
            else f"cascade-{actor.actor_id}"
        )
    cascade_actor = Actor(
        actor_id=eff_actor_id,
        role=eff_role,
        clearance_tags={"*"},
        display_name=actor.display_name,
        actor_kind=actor.actor_kind,
    )

    if is_approved:
        cascade_note = f"关联超限审批单 {resolved_item_id} 已获核准并完成执行"
    else:
        reason_txt = str(rejection_reason or "").strip() or "审核驳回"
        cascade_note = f"关联超限审批单 {resolved_item_id} 已被驳回：{reason_txt}"

    cascade_params = _build_op_params(
        runtime.spec,
        op_name,
        id_param=desc.id_param,
        item_id=clean_parent,
        note_param=desc.note_param,
        note=cascade_note,
        settled_run_param=desc.settled_run_param,
        settled_run_id=settled_run_id if is_approved else "",
    )
    return runtime.submit_action(
        f"INBOX-CASC-{uuid.uuid4().hex[:10]}",
        op_name,
        cascade_params,
        cascade_actor,
    )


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
    "allowed_work_item_inbox_ops",
    "assert_external_actor_boundary",
    "cascade_settle_escalated_parent",
    "discover_work_item_types",
    "infer_work_item_descriptor",
    "register_work_item_interface",
    "trace_work_item_external_origin",
    "validate_action_external_origin",
]
