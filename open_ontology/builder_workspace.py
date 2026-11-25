"""Pure M2 Declarative Builder Workspace over OverlayBuilder (zero exec/eval).

Executes whitelisted declarative schema/overlay operations safely through
``OverlayBuilder``, runs deterministic health checks before hot-swapping
``runtime.spec``, supports transactional rollback, undo/reset, and compiles the
applied extension stack deterministically into runnable native Python code.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import keyword
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model

from .overlay import OverlayBuilder, _validate_fsm_liveness
from .spec import InvariantError, ObjectProperty, ObjectType, OntologySpec

__all__ = [
    "BUILDER_LIVE_EDIT_DISABLED",
    "BuilderWorkspace",
    "AddFieldOp",
    "AddObjectTypeOp",
    "AddLinkOp",
    "AddRoleOp",
    "SetFieldMaskingOp",
    "SetDisplayLabelOp",
]

BUILDER_LIVE_EDIT_DISABLED = "BUILDER_LIVE_EDIT_DISABLED"

_PRIMITIVE_TYPES: dict[str, type[Any]] = {
    "str": str,
    "int": int,
    "float": float,
    "bool": bool,
}

_SNAKE_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_X_IDENT_RE = re.compile(r"^x_[a-z0-9_]+$")
_PASCAL_IDENT_RE = re.compile(r"^[A-Z][A-Za-z0-9_]*$")


def _safe_comment(text: str) -> str:
    return re.sub(r"[\r\n]+", " ", str(text or "")).strip()


def _pascal_to_snake(name: str) -> str:
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", str(name or ""))
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1).lower()


def _normalize_ascii_snake(raw: str) -> str:
    cleaned = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(raw or "").strip())
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", cleaned).strip("_").lower()
    cleaned = re.sub(r"_+", "_", cleaned)
    return cleaned


def _normalize_x_field_name(
    raw_name: str,
    label_zh: str,
    existing_fields: Mapping[str, Any],
) -> str:
    slug = _normalize_ascii_snake(raw_name)
    if not slug or not slug[0].isalpha():
        hint = _normalize_ascii_snake(label_zh)
        if hint and hint[0].isalpha():
            slug = hint
        else:
            digest = hashlib.sha1(str(label_zh or "field").encode("utf-8")).hexdigest()[:6]
            slug = f"ext_{digest}"
    candidate = slug if slug.startswith("x_") else f"x_{slug}"
    if keyword.iskeyword(candidate) or not _X_IDENT_RE.match(candidate):
        raise InvariantError(
            f"invalid extension field name {candidate!r}",
            code="INVALID_FIELD_NAME",
        )
    if raw_name.strip() and candidate in existing_fields:
        raise InvariantError(
            f"field {candidate!r} already exists",
            code="OVERLAY_FIELD_COLLISION",
        )
    if not raw_name.strip() and candidate in existing_fields:
        base = candidate
        idx = 2
        while f"{base}_{idx}" in existing_fields:
            idx += 1
        candidate = f"{base}_{idx}"
    return candidate


def _coerce_primitive_default(field_type: str, raw_default: Any) -> Any:
    if field_type not in _PRIMITIVE_TYPES:
        raise InvariantError(f"unsupported field_type {field_type!r}", code="INVALID_PARAMETER")
    if field_type == "str":
        return "" if raw_default is None else str(raw_default)
    if field_type == "int":
        if raw_default is None or raw_default == "":
            return 0
        if isinstance(raw_default, bool):
            raise InvariantError("default for int field cannot be bool", code="INVALID_PARAMETER")
        try:
            return int(raw_default)
        except (TypeError, ValueError) as exc:
            raise InvariantError(f"invalid int default {raw_default!r}: {exc}", code="INVALID_PARAMETER") from None
    if field_type == "float":
        if raw_default is None or raw_default == "":
            return 0.0
        if isinstance(raw_default, bool):
            raise InvariantError("default for float field cannot be bool", code="INVALID_PARAMETER")
        try:
            return float(raw_default)
        except (TypeError, ValueError) as exc:
            raise InvariantError(f"invalid float default {raw_default!r}: {exc}", code="INVALID_PARAMETER") from None
    # bool
    if raw_default is None or raw_default == "":
        return False
    if isinstance(raw_default, bool):
        return raw_default
    if isinstance(raw_default, (int, float)) and raw_default in (0, 1):
        return bool(raw_default)
    sval = str(raw_default).strip().lower()
    if sval in ("true", "1", "yes", "on"):
        return True
    if sval in ("false", "0", "no", "off"):
        return False
    raise InvariantError(f"invalid bool default {raw_default!r}", code="INVALID_PARAMETER")


def _make_field_setter(
    ot_name: str,
    pk_name: str,
    field_name: str,
    non_negative: bool,
) -> Callable[[Any, Any], None]:
    def _setter(ctx: Any, params: Any) -> None:
        cls = ctx.spec.get_object_type(ot_name)
        obj = ctx.require(cls, getattr(params, pk_name))
        val = getattr(params, field_name)
        if (
            non_negative
            and isinstance(val, (int, float))
            and not isinstance(val, bool)
            and val < 0
        ):
            raise InvariantError(
                f"{ot_name}.{field_name}={val} cannot be negative",
                code="NON_NEGATIVE_VIOLATION",
            )
        ctx.modify(obj, **{field_name: val})

    return _setter


class AddFieldOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["add_field"] = "add_field"
    object_type: str
    field_name: str = ""
    label_zh: str
    field_type: Literal["str", "int", "float", "bool"] = "str"
    default: str | int | float | bool | None = None
    non_negative: bool = False
    masked_allowed_roles: list[str] | None = None
    create_update_action: bool = True


class ObjectFieldDecl(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    label_zh: str = ""
    field_type: Literal["str", "int", "float", "bool"] = "str"
    default: str | int | float | bool | None = None


class AddObjectTypeOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["add_object_type"] = "add_object_type"
    name: str
    label_zh: str
    primary_key: str = "id"
    extends: str | None = None
    fields: list[ObjectFieldDecl] = Field(default_factory=list)
    initial_statuses: list[str] | None = None
    transitions: dict[str, list[str]] | None = None


class AddLinkOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["add_link"] = "add_link"
    object_type: str
    field_name: str = ""
    label_zh: str
    target_object_type: str
    multiple: bool = False


class AddRoleOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["add_role"] = "add_role"
    name: str
    label_zh: str
    description: str = ""
    kind: Literal["internal", "external"] = "internal"
    accepts_external: bool = False
    allowed_target_roles: list[str] = Field(default_factory=list)


class SetFieldMaskingOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["set_field_masking"] = "set_field_masking"
    object_type: str
    field_name: str
    allowed_roles: list[str] = Field(default_factory=list)


class SetDisplayLabelOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["set_display_label"] = "set_display_label"
    category: Literal["objects", "fields", "actions", "roles"]
    key: str
    label_zh: str


class BuilderWorkspace:
    """Thread-safe declarative live extension workspace layered over a frozen base spec."""

    def __init__(
        self,
        base_spec: OntologySpec,
        *,
        runtime: Any | None = None,
        on_spec_activated: Callable[[OntologySpec], None] | None = None,
        static_checker: Callable[[OntologySpec], Mapping[str, Any]] | None = None,
    ) -> None:
        self.base_spec = base_spec
        self._base_display = copy.deepcopy(base_spec.display or {})
        self._runtime = runtime
        self._on_spec_activated = on_spec_activated
        self._static_checker = static_checker
        self._lock = threading.RLock()
        self._raw_ops: list[dict[str, Any]] = []
        self._ops: list[dict[str, Any]] = []

    def list_ops(self) -> list[dict[str, Any]]:
        with self._lock:
            return [copy.deepcopy(op) for op in self._ops]

    def get_state(self) -> dict[str, Any]:
        with self._lock:
            return {
                "op_count": len(self._ops),
                "can_undo": len(self._ops) > 0,
                "ops": self.list_ops(),
            }

    @staticmethod
    def _validate_raw_op(raw_op: Mapping[str, Any]) -> BaseModel:
        if not isinstance(raw_op, Mapping):
            raise InvariantError("operation payload must be a JSON object", code="INVALID_PARAMETER")
        op_kind = str(raw_op.get("op") or "").strip()
        if op_kind == "add_field":
            return AddFieldOp.model_validate(raw_op)
        if op_kind == "add_object_type":
            return AddObjectTypeOp.model_validate(raw_op)
        if op_kind == "add_link":
            return AddLinkOp.model_validate(raw_op)
        if op_kind == "add_role":
            return AddRoleOp.model_validate(raw_op)
        if op_kind == "set_field_masking":
            return SetFieldMaskingOp.model_validate(raw_op)
        if op_kind == "set_display_label":
            return SetDisplayLabelOp.model_validate(raw_op)
        raise InvariantError(f"unsupported builder operation {op_kind!r}", code="INVALID_PARAMETER")

    def _apply_one_to_builder(
        self,
        ov: OverlayBuilder,
        parsed: BaseModel,
        prior_ops_count: int,
    ) -> dict[str, Any]:
        spec_now = ov._spec
        disp_now = spec_now.display or {}
        obj_labels = disp_now.get("objects") or {}

        if isinstance(parsed, AddFieldOp):
            label_zh = parsed.label_zh.strip()
            if not label_zh:
                raise InvariantError("label_zh must not be empty", code="INVALID_PARAMETER")
            cur_cls = ov.get_object_type(parsed.object_type)
            fname = _normalize_x_field_name(parsed.field_name, label_zh, cur_cls.model_fields)
            py_type = _PRIMITIVE_TYPES[parsed.field_type]
            coerced_default = _coerce_primitive_default(parsed.field_type, parsed.default)
            if (
                parsed.non_negative
                and isinstance(coerced_default, (int, float))
                and not isinstance(coerced_default, bool)
                and coerced_default < 0
            ):
                raise InvariantError(
                    f"{parsed.object_type}.{fname} default={coerced_default} cannot be negative",
                    code="NEGATIVE_DEFAULT_FORBIDDEN",
                )
            masked_map: dict[str, tuple[str, ...]] | None = None
            clean_roles: list[str] | None = None
            if parsed.masked_allowed_roles is not None:
                clean_roles = list(dict.fromkeys(str(r).strip() for r in parsed.masked_allowed_roles if str(r).strip()))
                if spec_now.roles:
                    unknown = sorted(set(clean_roles) - set(spec_now.roles))
                    if unknown:
                        raise InvariantError(
                            f"unknown masked allowed roles {unknown}",
                            code="UNKNOWN_ROLE",
                        )
                masked_map = {fname: tuple(clean_roles)}

            ov.extend_object(
                parsed.object_type,
                fields={fname: (py_type, coerced_default)},
                owned_fields=(fname,),
                non_negative_fields=(fname,) if parsed.non_negative else (),
                masked_fields=masked_map,
            )
            ov.update_display(
                {
                    "fields": {
                        f"{parsed.object_type}.{fname}": label_zh,
                        fname: label_zh,
                    },
                    "field_overrides": {
                        f"{parsed.object_type}.{fname}": label_zh,
                    },
                }
            )

            action_name: str | None = None
            action_label_zh: str | None = None
            pk_name = cur_cls.primary_key_name()
            if parsed.create_update_action:
                ot_snake = _pascal_to_snake(parsed.object_type)
                base_act = f"set_{ot_snake}_{fname}"
                action_name = base_act
                idx = 2
                while action_name in spec_now.actions or action_name in spec_now.edit_functions:
                    action_name = f"{base_act}_{idx}"
                    idx += 1
                obj_zh = str(obj_labels.get(parsed.object_type) or parsed.object_type)
                action_label_zh = f"设置{obj_zh}的{label_zh}"
                params_cls = create_model(
                    f"Set_{parsed.object_type}_{fname}_Params",
                    __module__="builder_workspace_overlay",
                    **{pk_name: (str, ...), fname: (py_type, ...)},
                )
                setter = _make_field_setter(
                    parsed.object_type,
                    pk_name,
                    fname,
                    bool(parsed.non_negative),
                )
                ov.add_edit_function(
                    action_name,
                    params=params_cls,
                    description=action_label_zh,
                    touched_object_types=(parsed.object_type,),
                )(setter)
                allowed_roles = (
                    tuple(
                        r
                        for r, rd in spec_now.roles.items()
                        if rd.kind != "external"
                    )
                    if spec_now.roles
                    else ()
                )
                ov.add_action(
                    action_name,
                    edit_function=action_name,
                    allowed_roles=allowed_roles,
                    affects_source=False,
                    description=action_label_zh,
                    touched_object_types=(parsed.object_type,),
                )
                ov.update_display(
                    {
                        "actions": {action_name: action_label_zh},
                        "edit_functions": {action_name: action_label_zh},
                    }
                )

            ot_zh = str(obj_labels.get(parsed.object_type) or parsed.object_type)
            return {
                "op_id": f"OP-{prior_ops_count + 1:03d}",
                "op": "add_field",
                "object_type": parsed.object_type,
                "object_label_zh": ot_zh,
                "field_name": fname,
                "label_zh": label_zh,
                "field_type": parsed.field_type,
                "default": coerced_default,
                "non_negative": bool(parsed.non_negative),
                "masked_allowed_roles": clean_roles,
                "create_update_action": bool(parsed.create_update_action),
                "generated_action": action_name,
                "generated_action_label_zh": action_label_zh,
                "primary_key": pk_name,
                "summary": f"{ot_zh}（{parsed.object_type}）· 新增字段「{label_zh}」（{fname}）",
            }

        if isinstance(parsed, AddObjectTypeOp):
            ot_name = parsed.name.strip()
            label_zh = parsed.label_zh.strip()
            if not label_zh:
                raise InvariantError("label_zh must not be empty", code="INVALID_PARAMETER")
            if ot_name in ("ObjectType", "BaseModel") or not _PASCAL_IDENT_RE.match(ot_name):
                raise InvariantError(f"invalid object type name {ot_name!r}", code="INVALID_PARAMETER")

            base_cls: type[ObjectType] = (
                ov.get_object_type(parsed.extends) if parsed.extends else ObjectType
            )
            if parsed.extends:
                pk_name = base_cls.primary_key_name()
            else:
                pk_name = parsed.primary_key.strip() or "id"
                if keyword.iskeyword(pk_name) or not _SNAKE_IDENT_RE.match(pk_name):
                    raise InvariantError(f"invalid primary_key {pk_name!r}", code="INVALID_PARAMETER")

            model_fields_spec: dict[str, tuple[Any, Any]] = {}
            if pk_name not in base_cls.model_fields:
                model_fields_spec[pk_name] = (str, ...)

            normalized_fields: list[dict[str, Any]] = []
            field_disp: dict[str, str] = {}
            field_overrides: dict[str, str] = {}
            for fld in parsed.fields:
                clean_fname = _normalize_ascii_snake(fld.name)
                if not clean_fname or not clean_fname[0].isalpha() or keyword.iskeyword(clean_fname):
                    raise InvariantError(f"invalid field name {fld.name!r}", code="INVALID_FIELD_NAME")
                flabel = fld.label_zh.strip() or clean_fname
                if clean_fname == pk_name:
                    field_disp[clean_fname] = flabel
                    field_overrides[f"{ot_name}.{clean_fname}"] = flabel
                    continue
                if clean_fname in model_fields_spec:
                    raise InvariantError(f"duplicate field {clean_fname!r}", code="OVERLAY_FIELD_COLLISION")
                fdefault = _coerce_primitive_default(fld.field_type, fld.default)
                model_fields_spec[clean_fname] = (_PRIMITIVE_TYPES[fld.field_type], fdefault)
                normalized_fields.append(
                    {
                        "name": clean_fname,
                        "label_zh": flabel,
                        "field_type": fld.field_type,
                        "default": fdefault,
                    }
                )
                field_disp[clean_fname] = flabel
                field_overrides[f"{ot_name}.{clean_fname}"] = flabel

            if parsed.transitions is not None:
                inits = list(parsed.initial_statuses or [])
                if not inits and parsed.transitions:
                    inits = [next(iter(parsed.transitions))]
                _validate_fsm_liveness(ot_name, inits, parsed.transitions)
                if "status" not in base_cls.model_fields and "status" not in model_fields_spec:
                    model_fields_spec["status"] = (str, inits[0] if inits else "active")
                    normalized_fields.append(
                        {
                            "name": "status",
                            "label_zh": "状态",
                            "field_type": "str",
                            "default": inits[0] if inits else "active",
                        }
                    )
                    field_disp.setdefault("status", "状态")
                    field_overrides.setdefault(f"{ot_name}.status", "状态")
            else:
                inits = list(parsed.initial_statuses or [])

            new_cls: type[ObjectType] = create_model(
                ot_name,
                __base__=base_cls,
                __module__="builder_workspace_overlay",
                **model_fields_spec,
            )
            new_cls.__primary_key__ = pk_name
            new_cls.__owned__ = True
            if inits:
                new_cls.__initial_statuses__ = tuple(inits)
            if parsed.transitions is not None:
                new_cls.__status_field__ = "status"
                new_cls.__transitions__ = {str(k): tuple(v) for k, v in parsed.transitions.items()}

            ov.add_object_type(new_cls)
            ov.update_display(
                {
                    "objects": {ot_name: label_zh},
                    "fields": field_disp,
                    "field_overrides": field_overrides,
                }
            )
            return {
                "op_id": f"OP-{prior_ops_count + 1:03d}",
                "op": "add_object_type",
                "name": ot_name,
                "label_zh": label_zh,
                "primary_key": pk_name,
                "extends": parsed.extends,
                "fields": normalized_fields,
                "initial_statuses": inits if parsed.initial_statuses is not None or parsed.transitions is not None else None,
                "transitions": dict(parsed.transitions) if parsed.transitions is not None else None,
                "summary": f"新增业务对象「{label_zh}」（{ot_name}）",
            }

        if isinstance(parsed, AddLinkOp):
            label_zh = parsed.label_zh.strip()
            if not label_zh:
                raise InvariantError("label_zh must not be empty", code="INVALID_PARAMETER")
            cur_cls = ov.get_object_type(parsed.object_type)
            ov.get_object_type(parsed.target_object_type)
            fname = _normalize_x_field_name(parsed.field_name, label_zh, cur_cls.model_fields)
            ann = (
                ObjectProperty[tuple[parsed.target_object_type, ...]]  # type: ignore[valid-type]
                if parsed.multiple
                else ObjectProperty[parsed.target_object_type]  # type: ignore[valid-type]
            )
            link_default: Any = () if parsed.multiple else ""
            ov.extend_object(
                parsed.object_type,
                fields={fname: (ann, link_default)},
                owned_fields=(fname,),
            )
            ov.update_display(
                {
                    "fields": {f"{parsed.object_type}.{fname}": label_zh, fname: label_zh},
                    "field_overrides": {f"{parsed.object_type}.{fname}": label_zh},
                    "object_properties": {f"{parsed.object_type}.{fname}": label_zh},
                }
            )
            src_zh = str(obj_labels.get(parsed.object_type) or parsed.object_type)
            dst_zh = str(obj_labels.get(parsed.target_object_type) or parsed.target_object_type)
            return {
                "op_id": f"OP-{prior_ops_count + 1:03d}",
                "op": "add_link",
                "object_type": parsed.object_type,
                "field_name": fname,
                "label_zh": label_zh,
                "target_object_type": parsed.target_object_type,
                "multiple": bool(parsed.multiple),
                "summary": f"{src_zh} → {dst_zh} · 新增关联「{label_zh}」（{fname}）",
            }

        if isinstance(parsed, AddRoleOp):
            rname = _normalize_ascii_snake(parsed.name)
            label_zh = parsed.label_zh.strip()
            if not label_zh:
                raise InvariantError("label_zh must not be empty", code="INVALID_PARAMETER")
            if not _SNAKE_IDENT_RE.match(rname) or keyword.iskeyword(rname):
                raise InvariantError(f"invalid role name {parsed.name!r}", code="INVALID_PARAMETER")
            if parsed.kind == "external" and parsed.accepts_external:
                raise InvariantError(
                    "external role cannot set accepts_external=True",
                    code="INVALID_PARAMETER",
                )
            clean_targets = list(
                dict.fromkeys(str(t).strip() for t in parsed.allowed_target_roles if str(t).strip())
            )
            if parsed.kind == "external":
                for tgt in clean_targets:
                    tdef = spec_now.roles.get(tgt)
                    if tdef is None or tdef.kind != "internal" or not tdef.accepts_external:
                        raise InvariantError(
                            f"external role {rname!r} allowed_target_roles entry {tgt!r} must be an internal accepts_external=True role",
                            code="EXTERNAL_TARGET_ROLE_FORBIDDEN",
                        )
            else:
                clean_targets = []
            desc = parsed.description.strip() or label_zh
            ov.add_role(
                rname,
                desc,
                kind=parsed.kind,
                accepts_external=bool(parsed.accepts_external),
                allowed_target_roles=tuple(clean_targets),
            )
            ov.update_display({"roles": {rname: label_zh}})
            suffix = "（外部角色）" if parsed.kind == "external" else ("（对外窗口）" if parsed.accepts_external else "")
            return {
                "op_id": f"OP-{prior_ops_count + 1:03d}",
                "op": "add_role",
                "name": rname,
                "label_zh": label_zh,
                "description": desc,
                "kind": parsed.kind,
                "accepts_external": bool(parsed.accepts_external),
                "allowed_target_roles": clean_targets,
                "summary": f"新增岗位角色「{label_zh}」{suffix}（{rname}）",
            }

        if isinstance(parsed, SetFieldMaskingOp):
            cur_cls = ov.get_object_type(parsed.object_type)
            fname = str(parsed.field_name).strip()
            if fname not in cur_cls.model_fields:
                raise InvariantError(
                    f"{parsed.object_type}.{fname} does not exist",
                    code="UNKNOWN_FIELD",
                )
            clean_roles = list(dict.fromkeys(str(r).strip() for r in parsed.allowed_roles if str(r).strip()))
            if spec_now.roles:
                unknown = sorted(set(clean_roles) - set(spec_now.roles))
                if unknown:
                    raise InvariantError(
                        f"unknown allowed roles {unknown}",
                        code="UNKNOWN_ROLE",
                    )
            ov.extend_object(
                parsed.object_type,
                masked_fields={fname: tuple(clean_roles)},
            )
            ot_zh = str(obj_labels.get(parsed.object_type) or parsed.object_type)
            return {
                "op_id": f"OP-{prior_ops_count + 1:03d}",
                "op": "set_field_masking",
                "object_type": parsed.object_type,
                "field_name": fname,
                "allowed_roles": clean_roles,
                "summary": f"{ot_zh}.{fname} 设置列级脱敏（白名单 {len(clean_roles)} 个角色）",
            }

        if isinstance(parsed, SetDisplayLabelOp):
            label_zh = parsed.label_zh.strip()
            if not label_zh:
                raise InvariantError("label_zh must not be empty", code="INVALID_PARAMETER")
            patch: dict[str, dict[str, str]] = {parsed.category: {parsed.key: label_zh}}
            if parsed.category == "fields" and "." in parsed.key:
                patch["field_overrides"] = {parsed.key: label_zh}
            ov.update_display(patch)
            return {
                "op_id": f"OP-{prior_ops_count + 1:03d}",
                "op": "set_display_label",
                "category": parsed.category,
                "key": parsed.key,
                "label_zh": label_zh,
                "summary": f"更新展示名 {parsed.key} -> 「{label_zh}」",
            }

        raise InvariantError("unsupported builder operation", code="INVALID_PARAMETER")

    def _build_candidate_spec(
        self,
        ops: Sequence[Mapping[str, Any]],
    ) -> tuple[OntologySpec, list[dict[str, Any]]]:
        if not ops:
            restored = OntologySpec(
                read_only_source=self.base_spec.read_only_source,
                extends=(self.base_spec,),
            )
            restored.display = copy.deepcopy(self._base_display)
            existing_disjoint = tuple(getattr(self.base_spec, "__disjoint_types__", ()) or ())
            if existing_disjoint:
                setattr(restored, "__disjoint_types__", existing_disjoint)
            return restored, []

        ov = OverlayBuilder(
            self.base_spec,
            overlay_id="builder_live_overlay",
            require_x_prefix=True,
        )
        normalized_ops: list[dict[str, Any]] = []
        for idx, raw_op in enumerate(ops):
            parsed = self._validate_raw_op(raw_op)
            norm = self._apply_one_to_builder(ov, parsed, idx)
            normalized_ops.append(norm)
        candidate = ov.build()
        return candidate, normalized_ops

    @staticmethod
    def prune_dropped_fields(
        rt: Any,
        prev_spec: OntologySpec,
        new_spec: OntologySpec,
    ) -> None:
        """Strip retracted extension fields from stored objects so Pydantic extra='forbid' stays valid."""
        if rt is None:
            return
        for ot_name, new_cls in new_spec.object_types.items():
            prev_cls = prev_spec.object_types.get(ot_name)
            if prev_cls is None:
                continue
            dropped = set(prev_cls.model_fields.keys()) - set(new_cls.model_fields.keys())
            if not dropped:
                continue
            for loaded in rt.load_all(ot_name):
                if any(df in loaded.data for df in dropped):
                    cleaned_data = {
                        k: v for k, v in loaded.data.items() if k in new_cls.model_fields
                    }
                    cleaned_obj = new_cls.model_validate(cleaned_data)
                    rt.put_object(cleaned_obj)

    def _activate_candidate(
        self,
        candidate_spec: OntologySpec,
        normalized_ops: list[dict[str, Any]],
        raw_ops: list[dict[str, Any]],
    ) -> None:
        if self._static_checker is not None:
            report = self._static_checker(candidate_spec)
            if isinstance(report, Mapping) and str(report.get("verdict") or "") not in ("", "HEALTHY"):
                raise InvariantError(
                    "candidate extension failed deterministic model health check",
                    code="BUILDER_STATIC_CHECK_FAILED",
                )
        prev_spec = self._runtime.spec if self._runtime is not None else self.base_spec
        if self._runtime is not None:
            self._runtime.spec = candidate_spec
            self._runtime._store.ensure_spec_storage(candidate_spec)
            self._runtime._sync_registry()
            self.prune_dropped_fields(self._runtime, prev_spec, candidate_spec)
        self._raw_ops = raw_ops
        self._ops = normalized_ops
        if self._on_spec_activated is not None:
            self._on_spec_activated(candidate_spec)

    def apply_op(self, raw_op: Mapping[str, Any]) -> dict[str, Any]:
        with self._lock:
            parsed = self._validate_raw_op(raw_op)
            candidate_raw = [*self._raw_ops, parsed.model_dump(mode="python")]
            candidate_spec, normalized = self._build_candidate_spec(candidate_raw)
            self._activate_candidate(candidate_spec, normalized, candidate_raw)
            return copy.deepcopy(normalized[-1])

    def undo(self) -> dict[str, Any] | None:
        with self._lock:
            if not self._ops:
                return None
            removed = copy.deepcopy(self._ops[-1])
            candidate_raw = list(self._raw_ops[:-1])
            candidate_spec, normalized = self._build_candidate_spec(candidate_raw)
            self._activate_candidate(candidate_spec, normalized, candidate_raw)
            return removed

    def reset(self) -> list[dict[str, Any]]:
        with self._lock:
            removed = self.list_ops()
            candidate_spec, normalized = self._build_candidate_spec([])
            self._activate_candidate(candidate_spec, normalized, [])
            return removed

    def export_python_code(self) -> str:
        with self._lock:
            ops_snapshot = self.list_ops()

        lines: list[str] = [
            '"""Deterministic OpenOntology Overlay Extension (generated cleanly by Builder)."""',
            "",
            "from typing import Any",
            "",
            "from pydantic import BaseModel",
            "",
            "from open_ontology import InvariantError, ObjectProperty, ObjectType, OntologySpec",
            "from open_ontology.overlay import OverlayBuilder",
            "",
            "",
            "def apply_builder_overlay(base_spec: OntologySpec) -> OntologySpec:",
            '    """Apply monotonically validated workspace extensions to a frozen base spec."""',
            '    ov = OverlayBuilder(base_spec, overlay_id="builder_live_overlay", require_x_prefix=True)',
        ]
        if not ops_snapshot:
            lines.append("    return ov.build()")
            code = "\n".join(lines) + "\n"
            ast.parse(code)
            return code

        for idx, op in enumerate(ops_snapshot, start=1):
            kind = op["op"]
            lines.append("")
            lines.append(f"    # Step {idx}: {_safe_comment(op.get('summary') or kind)}")
            if kind == "add_field":
                ot_name = op["object_type"]
                fname = op["field_name"]
                ftype = op["field_type"]
                fdefault = op["default"]
                non_neg = bool(op.get("non_negative", False))
                masked_roles = op.get("masked_allowed_roles")
                label_zh = op["label_zh"]
                lines.append("    ov.extend_object(")
                lines.append(f"        {ot_name!r},")
                lines.append(f"        fields={{{fname!r}: ({ftype}, {fdefault!r})}},")
                lines.append(f"        owned_fields=({fname!r},),")
                if non_neg:
                    lines.append(f"        non_negative_fields=({fname!r},),")
                if masked_roles is not None:
                    lines.append(f"        masked_fields={{{fname!r}: {tuple(masked_roles)!r}}},")
                lines.append("    )")
                lines.append(
                    "    ov.update_display({"
                    f"'fields': {{{f'{ot_name}.{fname}'!r}: {label_zh!r}, {fname!r}: {label_zh!r}}}, "
                    f"'field_overrides': {{{f'{ot_name}.{fname}'!r}: {label_zh!r}}}"
                    "})"
                )
                if op.get("create_update_action") and op.get("generated_action"):
                    act_name = str(op["generated_action"])
                    act_label = str(op.get("generated_action_label_zh") or act_name)
                    pk_name = str(op.get("primary_key") or "id")
                    param_cls_name = f"_Set{idx}Params"
                    fn_name = f"_set_field_handler_{idx}"
                    lines.append(f"    class {param_cls_name}(BaseModel):")
                    lines.append(f"        {pk_name}: str")
                    lines.append(f"        {fname}: {ftype}")
                    lines.append("")
                    lines.append("    @ov.add_edit_function(")
                    lines.append(f"        {act_name!r},")
                    lines.append(f"        params={param_cls_name},")
                    lines.append(f"        description={act_label!r},")
                    lines.append(f"        touched_object_types=({ot_name!r},),")
                    lines.append("    )")
                    lines.append(f"    def {fn_name}(ctx: Any, params: {param_cls_name}) -> None:")
                    lines.append(f"        target = ctx.require(ctx.spec.get_object_type({ot_name!r}), getattr(params, {pk_name!r}))")
                    lines.append(f"        val = getattr(params, {fname!r})")
                    if non_neg:
                        lines.append(
                            f"        if isinstance(val, (int, float)) and not isinstance(val, bool) and val < 0:"
                        )
                        lines.append(
                            f"            raise InvariantError({f'{ot_name}.{fname} cannot be negative'!r}, code='NON_NEGATIVE_VIOLATION')"
                        )
                    lines.append(f"        ctx.modify(target, {fname}=val)")
                    lines.append("")
                    lines.append("    ov.add_action(")
                    lines.append(f"        {act_name!r},")
                    lines.append(f"        edit_function={act_name!r},")
                    lines.append(
                        "        allowed_roles=tuple(r for r, rd in ov._spec.roles.items() if rd.kind != 'external'),"
                    )
                    lines.append("        affects_source=False,")
                    lines.append(f"        description={act_label!r},")
                    lines.append(f"        touched_object_types=({ot_name!r},),")
                    lines.append("    )")
                    lines.append(
                        "    ov.update_display({"
                        f"'actions': {{{act_name!r}: {act_label!r}}}, "
                        f"'edit_functions': {{{act_name!r}: {act_label!r}}}"
                        "})"
                    )
            elif kind == "add_object_type":
                ot_name = op["name"]
                pk_name = op["primary_key"]
                extends_name = op.get("extends")
                base_expr = "ObjectType"
                if extends_name:
                    base_var = f"_BaseObj_{idx}"
                    lines.append(f"    {base_var} = ov.get_object_type({extends_name!r})")
                    base_expr = base_var
                lines.append(f"    class {ot_name}({base_expr}):")
                lines.append(f"        __primary_key__ = {pk_name!r}")
                lines.append("        __owned__ = True")
                if op.get("initial_statuses"):
                    lines.append(f"        __initial_statuses__ = {tuple(op['initial_statuses'])!r}")
                if op.get("transitions") is not None:
                    lines.append("        __status_field__ = 'status'")
                    trans_repr = {str(k): tuple(v) for k, v in op["transitions"].items()}
                    lines.append(f"        __transitions__ = {trans_repr!r}")
                if not extends_name:
                    lines.append(f"        {pk_name}: str")
                for fld in op.get("fields") or ():
                    lines.append(f"        {fld['name']}: {fld['field_type']} = {fld['default']!r}")
                lines.append(f"    ov.add_object_type({ot_name})")
                fdisp = {fld["name"]: fld["label_zh"] for fld in op.get("fields") or ()}
                lines.append(
                    "    ov.update_display({"
                    f"'objects': {{{ot_name!r}: {op['label_zh']!r}}}, "
                    f"'fields': {fdisp!r}"
                    "})"
                )
            elif kind == "add_link":
                ot_name = op["object_type"]
                fname = op["field_name"]
                target_ot = op["target_object_type"]
                multiple = bool(op.get("multiple", False))
                ann_expr = (
                    f"ObjectProperty[tuple[{target_ot!r}, ...]]"
                    if multiple
                    else f"ObjectProperty[{target_ot!r}]"
                )
                def_expr = "()" if multiple else "''"
                label_zh = op["label_zh"]
                lines.append(
                    f"    ov.extend_object({ot_name!r}, fields={{{fname!r}: ({ann_expr}, {def_expr})}}, owned_fields=({fname!r},))"
                )
                lines.append(
                    "    ov.update_display({"
                    f"'fields': {{{f'{ot_name}.{fname}'!r}: {label_zh!r}, {fname!r}: {label_zh!r}}}, "
                    f"'field_overrides': {{{f'{ot_name}.{fname}'!r}: {label_zh!r}}}, "
                    f"'object_properties': {{{f'{ot_name}.{fname}'!r}: {label_zh!r}}}"
                    "})"
                )
            elif kind == "add_role":
                r_kind = str(op.get("kind") or "internal")
                r_accepts = bool(op.get("accepts_external", False))
                r_targets = tuple(op.get("allowed_target_roles") or ())
                if r_kind == "internal" and not r_accepts and not r_targets:
                    lines.append(f"    ov.add_role({op['name']!r}, {op['description']!r})")
                else:
                    lines.append(
                        f"    ov.add_role({op['name']!r}, {op['description']!r}, "
                        f"kind={r_kind!r}, accepts_external={r_accepts!r}, "
                        f"allowed_target_roles={r_targets!r})"
                    )
                lines.append(f"    ov.update_display({{'roles': {{{op['name']!r}: {op['label_zh']!r}}}}})")
            elif kind == "set_field_masking":
                ot_name = op["object_type"]
                fname = op["field_name"]
                lines.append(
                    f"    ov.extend_object({ot_name!r}, masked_fields={{{fname!r}: {tuple(op['allowed_roles'])!r}}})"
                )
            elif kind == "set_display_label":
                cat = op["category"]
                k = op["key"]
                lbl = op["label_zh"]
                patch = {cat: {k: lbl}}
                if cat == "fields" and "." in k:
                    patch["field_overrides"] = {k: lbl}
                lines.append(f"    ov.update_display({patch!r})")

        lines.append("")
        lines.append("    return ov.build()")
        code = "\n".join(lines) + "\n"
        ast.parse(code)
        return code
