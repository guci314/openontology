"""Pure M2 Inbound Actor Adapter SPI & Role Workbench Contract.

Symmetric mirror to ``open_ontology/drivers.py``:
- Outbound FDE adapters implement ``DeviceDriver`` (Action -> external ERP/CRM/DB).
- Inbound FDE adapters implement ``ActorAdapter`` (Actor -> external agent/chat runtime).

This module contains strictly pure Python + Pydantic M2 metadata, zero third-party
LLM/Agent SDK imports, and zero transport I/O. External packages (e.g.
``adapters/openai_actor_adapter.py``) implement ``ActorAdapter`` and register onto
``ActorAdapterRegistry``.
"""

from __future__ import annotations

from collections import deque
import json
import os
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable, Literal, Mapping, Protocol, Sequence, runtime_checkable
import uuid

from pydantic import BaseModel, ConfigDict, Field

from .aspects import collect_masked_secret_patterns, scrub_masked_secrets_in_text
from .counter_protocol import (
    CounterNegotiationProtocol,
    NegotiationSession,
    NegotiationTurn,
    PeerMasterData,
)
from .inbox import allowed_work_item_inbox_ops, discover_work_item_types
from .runtime import OntologyRuntime
from .spec import (
    Actor,
    InvariantError,
    ObjectNotFoundError,
    OntologySpec,
    OpenOntologyError,
    RoleDef,
)

_WORK_ITEM_INTERNAL_ACTIONS = frozenset(
    {
        "open_work_item",
        "claim_work_item",
        "complete_work_item",
        "reject_work_item",
        "escalate_work_item",
        "mark_work_item_sla_breached",
        "cancel_work_item",
        "delegate_work_item",
        "work_item_create",
        "work_item_delegate",
        "work_item_complete",
        "work_item_reject",
        "work_item_cancel",
    }
)
_ACTOR_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{1,63}$")


class RoleCapability(BaseModel):
    """Pure M2 business capability projected deterministically for an internal role."""

    model_config = ConfigDict(frozen=True)

    capability_id: str
    label_zh: str
    description: str
    category: Literal["counter", "read", "inbox", "function", "action"]
    mutating: bool = False


class RoleWorkbenchContract(BaseModel):
    """Pure business workbench contract exposed by the ontology for any role occupant."""

    model_config = ConfigDict(frozen=True)

    role: str
    role_label: str
    description: str = ""
    sop: str = ""
    accepts_external: bool = False
    allowed_delegate_roles: tuple[str, ...] = ()
    capabilities: tuple[RoleCapability, ...] = ()
    model_title: str = ""


class MountedActor(BaseModel):
    """M0 instance record binding a runtime Actor to an external FDE ActorAdapter."""

    model_config = ConfigDict(extra="ignore")

    actor_id: str
    display_name: str
    role: str
    unit_name: str = ""
    clearance_tags: tuple[str, ...] = ("*",)
    adapter_kind: str
    status: Literal["ONLINE", "PAUSED"] = "ONLINE"
    autonomy_mode: Literal["AUTO", "COPILOT"] = "AUTO"
    auto_inbox: bool = True
    allowed_capabilities: tuple[str, ...] = ()
    adapter_options: dict[str, Any] = Field(default_factory=dict)
    mounted_at: float = 0.0
    last_active_at: float = 0.0
    turn_count: int = 0
    handled_work_items: dict[str, dict[str, Any]] = Field(default_factory=dict)

    def to_actor(self) -> Actor:
        """Build the immutable ``Actor`` identity used by M2 RBAC, RLS, masking, and SoD."""
        return Actor(
            actor_id=self.actor_id,
            role=self.role,
            clearance_tags=set(self.clearance_tags),
            display_name=self.display_name,
            actor_kind="agent",
        )


class CounterTurnRequest(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    protocol: CounterNegotiationProtocol
    session_id: str
    external_actor: Actor
    utterance: str
    run_with_runtime: Callable[[Callable[[OntologyRuntime], Any]], Any]
    workbench: RoleWorkbenchContract
    mounted_actor: MountedActor | None = None
    peer_data: PeerMasterData | None = None
    target_action: str | None = None
    proposed_params: Mapping[str, Any] | None = None
    referenced_records: Sequence[tuple[str, str, int]] | None = None
    display: Mapping[str, Any] | None = None
    agent_mode: str = "auto"
    interaction_mode: Literal["auto", "chat", "form"] = "auto"
    instance_id: str = "main"
    model_dir: Path | None = None


class CounterTurnResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    turn: NegotiationTurn
    session: NegotiationSession
    mode_used: str = "deterministic"
    model_used: str = ""
    tool_calls_count: int = 0


class WorkItemDispatchRequest(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    item_id: str
    work_item_data: dict[str, Any]
    workbench: RoleWorkbenchContract
    mounted_actor: MountedActor
    run_with_runtime: Callable[[Callable[[OntologyRuntime], Any]], Any]
    display: Mapping[str, Any] | None = None
    instance_id: str = "main"
    model_dir: Path | None = None


class WorkItemDispatchResult(BaseModel):
    decision: str = "processed"
    summary: str = ""
    tool_calls_count: int = 0
    created_work_items: list[str] = Field(default_factory=list)
    model_used: str = ""


class DirectMessageRequest(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    message: str
    workbench: RoleWorkbenchContract
    mounted_actor: MountedActor
    run_with_runtime: Callable[[Callable[[OntologyRuntime], Any]], Any]
    display: Mapping[str, Any] | None = None
    instance_id: str = "main"
    model_dir: Path | None = None
    caller_actor: Actor | None = None


class DirectMessageResult(BaseModel):
    reply: str
    mode_used: str = "adapter"
    model_used: str = ""
    tool_calls_count: int = 0
    created_work_items: list[str] = Field(default_factory=list)
    history: list[dict[str, str]] = Field(default_factory=list)


@runtime_checkable
class ActorAdapter(Protocol):
    """FDE SPI implemented by external actor runtimes (e.g. OpenAI Agents SDK)."""

    adapter_kind: str

    async def handle_counter_turn(self, req: CounterTurnRequest) -> CounterTurnResult: ...

    async def handle_work_item(self, req: WorkItemDispatchRequest) -> WorkItemDispatchResult: ...

    async def handle_direct_message(self, req: DirectMessageRequest) -> DirectMessageResult: ...

    async def get_history(
        self,
        mounted: MountedActor,
        *,
        instance_id: str,
        model_dir: Path | None,
        scope: str = "direct",
    ) -> list[dict[str, str]]: ...

    async def reset_state(
        self,
        mounted: MountedActor,
        *,
        instance_id: str,
        model_dir: Path | None,
        scope: str = "direct",
    ) -> None: ...

    def cleanup_instance(self, *, instance_id: str, model_dir: Path | None) -> None: ...


def _is_work_item_action(act_name: str, act_def: Any, wi_names: set[str], wi_ops: set[str]) -> bool:
    if act_name in wi_ops or act_name in _WORK_ITEM_INTERNAL_ACTIONS:
        return True
    touched = tuple(getattr(act_def, "touched_object_types", ()) or ())
    return bool(touched) and all(t in wi_names for t in touched)


def hidden_field_labels_for_caller(
    runtime: OntologyRuntime,
    caller_actor: Actor | None,
    display: Mapping[str, Any] | None = None,
) -> list[str]:
    """Return human-readable Chinese labels of masked fields hidden from ``caller_actor``."""
    if caller_actor is None or caller_actor.role in ("system", "admin"):
        return []
    spec = runtime.spec
    disp = display if display is not None else (spec.display or {})
    fld_labels = disp.get("fields") or {}
    obj_labels = disp.get("objects") or {}
    out: list[str] = []
    seen: set[str] = set()
    for ot_name in spec.object_types:
        masked_map = spec.get_object_type_def(ot_name).masked_fields
        if not masked_map:
            continue
        ot_lbl = str(obj_labels.get(ot_name) or ot_name).strip()
        for fname, allowed_roles in masked_map.items():
            if caller_actor.role in set(allowed_roles or ()):
                continue
            f_lbl = str(fld_labels.get(f"{ot_name}.{fname}") or fld_labels.get(fname) or fname).strip()
            combined = f"{ot_lbl}·{f_lbl}" if ot_lbl and ot_lbl != f_lbl else f_lbl
            if combined and combined not in seen:
                seen.add(combined)
                out.append(combined)
    return out


def redact_text_for_caller(
    runtime: OntologyRuntime,
    caller_actor: Actor | None,
    text: str,
) -> str:
    """Deterministically scrub plaintext values of masked fields hidden from ``caller_actor``."""
    cleaned = str(text or "")
    if not cleaned or caller_actor is None or caller_actor.role in ("system", "admin"):
        return cleaned
    secret_literals: set[str] = set()
    secret_patterns: list[re.Pattern[str]] = []
    try:
        sys_obs = Actor(
            actor_id="caller-redact-obs",
            role="system",
            clearance_tags={"*"},
            actor_kind="service",
        )
        caller_role = caller_actor.role
        for ot_name, cls in runtime.spec.object_types.items():
            masked_map = runtime.spec.get_object_type_def(ot_name).masked_fields
            hidden_fields = [
                fname
                for fname, allowed_r in masked_map.items()
                if caller_role not in set(allowed_r or ())
            ]
            if not hidden_fields:
                continue
            for row in runtime.query_objects(cls, sys_obs):
                for fname in hidden_fields:
                    val = getattr(row, fname, None)
                    lits, pats = collect_masked_secret_patterns(val)
                    secret_literals.update(lits)
                    secret_patterns.extend(pats)
    except Exception:
        return cleaned
    return scrub_masked_secrets_in_text(
        cleaned,
        secret_literals,
        secret_patterns,
        replacement="（仅授权可见）",
    )


def describe_role_workbench(
    spec: OntologySpec,
    role_name: str,
    *,
    display: Mapping[str, Any] | None = None,
    model_title: str = "",
) -> RoleWorkbenchContract:
    """Deterministically project an internal Role's SOP and legal capability ceiling."""
    clean_role = str(role_name or "").strip()
    rdef: RoleDef | None = spec.roles.get(clean_role)
    if rdef is None:
        raise InvariantError(f"unknown role {clean_role!r}", code="UNKNOWN_ROLE")
    if rdef.kind != "internal":
        raise InvariantError(
            f"external role {clean_role!r} cannot open an internal role workbench",
            code="INVALID_PARAMETER",
        )

    disp = display if display is not None else (spec.display or {})
    role_labels = disp.get("roles") or {}
    act_labels = disp.get("actions") or {}
    fn_labels = disp.get("functions") or {}
    obj_labels = disp.get("objects") or {}
    field_labels = disp.get("fields") or {}

    r_label = str(role_labels.get(clean_role) or clean_role)
    wi_types = discover_work_item_types(spec)
    wi_names = {cls.__name__ for cls in wi_types} or {"WorkItem"}
    wi_ops = set(allowed_work_item_inbox_ops(spec))

    caps: list[RoleCapability] = []
    if rdef.accepts_external:
        caps.extend(
            [
                RoleCapability(
                    capability_id="search_public_catalog",
                    label_zh="查询对外公开目录",
                    description="检索对外可见目录记录（受视图投影与脱敏规则约束）。",
                    category="counter",
                    mutating=False,
                ),
                RoleCapability(
                    capability_id="list_requestable_actions",
                    label_zh="查看可申办外部业务",
                    description="列出外部访客通过本对外接待岗可申请办理的业务及必填参数。",
                    category="counter",
                    mutating=False,
                ),
                RoleCapability(
                    capability_id="update_form_draft",
                    label_zh="聊天回填表单草稿",
                    description="将对话中确认的选项与参数实时同步到左侧申请表单草稿（不直接落库）。",
                    category="counter",
                    mutating=False,
                ),
                RoleCapability(
                    capability_id="prepare_order_proposal",
                    label_zh="生成待确认申请摘要",
                    description="在确定性沙盘核验并生成待客户确认的要约摘要，不直接落库。",
                    category="counter",
                    mutating=False,
                ),
            ]
        )

    caps.append(
        RoleCapability(
            capability_id="query_objects",
            label_zh="查询本岗可见台账",
            description="按本岗 RLS 行级隔离与字段脱敏边界查询业务对象记录。",
            category="read",
            mutating=False,
        )
    )
    if wi_types:
        caps.extend(
            [
                RoleCapability(
                    capability_id="list_inbox",
                    label_zh="查看本岗待办收件箱",
                    description="列出指派给当前岗位的协同待办与审批工单。",
                    category="inbox",
                    mutating=False,
                ),
                RoleCapability(
                    capability_id="resolve_work_item",
                    label_zh="办结/驳回/升级工单",
                    description="依据岗位 SOP 核查上下文后对已认领工单执行办结、驳回或升级人工，须写明理由。",
                    category="inbox",
                    mutating=True,
                ),
                RoleCapability(
                    capability_id="open_work_item",
                    label_zh="发起/转派协同工单",
                    description="向允许的协同岗位发起执行或审批类协同工单。",
                    category="inbox",
                    mutating=True,
                ),
            ]
        )

    for fn_name, fn_def in sorted(spec.functions.items()):
        if not getattr(fn_def, "read_only", True):
            continue
        fn_zh = str(fn_labels.get(fn_name) or fn_name)
        caps.append(
            RoleCapability(
                capability_id=f"function:{fn_name}",
                label_zh=f"统计查询：{fn_zh}",
                description=str(getattr(fn_def, "description", "") or fn_zh),
                category="function",
                mutating=False,
            )
        )

    for act_name, act_def in sorted(spec.actions.items()):
        if _is_work_item_action(act_name, act_def, wi_names, wi_ops):
            continue
        if act_def.allowed_roles and clean_role not in act_def.allowed_roles:
            continue
        act_zh = str(act_labels.get(act_name) or act_name)
        touched_zh = "、".join(
            str(obj_labels.get(ot) or ot) for ot in (act_def.touched_object_types or ())
        )
        desc = str(getattr(act_def, "description", "") or act_zh)
        if touched_zh and touched_zh not in desc:
            desc = f"{desc}（作用于：{touched_zh}）"
        param_fields = getattr(getattr(act_def, "params", None), "model_fields", {}) or {}
        if param_fields:
            primary_ot = (act_def.touched_object_types or ("",))[0]
            param_hints: list[str] = []
            for pname, pinfo in list(param_fields.items())[:8]:
                p_lbl = str(
                    field_labels.get(f"{primary_ot}.{pname}")
                    or field_labels.get(pname)
                    or getattr(pinfo, "title", None)
                    or pname
                ).strip()
                req_tag = ", 必填" if pinfo.is_required() else ""
                if p_lbl and p_lbl != pname:
                    param_hints.append(f"{pname}({p_lbl}{req_tag})")
                else:
                    param_hints.append(f"{pname}({req_tag.lstrip(', ')})" if req_tag else pname)
            if param_hints:
                desc = f"{desc}；参数：{'、'.join(param_hints)}"
        caps.append(
            RoleCapability(
                capability_id=f"action:{act_name}",
                label_zh=f"办理动作：{act_zh}",
                description=desc,
                category="action",
                mutating=True,
            )
        )

    return RoleWorkbenchContract(
        role=clean_role,
        role_label=r_label,
        description=str(rdef.description or ""),
        sop=str(rdef.sop or "").strip(),
        accepts_external=bool(rdef.accepts_external),
        allowed_delegate_roles=tuple(rdef.allowed_delegate_roles),
        capabilities=tuple(caps),
        model_title=str(model_title or ""),
    )


def resolve_effective_capabilities(
    contract: RoleWorkbenchContract,
    mounted: MountedActor,
) -> tuple[str, ...]:
    """Return effective capability IDs intersecting M0 restriction with M1 role ceiling."""
    ceiling_ids = [c.capability_id for c in contract.capabilities]
    ceiling_set = set(ceiling_ids)
    if mounted.allowed_capabilities:
        selected = {cid for cid in mounted.allowed_capabilities if cid in ceiling_set}
    else:
        selected = set(ceiling_ids)

    if mounted.autonomy_mode == "COPILOT":
        cap_map = {c.capability_id: c for c in contract.capabilities}
        selected = {cid for cid in selected if not cap_map[cid].mutating}

    return tuple(cid for cid in ceiling_ids if cid in selected)


class ActorAdapterRegistry:
    """Thread-safe pure M2 registry mounting Actors onto external FDE ActorAdapters."""

    def __init__(self, *, max_inbox_hops: int = 5) -> None:
        self._lock = threading.RLock()
        self._max_inbox_hops = max(1, int(max_inbox_hops))
        self._adapters: dict[str, ActorAdapter] = {}
        self._default_counter_adapter: ActorAdapter | None = None
        self._mem_mounts: dict[str, dict[str, MountedActor]] = {}
        self._mem_historical_actors: dict[str, dict[str, dict[str, str]]] = {}

    def register_adapter(self, adapter_kind: str, adapter: ActorAdapter) -> None:
        kind = str(adapter_kind or getattr(adapter, "adapter_kind", "") or "").strip()
        if not kind:
            raise InvariantError("adapter_kind must not be empty", code="INVALID_PARAMETER")
        with self._lock:
            self._adapters[kind] = adapter

    def unregister_adapter(self, adapter_kind: str) -> None:
        with self._lock:
            self._adapters.pop(str(adapter_kind or "").strip(), None)

    def set_default_counter_adapter(self, adapter: ActorAdapter | None) -> None:
        with self._lock:
            self._default_counter_adapter = adapter

    def list_adapter_kinds(self) -> list[str]:
        with self._lock:
            return sorted(self._adapters.keys())

    def get_adapter(self, adapter_kind: str) -> ActorAdapter:
        with self._lock:
            adp = self._adapters.get(str(adapter_kind or "").strip())
            if adp is None:
                raise InvariantError(
                    f"actor adapter {adapter_kind!r} is not registered",
                    code="UNKNOWN_ACTOR_ADAPTER",
                )
            return adp

    @staticmethod
    def _instance_key(mdir: Path | None, instance_id: str) -> str:
        iid = str(instance_id or "main").strip().lower() or "main"
        if mdir is None:
            return f":memory:::{iid}"
        return f"{mdir.resolve()}:::{iid}"

    @staticmethod
    def _mounts_file(mdir: Path | None, instance_id: str) -> Path | None:
        if mdir is None:
            return None
        iid = str(instance_id or "main").strip().lower() or "main"
        return mdir / "instances" / f"{iid}.actor_mounts.json"

    def _load_unlocked(self, mdir: Path | None, instance_id: str) -> dict[str, MountedActor]:
        mfile = self._mounts_file(mdir, instance_id)
        if mfile is None:
            return dict(self._mem_mounts.get(self._instance_key(mdir, instance_id), {}))
        if not mfile.is_file():
            return {}
        try:
            raw = json.loads(mfile.read_text(encoding="utf-8"))
        except Exception:
            return {}
        out: dict[str, MountedActor] = {}
        for item in raw.get("mounts") or ():
            if not isinstance(item, Mapping):
                continue
            try:
                rec = MountedActor.model_validate(item)
                out[rec.actor_id] = rec
            except Exception:
                continue
        return out

    def _load_history_unlocked(
        self, mdir: Path | None, instance_id: str
    ) -> dict[str, dict[str, str]]:
        key = self._instance_key(mdir, instance_id)
        mfile = self._mounts_file(mdir, instance_id)
        if mfile is None:
            raw_hist = self._mem_historical_actors.get(key) or {}
            return {str(aid): dict(meta) for aid, meta in raw_hist.items()}
        if not mfile.is_file():
            return {}
        try:
            raw = json.loads(mfile.read_text(encoding="utf-8"))
        except Exception:
            return {}
        out: dict[str, dict[str, str]] = {}
        raw_hist_map = raw.get("historical_actors")
        if isinstance(raw_hist_map, Mapping):
            for aid, meta in raw_hist_map.items():
                if not isinstance(meta, Mapping):
                    continue
                aid_s = str(aid or "").strip()
                if not aid_s:
                    continue
                out[aid_s] = {
                    "display_name": str(meta.get("display_name") or "").strip(),
                    "role": str(meta.get("role") or "").strip(),
                }
        return out

    def _save_unlocked(
        self,
        mdir: Path | None,
        instance_id: str,
        mounts: Mapping[str, MountedActor],
        *,
        extra_history: Mapping[str, Mapping[str, str]] | None = None,
    ) -> None:
        key = self._instance_key(mdir, instance_id)
        hist = self._load_history_unlocked(mdir, instance_id)
        if extra_history:
            for aid, meta in extra_history.items():
                aid_s = str(aid or "").strip()
                if not aid_s or not isinstance(meta, Mapping):
                    continue
                prev = hist.get(aid_s, {})
                dn = str(meta.get("display_name") or prev.get("display_name") or "").strip()
                rl = str(meta.get("role") or prev.get("role") or "").strip()
                if dn or rl:
                    hist[aid_s] = {"display_name": dn, "role": rl}
        for m in mounts.values():
            dn = str(m.display_name or "").strip()
            rl = str(m.role or "").strip()
            if dn or rl:
                hist[m.actor_id] = {"display_name": dn, "role": rl}
        mfile = self._mounts_file(mdir, instance_id)
        if mfile is None:
            self._mem_mounts[key] = dict(mounts)
            self._mem_historical_actors[key] = hist
            return
        mfile.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "instance_id": str(instance_id or "main").strip().lower() or "main",
            "mounts": [m.model_dump(mode="json") for m in mounts.values()],
            "historical_actors": hist,
        }
        mfile.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def get_historical_actors(
        self, mdir: Path | None, instance_id: str
    ) -> dict[str, dict[str, str]]:
        """Return remembered ``{actor_id: {'display_name', 'role'}}`` across mounts and unmounts."""
        with self._lock:
            hist = self._load_history_unlocked(mdir, instance_id)
            for m in self._load_unlocked(mdir, instance_id).values():
                hist[m.actor_id] = {
                    "display_name": str(m.display_name or "").strip(),
                    "role": str(m.role or "").strip(),
                }
            return {aid: dict(meta) for aid, meta in hist.items()}

    def list_mounted(self, mdir: Path | None, instance_id: str) -> list[MountedActor]:
        with self._lock:
            return list(self._load_unlocked(mdir, instance_id).values())

    def get_mounted(self, mdir: Path | None, instance_id: str, actor_id: str) -> MountedActor:
        with self._lock:
            mounts = self._load_unlocked(mdir, instance_id)
            rec = mounts.get(str(actor_id or "").strip())
            if rec is None:
                raise ObjectNotFoundError(f"mounted actor {actor_id!r} not found")
            return rec

    def get_active_for_role(
        self,
        mdir: Path | None,
        instance_id: str,
        role_name: str,
        *,
        require_auto_inbox: bool = False,
    ) -> MountedActor | None:
        workers = self.get_active_actors_for_role(
            mdir,
            instance_id,
            role_name,
            require_auto_inbox=require_auto_inbox,
        )
        return workers[0] if workers else None

    def get_active_actors_for_role(
        self,
        mdir: Path | None,
        instance_id: str,
        role_name: str,
        *,
        require_auto_inbox: bool = False,
    ) -> list[MountedActor]:
        """Return all matching ``ONLINE`` mounted actors ordered with ``COPILOT`` before ``AUTO``."""
        clean_role = str(role_name or "").strip()
        with self._lock:
            matched = [
                m
                for m in self._load_unlocked(mdir, instance_id).values()
                if m.role == clean_role
                and m.status == "ONLINE"
                and (not require_auto_inbox or m.auto_inbox)
                and m.adapter_kind in self._adapters
            ]
        matched.sort(key=lambda m: (0 if m.autonomy_mode == "COPILOT" else 1, m.actor_id))
        return matched

    def mount_actor(
        self,
        *,
        spec: OntologySpec,
        mdir: Path | None,
        instance_id: str,
        role: str,
        adapter_kind: str = "",
        actor_id: str = "",
        display_name: str = "",
        unit_name: str = "",
        clearance_tags: Sequence[str] = ("*",),
        autonomy_mode: Literal["AUTO", "COPILOT"] = "AUTO",
        auto_inbox: bool = True,
        allowed_capabilities: Sequence[str] = (),
        adapter_options: Mapping[str, Any] | None = None,
        display: Mapping[str, Any] | None = None,
    ) -> MountedActor:
        contract = describe_role_workbench(spec, role, display=display)
        with self._lock:
            kinds = sorted(self._adapters.keys())
            clean_kind = str(adapter_kind or (kinds[0] if kinds else "")).strip()
            adp = self.get_adapter(clean_kind)

        opts = dict(adapter_options or {})
        validator = getattr(adp, "validate_options", None)
        if callable(validator):
            opts = dict(validator(opts) or opts)

        ceiling_ids = {c.capability_id for c in contract.capabilities}
        clean_caps = tuple(
            dict.fromkeys(str(c).strip() for c in allowed_capabilities if str(c).strip())
        )
        invalid_caps = [c for c in clean_caps if c not in ceiling_ids]
        if invalid_caps:
            raise InvariantError(
                f"capabilities {invalid_caps!r} exceed M1 legal boundary of role {contract.role!r}",
                code="CAPABILITY_EXCEEDS_ROLE_CEILING",
            )
        if autonomy_mode not in ("AUTO", "COPILOT"):
            raise InvariantError(
                f"invalid autonomy_mode {autonomy_mode!r}; expected 'AUTO' or 'COPILOT'",
                code="INVALID_PARAMETER",
            )
        clean_tags = tuple(
            dict.fromkeys(str(t).strip() for t in (clearance_tags or ("*",)) if str(t).strip())
        ) or ("*",)

        with self._lock:
            mounts = self._load_unlocked(mdir, instance_id)
            aid = str(actor_id or "").strip()
            if not aid:
                base = f"agt-{contract.role.replace('_', '-')}"
                aid = base
                idx = 2
                while aid in mounts:
                    aid = f"{base}-{idx}"
                    idx += 1
            elif not _ACTOR_ID_RE.match(aid):
                raise InvariantError(f"invalid actor_id {aid!r}", code="INVALID_PARAMETER")
            elif aid in mounts:
                raise InvariantError(f"mounted actor {aid!r} already exists", code="INVALID_PARAMETER")

            now_ts = round(time.time(), 3)
            rec = MountedActor(
                actor_id=aid,
                display_name=str(display_name or "").strip() or f"{contract.role_label}（数字员工）",
                role=contract.role,
                unit_name=str(unit_name or "").strip(),
                clearance_tags=clean_tags,
                adapter_kind=clean_kind,
                status="ONLINE",
                autonomy_mode=autonomy_mode,
                auto_inbox=bool(auto_inbox),
                allowed_capabilities=clean_caps,
                adapter_options=opts,
                mounted_at=now_ts,
                last_active_at=now_ts,
                turn_count=0,
                handled_work_items={},
            )
            mounts[aid] = rec
            self._save_unlocked(mdir, instance_id, mounts)
        return rec

    def update_mount(
        self,
        *,
        spec: OntologySpec,
        mdir: Path | None,
        instance_id: str,
        actor_id: str,
        display_name: str | None = None,
        unit_name: str | None = None,
        clearance_tags: Sequence[str] | None = None,
        autonomy_mode: Literal["AUTO", "COPILOT"] | None = None,
        auto_inbox: bool | None = None,
        allowed_capabilities: Sequence[str] | None = None,
        adapter_options: Mapping[str, Any] | None = None,
        status: Literal["ONLINE", "PAUSED"] | None = None,
        display: Mapping[str, Any] | None = None,
    ) -> MountedActor:
        with self._lock:
            mounts = self._load_unlocked(mdir, instance_id)
            cur = mounts.get(str(actor_id or "").strip())
            if cur is None:
                raise ObjectNotFoundError(f"mounted actor {actor_id!r} not found")
            contract = describe_role_workbench(spec, cur.role, display=display)
            upd: dict[str, Any] = {}
            if display_name is not None:
                clean_dn = str(display_name).strip()
                if not clean_dn:
                    raise InvariantError("display_name must not be empty", code="INVALID_PARAMETER")
                upd["display_name"] = clean_dn
            if unit_name is not None:
                upd["unit_name"] = str(unit_name).strip()
            if clearance_tags is not None:
                upd["clearance_tags"] = tuple(
                    dict.fromkeys(str(t).strip() for t in clearance_tags if str(t).strip())
                ) or ("*",)
            if autonomy_mode is not None:
                if autonomy_mode not in ("AUTO", "COPILOT"):
                    raise InvariantError(f"invalid autonomy_mode {autonomy_mode!r}", code="INVALID_PARAMETER")
                upd["autonomy_mode"] = autonomy_mode
            if auto_inbox is not None:
                upd["auto_inbox"] = bool(auto_inbox)
            if allowed_capabilities is not None:
                clean_caps = tuple(
                    dict.fromkeys(str(c).strip() for c in allowed_capabilities if str(c).strip())
                )
                ceiling_ids = {c.capability_id for c in contract.capabilities}
                invalid = [c for c in clean_caps if c not in ceiling_ids]
                if invalid:
                    raise InvariantError(
                        f"capabilities {invalid!r} exceed M1 legal boundary of role {cur.role!r}",
                        code="CAPABILITY_EXCEEDS_ROLE_CEILING",
                    )
                upd["allowed_capabilities"] = clean_caps
            if adapter_options is not None:
                adp = self._adapters.get(cur.adapter_kind)
                opts = dict(adapter_options)
                if adp is not None and callable(getattr(adp, "validate_options", None)):
                    opts = dict(adp.validate_options(opts) or opts)  # type: ignore[attr-defined]
                upd["adapter_options"] = opts
            if status is not None:
                if status not in ("ONLINE", "PAUSED"):
                    raise InvariantError(f"invalid status {status!r}", code="INVALID_PARAMETER")
                upd["status"] = status
            updated = cur.model_copy(update=upd)
            mounts[cur.actor_id] = updated
            self._save_unlocked(mdir, instance_id, mounts)
            return updated

    def set_status(
        self,
        mdir: Path | None,
        instance_id: str,
        actor_id: str,
        status: Literal["ONLINE", "PAUSED"],
    ) -> MountedActor:
        if status not in ("ONLINE", "PAUSED"):
            raise InvariantError(f"invalid status {status!r}", code="INVALID_PARAMETER")
        with self._lock:
            mounts = self._load_unlocked(mdir, instance_id)
            cur = mounts.get(str(actor_id or "").strip())
            if cur is None:
                raise ObjectNotFoundError(f"mounted actor {actor_id!r} not found")
            updated = cur.model_copy(update={"status": status})
            mounts[cur.actor_id] = updated
            self._save_unlocked(mdir, instance_id, mounts)
            return updated

    def unmount_actor(self, mdir: Path | None, instance_id: str, actor_id: str) -> MountedActor:
        with self._lock:
            mounts = self._load_unlocked(mdir, instance_id)
            removed = mounts.pop(str(actor_id or "").strip(), None)
            if removed is None:
                raise ObjectNotFoundError(f"mounted actor {actor_id!r} not found")
            self._save_unlocked(
                mdir,
                instance_id,
                mounts,
                extra_history={
                    removed.actor_id: {
                        "display_name": removed.display_name,
                        "role": removed.role,
                    }
                },
            )
            return removed

    def unmount_by_role(self, mdir: Path | None, instance_id: str, role_name: str) -> list[str]:
        clean_role = str(role_name or "").strip()
        removed: list[str] = []
        removed_hist: dict[str, dict[str, str]] = {}
        with self._lock:
            mounts = self._load_unlocked(mdir, instance_id)
            kept: dict[str, MountedActor] = {}
            for aid, rec in mounts.items():
                if rec.role == clean_role:
                    removed.append(aid)
                    removed_hist[aid] = {"display_name": rec.display_name, "role": rec.role}
                else:
                    kept[aid] = rec
            if removed:
                self._save_unlocked(mdir, instance_id, kept, extra_history=removed_hist)
        return removed

    def record_activity(
        self,
        mdir: Path | None,
        instance_id: str,
        actor_id: str,
        *,
        increment_turn: bool = True,
        work_item_entry: tuple[str, dict[str, Any]] | None = None,
    ) -> MountedActor | None:
        with self._lock:
            mounts = self._load_unlocked(mdir, instance_id)
            cur = mounts.get(actor_id)
            if cur is None:
                return None
            handled = dict(cur.handled_work_items)
            if work_item_entry is not None:
                handled[work_item_entry[0]] = work_item_entry[1]
            updated = cur.model_copy(
                update={
                    "turn_count": cur.turn_count + (1 if increment_turn else 0),
                    "last_active_at": round(time.time(), 3),
                    "handled_work_items": handled,
                }
            )
            mounts[cur.actor_id] = updated
            self._save_unlocked(mdir, instance_id, mounts)
            return updated

    def cleanup_instance(self, mdir: Path | None, instance_id: str) -> None:
        iid = str(instance_id or "main").strip().lower() or "main"
        with self._lock:
            self._mem_mounts.pop(self._instance_key(mdir, iid), None)
            self._mem_historical_actors.pop(self._instance_key(mdir, iid), None)
            adapters = list(self._adapters.values())
        for adp in adapters:
            try:
                adp.cleanup_instance(instance_id=iid, model_dir=mdir)
            except Exception:
                pass
        if mdir is not None:
            mfile = self._mounts_file(mdir, iid)
            if mfile is not None and mfile.exists():
                try:
                    mfile.unlink()
                except OSError:
                    pass

    def clone_instance(
        self,
        mdir: Path | None,
        src_instance_id: str,
        dst_instance_id: str,
    ) -> None:
        src_mounts = self.list_mounted(mdir, src_instance_id)
        src_hist = self.get_historical_actors(mdir, src_instance_id)
        self.cleanup_instance(mdir, dst_instance_id)
        if not src_mounts and not src_hist:
            return
        now_ts = round(time.time(), 3)
        cloned: dict[str, MountedActor] = {}
        for m in src_mounts:
            cloned[m.actor_id] = m.model_copy(
                update={
                    "mounted_at": now_ts,
                    "last_active_at": now_ts,
                    "turn_count": 0,
                    "handled_work_items": {},
                }
            )
        with self._lock:
            self._save_unlocked(mdir, dst_instance_id, cloned, extra_history=src_hist)

    def serialize_for_snapshot(
        self,
        spec: OntologySpec,
        mdir: Path | None,
        instance_id: str,
        *,
        display: Mapping[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        disp = display if display is not None else (spec.display or {})
        role_labels = disp.get("roles") or {}
        mounts = self.list_mounted(mdir, instance_id)
        out: list[dict[str, Any]] = []
        for m in mounts:
            if m.role not in spec.roles or spec.roles[m.role].kind != "internal":
                continue
            contract = describe_role_workbench(spec, m.role, display=disp)
            eff_caps = resolve_effective_capabilities(contract, m)
            esc_statuses = {"auto_escalated", "escalate", "escalated"}
            escalated_cnt = sum(
                1
                for v in m.handled_work_items.values()
                if str((v or {}).get("status") or (v or {}).get("decision") or "").strip().lower() in esc_statuses
            )
            handled_cnt = max(0, len(m.handled_work_items) - escalated_cnt)
            recent = sorted(
                ({"item_id": k, **v} for k, v in m.handled_work_items.items()),
                key=lambda x: float(x.get("at", 0.0)),
                reverse=True,
            )[:4]
            out.append(
                {
                    "actor_id": m.actor_id,
                    "display_name": m.display_name,
                    "role": m.role,
                    "role_label": str(role_labels.get(m.role) or m.role),
                    "unit_name": m.unit_name,
                    "clearance_tags": list(m.clearance_tags),
                    "adapter_kind": m.adapter_kind,
                    "status": m.status,
                    "autonomy_mode": m.autonomy_mode,
                    "auto_inbox": bool(m.auto_inbox),
                    "allowed_capabilities": list(m.allowed_capabilities),
                    "effective_capabilities": list(eff_caps),
                    "effective_capability_count": len(eff_caps),
                    "ceiling_capability_count": len(contract.capabilities),
                    "turn_count": m.turn_count,
                    "handled_count": handled_cnt,
                    "escalated_count": escalated_cnt,
                    "recent_handled": recent,
                }
            )
        return out

    async def dispatch_counter_turn(
        self,
        *,
        protocol: CounterNegotiationProtocol,
        session_id: str,
        external_actor: Actor,
        utterance: str,
        run_with_runtime: Callable[[Callable[[OntologyRuntime], Any]], Any],
        mdir: Path | None,
        instance_id: str,
        peer_data: PeerMasterData | None = None,
        target_action: str | None = None,
        proposed_params: Mapping[str, Any] | None = None,
        referenced_records: Sequence[tuple[str, str, int]] | None = None,
        display: Mapping[str, Any] | None = None,
        agent_mode: str = "auto",
        interaction_mode: Literal["auto", "chat", "form"] = "auto",
        model_title: str = "",
    ) -> CounterTurnResult:
        sess_existing = protocol.get_session(session_id)
        workbench = run_with_runtime(
            lambda rt: describe_role_workbench(
                rt.spec,
                sess_existing.counter_role,
                display=display or rt.spec.display,
                model_title=model_title,
            )
        )
        mounted = self.get_active_for_role(mdir, instance_id, sess_existing.counter_role)
        adp: ActorAdapter | None = None
        with self._lock:
            if mounted is not None:
                adp = self._adapters.get(mounted.adapter_kind)
            elif self._default_counter_adapter is not None:
                adp = self._default_counter_adapter

        if adp is not None:
            req = CounterTurnRequest(
                protocol=protocol,
                session_id=session_id,
                external_actor=external_actor,
                utterance=utterance,
                run_with_runtime=run_with_runtime,
                workbench=workbench,
                mounted_actor=mounted,
                peer_data=peer_data,
                target_action=target_action,
                proposed_params=proposed_params,
                referenced_records=referenced_records,
                display=display,
                agent_mode=agent_mode,
                interaction_mode=interaction_mode,
                instance_id=instance_id,
                model_dir=mdir,
            )
            res = await adp.handle_counter_turn(req)
            if mounted is not None:
                self.record_activity(mdir, instance_id, mounted.actor_id, increment_turn=True)
            return res

        # Deterministic pure-ontology fallback when no external ActorAdapter is registered
        if interaction_mode == "chat" and str(utterance or "").strip():
            turn = run_with_runtime(
                lambda rt: protocol.consult_turn(
                    rt,
                    session_id,
                    external_actor,
                    utterance,
                    peer_data=peer_data,
                    target_action=target_action,
                    proposed_params=proposed_params,
                    referenced_records=referenced_records,
                    display=display,
                )
            )
            return CounterTurnResult(
                turn=turn,
                session=protocol.get_session(session_id),
                mode_used="deterministic_consult",
                model_used="",
                tool_calls_count=0,
            )

        def _det(rt: OntologyRuntime) -> NegotiationTurn:
            return protocol.exchange_turn(
                rt,
                session_id,
                external_actor,
                utterance,
                peer_data=peer_data,
                target_action=target_action,
                proposed_params=proposed_params,
                referenced_records=referenced_records,
                display=display,
            )

        turn = run_with_runtime(_det)
        return CounterTurnResult(
            turn=turn,
            session=protocol.get_session(session_id),
            mode_used="deterministic",
            model_used="",
            tool_calls_count=0,
        )

    async def dispatch_direct_message(
        self,
        *,
        mdir: Path | None,
        instance_id: str,
        actor_id: str,
        message: str,
        run_with_runtime: Callable[[Callable[[OntologyRuntime], Any]], Any],
        display: Mapping[str, Any] | None = None,
        model_title: str = "",
        caller_actor: Actor | None = None,
    ) -> DirectMessageResult:
        clean_msg = str(message or "").strip()
        if not clean_msg:
            raise InvariantError("message must not be empty", code="INVALID_PARAMETER")
        mounted = self.get_mounted(mdir, instance_id, actor_id)
        if mounted.status != "ONLINE":
            raise InvariantError(f"mounted actor {mounted.actor_id!r} is paused", code="ACTOR_PAUSED")
        adp = self.get_adapter(mounted.adapter_kind)
        workbench = run_with_runtime(
            lambda rt: describe_role_workbench(
                rt.spec,
                mounted.role,
                display=display or rt.spec.display,
                model_title=model_title,
            )
        )
        res = await adp.handle_direct_message(
            DirectMessageRequest(
                message=clean_msg,
                workbench=workbench,
                mounted_actor=mounted,
                run_with_runtime=run_with_runtime,
                display=display,
                instance_id=instance_id,
                model_dir=mdir,
                caller_actor=caller_actor,
            )
        )
        if caller_actor is not None and caller_actor.role not in ("system", "admin"):
            def _scrub(rt: OntologyRuntime) -> tuple[str, list[dict[str, str]]]:
                safe_reply = redact_text_for_caller(rt, caller_actor, res.reply)
                safe_hist: list[dict[str, str]] = []
                for item in res.history or ():
                    if isinstance(item, Mapping):
                        role_k = str(item.get("role") or "")
                        content_v = str(item.get("content") or "")
                        if role_k == "assistant":
                            content_v = redact_text_for_caller(rt, caller_actor, content_v)
                        safe_hist.append({"role": role_k, "content": content_v})
                return safe_reply, safe_hist

            safe_reply, safe_hist = run_with_runtime(_scrub)
            res = res.model_copy(update={"reply": safe_reply, "history": safe_hist})
        self.record_activity(mdir, instance_id, mounted.actor_id, increment_turn=True)
        return res

    async def dispatch_inbox_events(
        self,
        *,
        mdir: Path | None,
        instance_id: str,
        run_with_runtime: Callable[[Callable[[OntologyRuntime], Any]], Any],
        seed_item_ids: Sequence[str] = (),
        target_actor_id: str | None = None,
        display: Mapping[str, Any] | None = None,
        model_title: str = "",
        allow_in_pytest: bool = False,
        max_hops: int | None = None,
    ) -> dict[str, Any]:
        """Event-driven WorkItem BFS dispatcher (atomic CLAIM, per-item dedup, hop limit)."""
        hop_cap = max(1, int(max_hops if max_hops is not None else self._max_inbox_hops))
        clean_seeds = [str(s).strip() for s in seed_item_ids if str(s).strip()]

        def _discover_open(rt: OntologyRuntime) -> list[tuple[str, str]]:
            wi_cls = rt.spec.object_types.get("WorkItem") or (
                discover_work_item_types(rt.spec) or [None]
            )[0]
            if wi_cls is None:
                return []
            sys_obs = Actor(actor_id="aa-dispatcher-obs", role="system", clearance_tags={"*"})
            out_list: list[tuple[str, str]] = []
            if clean_seeds:
                for iid in clean_seeds:
                    try:
                        wobj = rt.get_object(wi_cls, iid, sys_obs)
                    except Exception:
                        continue
                    if str(getattr(wobj, "status", "") or "").upper() == "OPEN":
                        out_list.append((iid, str(getattr(wobj, "assignee_role", "") or "")))
            else:
                for wobj in rt.query_objects(wi_cls, sys_obs):
                    if str(getattr(wobj, "status", "") or "").upper() == "OPEN":
                        out_list.append(
                            (
                                str(wobj.primary_key_value()),
                                str(getattr(wobj, "assignee_role", "") or ""),
                            )
                        )
            return out_list

        initial = run_with_runtime(_discover_open)
        queue: deque[tuple[str, str, int]] = deque((iid, rname, 1) for iid, rname in initial)
        seen_ids: set[str] = set()
        reports: list[dict[str, Any]] = []
        hop_limit_reached = False
        in_pytest = bool(os.environ.get("PYTEST_CURRENT_TEST"))

        while queue:
            iid, assignee_role, hop = queue.popleft()
            if iid in seen_ids:
                continue
            if hop > hop_cap:
                hop_limit_reached = True
                break
            seen_ids.add(iid)

            if target_actor_id:
                cand = self.get_mounted(mdir, instance_id, target_actor_id)
                role_workers = (
                    [cand]
                    if (
                        cand.role == assignee_role
                        and cand.status == "ONLINE"
                        and cand.adapter_kind in self._adapters
                    )
                    else []
                )
            else:
                role_workers = self.get_active_actors_for_role(
                    mdir, instance_id, assignee_role, require_auto_inbox=True
                )
            if not role_workers:
                continue

            advice_notes_for_item: list[str] = []
            for mounted in role_workers:
                if iid in mounted.handled_work_items:
                    prev_entry = mounted.handled_work_items.get(iid)
                    if mounted.autonomy_mode == "COPILOT" and isinstance(prev_entry, Mapping):
                        prev_sum = str(prev_entry.get("summary") or "").strip()
                        if prev_sum:
                            advice_notes_for_item.append(
                                f"{mounted.display_name or mounted.actor_id}：{prev_sum}"
                            )
                    reports.append(
                        {
                            "skipped": True,
                            "reason": "already_handled",
                            "item_id": iid,
                            "actor_id": mounted.actor_id,
                        }
                    )
                    continue

                adp = self._adapters.get(mounted.adapter_kind)
                if adp is None:
                    continue
                if in_pytest and not allow_in_pytest and not getattr(adp, "allow_in_pytest", False):
                    reports.append(
                        {
                            "skipped": True,
                            "reason": "pytest_guard",
                            "item_id": iid,
                            "actor_id": mounted.actor_id,
                        }
                    )
                    continue

                mounted_actor = mounted.to_actor()

                def _preflight_and_claim(rt: OntologyRuntime, _iid: str = iid, _m: MountedActor = mounted, _ma: Actor = mounted_actor) -> dict[str, Any]:
                    wi_cls = rt.spec.object_types.get("WorkItem") or (
                        discover_work_item_types(rt.spec) or [None]
                    )[0]
                    if wi_cls is None:
                        return {"ok": False, "reason": "no_work_item_type"}
                    wi_obj = rt.get_object(wi_cls, _iid, _ma)
                    if str(getattr(wi_obj, "assignee_role", "") or "") != _m.role:
                        return {"ok": False, "reason": "role_mismatch"}
                    st = str(getattr(wi_obj, "status", "") or "").upper()
                    if st != "OPEN":
                        return {"ok": False, "reason": f"status_{st.lower()}"}
                    if _m.autonomy_mode == "AUTO" and "claim_work_item" in rt.spec.actions:
                        try:
                            rt.submit_action(
                                f"aa-claim-{_iid}-{uuid.uuid4().hex[:8]}",
                                "claim_work_item",
                                {"item_id": _iid},
                                _ma,
                            )
                        except OpenOntologyError as exc:
                            return {"ok": False, "reason": f"claim_failed:{getattr(exc, 'code', exc)}"}
                        wi_obj = rt.get_object(wi_cls, _iid, _ma)
                    wb = describe_role_workbench(
                        rt.spec,
                        _m.role,
                        display=display or rt.spec.display,
                        model_title=model_title,
                    )
                    return {"ok": True, "wi_dump": wi_obj.model_dump(mode="json"), "workbench": wb}

                try:
                    prep = run_with_runtime(_preflight_and_claim)
                except Exception as exc:
                    reports.append(
                        {
                            "skipped": True,
                            "reason": f"preflight_error:{exc}",
                            "item_id": iid,
                            "actor_id": mounted.actor_id,
                        }
                    )
                    continue
                if not prep.get("ok"):
                    reports.append(
                        {
                            "skipped": True,
                            "reason": str(prep.get("reason") or "skipped"),
                            "item_id": iid,
                            "actor_id": mounted.actor_id,
                        }
                    )
                    continue

                if advice_notes_for_item and isinstance(prep.get("wi_dump"), dict):
                    prep["wi_dump"]["copilot_advice"] = "；".join(advice_notes_for_item)

                req = WorkItemDispatchRequest(
                    item_id=iid,
                    work_item_data=prep["wi_dump"],
                    workbench=prep["workbench"],
                    mounted_actor=mounted,
                    run_with_runtime=run_with_runtime,
                    display=display,
                    instance_id=instance_id,
                    model_dir=mdir,
                )
                try:
                    res = await adp.handle_work_item(req)
                    effective_decision = res.decision
                    if mounted.autonomy_mode == "COPILOT" and str(res.summary or "").strip():
                        advice_notes_for_item.append(
                            f"{mounted.display_name or mounted.actor_id}：{str(res.summary).strip()}"
                        )
                    if mounted.autonomy_mode == "AUTO" and not res.created_work_items:
                        def _auto_escalate_if_stuck(
                            rt: OntologyRuntime,
                            _iid: str = iid,
                            _m: MountedActor = mounted,
                            _ma: Actor = mounted_actor,
                            _summary: str = res.summary,
                        ) -> bool:
                            wi_cls = rt.spec.object_types.get("WorkItem") or (
                                discover_work_item_types(rt.spec) or [None]
                            )[0]
                            if wi_cls is None or "escalate_work_item" not in rt.spec.actions:
                                return False
                            cur_wi = rt.get_object(wi_cls, _iid, _ma)
                            if str(getattr(cur_wi, "status", "") or "").upper() != "CLAIMED":
                                return False
                            rt.submit_action(
                                f"aa-autoesc-{_iid}-{uuid.uuid4().hex[:8]}",
                                "escalate_work_item",
                                {
                                    "item_id": _iid,
                                    "resolution_note": f"数字员工「{_m.display_name}」未能自动完成本次办理，已转交人工复核处理。",
                                },
                                _ma,
                            )
                            return True

                        try:
                            if run_with_runtime(_auto_escalate_if_stuck):
                                effective_decision = "auto_escalated"
                        except Exception:
                            pass
                    self.record_activity(
                        mdir,
                        instance_id,
                        mounted.actor_id,
                        increment_turn=True,
                        work_item_entry=(
                            iid,
                            {
                                "status": effective_decision,
                                "summary": res.summary[:200],
                                "model": res.model_used,
                                "at": round(time.time(), 3),
                            },
                        ),
                    )
                    reports.append(
                        {
                            "skipped": False,
                            "item_id": iid,
                            "actor_id": mounted.actor_id,
                            "role": mounted.role,
                            "autonomy_mode": mounted.autonomy_mode,
                            "decision": effective_decision,
                            "tool_calls_count": res.tool_calls_count,
                            "created_work_items": list(res.created_work_items),
                            "summary": res.summary[:300],
                        }
                    )
                    for child_iid in res.created_work_items:
                        if child_iid not in seen_ids:
                            def _lookup_child(rt: OntologyRuntime, _cid: str = child_iid) -> str:
                                wi_cls = rt.spec.object_types.get("WorkItem")
                                if wi_cls is None:
                                    return ""
                                try:
                                    obj = rt.get_object(
                                        wi_cls,
                                        _cid,
                                        Actor(actor_id="aa-dispatcher-obs", role="system", clearance_tags={"*"}),
                                    )
                                    return str(getattr(obj, "assignee_role", "") or "")
                                except Exception:
                                    return ""

                            c_role = run_with_runtime(_lookup_child)
                            if c_role:
                                queue.append((child_iid, c_role, hop + 1))
                except Exception as exc:
                    if mounted.autonomy_mode == "AUTO":
                        def _escalate_err(rt: OntologyRuntime, _iid: str = iid, _m: MountedActor = mounted, _ma: Actor = mounted_actor, _e: Exception = exc) -> None:
                            if "escalate_work_item" in rt.spec.actions:
                                rt.submit_action(
                                    f"aa-esc-{_iid}-{uuid.uuid4().hex[:8]}",
                                    "escalate_work_item",
                                    {
                                        "item_id": _iid,
                                        "resolution_note": f"数字员工「{_m.display_name}」自动处理异常，已转交人工复核：{_e}",
                                    },
                                    _ma,
                                )

                        try:
                            run_with_runtime(_escalate_err)
                        except Exception:
                            pass
                    self.record_activity(
                        mdir,
                        instance_id,
                        mounted.actor_id,
                        increment_turn=True,
                        work_item_entry=(
                            iid,
                            {"status": "error_escalated", "summary": str(exc)[:200], "at": round(time.time(), 3)},
                        ),
                    )
                    reports.append(
                        {
                            "skipped": False,
                            "item_id": iid,
                            "actor_id": mounted.actor_id,
                            "decision": "error_escalated",
                            "error": str(exc),
                        }
                    )

        return {
            "ok": True,
            "skipped": False,
            "processed_count": sum(1 for r in reports if not r.get("skipped")),
            "hop_limit_reached": hop_limit_reached,
            "processed": reports,
        }


__all__ = [
    "ActorAdapter",
    "ActorAdapterRegistry",
    "CounterTurnRequest",
    "CounterTurnResult",
    "DirectMessageRequest",
    "DirectMessageResult",
    "MountedActor",
    "RoleCapability",
    "RoleWorkbenchContract",
    "WorkItemDispatchRequest",
    "WorkItemDispatchResult",
    "describe_role_workbench",
    "resolve_effective_capabilities",
]
