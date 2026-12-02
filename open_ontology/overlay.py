"""Code-First Monotonic Customer Overlay Builder (Pure M2, <= 350 lines).

Strictly additive / monotonic Python API over a frozen base ``OntologySpec``
for Git PR + CI workflows (never a sandbox for untrusted Web hot-exec code).
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal

from pydantic import BaseModel, create_model

from .spec import ActionDef, InvariantError, ObjectProperty, ObjectType, OntologySpec, extract_object_property_meta

__all__ = ["OverlayBuilder"]

_CARD_SUPERSETS: dict[str, frozenset[str]] = {
    "many-to-many": frozenset({"many-to-many", "many-to-one", "one-to-many", "one-to-one"}),
    "many-to-one": frozenset({"many-to-one", "one-to-one"}),
    "one-to-many": frozenset({"one-to-many", "one-to-one"}),
    "one-to-one": frozenset({"one-to-one"}),
}


def _clone_object_type(
    base_cls: type[ObjectType],
    *,
    extra_fields: Mapping[str, tuple[Any, Any]] | None = None,
    extra_non_negative: Sequence[str] = (),
    extra_security_tags: Sequence[str] = (),
    extra_owned_fields: Sequence[str] = (),
    extra_masked_fields: Mapping[str, Sequence[str]] | None = None,
    extra_indexed_fields: Sequence[str] = (),
    initial_statuses: tuple[str, ...] | None = None,
    transitions: dict[str, tuple[str, ...]] | None = None,
) -> type[ObjectType]:
    cloned: type[ObjectType] = create_model(
        base_cls.__name__, __base__=base_cls, __module__="open_ontology_overlay", **dict(extra_fields or {})
    )
    cloned.__primary_key__ = base_cls.primary_key_name()
    cloned.__aggregate_root__ = base_cls.is_aggregate_root()
    cloned.__append_only__ = base_cls.is_append_only()
    cloned.__read_only_source__ = base_cls.is_read_only_source()
    if base_cls.is_fully_owned():
        cloned.__owned__ = True
    else:
        owned = dict(base_cls.owned_field_defaults())
        for fn in extra_owned_fields:
            raw_def = extra_fields[fn][1] if (extra_fields and fn in extra_fields) else cloned.model_fields[fn].default
            owned[fn] = None if raw_def is ... else raw_def
        cloned.__owned__ = owned if owned else False
    for attr, default in (("__title__", None), ("__status_field__", None), ("__deletable_statuses__", None)):
        setattr(cloned, attr, getattr(base_cls, attr, default))
    if getattr(base_cls, "__extends_type__", None):
        cloned.__extends_type__ = getattr(base_cls, "__extends_type__")
    for d_attr in ("__masked_fields__", "__mask_defaults__", "__voucher_delta_rules__", "__object_properties__"):
        setattr(cloned, d_attr, dict(getattr(base_cls, d_attr, {}) or {}))
    cloned.__interfaces__ = tuple(getattr(base_cls, "__interfaces__", ()) or ())
    cloned.__view_tags__ = tuple(getattr(base_cls, "__view_tags__", ()) or ())
    cloned.__initial_statuses__ = initial_statuses if initial_statuses is not None else getattr(base_cls, "__initial_statuses__", None)
    cloned.__transitions__ = dict(transitions) if transitions is not None else dict(getattr(base_cls, "__transitions__", {}) or {})
    cloned.__non_negative_fields__ = tuple(dict.fromkeys([*(getattr(base_cls, "__non_negative_fields__", ()) or ()), *extra_non_negative]))
    cloned.__security_tag_fields__ = tuple(dict.fromkeys([*(getattr(base_cls, "__security_tag_fields__", ()) or ()), *extra_security_tags]))
    if extra_masked_fields:
        cloned.__masked_fields__.update({k: tuple(v) for k, v in extra_masked_fields.items()})
    cloned.__indexed_fields__ = tuple(dict.fromkeys([*(getattr(base_cls, "__indexed_fields__", ()) or ()), *extra_indexed_fields]))
    if set(cloned.__indexed_fields__) & set(cloned.__masked_fields__):
        raise InvariantError(f"{base_cls.__name__} masked fields cannot be indexed: {sorted(set(cloned.__indexed_fields__) & set(cloned.__masked_fields__))}", code="MASKED_FIELD_INDEX_FORBIDDEN")
    return cloned


def _validate_fsm_liveness(
    ot_name: str,
    initial_statuses: Sequence[str],
    transitions: Mapping[str, Sequence[str]],
    *,
    require_terminal: bool = False,
) -> None:
    states = set(transitions.keys())
    if not initial_statuses or any(s not in states for s in initial_statuses):
        raise InvariantError(f"{ot_name}: invalid initial_statuses {list(initial_statuses)!r}", code="OVERLAY_FSM_DEAD_END")
    for src, dsts in transitions.items():
        if any(dst not in states for dst in dsts):
            raise InvariantError(f"{ot_name}: transition from {src!r} targets undeclared state", code="OVERLAY_FSM_DEAD_END")
    reachable: set[str] = set()
    queue = list(initial_statuses)
    while queue:
        cur = queue.pop(0)
        if cur not in reachable:
            reachable.add(cur)
            queue.extend(n for n in transitions.get(cur, ()) if n not in reachable)
    terminals = {st for st, dsts in transitions.items() if not dsts}
    if require_terminal and not (reachable & terminals):
        raise InvariantError(f"{ot_name}: narrowed FSM lost all reachable terminal states", code="OVERLAY_FSM_DEAD_END")
    if terminals:
        can_finish = set(terminals)
        changed = True
        while changed:
            changed = False
            for st, dsts in transitions.items():
                if st not in can_finish and any(d in can_finish for d in dsts):
                    can_finish.add(st)
                    changed = True
        traps = sorted(reachable - can_finish)
        if traps:
            raise InvariantError(f"{ot_name}: FSM dead-end trap states {traps}", code="OVERLAY_FSM_DEAD_END")


class OverlayBuilder:
    """Strictly monotonic Python builder layered over an immutable base ``OntologySpec``."""

    def __init__(self, base_spec: OntologySpec, *, overlay_id: str = "customer_overlay", require_x_prefix: bool = True) -> None:
        self.overlay_id = str(overlay_id).strip() or "customer_overlay"
        self.require_x_prefix = bool(require_x_prefix)
        self._spec = OntologySpec(read_only_source=base_spec.read_only_source, extends=(base_spec,))
        self._spec.display = copy.deepcopy(self._spec.display)
        existing_disjoint = tuple(getattr(base_spec, "__disjoint_types__", ()) or ())
        if existing_disjoint:
            setattr(self._spec, "__disjoint_types__", existing_disjoint)
        self._relation_bounds: dict[tuple[str, str], tuple[int, int | None]] = {}

    @staticmethod
    def _ot_name(cls_or_name: type[ObjectType] | str) -> str:
        return cls_or_name.__name__ if isinstance(cls_or_name, type) else str(cls_or_name)

    def get_object_type(self, name: str) -> type[ObjectType]:
        return self._spec.get_object_type(name)

    def add_role(self, name: str, description: str = "", *, kind: Literal["internal", "external"] = "internal", accepts_external: bool = False, allowed_target_roles: Sequence[str] = (), allowed_delegate_roles: Sequence[str] = ()) -> "OverlayBuilder":
        clean = str(name).strip()
        if not clean or clean in self._spec.roles:
            raise InvariantError(f"role {name!r} is empty or already exists", code="OVERLAY_ROLE_COLLISION")
        self._spec.role(clean, description, kind=kind, accepts_external=accepts_external, allowed_target_roles=allowed_target_roles, allowed_delegate_roles=allowed_delegate_roles)
        return self

    def add_object_type(self, cls: type[ObjectType]) -> type[ObjectType]:
        ot_name = cls.__name__
        if ot_name in self._spec.object_types or ot_name in self._spec.abstract_types:
            raise InvariantError(f"object type {ot_name!r} already exists in spec", code="OVERLAY_TYPE_COLLISION")
        parent_cls = next((self._spec.object_types[b.__name__] for b in cls.__mro__[1:] if b.__name__ in self._spec.object_types), None)
        if parent_cls is not None:
            if cls.primary_key_name() != parent_cls.primary_key_name():
                raise InvariantError(f"{ot_name} cannot change parent primary key", code="OVERLAY_LSP_VIOLATION")
            missing = set(parent_cls.model_fields) - set(cls.model_fields)
            if missing:
                raise InvariantError(f"{ot_name} dropped parent fields {sorted(missing)}", code="OVERLAY_LSP_VIOLATION")
            for fname, pf in parent_cls.model_fields.items():
                if pf.is_required() and not cls.model_fields[fname].is_required():
                    raise InvariantError(f"{ot_name}.{fname} relaxed required parent field", code="OVERLAY_LSP_VIOLATION")
            if not set(getattr(parent_cls, "__non_negative_fields__", ()) or ()).issubset(set(getattr(cls, "__non_negative_fields__", ()) or ())):
                raise InvariantError(f"{ot_name} relaxed non-negative fields", code="OVERLAY_LSP_VIOLATION")
            if parent_cls.is_append_only() and not cls.is_append_only():
                raise InvariantError(f"{ot_name} cannot relax __append_only__", code="OVERLAY_LSP_VIOLATION")
            if parent_cls.is_fully_owned() and not cls.is_fully_owned():
                raise InvariantError(f"{ot_name} cannot relax __owned__", code="OVERLAY_LSP_VIOLATION")
            if not cls.is_fully_owned() and not set(parent_cls.owned_field_defaults()).issubset(set(cls.owned_field_defaults())):
                raise InvariantError(f"{ot_name} relaxed parent owned fields", code="OVERLAY_LSP_VIOLATION")
            p_trans, c_trans = getattr(parent_cls, "__transitions__", None) or {}, getattr(cls, "__transitions__", None) or {}
            if p_trans and c_trans:
                for src, dsts in c_trans.items():
                    if src not in p_trans or not set(dsts).issubset(set(p_trans[src])):
                        raise InvariantError(f"{ot_name} widened parent FSM on {src!r}", code="OVERLAY_FSM_WIDENING")
                inits = getattr(cls, "__initial_statuses__", None) or getattr(parent_cls, "__initial_statuses__", ()) or ()
                if inits:
                    _validate_fsm_liveness(ot_name, inits, c_trans, require_terminal=any(not d for d in p_trans.values()))
            cls.__extends_type__ = parent_cls.__name__
        self._spec.object_type(cls)
        return cls

    def add_disjoint_types(self, type_a: type[ObjectType] | str, type_b: type[ObjectType] | str) -> "OverlayBuilder":
        a, b = self._ot_name(type_a), self._ot_name(type_b)
        cls_a, cls_b = self._spec.get_object_type(a), self._spec.get_object_type(b)
        if a == b or issubclass(cls_a, cls_b) or issubclass(cls_b, cls_a):
            raise InvariantError(f"disjoint types ({a!r}, {b!r}) overlap by inheritance", code="OVERLAY_DISJOINT_VIOLATION")
        for candidate in self._spec.object_types.values():
            if issubclass(candidate, cls_a) and issubclass(candidate, cls_b):
                raise InvariantError(f"{candidate.__name__} inherits from disjoint ({a!r}, {b!r})", code="OVERLAY_DISJOINT_VIOLATION")
        pair = (a, b) if a < b else (b, a)
        existing = list(getattr(self._spec, "__disjoint_types__", ()) or ())
        if pair not in existing:
            existing.append(pair)
            setattr(self._spec, "__disjoint_types__", tuple(existing))
        return self

    def extend_object(
        self,
        base_cls_or_name: type[ObjectType] | str,
        *,
        fields: Mapping[str, tuple[Any, Any]] | None = None,
        owned_fields: Sequence[str] = (),
        non_negative_fields: Sequence[str] = (),
        security_tag_fields: Sequence[str] = (),
        masked_fields: Mapping[str, Sequence[str]] | None = None,
        indexed_fields: Sequence[str] = (),
        require_x_prefix: bool | None = None,
    ) -> type[ObjectType]:
        ot_name = self._ot_name(base_cls_or_name)
        cur_cls = self._spec.get_object_type(ot_name)
        enforce_x = self.require_x_prefix if require_x_prefix is None else bool(require_x_prefix)
        extra_fields = dict(fields or {})
        for fname in extra_fields:
            if fname in cur_cls.model_fields:
                raise InvariantError(f"{ot_name}.{fname} already exists", code="OVERLAY_FIELD_COLLISION")
            if enforce_x and not fname.startswith("x_"):
                raise InvariantError(f"{ot_name}.{fname!r} must start with 'x_'", code="OVERLAY_FIELD_PREFIX_REQUIRED")
        extended = _clone_object_type(
            cur_cls,
            extra_fields=extra_fields,
            extra_non_negative=non_negative_fields,
            extra_security_tags=security_tag_fields,
            extra_owned_fields=owned_fields,
            extra_masked_fields=masked_fields,
            extra_indexed_fields=indexed_fields,
        )
        self._spec.object_types[ot_name] = extended
        owned_set = set(owned_fields)
        for fname in extra_fields:
            meta = extract_object_property_meta(extended.model_fields[fname])
            if meta is not None:
                target_range, multiple = meta
                self._spec.add_object_property(
                    ObjectProperty(
                        name=f"{ot_name}.{fname}",
                        domain=ot_name,
                        range=target_range,
                        cardinality="many-to-many" if multiple else "many-to-one",
                        owned=fname in owned_set or extended.is_fully_owned(),
                        field=fname,
                    )
                )
        return extended

    def narrow_relation(
        self,
        obj_cls_or_name: type[ObjectType] | str,
        field: str,
        *,
        cardinality: str | None = None,
        min_cardinality: int | None = None,
        max_cardinality: int | None = None,
    ) -> "OverlayBuilder":
        ot_name = self._ot_name(obj_cls_or_name)
        cls = self._spec.get_object_type(ot_name)
        prop = self._spec.get_object_property(f"{ot_name}.{field}", domain=ot_name)
        if cardinality is not None:
            norm = str(cardinality).replace("_", "-")
            if norm not in _CARD_SUPERSETS.get(prop.cardinality, frozenset()):
                raise InvariantError(f"cannot widen {ot_name}.{field} from {prop.cardinality!r} to {norm!r}", code="OVERLAY_RELATION_WIDENING")
            self._spec.object_types[ot_name] = _clone_object_type(cls)
            self._spec.add_object_property(prop.model_copy(update={"cardinality": norm}))
        if min_cardinality is not None or max_cardinality is not None:
            prev_min, prev_max = self._relation_bounds.get((ot_name, field), (0, None))
            new_min = prev_min if min_cardinality is None else int(min_cardinality)
            new_max = prev_max if max_cardinality is None else int(max_cardinality)
            if new_min < prev_min or (prev_max is not None and (new_max is None or new_max > prev_max)) or (new_max is not None and new_max < new_min):
                raise InvariantError(f"{ot_name}.{field} bounds [{new_min}, {new_max}] widen [{prev_min}, {prev_max}]", code="OVERLAY_RELATION_WIDENING")
            self._relation_bounds[(ot_name, field)] = (new_min, new_max)
            inv_name = f"overlay_{self.overlay_id}_{ot_name}_{field}_card_{new_min}_{new_max}"
            if inv_name not in self._spec.invariants:
                def _check_card(view: Any, _ot: str = ot_name, _f: str = field, _lo: int = new_min, _hi: int | None = new_max) -> bool:
                    for obj in view.query(view.spec.get_object_type(_ot)):
                        val = getattr(obj, _f, None)
                        cnt = len(val) if isinstance(val, (tuple, list, set, frozenset)) else (0 if val is None or val == "" else 1)
                        if cnt < _lo or (_hi is not None and cnt > _hi):
                            raise InvariantError(f"{_ot}.{_f} cardinality {cnt} outside [{_lo}, {_hi}]", code="RELATION_CARDINALITY_VIOLATION")
                    return True
                self._spec.invariant(inv_name, code="RELATION_CARDINALITY_VIOLATION")(_check_card)
        return self

    def narrow_fsm(
        self,
        obj_cls_or_name: type[ObjectType] | str,
        *,
        initial_statuses: Sequence[str] | None = None,
        transitions: Mapping[str, Sequence[str]] | None = None,
    ) -> type[ObjectType]:
        ot_name = self._ot_name(obj_cls_or_name)
        cur_cls = self._spec.get_object_type(ot_name)
        base_trans = dict(getattr(cur_cls, "__transitions__", None) or {})
        if not base_trans:
            raise InvariantError(f"{ot_name} has no FSM transitions", code="OVERLAY_FSM_WIDENING")
        base_inits = tuple(getattr(cur_cls, "__initial_statuses__", ()) or ())
        new_inits = tuple(initial_statuses) if initial_statuses is not None else base_inits
        if initial_statuses is not None and base_inits and (not new_inits or not set(new_inits).issubset(set(base_inits))):
            raise InvariantError(f"{ot_name}: initial_statuses {new_inits!r} widens {base_inits!r}", code="OVERLAY_FSM_WIDENING")
        new_trans = {k: tuple(v) for k, v in (transitions.items() if transitions is not None else base_trans.items())}
        for src, dsts in new_trans.items():
            if src not in base_trans or not set(dsts).issubset(set(base_trans[src])):
                raise InvariantError(f"{ot_name}: FSM edge {src!r}->{list(dsts)!r} widens base", code="OVERLAY_FSM_WIDENING")
        if new_inits:
            _validate_fsm_liveness(ot_name, new_inits, new_trans, require_terminal=any(not d for d in base_trans.values()))
        narrowed = _clone_object_type(cur_cls, initial_statuses=new_inits, transitions=new_trans)
        self._spec.object_types[ot_name] = narrowed
        return narrowed

    def invariant(self, name: str, *, code: str, description: str = "") -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        if name in self._spec.invariants:
            raise InvariantError(f"invariant {name!r} already exists", code="OVERLAY_INVARIANT_COLLISION")
        return self._spec.invariant(name, code=code, description=description)

    def transition_invariant(self, name: str, *, code: str, description: str = "") -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        if name in self._spec.transition_invariants:
            raise InvariantError(f"transition_invariant {name!r} already exists", code="OVERLAY_INVARIANT_COLLISION")
        return self._spec.transition_invariant(name, code=code, description=description)

    def restrict_roles(self, action_name: str, allowed_roles: Sequence[str]) -> "OverlayBuilder":
        act = self._spec.get_action(action_name)
        new_roles = tuple(dict.fromkeys(str(r).strip() for r in allowed_roles if str(r).strip()))
        if not new_roles:
            raise InvariantError(f"restrict_roles({action_name!r}) cannot be empty", code="OVERLAY_ROLE_WIDENING")
        if self._spec.roles and not set(new_roles).issubset(set(self._spec.roles)):
            raise InvariantError(f"unknown roles {sorted(set(new_roles) - set(self._spec.roles))}", code="UNKNOWN_ROLE")
        if act.allowed_roles and not set(new_roles).issubset(set(act.allowed_roles)):
            raise InvariantError(f"roles {list(new_roles)} widen {action_name!r}", code="OVERLAY_ROLE_WIDENING")
        self._spec.actions[action_name] = act.model_copy(update={"allowed_roles": new_roles})
        return self

    def add_precondition(self, action_name: str, guard_fn: Callable[[Any, Any], None]) -> "OverlayBuilder":
        act = self._spec.get_action(action_name)
        prev = act.handler
        def _guarded(ctx: Any, params: Any) -> Any:
            guard_fn(ctx, params)
            return prev(ctx, params)
        self._spec.actions[action_name] = act.model_copy(update={"handler": _guarded})
        return self

    def add_function(self, name: str, params: type[BaseModel], *, description: str = "") -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        if name in self._spec.functions:
            raise InvariantError(f"function {name!r} already exists", code="OVERLAY_FUNCTION_COLLISION")
        return self._spec.function(name, params=params, description=description)

    def add_edit_function(self, name: str, params: type[BaseModel], *, description: str = "", touched_object_types: Sequence[str] = ()) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        if name in self._spec.edit_functions:
            raise InvariantError(f"edit_function {name!r} already exists", code="OVERLAY_ACTION_COLLISION")
        return self._spec.edit_function(name, params=params, description=description, touched_object_types=touched_object_types)

    def add_action(self, name: str, *, edit_function: str, allowed_roles: Sequence[str] = (), affects_source: bool = True, description: str = "", touched_object_types: Sequence[str] = (), revert_roles: Sequence[str] = (), allow_external_origin: bool = True, allowed_external_roles: Sequence[str] = ()) -> ActionDef:
        if name in self._spec.actions:
            raise InvariantError(f"action {name!r} already exists", code="OVERLAY_ACTION_COLLISION")
        return self._spec.declare_action(name, edit_function=edit_function, allowed_roles=allowed_roles, affects_source=affects_source, description=description, touched_object_types=touched_object_types, revert_roles=revert_roles, allow_external_origin=allow_external_origin, allowed_external_roles=allowed_external_roles)

    def update_display(self, patch: Mapping[str, Mapping[str, str]]) -> "OverlayBuilder":
        self._spec.update_display({k: dict(v) for k, v in patch.items()})
        return self

    def build(self) -> OntologySpec:
        return self._spec
