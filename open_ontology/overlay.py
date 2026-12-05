"""Code-First Monotonic Customer Overlay Builder (Pure M2, <= 350 lines).

Strictly additive / monotonic Python API over a frozen base ``OntologySpec``
for Git PR + CI workflows (never a sandbox for untrusted Web hot-exec code).
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal

from pydantic import BaseModel

from .spec import ActionDef, InvariantError, ObjectProperty, ObjectType, ObjectTypeDef, OntologySpec, ValueObject, extract_object_property_details

__all__ = ["OverlayBuilder"]

_CARD_SUPERSETS: dict[str, frozenset[str]] = {
    "many-to-many": frozenset({"many-to-many", "many-to-one", "one-to-many", "one-to-one"}),
    "many-to-one": frozenset({"many-to-one", "one-to-one"}),
    "one-to-many": frozenset({"one-to-many", "one-to-one"}),
    "one-to-one": frozenset({"one-to-one"}),
}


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

    def get_any_object_type(self, name: str) -> type[ObjectType]:
        return self._spec.get_any_type_def(name).model_cls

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
            parent_def = self._spec.get_object_type_def(parent_cls.__name__)
            if cls.primary_key_name() != parent_def.primary_key:
                raise InvariantError(f"{ot_name} cannot change parent primary key", code="OVERLAY_LSP_VIOLATION")
            missing = set(parent_cls.model_fields) - set(cls.model_fields)
            if missing:
                raise InvariantError(f"{ot_name} dropped parent fields {sorted(missing)}", code="OVERLAY_LSP_VIOLATION")
            for fname, pf in parent_cls.model_fields.items():
                if pf.is_required() and not cls.model_fields[fname].is_required():
                    raise InvariantError(f"{ot_name}.{fname} relaxed required parent field", code="OVERLAY_LSP_VIOLATION")
            if "__non_negative_fields__" in cls.__dict__ and not set(parent_def.non_negative_fields).issubset(
                set(cls.__dict__.get("__non_negative_fields__", ()) or ())
            ):
                raise InvariantError(f"{ot_name} relaxed non-negative fields", code="OVERLAY_LSP_VIOLATION")
            if parent_def.append_only and not cls.is_append_only():
                raise InvariantError(f"{ot_name} cannot relax __append_only__", code="OVERLAY_LSP_VIOLATION")
            if parent_def.is_fully_owned and not cls.is_fully_owned():
                raise InvariantError(f"{ot_name} cannot relax __owned__", code="OVERLAY_LSP_VIOLATION")
            if not cls.is_fully_owned() and not set(parent_def.owned_field_defaults()).issubset(set(cls.owned_field_defaults())):
                raise InvariantError(f"{ot_name} relaxed parent owned fields", code="OVERLAY_LSP_VIOLATION")
            p_trans, c_trans = parent_def.transitions, getattr(cls, "__transitions__", None) or {}
            if p_trans and c_trans:
                for src, dsts in c_trans.items():
                    if src not in p_trans or not set(dsts).issubset(set(p_trans[src])):
                        raise InvariantError(f"{ot_name} widened parent FSM on {src!r}", code="OVERLAY_FSM_WIDENING")
                inits = getattr(cls, "__initial_statuses__", None) or parent_def.initial_statuses or ()
                if inits:
                    _validate_fsm_liveness(ot_name, inits, c_trans, require_terminal=any(not d for d in p_trans.values()))
            cls.__extends_type__ = parent_def.name
            self._spec.object_type(cls, extends_type=parent_def.name)
            return cls
        self._spec.object_type(cls)
        return cls

    def add_value_type(self, cls: type[ValueObject]) -> type[ValueObject]:
        vt_name = cls.__name__
        if vt_name in self._spec.value_types or vt_name in self._spec.object_types or vt_name in self._spec.abstract_types:
            raise InvariantError(f"value type {vt_name!r} already exists in spec", code="OVERLAY_TYPE_COLLISION")
        return self._spec.value_type(cls)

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
        title_field: str | None = None,
        require_x_prefix: bool | None = None,
    ) -> type[ObjectType]:
        ot_name = self._ot_name(base_cls_or_name)
        cur_def = self._spec.get_object_type_def(ot_name)
        cur_cls = cur_def.model_cls
        enforce_x = self.require_x_prefix if require_x_prefix is None else bool(require_x_prefix)
        extra_fields = dict(fields or {})
        for fname in extra_fields:
            if fname in cur_cls.model_fields:
                raise InvariantError(f"{ot_name}.{fname} already exists", code="OVERLAY_FIELD_COLLISION")
            if enforce_x and not fname.startswith("x_"):
                raise InvariantError(f"{ot_name}.{fname!r} must start with 'x_'", code="OVERLAY_FIELD_PREFIX_REQUIRED")
        if cur_def.is_fully_owned:
            next_owned: bool | dict[str, Any] = True
        else:
            owned_map = cur_def.owned_field_defaults()
            for fn in owned_fields:
                raw_def = extra_fields[fn][1] if fn in extra_fields else cur_cls.model_fields[fn].default
                if hasattr(raw_def, "is_required") and hasattr(raw_def, "default"):
                    owned_map[fn] = None if (raw_def.is_required() or raw_def.default_factory is not None or raw_def.default.__class__.__name__ == "PydanticUndefinedType") else raw_def.default
                else:
                    owned_map[fn] = None if raw_def is ... else raw_def
            next_owned = owned_map if owned_map else False
        merged_masked = dict(cur_def.masked_fields)
        if masked_fields:
            merged_masked.update({k: tuple(v) for k, v in masked_fields.items()})
        evolved = cur_def.evolve(
            owned=next_owned,
            non_negative_fields=tuple(dict.fromkeys([*cur_def.non_negative_fields, *non_negative_fields])),
            security_tag_fields=tuple(dict.fromkeys([*cur_def.security_tag_fields, *security_tag_fields])),
            masked_fields=merged_masked,
            indexed_fields=tuple(dict.fromkeys([*cur_def.indexed_fields, *indexed_fields])),
            **({"title_field": title_field} if title_field is not None else {}),
        )
        extended = evolved.derive_subclass(extra_fields=extra_fields)
        final_def = evolved.model_copy(update={"model_cls": extended})
        self._spec.register_object_type_def(final_def)
        owned_set = set(owned_fields)
        for fname in extra_fields:
            details = extract_object_property_details(extended.model_fields[fname])
            if details is not None:
                self._spec.add_object_property(
                    ObjectProperty(
                        name=f"{ot_name}.{fname}",
                        domain=ot_name,
                        range=details.range,
                        cardinality="many-to-many" if details.multiple else "many-to-one",
                        owned=fname in owned_set or final_def.is_fully_owned,
                        composition=bool(details.composition),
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
        prop = self._spec.get_object_property(f"{ot_name}.{field}", domain=ot_name)
        if cardinality is not None:
            norm = str(cardinality).replace("_", "-")
            if norm not in _CARD_SUPERSETS.get(prop.cardinality, frozenset()):
                raise InvariantError(f"cannot widen {ot_name}.{field} from {prop.cardinality!r} to {norm!r}", code="OVERLAY_RELATION_WIDENING")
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
        cur_def = self._spec.get_object_type_def(ot_name)
        base_trans = dict(cur_def.transitions)
        if not base_trans:
            raise InvariantError(f"{ot_name} has no FSM transitions", code="OVERLAY_FSM_WIDENING")
        base_inits = tuple(cur_def.initial_statuses or ())
        new_inits = tuple(initial_statuses) if initial_statuses is not None else base_inits
        if initial_statuses is not None and base_inits and (not new_inits or not set(new_inits).issubset(set(base_inits))):
            raise InvariantError(f"{ot_name}: initial_statuses {new_inits!r} widens {base_inits!r}", code="OVERLAY_FSM_WIDENING")
        new_trans = {k: tuple(v) for k, v in (transitions.items() if transitions is not None else base_trans.items())}
        for src, dsts in new_trans.items():
            if src not in base_trans or not set(dsts).issubset(set(base_trans[src])):
                raise InvariantError(f"{ot_name}: FSM edge {src!r}->{list(dsts)!r} widens base", code="OVERLAY_FSM_WIDENING")
        if new_inits:
            _validate_fsm_liveness(ot_name, new_inits, new_trans, require_terminal=any(not d for d in base_trans.values()))
        evolved = cur_def.evolve(initial_statuses=new_inits, transitions=new_trans)
        narrowed = evolved.derive_subclass()
        self._spec.register_object_type_def(evolved.model_copy(update={"model_cls": narrowed}))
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
