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
from typing import (
    TYPE_CHECKING,
    Any,
    Callable,
    ClassVar,
    Iterable,
    Literal,
    Mapping,
    Sequence,
    get_args,
    get_origin,
)
import uuid

from pydantic import BaseModel, ConfigDict

from .spec import (
    Actor,
    AutoID,
    InterfaceType,
    InvariantError,
    ObjectNotFoundError,
    ObjectType,
    OntologyObject,
    OntologySpec,
    OpenOntologyError,
    PermissionDeniedError,
    validate_role_message_routing,
)

if TYPE_CHECKING:
    from .autonomy import AutonomyRampController
    from .runtime import OntologyRuntime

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

WorkItemKind = Literal["APPROVAL", "EXECUTION", "MESSAGE"]
WorkItemStatus = Literal[
    "OPEN",
    "CLAIMED",
    "ESCALATED",
    "SLA_BREACHED",
    "COMPLETED",
    "REJECTED",
    "CANCELLED",
]

DEFAULT_WORK_ITEM_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "OPEN": ("CLAIMED", "COMPLETED", "REJECTED", "ESCALATED", "SLA_BREACHED", "CANCELLED"),
    "CLAIMED": ("COMPLETED", "REJECTED", "ESCALATED", "SLA_BREACHED", "CANCELLED"),
    "ESCALATED": ("COMPLETED", "REJECTED", "CANCELLED"),
    "SLA_BREACHED": ("CLAIMED", "COMPLETED", "REJECTED", "CANCELLED"),
    "COMPLETED": (),
    "REJECTED": (),
    "CANCELLED": (),
}


class WorkItem(OntologyObject):
    """Canonical M2 collaboration, delegation, and approval queue record."""

    __primary_key__: ClassVar[str] = "item_id"
    __title__: ClassVar[str] = "title"
    __aggregate_root__: ClassVar[bool] = True
    __owned__: ClassVar[bool] = True
    __interfaces__: ClassVar[tuple[str, ...]] = (WORK_ITEM_INTERFACE_NAME,)
    __status_field__: ClassVar[str] = "status"
    __initial_statuses__: ClassVar[tuple[str, ...]] = ("OPEN",)
    __transitions__: ClassVar[dict[str, tuple[str, ...]]] = DEFAULT_WORK_ITEM_TRANSITIONS
    __deletable_statuses__: ClassVar[tuple[str, ...]] = ("CANCELLED",)

    item_id: AutoID
    title: str = ""
    card_kind: WorkItemKind = "EXECUTION"
    status: WorkItemStatus = "OPEN"
    requester_actor_id: str = ""
    assignee_role: str = ""
    claimed_by_actor_id: str = ""
    resolved_by_actor_id: str = ""
    target_object_type: str = ""
    target_object_id: str = ""
    requested_action: str = ""
    requested_params_json: str = "{}"
    parent_order_id: str = ""
    resolution_note: str = ""
    settled_run_id: str = ""
    sla_due_at: str = ""
    external_ref: str = ""


class OpenWorkItemParams(BaseModel):
    item_id: str = ""
    title: str = ""
    card_kind: WorkItemKind = "EXECUTION"
    assignee_role: str
    target_object_type: str = ""
    target_object_id: str = ""
    requested_action: str = ""
    requested_params_json: str = "{}"
    parent_order_id: str = ""
    sla_due_at: str = ""
    external_ref: str = ""


class ClaimWorkItemParams(BaseModel):
    item_id: str
    external_ref: str = ""


class CompleteWorkItemParams(BaseModel):
    item_id: str
    resolution_note: str = ""
    external_ref: str = ""
    settled_run_id: str = ""


class RejectWorkItemParams(BaseModel):
    item_id: str
    resolution_note: str = ""


class EscalateWorkItemParams(BaseModel):
    item_id: str
    resolution_note: str = ""


class MarkWorkItemSlaBreachedParams(BaseModel):
    item_id: str
    resolution_note: str = ""


class CancelWorkItemParams(BaseModel):
    item_id: str
    resolution_note: str = ""


def register_work_item_primitives(
    target_spec: OntologySpec,
    *,
    item_cls: type[ObjectType] = WorkItem,
    id_prefix: str = "WI",
    id_hex_len: int = 10,
    claimed_status: str = "CLAIMED",
    enforce_sod_on_all_reject: bool = False,
    enforce_sod_on_all_complete: bool = False,
    enforce_unique_active_intent: bool = True,
    validate_all_requested_actions: bool = False,
    approval_resolver_roles: Iterable[str] | None = None,
    opener_roles: Sequence[str] | None = None,
    resolver_roles: Sequence[str] | None = None,
    escalate_roles: Sequence[str] | None = None,
    sla_breach_roles: Sequence[str] | None = None,
    cancel_roles: Sequence[str] | None = None,
    complete_revert_roles: Sequence[str] | None = None,
    admin_override_roles: Sequence[str] = ("admin",),
    cancel_privileged_roles: Sequence[str] = ("admin",),
    action_names: Mapping[str, str] | None = None,
    action_descriptions: Mapping[str, str] | None = None,
    param_models: Mapping[str, type[BaseModel]] | None = None,
    error_codes: Mapping[str, str] | None = None,
    invariant_names: Mapping[str, str] | None = None,
    invariant_descriptions: Mapping[str, str] | None = None,
    before_create_hook: Callable[[Any, Any, dict[str, Any]], Mapping[str, Any] | None] | None = None,
    bind_work_item_interface: bool = True,
    include_escalate: bool = True,
    include_sla_breach: bool = True,
    include_cancel: bool = True,
    register_unique_intent_invariant: bool | None = None,
    register_sod_invariant: bool = True,
    update_default_display: bool = True,
) -> OntologySpec:
    """Register a canonical M2 ``WorkItem`` lifecycle, mutex, SoD, and escalation suite onto ``target_spec``."""
    ot_name = item_cls.__name__
    if bind_work_item_interface and WORK_ITEM_INTERFACE_NAME not in target_spec.interfaces:
        target_spec.add_interface(WORK_ITEM_INTERFACE)
    if ot_name not in target_spec.object_types:
        target_spec.object_type(item_cls)
    tdef = target_spec.get_object_type_def(ot_name)
    pk_field = tdef.primary_key
    item_fields = set(item_cls.model_fields.keys())
    raw_trans: Mapping[str, Sequence[str]] = tdef.transitions or DEFAULT_WORK_ITEM_TRANSITIONS
    if bind_work_item_interface:
        register_work_item_interface(target_spec, bind_object_types=(ot_name,))

    codes = dict(error_codes or {})
    err_exists = codes.get("exists", "WORK_ITEM_EXISTS")
    err_invalid_intent = codes.get("invalid_intent", "INVALID_WORK_ITEM_INTENT")
    err_duplicate = codes.get("duplicate_active", "DUPLICATE_ACTIVE_WORK_ITEM")
    err_assignee = codes.get("assignee_mismatch", "WORK_ITEM_ASSIGNEE_MISMATCH")
    err_claimed = codes.get("already_claimed", "WORK_ITEM_ALREADY_CLAIMED")
    err_cancel_forbidden = codes.get("cancel_forbidden", "WORK_ITEM_CANCEL_FORBIDDEN")
    err_sod = codes.get("sod_forbidden", "SOD_SELF_APPROVAL_FORBIDDEN")
    err_source_settled = codes.get(
        "source_requires_settled_run", "SOURCE_APPROVAL_REQUIRES_SETTLED_RUN"
    )
    err_illegal_trans = codes.get("illegal_transition", "ILLEGAL_DOCUMENT_TRANSITION")

    declared_roles = tuple(target_spec.roles.keys())
    declared_set = set(declared_roles)
    internal_declared = tuple(
        r for r in declared_roles if target_spec.roles[r].kind != "external"
    )

    eff_openers = tuple(opener_roles) if opener_roles is not None else declared_roles
    eff_resolvers = tuple(resolver_roles) if resolver_roles is not None else declared_roles
    all_item_roles = tuple(dict.fromkeys([*eff_openers, *eff_resolvers]))
    internal_item_roles = tuple(
        r
        for r in all_item_roles
        if target_spec.roles.get(r) is None or target_spec.roles[r].kind != "external"
    )
    eff_escalate = (
        tuple(escalate_roles)
        if escalate_roles is not None
        else (internal_item_roles or internal_declared)
    )
    eff_sla = (
        tuple(sla_breach_roles)
        if sla_breach_roles is not None
        else (internal_item_roles or internal_declared)
    )
    eff_cancel = (
        tuple(cancel_roles)
        if cancel_roles is not None
        else (internal_item_roles or internal_declared)
    )
    eff_complete_revert = (
        tuple(complete_revert_roles) if complete_revert_roles is not None else ()
    )
    eff_admin_roles = frozenset(
        r for r in admin_override_roles if not declared_set or r in declared_set
    )
    eff_cancel_priv = frozenset(
        r for r in cancel_privileged_roles if not declared_set or r in declared_set
    )
    eff_approval_resolvers = (
        frozenset(approval_resolver_roles) if approval_resolver_roles is not None else None
    )
    dedup_statuses = ("OPEN", claimed_status)

    inv_map = dict(invariant_names or {})
    inv_desc_map = dict(invariant_descriptions or {})
    unique_inv_name = inv_map.get("unique_active", "work_item_unique_active_intent")
    sod_inv_name = inv_map.get("sod", "work_item_segregation_of_duties")
    eff_reg_unique = (
        enforce_unique_active_intent
        if register_unique_intent_invariant is None
        else register_unique_intent_invariant
    )

    if eff_reg_unique and unique_inv_name not in target_spec.invariants:

        @target_spec.invariant(
            unique_inv_name,
            code=err_duplicate,
            description=inv_desc_map.get(
                "unique_active",
                f"Active {ot_name} items with identical kind, target, and action cannot be duplicated.",
            ),
        )
        def _unique_active_work_item(view: Any) -> bool:
            seen: dict[tuple[str, str, str, str], str] = {}
            for row in view.query(item_cls):
                if getattr(row, "status", "") not in dedup_statuses:
                    continue
                req_act_val = str(getattr(row, "requested_action", "") or "").strip()
                if not req_act_val:
                    continue
                sig = (
                    str(getattr(row, "card_kind", "") or ""),
                    str(getattr(row, "target_object_type", "") or ""),
                    str(getattr(row, "target_object_id", "") or ""),
                    req_act_val,
                )
                cur_id = str(getattr(row, pk_field))
                prev_id = seen.get(sig)
                if prev_id is not None and prev_id != cur_id:
                    raise InvariantError(
                        f"duplicate active {ot_name} for {sig}: {prev_id} and {cur_id}",
                        code=err_duplicate,
                    )
                seen[sig] = cur_id
            return True

    if register_sod_invariant and sod_inv_name not in target_spec.invariants:
        sod_all_kinds = bool(enforce_sod_on_all_complete and enforce_sod_on_all_reject)

        @target_spec.invariant(
            sod_inv_name,
            code=err_sod,
            description=inv_desc_map.get(
                "sod",
                f"Segregation of duties: {ot_name} requester cannot self-resolve.",
            ),
        )
        def _work_item_sod_guard(view: Any) -> bool:
            for row in view.query(item_cls):
                if not sod_all_kinds and getattr(row, "card_kind", "") != "APPROVAL":
                    continue
                if (
                    getattr(row, "status", "") in ("COMPLETED", "REJECTED")
                    and getattr(row, "resolved_by_actor_id", "")
                    and getattr(row, "resolved_by_actor_id", "")
                    == getattr(row, "requester_actor_id", "")
                ):
                    cur_id = getattr(row, pk_field)
                    raise InvariantError(
                        f"SoD violation on {ot_name}:{cur_id}: "
                        f"requester_actor_id == resolved_by_actor_id == {getattr(row, 'requester_actor_id', '')!r}",
                        code=err_sod,
                    )
            return True

    def _check_assignee(ctx: Any, row: Any) -> None:
        assigned = str(getattr(row, "assignee_role", "") or "").strip()
        if assigned and ctx.actor.role != assigned and ctx.actor.role not in eff_admin_roles:
            cur_id = getattr(row, pk_field)
            raise InvariantError(
                f"{ot_name}:{cur_id} assigned to role {assigned!r}, "
                f"cannot be handled by role {ctx.actor.role!r}",
                code=err_assignee,
            )

    def _check_approval_resolver(ctx: Any, row: Any) -> None:
        if (
            eff_approval_resolvers is not None
            and getattr(row, "card_kind", "") == "APPROVAL"
            and ctx.actor.role not in eff_approval_resolvers
        ):
            cur_id = getattr(row, pk_field)
            raise PermissionDeniedError(
                f"actor {ctx.actor.actor_id!r} role {ctx.actor.role!r} may not resolve "
                f"APPROVAL {ot_name}:{cur_id}"
            )

    def _check_not_claimed_by_other(ctx: Any, row: Any) -> None:
        if str(getattr(row, "status", "") or "").strip().upper() == "ESCALATED":
            return
        existing_claimed = str(getattr(row, "claimed_by_actor_id", "") or "").strip()
        if (
            existing_claimed
            and existing_claimed != ctx.actor.actor_id
            and ctx.actor.role not in eff_admin_roles
        ):
            cur_id = getattr(row, pk_field)
            raise InvariantError(
                f"{ot_name}:{cur_id} is already claimed by {existing_claimed!r}; "
                f"actor {ctx.actor.actor_id!r} cannot hijack or settle it",
                code=err_claimed,
            )

    def _check_sod(ctx: Any, row: Any, *, force: bool = False) -> None:
        if (force or getattr(row, "card_kind", "") == "APPROVAL") and (
            ctx.actor.actor_id == getattr(row, "requester_actor_id", "")
        ):
            cur_id = getattr(row, pk_field)
            raise InvariantError(
                f"SoD violation: requester {ctx.actor.actor_id!r} cannot self-resolve {ot_name}:{cur_id}",
                code=err_sod,
            )

    def _open_item(ctx: Any, params: Any) -> None:
        kind_val = str(getattr(params, "card_kind", "EXECUTION") or "EXECUTION")
        assignee_val = str(getattr(params, "assignee_role", "") or "")
        validate_role_message_routing(
            ctx.spec,
            ctx.actor,
            assignee_val,
            card_kind=kind_val,
        )
        raw_id = str(getattr(params, pk_field, "") or "").strip()
        eff_id = raw_id or f"{id_prefix}-{uuid.uuid4().hex[:id_hex_len].upper()}"
        if ctx.get(item_cls, eff_id) is not None:
            raise InvariantError(f"{ot_name}:{eff_id} already exists", code=err_exists)

        req_act = str(getattr(params, "requested_action", "") or "").strip()
        raw_params_json = str(getattr(params, "requested_params_json", "") or "") or "{}"
        tgt_ot = str(getattr(params, "target_object_type", "") or "")
        tgt_oid = str(getattr(params, "target_object_id", "") or "")

        if enforce_unique_active_intent and req_act:
            for existing in ctx.query(item_cls):
                if (
                    getattr(existing, "status", "") in dedup_statuses
                    and getattr(existing, "card_kind", "") == kind_val
                    and getattr(existing, "target_object_type", "") == tgt_ot
                    and getattr(existing, "target_object_id", "") == tgt_oid
                    and getattr(existing, "requested_action", "") == req_act
                ):
                    ex_id = getattr(existing, pk_field)
                    raise InvariantError(
                        f"duplicate active {ot_name} for {(kind_val, tgt_ot, tgt_oid, req_act)}: "
                        f"{ex_id} and {eff_id}",
                        code=err_duplicate,
                    )

        if kind_val == "APPROVAL" or (validate_all_requested_actions and req_act):
            if not req_act:
                raise InvariantError(
                    f"APPROVAL {ot_name} requires a valid requested_action",
                    code=err_invalid_intent,
                )
            try:
                act_def = ctx.spec.get_action(req_act)
                act_def.params.model_validate_json(raw_params_json)
            except Exception as exc:
                raise InvariantError(
                    f"invalid requested_action/params for {req_act!r}: {exc}",
                    code=err_invalid_intent,
                ) from exc

        create_kwargs: dict[str, Any] = {}
        for fname in item_fields:
            if hasattr(params, fname):
                create_kwargs[fname] = getattr(params, fname)
        create_kwargs[pk_field] = eff_id
        create_kwargs["status"] = "OPEN"
        create_kwargs["requester_actor_id"] = ctx.actor.actor_id
        if "requested_params_json" in item_fields:
            create_kwargs["requested_params_json"] = raw_params_json
        if "title" in item_fields and not str(create_kwargs.get("title") or "").strip():
            ext_ref_txt = str(create_kwargs.get("external_ref") or "").strip()
            create_kwargs["title"] = (
                f"{req_act} · {tgt_oid or eff_id}"
                if req_act
                else (ext_ref_txt[:48] if ext_ref_txt else f"{ot_name} · {eff_id}")
            )
        if before_create_hook is not None:
            overrides = before_create_hook(ctx, params, dict(create_kwargs))
            if overrides:
                create_kwargs.update(overrides)
        ctx.create(item_cls(**create_kwargs))

    def _claim_item(ctx: Any, params: Any) -> None:
        cur_id = str(getattr(params, pk_field))
        row = ctx.require(item_cls, cur_id)
        _check_assignee(ctx, row)
        _check_approval_resolver(ctx, row)
        _check_sod(ctx, row, force=False)
        _check_not_claimed_by_other(ctx, row)
        cur_status = str(getattr(row, "status", ""))
        if cur_status != claimed_status and claimed_status not in raw_trans.get(cur_status, ()):
            raise InvariantError(
                f"{ot_name}:{cur_id} status={cur_status!r} cannot be claimed",
                code=err_illegal_trans,
            )
        req_act = str(getattr(row, "requested_action", "") or "").strip()
        if enforce_unique_active_intent and cur_status == "SLA_BREACHED" and req_act:
            for other in ctx.query(item_cls):
                if (
                    getattr(other, pk_field) != cur_id
                    and getattr(other, "card_kind", "") == getattr(row, "card_kind", "")
                    and getattr(other, "target_object_type", "")
                    == getattr(row, "target_object_type", "")
                    and getattr(other, "target_object_id", "")
                    == getattr(row, "target_object_id", "")
                    and getattr(other, "requested_action", "") == req_act
                    and getattr(other, "status", "") in dedup_statuses
                ):
                    raise InvariantError(
                        f"reclaiming {ot_name}:{cur_id} conflicts with active {ot_name}:{getattr(other, pk_field)}",
                        code=err_duplicate,
                    )
        mod_kwargs: dict[str, Any] = {
            "status": claimed_status,
            "claimed_by_actor_id": ctx.actor.actor_id,
        }
        if "external_ref" in item_fields and hasattr(params, "external_ref"):
            ext_in = str(getattr(params, "external_ref", "") or "")
            mod_kwargs["external_ref"] = (
                ext_in if ext_in != "" else getattr(row, "external_ref", "")
            )
        ctx.modify(row, **mod_kwargs)

    def _complete_item(ctx: Any, params: Any) -> None:
        cur_id = str(getattr(params, pk_field))
        row = ctx.require(item_cls, cur_id)
        _check_approval_resolver(ctx, row)
        _check_sod(ctx, row, force=enforce_sod_on_all_complete)
        _check_assignee(ctx, row)
        _check_not_claimed_by_other(ctx, row)
        cur_status = str(getattr(row, "status", ""))
        if "COMPLETED" not in raw_trans.get(cur_status, ()):
            raise InvariantError(
                f"{ot_name}:{cur_id} illegal transition {cur_status!r} -> 'COMPLETED'",
                code=err_illegal_trans,
            )
        settled_rid = str(getattr(params, "settled_run_id", "") or "").strip()
        if getattr(row, "card_kind", "") == "APPROVAL":
            req_act = str(getattr(row, "requested_action", "") or "").strip()
            target_action = ctx.spec.get_action(req_act)
            if target_action.affects_source:
                if not settled_rid:
                    raise InvariantError(
                        f"APPROVAL {ot_name}:{cur_id} for source-backed action "
                        f"{req_act!r} requires settled_run_id",
                        code=err_source_settled,
                    )
            elif not settled_rid:
                if (
                    target_action.allowed_roles
                    and ctx.actor.role not in target_action.allowed_roles
                ):
                    raise PermissionDeniedError(
                        f"actor {ctx.actor.actor_id!r} role {ctx.actor.role!r} may not execute "
                        f"{target_action.name!r}; allowed roles: {list(target_action.allowed_roles)}"
                    )
                target_params = target_action.params.model_validate_json(
                    str(getattr(row, "requested_params_json", "") or "{}")
                )
                target_action.handler(ctx, target_params)

        mod_kwargs: dict[str, Any] = {
            "status": "COMPLETED",
            "resolved_by_actor_id": ctx.actor.actor_id,
        }
        if "resolution_note" in item_fields and hasattr(params, "resolution_note"):
            note_in = str(getattr(params, "resolution_note", "") or "")
            mod_kwargs["resolution_note"] = note_in or getattr(row, "resolution_note", "")
        if "external_ref" in item_fields and hasattr(params, "external_ref"):
            ext_in = str(getattr(params, "external_ref", "") or "")
            mod_kwargs["external_ref"] = ext_in or getattr(row, "external_ref", "")
        if "settled_run_id" in item_fields and hasattr(params, "settled_run_id"):
            mod_kwargs["settled_run_id"] = settled_rid or getattr(row, "settled_run_id", "")
        ctx.modify(row, **mod_kwargs)

    def _reject_item(ctx: Any, params: Any) -> None:
        cur_id = str(getattr(params, pk_field))
        row = ctx.require(item_cls, cur_id)
        _check_approval_resolver(ctx, row)
        _check_sod(ctx, row, force=enforce_sod_on_all_reject)
        _check_assignee(ctx, row)
        _check_not_claimed_by_other(ctx, row)
        cur_status = str(getattr(row, "status", ""))
        if "REJECTED" not in raw_trans.get(cur_status, ()):
            raise InvariantError(
                f"{ot_name}:{cur_id} status={cur_status!r} cannot be rejected",
                code=err_illegal_trans,
            )
        mod_kwargs: dict[str, Any] = {
            "status": "REJECTED",
            "resolved_by_actor_id": ctx.actor.actor_id,
        }
        if "resolution_note" in item_fields and hasattr(params, "resolution_note"):
            note_in = str(getattr(params, "resolution_note", "") or "")
            mod_kwargs["resolution_note"] = (
                note_in if note_in != "" else getattr(row, "resolution_note", "")
            )
        ctx.modify(row, **mod_kwargs)

    def _escalate_item(ctx: Any, params: Any) -> None:
        cur_id = str(getattr(params, pk_field))
        row = ctx.require(item_cls, cur_id)
        _check_assignee(ctx, row)
        _check_not_claimed_by_other(ctx, row)
        cur_status = str(getattr(row, "status", ""))
        if "ESCALATED" not in raw_trans.get(cur_status, ()):
            raise InvariantError(
                f"{ot_name}:{cur_id} status={cur_status!r} cannot be escalated",
                code=err_illegal_trans,
            )
        mod_kwargs: dict[str, Any] = {"status": "ESCALATED"}
        if "resolution_note" in item_fields and hasattr(params, "resolution_note"):
            note_in = str(getattr(params, "resolution_note", "") or "")
            mod_kwargs["resolution_note"] = note_in or getattr(row, "resolution_note", "")
        ctx.modify(row, **mod_kwargs)

    def _sla_breach_item(ctx: Any, params: Any) -> None:
        cur_id = str(getattr(params, pk_field))
        row = ctx.require(item_cls, cur_id)
        cur_status = str(getattr(row, "status", ""))
        if cur_status != "SLA_BREACHED" and "SLA_BREACHED" not in raw_trans.get(
            cur_status, ()
        ):
            raise InvariantError(
                f"{ot_name}:{cur_id} status={cur_status!r} cannot be marked SLA_BREACHED",
                code=err_illegal_trans,
            )
        mod_kwargs: dict[str, Any] = {"status": "SLA_BREACHED"}
        if "resolution_note" in item_fields and hasattr(params, "resolution_note"):
            note_in = str(getattr(params, "resolution_note", "") or "")
            mod_kwargs["resolution_note"] = (
                note_in if note_in != "" else getattr(row, "resolution_note", "")
            )
        ctx.modify(row, **mod_kwargs)

    def _cancel_item(ctx: Any, params: Any) -> None:
        cur_id = str(getattr(params, pk_field))
        row = ctx.require(item_cls, cur_id)
        if (
            ctx.actor.actor_id != getattr(row, "requester_actor_id", "")
            and ctx.actor.role not in eff_cancel_priv
        ):
            raise InvariantError(
                f"actor {ctx.actor.actor_id!r} ({ctx.actor.role!r}) cannot cancel {ot_name}:{cur_id}",
                code=err_cancel_forbidden,
            )
        cur_status = str(getattr(row, "status", ""))
        if cur_status != "CANCELLED" and "CANCELLED" not in raw_trans.get(cur_status, ()):
            raise InvariantError(
                f"{ot_name}:{cur_id} status={cur_status!r} cannot be cancelled",
                code=err_illegal_trans,
            )
        mod_kwargs: dict[str, Any] = {"status": "CANCELLED"}
        if "resolution_note" in item_fields and hasattr(params, "resolution_note"):
            note_in = str(getattr(params, "resolution_note", "") or "")
            mod_kwargs["resolution_note"] = (
                note_in if note_in != "" else getattr(row, "resolution_note", "")
            )
        ctx.modify(row, **mod_kwargs)

    act_map = dict(action_names or {})
    desc_map = dict(action_descriptions or {})
    pmod_map = dict(param_models or {})

    op_specs: list[
        tuple[str, str, type[BaseModel], Any, tuple[str, ...], tuple[str, ...], str]
    ] = [
        (
            "open",
            act_map.get("open", "open_work_item"),
            pmod_map.get("open", OpenWorkItemParams),
            _open_item,
            eff_openers,
            (),
            desc_map.get("open", f"Open a new {ot_name} intent record in the role inbox."),
        ),
        (
            "claim",
            act_map.get("claim", "claim_work_item"),
            pmod_map.get("claim", ClaimWorkItemParams),
            _claim_item,
            eff_resolvers,
            (),
            desc_map.get("claim", f"Atomically claim {ot_name} for exclusive execution."),
        ),
        (
            "complete",
            act_map.get("complete", "complete_work_item"),
            pmod_map.get("complete", CompleteWorkItemParams),
            _complete_item,
            eff_resolvers,
            eff_complete_revert,
            desc_map.get(
                "complete",
                f"Complete {ot_name}; if APPROVAL, enforce SoD and execute target action atomically.",
            ),
        ),
        (
            "reject",
            act_map.get("reject", "reject_work_item"),
            pmod_map.get("reject", RejectWorkItemParams),
            _reject_item,
            eff_resolvers,
            (),
            desc_map.get("reject", f"Reject {ot_name} after enforcing SoD and claim ownership."),
        ),
    ]
    if include_escalate:
        op_specs.append(
            (
                "escalate",
                act_map.get("escalate", "escalate_work_item"),
                pmod_map.get("escalate", EscalateWorkItemParams),
                _escalate_item,
                eff_escalate,
                (),
                desc_map.get("escalate", f"Escalate {ot_name} to ESCALATED awaiting review."),
            )
        )
    if include_sla_breach:
        op_specs.append(
            (
                "sla_breach",
                act_map.get("sla_breach", "mark_work_item_sla_breached"),
                pmod_map.get("sla_breach", MarkWorkItemSlaBreachedParams),
                _sla_breach_item,
                eff_sla,
                (),
                desc_map.get("sla_breach", f"Mark overdue {ot_name} as SLA_BREACHED."),
            )
        )
    if include_cancel:
        op_specs.append(
            (
                "cancel",
                act_map.get("cancel", "cancel_work_item"),
                pmod_map.get("cancel", CancelWorkItemParams),
                _cancel_item,
                eff_cancel,
                (),
                desc_map.get("cancel", f"Cancel {ot_name} by requester or privileged role."),
            )
        )

    for _key, act_name, params_cls, ef_handler, act_allowed, act_revert, desc_txt in op_specs:
        if act_name not in target_spec.edit_functions:
            target_spec.edit_function(
                act_name,
                params_cls,
                description=desc_txt,
                touched_object_types=(ot_name,),
            )(ef_handler)
        if act_name not in target_spec.actions:
            target_spec.declare_action(
                act_name,
                edit_function=act_name,
                allowed_roles=act_allowed,
                revert_roles=act_revert,
                affects_source=False,
                description=desc_txt,
            )

    if update_default_display and item_cls is WorkItem:
        target_spec.update_display(
            {
                "interfaces": {WORK_ITEM_INTERFACE_NAME: "通用角色收件箱工单契约"},
                "objects": {ot_name: "协同工单"},
                "actions": {
                    act_map.get("open", "open_work_item"): "发起协同工单",
                    act_map.get("claim", "claim_work_item"): "认领协同工单",
                    act_map.get("complete", "complete_work_item"): "办结协同工单",
                    act_map.get("reject", "reject_work_item"): "驳回协同工单",
                    **(
                        {act_map.get("escalate", "escalate_work_item"): "升级协同工单"}
                        if include_escalate
                        else {}
                    ),
                    **(
                        {
                            act_map.get(
                                "sla_breach", "mark_work_item_sla_breached"
                            ): "标记工单超时"
                        }
                        if include_sla_breach
                        else {}
                    ),
                    **(
                        {act_map.get("cancel", "cancel_work_item"): "撤销协同工单"}
                        if include_cancel
                        else {}
                    ),
                },
            }
        )

    return target_spec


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
        if WORK_ITEM_INTERFACE_NAME in spec.get_object_type_def(ot_name).interfaces:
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
        tdef = spec.get_object_type_def(cls.__name__)
        ot_name = tdef.name
        fnames = set(cls.model_fields.keys())
        pk_name = tdef.primary_key

        raw_trans = tdef.transitions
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
            str(status_val or "").strip().upper() != "ESCALATED"
            and existing_claimed_by
            and existing_claimed_by != actor.actor_id
            and actor.role not in admin_set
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
                fork_auto = type(autonomy_controller)(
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
        default_accept_note = (
            "核准通过"
            if card_kind == "APPROVAL"
            else ("已受理并落单" if intent_action else "已办结")
        )
        base_comp_params = _build_op_params(
            runtime.spec,
            desc.accept_op,
            id_param=desc.id_param,
            item_id=item_id,
            note_param=desc.note_param,
            note=clean_note or default_accept_note,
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
                    note=clean_note or default_accept_note,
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
    elif "note" in fields:
        params["note"] = note
    if settled_run_id and settled_run_param in fields:
        params[settled_run_param] = settled_run_id
    return params


__all__ = [
    "CancelWorkItemParams",
    "ClaimWorkItemParams",
    "CompleteWorkItemParams",
    "DEFAULT_WORK_ITEM_TRANSITIONS",
    "EscalateWorkItemParams",
    "MarkWorkItemSlaBreachedParams",
    "OpenWorkItemParams",
    "RejectWorkItemParams",
    "WORK_ITEM_INTERFACE",
    "WORK_ITEM_INTERFACE_NAME",
    "WORK_ITEM_OPTIONAL_FIELDS",
    "WORK_ITEM_REQUIRED_FIELDS",
    "RoleInbox",
    "WorkItem",
    "WorkItemDescriptor",
    "WorkItemKind",
    "WorkItemStatus",
    "allowed_work_item_inbox_ops",
    "assert_external_actor_boundary",
    "cascade_settle_escalated_parent",
    "discover_work_item_types",
    "infer_work_item_descriptor",
    "register_work_item_interface",
    "register_work_item_primitives",
    "trace_work_item_external_origin",
    "validate_action_external_origin",
]
