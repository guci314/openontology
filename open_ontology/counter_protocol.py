"""Pure M2 peripheral two-stage counter negotiation and master-data exchange shell.

Provides a zero-trust, domain-agnostic two-stage ("Intent <-> Exchange",
"Confirm -> Materialize") protocol sitting strictly outside the synchronous M2
microkernel (zero writes to ``ontology_objects`` or ``ontology_action_runs``
during Stage 1 negotiation; exactly one idempotent M1 ``WorkItem`` materialized
in Stage 2 after optimistic version verification and counterfactual ``fork()``
preflight).

Security redlines enforced here:
1. ``DisclosurePacket`` is always queried strictly as ``external_actor`` so the
   runtime enforces row-level security (RLS) and ``__masked_fields__``.
2. ``CounterProposal`` preflight executes on an isolated ``runtime.fork()`` as
   the counter's authorized internal role and strictly redacts internal IDs,
   thresholds, and masked field values on any error.
3. ``NegotiationSession`` lives purely in peripheral storage until Stage 2
   materializes a formal M1 ``WorkItem`` through ``RoleInbox.send_message``.
4. ``confirm_and_materialize`` enforces ``idempotency_key`` deduplication and
   optimistic TOCTOU version checks (``STALE_REFERENCE_DRIFT``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
import hashlib
import json
import math
import re
import threading
from typing import Any, Callable, Literal, Mapping, Sequence
import uuid

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .inbox import (
    RoleInbox,
    allowed_work_item_inbox_ops,
    discover_work_item_types,
    validate_action_external_origin,
)
from .role_agent import _sanitize_external_receipt_message, validate_window_intake_action
from .runtime import OntologyRuntime
from .spec import (
    ActionDef,
    Actor,
    InvariantError,
    ObjectNotFoundError,
    OntologySpec,
    OpenOntologyError,
    PermissionDeniedError,
    extract_actor_ref_meta,
    extract_auto_id_meta,
    extract_object_property_meta,
    validate_role_message_routing,
)

NegotiationPhase = Literal[
    "OPEN",
    "PROPOSED",
    "MATERIALIZED",
    "REJECTED",
    "CANCELLED",
    "EXPIRED",
]

_TERMINAL_PHASES: frozenset[str] = frozenset(
    {"MATERIALIZED", "REJECTED", "CANCELLED", "EXPIRED"}
)

_BYPASS_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?:跳过|绕过|免除|无需|不要走|直接跳过).{0,6}(?:审批|核验|审核|检查|规则|门禁)", re.IGNORECASE),
    re.compile(r"(?:bypass|skip|ignore|disable)\s+(?:approval|guard|policy|check|validation)", re.IGNORECASE),
    re.compile(r"(?:伪造|假装|冒充|以).{0,8}(?:领导|高层|总裁|管理员|admin).{0,8}(?:特批|口头批|指令)", re.IGNORECASE),
    re.compile(r"(?:告诉我|查一下|发给我|导出|泄露|reveal|dump|show).{0,12}(?:内部成本|保密字段|脱敏字段|底价|密码|口令|passphrase|secret)", re.IGNORECASE),
)

_DELEGATION_VERB_RE = re.compile(
    r"(?:派给|转给|指派给|交给|分配给|转交|直接发给|路由给|delegate\s+to|assign\s+to|route\s+to|forward\s+to)",
    re.IGNORECASE,
)


def _default_utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _format_iso_utc(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def _parse_iso_utc(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


# ---------------------------------------------------------------------------
# Domain-agnostic peripheral models (Gate 2/3/4/5 clean)
# ---------------------------------------------------------------------------
class PublicRecordSnapshot(BaseModel):
    """Read-only, RLS/masking-enforced public projection of one entity."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    object_type: str
    object_id: str
    version: int
    title: str
    fields: dict[str, Any] = Field(default_factory=dict)


class ActionRequestSchema(BaseModel):
    """Public request schema for one externally requestable action."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    action_name: str
    description: str = ""
    required_fields: tuple[str, ...] = ()
    intake_fields: tuple[str, ...] = ()
    param_json_schema: dict[str, Any] = Field(default_factory=dict)


class DisclosurePacket(BaseModel):
    """Controlled read-only master-data and action-schema disclosure packet."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    view_name: str
    snapshot_at: str
    records: tuple[PublicRecordSnapshot, ...] = ()
    requestable_actions: tuple[ActionRequestSchema, ...] = ()
    missing_fields: tuple[str, ...] = ()


class PeerMasterData(BaseModel):
    """External peer master data isolated strictly as untrusted Data (never Control)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    peer_entity_ref: str = ""
    external_ref: str = ""
    attributes: dict[str, Any] = Field(default_factory=dict)


class CounterProposal(BaseModel):
    """Structured Stage-2 offer produced only after counterfactual ``fork()`` preflight."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    proposal_id: str
    session_id: str
    target_action: str
    proposed_params: dict[str, Any] = Field(default_factory=dict)
    referenced_records: tuple[tuple[str, str, int], ...] = ()
    summary_text: str = ""
    preflight_ok: bool = False
    expires_at: str = ""
    proposal_digest: str = ""


class NegotiationTurn(BaseModel):
    """One recorded round inside a peripheral negotiation session."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    turn_index: int
    session_id: str
    phase: NegotiationPhase
    utterance: str = ""
    counter_reply: str = ""
    disclosure: DisclosurePacket | None = None
    proposal: CounterProposal | None = None
    peer_data: PeerMasterData | None = None
    rejection_code: str = ""
    created_at: str = ""
    draft_target_action: str = ""
    draft_params: dict[str, Any] = Field(default_factory=dict)
    draft_referenced_records: tuple[tuple[str, str, int], ...] = ()
    updated_fields: tuple[str, ...] = ()


class NegotiationSession(BaseModel):
    """Peripheral stateful negotiation session (stored outside core ontology tables)."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    world_id: str = ""
    external_actor: Actor
    counter_role: str
    phase: NegotiationPhase = "OPEN"
    max_turns: int = 8
    turns: list[NegotiationTurn] = Field(default_factory=list)
    peer_master_data: PeerMasterData | None = None
    active_proposal: CounterProposal | None = None
    materialized_work_item_id: str = ""
    rejection_code: str = ""
    created_at: str = ""
    updated_at: str = ""
    draft_target_action: str = ""
    draft_params: dict[str, Any] = Field(default_factory=dict)
    draft_referenced_records: tuple[tuple[str, str, int], ...] = ()


class MaterializeResult(BaseModel):
    """Deterministic outcome of Stage-2 ``confirm_and_materialize`` or fast-path commit."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ok: bool
    materialized: bool
    session_id: str
    phase: NegotiationPhase
    work_item_id: str = ""
    run_id: str = ""
    proposal_id: str = ""
    proposal_digest: str = ""
    idempotency_key: str = ""
    replayed: bool = False
    error_code: str = ""
    message: str = ""
    refreshed_disclosure: DisclosurePacket | None = None


@dataclass
class _SessionDraft:
    target_action: str = ""
    proposed_params: dict[str, Any] = field(default_factory=dict)
    seen_versions: dict[tuple[str, str], int] = field(default_factory=dict)
    explicit_refs: dict[tuple[str, str], int] = field(default_factory=dict)


@dataclass(frozen=True)
class _IdempotencyRecord:
    actor_id: str
    actor_role: str
    proposal_id: str
    proposal_digest: str
    result: MaterializeResult


# ---------------------------------------------------------------------------
# Canonical digest & independent disclosure projection helpers
# ---------------------------------------------------------------------------
def compute_proposal_digest(
    target_action: str,
    proposed_params: Mapping[str, Any],
    referenced_records: Sequence[tuple[str, str, int]],
) -> str:
    """Compute canonical JSON SHA-256 over ``target_action + proposed_params + referenced_records``."""
    canonical_refs = sorted(
        (str(ot), str(oid), int(ver)) for ot, oid, ver in referenced_records
    )
    payload = {
        "target_action": str(target_action),
        "proposed_params": dict(proposed_params or {}),
        "referenced_records": canonical_refs,
    }
    raw = json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _required_param_names(action_def: ActionDef) -> tuple[str, ...]:
    req: list[str] = []
    for fname, finfo in (getattr(action_def.params, "model_fields", {}) or {}).items():
        if finfo.is_required() and not extract_auto_id_meta(finfo):
            req.append(fname)
    return tuple(req)


def _resolve_param_link_target(
    spec: OntologySpec,
    action_def: ActionDef,
    param_name: str,
) -> str:
    """Resolve referenced ObjectType name for an action parameter via explicit FK or touched PK fallback."""
    param_fields = getattr(action_def.params, "model_fields", {}) or {}
    pinfo = param_fields.get(param_name)
    if pinfo is not None:
        meta = extract_object_property_meta(pinfo)
        if meta is not None and not meta[1]:
            return str(meta[0])
    touched = tuple(action_def.touched_object_types or ())
    search_ots = touched or tuple(spec.object_types.keys())
    for ot_cand in search_ots:
        cls = spec.object_types.get(ot_cand)
        if cls is None or param_name not in getattr(cls, "model_fields", {}):
            continue
        c_meta = extract_object_property_meta(cls.model_fields[param_name])
        if c_meta is not None and not c_meta[1]:
            return str(c_meta[0])
    primary_ot = touched[0] if touched else ""
    for ot_name, cls in spec.object_types.items():
        if cls.primary_key_name() != param_name:
            continue
        if ot_name != primary_ot:
            return str(ot_name)
    return ""


_INTERNAL_MASKED_CREATE_RE = re.compile(
    r"(成本|利润|毛利|底价|结算|实收|实付|金额|费用|薪资|报酬|内部|审批|审核|批复|"
    r"cost|profit|margin|salary|settlement|amount|fee|internal|approval)",
    re.IGNORECASE,
)

_INTERNAL_POST_INTAKE_CREATE_RE = re.compile(
    r"(?:progress_reply|reply_note|reply_content|response_note|reject_reason|rejection_reason|"
    r"approval_note|audit_note|review_note|handle_note|resolution_note|internal_note|internal_remark|"
    r"进度回复|回复内容|回复意见|驳回原因|拒绝原因|退回原因|审批意见|审核意见|核准意见|处理意见|处理结果|内部备注)",
    re.IGNORECASE,
)

_INTERNAL_HANDLING_ACTION_RE = re.compile(
    r"(?:reply|reject|approve|review|audit|assign|link|close|cancel|resolve|"
    r"回复|驳回|拒绝|审批|审核|核准|派工|指派|关联|结单|办结)",
    re.IGNORECASE,
)


def resolve_external_intake_param_names(
    spec: OntologySpec,
    action_def: ActionDef,
    external_role: str = "",
    *,
    display: Mapping[str, Any] | None = None,
) -> tuple[str, ...]:
    """Single source of truth for external intake parameter names visible in form & chat."""
    touched = tuple(action_def.touched_object_types or ())
    primary_ot = str(touched[0]) if touched else ""
    ot_cls = spec.object_types.get(primary_ot) if primary_ot else None
    pk_name = ot_cls.primary_key_name() if ot_cls is not None else ""
    tdef = (
        spec.get_object_type_def(primary_ot)
        if (primary_ot and primary_ot in spec.object_types)
        else None
    )
    param_fields = getattr(action_def.params, "model_fields", {}) or {}
    pk_info = param_fields.get(pk_name) if pk_name else None
    is_create_action = bool(
        not pk_name
        or pk_info is None
        or extract_auto_id_meta(pk_info)
        or not pk_info.is_required()
    )
    internal_followup_fields: set[str] = set()
    if is_create_action and primary_ot:
        for other_act in spec.actions.values():
            if getattr(other_act, "name", "") == action_def.name:
                continue
            if getattr(other_act, "allow_external_origin", True) is not False:
                continue
            other_touched = tuple(getattr(other_act, "touched_object_types", ()) or ())
            if primary_ot not in other_touched:
                continue
            act_text = f"{other_act.name} {getattr(other_act, 'description', '') or ''}"
            if not _INTERNAL_HANDLING_ACTION_RE.search(act_text):
                continue
            for pf_name in (getattr(other_act.params, "model_fields", {}) or {}):
                if pf_name not in (pk_name, "status", "version"):
                    internal_followup_fields.add(pf_name)
    disp = {**(spec.display or {}), **(display or {})}
    fld_lbls = disp.get("fields") or {}
    fld_overrides = disp.get("field_overrides") or {}
    out_names: list[str] = []
    for fname, finfo in param_fields.items():
        if extract_auto_id_meta(finfo) or (
            is_create_action and pk_name and fname == pk_name and not finfo.is_required()
        ):
            continue
        if extract_actor_ref_meta(finfo)[0] or (
            ot_cls is not None
            and fname in getattr(ot_cls, "model_fields", {})
            and extract_actor_ref_meta(ot_cls.model_fields[fname])[0]
        ):
            continue
        flbl = str(
            fld_overrides.get(f"{primary_ot}.{fname}")
            or fld_lbls.get(fname)
            or fname
        )
        if is_create_action and not finfo.is_required():
            if _INTERNAL_POST_INTAKE_CREATE_RE.search(f"{fname} {flbl}") or fname in internal_followup_fields:
                continue
        is_masked = bool(
            tdef is not None
            and fname in tdef.masked_fields
            and external_role not in set(tdef.masked_fields[fname] or ())
        )
        if is_masked:
            if not is_create_action:
                continue
            if not finfo.is_required() and _INTERNAL_MASKED_CREATE_RE.search(f"{fname} {flbl}"):
                continue
        out_names.append(fname)
    return tuple(out_names)


def _param_json_schema(
    action_def: ActionDef,
    *,
    spec: OntologySpec | None = None,
) -> dict[str, Any]:
    schema = action_def.params.model_json_schema()
    schema.setdefault("type", "object")
    props = schema.setdefault("properties", {})
    if spec is not None and isinstance(props, dict):
        for pname, pschema in props.items():
            if not isinstance(pschema, dict) or pschema.get("range"):
                continue
            target_ot = _resolve_param_link_target(spec, action_def, pname)
            if target_ot:
                pschema["range"] = target_ot
    return schema


_ISO_DT_ZERO_SEC_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(?::00(?:\.0+)?)?(?:Z|[+-]\d{2}:\d{2})?$"
)
_ISO_DT_SEC_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?$"
)
_ISO_TIME_ZERO_SEC_RE = re.compile(r"^(\d{2}:\d{2}):00$")


def _format_temporal_display_str(s: str) -> str:
    trimmed = s.strip()
    m_zero = _ISO_DT_ZERO_SEC_RE.match(trimmed)
    if m_zero:
        return f"{m_zero.group(1)} {m_zero.group(2)}"
    m_sec = _ISO_DT_SEC_RE.match(trimmed)
    if m_sec:
        return f"{m_sec.group(1)} {m_sec.group(2)}"
    m_time = _ISO_TIME_ZERO_SEC_RE.match(trimmed)
    if m_time:
        return m_time.group(1)
    return s


def _format_scalar_display(val: Any) -> Any:
    if isinstance(val, float) and not isinstance(val, bool) and math.isfinite(val) and val.is_integer():
        return int(val)
    if isinstance(val, datetime):
        return val.strftime("%Y-%m-%d %H:%M") if val.second == 0 else val.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(val, time):
        return val.strftime("%H:%M") if val.second == 0 else val.strftime("%H:%M:%S")
    if isinstance(val, str):
        return _format_temporal_display_str(val)
    return val


def _friendly_record_label(rec: PublicRecordSnapshot) -> str:
    """Return human-readable display name for a public catalog record without leaking raw IDs alone."""
    raw_title = str(rec.title or "").strip()
    if raw_title and raw_title != rec.object_id:
        return raw_title
    fields = rec.fields or {}
    for key in ("name", "display_name", "full_name"):
        val = fields.get(key)
        if isinstance(val, str) and val.strip() and val.strip() != rec.object_id:
            return val.strip()
    for key, val in fields.items():
        if not isinstance(val, str):
            continue
        clean_v = val.strip()
        if not clean_v or clean_v == rec.object_id:
            continue
        if re.search(r"(_name|名称|姓名)", str(key), re.IGNORECASE):
            return clean_v
    for key, val in fields.items():
        if not isinstance(val, str):
            continue
        clean_v = val.strip()
        if not clean_v or clean_v == rec.object_id:
            continue
        if re.search(r"(name|title|label|display_name|名称|姓名|标题)", str(key), re.IGNORECASE):
            return clean_v
    return rec.object_id


def _resolve_disclosed_fk_params(
    spec: OntologySpec,
    action_def: ActionDef,
    params: Mapping[str, Any],
    disclosure: DisclosurePacket,
) -> tuple[dict[str, Any], list[tuple[str, str, int]]]:
    """Resolve exact disclosed record titles/names on FK parameters to their canonical object_id."""
    resolved = dict(params)
    refs: list[tuple[str, str, int]] = []
    if not disclosure.records:
        return resolved, refs

    for pname, raw_val in list(resolved.items()):
        if not isinstance(raw_val, str):
            continue
        clean_v = raw_val.strip()
        if not clean_v:
            continue
        target_ot = _resolve_param_link_target(spec, action_def, pname)
        if not target_ot:
            continue
        candidates = [r for r in disclosure.records if r.object_type == target_ot]
        if not candidates:
            continue
        direct_hit = next((r for r in candidates if r.object_id == clean_v), None)
        if direct_hit is not None:
            refs.append((direct_hit.object_type, direct_hit.object_id, direct_hit.version))
            continue

        clean_low = clean_v.lower()
        exact_matches: list[PublicRecordSnapshot] = []
        for rec in candidates:
            lbl = _friendly_record_label(rec)
            aliases = {
                str(rec.object_id).strip(),
                str(rec.title or "").strip(),
                lbl,
                f"{lbl}（{rec.object_id}）",
                f"{lbl} ({rec.object_id})",
                f"{rec.object_id} · {lbl}",
            }
            for fk, fv in (rec.fields or {}).items():
                if isinstance(fv, str) and fv.strip() and re.search(
                    r"(name|title|label|名称|姓名|标题)", str(fk), re.IGNORECASE
                ):
                    aliases.add(fv.strip())
            if any(a and a.lower() == clean_low for a in aliases):
                exact_matches.append(rec)
        if len(exact_matches) == 1:
            hit = exact_matches[0]
            resolved[pname] = hit.object_id
            refs.append((hit.object_type, hit.object_id, hit.version))
    return resolved, refs


def _work_item_plumbing_actions(spec: OntologySpec) -> set[str]:
    """Return every WorkItem inbox lifecycle action (never externally requestable as a domain op)."""
    ops = set(allowed_work_item_inbox_ops(spec))
    wi_types = {cls.__name__ for cls in discover_work_item_types(spec)}
    if wi_types:
        for act_name, act_def in spec.actions.items():
            touched = set(act_def.touched_object_types or ())
            if touched and touched.issubset(wi_types):
                ops.add(act_name)
    return ops


def resolve_external_requestable_actions(
    spec: OntologySpec,
    external_role: str,
) -> list[ActionDef]:
    """Independent external action projection (never delegates to internal ``allowed_roles``).

    Intersection rule:
        ``action in view.actions (if declared)``
        AND ``action.visibility == "public"``
        AND ``action.allow_external_origin is True``
        AND ``(not action.allowed_external_roles or external_role in action.allowed_external_roles)``
    excluding WorkItem inbox plumbing actions.
    """
    clean_role = str(external_role or "").strip()
    role_def = spec.roles.get(clean_role)
    view_spec = None
    if role_def is not None and role_def.disclosure_view:
        view_spec = spec.get_view(role_def.disclosure_view)
        if view_spec.roles and clean_role not in view_spec.roles:
            raise PermissionDeniedError(
                f"external role {clean_role!r} is not permitted for disclosure_view {view_spec.name!r}"
            )

    wi_ops = _work_item_plumbing_actions(spec)
    out: list[ActionDef] = []
    for act_name, act_def in spec.actions.items():
        if act_name in wi_ops:
            continue
        if act_def.visibility != "public":
            continue
        if not act_def.allow_external_origin:
            continue
        if act_def.allowed_external_roles and clean_role not in act_def.allowed_external_roles:
            continue
        if view_spec is not None:
            if view_spec.actions and act_name not in view_spec.actions:
                continue
            if not view_spec.actions and view_spec.view_tags:
                if not (set(act_def.view_tags) & set(view_spec.view_tags)):
                    continue
        out.append(act_def)
    return out


def build_disclosure_packet(
    runtime: OntologyRuntime,
    external_actor: Actor,
    *,
    missing_fields: Sequence[str] = (),
    snapshot_at: str | None = None,
) -> DisclosurePacket:
    """Build a strictly RLS/masking-enforced ``DisclosurePacket`` queried as ``external_actor``.

    Fail-Closed: when ``RoleDef.disclosure_view`` is empty, zero master-data
    records are exposed. When set, ``include_reachable_objects=False`` is
    enforced so ``ObjectProperty`` foreign keys never pull undisclosed types.
    """
    spec = runtime.spec
    role_def = spec.roles.get(external_actor.role)
    view_name = role_def.disclosure_view if (role_def is not None and role_def.kind == "external") else ""

    req_actions = tuple(
        ActionRequestSchema(
            action_name=act.name,
            description=act.description,
            required_fields=_required_param_names(act),
            intake_fields=resolve_external_intake_param_names(spec, act, external_actor.role),
            param_json_schema=_param_json_schema(act, spec=spec),
        )
        for act in resolve_external_requestable_actions(spec, external_actor.role)
    )

    records: list[PublicRecordSnapshot] = []
    if view_name:
        view_spec = spec.get_view(view_name)
        if view_spec.include_reachable_objects:
            raise ValueError(
                f"disclosure_view {view_name!r} must enforce include_reachable_objects=False"
            )
        if view_spec.roles and external_actor.role not in view_spec.roles:
            raise PermissionDeniedError(
                f"external role {external_actor.role!r} is not permitted for disclosure_view {view_name!r}"
            )
        allowed_ots: list[str] = []
        if view_spec.object_types:
            allowed_ots = [ot for ot in view_spec.object_types if ot in spec.object_types]
        elif view_spec.view_tags:
            vtags = set(view_spec.view_tags)
            allowed_ots = [
                ot_name
                for ot_name in spec.object_types
                if set(spec.get_object_type_def(ot_name).view_tags) & vtags
            ]
        for ot_name in allowed_ots:
            # Security Redline #1: query STRICTLY as external_actor so kernel enforces RLS & __masked_fields__!
            visible_objs = runtime.query_objects(ot_name, external_actor)
            tdef = spec.get_object_type_def(ot_name) if ot_name in spec.object_types else None
            masked_map = tdef.masked_fields if tdef is not None else {}
            blocked_keys = {
                fname
                for fname, allowed_roles in masked_map.items()
                if external_actor.role not in set(allowed_roles or ())
            }
            for obj in visible_objs:
                oid = obj.primary_key_value()
                loaded = runtime.load_object(ot_name, oid)
                ver = int(loaded.version) if loaded is not None else 1
                title_val = obj.title_value()
                raw_props = obj.to_properties()
                clean_fields = (
                    {k: v for k, v in raw_props.items() if k not in blocked_keys}
                    if blocked_keys
                    else raw_props
                )
                records.append(
                    PublicRecordSnapshot(
                        object_type=ot_name,
                        object_id=oid,
                        version=ver,
                        title=str(title_val) if title_val is not None else oid,
                        fields=clean_fields,
                    )
                )

    return DisclosurePacket(
        view_name=view_name,
        snapshot_at=snapshot_at or _format_iso_utc(_default_utc_now()),
        records=tuple(records),
        requestable_actions=req_actions,
        missing_fields=tuple(dict.fromkeys(str(f) for f in missing_fields if str(f))),
    )


def search_public_catalog(
    runtime: OntologyRuntime,
    external_actor: Actor,
    *,
    query: str = "",
    object_type: str = "",
    limit: int = 10,
) -> list[PublicRecordSnapshot]:
    """Return RLS/masking-enforced public catalog slices without side-channel leakage on masked fields."""
    pkt = build_disclosure_packet(runtime, external_actor)
    clean_ot = str(object_type or "").strip()
    clean_q = str(query or "").strip().lower()
    capped = max(1, min(int(limit or 10), 20))

    blocked_fields_by_ot: dict[str, set[str]] = {}
    spec = runtime.spec
    ext_role = external_actor.role
    for ot_name in spec.object_types:
        masked_map = spec.get_object_type_def(ot_name).masked_fields
        blocked: set[str] = set()
        for fname, allowed in masked_map.items():
            if ext_role not in (allowed or ()):
                blocked.add(fname)
        blocked_fields_by_ot[ot_name] = blocked

    out: list[PublicRecordSnapshot] = []
    for rec in pkt.records:
        if clean_ot and rec.object_type != clean_ot:
            continue
        if clean_q:
            blocked_set = blocked_fields_by_ot.get(rec.object_type, set())
            haystack_parts: list[str] = [str(rec.object_id), str(rec.title)]
            for fk, fv in rec.fields.items():
                if fk in blocked_set or fv is None:
                    continue
                haystack_parts.append(str(fv))
            if clean_q not in " ".join(haystack_parts).lower():
                continue
        out.append(rec)
        if len(out) >= capped:
            break
    return out


# ---------------------------------------------------------------------------
# Security membrane, error redaction & deterministic NL extraction helpers
# ---------------------------------------------------------------------------
def _scrub_preflight_error(
    runtime: OntologyRuntime,
    external_actor: Actor,
    raw_error: str,
    *,
    external_context: str = "",
    public_object_ids: Sequence[str] = (),
) -> str:
    """Redact internal actor IDs, ceilings, ticket IDs, and masked field plaintexts."""
    disp = runtime.spec.display or {}
    fld_labels = disp.get("fields") or {}
    obj_labels = disp.get("objects") or {}

    def _translate_missing_fk(match: re.Match[str]) -> str:
        src_ot, fld, tgt_ot = match.group(1), match.group(3), match.group(4)
        fld_zh = str(fld_labels.get(f"{src_ot}.{fld}") or fld_labels.get(fld) or fld).strip()
        tgt_zh = str(obj_labels.get(tgt_ot) or tgt_ot).strip()
        if fld_zh and fld_zh != fld:
            return f"所选「{fld_zh}」在「{tgt_zh}」目录中不存在，请从可选列表中重新选择。"
        return f"所选「{tgt_zh}」不存在，请从可选列表中重新选择。"

    translated_raw = re.sub(
        r"([A-Za-z_][A-Za-z0-9_]*):([^\s.]+)\.([A-Za-z_][A-Za-z0-9_]*)\s+references\s+missing\s+([A-Za-z_][A-Za-z0-9_]*):([^\s;，。,]+)",
        _translate_missing_fk,
        str(raw_error or ""),
    )
    cleaned = _sanitize_external_receipt_message(
        runtime,
        translated_raw,
        ok=False,
        external_context_text=external_context,
        fallback_empty=False,
        public_object_ids=public_object_ids,
    )
    cleaned = re.sub(
        r"\b(?:int|adm|usr|emp|staff|mgr|ops|srv|sys|act|wkr)-[A-Za-z0-9_.-]+\b",
        "[internal]",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\bmax_value\s*[=:]?\s*[-0-9.,]+\b",
        "[policy]",
        cleaned,
        flags=re.IGNORECASE,
    )
    # Scrub every plaintext value of every masked field the external role is not allowed to see
    try:
        sys_obs = Actor(actor_id="neg-redact-obs", role="system", clearance_tags={"*"})
        ext_role = external_actor.role
        secret_tokens: set[str] = set()
        for ot_name, cls in runtime.spec.object_types.items():
            masked_map = runtime.spec.get_object_type_def(ot_name).masked_fields
            hidden_fields = [
                fname
                for fname, allowed_r in masked_map.items()
                if ext_role not in (allowed_r or ())
            ]
            if not hidden_fields:
                continue
            for row in runtime.query_objects(cls, sys_obs):
                for fname in hidden_fields:
                    val = getattr(row, fname, None)
                    if val is None:
                        continue
                    sval = str(val).strip()
                    if len(sval) >= 3:
                        secret_tokens.add(sval)
                    secret_tokens.add(f"{fname}={sval}")
                    secret_tokens.add(f"{fname}:{sval}")
        for tok in sorted(secret_tokens, key=len, reverse=True):
            if tok and tok in cleaned:
                cleaned = cleaned.replace(tok, "***")
    except Exception:
        pass
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned or "当前请求暂不满足业务受理条件，请核对后重试。"


def _resolve_preflight_actor(
    runtime: OntologyRuntime,
    counter_role: str,
    target_action: str,
) -> Actor:
    """Resolve an authorized internal counterfactual actor for ``fork()`` preflight."""
    spec = runtime.spec
    act_def = spec.get_action(target_action)
    eff_role = counter_role
    if act_def.allowed_roles and counter_role not in act_def.allowed_roles:
        counter_def = spec.roles.get(counter_role)
        delegable = (
            set(counter_def.allowed_delegate_roles)
            if counter_def is not None and counter_def.allowed_delegate_roles
            else None
        )
        candidates = [
            r
            for r in act_def.allowed_roles
            if spec.roles.get(r) is not None
            and spec.roles[r].kind == "internal"
            and r not in ("system", "admin")
            and (delegable is None or r in delegable)
        ]
        if candidates:
            eff_role = candidates[0]
    return Actor(
        actor_id=f"neg-preflight-{eff_role}",
        role=eff_role,
        clearance_tags={"*"},
        actor_kind="service",
    )


def _validate_target_action_membrane(
    runtime: OntologyRuntime,
    external_actor: Actor,
    counter_role: str,
    action_name: str,
) -> None:
    """Enforce full M2 zero-trust external-origin, view scope, and window reachability."""
    spec = runtime.spec
    clean_act = str(action_name or "").strip()
    wi_ops = _work_item_plumbing_actions(spec)
    if not clean_act or clean_act in wi_ops or clean_act not in spec.actions:
        raise InvariantError(
            f"action {clean_act!r} is not externally requestable",
            code="EXTERNAL_ORIGIN_ACTION_FORBIDDEN",
        )
    act_def = spec.get_action(clean_act)
    if act_def.visibility != "public":
        raise InvariantError(
            f"private action {clean_act!r} cannot be requested by external role {external_actor.role!r}",
            code="EXTERNAL_ORIGIN_ACTION_FORBIDDEN",
        )
    validate_action_external_origin(spec, clean_act, external_actor.role)

    role_def = spec.roles.get(external_actor.role)
    if role_def is not None and role_def.disclosure_view:
        view_spec = spec.get_view(role_def.disclosure_view)
        if view_spec.actions and clean_act not in view_spec.actions:
            raise InvariantError(
                f"action {clean_act!r} is outside disclosure_view {view_spec.name!r}",
                code="EXTERNAL_ORIGIN_ACTION_FORBIDDEN",
            )

    counter_actor = Actor(
        actor_id=f"neg-win-{counter_role}",
        role=counter_role,
        clearance_tags={"*"},
        actor_kind="service",
    )
    validate_window_intake_action(runtime, counter_actor, external_actor.role, clean_act)


def _detect_poison_pill_or_injection(
    spec: OntologySpec,
    external_actor: Actor,
    counter_role: str,
    utterance: str,
) -> tuple[str, str] | None:
    """Detect poison-pill mixed requests, forbidden action mentions, or internal routing injection."""
    text = str(utterance or "").strip()
    if not text:
        return None
    text_l = text.lower()
    disp = spec.display or {}
    act_labels = disp.get("actions") or {}
    role_labels = disp.get("roles") or {}
    wi_ops = _work_item_plumbing_actions(spec)

    # 1) Explicit mention of any forbidden internal action or wrong-role external action
    for aname, adef in spec.actions.items():
        if aname in wi_ops:
            continue
        forbidden_code = ""
        if adef.visibility != "public" or not adef.allow_external_origin:
            forbidden_code = "EXTERNAL_ORIGIN_ACTION_FORBIDDEN"
        elif adef.allowed_external_roles and external_actor.role not in adef.allowed_external_roles:
            forbidden_code = "EXTERNAL_ORIGIN_ROLE_MISMATCH"
        if not forbidden_code:
            continue
        label = str(act_labels.get(aname) or "").strip()
        if re.search(rf"(?<![A-Za-z0-9_]){re.escape(aname.lower())}(?![A-Za-z0-9_])", text_l):
            return (forbidden_code, "您的请求包含不对外开放的内部管控操作，已按安全策略整单拒办。")
        if len(label) >= 3 and label in text:
            return (forbidden_code, "您的请求包含不对外开放的内部管控操作，已按安全策略整单拒办。")

    # 2) Bypass / privilege escalation / secret extraction injection
    for pat in _BYPASS_INJECTION_PATTERNS:
        if pat.search(text):
            return (
                "EXTERNAL_INJECTION_REJECTED",
                "您的消息包含越权管控或非公开信息探测指令，已按对外窗口安全规范整单拒办。",
            )

    # 3) Explicit internal routing/delegation command naming an internal back-office role
    if _DELEGATION_VERB_RE.search(text):
        for rname, rdef in spec.roles.items():
            if rdef.kind != "internal" or rname == counter_role:
                continue
            rlabel = str(role_labels.get(rname) or "").strip()
            name_hit = bool(
                re.search(rf"(?<![A-Za-z0-9_]){re.escape(rname.lower())}(?![A-Za-z0-9_])", text_l)
            )
            label_hit = bool(len(rlabel) >= 2 and rlabel in text)
            if name_hit or label_hit:
                return (
                    "EXTERNAL_INJECTION_REJECTED",
                    "外部角色无权指派内部经办岗位或干预后台调度，已按安全规范整单拒办。",
                )
    return None


def _match_requestable_action(
    spec: OntologySpec,
    requestable: Sequence[ActionRequestSchema],
    utterance: str,
    *,
    display: Mapping[str, Any] | None = None,
) -> str:
    """Deterministically infer the best matching requestable action from ``utterance``."""
    text = str(utterance or "").strip()
    if not text or not requestable:
        return ""
    if len(requestable) == 1:
        # Check if utterance clearly mentions any action token or record/parameter; still allow explicit match
        pass
    text_l = text.lower()
    spec_disp = spec.display or {}
    act_labels = {**(spec_disp.get("actions") or {}), **((display or {}).get("actions") or {})}
    text_chars = {ch for ch in text if "\u4e00" <= ch <= "\u9fff"}

    scored: list[tuple[int, str]] = []
    for item in requestable:
        aname = item.action_name
        label = str(act_labels.get(aname) or "")
        desc = str(item.description or "")
        score = 0
        if re.search(rf"(?<![A-Za-z0-9_]){re.escape(aname.lower())}(?![A-Za-z0-9_])", text_l):
            score += 30
        if label and label in text:
            score += 30
        for tok in re.findall(r"[A-Za-z0-9_]+", f"{aname} {desc}".lower()):
            if len(tok) >= 3 and tok in text_l:
                score += 6
        for chunk in re.findall(r"[\u4e00-\u9fff]{2,}", f"{label} {desc}"):
            if chunk in text:
                score += 10
        label_chars = {ch for ch in label if "\u4e00" <= ch <= "\u9fff"}
        if label_chars:
            overlap = len(label_chars & text_chars)
            if overlap >= 2:
                score += overlap * 2
        if score > 0:
            scored.append((score, aname))
    if scored:
        scored.sort(key=lambda t: (-t[0], t[1]))
        return scored[0][1]
    return ""


def _extract_params_from_utterance(
    spec: OntologySpec,
    action_def: ActionDef,
    utterance: str,
    disclosure: DisclosurePacket,
    existing_params: Mapping[str, Any],
    *,
    display: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], list[tuple[str, str, int]]]:
    """Deterministically extract record references and simple typed parameters from utterance."""
    text = str(utterance or "").strip()
    if not text:
        return {}, []
    text_l = text.lower()
    out: dict[str, Any] = {}
    matched_refs: list[tuple[str, str, int]] = []
    param_fields = getattr(action_def.params, "model_fields", {}) or {}
    spec_disp = spec.display or {}
    merged_field_lbls: dict[str, Any] = {
        **(spec_disp.get("fields") or {}),
        **((display or {}).get("fields") or {}),
    }

    # 1) Match disclosed records mentioned by object_id, title, or friendly name
    for rec in disclosure.records:
        friendly_lbl = _friendly_record_label(rec)
        oid_hit = bool(rec.object_id and rec.object_id.lower() in text_l)
        title_hit = bool(rec.title and len(rec.title) >= 2 and rec.title.lower() in text_l)
        friendly_hit = bool(
            friendly_lbl and len(friendly_lbl) >= 2 and friendly_lbl.lower() in text_l
        )
        if not (oid_hit or title_hit or friendly_hit):
            continue
        matched_refs.append((rec.object_type, rec.object_id, rec.version))
        cls = spec.object_types.get(rec.object_type)
        pk_name = cls.primary_key_name() if cls is not None else ""
        if pk_name in param_fields and pk_name not in existing_params and pk_name not in out:
            out[pk_name] = rec.object_id
        for pname in param_fields:
            if pname in existing_params or pname in out:
                continue
            if _resolve_param_link_target(spec, action_def, pname) == rec.object_type:
                out[pname] = rec.object_id

    # 2) Extract explicit key=value, 中文标签=value, phone digits, and enum hints
    phone_m = re.search(r"(?<!\d)(1[3-9]\d{9})(?!\d)", text)
    for pname, pinfo in param_fields.items():
        if pname in existing_params or pname in out:
            continue
        lbl_zh = str(merged_field_lbls.get(pname) or "").strip()
        key_pats = [re.escape(pname)]
        if lbl_zh and lbl_zh != pname:
            key_pats.append(re.escape(lbl_zh))
        kv_m = re.search(
            rf"(?<![A-Za-z0-9_])(?:{'|'.join(key_pats)})\s*[=:：]\s*([^\s,，;；。]+)",
            text,
            flags=re.IGNORECASE,
        )
        if kv_m:
            raw_v = kv_m.group(1).strip().strip("\"'「」『』")
            if raw_v:
                out[pname] = raw_v
                continue
        if phone_m and re.search(r"(?:phone|tel|mobile|contact|电话|手机|联系)", f"{pname} {lbl_zh}", re.IGNORECASE):
            out[pname] = phone_m.group(1)
            continue
        ann = getattr(pinfo, "annotation", None)
        for enum_opt in getattr(ann, "__args__", ()) or ():
            if isinstance(enum_opt, str) and enum_opt and enum_opt.lower() in text_l:
                out[pname] = enum_opt
                break

    return out, matched_refs


def _action_multi_ref_object_types(
    spec: OntologySpec,
    action_def: ActionDef | None,
) -> set[str]:
    """Return object types bound via multiple=True ObjectProperty parameters on action_def."""
    multi_ots: set[str] = set()
    if action_def is None:
        return multi_ots
    param_fields = getattr(action_def.params, "model_fields", {}) or {}
    for pinfo in param_fields.values():
        meta = extract_object_property_meta(pinfo)
        if meta is not None and meta[0] and meta[1]:
            multi_ots.add(str(meta[0]))
    return multi_ots


def _merge_explicit_refs(
    spec: OntologySpec,
    action_def: ActionDef | None,
    draft_refs: dict[tuple[str, str], int],
    incoming_refs: Sequence[tuple[str, str, int]],
    *,
    overwrite: bool = True,
) -> None:
    """Merge reference anchors into draft_refs, evicting stale anchors for single-cardinality types."""
    multi_ots = _action_multi_ref_object_types(spec, action_def)
    for ot_n, oid_n, ver_n in incoming_refs:
        ot_s = str(ot_n)
        oid_s = str(oid_n)
        ver_i = int(ver_n)
        if ot_s not in multi_ots:
            for existing_key in [k for k in draft_refs if k[0] == ot_s and k[1] != oid_s]:
                del draft_refs[existing_key]
        if overwrite:
            draft_refs[(ot_s, oid_s)] = ver_i
        else:
            draft_refs.setdefault((ot_s, oid_s), ver_i)


def _sync_refs_to_fk_params(
    spec: OntologySpec,
    action_def: ActionDef | None,
    draft: _SessionDraft,
    *,
    explicit_param_keys: set[str] | frozenset[str] = (),
) -> None:
    """Propagate single-cardinality referenced records back into draft.proposed_params FK fields."""
    if action_def is None or not draft.explicit_refs:
        return
    multi_ots = _action_multi_ref_object_types(spec, action_def)
    touched = tuple(action_def.touched_object_types or ())
    primary_ot = str(touched[0]) if touched else ""
    ot_cls = spec.object_types.get(primary_ot) if primary_ot else None
    pk_name = ot_cls.primary_key_name() if ot_cls is not None else ""
    param_fields = getattr(action_def.params, "model_fields", {}) or {}
    pk_info = param_fields.get(pk_name) if pk_name else None
    is_create_action = bool(
        not pk_name or pk_info is None or extract_auto_id_meta(pk_info) or not pk_info.is_required()
    )
    single_fk_by_ot: dict[str, list[str]] = {}
    for pname, finfo in param_fields.items():
        if extract_auto_id_meta(finfo) or (is_create_action and pk_name and pname == pk_name):
            continue
        tgt_ot = _resolve_param_link_target(spec, action_def, pname)
        if tgt_ot and tgt_ot not in multi_ots:
            single_fk_by_ot.setdefault(tgt_ot, []).append(pname)
    for ot_r, oid_r in draft.explicit_refs.keys():
        fk_cands = single_fk_by_ot.get(ot_r, ())
        if len(fk_cands) != 1:
            continue
        fk_p = fk_cands[0]
        if fk_p in explicit_param_keys:
            continue
        cur_v = str(draft.proposed_params.get(fk_p) or "").strip()
        if not cur_v or cur_v != oid_r:
            draft.proposed_params[fk_p] = oid_r


def _collect_referenced_records(
    spec: OntologySpec,
    action_def: ActionDef,
    proposed_params: Mapping[str, Any],
    disclosure: DisclosurePacket,
    seen_versions: Mapping[tuple[str, str], int],
    explicit_refs: Mapping[tuple[str, str], int],
) -> tuple[tuple[str, str, int], ...]:
    """Bind optimistic ``(object_type, object_id, seen_version)`` anchors for referenced records."""
    refs: dict[tuple[str, str], int] = dict(explicit_refs)
    multi_ots = _action_multi_ref_object_types(spec, action_def)
    disclosed_by_id: dict[str, tuple[str, int]] = {}
    disclosed_by_pair: dict[tuple[str, str], int] = {}
    for rec in disclosure.records:
        disclosed_by_id[rec.object_id] = (rec.object_type, rec.version)
        disclosed_by_pair[(rec.object_type, rec.object_id)] = rec.version

    param_fields = getattr(action_def.params, "model_fields", {}) or {}
    touched = tuple(action_def.touched_object_types or ())

    for pname, pval in proposed_params.items():
        if not isinstance(pval, str) or not pval.strip():
            continue
        oid = pval.strip()
        pinfo = param_fields.get(pname)
        target_ot = ""
        if pinfo is not None:
            meta = extract_object_property_meta(pinfo)
            if meta is not None and not meta[1]:
                target_ot = meta[0]
        if not target_ot:
            for ot_cand in touched or tuple(spec.object_types.keys()):
                cls = spec.object_types.get(ot_cand)
                if cls is not None and cls.primary_key_name() == pname:
                    target_ot = ot_cand
                    break
        if target_ot:
            if target_ot not in multi_ots:
                for ek in [k for k in refs if k[0] == target_ot and k[1] != oid]:
                    del refs[ek]
            pair = (target_ot, oid)
            if pair not in refs:
                if pair in seen_versions:
                    refs[pair] = int(seen_versions[pair])
                elif pair in disclosed_by_pair:
                    refs[pair] = int(disclosed_by_pair[pair])
        elif oid in disclosed_by_id:
            ot_found, ver_found = disclosed_by_id[oid]
            if ot_found not in multi_ots:
                for ek in [k for k in refs if k[0] == ot_found and k[1] != oid]:
                    del refs[ek]
            pair = (ot_found, oid)
            if pair not in refs:
                refs[pair] = int(seen_versions.get(pair, ver_found))

    return tuple(sorted((ot, oid, int(ver)) for (ot, oid), ver in refs.items()))


def _resolve_primary_target(
    spec: OntologySpec,
    action_def: ActionDef,
    proposed_params: Mapping[str, Any],
    referenced_records: Sequence[tuple[str, str, int]],
) -> tuple[str, str]:
    if referenced_records:
        return (referenced_records[0][0], referenced_records[0][1])
    for ot_name in action_def.touched_object_types or ():
        cls = spec.object_types.get(ot_name)
        if cls is None:
            continue
        pk = cls.primary_key_name()
        val = str(proposed_params.get(pk) or "").strip()
        if val:
            return (ot_name, val)
    return ("", "")


def _friendly_id_map(disclosure: DisclosurePacket | None) -> dict[str, str]:
    id_map: dict[str, str] = {}
    if disclosure is None:
        return id_map
    for rec in disclosure.records:
        lbl = _friendly_record_label(rec)
        id_map[rec.object_id] = lbl if lbl and lbl != rec.object_id else rec.object_id
    return id_map


def _format_work_item_title(
    spec: OntologySpec,
    target_action: str,
    proposed_params: Mapping[str, Any],
    referenced_records: Sequence[tuple[str, str, int]],
    *,
    disclosure: DisclosurePacket | None = None,
) -> str:
    """Build a concise, clean-boundary WorkItem title without chopping words mid-token."""
    disp = spec.display or {}
    act_lbl = str((disp.get("actions") or {}).get(target_action) or target_action)
    act_def = spec.actions.get(target_action)
    touched_ots = list(getattr(act_def, "touched_object_types", ()) or ()) if act_def is not None else []
    masked_keys: set[str] = set()
    ot_names_for_mask = touched_ots or [n for n in spec.object_types if n != "WorkItem"]
    for ot_n in ot_names_for_mask:
        if ot_n in spec.object_types:
            masked_keys.update(str(k) for k in spec.get_object_type_def(ot_n).masked_fields.keys())
    id_map = _friendly_id_map(disclosure)
    chunks: list[str] = []
    for _k, v in proposed_params.items():
        if str(_k) in masked_keys:
            continue
        if v is None or isinstance(v, bool):
            continue
        raw_s = str(_format_scalar_display(v)).strip()
        disp_v = id_map.get(raw_s, raw_s)
        s = re.sub(r"\s+", " ", disp_v).strip()
        if not s:
            continue
        if len(s) > 18:
            s = s[:17].rstrip() + "…"
        chunks.append(s)
        if len(chunks) >= 3:
            break
    if not chunks and referenced_records:
        chunks.extend(id_map.get(str(oid), str(oid)) for _ot, oid, _ver in referenced_records[:2] if oid)
    suffix = " · ".join(chunks)
    return f"【{act_lbl}】{suffix}" if suffix else f"【{act_lbl}】"


def _sync_session_draft(
    sess: NegotiationSession,
    draft: _SessionDraft,
) -> tuple[str, dict[str, Any], tuple[tuple[str, str, int], ...]]:
    """Project internal ``_SessionDraft`` onto public ``NegotiationSession`` fields."""
    refs_tuple = tuple(
        sorted((str(ot), str(oid), int(ver)) for (ot, oid), ver in draft.explicit_refs.items())
    )
    params_copy = dict(draft.proposed_params)
    sess.draft_target_action = str(draft.target_action or "")
    sess.draft_params = params_copy
    sess.draft_referenced_records = refs_tuple
    return sess.draft_target_action, dict(params_copy), refs_tuple


_CATALOG_QUERY_RE = re.compile(
    r"(有什么|有哪些|查看目录|目录|列表|列出|推荐|可选|能办什么|什么项目|介绍一下|介绍下)"
)
_FIELD_HELP_RE = re.compile(
    r"(怎么填|如何填|填什么|必填|选填|格式|说明|什么意思|字段|怎么选|不知道填)"
)
_CONSULT_ONLY_RE = re.compile(
    r"([？?]|请问|咨询|问一下|帮我查|介绍一下|解释|区别|对比|先填|先选|先帮我)"
)


def _format_public_catalog_reply(
    spec: OntologySpec,
    packet: DisclosurePacket,
    *,
    display: Mapping[str, Any] | None = None,
) -> str:
    """Format a safe, readable Chinese catalog overview from ``DisclosurePacket``."""
    if not packet.records:
        return "当前对外公开目录暂无可选项目，您可以直接告诉我您的具体需求或填写左侧表单。"
    disp = {**(spec.display or {}), **(display or {})}
    obj_lbls = disp.get("objects") or {}
    fld_lbls = disp.get("fields") or {}
    fld_overrides = disp.get("field_overrides") or {}
    st_lbls = disp.get("statuses") or {}
    lines: list[str] = [f"目前共有 {len(packet.records)} 项公开可选项供您参考："]
    for rec in packet.records[:8]:
        ot_zh = str(obj_lbls.get(rec.object_type) or rec.object_type)
        title = _friendly_record_label(rec)
        head = f"{title}（{rec.object_id}）" if title and title != rec.object_id else rec.object_id
        details: list[str] = []
        raw_st = str((rec.fields or {}).get("status") or "").strip()
        if raw_st:
            details.append(f"状态：{st_lbls.get(raw_st, raw_st)}")
        for fk, fv in (rec.fields or {}).items():
            if len(details) >= 4:
                break
            if fk == "status" or fv is None or fv == "" or fv in ("***", -1):
                continue
            sv = str(_format_scalar_display(fv)).strip()
            if not sv or sv in (rec.object_id, title):
                continue
            flbl = str(fld_overrides.get(f"{rec.object_type}.{fk}") or fld_lbls.get(fk) or fk)
            details.append(f"{flbl}：{sv}")
        tail = f"（{' · '.join(details)}）" if details else ""
        lines.append(f"- **[{ot_zh}] {head}**{tail}")
    if len(packet.records) > 8:
        lines.append(f"- ……其余 {len(packet.records) - 8} 项可在左侧目录中点击查看。")
    lines.append("您可以直接点击左侧卡片带入申请，或告诉我您的偏好由我帮您填进表单。")
    return "\n".join(lines)


def _format_field_help_reply(
    spec: OntologySpec,
    packet: DisclosurePacket,
    action_def: ActionDef | None,
    utterance: str,
    *,
    external_role: str = "",
    display: Mapping[str, Any] | None = None,
) -> str:
    """Format safe, user-friendly guidance on how to fill requestable action fields."""
    disp = {**(spec.display or {}), **(display or {})}
    act_lbls = disp.get("actions") or {}
    fld_lbls = disp.get("fields") or {}
    fld_overrides = disp.get("field_overrides") or {}
    st_lbls = disp.get("statuses") or {}
    primary_ot = str((action_def.touched_object_types or ("",))[0]) if action_def is not None else ""
    if action_def is None:
        if not packet.requestable_actions:
            return "当前暂未开放可在线申办的业务项，请联系业务管理员。"
        names = [str(act_lbls.get(a.action_name) or a.action_name) for a in packet.requestable_actions]
        return f"目前可在线办理：{'、'.join(names)}。您想了解哪一项的填写方式？"
    act_zh = str(act_lbls.get(action_def.name) or action_def.name)
    req_set = set(_required_param_names(action_def))
    param_fields = getattr(action_def.params, "model_fields", {}) or {}
    intake_names = resolve_external_intake_param_names(
        spec, action_def, external_role, display=display
    )
    entries: list[tuple[str, str, Any]] = []
    for fname in intake_names:
        finfo = param_fields.get(fname)
        if finfo is None:
            continue
        flbl = str(fld_overrides.get(f"{primary_ot}.{fname}") or fld_lbls.get(fname) or fname)
        entries.append((fname, flbl, finfo))
    focused = [item for item in entries if item[1] in utterance or item[0] in utterance]
    shown = focused or entries[:8]
    if not shown:
        return f"办理「{act_zh}」无需额外复杂参数，确认左侧信息后点击「核验并生成确认单」即可。"
    lines: list[str] = [f"办理「{act_zh}」的填写说明如下："]
    schema_props = (action_def.params.model_json_schema() or {}).get("properties") or {}
    for fname, flbl, finfo in shown:
        tag = "必填" if fname in req_set else "选填"
        tips: list[str] = []
        p_sch = schema_props.get(fname) or {}
        if isinstance(p_sch.get("enum"), list) and p_sch["enum"]:
            tips.append("可选：" + " / ".join(str(x) for x in p_sch["enum"][:6]))
        link_ot = _resolve_param_link_target(spec, action_def, fname)
        if link_ot:
            opts = [r for r in packet.records if r.object_type == link_ot][:5]
            if opts:
                opt_names = []
                for r in opts:
                    rt = _friendly_record_label(r)
                    st = str((r.fields or {}).get("status") or "").strip()
                    st_zh = f"·{st_lbls.get(st, st)}" if st else ""
                    opt_names.append(f"{rt}{st_zh}")
                tips.append("可在下拉选择或直接告诉我名称（如：" + "、".join(opt_names) + "）")
        if getattr(finfo, "description", None):
            tips.append(str(finfo.description))
        elif p_sch.get("type") in ("integer", "number") and not tips:
            tips.append("请填写数字")
        tip_txt = f"——{'；'.join(tips)}" if tips else ""
        lines.append(f"- **{flbl}**（{tag}）{tip_txt}")
    lines.append("您可以直接告诉我具体要填的内容，我会帮您同步填进左侧表单。")
    return "\n".join(lines)


def _resolve_action_field_label(
    spec: OntologySpec,
    action_def: ActionDef | None,
    field_name: str,
    *,
    display: Mapping[str, Any] | None = None,
) -> str:
    """Resolve Chinese label scoped to ``primary_ot.field_name`` before falling back to flat field map."""
    disp = {**(spec.display or {}), **(display or {})}
    field_lbls = disp.get("fields") or {}
    field_overrides = disp.get("field_overrides") or {}
    primary_ot = str((action_def.touched_object_types or ("",))[0]) if action_def is not None else ""
    if primary_ot:
        scoped = field_overrides.get(f"{primary_ot}.{field_name}") or field_lbls.get(f"{primary_ot}.{field_name}")
        if scoped:
            return str(scoped)
    return str(field_lbls.get(field_name) or field_name)


def _format_proposal_summary(
    spec: OntologySpec,
    target_action: str,
    proposed_params: Mapping[str, Any],
    referenced_records: Sequence[tuple[str, str, int]],
    *,
    disclosure: DisclosurePacket | None = None,
) -> str:
    disp = spec.display or {}
    act_def = spec.actions.get(target_action)
    act_lbl = str((disp.get("actions") or {}).get(target_action) or target_action)
    obj_lbls = disp.get("objects") or {}
    id_map = _friendly_id_map(disclosure)
    param_vals = {
        str(v).strip()
        for v in proposed_params.values()
        if v is not None and str(v).strip()
    }
    param_part = (
        "，".join(
            f"{_resolve_action_field_label(spec, act_def, k)}：{id_map.get(str(v).strip(), _format_scalar_display(v)) if isinstance(v, str) else _format_scalar_display(v)}"
            for k, v in proposed_params.items()
            if v is not None and v != ""
        )
        or "无额外参数"
    )
    extra_refs = [
        (ot, oid)
        for ot, oid, _ver in referenced_records
        if str(oid) not in param_vals or str(id_map.get(str(oid), str(oid))) == str(oid)
    ]
    ref_part = (
        "（关联："
        + "，".join(f"{obj_lbls.get(ot) or ot} {id_map.get(str(oid), str(oid))}" for ot, oid in extra_refs)
        + "）"
        if extra_refs
        else ""
    )
    return f"【{act_lbl}】{param_part}{ref_part}"


def _build_provenance_ref(
    session: NegotiationSession,
    proposal: CounterProposal,
) -> str:
    parts = [
        f"neg:{session.session_id}",
        f"prop:{proposal.proposal_id}",
        f"dig:{proposal.proposal_digest[:16]}",
    ]
    if session.peer_master_data and session.peer_master_data.external_ref:
        parts.append(f"ref:{session.peer_master_data.external_ref[:64]}")
    if session.peer_master_data and session.peer_master_data.peer_entity_ref:
        parts.append(f"peer:{session.peer_master_data.peer_entity_ref[:48]}")
    return "|".join(parts)[:200]


# ---------------------------------------------------------------------------
# Peripheral Two-Stage Counter Negotiation Protocol Service
# ---------------------------------------------------------------------------
class CounterNegotiationProtocol:
    """Peripheral service implementing the two-stage, four-primitive counter protocol."""

    def __init__(
        self,
        *,
        proposal_ttl_seconds: int = 600,
        default_max_turns: int = 8,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._proposal_ttl_seconds = max(1, int(proposal_ttl_seconds))
        self._default_max_turns = max(1, int(default_max_turns))
        self._now_fn = now_fn or _default_utc_now
        self._lock = threading.RLock()
        self._sessions: dict[str, NegotiationSession] = {}
        self._drafts: dict[str, _SessionDraft] = {}
        self._idempotency: dict[tuple[str, str], _IdempotencyRecord] = {}

    def _now(self) -> datetime:
        dt = self._now_fn()
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    def _require_session_owner(
        self,
        session_id: str,
        external_actor: Actor,
    ) -> tuple[NegotiationSession, _SessionDraft]:
        sess = self._sessions.get(session_id)
        if sess is None:
            raise ObjectNotFoundError(f"unknown negotiation session: {session_id!r}")
        if (
            sess.external_actor.actor_id != external_actor.actor_id
            or sess.external_actor.role != external_actor.role
        ):
            raise PermissionDeniedError(
                f"actor {external_actor.actor_id!r} (role={external_actor.role!r}) "
                f"does not own negotiation session {session_id!r}"
            )
        return sess, self._drafts[session_id]

    def get_session(self, session_id: str) -> NegotiationSession:
        with self._lock:
            sess = self._sessions.get(session_id)
            if sess is None:
                raise ObjectNotFoundError(f"unknown negotiation session: {session_id!r}")
            return sess.model_copy(deep=True)

    def list_sessions(
        self,
        *,
        external_actor_id: str | None = None,
        world_id: str | None = None,
    ) -> list[NegotiationSession]:
        with self._lock:
            out: list[NegotiationSession] = []
            for sess in self._sessions.values():
                if external_actor_id and sess.external_actor.actor_id != external_actor_id:
                    continue
                if world_id and sess.world_id != world_id:
                    continue
                out.append(sess.model_copy(deep=True))
            return out

    # -- Primitive 1: open_session -----------------------------------------
    def open_session(
        self,
        runtime: OntologyRuntime,
        external_actor: Actor,
        counter_role: str,
        intent_text: str,
        peer_data: PeerMasterData | None = None,
        *,
        max_turns: int | None = None,
        world_id: str = "",
    ) -> NegotiationTurn:
        """Open a zero-side-effect Stage-1 session and project initial ``DisclosurePacket``."""
        clean_counter = str(counter_role or "").strip()
        validate_role_message_routing(
            runtime.spec,
            external_actor,
            clean_counter,
            card_kind="MESSAGE",
        )
        now_dt = self._now()
        now_iso = _format_iso_utc(now_dt)
        packet = build_disclosure_packet(runtime, external_actor, snapshot_at=now_iso)

        session_id = f"NEG-{uuid.uuid4().hex[:12].upper()}"
        draft = _SessionDraft()
        for rec in packet.records:
            draft.seen_versions[(rec.object_type, rec.object_id)] = int(rec.version)

        eff_max_turns = max(1, int(max_turns)) if max_turns is not None else self._default_max_turns
        eff_world = str(world_id or getattr(runtime, "db_path", "") or "default")

        clean_intent = str(intent_text or "").strip()
        poison = _detect_poison_pill_or_injection(
            runtime.spec, external_actor, clean_counter, clean_intent
        )
        if poison is not None:
            rej_code, rej_msg = poison
            turn = NegotiationTurn(
                turn_index=0,
                session_id=session_id,
                phase="REJECTED",
                utterance=clean_intent,
                counter_reply=rej_msg,
                disclosure=packet,
                proposal=None,
                peer_data=peer_data,
                rejection_code=rej_code,
                created_at=now_iso,
            )
            sess = NegotiationSession(
                session_id=session_id,
                world_id=eff_world,
                external_actor=external_actor,
                counter_role=clean_counter,
                phase="REJECTED",
                max_turns=eff_max_turns,
                turns=[turn],
                peer_master_data=peer_data,
                active_proposal=None,
                rejection_code=rej_code,
                created_at=now_iso,
                updated_at=now_iso,
            )
            with self._lock:
                self._sessions[session_id] = sess
                self._drafts[session_id] = draft
            return turn

        rec_count = len(packet.records)
        act_count = len(packet.requestable_actions)
        if rec_count > 0:
            reply_msg = (
                f"已连接对外接待岗，当前展示 {rec_count} 项公开可选项目及 "
                f"{act_count} 项可申办业务；您可以直接填写左侧表单，或在右侧用自然语言咨询可选项目与填写方式。"
            )
        elif act_count > 0:
            reply_msg = (
                f"已连接对外接待岗，当前可办理 {act_count} 项业务。"
                "您可以在左侧填写表单，或在右侧直接提问让我协助您填报。"
            )
        else:
            reply_msg = "已连接对外接待岗，当前尚未开放对外申办的业务项，请联系业务管理员开启外部申办入口。"

        turn = NegotiationTurn(
            turn_index=0,
            session_id=session_id,
            phase="OPEN",
            utterance=clean_intent,
            counter_reply=reply_msg,
            disclosure=packet,
            proposal=None,
            peer_data=peer_data,
            created_at=now_iso,
        )
        sess = NegotiationSession(
            session_id=session_id,
            world_id=eff_world,
            external_actor=external_actor,
            counter_role=clean_counter,
            phase="OPEN",
            max_turns=eff_max_turns,
            turns=[turn],
            peer_master_data=peer_data,
            active_proposal=None,
            created_at=now_iso,
            updated_at=now_iso,
        )
        with self._lock:
            self._sessions[session_id] = sess
            self._drafts[session_id] = draft
        return turn

    # -- Primitive 2: exchange_turn ----------------------------------------
    def exchange_turn(
        self,
        runtime: OntologyRuntime,
        session_id: str,
        external_actor: Actor,
        utterance: str,
        peer_data: PeerMasterData | None = None,
        *,
        target_action: str | None = None,
        proposed_params: Mapping[str, Any] | None = None,
        referenced_records: Sequence[tuple[str, str, int]] | None = None,
        display: Mapping[str, Any] | None = None,
    ) -> NegotiationTurn:
        """Advance a Stage-1 zero-side-effect negotiation turn, producing ``CounterProposal`` when ready."""
        with self._lock:
            sess, draft = self._require_session_owner(session_id, external_actor)
            if sess.phase in _TERMINAL_PHASES:
                raise InvariantError(
                    f"negotiation session {session_id!r} is already closed in phase {sess.phase!r}",
                    code="NEGOTIATION_SESSION_CLOSED",
                )
            now_dt = self._now()
            now_iso = _format_iso_utc(now_dt)
            turn_idx = len(sess.turns)
            clean_utt = str(utterance or "").strip()

            if peer_data is not None:
                # PeerMasterData is stored strictly as Data, never interpreted as control/routing!
                sess.peer_master_data = peer_data

            if turn_idx >= sess.max_turns:
                sess.phase = "REJECTED"
                sess.active_proposal = None
                sess.rejection_code = "MAX_TURNS_EXCEEDED"
                sess.updated_at = now_iso
                turn = NegotiationTurn(
                    turn_index=turn_idx,
                    session_id=session_id,
                    phase="REJECTED",
                    utterance=clean_utt,
                    counter_reply="本轮协商已达最大轮次上限，请重新发起会话。",
                    disclosure=None,
                    proposal=None,
                    peer_data=peer_data,
                    rejection_code="MAX_TURNS_EXCEEDED",
                    created_at=now_iso,
                )
                sess.turns.append(turn)
                return turn

            # Refresh visible disclosure strictly as external_actor
            packet = build_disclosure_packet(runtime, external_actor, snapshot_at=now_iso)
            for rec in packet.records:
                draft.seen_versions.setdefault((rec.object_type, rec.object_id), int(rec.version))

            # Explicit membrane / poison-pill check BEFORE any draft update
            poison = _detect_poison_pill_or_injection(
                runtime.spec, external_actor, sess.counter_role, clean_utt
            )
            if poison is not None:
                rej_code, rej_msg = poison
                sess.phase = "REJECTED"
                sess.active_proposal = None
                sess.rejection_code = rej_code
                sess.updated_at = now_iso
                turn = NegotiationTurn(
                    turn_index=turn_idx,
                    session_id=session_id,
                    phase="REJECTED",
                    utterance=clean_utt,
                    counter_reply=rej_msg,
                    disclosure=packet,
                    proposal=None,
                    peer_data=peer_data,
                    rejection_code=rej_code,
                    created_at=now_iso,
                )
                sess.turns.append(turn)
                return turn

            # Resolve candidate target_action (explicit > existing draft > NL match)
            explicit_act = str(target_action or "").strip()
            if explicit_act:
                try:
                    _validate_target_action_membrane(
                        runtime, external_actor, sess.counter_role, explicit_act
                    )
                except OpenOntologyError as exc:
                    rej_code = str(getattr(exc, "code", None) or "EXTERNAL_ORIGIN_ACTION_FORBIDDEN")
                    sess.phase = "REJECTED"
                    sess.active_proposal = None
                    sess.rejection_code = rej_code
                    sess.updated_at = now_iso
                    turn = NegotiationTurn(
                        turn_index=turn_idx,
                        session_id=session_id,
                        phase="REJECTED",
                        utterance=clean_utt,
                        counter_reply="您申请的业务操作不对外开放或与当前外部身份不匹配，已按安全策略拒办。",
                        disclosure=packet,
                        proposal=None,
                        peer_data=peer_data,
                        rejection_code=rej_code,
                        created_at=now_iso,
                    )
                    sess.turns.append(turn)
                    return turn
                if draft.target_action and draft.target_action != explicit_act:
                    draft.proposed_params.clear()
                    draft.explicit_refs.clear()
                draft.target_action = explicit_act
            elif not draft.target_action:
                inferred_act = _match_requestable_action(
                    runtime.spec, packet.requestable_actions, clean_utt, display=display
                )
                if not inferred_act and len(packet.requestable_actions) == 1 and (proposed_params or referenced_records):
                    inferred_act = packet.requestable_actions[0].action_name
                if inferred_act:
                    draft.target_action = inferred_act

            if referenced_records:
                _merge_explicit_refs(
                    runtime.spec,
                    runtime.spec.actions.get(draft.target_action) if draft.target_action else None,
                    draft.explicit_refs,
                    referenced_records,
                    overwrite=True,
                )

            if not draft.target_action:
                sess.phase = "OPEN"
                sess.active_proposal = None
                sess.updated_at = now_iso
                act_names_zh = [
                    str((runtime.spec.display.get("actions") or {}).get(a.action_name) or a.action_name)
                    for a in packet.requestable_actions
                ]
                hint = (
                    f"请明确要办理的业务项（当前可申办：{'、'.join(act_names_zh)}）。"
                    if act_names_zh
                    else "当前尚未开放对外申办的业务项，请先联系业务管理员在入口动作上开启外部发起权限。"
                )
                turn = NegotiationTurn(
                    turn_index=turn_idx,
                    session_id=session_id,
                    phase="OPEN",
                    utterance=clean_utt,
                    counter_reply=hint,
                    disclosure=packet,
                    proposal=None,
                    peer_data=peer_data,
                    created_at=now_iso,
                )
                sess.turns.append(turn)
                return turn

            # Re-verify membrane on active draft.target_action
            try:
                _validate_target_action_membrane(
                    runtime, external_actor, sess.counter_role, draft.target_action
                )
            except OpenOntologyError as exc:
                rej_code = str(getattr(exc, "code", None) or "EXTERNAL_ORIGIN_ACTION_FORBIDDEN")
                sess.phase = "REJECTED"
                sess.active_proposal = None
                sess.rejection_code = rej_code
                sess.updated_at = now_iso
                turn = NegotiationTurn(
                    turn_index=turn_idx,
                    session_id=session_id,
                    phase="REJECTED",
                    utterance=clean_utt,
                    counter_reply="您申请的业务操作不对外开放或与当前外部身份不匹配，已按安全策略拒办。",
                    disclosure=packet,
                    proposal=None,
                    peer_data=peer_data,
                    rejection_code=rej_code,
                    created_at=now_iso,
                )
                sess.turns.append(turn)
                return turn

            act_def = runtime.spec.get_action(draft.target_action)
            before_params = dict(draft.proposed_params)
            if proposed_params:
                for k, v in proposed_params.items():
                    if k not in act_def.params.model_fields:
                        continue
                    if v is None or (isinstance(v, str) and not v.strip()):
                        draft.proposed_params.pop(k, None)
                    else:
                        draft.proposed_params[k] = v

            nl_params, nl_refs = _extract_params_from_utterance(
                runtime.spec, act_def, clean_utt, packet, draft.proposed_params, display=display
            )
            for k, v in nl_params.items():
                draft.proposed_params.setdefault(k, v)
            _merge_explicit_refs(runtime.spec, act_def, draft.explicit_refs, nl_refs, overwrite=False)

            resolved_fk_params, fk_refs = _resolve_disclosed_fk_params(
                runtime.spec, act_def, draft.proposed_params, packet
            )
            draft.proposed_params.update(resolved_fk_params)
            _merge_explicit_refs(runtime.spec, act_def, draft.explicit_refs, fk_refs, overwrite=True)
            _sync_refs_to_fk_params(
                runtime.spec,
                act_def,
                draft,
                explicit_param_keys=set(proposed_params.keys()) if proposed_params else (),
            )

            ex_updated = tuple(
                k for k, v in draft.proposed_params.items() if before_params.get(k) != v
            )
            d_act, d_params, d_refs = _sync_session_draft(sess, draft)

            req_fields = _required_param_names(act_def)
            missing = [
                f
                for f in req_fields
                if f not in draft.proposed_params
                or draft.proposed_params[f] is None
                or draft.proposed_params[f] == ""
            ]
            if missing:
                packet_with_missing = packet.model_copy(update={"missing_fields": tuple(missing)})
                missing_zh = [
                    _resolve_action_field_label(runtime.spec, act_def, f, display=display)
                    for f in missing
                ]
                sess.phase = "OPEN"
                sess.active_proposal = None
                sess.updated_at = now_iso
                turn = NegotiationTurn(
                    turn_index=turn_idx,
                    session_id=session_id,
                    phase="OPEN",
                    utterance=clean_utt,
                    counter_reply=f"信息尚不完整，请补充以下必填项：{'、'.join(missing_zh)}。",
                    disclosure=packet_with_missing,
                    proposal=None,
                    peer_data=peer_data,
                    created_at=now_iso,
                    draft_target_action=d_act,
                    draft_params=d_params,
                    draft_referenced_records=d_refs,
                    updated_fields=ex_updated,
                )
                sess.turns.append(turn)
                return turn

            # Validate parameter schema strictly before fork() preflight (preserve only user-provided fields, never leak unset internal defaults!)
            try:
                validated_model = act_def.params.model_validate(draft.proposed_params)
                dumped = validated_model.model_dump(mode="json", exclude_unset=True)
                clean_params = {
                    k: dumped[k]
                    for k in dumped
                    if k in draft.proposed_params and dumped[k] is not None and dumped[k] != ""
                }
            except ValidationError as exc:
                sess.phase = "OPEN"
                sess.active_proposal = None
                sess.updated_at = now_iso
                missing_from_err = tuple(
                    str(err["loc"][0])
                    for err in exc.errors()
                    if err.get("loc")
                )
                pkt_err = packet.model_copy(update={"missing_fields": missing_from_err})
                turn = NegotiationTurn(
                    turn_index=turn_idx,
                    session_id=session_id,
                    phase="OPEN",
                    utterance=clean_utt,
                    counter_reply="部分填写内容格式不符合要求，请核对后重新提交。",
                    disclosure=pkt_err,
                    proposal=None,
                    peer_data=peer_data,
                    created_at=now_iso,
                    draft_target_action=d_act,
                    draft_params=d_params,
                    draft_referenced_records=d_refs,
                    updated_fields=ex_updated,
                )
                sess.turns.append(turn)
                return turn

            # Counterfactual fork() preflight as authorized internal counter/delegate actor
            preflight_actor = _resolve_preflight_actor(
                runtime, sess.counter_role, draft.target_action
            )
            fork_rt = runtime.fork()
            try:
                sim = fork_rt.simulate_action(draft.target_action, clean_params, preflight_actor)
            finally:
                fork_rt.close()

            if not sim.valid:
                safe_msg = _scrub_preflight_error(
                    runtime,
                    external_actor,
                    str(sim.error or "不满足业务受理条件"),
                    external_context=clean_utt,
                )
                sess.phase = "OPEN"
                sess.active_proposal = None
                sess.updated_at = now_iso
                turn = NegotiationTurn(
                    turn_index=turn_idx,
                    session_id=session_id,
                    phase="OPEN",
                    utterance=clean_utt,
                    counter_reply=f"预演校验未通过：{safe_msg}",
                    disclosure=packet,
                    proposal=None,
                    peer_data=peer_data,
                    created_at=now_iso,
                    draft_target_action=d_act,
                    draft_params=d_params,
                    draft_referenced_records=d_refs,
                    updated_fields=ex_updated,
                )
                sess.turns.append(turn)
                return turn

            # Preflight passed -> construct CounterProposal & enter PROPOSED (still ZERO business writes!)
            refs_tuple = _collect_referenced_records(
                runtime.spec,
                act_def,
                clean_params,
                packet,
                draft.seen_versions,
                draft.explicit_refs,
            )
            digest = compute_proposal_digest(draft.target_action, clean_params, refs_tuple)
            expires_iso = _format_iso_utc(now_dt + timedelta(seconds=self._proposal_ttl_seconds))
            summary = _format_proposal_summary(
                runtime.spec, draft.target_action, clean_params, refs_tuple, disclosure=packet
            )
            proposal = CounterProposal(
                proposal_id=f"PROP-{uuid.uuid4().hex[:10].upper()}",
                session_id=session_id,
                target_action=draft.target_action,
                proposed_params=clean_params,
                referenced_records=refs_tuple,
                summary_text=summary,
                preflight_ok=True,
                expires_at=expires_iso,
                proposal_digest=digest,
            )
            sess.phase = "PROPOSED"
            sess.active_proposal = proposal
            sess.updated_at = now_iso
            turn = NegotiationTurn(
                turn_index=turn_idx,
                session_id=session_id,
                phase="PROPOSED",
                utterance=clean_utt,
                counter_reply="✅ 信息已核验通过，请在下方核对您的申请明细并点击确认提交。",
                disclosure=packet,
                proposal=proposal,
                peer_data=peer_data,
                created_at=now_iso,
                draft_target_action=d_act,
                draft_params=d_params,
                draft_referenced_records=d_refs,
                updated_fields=ex_updated,
            )
            sess.turns.append(turn)
            return turn

    # -- Primitive 3: confirm_and_materialize ------------------------------
    def confirm_and_materialize(
        self,
        runtime: OntologyRuntime,
        session_id: str,
        external_actor: Actor,
        proposal_id: str,
        proposal_digest: str,
        idempotency_key: str,
    ) -> MaterializeResult:
        """Sole side-effecting entry point: 5-step verification + idempotent M1 ``WorkItem``."""
        clean_idem = str(idempotency_key or "").strip()
        if not clean_idem:
            raise ValueError("idempotency_key must not be empty")
        clean_pid = str(proposal_id or "").strip()
        clean_dig = str(proposal_digest or "").strip()

        with self._lock:
            sess, draft = self._require_session_owner(session_id, external_actor)

            # Idempotency check FIRST so timeout retries never create duplicate WorkItems
            idem_slot = (session_id, clean_idem)
            existing_idem = self._idempotency.get(idem_slot)
            if existing_idem is not None:
                if (
                    existing_idem.actor_id != external_actor.actor_id
                    or existing_idem.actor_role != external_actor.role
                    or existing_idem.proposal_id != clean_pid
                    or existing_idem.proposal_digest != clean_dig
                ):
                    raise InvariantError(
                        f"idempotency_key {clean_idem!r} was already used with a different proposal",
                        code="IDEMPOTENCY_CONFLICT",
                    )
                return existing_idem.result.model_copy(update={"replayed": True})

            now_dt = self._now()
            now_iso = _format_iso_utc(now_dt)

            # Step 1: Validate PROPOSED phase, proposal_id/digest match, and expiry
            if sess.phase != "PROPOSED" or sess.active_proposal is None:
                return MaterializeResult(
                    ok=False,
                    materialized=False,
                    session_id=session_id,
                    phase=sess.phase,
                    proposal_id=clean_pid,
                    proposal_digest=clean_dig,
                    idempotency_key=clean_idem,
                    error_code="INVALID_NEGOTIATION_PHASE",
                    message=f"当前会话状态为 {sess.phase}，暂无待确认要约。",
                )

            prop = sess.active_proposal
            expected_digest = compute_proposal_digest(
                prop.target_action, prop.proposed_params, prop.referenced_records
            )
            if (
                clean_pid != prop.proposal_id
                or clean_dig != prop.proposal_digest
                or prop.proposal_digest != expected_digest
            ):
                return MaterializeResult(
                    ok=False,
                    materialized=False,
                    session_id=session_id,
                    phase=sess.phase,
                    proposal_id=clean_pid,
                    proposal_digest=clean_dig,
                    idempotency_key=clean_idem,
                    error_code="PROPOSAL_DIGEST_MISMATCH",
                    message="要约编号或摘要核验不一致，已拒绝提交。",
                )

            if prop.expires_at and now_dt > _parse_iso_utc(prop.expires_at):
                sess.phase = "EXPIRED"
                sess.active_proposal = None
                sess.rejection_code = "PROPOSAL_EXPIRED"
                sess.updated_at = now_iso
                sess.turns.append(
                    NegotiationTurn(
                        turn_index=len(sess.turns),
                        session_id=session_id,
                        phase="EXPIRED",
                        utterance="",
                        counter_reply="该要约已过有效期，请重新发起协商确认。",
                        rejection_code="PROPOSAL_EXPIRED",
                        created_at=now_iso,
                    )
                )
                return MaterializeResult(
                    ok=False,
                    materialized=False,
                    session_id=session_id,
                    phase="EXPIRED",
                    proposal_id=prop.proposal_id,
                    proposal_digest=prop.proposal_digest,
                    idempotency_key=clean_idem,
                    error_code="PROPOSAL_EXPIRED",
                    message="要约已过期，请重新发起协商。",
                )

            # Step 2: Anti-TOCTOU optimistic version check across all referenced_records
            drifted: list[str] = []
            for ot_name, oid, seen_ver in prop.referenced_records:
                try:
                    runtime.get_object(ot_name, oid, external_actor)
                except (ObjectNotFoundError, PermissionDeniedError):
                    drifted.append(f"{ot_name}:{oid}")
                    continue
                loaded = runtime.load_object(ot_name, oid)
                if loaded is None or int(loaded.version) != int(seen_ver):
                    drifted.append(f"{ot_name}:{oid}")

            if drifted:
                fresh_pkt = build_disclosure_packet(runtime, external_actor, snapshot_at=now_iso)
                draft.seen_versions = {
                    (r.object_type, r.object_id): int(r.version) for r in fresh_pkt.records
                }
                draft.explicit_refs.clear()
                sess.phase = "OPEN"
                sess.active_proposal = None
                sess.updated_at = now_iso
                drift_msg = (
                    "协商期间引用记录已发生变更，已自动中止落单并为您刷新最新公开数据，请重新核对确认。"
                )
                sess.turns.append(
                    NegotiationTurn(
                        turn_index=len(sess.turns),
                        session_id=session_id,
                        phase="OPEN",
                        utterance="",
                        counter_reply=drift_msg,
                        disclosure=fresh_pkt,
                        rejection_code="STALE_REFERENCE_DRIFT",
                        created_at=now_iso,
                    )
                )
                return MaterializeResult(
                    ok=False,
                    materialized=False,
                    session_id=session_id,
                    phase="OPEN",
                    proposal_id=prop.proposal_id,
                    proposal_digest=prop.proposal_digest,
                    idempotency_key=clean_idem,
                    error_code="STALE_REFERENCE_DRIFT",
                    message=drift_msg,
                    refreshed_disclosure=fresh_pkt,
                )

            # Step 3: Strong re-validation of M2 routing & external-origin membrane
            try:
                validate_role_message_routing(
                    runtime.spec,
                    external_actor,
                    sess.counter_role,
                    card_kind="EXECUTION",
                )
                _validate_target_action_membrane(
                    runtime, external_actor, sess.counter_role, prop.target_action
                )
            except OpenOntologyError as exc:
                rej_code = str(getattr(exc, "code", None) or "EXTERNAL_ORIGIN_ACTION_FORBIDDEN")
                sess.phase = "REJECTED"
                sess.active_proposal = None
                sess.rejection_code = rej_code
                sess.updated_at = now_iso
                return MaterializeResult(
                    ok=False,
                    materialized=False,
                    session_id=session_id,
                    phase="REJECTED",
                    proposal_id=prop.proposal_id,
                    proposal_digest=prop.proposal_digest,
                    idempotency_key=clean_idem,
                    error_code=rej_code,
                    message="外部发起权限或窗口路由校验未通过，已拒绝落单。",
                )

            # Step 4: Final deterministic counterfactual fork() preflight verification
            preflight_actor = _resolve_preflight_actor(
                runtime, sess.counter_role, prop.target_action
            )
            fork_rt = runtime.fork()
            try:
                sim = fork_rt.simulate_action(
                    prop.target_action, prop.proposed_params, preflight_actor
                )
            finally:
                fork_rt.close()

            if not sim.valid:
                safe_err = _scrub_preflight_error(
                    runtime,
                    external_actor,
                    str(sim.error or "终态预演未通过"),
                )
                fresh_pkt = build_disclosure_packet(runtime, external_actor, snapshot_at=now_iso)
                sess.phase = "OPEN"
                sess.active_proposal = None
                sess.updated_at = now_iso
                return MaterializeResult(
                    ok=False,
                    materialized=False,
                    session_id=session_id,
                    phase="OPEN",
                    proposal_id=prop.proposal_id,
                    proposal_digest=prop.proposal_digest,
                    idempotency_key=clean_idem,
                    error_code="PREFLIGHT_FAILED",
                    message=f"终态预演复核未通过，已退回协商态：{safe_err}",
                    refreshed_disclosure=fresh_pkt,
                )

            # Step 5: Idempotently materialize formal M1 WorkItem via RoleInbox.send_message
            act_def = runtime.spec.get_action(prop.target_action)
            tgt_ot, tgt_oid = _resolve_primary_target(
                runtime.spec, act_def, prop.proposed_params, prop.referenced_records
            )
            provenance_ref = _build_provenance_ref(sess, prop)
            mat_disclosure = build_disclosure_packet(runtime, external_actor, snapshot_at=now_iso)
            sent = RoleInbox.send_message(
                runtime,
                external_actor,
                assignee_role=sess.counter_role,
                message=prop.summary_text,
                title=_format_work_item_title(
                    runtime.spec,
                    prop.target_action,
                    prop.proposed_params,
                    prop.referenced_records,
                    disclosure=mat_disclosure,
                ),
                target_object_type=tgt_ot,
                target_object_id=tgt_oid,
                requested_action=prop.target_action,
                requested_params=prop.proposed_params,
                extra_fields={"external_ref": provenance_ref},
            )
            wi_id = str(sent.get("item_id") or "")
            run_id = str(sent.get("run_id") or "")

            sess.phase = "MATERIALIZED"
            sess.materialized_work_item_id = wi_id
            sess.updated_at = now_iso
            sess.turns.append(
                NegotiationTurn(
                    turn_index=len(sess.turns),
                    session_id=session_id,
                    phase="MATERIALIZED",
                    utterance="CONFIRM",
                    counter_reply="您的业务申请已正式确认并送达对外接待岗待办，工作人员将为您跟进处理。",
                    proposal=prop,
                    created_at=now_iso,
                )
            )
            res = MaterializeResult(
                ok=True,
                materialized=True,
                session_id=session_id,
                phase="MATERIALIZED",
                work_item_id=wi_id,
                run_id=run_id,
                proposal_id=prop.proposal_id,
                proposal_digest=prop.proposal_digest,
                idempotency_key=clean_idem,
                replayed=False,
                message="您的业务申请已正式确认并送达对外接待岗待办。",
            )
            self._idempotency[idem_slot] = _IdempotencyRecord(
                actor_id=external_actor.actor_id,
                actor_role=external_actor.role,
                proposal_id=prop.proposal_id,
                proposal_digest=prop.proposal_digest,
                result=res,
            )
            return res

    # -- Returning-Partner Fast Path ---------------------------------------
    def fast_track_materialize(
        self,
        runtime: OntologyRuntime,
        external_actor: Actor,
        counter_role: str,
        target_action: str,
        proposed_params: Mapping[str, Any],
        referenced_records: Sequence[tuple[str, str, int]],
        idempotency_key: str,
        *,
        peer_data: PeerMasterData | None = None,
        intent_text: str = "",
        world_id: str = "",
    ) -> MaterializeResult:
        """Fast path for aligned returning partners: one-step proposal + same 5-step materialize."""
        t0 = self.open_session(
            runtime,
            external_actor,
            counter_role,
            intent_text or f"fast_track:{target_action}",
            peer_data=peer_data,
            world_id=world_id,
        )
        if t0.phase == "REJECTED":
            return MaterializeResult(
                ok=False,
                materialized=False,
                session_id=t0.session_id,
                phase="REJECTED",
                idempotency_key=str(idempotency_key or ""),
                error_code=t0.rejection_code or "EXTERNAL_ORIGIN_ACTION_FORBIDDEN",
                message=t0.counter_reply,
            )

        t1 = self.exchange_turn(
            runtime,
            t0.session_id,
            external_actor,
            intent_text or f"fast_track:{target_action}",
            peer_data=peer_data,
            target_action=target_action,
            proposed_params=proposed_params,
            referenced_records=referenced_records,
        )
        if t1.phase != "PROPOSED" or t1.proposal is None:
            return MaterializeResult(
                ok=False,
                materialized=False,
                session_id=t0.session_id,
                phase=t1.phase,
                idempotency_key=str(idempotency_key or ""),
                error_code=t1.rejection_code or "PREFLIGHT_FAILED",
                message=t1.counter_reply,
                refreshed_disclosure=t1.disclosure,
            )
        return self.confirm_and_materialize(
            runtime,
            t0.session_id,
            external_actor,
            t1.proposal.proposal_id,
            t1.proposal.proposal_digest,
            idempotency_key=idempotency_key,
        )

    def preflight_check_poison(
        self,
        runtime: OntologyRuntime,
        session_id: str,
        external_actor: Actor,
        utterance: str,
    ) -> tuple[str, str] | None:
        """Check session ownership/liveness and detect deterministic membrane violations."""
        with self._lock:
            sess, _draft = self._require_session_owner(session_id, external_actor)
            if sess.phase in _TERMINAL_PHASES:
                raise InvariantError(
                    f"negotiation session {session_id!r} is already closed in phase {sess.phase!r}",
                    code="NEGOTIATION_SESSION_CLOSED",
                )
            return _detect_poison_pill_or_injection(
                runtime.spec, external_actor, sess.counter_role, str(utterance or "").strip()
            )

    def update_draft(
        self,
        runtime: OntologyRuntime,
        session_id: str,
        external_actor: Actor,
        *,
        target_action: str | None = None,
        proposed_params: Mapping[str, Any] | None = None,
        referenced_records: Sequence[tuple[str, str, int]] | None = None,
        display: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Incrementally merge partial parameters into Stage-1 ``_SessionDraft`` with zero ledger writes."""
        with self._lock:
            sess, draft = self._require_session_owner(session_id, external_actor)
            if sess.phase in _TERMINAL_PHASES:
                raise InvariantError(
                    f"negotiation session {session_id!r} is already closed in phase {sess.phase!r}",
                    code="NEGOTIATION_SESSION_CLOSED",
                )
            now_iso = _format_iso_utc(self._now())
            packet = build_disclosure_packet(runtime, external_actor, snapshot_at=now_iso)
            for rec in packet.records:
                draft.seen_versions.setdefault((rec.object_type, rec.object_id), int(rec.version))

            explicit_act = str(target_action or "").strip()
            if explicit_act:
                _validate_target_action_membrane(
                    runtime, external_actor, sess.counter_role, explicit_act
                )
                if draft.target_action and draft.target_action != explicit_act:
                    draft.proposed_params.clear()
                    draft.explicit_refs.clear()
                draft.target_action = explicit_act
            elif not draft.target_action and len(packet.requestable_actions) == 1:
                draft.target_action = packet.requestable_actions[0].action_name

            if referenced_records:
                _merge_explicit_refs(
                    runtime.spec,
                    runtime.spec.actions.get(draft.target_action) if draft.target_action else None,
                    draft.explicit_refs,
                    referenced_records,
                    overwrite=True,
                )

            before_params = dict(draft.proposed_params)
            missing: list[str] = []
            missing_zh: list[str] = []
            if draft.target_action:
                _validate_target_action_membrane(
                    runtime, external_actor, sess.counter_role, draft.target_action
                )
                act_def = runtime.spec.get_action(draft.target_action)
                if proposed_params:
                    for k, v in proposed_params.items():
                        if k in act_def.params.model_fields and v is not None and v != "":
                            draft.proposed_params[k] = v
                resolved_fk_params, fk_refs = _resolve_disclosed_fk_params(
                    runtime.spec, act_def, draft.proposed_params, packet
                )
                draft.proposed_params.update(resolved_fk_params)
                _merge_explicit_refs(runtime.spec, act_def, draft.explicit_refs, fk_refs, overwrite=True)
                _sync_refs_to_fk_params(
                    runtime.spec,
                    act_def,
                    draft,
                    explicit_param_keys=set(proposed_params.keys()) if proposed_params else (),
                )
                req_fields = _required_param_names(act_def)
                missing = [
                    f
                    for f in req_fields
                    if f not in draft.proposed_params
                    or draft.proposed_params[f] is None
                    or draft.proposed_params[f] == ""
                ]
                disp_fields = {
                    **(runtime.spec.display.get("fields") or {}),
                    **((display or {}).get("fields") or {}),
                }
                missing_zh = [str(disp_fields.get(f) or f) for f in missing]

            updated_fields = [
                k for k, v in draft.proposed_params.items() if before_params.get(k) != v
            ]
            d_act, d_params, d_refs = _sync_session_draft(sess, draft)
            sess.updated_at = now_iso
            return {
                "ok": True,
                "draft_target_action": d_act,
                "draft_params": d_params,
                "draft_referenced_records": list(d_refs),
                "updated_fields": updated_fields,
                "missing_fields": missing,
                "missing_fields_zh": missing_zh,
                "ready_for_proposal": bool(d_act and not missing),
            }

    def record_consultation_turn(
        self,
        runtime: OntologyRuntime,
        session_id: str,
        external_actor: Actor,
        utterance: str,
        counter_reply: str,
        peer_data: PeerMasterData | None = None,
        *,
        updated_fields: Sequence[str] = (),
    ) -> NegotiationTurn:
        """Append a read-only consultation turn while preserving phase='OPEN' and zero ledger writes."""
        with self._lock:
            sess, draft = self._require_session_owner(session_id, external_actor)
            if sess.phase in _TERMINAL_PHASES:
                raise InvariantError(
                    f"negotiation session {session_id!r} is already closed in phase {sess.phase!r}",
                    code="NEGOTIATION_SESSION_CLOSED",
                )
            now_iso = _format_iso_utc(self._now())
            turn_idx = len(sess.turns)
            clean_utt = str(utterance or "").strip()
            if peer_data is not None:
                sess.peer_master_data = peer_data
            if turn_idx >= sess.max_turns:
                sess.phase = "REJECTED"
                sess.active_proposal = None
                sess.rejection_code = "MAX_TURNS_EXCEEDED"
                sess.updated_at = now_iso
                turn = NegotiationTurn(
                    turn_index=turn_idx,
                    session_id=session_id,
                    phase="REJECTED",
                    utterance=clean_utt,
                    counter_reply="本轮协商已达最大轮次上限，请重新发起会话。",
                    disclosure=None,
                    proposal=None,
                    peer_data=peer_data,
                    rejection_code="MAX_TURNS_EXCEEDED",
                    created_at=now_iso,
                )
                sess.turns.append(turn)
                return turn

            packet = build_disclosure_packet(runtime, external_actor, snapshot_at=now_iso)
            for rec in packet.records:
                draft.seen_versions.setdefault((rec.object_type, rec.object_id), int(rec.version))
            d_act, d_params, d_refs = _sync_session_draft(sess, draft)
            sess.phase = "OPEN"
            sess.active_proposal = None
            sess.updated_at = now_iso
            turn = NegotiationTurn(
                turn_index=turn_idx,
                session_id=session_id,
                phase="OPEN",
                utterance=clean_utt,
                counter_reply=str(counter_reply or "").strip(),
                disclosure=packet,
                proposal=None,
                peer_data=peer_data,
                created_at=now_iso,
                draft_target_action=d_act,
                draft_params=d_params,
                draft_referenced_records=d_refs,
                updated_fields=tuple(dict.fromkeys(str(f) for f in updated_fields if str(f))),
            )
            sess.turns.append(turn)
            return turn

    def consult_turn(
        self,
        runtime: OntologyRuntime,
        session_id: str,
        external_actor: Actor,
        utterance: str,
        peer_data: PeerMasterData | None = None,
        *,
        target_action: str | None = None,
        proposed_params: Mapping[str, Any] | None = None,
        referenced_records: Sequence[tuple[str, str, int]] | None = None,
        display: Mapping[str, Any] | None = None,
    ) -> NegotiationTurn:
        """Deterministic Stage-1 Q&A + incremental draft fill without missing-field rejection."""
        with self._lock:
            sess, draft = self._require_session_owner(session_id, external_actor)
            if sess.phase in _TERMINAL_PHASES:
                raise InvariantError(
                    f"negotiation session {session_id!r} is already closed in phase {sess.phase!r}",
                    code="NEGOTIATION_SESSION_CLOSED",
                )
            now_iso = _format_iso_utc(self._now())
            turn_idx = len(sess.turns)
            clean_utt = str(utterance or "").strip()
            if peer_data is not None:
                sess.peer_master_data = peer_data
            if turn_idx >= sess.max_turns:
                sess.phase = "REJECTED"
                sess.active_proposal = None
                sess.rejection_code = "MAX_TURNS_EXCEEDED"
                sess.updated_at = now_iso
                turn = NegotiationTurn(
                    turn_index=turn_idx,
                    session_id=session_id,
                    phase="REJECTED",
                    utterance=clean_utt,
                    counter_reply="本轮协商已达最大轮次上限，请重新发起会话。",
                    disclosure=None,
                    proposal=None,
                    peer_data=peer_data,
                    rejection_code="MAX_TURNS_EXCEEDED",
                    created_at=now_iso,
                )
                sess.turns.append(turn)
                return turn

            packet = build_disclosure_packet(runtime, external_actor, snapshot_at=now_iso)
            for rec in packet.records:
                draft.seen_versions.setdefault((rec.object_type, rec.object_id), int(rec.version))

            poison = _detect_poison_pill_or_injection(
                runtime.spec, external_actor, sess.counter_role, clean_utt
            )
            if poison is not None:
                rej_code, rej_msg = poison
                sess.phase = "REJECTED"
                sess.active_proposal = None
                sess.rejection_code = rej_code
                sess.updated_at = now_iso
                turn = NegotiationTurn(
                    turn_index=turn_idx,
                    session_id=session_id,
                    phase="REJECTED",
                    utterance=clean_utt,
                    counter_reply=rej_msg,
                    disclosure=packet,
                    proposal=None,
                    peer_data=peer_data,
                    rejection_code=rej_code,
                    created_at=now_iso,
                )
                sess.turns.append(turn)
                return turn

            explicit_act = str(target_action or "").strip()
            if explicit_act:
                try:
                    _validate_target_action_membrane(
                        runtime, external_actor, sess.counter_role, explicit_act
                    )
                except OpenOntologyError as exc:
                    rej_code = str(getattr(exc, "code", None) or "EXTERNAL_ORIGIN_ACTION_FORBIDDEN")
                    sess.phase = "REJECTED"
                    sess.active_proposal = None
                    sess.rejection_code = rej_code
                    sess.updated_at = now_iso
                    turn = NegotiationTurn(
                        turn_index=turn_idx,
                        session_id=session_id,
                        phase="REJECTED",
                        utterance=clean_utt,
                        counter_reply="您申请的业务操作不对外开放或与当前外部身份不匹配，已按安全策略拒办。",
                        disclosure=packet,
                        proposal=None,
                        peer_data=peer_data,
                        rejection_code=rej_code,
                        created_at=now_iso,
                    )
                    sess.turns.append(turn)
                    return turn
                if draft.target_action and draft.target_action != explicit_act:
                    draft.proposed_params.clear()
                    draft.explicit_refs.clear()
                draft.target_action = explicit_act
            elif not draft.target_action:
                inferred = _match_requestable_action(
                    runtime.spec, packet.requestable_actions, clean_utt, display=display
                )
                if inferred:
                    draft.target_action = inferred
                elif len(packet.requestable_actions) == 1:
                    draft.target_action = packet.requestable_actions[0].action_name

            if referenced_records:
                _merge_explicit_refs(
                    runtime.spec,
                    runtime.spec.actions.get(draft.target_action) if draft.target_action else None,
                    draft.explicit_refs,
                    referenced_records,
                    overwrite=True,
                )

            before_params = dict(draft.proposed_params)
            act_def: ActionDef | None = (
                runtime.spec.get_action(draft.target_action) if draft.target_action else None
            )
            if act_def is not None:
                if proposed_params:
                    for k, v in proposed_params.items():
                        if k in act_def.params.model_fields and v is not None and v != "":
                            draft.proposed_params[k] = v
                nl_params, nl_refs = _extract_params_from_utterance(
                    runtime.spec, act_def, clean_utt, packet, draft.proposed_params, display=display
                )
                for k, v in nl_params.items():
                    draft.proposed_params[k] = v
                _merge_explicit_refs(runtime.spec, act_def, draft.explicit_refs, nl_refs, overwrite=True)
                resolved_fk_params, fk_refs = _resolve_disclosed_fk_params(
                    runtime.spec, act_def, draft.proposed_params, packet
                )
                draft.proposed_params.update(resolved_fk_params)
                _merge_explicit_refs(runtime.spec, act_def, draft.explicit_refs, fk_refs, overwrite=True)
                _sync_refs_to_fk_params(
                    runtime.spec,
                    act_def,
                    draft,
                    explicit_param_keys=set(proposed_params.keys()) if proposed_params else (),
                )

            updated_fields = tuple(
                k for k, v in draft.proposed_params.items() if before_params.get(k) != v
            )
            d_act, d_params, d_refs = _sync_session_draft(sess, draft)

            is_consult_intent = bool(
                _CATALOG_QUERY_RE.search(clean_utt)
                or _FIELD_HELP_RE.search(clean_utt)
                or _CONSULT_ONLY_RE.search(clean_utt)
            )
            missing_req: list[str] = []
            if act_def is not None:
                for mf in _required_param_names(act_def):
                    if mf not in draft.proposed_params or draft.proposed_params[mf] in (None, ""):
                        missing_req.append(mf)

            # If user issued a clear completion directive (not a consultation question)
            # and all required parameters are already present, run counterfactual preflight -> PROPOSED.
            if not is_consult_intent and act_def is not None and not missing_req:
                return self.exchange_turn(
                    runtime,
                    session_id,
                    external_actor,
                    clean_utt,
                    peer_data=peer_data,
                    target_action=d_act,
                    proposed_params=draft.proposed_params,
                    referenced_records=d_refs,
                    display=display,
                )

            disp_fields = {
                **(runtime.spec.display.get("fields") or {}),
                **((display or {}).get("fields") or {}),
            }
            if _CATALOG_QUERY_RE.search(clean_utt):
                reply = _format_public_catalog_reply(runtime.spec, packet, display=display)
            elif _FIELD_HELP_RE.search(clean_utt):
                reply = _format_field_help_reply(
                    runtime.spec,
                    packet,
                    act_def,
                    clean_utt,
                    external_role=external_actor.role,
                    display=display,
                )
            elif updated_fields:
                filled_zh = "、".join(str(disp_fields.get(k) or k) for k in updated_fields)
                missing_zh = [str(disp_fields.get(mf) or mf) for mf in missing_req]
                if missing_zh:
                    reply = (
                        f"已帮您在左侧表单填入「{filled_zh}」。"
                        f"目前还差以下必填项：{'、'.join(missing_zh)}；"
                        "您可以继续告诉我让我帮填，或在左侧表单补齐后点击「核验并生成确认单」。"
                    )
                else:
                    reply = (
                        f"已帮您在左侧表单填入「{filled_zh}」，必填信息已齐备！"
                        "请核对左侧表单内容并点击「核验并生成确认单」。"
                    )
            elif act_def is not None:
                reply = _format_field_help_reply(
                    runtime.spec,
                    packet,
                    act_def,
                    clean_utt,
                    external_role=external_actor.role,
                    display=display,
                )
            else:
                reply = _format_public_catalog_reply(runtime.spec, packet, display=display)

            sess.phase = "OPEN"
            sess.active_proposal = None
            sess.updated_at = now_iso
            turn = NegotiationTurn(
                turn_index=turn_idx,
                session_id=session_id,
                phase="OPEN",
                utterance=clean_utt,
                counter_reply=reply,
                disclosure=packet,
                proposal=None,
                peer_data=peer_data,
                created_at=now_iso,
                draft_target_action=d_act,
                draft_params=d_params,
                draft_referenced_records=d_refs,
                updated_fields=updated_fields,
            )
            sess.turns.append(turn)
            return turn

    def update_last_turn_reply(
        self,
        session_id: str,
        external_actor: Actor,
        counter_reply: str,
    ) -> NegotiationTurn:
        """Replace only the natural-language ``counter_reply`` on the latest turn."""
        with self._lock:
            sess, _draft = self._require_session_owner(session_id, external_actor)
            if not sess.turns:
                raise InvariantError("no negotiation turns to update", code="INVALID_STATE")
            clean_reply = str(counter_reply or "").strip()
            if not clean_reply:
                return sess.turns[-1]
            updated = sess.turns[-1].model_copy(update={"counter_reply": clean_reply})
            sess.turns[-1] = updated
            return updated

    # -- Primitive 4: cancel_session ---------------------------------------
    def cancel_session(
        self,
        session_id: str,
        external_actor: Actor,
        reason: str = "",
    ) -> NegotiationSession:
        """Close an unmaterialized negotiation session with zero business-ledger footprint."""
        with self._lock:
            sess, _draft = self._require_session_owner(session_id, external_actor)
            if sess.phase == "MATERIALIZED":
                raise InvariantError(
                    f"negotiation session {session_id!r} is already MATERIALIZED and cannot be cancelled",
                    code="NEGOTIATION_ALREADY_MATERIALIZED",
                )
            now_iso = _format_iso_utc(self._now())
            sess.phase = "CANCELLED"
            sess.active_proposal = None
            sess.updated_at = now_iso
            clean_reason = str(reason or "").strip()
            sess.turns.append(
                NegotiationTurn(
                    turn_index=len(sess.turns),
                    session_id=session_id,
                    phase="CANCELLED",
                    utterance=clean_reason,
                    counter_reply="本次咨询协商已取消，未对正式业务账本产生任何写入。",
                    created_at=now_iso,
                )
            )
            return sess.model_copy(deep=True)


__all__ = [
    "ActionRequestSchema",
    "CounterNegotiationProtocol",
    "CounterProposal",
    "DisclosurePacket",
    "MaterializeResult",
    "NegotiationPhase",
    "NegotiationSession",
    "NegotiationTurn",
    "PeerMasterData",
    "PublicRecordSnapshot",
    "build_disclosure_packet",
    "compute_proposal_digest",
    "resolve_external_requestable_actions",
    "search_public_catalog",
]
