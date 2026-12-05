"""Thin Read-Only Blueprint Projection for OntologySpec (Pure M2, <= 500 lines).

Projects a live Python ``OntologySpec`` into deterministic, JSON-serializable
read-only Pydantic DTOs for the Pure L1 Blueprint explorer, static documentation,
and AI coding-copilot context. Contains ZERO expression evaluation, ZERO AST
execution, and ZERO reverse compilation (no ``compile_blueprint``).
"""

from __future__ import annotations

import hashlib
import json
import types
from typing import Annotated, Any, Literal, Union, get_args, get_origin

from pydantic import BaseModel, ConfigDict, Field
from pydantic_core import PydanticUndefined

from .spec import ActorRef, ObjectType, OntologySpec, _ActorRefMeta, extract_object_property_details, extract_value_object_meta

__all__ = [
    "FieldSpec",
    "RelationSpec",
    "RoleBlueprint",
    "ValueTypeBlueprint",
    "ObjectTypeBlueprint",
    "ActionBlueprint",
    "FunctionBlueprint",
    "InvariantSummary",
    "DeclarativeBlueprint",
    "export_spec_blueprint",
    "blueprint_fingerprint",
]


class FieldSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    field_type: str = "str"
    required: bool = False
    default: Any = None
    primary_key: bool = False
    non_negative: bool = False
    owned: bool = False
    value_type: str | None = None
    multiple: bool = False
    description: str = ""


class RelationSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    field: str
    target_type: str
    cardinality: str = "many-to-one"
    min_cardinality: int = 0
    max_cardinality: int | None = None
    inverse_name: str | None = None
    required: bool = False
    owned: bool = False
    composition: bool = False
    description: str = ""


class ValueTypeBlueprint(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    fields: list[FieldSpec] = Field(default_factory=list)
    nested_value_types: list[str] = Field(default_factory=list)
    description: str = ""
    display_label: str = ""


class ObjectTypeBlueprint(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    extends: str | None = None
    superclasses: list[str] = Field(default_factory=list)
    primary_key: str = "id"
    title_field: str | None = None
    aggregate_root: bool = False
    append_only: bool = False
    read_only_source: bool = False
    owned: bool = False
    status_field: str | None = None
    initial_statuses: list[str] = Field(default_factory=list)
    transitions: dict[str, list[str]] = Field(default_factory=dict)
    fields: list[FieldSpec] = Field(default_factory=list)
    relations: list[RelationSpec] = Field(default_factory=list)
    description: str = ""
    display_label: str = ""


class ActionBlueprint(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    description: str = ""
    implementation_kind: Literal["edit_function"] = "edit_function"
    edit_function: str | None = None
    allowed_roles: list[str] = Field(default_factory=list)
    revert_roles: list[str] = Field(default_factory=list)
    allow_external_origin: bool = True
    allowed_external_roles: list[str] = Field(default_factory=list)
    affects_source: bool = True
    touched_object_types: list[str] = Field(default_factory=list)
    params: list[FieldSpec] = Field(default_factory=list)
    display_label: str = ""


class FunctionBlueprint(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    description: str = ""
    read_only: bool = True
    params: list[FieldSpec] = Field(default_factory=list)
    display_label: str = ""


class InvariantSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    code: str = "INVARIANT_VIOLATION"
    kind: Literal["state", "transition"] = "state"
    description: str = ""


class RoleBlueprint(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    description: str = ""
    kind: Literal["internal", "external"] = "internal"
    accepts_external: bool = False
    allowed_target_roles: list[str] = Field(default_factory=list)
    allowed_delegate_roles: list[str] = Field(default_factory=list)
    display_label: str = ""
    sop: str = ""


class DeclarativeBlueprint(BaseModel):
    """Read-only structural snapshot of an ``OntologySpec`` (zero execution semantics)."""

    model_config = ConfigDict(frozen=True)

    model_id: str = "ontology_spec"
    version: str = "1.0.0"
    description: str = ""
    seed_ontology_id: str | None = None
    imports: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    role_defs: list[RoleBlueprint] = Field(default_factory=list)
    value_types: list[ValueTypeBlueprint] = Field(default_factory=list)
    object_types: list[ObjectTypeBlueprint] = Field(default_factory=list)
    disjoint_types: list[tuple[str, str]] = Field(default_factory=list)
    actions: list[ActionBlueprint] = Field(default_factory=list)
    functions: list[FunctionBlueprint] = Field(default_factory=list)
    invariants: list[InvariantSummary] = Field(default_factory=list)
    display: dict[str, dict[str, str]] = Field(default_factory=dict)


def _annotation_type_name(ann: Any) -> str:
    if ann is None or ann is type(None):
        return "None"
    if ann is ActorRef:
        return "ActorRef"
    origin = get_origin(ann)
    if origin is Annotated:
        args = get_args(ann)
        for meta in args[1:]:
            if isinstance(meta, _ActorRefMeta):
                return f"ActorRef[{meta.role!r}]" if meta.role else "ActorRef"
        if args:
            return _annotation_type_name(args[0])
    if origin in (Union, types.UnionType):
        non_none = [a for a in get_args(ann) if a is not type(None)]
        if len(non_none) == 1:
            return _annotation_type_name(non_none[0])
        return " | ".join(_annotation_type_name(a) for a in non_none)
    if origin in (list, tuple, set, frozenset):
        args = get_args(ann)
        inner = _annotation_type_name(args[0]) if args else "Any"
        return f"list[{inner}]"
    if isinstance(ann, type):
        return ann.__name__
    return str(ann)


def _json_safe_default(value: Any) -> Any:
    if value is PydanticUndefined or value is ...:
        return None
    if isinstance(value, BaseModel):
        return _json_safe_default(value.model_dump(mode="json"))
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, (list, tuple)):
        return [_json_safe_default(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _json_safe_default(v) for k, v in value.items()}
    return str(value)


def _build_field_spec(
    fname: str,
    info: Any,
    *,
    primary_key: bool = False,
    non_negative: bool = False,
    owned: bool = False,
) -> FieldSpec:
    vt_meta = extract_value_object_meta(info)
    return FieldSpec(
        name=fname,
        field_type=_annotation_type_name(info.annotation),
        required=bool(info.is_required()),
        default=_json_safe_default(info.default),
        primary_key=primary_key,
        non_negative=non_negative,
        owned=owned,
        value_type=vt_meta[0].__name__ if vt_meta is not None else None,
        multiple=bool(vt_meta[1]) if vt_meta is not None else False,
        description=str(info.description or ""),
    )


def _extract_model_params(params_cls: type[BaseModel] | None) -> list[FieldSpec]:
    if params_cls is None:
        return []
    return [_build_field_spec(fname, info) for fname, info in params_cls.model_fields.items()]


def _resolve_extends(tdef: Any, ot_map: dict[str, type[ObjectType]]) -> str | None:
    explicit = tdef.extends_type
    if explicit and explicit != tdef.name and explicit in ot_map:
        return str(explicit)
    for base in tdef.model_cls.__mro__[1:]:
        if base.__name__ in ot_map and base.__name__ != tdef.name:
            return base.__name__
    return None


def export_spec_blueprint(
    spec: OntologySpec,
    *,
    model_id: str = "ontology_spec",
    version: str = "1.0.0",
    description: str = "",
    seed_ontology_id: str | None = None,
    imports: tuple[str, ...] | list[str] = (),
) -> DeclarativeBlueprint:
    """Export an ``OntologySpec`` to a read-only :class:`DeclarativeBlueprint` snapshot."""
    display = {str(k): {str(dk): str(dv) for dk, dv in v.items()} for k, v in (spec.display or {}).items() if isinstance(v, dict)}
    obj_labels = display.get("objects", {})
    act_labels = display.get("actions", {})
    fn_labels = display.get("functions", {})
    ot_map = dict(spec.object_types)

    object_types: list[ObjectTypeBlueprint] = []
    for ot_name in sorted(ot_map):
        tdef = spec.get_object_type_def(ot_name)
        cls = tdef.model_cls
        pk_name = tdef.primary_key
        owned_defaults = tdef.owned_field_defaults()
        fully_owned = tdef.is_fully_owned
        non_neg = set(tdef.non_negative_fields)
        prop_map = tdef.object_properties
        raw_trans = tdef.transitions

        fields: list[FieldSpec] = []
        relations: list[RelationSpec] = []
        for fname, info in cls.model_fields.items():
            details = extract_object_property_details(info)
            is_owned = fully_owned or (fname in owned_defaults)
            if details is not None or fname in prop_map:
                decl = prop_map.get(fname) or spec.object_properties.get(f"{ot_name}.{fname}")
                target = decl.range if decl is not None else details.range  # type: ignore[union-attr]
                card = decl.cardinality if decl is not None else ("many-to-many" if details and details.multiple else "many-to-one")
                relations.append(
                    RelationSpec(
                        field=fname,
                        target_type=target,
                        cardinality=card,
                        min_cardinality=1 if info.is_required() else 0,
                        max_cardinality=1 if card in ("one-to-one", "many-to-one") else None,
                        inverse_name=getattr(decl, "inverse_name", None) if decl is not None else None,
                        required=bool(info.is_required()),
                        owned=bool(decl.owned) if decl is not None else is_owned,
                        composition=bool(decl.composition) if decl is not None else bool(details.composition if details is not None else False),
                        description=str((decl.description if decl is not None else None) or info.description or ""),
                    )
                )
            fields.append(
                _build_field_spec(
                    fname,
                    info,
                    primary_key=(fname == pk_name),
                    non_negative=(fname in non_neg),
                    owned=is_owned,
                )
            )

        status_field = tdef.status_field
        if not raw_trans and status_field == "status" and "status" not in cls.model_fields:
            status_field = None
        doc_first = str(getattr(cls, "__doc__", "") or "").strip().splitlines()
        object_types.append(
            ObjectTypeBlueprint(
                name=ot_name,
                extends=_resolve_extends(tdef, ot_map),
                superclasses=list(tdef.superclasses),
                primary_key=pk_name,
                title_field=tdef.title_field,
                aggregate_root=tdef.aggregate_root,
                append_only=tdef.append_only,
                read_only_source=tdef.read_only_source,
                owned=fully_owned,
                status_field=status_field,
                initial_statuses=[str(s) for s in (tdef.initial_statuses or ())],
                transitions={str(k): [str(d) for d in v] for k, v in raw_trans.items()},
                fields=fields,
                relations=relations,
                description=doc_first[0].strip() if doc_first else "",
                display_label=str(obj_labels.get(ot_name) or ot_name),
            )
        )

    actions = [
        ActionBlueprint(
            name=act.name,
            description=str(act.description or ""),
            implementation_kind="edit_function",
            edit_function=act.edit_function,
            allowed_roles=list(act.allowed_roles),
            revert_roles=list(act.revert_roles),
            allow_external_origin=bool(act.allow_external_origin),
            allowed_external_roles=list(act.allowed_external_roles),
            affects_source=bool(act.affects_source),
            touched_object_types=list(act.touched_object_types),
            params=_extract_model_params(act.params),
            display_label=str(act_labels.get(act.name) or act.name),
        )
        for act in sorted(spec.actions.values(), key=lambda a: a.name)
    ]

    functions = [
        FunctionBlueprint(
            name=fn.name,
            description=str(fn.description or ""),
            read_only=bool(fn.read_only),
            params=_extract_model_params(fn.params),
            display_label=str(fn_labels.get(fn.name) or fn.name),
        )
        for fn in sorted(spec.functions.values(), key=lambda f: f.name)
    ]

    invariants = [
        InvariantSummary(
            name=inv.name,
            code=str(inv.code or "INVARIANT_VIOLATION"),
            kind="state",
            description=str(inv.description or ""),
        )
        for inv in sorted(spec.invariants.values(), key=lambda i: i.name)
    ] + [
        InvariantSummary(
            name=tinv.name,
            code=str(tinv.code or "TRANSITION_INVARIANT_VIOLATION"),
            kind="transition",
            description=str(tinv.description or ""),
        )
        for tinv in sorted(spec.transition_invariants.values(), key=lambda i: i.name)
    ]

    disjoint = sorted(
        (str(a), str(b)) if str(a) <= str(b) else (str(b), str(a))
        for a, b in (getattr(spec, "__disjoint_types__", ()) or ())
    )

    role_labels = display.get("roles", {})
    role_defs = [
        RoleBlueprint(
            name=rname,
            description=str(rdef.description or ""),
            kind=rdef.kind,
            accepts_external=bool(rdef.accepts_external),
            allowed_target_roles=list(rdef.allowed_target_roles),
            allowed_delegate_roles=list(rdef.allowed_delegate_roles),
            display_label=str(role_labels.get(rname) or rname),
            sop=str(rdef.sop or ""),
        )
        for rname, rdef in sorted(spec.roles.items(), key=lambda kv: kv[0])
    ]

    vt_labels = display.get("value_types", {})
    value_types: list[ValueTypeBlueprint] = []
    for vt_name in sorted(spec.value_type_defs):
        vtdef = spec.value_type_defs[vt_name]
        vcls = vtdef.model_cls
        vfields = [_build_field_spec(fname, info) for fname, info in vcls.model_fields.items()]
        value_types.append(
            ValueTypeBlueprint(
                name=vt_name,
                fields=vfields,
                nested_value_types=list(vtdef.nested_value_types),
                description=vtdef.description,
                display_label=str(vt_labels.get(vt_name) or obj_labels.get(vt_name) or vt_name),
            )
        )

    return DeclarativeBlueprint(
        model_id=str(model_id),
        version=str(version),
        description=str(description),
        seed_ontology_id=seed_ontology_id,
        imports=[str(x) for x in imports],
        roles=sorted(spec.roles.keys()),
        role_defs=role_defs,
        value_types=value_types,
        object_types=object_types,
        disjoint_types=disjoint,
        actions=actions,
        functions=functions,
        invariants=invariants,
        display=display,
    )


def blueprint_fingerprint(bp: DeclarativeBlueprint) -> str:
    """Deterministic SHA-256 fingerprint of a read-only blueprint snapshot."""
    payload = bp.model_dump(mode="json")
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()
