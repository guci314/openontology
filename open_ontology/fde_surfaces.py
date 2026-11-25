"""Pure M2 FDE three-participant assembly routes (Org / Role Agents / Software / Gradients).

Strictly decoupled per participant contract:
- Human / Org <-> OrgDirectory
- Role Agents <-> OntologySpec.roles + AutonomyRampController + OntologySqlShell
- External Software <-> DeviceDriverRegistry
- Gradients <-> GradientLedger + Autonomy shadow ledger + runtime runs
"""

from __future__ import annotations

import ast
import re
from typing import Any, Iterable, Literal, Sequence

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from .adapter_prosecutor import (
    ProsecutorAuditRequest,
    list_prosecutor_presets,
    run_prosecutor_audit,
)
from .autonomy import ActionAutonomyRule, AutonomyMode
from .inbox import discover_work_item_types
from .org_authority import OrgMember, OrgUnit
from .role_agent import compile_role_agent_prompt
from .spec import Actor, ObjectNotFoundError, OpenOntologyError
from .sql_shell import OntologySqlShell

__all__ = [
    "create_fde_router",
    "provision_role_agent_instance",
    "render_driver_scaffold",
]


def _not_found(message: str) -> ObjectNotFoundError:
    exc = ObjectNotFoundError(message)
    exc.code = "OBJECT_NOT_FOUND"  # type: ignore[attr-defined]
    return exc

_FDE_TO_DRIVER_STATUS: dict[str, str] = {
    "MOUNTED": "MOUNTED",
    "DRAINING": "DEGRADED",
    "DEGRADED": "DEGRADED",
    "DETACHED": "UNPLUGGED",
    "UNPLUGGED": "UNPLUGGED",
}

_DRIVER_TO_FDE_STATUS: dict[str, str] = {
    "MOUNTED": "MOUNTED",
    "DEGRADED": "DRAINING",
    "UNPLUGGED": "DETACHED",
}


class _OrgUnitPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unit_id: str
    name: str
    parent_id: str | None = None
    unit_kind: str = "department"
    scope_tag: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class _OrgMemberPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str
    display_name: str
    role: str
    unit_id: str
    title: str = ""
    extra_clearance_tags: list[str] = Field(default_factory=list)
    active: bool = True
    participant_kind: Literal["human", "agent", "service"] = "human"


class _OrgSyncDeltaPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    upsert_units: list[_OrgUnitPayload] = Field(default_factory=list)
    upsert_members: list[_OrgMemberPayload] = Field(default_factory=list)
    deactivate_member_ids: list[str] = Field(default_factory=list)
    source: str = "fde_console"


class _SightlineSqlPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str
    sql: str
    actor_id: str | None = None
    clearance_tags: list[str] | None = None


class _SoftwareStatusPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["MOUNTED", "DRAINING", "DETACHED", "DEGRADED", "UNPLUGGED"]


class _FdeWorkersTickPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_rounds: int = 3
    worker_id: str | None = None


class _PromptPreviewPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str
    actor_id: str | None = None
    display_name: str = ""
    clearance_tags: list[str] | None = None
    initial_mode: AutonomyMode = "SHADOW"
    max_value: float | None = None
    custom_instructions: str = ""


class _ProvisionAgentPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str
    actor_id: str | None = None
    display_name: str = ""
    clearance_tags: list[str] | None = None
    initial_mode: AutonomyMode = "SHADOW"
    max_value: float | None = None
    custom_instructions: str = ""
    execution_engine: Literal["deterministic", "llm_assisted"] = "deterministic"
    sync_to_org_directory: bool = False
    unit_id: str = ""
    worker_id: str | None = None


class _WorkerTogglePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


class _DriverScaffoldPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: str
    system_name: str = ""
    kind: str = "rest_api"
    endpoint: str = "https://external-system.example.internal/api"
    owned_object_types: list[str] = Field(default_factory=list)
    shared_object_types: list[str] = Field(default_factory=list)
    handled_actions: list[str] = Field(default_factory=list)
    allow_source_revert: bool = False


def _safe_single_line(value: Any, *, fallback: str = "") -> str:
    cleaned = " ".join(str(value or "").replace('"""', "'''").split())
    return cleaned or fallback


def _slug_identifier(raw: str, *, fallback: str = "external_system") -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", str(raw or "").lower()).strip("_") or fallback
    if slug[0].isdigit():
        slug = f"sys_{slug}"
    return slug


def _suggest_agent_actor_id(role: str, reg: Any | None) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "-", str(role or "role").lower()).strip("-") or "role"
    existing_ids: set[str] = set()
    if reg is not None:
        for w in reg.list_workers():
            try:
                existing_ids.add(w.resolve_actor().actor_id)
            except Exception:
                continue
    idx = 1
    while True:
        candidate = f"agent-{slug}-{idx:02d}"
        if candidate not in existing_ids:
            return candidate
        idx += 1


def _preview_autonomy_policy(
    service: Any,
    role: str,
    initial_mode: AutonomyMode,
    max_value: float | None,
) -> Any:
    base_policy = service.autonomy_controller.policy
    clean_role = str(role or "").strip()
    preview_rule = ActionAutonomyRule(
        action="*",
        actor_role=clean_role,
        mode=initial_mode,
        max_value=max_value if initial_mode == "AUTO_UNDER_CEILING" else None,
    )
    filtered = tuple(
        r
        for r in base_policy.rules
        if not (r.action == "*" and r.actor_role == clean_role)
    )
    return base_policy.model_copy(update={"rules": (preview_rule, *filtered)})


def provision_role_agent_instance(
    service: Any,
    *,
    role: str,
    actor_id: str | None = None,
    display_name: str = "",
    clearance_tags: Iterable[str] | None = None,
    initial_mode: AutonomyMode = "SHADOW",
    max_value: float | None = None,
    custom_instructions: str = "",
    execution_engine: Literal["deterministic", "llm_assisted"] = "deterministic",
    sync_to_org_directory: bool = False,
    unit_id: str = "",
    worker_id: str | None = None,
    provisioned_by: str = "fde_console",
    allow_external_for_test: bool = False,
) -> dict[str, Any]:
    """Validate, bind actor identity, optionally mount into OrgDirectory, and start a RoleAgentWorker."""
    reg = getattr(service, "role_agent_registry", None)
    if reg is None:
        raise ValueError("current console service does not configure RoleAgentRegistry")

    resolved_actor_id = (
        _suggest_agent_actor_id(role, reg) if actor_id is None else actor_id
    )
    target_unit_id = ""
    org = getattr(service, "org_directory", None)
    if sync_to_org_directory and org is not None:
        units = org.list_units()
        unit_ids = {u.unit_id for u in units}
        clean_uid = str(unit_id or "").strip()
        if clean_uid:
            if clean_uid not in unit_ids:
                raise _not_found(f"unknown org unit_id {clean_uid!r}")
            target_unit_id = clean_uid
        elif units:
            target_unit_id = units[0].unit_id
        else:
            raise ValueError("org_directory has no organizational units to assign member")

    created = reg.provision_worker(
        service.runtime.spec,
        service.autonomy_controller,
        role=role,
        actor_id=resolved_actor_id,
        display_name=display_name,
        clearance_tags=clearance_tags,
        initial_mode=initial_mode,
        max_value=max_value,
        custom_instructions=custom_instructions,
        enabled=True,
        execution_engine=execution_engine,
        provisioned_by=provisioned_by,
        worker_id=worker_id,
        runtime=service.runtime,
        display=service._merged_display(),
        allow_external_for_test=allow_external_for_test,
    )

    if sync_to_org_directory and org is not None and target_unit_id:
        extra_tags = [
            t
            for t in (created.get("clearance_tags") or ())
            if not str(t).startswith("org:")
        ]
        org.apply_delta(
            upsert_members=[
                OrgMember(
                    user_id=created["actor_id"],
                    display_name=created["display_name"],
                    role=created["role"],
                    unit_id=target_unit_id,
                    title=created.get("role_label") or created["role"],
                    participant_kind="agent",
                    extra_clearance_tags=extra_tags,
                    active=True,
                )
            ],
            source=provisioned_by,
            preserve_existing_tokens=True,
        )

    return created


def render_driver_scaffold(
    *,
    device_id: str,
    system_name: str = "",
    kind: str = "rest_api",
    endpoint: str = "https://external-system.example.internal/api",
    owned_object_types: Sequence[str] = (),
    shared_object_types: Sequence[str] = (),
    handled_actions: Sequence[str] = (),
    allow_source_revert: bool = False,
    spec: Any | None = None,
) -> dict[str, Any]:
    """Deterministically generate AST-validated M2 SourceBridge/MountedDevice adapter scaffold."""
    clean_id = _safe_single_line(device_id)
    if not clean_id:
        raise ValueError("device_id must not be empty")
    clean_name = _safe_single_line(system_name, fallback=clean_id)
    clean_kind = _safe_single_line(kind, fallback="rest_api")
    clean_endpoint = _safe_single_line(
        endpoint, fallback="https://external-system.example.internal/api"
    )
    slug = _slug_identifier(clean_id)

    owned = tuple(
        item
        for item in (_safe_single_line(x) for x in owned_object_types)
        if item
    )
    shared = tuple(
        item
        for item in (_safe_single_line(x) for x in shared_object_types)
        if item and item not in owned
    )
    actions = tuple(
        item
        for item in (_safe_single_line(x) for x in handled_actions)
        if item
    )

    action_comment_lines: list[str] = []
    if spec is not None and actions:
        for aname in actions:
            if aname in getattr(spec, "actions", {}):
                adef = spec.actions[aname]
                pfields = list(getattr(adef.params, "model_fields", {}).keys())
                action_comment_lines.append(
                    f"    # - {aname}: params={_safe_single_line(', '.join(pfields) or 'none')}"
                )
            else:
                action_comment_lines.append(
                    f"    # - {aname}: external action route (declare matching M1 ActionDef)"
                )
    if not action_comment_lines:
        action_comment_lines.append("    # - Add action dispatch branches mapped to external API calls")

    action_comments = "\n".join(action_comment_lines)
    all_target_types = owned + shared

    code = (
        f"# Auto-generated M2 external software adapter scaffold for {clean_name} ({clean_id})\n"
        f"# Kind: {clean_kind} | Endpoint: {clean_endpoint}\n\n"
        "from __future__ import annotations\n\n"
        "from typing import Any\n\n"
        "from open_ontology.drivers import DeviceDriverRegistry, MountedDevice\n"
        "from open_ontology.settlement import SourceBridge\n\n\n"
        f"def actuate_{slug}(move: dict[str, Any]) -> dict[str, Any]:\n"
        f"    # Dispatch governed M1 actions to {clean_name} (return value discarded by M2 readback gate).\n"
        "    action = str(move.get('action') or '')\n"
        "    params = dict(move.get('params') or {})\n"
        f"{action_comments}\n"
        f'    raise NotImplementedError(f"wire transport call for {{action}} against " + {clean_endpoint!r})\n\n\n'
        f"def observe_{slug}() -> dict[str, Any]:\n"
        f"    # Independent read-only state probe from {clean_name} for homomorphic convergence.\n"
        f"    target_types = {all_target_types!r}\n"
        "    return {'objects': {ot: [] for ot in target_types}}\n\n\n"
        f"def build_{slug}_device() -> MountedDevice:\n"
        "    return MountedDevice(\n"
        f"        device_id={clean_id!r},\n"
        f"        name={clean_name!r},\n"
        f"        kind={clean_kind!r},\n"
        f"        endpoint={clean_endpoint!r},\n"
        f"        bridge=SourceBridge(\n"
        f"            actuate=actuate_{slug},\n"
        f"            observe=observe_{slug},\n"
        f"            allow_source_revert={bool(allow_source_revert)!r},\n"
        "        ),\n"
        f"        handled_actions={actions!r},\n"
        f"        owned_object_types={owned!r},\n"
        f"        shared_object_types={shared!r},\n"
        "    )\n\n\n"
        f"def mount_{slug}_driver(registry: DeviceDriverRegistry) -> MountedDevice:\n"
        f"    return registry.mount(build_{slug}_device())\n"
    )
    ast.parse(code)
    return {
        "ok": True,
        "device_id": clean_id,
        "system_name": clean_name,
        "kind": clean_kind,
        "endpoint": clean_endpoint,
        "filename": f"driver_{slug}.py",
        "owned_object_types": list(owned),
        "shared_object_types": list(shared),
        "handled_actions": list(actions),
        "code": code,
        "handover_checklist": [
            f"1. 将生成代码保存为驱动适配器模块（如 adapters/driver_{slug}.py）并实现 actuate_{slug} 与 observe_{slug} 真实协议调用。",
            "2. 在测试环境使用 open-ontology design / crucible 五关（含回读一致性与并发冲突校验）验证无脏写。",
            "3. 在服务启动脚本中通过 DeviceDriverRegistry.mount(...) 挂载该设备，禁止在线热执行未校验脚本。",
            "4. 挂载后可在 /fde/software 实时切换 MOUNTED / DRAINING / DETACHED 生命周期状态。",
        ],
    }


def _extract_device_registry(service: Any) -> Any | None:
    rt = service.runtime
    direct = getattr(rt, "device_registry", None)
    if direct is not None:
        return direct
    sb = getattr(rt, "source_bridge", None)
    if sb is None:
        return None
    sb_reg = getattr(sb, "device_registry", None)
    if sb_reg is not None:
        return sb_reg
    for fn in (getattr(sb, "actuate", None), getattr(sb, "observe", None)):
        if fn is None:
            continue
        for cell in getattr(fn, "__closure__", None) or ():
            val = getattr(cell, "cell_contents", None)
            if val is not None and callable(getattr(val, "list_devices", None)):
                return val
    return None


def _collect_role_roster(
    service: Any,
    members_out: Sequence[Mapping[str, Any]],
    workers_snap: Sequence[Mapping[str, Any]],
    role_labels: Mapping[str, Any],
    *,
    org_bound: bool,
) -> tuple[list[dict[str, Any]], set[str]]:
    """Build deterministic ``Role -> humans + agents`` roster and active-role set."""
    by_role_humans: dict[str, list[dict[str, Any]]] = {}
    by_role_agents: dict[str, list[dict[str, Any]]] = {}
    seen_agent_ids: dict[str, set[str]] = {}
    active_roles: set[str] = set()

    for w in workers_snap:
        rname = str(w.get("role") or "").strip()
        aid = str(w.get("actor_id") or "").strip()
        if not rname:
            continue
        if w.get("enabled", True):
            active_roles.add(rname)
        seen_agent_ids.setdefault(rname, set()).add(aid)
        by_role_agents.setdefault(rname, []).append(
            {
                "worker_id": str(w.get("worker_id") or ""),
                "actor_id": aid,
                "display_name": str(w.get("display_name") or aid),
                "status": str(w.get("status") or ("ONLINE" if w.get("enabled", True) else "PAUSED")),
                "enabled": bool(w.get("enabled", True)),
                "autonomy_mode": str(w.get("autonomy_mode") or "SHADOW"),
                "max_value": w.get("max_value"),
                "pending_count": int(w.get("pending_count") or 0),
                "clearance_tags": list(w.get("clearance_tags") or ()),
            }
        )

    worker_actor_ids = {
        str(w.get("actor_id") or "").strip() for w in workers_snap if w.get("actor_id")
    }
    if org_bound:
        for m in members_out:
            rname = str(m.get("role") or "").strip()
            uid = str(m.get("user_id") or "").strip()
            if not rname or not uid:
                continue
            pkind = str(m.get("participant_kind") or "human")
            is_agent = pkind == "agent" or uid in worker_actor_ids
            if is_agent:
                if m.get("active"):
                    active_roles.add(rname)
                if uid not in seen_agent_ids.get(rname, set()):
                    seen_agent_ids.setdefault(rname, set()).add(uid)
                    by_role_agents.setdefault(rname, []).append(
                        {
                            "worker_id": m.get("worker_id") or "",
                            "actor_id": uid,
                            "display_name": str(m.get("display_name") or uid),
                            "status": str(m.get("agent_status") or ("ONLINE" if m.get("active") else "INACTIVE")),
                            "enabled": bool(m.get("active")),
                            "autonomy_mode": "SHADOW",
                            "max_value": None,
                            "pending_count": 0,
                            "clearance_tags": list(m.get("clearance_tags") or ()),
                        }
                    )
            else:
                if m.get("active"):
                    active_roles.add(rname)
                by_role_humans.setdefault(rname, []).append(dict(m))
    else:
        for aid in getattr(service, "_demo_order", ()):
            prof = service._demo_profiles.get(aid)
            if prof is None:
                continue
            resolved = prof.to_actor(None)
            rname = resolved.role
            if resolved.actor_id in worker_actor_ids or resolved.actor_kind == "agent":
                continue
            active_roles.add(rname)
            by_role_humans.setdefault(rname, []).append(
                {
                    "user_id": resolved.actor_id,
                    "display_name": prof.display_name or resolved.actor_id,
                    "role": rname,
                    "role_label": str(role_labels.get(rname) or rname),
                    "unit_id": prof.unit_id,
                    "unit_name": prof.unit_name,
                    "title": prof.title,
                    "participant_kind": resolved.actor_kind,
                    "active": True,
                    "clearance_tags": sorted(resolved.clearance_tags),
                }
            )

    roster: list[dict[str, Any]] = []
    for rname in sorted(r for r in service.runtime.spec.roles if r != "system"):
        rdef = service.runtime.spec.roles.get(rname)
        roster.append(
            {
                "role": rname,
                "role_label": str(role_labels.get(rname) or rname),
                "description": str(getattr(rdef, "description", "") or ""),
                "kind": str(getattr(rdef, "kind", "internal") or "internal"),
                "accepts_external": bool(getattr(rdef, "accepts_external", False)),
                "allowed_target_roles": list(getattr(rdef, "allowed_target_roles", ()) or ()),
                "humans": by_role_humans.get(rname, []),
                "agents": by_role_agents.get(rname, []),
            }
        )
    return roster, active_roles


def _build_fde_org_snapshot(service: Any) -> dict[str, Any]:
    org = service.org_directory
    display = service._merged_display()
    role_labels = display.get("roles") or {}
    reg = getattr(service, "role_agent_registry", None)
    workers_snap = (
        reg.snapshot(service.runtime, service.autonomy_controller, display=display)["workers"]
        if reg is not None
        else []
    )
    worker_by_actor_id = {
        str(w.get("actor_id") or ""): w for w in workers_snap if w.get("actor_id")
    }
    if org is None:
        role_roster, _ = _collect_role_roster(
            service, [], workers_snap, role_labels, org_bound=False
        )
        return {
            "ok": True,
            "org_bound": False,
            "snapshot_version": 0,
            "sync_history": [],
            "units": [],
            "members": [],
            "role_roster": role_roster,
            "sod_diagnostics": {
                "healthy": True,
                "inactive_requester_items": [],
                "unmanned_roles": [],
            },
        }

    units = org.list_units()
    unit_map = {u.unit_id: u for u in units}
    members = org.list_members()
    member_by_id = {m.user_id: m for m in members}

    members_out: list[dict[str, Any]] = []
    for m in members:
        if m.active:
            try:
                tags = sorted(org.resolve_actor(m.user_id).clearance_tags)
            except OpenOntologyError:
                tags = sorted(t for t in m.extra_clearance_tags if t)
        else:
            tags = sorted(t for t in m.extra_clearance_tags if t)
        unit = unit_map.get(m.unit_id)
        linked_w = worker_by_actor_id.get(m.user_id)
        pkind = "agent" if linked_w is not None else str(getattr(m, "participant_kind", "human") or "human")
        members_out.append(
            {
                "user_id": m.user_id,
                "display_name": m.display_name,
                "participant_kind": pkind,
                "worker_id": str(linked_w["worker_id"]) if linked_w is not None else None,
                "agent_status": str(linked_w["status"]) if linked_w is not None else None,
                "role": m.role,
                "role_label": str(role_labels.get(m.role) or m.role),
                "unit_id": m.unit_id,
                "unit_name": unit.name if unit is not None else m.unit_id,
                "title": m.title or str(role_labels.get(m.role) or m.role),
                "active": bool(m.active),
                "clearance_tags": tags,
            }
        )

    role_roster, active_roles = _collect_role_roster(
        service, members_out, workers_snap, role_labels, org_bound=True
    )

    inactive_requester_items: list[dict[str, Any]] = []
    wb = service.work_queue_binding
    if wb is not None and wb.object_type in service.runtime.spec.object_types:
        probe = Actor(actor_id="fde-sod-probe", role="system", clearance_tags={"*"})
        cls = service.runtime.spec.get_object_type(wb.object_type)
        active_set = set(wb.active_statuses)
        for obj in service.runtime.query_objects(cls, probe):
            props = obj.model_dump(mode="json")
            st = str(props.get(wb.status_field, "")).strip()
            if st not in active_set:
                continue
            req_id = str(props.get(wb.requester_field, "")).strip()
            mem = member_by_id.get(req_id)
            if mem is not None and not mem.active:
                inactive_requester_items.append(
                    {
                        "item_id": str(props.get(wb.id_field, "")),
                        "requester_actor_id": req_id,
                        "requester_name": mem.display_name,
                        "status": st,
                    }
                )

    unmanned_roles: list[dict[str, Any]] = []
    for rname in service.runtime.spec.roles:
        if rname == "system":
            continue
        rdef = service.runtime.spec.roles.get(rname)
        if rdef is not None and getattr(rdef, "kind", "internal") == "external":
            continue
        if rname not in active_roles:
            unmanned_roles.append(
                {
                    "role": rname,
                    "display_label": str(role_labels.get(rname) or rname),
                }
            )

    history = [d.model_dump(mode="json") for d in reversed(org.sync_history()[-20:])]
    return {
        "ok": True,
        "org_bound": True,
        "snapshot_version": org.snapshot_version,
        "sync_history": history,
        "units": [u.model_dump(mode="json") for u in units],
        "members": members_out,
        "role_roster": role_roster,
        "sod_diagnostics": {
            "healthy": (not inactive_requester_items and not unmanned_roles),
            "inactive_requester_items": inactive_requester_items,
            "unmanned_roles": unmanned_roles,
        },
    }


def _resolve_sightline_actor(
    service: Any,
    *,
    role: str,
    actor_id: str | None = None,
    clearance_tags: Sequence[str] | None = None,
) -> Actor:
    org = service.org_directory
    clean_aid = str(actor_id or "").strip()
    if clean_aid:
        if org is not None:
            try:
                resolved = org.resolve_actor(clean_aid)
                if clearance_tags is not None:
                    return Actor(
                        actor_id=resolved.actor_id,
                        role=role or resolved.role,
                        clearance_tags=set(clearance_tags),
                    )
                return resolved
            except OpenOntologyError:
                pass
        prof = service._demo_profiles.get(clean_aid)
        if prof is not None:
            resolved = prof.to_actor(org)
            if clearance_tags is not None:
                return Actor(
                    actor_id=resolved.actor_id,
                    role=role or resolved.role,
                    clearance_tags=set(clearance_tags),
                )
            return resolved
        reg = getattr(service, "role_agent_registry", None)
        if reg is not None:
            for w in reg.list_workers():
                try:
                    resolved = w.resolve_actor()
                except Exception:
                    continue
                if resolved.actor_id == clean_aid:
                    if clearance_tags is not None:
                        return Actor(
                            actor_id=resolved.actor_id,
                            role=role or resolved.role,
                            clearance_tags=set(clearance_tags),
                        )
                    return resolved

    if clearance_tags is not None:
        return Actor(
            actor_id=clean_aid or f"sightline-{role}",
            role=role,
            clearance_tags={str(t).strip() for t in clearance_tags if str(t).strip()},
        )

    if org is not None:
        for member in org.list_members():
            if member.active and member.role == role:
                try:
                    return org.resolve_actor(member.user_id)
                except OpenOntologyError:
                    continue

    for aid in service._demo_order:
        prof = service._demo_profiles[aid]
        if prof.role == role:
            try:
                return prof.to_actor(org)
            except OpenOntologyError:
                continue

    return Actor(actor_id=clean_aid or f"sightline-{role}", role=role, clearance_tags={"*"})


def _build_fde_agents_snapshot(service: Any) -> dict[str, Any]:
    display = service._merged_display()
    role_labels = display.get("roles") or {}
    obj_labels = display.get("objects") or {}
    act_labels = display.get("actions") or {}
    policy = service.autonomy_controller.policy
    halted_set = set(policy.halted_roles)
    sql_shell = OntologySqlShell(service.runtime)
    org = service.org_directory

    agents_out: list[dict[str, Any]] = []
    for role_name in service.runtime.spec.roles:
        if role_name == "system":
            continue
        probe_actor = _resolve_sightline_actor(service, role=role_name)
        rule = policy.resolve("*", role_name)
        allowed_actions = sorted(
            aname
            for aname, adef in service.runtime.spec.actions.items()
            if not adef.allowed_roles or role_name in adef.allowed_roles
        )
        masked_fields: list[str] = []
        for ot_name, cls in sorted(service.runtime.spec.object_types.items()):
            masked_map = getattr(cls, "__masked_fields__", {}) or {}
            for fname, allowed_roles in sorted(masked_map.items()):
                if role_name not in (allowed_roles or ()):
                    masked_fields.append(f"{ot_name}.{fname}")

        schema_desc = sql_shell.describe_schema(probe_actor)
        visible_tables = list(schema_desc.get("tables") or ())
        visible_record_count = 0
        for tbl in visible_tables:
            tname = str(tbl.get("table") or tbl.get("object_type") or "")
            if not tname or tname not in service.runtime.spec.object_types:
                continue
            try:
                cls = service.runtime.spec.get_object_type(tname)
                visible_record_count += len(service.runtime.query_objects(cls, probe_actor))
            except OpenOntologyError:
                continue

        mcp_tools: list[dict[str, Any]] = [
            {"name": "describe_sql_schema", "mode": "read_only", "summary": "可读表与列脱敏目录"},
            {"name": "query_sql", "mode": "read_only", "summary": "受 RLS 与防侧信道约束的 ANSI SQL"},
            {"name": "describe_tbox", "mode": "read_only", "summary": "角色授权视图字典"},
            {"name": "query_objects", "mode": "read_only", "summary": "对象集合行级检索"},
            {"name": "get_object", "mode": "read_only", "summary": "单据明细与关联读取"},
            {"name": "simulate_action", "mode": "counterfactual", "summary": "零副作用动作预演"},
        ]
        if discover_work_item_types(service.runtime.spec):
            mcp_tools.extend(
                [
                    {"name": "poll_inbox", "mode": "read_only", "summary": "按当前岗位与 RLS 视图拉取待办工单"},
                    {"name": "resolve_inbox_item", "mode": "governed_write", "summary": "按 RBAC/SoD 与自主限额接单完单"},
                ]
            )
        if allowed_actions:
            mcp_tools.append(
                {
                    "name": "submit_action",
                    "mode": "governed_write",
                    "summary": f"受自治旋钮约束提交 ({len(allowed_actions)} 项动作)",
                }
            )

        rdef = service.runtime.spec.roles.get(role_name)
        agents_out.append(
            {
                "role": role_name,
                "display_name": str(role_labels.get(role_name) or role_name),
                "kind": str(getattr(rdef, "kind", "internal") or "internal"),
                "accepts_external": bool(getattr(rdef, "accepts_external", False)),
                "allowed_target_roles": list(getattr(rdef, "allowed_target_roles", ()) or ()),
                "autonomy_mode": rule.mode,
                "max_value": rule.max_value,
                "halted": role_name in halted_set,
                "emergency_halt": bool(policy.emergency_halt),
                "allowed_actions": [
                    {"name": an, "label": str(act_labels.get(an) or an)} for an in allowed_actions
                ],
                "allowed_action_count": len(allowed_actions),
                "masked_fields": masked_fields,
                "masked_field_count": len(masked_fields),
                "visible_table_count": len(visible_tables),
                "visible_record_count": visible_record_count,
                "probe_actor": {
                    "actor_id": probe_actor.actor_id,
                    "role": probe_actor.role,
                    "clearance_tags": sorted(probe_actor.clearance_tags),
                },
                "mcp_tools": mcp_tools,
            }
        )

    sample_actors: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    if org is not None:
        for member in org.list_members():
            if not member.active or member.user_id in seen_ids:
                continue
            seen_ids.add(member.user_id)
            try:
                resolved = org.resolve_actor(member.user_id)
                tags = sorted(resolved.clearance_tags)
            except OpenOntologyError:
                tags = []
            sample_actors.append(
                {
                    "actor_id": member.user_id,
                    "display_name": member.display_name,
                    "role": member.role,
                    "role_label": str(role_labels.get(member.role) or member.role),
                    "clearance_tags": tags,
                }
            )
    reg = getattr(service, "role_agent_registry", None)
    for aid in service._demo_order:
        if aid in seen_ids:
            continue
        seen_ids.add(aid)
        prof = service._demo_profiles[aid]
        resolved = prof.to_actor(org)
        sample_actors.append(
            {
                "actor_id": aid,
                "display_name": prof.display_name,
                "role": resolved.role,
                "role_label": str(role_labels.get(resolved.role) or resolved.role),
                "clearance_tags": sorted(resolved.clearance_tags),
            }
        )
    if reg is not None:
        for w in reg.list_workers():
            try:
                w_actor = w.resolve_actor()
            except Exception:
                continue
            if w_actor.actor_id in seen_ids:
                continue
            seen_ids.add(w_actor.actor_id)
            sample_actors.append(
                {
                    "actor_id": w_actor.actor_id,
                    "display_name": w.display_name,
                    "role": w_actor.role,
                    "role_label": str(role_labels.get(w_actor.role) or w_actor.role),
                    "clearance_tags": sorted(w_actor.clearance_tags),
                }
            )

    sys_actor = Actor(actor_id="fde-hint-probe", role="system", clearance_tags={"*"})
    table_hints: list[dict[str, Any]] = []
    for ot_name, cls in sorted(service.runtime.spec.object_types.items()):
        masked_cols = sorted((getattr(cls, "__masked_fields__", {}) or {}).keys())
        try:
            row_cnt = len(service.runtime.query_objects(cls, sys_actor))
        except Exception:
            row_cnt = 0
        if row_cnt == 0 and not masked_cols:
            continue
        ordered_cols: list[str] = []
        for col in [cls.primary_key_name(), *masked_cols, *cls.model_fields.keys()]:
            if col in cls.model_fields and col not in ordered_cols:
                ordered_cols.append(col)
        table_hints.append(
            {
                "table": ot_name,
                "display_label": str(obj_labels.get(ot_name) or ot_name),
                "row_count": row_cnt,
                "masked_columns": masked_cols,
                "sample_columns": ordered_cols[: max(6, 1 + len(masked_cols))],
            }
        )
    table_hints.sort(key=lambda t: (0 if t["masked_columns"] else 1, -t["row_count"], t["table"]))

    role_workers = (
        reg.snapshot(
            service.runtime,
            service.autonomy_controller,
            display=display,
        )
        if reg is not None
        else {
            "ok": True,
            "enabled": False,
            "active_worker_count": 0,
            "work_item_types": [c.__name__ for c in discover_work_item_types(service.runtime.spec)],
            "emergency_halt": bool(policy.emergency_halt),
            "halt_reason": str(policy.halt_reason or ""),
            "workers": [],
            "recent_runs": [],
        }
    )

    org_units = [u.model_dump(mode="json") for u in org.list_units()] if org is not None else []

    return {
        "ok": True,
        "emergency_halt": bool(policy.emergency_halt),
        "agents": agents_out,
        "sample_actors": sample_actors,
        "table_hints": table_hints,
        "role_workers": role_workers,
        "org_units": org_units,
    }


def _build_fde_software_snapshot(service: Any) -> dict[str, Any]:
    display = service._merged_display()
    obj_labels = display.get("objects") or {}
    act_labels = display.get("actions") or {}
    reg = _extract_device_registry(service)

    devices: list[dict[str, Any]] = []
    owner_map: dict[str, dict[str, str]] = {}
    active_handled_actions: set[str] = set()

    if reg is not None:
        for dev in reg.list_devices():
            if isinstance(dev, dict):
                item = {k: v for k, v in dev.items() if k != "bridge"}
                raw_st = str(item.get("status") or "MOUNTED")
                did = str(item.get("device_id") or "")
                dname = str(item.get("name") or did)
                owned_t = [str(x) for x in (item.get("owned_object_types") or ())]
                shared_t = [str(x) for x in (item.get("shared_object_types") or ())]
                handled_a = [str(x) for x in (item.get("handled_actions") or ())]
                kind = str(item.get("kind") or "external")
                endpoint = str(item.get("endpoint") or "")
                allow_rev = bool(item.get("allow_source_revert", False))
            else:
                raw_st = str(dev.status)
                did = dev.device_id
                dname = dev.name
                owned_t = list(dev.owned_object_types)
                shared_t = list(dev.shared_object_types)
                handled_a = list(dev.handled_actions)
                kind = dev.kind
                endpoint = dev.endpoint
                allow_rev = bool(dev.allow_source_revert)

            fde_st = _DRIVER_TO_FDE_STATUS.get(raw_st, raw_st)
            devices.append(
                {
                    "device_id": did,
                    "name": dname,
                    "kind": kind,
                    "endpoint": endpoint,
                    "status": fde_st,
                    "driver_status": raw_st,
                    "owned_object_types": owned_t,
                    "shared_object_types": shared_t,
                    "handled_actions": handled_a,
                    "allow_source_revert": allow_rev,
                }
            )
            if fde_st != "DETACHED":
                for ot in owned_t + shared_t:
                    owner_map.setdefault(ot, {"device_id": did, "device_name": dname})
            if fde_st == "MOUNTED":
                active_handled_actions.update(handled_a)
    elif service.runtime.source_bridge is not None:
        devices.append(
            {
                "device_id": "primary_source_bridge",
                "name": "主外部系统连接桥",
                "kind": "source_bridge",
                "endpoint": "bound",
                "status": "MOUNTED",
                "driver_status": "MOUNTED",
                "owned_object_types": [],
                "shared_object_types": [],
                "handled_actions": [],
                "allow_source_revert": bool(service.runtime.source_bridge.allow_source_revert),
            }
        )

    object_routing: list[dict[str, Any]] = []
    for ot_name in sorted(service.runtime.spec.object_types):
        owner = owner_map.get(ot_name)
        object_routing.append(
            {
                "object_type": ot_name,
                "display_label": str(obj_labels.get(ot_name) or ot_name),
                "owner_mode": "coupled" if owner is not None else "native",
                "device_id": owner["device_id"] if owner is not None else None,
                "device_name": owner["device_name"] if owner is not None else "原生核心内核",
            }
        )

    unbound_coupled_actions: list[dict[str, Any]] = []
    for aname, adef in sorted(service.runtime.spec.actions.items()):
        if not adef.affects_source:
            continue
        if aname in active_handled_actions:
            continue
        if reg is None and service.runtime.source_bridge is not None:
            continue
        unbound_coupled_actions.append(
            {
                "action": aname,
                "label": str(act_labels.get(aname) or aname),
            }
        )

    return {
        "ok": True,
        "world_mode": service.runtime.world_mode,
        "registry_bound": reg is not None,
        "devices": devices,
        "object_routing": object_routing,
        "unbound_coupled_actions": unbound_coupled_actions,
    }


def _collect_fde_gradients(service: Any) -> dict[str, Any]:
    display = service._merged_display()
    act_labels = display.get("actions") or {}
    obj_labels = display.get("objects") or {}
    role_labels = display.get("roles") or {}

    fb_raw = service.gradient_ledger.list_entries()
    feedback_entries = [
        {
            **e.model_dump(mode="json"),
            "action_label": str(act_labels.get(e.action) or e.action),
            "target_object_label": str(obj_labels.get(e.target_object_type) or e.target_object_type),
            "actor_role_label": str(role_labels.get(e.actor_role) or e.actor_role),
        }
        for e in fb_raw
    ]

    deviations_by_run: dict[str, dict[str, Any]] = {}
    for s_entry in service.autonomy_controller.ledger:
        if s_entry.outcome in (
            "SHADOW_WOULD_REJECT",
            "EMERGENCY_HALTED",
            "COPILOT_REJECTED",
            "AUTO_REJECTED",
        ) or not s_entry.valid:
            rid = str(s_entry.run_id)
            deviations_by_run[rid] = {
                "entry_id": rid,
                "run_id": rid,
                "source": "autonomy_ledger",
                "recorded_at": s_entry.timestamp,
                "action": s_entry.action,
                "action_label": str(act_labels.get(s_entry.action) or s_entry.action),
                "actor_id": s_entry.actor_id,
                "actor_role": s_entry.actor_role,
                "actor_role_label": str(role_labels.get(s_entry.actor_role) or s_entry.actor_role),
                "outcome": s_entry.outcome,
                "error_code": s_entry.error_code or (
                    "EMERGENCY_HALTED" if s_entry.outcome == "EMERGENCY_HALTED" else None
                ),
                "error": s_entry.error_message or "",
                "params": dict(s_entry.params),
                "diff_summary": [],
            }

    for run in service.runtime.list_action_runs():
        st = str(run.get("status") or "")
        if st not in ("REJECTED", "REVERTED"):
            continue
        rid = str(run.get("run_id") or "")
        if not rid or rid in deviations_by_run:
            continue
        aname = str(run.get("action_type") or "")
        rrole = str(run.get("actor_role") or "")
        deviations_by_run[rid] = {
            "entry_id": rid,
            "run_id": rid,
            "source": "runtime_run",
            "recorded_at": str(run.get("executed_at") or ""),
            "action": aname,
            "action_label": str(act_labels.get(aname) or aname),
            "actor_id": str(run.get("actor_id") or ""),
            "actor_role": rrole,
            "actor_role_label": str(role_labels.get(rrole) or rrole),
            "outcome": st,
            "error_code": run.get("error_code"),
            "error": str(run.get("error") or ""),
            "params": dict(run.get("params") or {}),
            "diff_summary": [],
        }

    runtime_deviations = list(reversed(list(deviations_by_run.values())))
    return {
        "ok": True,
        "feedback_entries": feedback_entries,
        "runtime_deviations": runtime_deviations,
        "summary": {
            "total_count": len(feedback_entries) + len(runtime_deviations),
            "open_feedback_count": sum(1 for f in fb_raw if f.triage_status == "OPEN"),
            "adopted_count": sum(1 for f in fb_raw if f.triage_status == "ADOPTED_FOR_M1"),
            "runtime_intercept_count": len(runtime_deviations),
        },
    }


def _render_pytest_fixture(record: dict[str, Any], *, is_feedback: bool) -> dict[str, Any]:
    entry_id = str(record["entry_id"])
    slug = re.sub(r"[^a-z0-9]+", "_", entry_id.lower()).strip("_") or "case"
    action = str(record.get("action") or "")
    actor_id = str(record.get("actor_id") or "test-actor")
    actor_role = str(record.get("actor_role") or "admin")
    params = dict(record.get("params") or {})
    error_code = record.get("error_code")
    reason = str(record.get("reason") or record.get("error") or "").strip()
    safe_reason = " ".join(reason.splitlines())
    safe_entry_id = " ".join(entry_id.replace('"""', "'''").splitlines())

    if is_feedback:
        assertion_block = (
            f"    # App rejection triage ({record.get('triage_status', 'OPEN')}): {safe_reason}\n"
            f"    assert sim is not None\n"
            f"    assert isinstance(sim.valid, bool)\n"
        )
    else:
        assertion_block = "    assert sim.valid is False\n"
        if error_code:
            assertion_block += f"    assert sim.error_code == {error_code!r}\n"

    code = (
        f'"""Auto-generated deterministic regression fixture for {safe_entry_id}."""\n\n'
        f"from __future__ import annotations\n\n"
        f"from open_ontology import Actor, OntologyRuntime\n\n\n"
        f"def test_regression_{slug}(runtime: OntologyRuntime) -> None:\n"
        f"    actor = Actor(\n"
        f"        actor_id={actor_id!r},\n"
        f"        role={actor_role!r},\n"
        f'        clearance_tags={{"*"}},\n'
        f"    )\n"
        f"    params = {params!r}\n"
        f"    sim = runtime.simulate_action({action!r}, params, actor)\n"
        f"{assertion_block}"
    )
    ast.parse(code)
    return {
        "ok": True,
        "entry_id": entry_id,
        "filename": f"test_regression_{slug}.py",
        "code": code,
    }


def create_fde_router(service: Any) -> APIRouter:
    """Create strict admin-gated FDE mounting & diagnostic endpoints."""
    router = APIRouter()

    def _admin_actor(req: Request) -> Actor:
        actor = service.resolve_request_actor(
            req.headers,
            query_actor_id=req.query_params.get("actor_id"),
        )
        service._require_admin_ops(actor)
        return actor

    @router.get("/api/fde/org")
    def api_fde_get_org(req: Request) -> dict[str, Any]:
        with service._lock:
            _admin_actor(req)
            return _build_fde_org_snapshot(service)

    @router.post("/api/fde/org/sync-delta")
    def api_fde_org_sync_delta(
        payload: _OrgSyncDeltaPayload,
        req: Request,
    ) -> dict[str, Any]:
        with service._lock:
            _admin_actor(req)
            org = service.org_directory
            if org is None:
                raise ValueError("current runtime does not mount an OrgDirectory")
            diff = org.apply_delta(
                upsert_units=[OrgUnit(**u.model_dump()) for u in payload.upsert_units],
                upsert_members=[OrgMember(**m.model_dump()) for m in payload.upsert_members],
                deactivate_user_ids=payload.deactivate_member_ids,
                source=payload.source,
                preserve_existing_tokens=True,
            )
            snapshot = _build_fde_org_snapshot(service)
            snapshot["diff"] = diff.model_dump(mode="json")
            return snapshot

    @router.get("/api/fde/agents")
    def api_fde_get_agents(req: Request) -> dict[str, Any]:
        with service._lock:
            _admin_actor(req)
            return _build_fde_agents_snapshot(service)

    @router.post("/api/fde/agents/workers/tick")
    def api_fde_tick_workers(
        payload: _FdeWorkersTickPayload,
        req: Request,
    ) -> dict[str, Any]:
        with service._lock:
            _admin_actor(req)
            reg = getattr(service, "role_agent_registry", None)
            if reg is None:
                if payload.worker_id:
                    raise _not_found(f"unknown worker_id {payload.worker_id!r}")
                return {
                    "ok": True,
                    "enabled": False,
                    "rounds_executed": 0,
                    "steps": [],
                    "workers": [],
                    "recent_runs": [],
                }
            return reg.tick(
                service.runtime,
                service.autonomy_controller,
                max_rounds=payload.max_rounds,
                worker_id=payload.worker_id,
                display=service._merged_display(),
            )

    @router.post("/api/fde/agents/prompt-preview")
    def api_fde_preview_agent_prompt(
        payload: _PromptPreviewPayload,
        req: Request,
    ) -> dict[str, Any]:
        with service._lock:
            _admin_actor(req)
            reg = getattr(service, "role_agent_registry", None)
            clean_aid = (
                payload.actor_id.strip()
                if isinstance(payload.actor_id, str) and payload.actor_id.strip()
                else _suggest_agent_actor_id(payload.role, reg)
            )
            tags = (
                ["*"]
                if payload.clearance_tags is None
                else [str(t).strip() for t in payload.clearance_tags if str(t).strip()]
            )
            preview_policy = _preview_autonomy_policy(
                service,
                payload.role,
                payload.initial_mode,
                payload.max_value,
            )
            prompt = compile_role_agent_prompt(
                service.runtime.spec,
                payload.role,
                actor_id=clean_aid,
                display_name=payload.display_name,
                clearance_tags=tags,
                autonomy_policy=preview_policy,
                display=service._merged_display(),
                custom_instructions=payload.custom_instructions,
            )
            return {
                "ok": True,
                "role": payload.role,
                "actor_id": clean_aid,
                "initial_mode": payload.initial_mode,
                "clearance_tags": tags,
                "system_prompt": prompt,
            }

    @router.post("/api/fde/agents/instances")
    def api_fde_provision_agent_instance(
        payload: _ProvisionAgentPayload,
        req: Request,
    ) -> dict[str, Any]:
        with service._lock:
            actor = _admin_actor(req)
            created = provision_role_agent_instance(
                service,
                role=payload.role,
                actor_id=payload.actor_id,
                display_name=payload.display_name,
                clearance_tags=payload.clearance_tags,
                initial_mode=payload.initial_mode,
                max_value=payload.max_value,
                custom_instructions=payload.custom_instructions,
                execution_engine=payload.execution_engine,
                sync_to_org_directory=payload.sync_to_org_directory,
                unit_id=payload.unit_id,
                worker_id=payload.worker_id,
                provisioned_by=f"fde:{actor.actor_id}",
            )
            service.notify_workers()
            snap = _build_fde_agents_snapshot(service)
            return {
                **snap,
                "created": created,
                "system_prompt": created["system_prompt"],
            }

    @router.post("/api/fde/agents/instances/{worker_id}/toggle")
    def api_fde_toggle_agent_instance(
        worker_id: str,
        payload: _WorkerTogglePayload,
        req: Request,
    ) -> dict[str, Any]:
        with service._lock:
            _admin_actor(req)
            reg = getattr(service, "role_agent_registry", None)
            if reg is None:
                raise _not_found(f"unknown worker_id {worker_id!r}")
            worker = reg.set_worker_enabled(worker_id, payload.enabled)
            if payload.enabled:
                service.notify_workers()
            snap = _build_fde_agents_snapshot(service)
            return {
                **snap,
                "worker_id": worker.worker_id,
                "enabled": bool(worker.enabled),
            }

    @router.delete("/api/fde/agents/instances/{worker_id}")
    def api_fde_delete_agent_instance(
        worker_id: str,
        req: Request,
    ) -> dict[str, Any]:
        with service._lock:
            _admin_actor(req)
            reg = getattr(service, "role_agent_registry", None)
            if reg is None:
                raise _not_found(f"unknown worker_id {worker_id!r}")
            removed = reg.remove_worker(worker_id)
            snap = _build_fde_agents_snapshot(service)
            return {
                **snap,
                "removed_worker_id": removed.worker_id,
            }

    @router.get("/api/fde/agents/instances/{worker_id}/prompt")
    def api_fde_get_agent_instance_prompt(
        worker_id: str,
        req: Request,
    ) -> dict[str, Any]:
        with service._lock:
            _admin_actor(req)
            reg = getattr(service, "role_agent_registry", None)
            if reg is None:
                raise _not_found(f"unknown worker_id {worker_id!r}")
            return reg.get_worker_prompt(
                worker_id,
                service.runtime.spec,
                service.autonomy_controller,
                display=service._merged_display(),
            )

    @router.post("/api/fde/agents/sightline-sql")
    def api_fde_sightline_sql(
        payload: _SightlineSqlPayload,
        req: Request,
    ) -> dict[str, Any]:
        with service._lock:
            _admin_actor(req)
            target_actor = _resolve_sightline_actor(
                service,
                role=payload.role,
                actor_id=payload.actor_id,
                clearance_tags=payload.clearance_tags,
            )
            actor_meta = {
                "actor_id": target_actor.actor_id,
                "role": target_actor.role,
                "clearance_tags": sorted(target_actor.clearance_tags),
            }
            try:
                res = OntologySqlShell(service.runtime).query(payload.sql, target_actor)
                return {
                    "ok": True,
                    "actor": actor_meta,
                    "columns": list(res.columns),
                    "rows": [dict(r) for r in res.rows],
                    "row_count": int(res.row_count),
                    "masked_columns": list(res.masked_columns_applied),
                    "truncated": bool(res.truncated),
                }
            except (OpenOntologyError, ValueError) as exc:
                return {
                    "ok": False,
                    "actor": actor_meta,
                    "error_code": getattr(exc, "code", None) or "SQL_SIGHTLINE_BLOCKED",
                    "message": str(exc),
                    "columns": [],
                    "rows": [],
                    "row_count": 0,
                    "masked_columns": [],
                    "truncated": False,
                }

    @router.get("/api/fde/software")
    def api_fde_get_software(req: Request) -> dict[str, Any]:
        with service._lock:
            _admin_actor(req)
            return _build_fde_software_snapshot(service)

    @router.post("/api/fde/software/driver-scaffold")
    def api_fde_software_driver_scaffold(
        payload: _DriverScaffoldPayload,
        req: Request,
    ) -> dict[str, Any]:
        with service._lock:
            _admin_actor(req)
            return render_driver_scaffold(
                device_id=payload.device_id,
                system_name=payload.system_name,
                kind=payload.kind,
                endpoint=payload.endpoint,
                owned_object_types=payload.owned_object_types,
                shared_object_types=payload.shared_object_types,
                handled_actions=payload.handled_actions,
                allow_source_revert=payload.allow_source_revert,
                spec=service.runtime.spec,
            )

    @router.post("/api/fde/software/{device_id}/status")
    def api_fde_set_software_status(
        device_id: str,
        payload: _SoftwareStatusPayload,
        req: Request,
    ) -> dict[str, Any]:
        with service._lock:
            _admin_actor(req)
            reg = _extract_device_registry(service)
            if reg is None:
                raise _not_found(
                    f"no external software driver registry mounted for {device_id!r}"
                )
            mapped_status = _FDE_TO_DRIVER_STATUS[payload.status]
            try:
                reg.set_status(device_id, mapped_status)
            except KeyError as exc:
                raise _not_found(f"unknown device_id {device_id!r}") from exc
            return _build_fde_software_snapshot(service)

    @router.get("/api/fde/software/prosecutor/presets")
    def api_fde_prosecutor_presets(req: Request) -> dict[str, Any]:
        with service._lock:
            _admin_actor(req)
            presets = list_prosecutor_presets(service)
        return {"ok": True, "presets": presets}

    @router.post("/api/fde/software/prosecutor/audit")
    def api_fde_prosecutor_audit(
        payload: ProsecutorAuditRequest,
        req: Request,
    ) -> dict[str, Any]:
        with service._lock:
            actor = _admin_actor(req)
        report = run_prosecutor_audit(service, payload, caller_actor=actor)
        if report.spawned_work_item_id:
            with service._lock:
                service.notify_workers()
        return report.model_dump(mode="json")

    @router.get("/api/fde/gradients")
    def api_fde_get_gradients(req: Request) -> dict[str, Any]:
        with service._lock:
            _admin_actor(req)
            return _collect_fde_gradients(service)

    @router.get("/api/fde/gradients/{entry_id}/pytest-fixture")
    def api_fde_gradient_pytest_fixture(
        entry_id: str,
        req: Request,
    ) -> dict[str, Any]:
        with service._lock:
            _admin_actor(req)
            bundle = _collect_fde_gradients(service)
            for item in bundle["feedback_entries"]:
                if item["entry_id"] == entry_id:
                    return _render_pytest_fixture(item, is_feedback=True)
            for item in bundle["runtime_deviations"]:
                if item["entry_id"] == entry_id or item["run_id"] == entry_id:
                    return _render_pytest_fixture(item, is_feedback=False)
            raise _not_found(f"gradient or deviation record {entry_id!r} not found")

    return router
