"""Pure M2 Declarative Builder Workspace over OverlayBuilder (zero exec/eval).

Executes whitelisted declarative schema/overlay operations safely through
``OverlayBuilder``, runs deterministic health checks before hot-swapping
``runtime.spec``, supports transactional rollback, undo/reset, and compiles the
applied extension stack deterministically into runnable native Python code.
"""

from __future__ import annotations

import __future__ as _future_mod
import ast
import builtins
import collections
from collections.abc import Callable, Mapping, Sequence
import copy
import datetime
import decimal
from decimal import Decimal
import dis
import functools
import hashlib
import inspect
import itertools
import json
import keyword
import math
import re
import _strptime
import threading
import time
import types
import typing
from typing import Any, Literal
import uuid
from uuid import UUID

import pydantic
from pydantic import AnyUrl, BaseModel, ConfigDict, Field, ValidationError, create_model
from pydantic_core import PydanticUndefined

from . import overlay as _overlay_mod, spec as _spec_mod
from .inbox import register_work_item_primitives
from .overlay import OverlayBuilder, _validate_fsm_liveness
from .spec import (
    Actor,
    ActorRef,
    InvariantError,
    ObjectNotFoundError,
    ObjectProperty,
    ObjectType,
    ObjectTypeDef,
    OntologyObject,
    OntologySpec,
    OpenOntologyError,
    PermissionDeniedError,
    ScopedViewSpec,
    ValueObject,
    extract_actor_ref_meta,
    extract_object_property_meta,
    extract_value_object_meta,
)

__all__ = [
    "BUILDER_LIVE_EDIT_DISABLED",
    "BuilderWorkspace",
    "CustomLogicOverlayProxy",
    "validate_custom_logic_ast",
    "AddFieldOp",
    "AddValueTypeOp",
    "AddObjectTypeOp",
    "AddLinkOp",
    "AddRoleOp",
    "SetRoleSopOp",
    "AddScopedViewOp",
    "RemoveScopedViewOp",
    "SetFieldMaskingOp",
    "SetDisplayLabelOp",
    "AddCreateActionOp",
    "AddUpdateActionOp",
    "AddTransitionActionOp",
    "RemoveActionOp",
    "RemoveObjectTypeOp",
    "RemoveRoleOp",
    "RemoveFieldOp",
    "RemoveLinkOp",
    "TransitionGuardDecl",
    "LinkedEffectDecl",
]

BUILDER_LIVE_EDIT_DISABLED = "BUILDER_LIVE_EDIT_DISABLED"

_PRIMITIVE_TYPES: dict[str, Any] = {
    "str": str,
    "int": int,
    "float": float,
    "Decimal": Decimal,
    "bool": bool,
    "date": datetime.date,
    "datetime": datetime.datetime,
    "time": datetime.time,
    "UUID": UUID,
    "AnyUrl": AnyUrl,
    "list[str]": list[str],
    "dict[str, Any]": dict[str, Any],
    "actor_ref": ActorRef,
}

_PYDANTIC_FIELD_TYPE_LITERAL = Literal[
    "str",
    "int",
    "float",
    "Decimal",
    "bool",
    "date",
    "datetime",
    "time",
    "UUID",
    "AnyUrl",
    "list[str]",
    "dict[str, Any]",
    "actor_ref",
]

_NEUTRAL_REQUIRED_BACKFILLS: dict[str, Any] = {
    "str": "",
    "int": 0,
    "float": 0.0,
    "Decimal": Decimal("0"),
    "bool": False,
    "list[str]": [],
    "dict[str, Any]": {},
}

_TEMPORAL_PY_EXPORTS: dict[str, str] = {
    "date": "_oo_dt.date",
    "datetime": "_oo_dt.datetime",
    "time": "_oo_dt.time",
}


def _dump_raw_op(parsed: BaseModel) -> dict[str, Any]:
    return {"op": getattr(parsed, "op", ""), **parsed.model_dump(mode="python", exclude_unset=True)}


def _validate_actor_role_decl(spec_now: OntologySpec, field_type: str, actor_role: Any) -> str:
    clean = str(actor_role or "").strip()
    if clean and field_type != "actor_ref":
        raise InvariantError(
            f"actor_role is only supported when field_type='actor_ref' (got {field_type!r})",
            code="INVALID_PARAMETER",
        )
    if clean and spec_now.roles:
        rdef = spec_now.roles.get(clean)
        if rdef is None:
            raise InvariantError(f"unknown actor_role {clean!r}", code="UNKNOWN_ROLE")
        if rdef.kind == "external":
            raise InvariantError(
                f"actor_role {clean!r} must reference an internal role, not external",
                code="INVALID_PARAMETER",
            )
    return clean


def _resolve_value_field_type(
    field_type: str,
    value_types: Mapping[str, type[ValueObject]] | None,
) -> tuple[Any, bool, str | None]:
    """Resolve ``V`` or ``list[V]`` against registered ``value_types``."""
    ft = str(field_type or "").strip()
    if not value_types or not ft:
        return None, False, None
    if ft in value_types:
        return value_types[ft], False, ft
    if ft.startswith("list[") and ft.endswith("]"):
        inner = ft[5:-1].strip()
        if inner in value_types:
            return list[value_types[inner]], True, inner  # type: ignore[valid-type]
    return None, False, None


def _coerce_typed_field_value(
    field_type: str,
    raw_val: Any,
    *,
    actor_role: str = "",
    value_types: Mapping[str, type[ValueObject]] | None = None,
) -> tuple[Any, Any]:
    """Validate and coerce ``raw_val`` into ``(python_val, json_val)`` using Pydantic ``TypeAdapter``."""
    vt_ann, is_vt_multi, _ = _resolve_value_field_type(field_type, value_types)
    if vt_ann is not None:
        val_in: Any = raw_val
        if isinstance(raw_val, str):
            txt = raw_val.strip()
            if not txt:
                val_in = [] if is_vt_multi else {}
            else:
                try:
                    val_in = json.loads(txt)
                except Exception as exc:
                    raise InvariantError(
                        f"invalid {field_type} JSON value {raw_val!r}: {exc}",
                        code="INVALID_PARAMETER",
                    ) from None
        adapter = pydantic.TypeAdapter(vt_ann)
        try:
            coerced = adapter.validate_python(val_in)
        except Exception as exc:
            raise InvariantError(
                f"invalid {field_type} value {raw_val!r}: {exc}",
                code="INVALID_PARAMETER",
            ) from None
        return coerced, adapter.dump_python(coerced, mode="json")

    if field_type not in _PRIMITIVE_TYPES:
        raise InvariantError(f"unsupported field_type {field_type!r}", code="INVALID_PARAMETER")
    base_type: Any = (
        (ActorRef[actor_role] if actor_role else ActorRef)
        if field_type == "actor_ref"
        else _PRIMITIVE_TYPES[field_type]
    )
    val_in = raw_val
    if field_type in ("int", "float") and isinstance(val_in, bool):
        raise InvariantError(f"value for {field_type} field cannot be bool", code="INVALID_PARAMETER")
    if field_type == "Decimal" and isinstance(val_in, bool):
        raise InvariantError("value for Decimal field cannot be bool", code="INVALID_PARAMETER")
    if field_type == "list[str]" and isinstance(val_in, str):
        stripped = val_in.strip()
        if not stripped:
            val_in = []
        elif stripped.startswith("["):
            try:
                val_in = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise InvariantError(f"invalid list[str] value {raw_val!r}: {exc}", code="INVALID_PARAMETER") from None
        else:
            val_in = [part.strip() for part in re.split(r"[,，]", stripped) if part.strip()]
    elif field_type == "dict[str, Any]" and isinstance(val_in, str):
        stripped = val_in.strip()
        if not stripped:
            val_in = {}
        else:
            try:
                val_in = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise InvariantError(f"invalid dict[str, Any] value {raw_val!r}: {exc}", code="INVALID_PARAMETER") from None
            if not isinstance(val_in, dict):
                raise InvariantError("dict[str, Any] value must be a JSON object", code="INVALID_PARAMETER")
    elif field_type == "actor_ref":
        sval = str(val_in).strip()
        if not sval:
            raise InvariantError("actor_ref value must not be empty", code="INVALID_PARAMETER")
        val_in = sval

    adapter = pydantic.TypeAdapter(base_type)
    try:
        coerced = adapter.validate_python(val_in)
    except Exception as exc:
        raise InvariantError(
            f"invalid {field_type} value {raw_val!r}: {exc}",
            code="INVALID_PARAMETER",
        ) from None
    json_val = adapter.dump_python(coerced, mode="json")
    return coerced, json_val


def _build_pydantic_field_spec(
    field_type: str,
    has_explicit_default: bool,
    raw_default: Any,
    *,
    actor_role: str = "",
    force_optional: bool = False,
    explicit_required: bool | None = None,
    value_types: Mapping[str, type[ValueObject]] | None = None,
) -> tuple[Any, Any, bool, Any, Any]:
    """Return ``(model_ann, model_default, is_required, json_default, base_ann)`` for a Pydantic field."""
    vt_ann, is_vt_multi, _ = _resolve_value_field_type(field_type, value_types)
    if vt_ann is not None:
        if explicit_required is True:
            if has_explicit_default and raw_default is not None:
                raise InvariantError(
                    "required=True cannot be combined with a non-null default value",
                    code="INVALID_PARAMETER",
                )
            if force_optional:
                return vt_ann | None, None, False, None, vt_ann
            return vt_ann, ..., True, None, vt_ann
        if is_vt_multi:
            if not has_explicit_default or raw_default is None or raw_default == "":
                return vt_ann, Field(default_factory=list), False, [], vt_ann
            coerced_v, json_v = _coerce_typed_field_value(
                field_type, raw_default, value_types=value_types
            )
            snap_v = copy.deepcopy(coerced_v)
            return vt_ann, Field(default_factory=lambda v=snap_v: copy.deepcopy(v)), False, json_v, vt_ann
        if not has_explicit_default:
            if force_optional:
                return vt_ann | None, None, False, None, vt_ann
            return vt_ann, ..., True, None, vt_ann
        if raw_default is None or raw_default == "":
            return vt_ann | None, None, False, None, vt_ann
        coerced_v, json_v = _coerce_typed_field_value(
            field_type, raw_default, value_types=value_types
        )
        return vt_ann, coerced_v, False, json_v, vt_ann

    if field_type not in _PRIMITIVE_TYPES:
        raise InvariantError(f"unsupported field_type {field_type!r}", code="INVALID_PARAMETER")
    base_type: Any = (
        (ActorRef[actor_role] if actor_role else ActorRef)
        if field_type == "actor_ref"
        else _PRIMITIVE_TYPES[field_type]
    )
    if explicit_required is True:
        if has_explicit_default and raw_default is not None:
            raise InvariantError(
                "required=True cannot be combined with a non-null default value",
                code="INVALID_PARAMETER",
            )
        if force_optional:
            return base_type | None, None, False, None, base_type
        return base_type, ..., True, None, base_type

    if explicit_required is False:
        if (
            not has_explicit_default
            or raw_default is None
            or (field_type != "str" and raw_default == "")
        ):
            return base_type | None, None, False, None, base_type
        coerced_v, json_v = _coerce_typed_field_value(
            field_type,
            raw_default,
            actor_role=actor_role,
        )
        if field_type in ("list[str]", "dict[str, Any]"):
            snap_v = copy.deepcopy(coerced_v)
            return base_type, Field(default_factory=lambda v=snap_v: copy.deepcopy(v)), False, json_v, base_type
        return base_type, coerced_v, False, json_v, base_type

    if not has_explicit_default and not force_optional:
        return base_type, ..., True, None, base_type
    if field_type in ("date", "datetime", "time", "Decimal", "UUID", "AnyUrl"):
        if raw_default is None or raw_default == "":
            return base_type | None, None, False, None, base_type
        coerced_dt, json_dt = _coerce_typed_field_value(field_type, raw_default)
        return base_type, coerced_dt, False, json_dt, base_type
    if field_type in ("list[str]", "dict[str, Any]"):
        if raw_default is None or raw_default == "":
            return base_type | None, None, False, None, base_type
        coerced_col, json_col = _coerce_typed_field_value(field_type, raw_default)
        snap_col = copy.deepcopy(coerced_col)
        return base_type, Field(default_factory=lambda v=snap_col: copy.deepcopy(v)), False, json_col, base_type
    if field_type == "actor_ref":
        if raw_default is None or raw_default == "":
            return base_type | None, None, False, None, base_type
        sval = str(raw_default).strip()
        return base_type, sval, False, sval, base_type
    coerced = _coerce_primitive_default(field_type, raw_default)
    return base_type, coerced, False, coerced, base_type


def _resolve_action_param_type(
    finfo: Any,
    *,
    optional_nullable: bool = False,
) -> tuple[Any, str]:
    """Preserve exact Pydantic types (temporal, Decimal, UUID, AnyUrl, collections, ActorRef, primitives) on action params."""
    is_aref, actor_role = extract_actor_ref_meta(finfo)
    if is_aref:
        base_ann: Any = ActorRef[actor_role] if actor_role else ActorRef
        py_base = f"ActorRef[{actor_role!r}]" if actor_role else "ActorRef"
        return (base_ann | None if optional_nullable else base_ann), (
            f"{py_base} | None" if optional_nullable else py_base
        )
    vt_meta = extract_value_object_meta(finfo)
    if vt_meta is not None:
        vcls, is_vt_multi = vt_meta
        base_vt_ann: Any = list[vcls] if is_vt_multi else vcls  # type: ignore[valid-type]
        py_vt_base = f"list[{vcls.__name__}]" if is_vt_multi else vcls.__name__
        return (base_vt_ann | None if optional_nullable else base_vt_ann), (
            f"{py_vt_base} | None" if optional_nullable else py_vt_base
        )
    ann = finfo.annotation
    origin = typing.get_origin(ann)
    if origin in (typing.Union, types.UnionType):
        non_none = [a for a in typing.get_args(ann) if a is not type(None)]
        if len(non_none) == 1:
            ann = non_none[0]
            origin = typing.get_origin(ann)
    if ann is datetime.datetime:
        base_ann, py_base = datetime.datetime, "_oo_dt.datetime"
    elif ann is datetime.date:
        base_ann, py_base = datetime.date, "_oo_dt.date"
    elif ann is datetime.time:
        base_ann, py_base = datetime.time, "_oo_dt.time"
    elif ann is Decimal:
        base_ann, py_base = Decimal, "Decimal"
    elif ann is UUID:
        base_ann, py_base = UUID, "UUID"
    elif ann is AnyUrl:
        base_ann, py_base = AnyUrl, "AnyUrl"
    elif origin is list:
        base_ann, py_base = list[str], "list[str]"
    elif origin is dict:
        base_ann, py_base = dict[str, Any], "dict[str, Any]"
    else:
        tname = "str"
        for k, pt in _PRIMITIVE_TYPES.items():
            if k not in ("str", "int", "float", "bool"):
                continue
            if ann is pt:
                tname = k
                break
        base_ann, py_base = _PRIMITIVE_TYPES[tname], tname
    return (base_ann | None if optional_nullable else base_ann), (
        f"{py_base} | None" if optional_nullable else py_base
    )


def _serialize_spec_default(val: Any) -> Any:
    if val is PydanticUndefined:
        return None
    if isinstance(val, BaseModel):
        return val.model_dump(mode="json")
    if isinstance(val, (datetime.date, datetime.datetime, datetime.time)):
        return val.isoformat()
    if isinstance(val, (Decimal, UUID, AnyUrl)):
        return str(val)
    if isinstance(val, list):
        return [_serialize_spec_default(item) for item in val]
    if isinstance(val, dict):
        return {str(k): _serialize_spec_default(v) for k, v in val.items()}
    return val


def _py_export_field_type(field_type: str, *, actor_role: str = "", nullable: bool = False) -> str:
    if field_type == "actor_ref":
        base = f"ActorRef[{actor_role!r}]" if actor_role else "ActorRef"
    elif field_type in _TEMPORAL_PY_EXPORTS:
        base = _TEMPORAL_PY_EXPORTS[field_type]
    else:
        base = field_type
    return f"{base} | None" if nullable else base


def _py_export_default_expr(field_type: str, default_val: Any) -> str:
    if default_val is None:
        return "None"
    ft_clean = str(field_type or "").split("|")[0].strip()
    ft_low = ft_clean.lower()
    if isinstance(default_val, datetime.datetime) or (
        ("datetime" in ft_low) and isinstance(default_val, str)
    ):
        iso = default_val.isoformat() if isinstance(default_val, datetime.datetime) else str(default_val)
        return f"_oo_dt.datetime.fromisoformat({iso!r})"
    if isinstance(default_val, datetime.date) or (
        ("date" in ft_low and "datetime" not in ft_low) and isinstance(default_val, str)
    ):
        iso = default_val.isoformat() if isinstance(default_val, datetime.date) else str(default_val)
        return f"_oo_dt.date.fromisoformat({iso!r})"
    if isinstance(default_val, datetime.time) or (
        ("time" in ft_low and "datetime" not in ft_low) and isinstance(default_val, str)
    ):
        iso = default_val.isoformat() if isinstance(default_val, datetime.time) else str(default_val)
        return f"_oo_dt.time.fromisoformat({iso!r})"
    if field_type == "Decimal" or isinstance(default_val, Decimal):
        return f"Decimal({str(default_val)!r})"
    if field_type == "UUID" or isinstance(default_val, UUID):
        return f"UUID({str(default_val)!r})"
    if field_type == "AnyUrl" or isinstance(default_val, AnyUrl):
        return f"AnyUrl({str(default_val)!r})"
    if ft_clean.startswith("list[") and ft_clean.endswith("]") and ft_clean != "list[str]" and isinstance(default_val, list):
        inner = ft_clean[5:-1].strip()
        if not default_val:
            return "Field(default_factory=list)"
        items_expr = ", ".join(f"{inner}(**{repr(item)})" if isinstance(item, dict) else repr(item) for item in default_val)
        return f"Field(default_factory=lambda: [{items_expr}])"
    if isinstance(default_val, dict) and ft_clean not in ("dict[str, Any]", "dict") and ft_clean[:1].isupper():
        return f"{ft_clean}(**{repr(default_val)})"
    if isinstance(default_val, (list, dict)) or field_type in ("list[str]", "dict[str, Any]"):
        return f"Field(default_factory=lambda: {repr(default_val)})"
    return repr(default_val)

_SNAKE_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_X_IDENT_RE = re.compile(r"^x_[a-z0-9_]+$")
_PASCAL_IDENT_RE = re.compile(r"^[A-Z][A-Za-z0-9_]*$")


def _safe_comment(text: str) -> str:
    return re.sub(r"[\r\n]+", " ", str(text or "")).strip()


def _infer_title_field(
    ot_label_zh: str,
    pk_name: str,
    candidates: Sequence[tuple[str, str, str]],
) -> str | None:
    """Pick the best human display title field, preferring names over job-rank ``title``."""
    best_name: str | None = None
    best_score = 0
    exact_zh = {
        "姓名",
        "名称",
        "全称",
        f"{ot_label_zh}姓名",
        f"{ot_label_zh}名称",
    }
    for fname, flabel, ftype in candidates:
        if ftype != "str" or fname in (pk_name, "status"):
            continue
        score = 0
        if fname in ("name", "display_name", "full_name") or flabel in exact_zh:
            score = 100
        elif (
            fname.endswith("_name")
            and not any(tok in flabel for tok in ("状态", "编号", "账号"))
        ) or any(flabel.endswith(sfx) for sfx in ("姓名", "名称", "标题", "主题")):
            score = 90
        elif (
            (fname in ("title", "subject") or fname.endswith("_title"))
            and not any(tok in flabel for tok in ("职称", "职务", "头衔", "职级", "岗位", "称谓"))
        ):
            score = 60
        if score > best_score:
            best_score = score
            best_name = fname
    return best_name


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


def _normalize_clean_field_name(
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
            slug = f"field_{digest}"
    if keyword.iskeyword(slug) or not _SNAKE_IDENT_RE.match(slug):
        raise InvariantError(
            f"invalid field name {slug!r}",
            code="INVALID_FIELD_NAME",
        )
    if raw_name.strip() and slug in existing_fields:
        raise InvariantError(
            f"field {slug!r} already exists",
            code="OVERLAY_FIELD_COLLISION",
        )
    if not raw_name.strip() and slug in existing_fields:
        base = slug
        idx = 2
        while f"{base}_{idx}" in existing_fields:
            idx += 1
        slug = f"{base}_{idx}"
    return slug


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
            and isinstance(val, (int, float, Decimal))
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
    field_type: str = "str"
    actor_role: str = ""
    required: bool | None = None
    default: str | int | float | bool | list[Any] | dict[str, Any] | None = None
    non_negative: bool = False
    masked_allowed_roles: list[str] | None = None
    create_update_action: bool = False
    replace: bool = False


class ObjectFieldDecl(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    label_zh: str = ""
    field_type: str = "str"
    actor_role: str = ""
    required: bool | None = None
    default: str | int | float | bool | list[Any] | dict[str, Any] | None = None
    non_negative: bool = False


class AddValueTypeOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["add_value_type"] = "add_value_type"
    name: str
    label_zh: str = ""
    description: str = ""
    fields: list[ObjectFieldDecl] = Field(default_factory=list)
    replace: bool = False


class AddObjectTypeOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["add_object_type"] = "add_object_type"
    name: str
    label_zh: str = ""
    description: str = ""
    primary_key: str = "id"
    extends: str | None = None
    aggregate_root: bool = False
    security_tag_fields: list[str] = Field(default_factory=list)
    fields: list[ObjectFieldDecl] = Field(default_factory=list)
    initial_statuses: list[str] | None = None
    transitions: dict[str, list[str]] | None = None
    replace: bool = False


class AddLinkOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["add_link"] = "add_link"
    object_type: str
    field_name: str = ""
    label_zh: str
    target_object_type: str
    multiple: bool = False
    is_security_tag: bool = False
    required: bool | None = None
    composition: bool = False
    replace: bool = False


class AddRoleOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["add_role"] = "add_role"
    name: str
    label_zh: str = ""
    description: str = ""
    kind: Literal["internal", "external"] = "internal"
    accepts_external: bool = False
    allowed_target_roles: list[str] = Field(default_factory=list)
    allowed_delegate_roles: list[str] = Field(default_factory=list)
    disclosure_view: str = ""
    sop: str = ""
    replace: bool = False


class SetRoleSopOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["set_role_sop"] = "set_role_sop"
    role: str
    sop: str = ""


class AddScopedViewOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["add_view"] = "add_view"
    name: str
    description: str = ""
    object_types: list[str] = Field(default_factory=list)
    actions: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    include_reachable_objects: bool = False
    replace: bool = False


class SetFieldMaskingOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["set_field_masking"] = "set_field_masking"
    object_type: str
    field_name: str
    allowed_roles: list[str] = Field(default_factory=list)


class SetDisplayLabelOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["set_display_label"] = "set_display_label"
    category: Literal["objects", "fields", "actions", "roles", "statuses"]
    key: str
    label_zh: str


class TransitionGuardDecl(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["field_threshold", "linked_status", "field_non_empty"]
    field: str = ""
    op: Literal["le", "lt", "ge", "gt", "eq", "ne"] = "le"
    value: float | int = 0
    bypass_roles: list[str] = Field(default_factory=list)
    link_field: str = ""
    required_statuses: list[str] = Field(default_factory=list)
    error_code: str = ""
    message: str = ""


class LinkedEffectDecl(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["transition_linked", "adjust_linked_number"]
    link_field: str
    to_status: str = ""
    allowed_from_statuses: list[str] = Field(default_factory=list)
    target_field: str = ""
    mode: Literal["decrement", "increment", "set"] = "decrement"
    amount_field: str = ""
    constant_value: float | int | None = None
    error_code: str = ""
    message: str = ""


class AddCreateActionOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["add_create_action"] = "add_create_action"
    object_type: str
    action_name: str = ""
    label_zh: str
    description: str = ""
    allowed_roles: list[str] = Field(default_factory=list)
    allow_external_origin: bool | None = None
    allowed_external_roles: list[str] = Field(default_factory=list)
    initial_status: str | None = None
    write_fields: list[str] = Field(default_factory=list)
    guards: list[TransitionGuardDecl] = Field(default_factory=list)
    linked_effects: list[LinkedEffectDecl] = Field(default_factory=list)
    replace: bool = False


class AddUpdateActionOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["add_update_action"] = "add_update_action"
    object_type: str
    action_name: str = ""
    label_zh: str
    description: str = ""
    write_fields: list[str]
    allowed_statuses: list[str] = Field(default_factory=list)
    allowed_roles: list[str] = Field(default_factory=list)
    allow_external_origin: bool | None = None
    allowed_external_roles: list[str] = Field(default_factory=list)
    guards: list[TransitionGuardDecl] = Field(default_factory=list)
    linked_effects: list[LinkedEffectDecl] = Field(default_factory=list)
    replace: bool = False


class AddTransitionActionOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["add_transition_action"] = "add_transition_action"
    object_type: str
    action_name: str = ""
    label_zh: str
    description: str = ""
    from_statuses: list[str]
    to_status: str
    allowed_roles: list[str] = Field(default_factory=list)
    allow_external_origin: bool | None = None
    allowed_external_roles: list[str] = Field(default_factory=list)
    write_fields: list[str] = Field(default_factory=list)
    guards: list[TransitionGuardDecl] = Field(default_factory=list)
    linked_effects: list[LinkedEffectDecl] = Field(default_factory=list)
    replace: bool = False


class RemoveActionOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["remove_action"] = "remove_action"
    action_name: str = ""
    name: str = ""


class RemoveObjectTypeOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["remove_object_type"] = "remove_object_type"
    name: str = ""
    object_type: str = ""
    cascade: bool = True


class RemoveRoleOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["remove_role"] = "remove_role"
    name: str = ""
    role: str = ""
    cascade: bool = True


class RemoveFieldOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["remove_field"] = "remove_field"
    object_type: str
    field_name: str = ""
    field: str = ""
    name: str = ""


class RemoveLinkOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["remove_link"] = "remove_link"
    object_type: str
    field_name: str = ""
    field: str = ""
    name: str = ""


class RemoveScopedViewOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["remove_view"] = "remove_view"
    name: str = ""
    view_name: str = ""


_THRESHOLD_CMP_OPS: dict[str, Callable[[float, float], bool]] = {
    "le": lambda a, b: a <= b,
    "lt": lambda a, b: a < b,
    "ge": lambda a, b: a >= b,
    "gt": lambda a, b: a > b,
    "eq": lambda a, b: a == b,
    "ne": lambda a, b: a != b,
}
_THRESHOLD_PY_SYMBOL: dict[str, str] = {
    "le": "<=",
    "lt": "<",
    "ge": ">=",
    "gt": ">",
    "eq": "==",
    "ne": "!=",
}

_UPPER_VIOLATION_RE = re.compile(
    r"(超过|高于|大于|超限|上限|不得超过|不可超过|不能超过|超出|满\s*\d|达到\s*\d|exceed|above|over\s+limit)",
    re.IGNORECASE,
)
_LOWER_VIOLATION_RE = re.compile(
    r"(低于|小于|不足|至少|不能少于|不得少于|不得低于|不能低于|不能小于|必须大于|必须高于|必须不少于|below|at\s+least|minimum)",
    re.IGNORECASE,
)


def _validate_threshold_guard_polarity(op: str, value: float | int, message: str) -> None:
    """Catch classic LLM polarity inversions where `op` encodes the trigger condition instead
    of the PASSING (allowed) condition (e.g. op='gt', value=300 for '超过 300 元须店长审批')."""
    msg = (message or "").strip()
    if not msg:
        return
    has_upper = bool(_UPPER_VIOLATION_RE.search(msg))
    has_lower = bool(_LOWER_VIOLATION_RE.search(msg))
    if op in ("gt", "ge") and has_upper and not has_lower:
        raise InvariantError(
            f"field_threshold polarity inverted: op={op!r} is the PASSING condition (allows values > {value}), "
            f"which contradicts rejection message {msg!r}. Use op='le' (or 'lt') to enforce an upper limit.",
            code="GUARD_THRESHOLD_INVERTED",
        )
    if op in ("lt", "le") and has_lower and not has_upper:
        raise InvariantError(
            f"field_threshold polarity inverted: op={op!r} is the PASSING condition (allows values <= {value}), "
            f"which contradicts rejection message {msg!r}. Use op='ge' (or 'gt') to enforce a lower bound.",
            code="GUARD_THRESHOLD_INVERTED",
        )
_ERROR_CODE_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")

_CUSTOM_LOGIC_MAX_BYTES = 65_536
_UNSET_SENTINEL = object()

_SAFE_OO_ROOT_NS = types.SimpleNamespace(
    Actor=Actor,
    InvariantError=InvariantError,
    ObjectNotFoundError=ObjectNotFoundError,
    ObjectProperty=ObjectProperty,
    ObjectType=ObjectType,
    ObjectTypeDef=ObjectTypeDef,
    OntologyObject=OntologyObject,
    OntologySpec=OntologySpec,
    OverlayBuilder=OverlayBuilder,
    PermissionDeniedError=PermissionDeniedError,
    ValueObject=ValueObject,
    spec=_spec_mod,
    overlay=_overlay_mod,
)

_ALLOWED_CUSTOM_MODULES: dict[str, Any] = {
    "__future__": _future_mod,
    "collections": collections,
    "datetime": datetime,
    "decimal": decimal,
    "functools": functools,
    "itertools": itertools,
    "math": math,
    "re": re,
    "typing": typing,
    "pydantic": pydantic,
    "open_ontology": _SAFE_OO_ROOT_NS,
    "open_ontology.spec": _spec_mod,
    "open_ontology.overlay": _overlay_mod,
}

# Lazy runtime imports triggered internally by CPython's ``datetime`` C API
# (e.g. ``date.today()``, ``datetime.now()``, ``datetime.strptime()``).
# Kept strictly outside ``_ALLOWED_CUSTOM_MODULES`` so user ``import time`` / ``import _strptime`` stay blocked.
_INTERNAL_STDLIB_RUNTIME_IMPORTS: dict[str, Any] = {
    "time": time,
    "_strptime": _strptime,
}

_FORBIDDEN_CUSTOM_CALLS: frozenset[str] = frozenset(
    {
        "open",
        "exec",
        "eval",
        "compile",
        "__import__",
        "input",
        "breakpoint",
        "globals",
        "locals",
        "vars",
        "delattr",
        "exit",
        "quit",
    }
)

_ALLOWED_DUNDER_ATTRS: frozenset[str] = frozenset(
    {"__name__", "__from_statuses__", "__to_status__"}
)


def _is_direct_import_instruction(caller: Any) -> bool:
    if caller is None or caller.f_lasti < 0:
        return True
    code_bytes = caller.f_code.co_code
    if caller.f_lasti >= len(code_bytes):
        return True
    return dis.opname[code_bytes[caller.f_lasti]] == "IMPORT_NAME"


def _sandbox_import(
    name: str,
    globals_dict: Mapping[str, Any] | None = None,
    locals_dict: Mapping[str, Any] | None = None,
    fromlist: Sequence[str] = (),
    level: int = 0,
) -> Any:
    del locals_dict
    if (
        level == 0
        and not fromlist
        and name in _INTERNAL_STDLIB_RUNTIME_IMPORTS
        and isinstance(globals_dict, Mapping)
        and globals_dict.get("__name__") == "custom_logic"
    ):
        frame = inspect.currentframe()
        caller = frame.f_back if frame is not None else None
        try:
            if (
                caller is not None
                and caller.f_code.co_filename == "custom_logic.py"
                and not _is_direct_import_instruction(caller)
            ):
                return _INTERNAL_STDLIB_RUNTIME_IMPORTS[name]
        finally:
            del frame, caller
    if level != 0 or name not in _ALLOWED_CUSTOM_MODULES:
        raise InvariantError(
            f"forbidden import {name!r} in custom_logic.py (only pure domain/math/datetime/pydantic/open_ontology.spec modules allowed)",
            code="CUSTOM_LOGIC_FORBIDDEN_IMPORT",
        )
    if not fromlist and "." in name:
        top_pkg = name.split(".", 1)[0]
        return _ALLOWED_CUSTOM_MODULES[top_pkg]
    return _ALLOWED_CUSTOM_MODULES[name]


_SAFE_CUSTOM_BUILTINS: dict[str, Any] = {
    "__build_class__": builtins.__build_class__,
    "__import__": _sandbox_import,
    "abs": abs,
    "all": all,
    "any": any,
    "bool": bool,
    "dict": dict,
    "divmod": divmod,
    "enumerate": enumerate,
    "Exception": Exception,
    "filter": filter,
    "float": float,
    "frozenset": frozenset,
    "getattr": getattr,
    "hasattr": hasattr,
    "int": int,
    "isinstance": isinstance,
    "issubclass": issubclass,
    "len": len,
    "list": list,
    "map": map,
    "max": max,
    "min": min,
    "next": next,
    "object": object,
    "pow": pow,
    "range": range,
    "repr": repr,
    "reversed": reversed,
    "round": round,
    "RuntimeError": RuntimeError,
    "set": set,
    "setattr": setattr,
    "slice": slice,
    "sorted": sorted,
    "str": str,
    "sum": sum,
    "tuple": tuple,
    "TypeError": TypeError,
    "ValueError": ValueError,
    "zip": zip,
}


def validate_custom_logic_ast(code: str) -> ast.Module | None:
    """Validate AST purity, import whitelist, and canonical entrypoint of ``custom_logic.py``."""
    clean = str(code or "").lstrip("\ufeff").strip()
    if not clean:
        return None
    if len(clean.encode("utf-8")) > _CUSTOM_LOGIC_MAX_BYTES:
        raise InvariantError(
            f"custom_logic.py exceeds {_CUSTOM_LOGIC_MAX_BYTES} bytes limit",
            code="CUSTOM_LOGIC_TOO_LARGE",
        )
    try:
        tree = ast.parse(clean, filename="custom_logic.py")
    except SyntaxError as exc:
        raise InvariantError(
            f"custom_logic.py syntax error at line {exc.lineno}: {exc.msg}",
            code="CUSTOM_LOGIC_SYNTAX_ERROR",
        ) from exc

    has_entrypoint = False
    for top in tree.body:
        if isinstance(top, ast.FunctionDef) and top.name == "register_custom_logic":
            pos_count = len(top.args.posonlyargs) + len(top.args.args)
            if pos_count >= 1 or top.args.vararg is not None:
                has_entrypoint = True

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name not in _ALLOWED_CUSTOM_MODULES:
                    raise InvariantError(
                        f"forbidden import {alias.name!r} at line {node.lineno}; allowed: {sorted(_ALLOWED_CUSTOM_MODULES)}",
                        code="CUSTOM_LOGIC_FORBIDDEN_IMPORT",
                    )
        elif isinstance(node, ast.ImportFrom):
            mod = str(node.module or "")
            if node.level != 0 or mod not in _ALLOWED_CUSTOM_MODULES:
                raise InvariantError(
                    f"forbidden from-import {mod!r} at line {node.lineno}; allowed: {sorted(_ALLOWED_CUSTOM_MODULES)}",
                    code="CUSTOM_LOGIC_FORBIDDEN_IMPORT",
                )
            mod_obj = _ALLOWED_CUSTOM_MODULES[mod]
            for alias in node.names:
                if alias.name == "*":
                    raise InvariantError(
                        f"wildcard import is forbidden in custom_logic.py (line {node.lineno})",
                        code="CUSTOM_LOGIC_FORBIDDEN_IMPORT",
                    )
                if alias.name.startswith("_") or (
                    mod != "__future__" and not hasattr(mod_obj, alias.name)
                ):
                    raise InvariantError(
                        f"symbol {alias.name!r} cannot be imported from {mod!r} (line {node.lineno})",
                        code="CUSTOM_LOGIC_FORBIDDEN_IMPORT",
                    )
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in _FORBIDDEN_CUSTOM_CALLS:
                raise InvariantError(
                    f"forbidden builtin call {node.func.id}() at line {node.lineno}",
                    code="CUSTOM_LOGIC_FORBIDDEN_CALL",
                )
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__") and node.attr not in _ALLOWED_DUNDER_ATTRS:
                raise InvariantError(
                    f"forbidden dunder attribute access {node.attr!r} at line {node.lineno}",
                    code="CUSTOM_LOGIC_FORBIDDEN_ATTRIBUTE",
                )
        elif isinstance(node, ast.ClassDef):
            for base in node.bases:
                bname = (
                    base.id
                    if isinstance(base, ast.Name)
                    else (base.attr if isinstance(base, ast.Attribute) else "")
                )
                if bname in ("OntologyObject", "ObjectType"):
                    raise InvariantError(
                        f"{bname} {node.name!r} must be declared via add_object_type (custom_logic.py is for BaseModel params, edit_functions, invariants, and preconditions)",
                        code="CUSTOM_LOGIC_OBJECT_TYPE_FORBIDDEN",
                    )

    if not has_entrypoint:
        raise InvariantError(
            "custom_logic.py must define top-level `def register_custom_logic(ov: OverlayBuilder) -> None:`",
            code="CUSTOM_LOGIC_ENTRYPOINT_MISSING",
        )
    return tree


_CUSTOM_FN_HINT_RE = re.compile(r"[\u4e00-\u9fff]{2,}")


def _extract_const_or_fstring_text(expr: ast.AST) -> str:
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value.strip()
    if isinstance(expr, ast.JoinedStr):
        parts: list[str] = []
        for val in expr.values:
            if isinstance(val, ast.Constant) and isinstance(val.value, str):
                parts.append(val.value)
            else:
                parts.append("…")
        return "".join(parts).strip()
    return ""


def _extract_custom_fn_hints_from_ast(tree: ast.Module | None) -> dict[str, str]:
    """Extract concise Chinese rule summaries from top-level custom_logic functions."""
    if tree is None:
        return {}
    hints: dict[str, str] = {}
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        doc = ast.get_docstring(node) or ""
        first_doc = next((ln.strip() for ln in doc.splitlines() if ln.strip()), "")
        if first_doc:
            hints[node.name] = first_doc
            continue
        found = ""
        for sub in ast.walk(node):
            if isinstance(sub, ast.Raise) and isinstance(sub.exc, ast.Call):
                for arg in sub.exc.args:
                    cand = _extract_const_or_fstring_text(arg)
                    if len(cand) >= 4 and _CUSTOM_FN_HINT_RE.search(cand):
                        found = cand.splitlines()[0].strip()
                        break
                if found:
                    break
        if not found:
            for sub in ast.walk(node):
                cand = _extract_const_or_fstring_text(sub)
                if len(cand) >= 6 and _CUSTOM_FN_HINT_RE.search(cand):
                    found = cand.splitlines()[0].strip()
                    break
        if found:
            hints[node.name] = found
    return hints


class CustomLogicOverlayProxy:
    """Controlled OverlayBuilder facade for ``custom_logic.py`` (hides ``_spec`` and supports ``replace=True``)."""

    def __init__(self, ov: OverlayBuilder, fn_hints: Mapping[str, str] | None = None) -> None:
        self._ov = ov
        self._fn_hints: dict[str, str] = dict(fn_hints or {})
        self.explicit_allow_ext_actions: set[str] = set()
        self.registered_edit_functions: list[str] = []
        self.registered_actions: list[str] = []
        self.registered_invariants: list[str] = []
        self.registered_transition_invariants: list[str] = []
        self.registered_preconditions: list[str] = []
        self.registered_functions: list[str] = []

    def get_object_type(self, obj_cls_or_name: type[ObjectType] | str) -> type[ObjectType]:
        return self._ov.get_object_type(obj_cls_or_name)

    def add_edit_function(
        self,
        name: str,
        params: type[BaseModel],
        *,
        description: str = "",
        touched_object_types: Sequence[str] = (),
        replace: bool = False,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        clean = str(name or "").strip()
        if replace:
            self._ov._spec.edit_functions.pop(clean, None)
        self.registered_edit_functions.append(clean)
        return self._ov.add_edit_function(
            clean,
            params=params,
            description=description,
            touched_object_types=touched_object_types,
        )

    def add_action(
        self,
        name: str,
        *,
        edit_function: str,
        allowed_roles: Sequence[str] = (),
        affects_source: bool = False,
        description: str = "",
        touched_object_types: Sequence[str] = (),
        revert_roles: Sequence[str] = (),
        allow_external_origin: Any = _UNSET_SENTINEL,
        allowed_external_roles: Sequence[str] = (),
        replace: bool = False,
    ) -> Any:
        clean = str(name or "").strip()
        if replace:
            self._ov._spec.actions.pop(clean, None)
        if allow_external_origin is _UNSET_SENTINEL:
            eff_ext = True
        else:
            eff_ext = bool(allow_external_origin)
            self.explicit_allow_ext_actions.add(clean)
        self.registered_actions.append(clean)
        return self._ov.add_action(
            clean,
            edit_function=edit_function,
            allowed_roles=allowed_roles,
            affects_source=affects_source,
            description=description,
            touched_object_types=touched_object_types,
            revert_roles=revert_roles,
            allow_external_origin=eff_ext,
            allowed_external_roles=allowed_external_roles,
        )

    def add_precondition(
        self,
        action_name: str,
        guard_fn: Callable[[Any, Any], None],
        code: str = "",
        description: str = "",
    ) -> "CustomLogicOverlayProxy":
        self._ov.add_precondition(action_name, guard_fn)
        self.registered_preconditions.append(str(action_name))
        summary_zh = (
            str(description or "").strip()
            or next((ln.strip() for ln in str(getattr(guard_fn, "__doc__", "") or "").splitlines() if ln.strip()), "")
            or self._fn_hints.get(str(getattr(guard_fn, "__name__", "") or ""), "")
            or "自定义业务前置校验"
        )
        act = self._ov._spec.actions.get(str(action_name))
        if act is not None:
            criteria = list(getattr(act, "submission_criteria", ()) or ())
            criteria.append(
                {
                    "kind": "custom_precondition",
                    "code": str(code or ""),
                    "message": summary_zh,
                    "summary_zh": summary_zh,
                }
            )
            self._ov._spec.actions[str(action_name)] = act.model_copy(
                update={"submission_criteria": tuple(criteria)}
            )
        return self

    def invariant(
        self,
        name: str,
        *,
        code: str,
        description: str = "",
        replace: bool = False,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        clean = str(name or "").strip()
        if replace:
            self._ov._spec.invariants.pop(clean, None)
        self.registered_invariants.append(clean)
        return self._ov.invariant(clean, code=code, description=description)

    def transition_invariant(
        self,
        name: str,
        *,
        code: str,
        description: str = "",
        replace: bool = False,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        clean = str(name or "").strip()
        if replace:
            self._ov._spec.transition_invariants.pop(clean, None)
        self.registered_transition_invariants.append(clean)
        return self._ov.transition_invariant(clean, code=code, description=description)

    def add_function(
        self,
        name: str,
        params: type[BaseModel],
        *,
        description: str = "",
        replace: bool = False,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        clean = str(name or "").strip()
        if replace:
            self._ov._spec.functions.pop(clean, None)
        self.registered_functions.append(clean)
        return self._ov.add_function(clean, params=params, description=description)

    def restrict_roles(self, action_name: str, allowed_roles: Sequence[str]) -> "CustomLogicOverlayProxy":
        self._ov.restrict_roles(action_name, allowed_roles)
        return self

    def update_display(self, patch: Mapping[str, Mapping[str, str]]) -> "CustomLogicOverlayProxy":
        self._ov.update_display(patch)
        return self

    def narrow_fsm(
        self,
        obj_cls_or_name: type[ObjectType] | str,
        *,
        initial_statuses: Sequence[str] | None = None,
        transitions: Mapping[str, Sequence[str]] | None = None,
    ) -> type[ObjectType]:
        return self._ov.narrow_fsm(
            obj_cls_or_name,
            initial_statuses=initial_statuses,
            transitions=transitions,
        )

    def set_relation_cardinality(
        self,
        obj_cls_or_name: type[ObjectType] | str,
        field: str,
        cardinality: Literal["many_to_one", "one_to_one", "many_to_many", "one_to_many"] | None = None,
        *,
        min_cardinality: int | None = None,
        max_cardinality: int | None = None,
    ) -> "CustomLogicOverlayProxy":
        self._ov.set_relation_cardinality(
            obj_cls_or_name,
            field,
            cardinality,
            min_cardinality=min_cardinality,
            max_cardinality=max_cardinality,
        )
        return self


def _execute_custom_logic_overlay(ov: OverlayBuilder, code: str) -> CustomLogicOverlayProxy:
    tree = validate_custom_logic_ast(code)
    proxy = CustomLogicOverlayProxy(ov, fn_hints=_extract_custom_fn_hints_from_ast(tree))
    if tree is None:
        return proxy
    clean = str(code or "").lstrip("\ufeff").strip()
    compiled = compile(tree, "custom_logic.py", "exec")
    ns: dict[str, Any] = {
        "__builtins__": dict(_SAFE_CUSTOM_BUILTINS),
        "__name__": "custom_logic",
        "Any": Any,
        "Literal": Literal,
        "Mapping": Mapping,
        "Optional": typing.Optional,
        "Sequence": Sequence,
        "BaseModel": BaseModel,
        "ConfigDict": ConfigDict,
        "Field": Field,
        "Decimal": decimal.Decimal,
        "date": datetime.date,
        "datetime": datetime.datetime,
        "timedelta": datetime.timedelta,
        "timezone": datetime.timezone,
        "Actor": Actor,
        "InvariantError": InvariantError,
        "ObjectNotFoundError": ObjectNotFoundError,
        "ObjectType": ObjectType,
        "ObjectTypeDef": ObjectTypeDef,
        "OntologyObject": OntologyObject,
        "PermissionDeniedError": PermissionDeniedError,
        "OverlayBuilder": OverlayBuilder,
    }
    exec(compiled, ns, ns)
    reg_fn = ns.get("register_custom_logic")
    if not callable(reg_fn):
        raise InvariantError(
            "register_custom_logic(ov) in custom_logic.py is not callable",
            code="CUSTOM_LOGIC_ENTRYPOINT_MISSING",
        )
    try:
        reg_fn(proxy)
    except InvariantError:
        raise
    except Exception as exc:
        raise InvariantError(
            f"custom_logic.py register_custom_logic(ov) failed: {exc}",
            code="CUSTOM_LOGIC_EXECUTION_ERROR",
        ) from exc
    _ = clean
    return proxy


def _extract_ref_ids(raw_ref: Any) -> list[str]:
    if isinstance(raw_ref, (list, tuple)):
        return [str(x).strip() for x in raw_ref if str(x).strip()]
    sref = str(raw_ref or "").strip()
    return [sref] if sref else []


def _apply_linked_effects_in_batch(
    ctx: Any,
    primary_obj: Any,
    params: Any,
    compiled_linked_effects: tuple[dict[str, Any], ...],
) -> None:
    if not compiled_linked_effects:
        return
    for le in compiled_linked_effects:
        lf = le["link_field"]
        tot = le["target_object_type"]
        tgt_zh = str(le.get("target_object_label") or tot)
        raw_ref = getattr(params, lf) if hasattr(params, lf) else getattr(primary_obj, lf, None)
        ref_ids = _extract_ref_ids(raw_ref)
        if not ref_ids:
            raise InvariantError(
                le.get("message") or f"执行联动前需指定关联的「{tgt_zh}」",
                code=le.get("error_code") or "INVALID_PARAMETER",
            )
        tgt_def = ctx.spec.get_object_type_def(tot)
        tgt_cls = tgt_def.model_cls
        lkind = le["kind"]
        if lkind == "transition_linked":
            tgt_sf = le["target_status_field"]
            to_st = le["to_status"]
            afrom = le.get("allowed_from_statuses") or ()
            tgt_trans = tgt_def.transitions
            for tid in ref_ids:
                tgt_obj = ctx.require(tgt_cls, tid)
                cur_tgt_st = str(getattr(tgt_obj, tgt_sf, "") or "")
                if afrom:
                    if cur_tgt_st not in afrom:
                        raise InvariantError(
                            le.get("message")
                            or f"关联「{tgt_zh}」（{tid}）当前处于「{cur_tgt_st}」状态，不满足联动前置状态（需处于：{'/'.join(afrom)}）",
                            code=le.get("error_code") or "INVALID_STATUS_TRANSITION",
                        )
                else:
                    allowed_next = tgt_trans.get(cur_tgt_st, ())
                    if cur_tgt_st != to_st and to_st not in allowed_next:
                        raise InvariantError(
                            le.get("message")
                            or f"关联「{tgt_zh}」（{tid}）当前处于「{cur_tgt_st}」状态，无法联动切换至「{to_st}」",
                            code=le.get("error_code") or "INVALID_STATUS_TRANSITION",
                        )
                if cur_tgt_st != to_st:
                    ctx.modify(tgt_obj, **{tgt_sf: to_st})
        elif lkind == "adjust_linked_number":
            tf = le["target_field"]
            tf_zh = str(le.get("target_field_label") or tf)
            af = le.get("amount_field") or ""
            if af:
                raw_amt = getattr(params, af) if hasattr(params, af) else getattr(primary_obj, af, 0)
                delta = float(raw_amt)
            else:
                delta = float(le["constant_value"])
            mode = le.get("mode") or "decrement"
            is_int = bool(le.get("target_is_int", False))
            non_neg_fields = frozenset(tgt_def.non_negative_fields)
            is_non_neg = bool(le.get("target_non_negative", False)) or (tf in non_neg_fields)
            for tid in ref_ids:
                tgt_obj = ctx.require(tgt_cls, tid)
                cur_num = float(getattr(tgt_obj, tf, 0) or 0)
                if mode == "decrement":
                    raw_new = cur_num - delta
                elif mode == "increment":
                    raw_new = cur_num + delta
                else:
                    raw_new = delta
                new_val: int | float = int(round(raw_new)) if is_int else float(raw_new)
                if is_non_neg and new_val < 0:
                    raise InvariantError(
                        le.get("message")
                        or f"关联「{tgt_zh}」（{tid}）的「{tf_zh}」不足以扣减（扣减后为 {new_val}，不允许为负数）",
                        code=le.get("error_code") or "NON_NEGATIVE_VIOLATION",
                    )
                ctx.modify(tgt_obj, **{tf: new_val})


def _compile_linked_effects(
    ov: OverlayBuilder,
    cur_cls: type[ObjectType],
    ot_name: str,
    raw_effects: Sequence[LinkedEffectDecl],
) -> list[dict[str, Any]]:
    compiled: list[dict[str, Any]] = []
    disp_now = ov._spec.display
    obj_lbls = disp_now.get("objects") or {}
    fld_lbls = disp_now.get("fields") or {}
    fld_ovs = disp_now.get("field_overrides") or {}
    for le in raw_effects:
        raw_code = le.error_code.strip().upper()
        if raw_code and not _ERROR_CODE_RE.match(raw_code):
            raise InvariantError(
                f"invalid linked_effect error_code {le.error_code!r}",
                code="INVALID_PARAMETER",
            )
        lf = le.link_field.strip()
        if not lf or lf not in cur_cls.model_fields:
            raise InvariantError(
                f"unknown link_field {le.link_field!r} on {ot_name}",
                code="UNKNOWN_FIELD",
            )
        op_meta = extract_object_property_meta(cur_cls.model_fields[lf])
        if op_meta is None:
            raise InvariantError(
                f"{ot_name}.{lf} is not an ObjectProperty link",
                code="INVALID_PARAMETER",
            )
        target_ot, _ = op_meta
        tgt_def = ov._spec.get_object_type_def(target_ot)
        tgt_cls = tgt_def.model_cls
        tgt_zh = str(obj_lbls.get(target_ot) or target_ot)
        if le.kind == "transition_linked":
            to_st = le.to_status.strip()
            if not to_st:
                raise InvariantError(
                    "transition_linked requires non-empty to_status",
                    code="INVALID_PARAMETER",
                )
            tgt_trans = dict(tgt_def.transitions)
            if not tgt_trans or to_st not in tgt_trans:
                raise InvariantError(
                    f"status {to_st!r} is not declared on {target_ot}",
                    code="INVALID_FSM_TRANSITION",
                )
            clean_afrom = list(
                dict.fromkeys(str(s).strip() for s in le.allowed_from_statuses if str(s).strip())
            )
            if clean_afrom and any(s not in tgt_trans for s in clean_afrom):
                raise InvariantError(
                    f"allowed_from_statuses {clean_afrom!r} not declared on {target_ot}",
                    code="INVALID_FSM_TRANSITION",
                )
            tgt_sf = str(tgt_def.status_field or "status")
            compiled.append(
                {
                    "kind": "transition_linked",
                    "link_field": lf,
                    "target_object_type": target_ot,
                    "target_object_label": tgt_zh,
                    "target_status_field": tgt_sf,
                    "to_status": to_st,
                    "allowed_from_statuses": clean_afrom,
                    "error_code": raw_code or "INVALID_STATUS_TRANSITION",
                    "message": le.message.strip(),
                }
            )
        elif le.kind == "adjust_linked_number":
            tf = le.target_field.strip()
            if not tf or tf not in tgt_cls.model_fields:
                raise InvariantError(
                    f"unknown target_field {le.target_field!r} on {target_ot}",
                    code="UNKNOWN_FIELD",
                )
            tf_ann = tgt_cls.model_fields[tf].annotation
            if tf_ann not in (int, float):
                raise InvariantError(
                    f"{target_ot}.{tf} must be numeric (int or float)",
                    code="INVALID_PARAMETER",
                )
            target_is_int = tf_ann is int
            target_non_neg = tf in frozenset(tgt_def.non_negative_fields)
            tf_zh = str(fld_ovs.get(f"{target_ot}.{tf}") or fld_lbls.get(f"{target_ot}.{tf}") or fld_lbls.get(tf) or tf)
            af = le.amount_field.strip()
            const_val: int | float | None = None
            if af:
                if af not in cur_cls.model_fields:
                    raise InvariantError(
                        f"unknown amount_field {le.amount_field!r} on {ot_name}",
                        code="UNKNOWN_FIELD",
                    )
                if cur_cls.model_fields[af].annotation not in (int, float):
                    raise InvariantError(
                        f"{ot_name}.{af} must be numeric for amount_field",
                        code="INVALID_PARAMETER",
                    )
            else:
                if le.constant_value is None or isinstance(le.constant_value, bool):
                    raise InvariantError(
                        "adjust_linked_number requires amount_field or numeric constant_value",
                        code="INVALID_PARAMETER",
                    )
                const_val = (
                    int(le.constant_value)
                    if target_is_int and float(le.constant_value).is_integer()
                    else float(le.constant_value)
                )
            compiled.append(
                {
                    "kind": "adjust_linked_number",
                    "link_field": lf,
                    "target_object_type": target_ot,
                    "target_object_label": tgt_zh,
                    "target_field": tf,
                    "target_field_label": tf_zh,
                    "target_is_int": target_is_int,
                    "target_non_negative": target_non_neg,
                    "mode": le.mode,
                    "amount_field": af,
                    "constant_value": const_val,
                    "error_code": raw_code or "NON_NEGATIVE_VIOLATION",
                    "message": le.message.strip(),
                }
            )
    return compiled


def _emit_linked_effects_py_lines(
    lines: list[str],
    obj_var: str,
    linked_effects: Sequence[Mapping[str, Any]],
) -> None:
    for le_i, le in enumerate(linked_effects, start=1):
        lf = le["link_field"]
        tot = le["target_object_type"]
        tgt_zh = str(le.get("target_object_label") or tot)
        err_c = le.get("error_code") or "INVALID_PARAMETER"
        msg_c = le.get("message") or ""
        rvar = f"_le_raw_{le_i}"
        ids_var = f"_le_ids_{le_i}"
        tcls_var = f"_le_cls_{le_i}"
        lines.append(
            f"        {rvar} = getattr(params, {lf!r}) if hasattr(params, {lf!r}) else getattr({obj_var}, {lf!r}, None)"
        )
        lines.append(
            f"        {ids_var} = [str(x).strip() for x in {rvar} if str(x).strip()] if isinstance({rvar}, (list, tuple)) else ([str({rvar}).strip()] if str({rvar} or '').strip() else [])"
        )
        lines.append(f"        if not {ids_var}:")
        lines.append(
            f"            raise InvariantError({(msg_c or f'执行联动前需指定关联的「{tgt_zh}」')!r}, code={err_c!r})"
        )
        lines.append(f"        {tcls_var} = ctx.spec.get_object_type({tot!r})")
        if le["kind"] == "transition_linked":
            tsf = le["target_status_field"]
            to_st = le["to_status"]
            afrom = tuple(le.get("allowed_from_statuses") or ())
            st_err = le.get("error_code") or "INVALID_STATUS_TRANSITION"
            lines.append(f"        for _tid in {ids_var}:")
            lines.append(f"            _tobj = ctx.require({tcls_var}, _tid)")
            lines.append(f"            _tcur = str(getattr(_tobj, {tsf!r}, '') or '')")
            if afrom:
                afrom_txt = "/".join(afrom)
                err_msg_afrom = msg_c or f"关联「{tgt_zh}」状态不满足联动要求（需处于：{afrom_txt}）"
                lines.append(f"            if _tcur not in {afrom!r}:")
                lines.append(
                    f"                raise InvariantError({err_msg_afrom!r}, code={st_err!r})"
                )
            else:
                lines.append(
                    f"            _ttrans = getattr({tcls_var}, '__transitions__', None) or {{}}"
                )
                lines.append(
                    f"            if _tcur != {to_st!r} and {to_st!r} not in _ttrans.get(_tcur, ()):"
                )
                lines.append(
                    f"                raise InvariantError({(msg_c or f'关联「{tgt_zh}」当前状态无法联动切换至「{to_st}」')!r}, code={st_err!r})"
                )
            lines.append(f"            if _tcur != {to_st!r}:")
            lines.append(f"                ctx.modify(_tobj, **{{{tsf!r}: {to_st!r}}})")
        elif le["kind"] == "adjust_linked_number":
            tf = le["target_field"]
            tf_zh = str(le.get("target_field_label") or tf)
            af = le.get("amount_field") or ""
            mode = le.get("mode") or "decrement"
            is_int = bool(le.get("target_is_int", False))
            is_nn = bool(le.get("target_non_negative", False))
            nn_err = le.get("error_code") or "NON_NEGATIVE_VIOLATION"
            if af:
                lines.append(
                    f"        _delta_{le_i} = float(getattr(params, {af!r}) if hasattr(params, {af!r}) else getattr({obj_var}, {af!r}, 0))"
                )
            else:
                lines.append(f"        _delta_{le_i} = {float(le['constant_value'])!r}")
            lines.append(f"        for _tid in {ids_var}:")
            lines.append(f"            _tobj = ctx.require({tcls_var}, _tid)")
            lines.append(f"            _cnum = float(getattr(_tobj, {tf!r}, 0) or 0)")
            if mode == "decrement":
                lines.append(f"            _rnew = _cnum - _delta_{le_i}")
            elif mode == "increment":
                lines.append(f"            _rnew = _cnum + _delta_{le_i}")
            else:
                lines.append(f"            _rnew = _delta_{le_i}")
            if is_int:
                lines.append("            _nval: int | float = int(round(_rnew))")
            else:
                lines.append("            _nval = float(_rnew)")
            lines.append(
                f"            _nn_set = frozenset(getattr({tcls_var}, '__non_negative_fields__', ()) or ())"
            )
            lines.append(
                f"            if ({is_nn!r} or {tf!r} in _nn_set) and _nval < 0:"
            )
            lines.append(
                f"                raise InvariantError({(msg_c or f'关联「{tgt_zh}」的「{tf_zh}」不足以扣减，不允许为负数')!r}, code={nn_err!r})"
            )
            lines.append(f"            ctx.modify(_tobj, **{{{tf!r}: _nval}})")


def _derive_genesis_prefix(ot_name: str) -> str:
    caps = "".join(ch for ch in str(ot_name or "") if "A" <= ch <= "Z")
    if len(caps) >= 2:
        return caps[:4]
    cleaned = "".join(ch for ch in str(ot_name or "") if ch.isalnum()).upper()
    if len(cleaned) >= 2:
        return cleaned[:3]
    return cleaned or "OBJ"


def _mint_genesis_id(ctx: Any, cls: Any, ot_name: str, prefix: str) -> str:
    loaded_rows = ctx.loader.load_all(ot_name)
    existing_ids = {str(r.object_id) for r in loaded_rows}
    prefix_counts: dict[str, int] = {}
    prefix_max_num: dict[str, int] = {}
    prefix_width: dict[str, int] = {}
    parsed_total = 0
    for eid in existing_ids:
        m = re.match(r"^([A-Za-z][A-Za-z0-9_-]{0,11})-(\d+)$", eid)
        if not m:
            continue
        parsed_total += 1
        pfx = m.group(1)
        tail_str = m.group(2)
        prefix_counts[pfx] = prefix_counts.get(pfx, 0) + 1
        prefix_max_num[pfx] = max(prefix_max_num.get(pfx, 0), int(tail_str))
        prefix_width[pfx] = max(prefix_width.get(pfx, 4), len(tail_str))

    eff_prefix = prefix
    eff_width = 4
    if parsed_total > 0 and prefix_counts:
        top_pfx, top_cnt = max(prefix_counts.items(), key=lambda kv: (kv[1], prefix_max_num.get(kv[0], 0)))
        if top_cnt >= 0.6 * parsed_total:
            eff_prefix = top_pfx
            eff_width = max(4, prefix_width.get(top_pfx, 4))

    max_num = max(len(loaded_rows) if eff_prefix == prefix else 0, prefix_max_num.get(eff_prefix, 0))
    seq = max_num + 1
    while True:
        cand = f"{eff_prefix}-{seq:0{eff_width}d}"
        if (
            cand not in existing_ids
            and ctx.get(cls, cand) is None
            and ctx.loader.load_object(ot_name, cand) is None
        ):
            return cand
        seq += 1


def _resolve_runtime_labels(
    spec: Any,
    ot_name: str,
    action_label_zh: str = "",
) -> tuple[str, str, Mapping[str, str], Mapping[str, str]]:
    disp = getattr(spec, "display", None) or {}
    obj_lbls = disp.get("objects") or {}
    fld_lbls = disp.get("fields") or {}
    fld_ovs = disp.get("field_overrides") or {}
    ot_zh = str(obj_lbls.get(ot_name) or ot_name)
    act_zh = action_label_zh or ot_zh
    return ot_zh, act_zh, fld_lbls, fld_ovs


def _resolve_field_zh(
    ot_name: str,
    fname: str,
    fld_lbls: Mapping[str, str],
    fld_ovs: Mapping[str, str],
) -> str:
    return str(
        fld_ovs.get(f"{ot_name}.{fname}")
        or fld_lbls.get(f"{ot_name}.{fname}")
        or fld_lbls.get(fname)
        or fname
    )


def _compile_action_guards(
    ov: OverlayBuilder,
    cur_cls: type[OntologyObject],
    ot_name: str,
    raw_guards: Sequence[TransitionGuardDecl],
    spec_now: OntologySpec,
    obj_labels: Mapping[str, str],
    fld_lbls_now: Mapping[str, str],
    fld_ovs_now: Mapping[str, str],
) -> list[dict[str, Any]]:
    """Validate and compile declarative guards shared by create, update, and transition actions."""
    ot_zh = str(obj_labels.get(ot_name) or ot_name)
    compiled_guards: list[dict[str, Any]] = []
    for gd in raw_guards:
        raw_code = gd.error_code.strip().upper()
        if raw_code and not _ERROR_CODE_RE.match(raw_code):
            raise InvariantError(f"invalid guard error_code {gd.error_code!r}", code="INVALID_PARAMETER")
        if gd.kind == "field_non_empty":
            gf = gd.field.strip()
            if not gf or gf not in cur_cls.model_fields:
                raise InvariantError(f"unknown guard field {gd.field!r}", code="UNKNOWN_FIELD")
            gf_zh = _resolve_field_zh(ot_name, gf, fld_lbls_now, fld_ovs_now)
            compiled_guards.append(
                {
                    "kind": "field_non_empty",
                    "field": gf,
                    "error_code": raw_code or "REQUIRED_FIELD_EMPTY",
                    "message": gd.message.strip() or f"「{ot_zh}」的「{gf_zh}」不能为空",
                }
            )
        elif gd.kind == "linked_status":
            lf = gd.link_field.strip()
            if not lf or lf not in cur_cls.model_fields:
                raise InvariantError(f"unknown link_field {gd.link_field!r}", code="UNKNOWN_FIELD")
            op_meta = extract_object_property_meta(cur_cls.model_fields[lf])
            if op_meta is None:
                raise InvariantError(f"{lf!r} is not an ObjectProperty link", code="INVALID_PARAMETER")
            op_target, _ = op_meta
            tgt_def = ov._spec.get_object_type_def(op_target)
            tgt_zh = str(obj_labels.get(op_target) or op_target)
            tgt_trans = dict(tgt_def.transitions)
            req_st = list(dict.fromkeys(str(s).strip() for s in gd.required_statuses if str(s).strip()))
            if not req_st:
                raise InvariantError(
                    "linked_status guard requires non-empty required_statuses",
                    code="INVALID_PARAMETER",
                )
            if tgt_trans and any(s not in tgt_trans for s in req_st):
                raise InvariantError(
                    f"required_statuses {req_st!r} not declared on {op_target}",
                    code="INVALID_FSM_TRANSITION",
                )
            compiled_guards.append(
                {
                    "kind": "linked_status",
                    "link_field": lf,
                    "target_object_type": op_target,
                    "target_status_field": str(tgt_def.status_field or "status"),
                    "required_statuses": req_st,
                    "error_code": raw_code or "PRECONDITION_LINKED_STATUS_UNMET",
                    "message": gd.message.strip()
                    or f"关联「{tgt_zh}」当前状态不满足要求（需处于：{'/'.join(req_st)}）",
                }
            )
        elif gd.kind == "field_threshold":
            gf = gd.field.strip()
            if not gf or gf not in cur_cls.model_fields:
                raise InvariantError(f"unknown threshold field {gd.field!r}", code="UNKNOWN_FIELD")
            fann = cur_cls.model_fields[gf].annotation
            origin = typing.get_origin(fann)
            if origin in (typing.Union, types.UnionType):
                non_none = [a for a in typing.get_args(fann) if a is not type(None)]
                if len(non_none) == 1:
                    fann = non_none[0]
            if fann not in (int, float, Decimal):
                raise InvariantError(f"threshold field {gf!r} must be numeric", code="INVALID_PARAMETER")
            byp = list(dict.fromkeys(str(r).strip() for r in gd.bypass_roles if str(r).strip()))
            if byp and spec_now.roles:
                unk_b = sorted(set(byp) - set(spec_now.roles))
                if unk_b:
                    raise InvariantError(f"unknown bypass_roles {unk_b}", code="UNKNOWN_ROLE")
            gf_zh = _resolve_field_zh(ot_name, gf, fld_lbls_now, fld_ovs_now)
            _validate_threshold_guard_polarity(gd.op, gd.value, gd.message)
            sym = _THRESHOLD_PY_SYMBOL[gd.op]
            compiled_guards.append(
                {
                    "kind": "field_threshold",
                    "field": gf,
                    "op": gd.op,
                    "value": gd.value,
                    "bypass_roles": byp,
                    "error_code": raw_code or "APPROVAL_REQUIRED_THRESHOLD",
                    "message": gd.message.strip()
                    or f"「{ot_zh}」的「{gf_zh}」超出当前岗位放行权限（需满足 {sym} {gd.value}）",
                }
            )
    return compiled_guards


def _evaluate_compiled_guards(
    ctx: Any,
    obj: Any,
    updates: Mapping[str, Any],
    compiled_guards: tuple[dict[str, Any], ...],
) -> None:
    """Evaluate compiled declarative guards against a candidate object and staged updates."""
    for g in compiled_guards:
        gkind = g["kind"]
        if gkind == "field_non_empty":
            fname = g["field"]
            val = updates[fname] if fname in updates else getattr(obj, fname, None)
            ok = val is not None and (str(val).strip() != "" if isinstance(val, str) else bool(val))
            if not ok:
                raise InvariantError(g["message"], code=g["error_code"])
        elif gkind == "linked_status":
            lfield = g["link_field"]
            raw_ref = updates[lfield] if lfield in updates else getattr(obj, lfield, None)
            ref_ids = _extract_ref_ids(raw_ref)
            if not ref_ids:
                raise InvariantError(g["message"], code=g["error_code"])
            tgt_cls = ctx.spec.get_object_type(g["target_object_type"])
            tgt_sf = g["target_status_field"]
            req_set = frozenset(g["required_statuses"])
            for tid in ref_ids:
                tgt_obj = ctx.get(tgt_cls, tid)
                if tgt_obj is None or str(getattr(tgt_obj, tgt_sf, "") or "") not in req_set:
                    raise InvariantError(g["message"], code=g["error_code"])
        elif gkind == "field_threshold":
            if ctx.actor.role not in g["bypass_roles"]:
                fname = g["field"]
                raw_num = updates[fname] if fname in updates else getattr(obj, fname, 0)
                if raw_num is None:
                    raise InvariantError(g["message"], code=g["error_code"])
                cmp_fn = _THRESHOLD_CMP_OPS[g["op"]]
                if not cmp_fn(float(raw_num), float(g["value"])):
                    raise InvariantError(g["message"], code=g["error_code"])


def _emit_compiled_guards_py_lines(
    lines: list[str],
    guards: Sequence[Mapping[str, Any]],
    *,
    obj_var: str = "obj",
    updates_var: str | None = "updates",
) -> None:
    """Emit deterministic Python source lines evaluating declarative guards for exported overlays."""
    for gd in guards:
        gk = gd["kind"]
        if gk == "field_non_empty":
            gf = gd["field"]
            val_expr = (
                f"{updates_var}[{gf!r}] if {gf!r} in {updates_var} else getattr({obj_var}, {gf!r}, None)"
                if updates_var
                else f"getattr({obj_var}, {gf!r}, None)"
            )
            lines.append(f"        gv = {val_expr}")
            lines.append("        if not (gv is not None and (str(gv).strip() != '' if isinstance(gv, str) else bool(gv))):")
            lines.append(f"            raise InvariantError({gd['message']!r}, code={gd['error_code']!r})")
        elif gk == "linked_status":
            lf = gd["link_field"]
            tot = gd["target_object_type"]
            tsf = gd["target_status_field"]
            rst = tuple(gd["required_statuses"])
            ref_expr = (
                f"{updates_var}[{lf!r}] if {lf!r} in {updates_var} else getattr({obj_var}, {lf!r}, None)"
                if updates_var
                else f"getattr({obj_var}, {lf!r}, None)"
            )
            lines.append(f"        raw_ref = {ref_expr}")
            lines.append("        ref_ids = [str(x).strip() for x in raw_ref if str(x).strip()] if isinstance(raw_ref, (list, tuple)) else ([str(raw_ref).strip()] if str(raw_ref or '').strip() else [])")
            lines.append("        if not ref_ids:")
            lines.append(f"            raise InvariantError({gd['message']!r}, code={gd['error_code']!r})")
            lines.append(f"        tgt_cls = ctx.spec.get_object_type({tot!r})")
            lines.append("        for tid in ref_ids:")
            lines.append("            tgt_obj = ctx.get(tgt_cls, tid)")
            lines.append(f"            if tgt_obj is None or str(getattr(tgt_obj, {tsf!r}, '') or '') not in {rst!r}:")
            lines.append(f"                raise InvariantError({gd['message']!r}, code={gd['error_code']!r})")
        elif gk == "field_threshold":
            gf = gd["field"]
            sym = _THRESHOLD_PY_SYMBOL[gd["op"]]
            byp = tuple(gd["bypass_roles"])
            num_expr = (
                f"{updates_var}[{gf!r}] if {gf!r} in {updates_var} else getattr({obj_var}, {gf!r}, 0)"
                if updates_var
                else f"getattr({obj_var}, {gf!r}, 0)"
            )
            lines.append(f"        if ctx.actor.role not in {byp!r}:")
            lines.append(f"            _raw_num = {num_expr}")
            lines.append(f"            if _raw_num is None or not (float(_raw_num) {sym} {float(gd['value'])!r}):")
            lines.append(f"                raise InvariantError({gd['message']!r}, code={gd['error_code']!r})")


def _make_object_creator(
    ot_name: str,
    pk_name: str,
    param_field_names: tuple[str, ...],
    multi_link_fields: frozenset[str],
    non_neg_fields: frozenset[str],
    status_field: str | None,
    initial_status: str | None,
    compiled_guards: tuple[dict[str, Any], ...] = (),
    compiled_linked_effects: tuple[dict[str, Any], ...] = (),
    action_label_zh: str = "",
) -> Callable[[Any, Any], None]:
    id_prefix = _derive_genesis_prefix(ot_name)

    def _creator(ctx: Any, params: Any) -> None:
        cls = ctx.spec.get_object_type(ot_name)
        ot_zh, _, fld_lbls, fld_ovs = _resolve_runtime_labels(ctx.spec, ot_name, action_label_zh)
        raw_pk = str(getattr(params, pk_name, "") or "").strip()
        if raw_pk:
            pk_val = raw_pk
            if ctx.get(cls, pk_val) is not None or ctx.loader.load_object(ot_name, pk_val) is not None:
                raise InvariantError(
                    f"「{ot_zh}」中已存在编号「{pk_val}」，请勿重复创建",
                    code="DUPLICATE_OBJECT_ID",
                )
        else:
            pk_val = _mint_genesis_id(ctx, cls, ot_name, id_prefix)
        row_kwargs: dict[str, Any] = {pk_name: pk_val}
        for fn in param_field_names:
            val = getattr(params, fn)
            if fn in multi_link_fields and isinstance(val, list):
                val = tuple(str(x) for x in val if str(x))
            if (
                fn in non_neg_fields
                and isinstance(val, (int, float))
                and not isinstance(val, bool)
                and val < 0
            ):
                fn_zh = _resolve_field_zh(ot_name, fn, fld_lbls, fld_ovs)
                raise InvariantError(
                    f"「{ot_zh}」的「{fn_zh}」数值不能为负数（当前输入：{val}）",
                    code="NON_NEGATIVE_VIOLATION",
                )
            row_kwargs[fn] = val
        if status_field and initial_status is not None:
            row_kwargs[status_field] = initial_status
        candidate_obj = cls(**row_kwargs)
        if compiled_guards:
            _evaluate_compiled_guards(ctx, candidate_obj, {}, compiled_guards)
        created_obj = ctx.create(candidate_obj)
        _apply_linked_effects_in_batch(ctx, created_obj, params, compiled_linked_effects)

    return _creator


def _make_transition_handler(
    ot_name: str,
    pk_name: str,
    status_field: str,
    from_statuses: tuple[str, ...],
    to_status: str,
    write_fields: tuple[str, ...],
    multi_link_fields: frozenset[str],
    non_neg_fields: frozenset[str],
    compiled_guards: tuple[dict[str, Any], ...],
    compiled_linked_effects: tuple[dict[str, Any], ...] = (),
    action_label_zh: str = "",
) -> Callable[[Any, Any], None]:
    allowed_from = frozenset(from_statuses)

    def _transition(ctx: Any, params: Any) -> None:
        cls = ctx.spec.get_object_type(ot_name)
        ot_zh, act_zh, fld_lbls, fld_ovs = _resolve_runtime_labels(ctx.spec, ot_name, action_label_zh)
        obj = ctx.require(cls, getattr(params, pk_name))
        cur_st = str(getattr(obj, status_field, "") or "")
        if cur_st not in allowed_from:
            raise InvariantError(
                f"「{ot_zh}」当前处于「{cur_st}」状态，无法执行「{act_zh}」（仅允许在 {'/'.join(from_statuses)} 状态下执行）",
                code="INVALID_STATUS_TRANSITION",
            )
        updates: dict[str, Any] = {status_field: to_status}
        for wf in write_fields:
            wval = getattr(params, wf)
            if wf in multi_link_fields and isinstance(wval, list):
                wval = tuple(str(x) for x in wval if str(x))
            if (
                wf in non_neg_fields
                and isinstance(wval, (int, float))
                and not isinstance(wval, bool)
                and wval < 0
            ):
                wf_zh = _resolve_field_zh(ot_name, wf, fld_lbls, fld_ovs)
                raise InvariantError(
                    f"「{ot_zh}」的「{wf_zh}」数值不能为负数（当前输入：{wval}）",
                    code="NON_NEGATIVE_VIOLATION",
                )
            updates[wf] = wval

        _evaluate_compiled_guards(ctx, obj, updates, compiled_guards)

        updated_obj = ctx.modify(obj, **updates)
        _apply_linked_effects_in_batch(ctx, updated_obj, params, compiled_linked_effects)

    _transition.__from_statuses__ = tuple(from_statuses)  # type: ignore[attr-defined]
    _transition.__to_status__ = str(to_status)  # type: ignore[attr-defined]
    return _transition


def _make_update_handler(
    ot_name: str,
    pk_name: str,
    status_field: str | None,
    allowed_statuses: tuple[str, ...],
    write_fields: tuple[str, ...],
    multi_link_fields: frozenset[str],
    non_neg_fields: frozenset[str],
    compiled_guards: tuple[dict[str, Any], ...],
    compiled_linked_effects: tuple[dict[str, Any], ...] = (),
    action_label_zh: str = "",
) -> Callable[[Any, Any], None]:
    allowed_set = frozenset(allowed_statuses)

    def _updater(ctx: Any, params: Any) -> None:
        cls = ctx.spec.get_object_type(ot_name)
        ot_zh, act_zh, fld_lbls, fld_ovs = _resolve_runtime_labels(ctx.spec, ot_name, action_label_zh)
        obj = ctx.require(cls, getattr(params, pk_name))
        if allowed_set and status_field:
            cur_st = str(getattr(obj, status_field, "") or "")
            if cur_st not in allowed_set:
                raise InvariantError(
                    f"「{ot_zh}」当前处于「{cur_st}」状态，无法执行「{act_zh}」（仅限状态：{'/'.join(allowed_statuses)}）",
                    code="INVALID_STATUS_TRANSITION",
                )
        updates: dict[str, Any] = {}
        for wf in write_fields:
            wval = getattr(params, wf)
            if wf in multi_link_fields and isinstance(wval, list):
                wval = tuple(str(x) for x in wval if str(x))
            if (
                wf in non_neg_fields
                and isinstance(wval, (int, float))
                and not isinstance(wval, bool)
                and wval < 0
            ):
                wf_zh = _resolve_field_zh(ot_name, wf, fld_lbls, fld_ovs)
                raise InvariantError(
                    f"「{ot_zh}」的「{wf_zh}」数值不能为负数（当前输入：{wval}）",
                    code="NON_NEGATIVE_VIOLATION",
                )
            updates[wf] = wval

        _evaluate_compiled_guards(ctx, obj, updates, compiled_guards)

        updated_obj = ctx.modify(obj, **updates)
        _apply_linked_effects_in_batch(ctx, updated_obj, params, compiled_linked_effects)

    return _updater


class BuilderWorkspace:
    """Thread-safe declarative live extension or greenfield workspace layered over a base spec."""

    def __init__(
        self,
        base_spec: OntologySpec,
        *,
        runtime: Any | None = None,
        on_spec_activated: Callable[[OntologySpec], None] | None = None,
        static_checker: Callable[[OntologySpec], Mapping[str, Any]] | None = None,
        mode: Literal["overlay", "greenfield"] = "overlay",
        require_x_prefix: bool | None = None,
        include_work_item_primitives: bool = False,
        model_id: str = "",
        title_zh: str = "",
        archetype_pack: str = "",
        archetype_import_stmt: str = "",
    ) -> None:
        self.base_spec = base_spec
        self._base_display = copy.deepcopy(base_spec.display or {})
        self._runtime = runtime
        self._on_spec_activated = on_spec_activated
        self._static_checker = static_checker
        self.mode: Literal["overlay", "greenfield"] = (
            "greenfield" if mode == "greenfield" else "overlay"
        )
        self.require_x_prefix: bool = (
            (self.mode != "greenfield") if require_x_prefix is None else bool(require_x_prefix)
        )
        self.include_work_item_primitives: bool = bool(include_work_item_primitives)
        self.model_id: str = _normalize_ascii_snake(model_id) or (
            "greenfield_model" if self.mode == "greenfield" else ""
        )
        self.title_zh: str = str(title_zh or "").strip()
        self.archetype_pack: str = str(archetype_pack or "").strip()
        self._archetype_import_stmt: str = str(archetype_import_stmt or "").strip()
        self._lock = threading.RLock()
        self._raw_ops: list[dict[str, Any]] = []
        self._ops: list[dict[str, Any]] = []
        self._custom_logic_code: str = ""
        if self.mode == "greenfield" and self.include_work_item_primitives:
            init_spec, _, _, _ = self._build_candidate_spec([], custom_logic_code="")
            self._activate_candidate(init_spec, [], [], custom_logic_code="")

    def reconfigure_base(
        self,
        base_spec: OntologySpec,
        *,
        runtime: Any | None = None,
        mode: Literal["overlay", "greenfield"] = "greenfield",
        require_x_prefix: bool | None = None,
        include_work_item_primitives: bool = True,
        model_id: str = "",
        title_zh: str = "",
        archetype_pack: str = "",
        archetype_import_stmt: str = "",
        initial_raw_ops: Sequence[Mapping[str, Any]] = (),
        initial_custom_logic: str = "",
    ) -> None:
        with self._lock:
            self.base_spec = base_spec
            self._base_display = copy.deepcopy(base_spec.display or {})
            if runtime is not None:
                self._runtime = runtime
            self.mode = "greenfield" if mode == "greenfield" else "overlay"
            self.require_x_prefix = (
                (self.mode != "greenfield") if require_x_prefix is None else bool(require_x_prefix)
            )
            self.include_work_item_primitives = bool(include_work_item_primitives)
            self.model_id = _normalize_ascii_snake(model_id) or (
                "greenfield_model" if self.mode == "greenfield" else ""
            )
            self.title_zh = str(title_zh or "").strip()
            self.archetype_pack = str(archetype_pack or "").strip()
            self._archetype_import_stmt = str(archetype_import_stmt or "").strip()
            raw_list = [
                _dump_raw_op(self._validate_raw_op(op))
                for op in initial_raw_ops
            ]
            clean_cl = str(initial_custom_logic or "").lstrip("\ufeff").strip()
            self._raw_ops = []
            self._ops = []
            self._custom_logic_code = ""
            init_spec, init_norm, _, _ = self._build_candidate_spec(
                raw_list, custom_logic_code=clean_cl
            )
            self._activate_candidate(init_spec, init_norm, raw_list, custom_logic_code=clean_cl)

    def get_custom_logic(self) -> str:
        with self._lock:
            return self._custom_logic_code

    def set_custom_logic(self, code: str) -> dict[str, Any]:
        clean = str(code or "").lstrip("\ufeff").strip()
        with self._lock:
            cand_spec, cand_norm, _, cl_proxy = self._build_candidate_spec(
                self._raw_ops, custom_logic_code=clean
            )
            self._activate_candidate(
                cand_spec, cand_norm, self._raw_ops, custom_logic_code=clean
            )
            return {
                "has_custom_logic": bool(clean),
                "line_count": len(clean.splitlines()) if clean else 0,
                "registered_edit_functions": list(cl_proxy.registered_edit_functions),
                "registered_actions": list(cl_proxy.registered_actions),
                "registered_invariants": list(cl_proxy.registered_invariants),
                "registered_transition_invariants": list(
                    cl_proxy.registered_transition_invariants
                ),
                "registered_preconditions": list(cl_proxy.registered_preconditions),
                "registered_functions": list(cl_proxy.registered_functions),
            }

    def list_raw_ops(self) -> list[dict[str, Any]]:
        with self._lock:
            return [copy.deepcopy(op) for op in self._raw_ops]

    def list_ops(self) -> list[dict[str, Any]]:
        with self._lock:
            return [copy.deepcopy(op) for op in self._ops]

    def get_state(self) -> dict[str, Any]:
        with self._lock:
            return {
                "mode": self.mode,
                "require_x_prefix": self.require_x_prefix,
                "include_work_item_primitives": self.include_work_item_primitives,
                "model_id": self.model_id,
                "title_zh": self.title_zh,
                "archetype_pack": self.archetype_pack,
                "op_count": len(self._ops),
                "has_custom_logic": bool(self._custom_logic_code),
                "can_undo": len(self._raw_ops) > 0,
                "ops": self.list_ops(),
            }

    @staticmethod
    def _validate_raw_op(raw_op: Mapping[str, Any]) -> BaseModel:
        if not isinstance(raw_op, Mapping):
            raise InvariantError("operation payload must be a JSON object", code="INVALID_PARAMETER")
        op_kind = str(raw_op.get("op") or "").strip()
        if op_kind == "add_field":
            return AddFieldOp.model_validate(raw_op)
        if op_kind == "add_value_type":
            return AddValueTypeOp.model_validate(raw_op)
        if op_kind == "add_object_type":
            return AddObjectTypeOp.model_validate(raw_op)
        if op_kind == "add_link":
            return AddLinkOp.model_validate(raw_op)
        if op_kind == "add_role":
            return AddRoleOp.model_validate(raw_op)
        if op_kind == "set_role_sop":
            return SetRoleSopOp.model_validate(raw_op)
        if op_kind == "add_view":
            return AddScopedViewOp.model_validate(raw_op)
        if op_kind == "set_field_masking":
            return SetFieldMaskingOp.model_validate(raw_op)
        if op_kind == "set_display_label":
            return SetDisplayLabelOp.model_validate(raw_op)
        if op_kind == "add_create_action":
            return AddCreateActionOp.model_validate(raw_op)
        if op_kind == "add_update_action":
            return AddUpdateActionOp.model_validate(raw_op)
        if op_kind == "add_transition_action":
            return AddTransitionActionOp.model_validate(raw_op)
        if op_kind == "remove_action":
            return RemoveActionOp.model_validate(raw_op)
        if op_kind == "remove_object_type":
            return RemoveObjectTypeOp.model_validate(raw_op)
        if op_kind == "remove_role":
            return RemoveRoleOp.model_validate(raw_op)
        if op_kind == "remove_field":
            return RemoveFieldOp.model_validate(raw_op)
        if op_kind == "remove_link":
            return RemoveLinkOp.model_validate(raw_op)
        if op_kind == "remove_view":
            return RemoveScopedViewOp.model_validate(raw_op)
        raise InvariantError(f"unsupported builder operation {op_kind!r}", code="INVALID_PARAMETER")

    def _op_resolved_action_name(self, parsed: BaseModel) -> str | None:
        if isinstance(parsed, AddTransitionActionOp):
            return _normalize_ascii_snake(parsed.action_name)
        if isinstance(parsed, AddUpdateActionOp):
            return (
                _normalize_ascii_snake(parsed.action_name)
                if parsed.action_name.strip()
                else f"update_{_pascal_to_snake(parsed.object_type)}"
            )
        if isinstance(parsed, AddCreateActionOp):
            return (
                _normalize_ascii_snake(parsed.action_name)
                if parsed.action_name.strip()
                else f"create_{_pascal_to_snake(parsed.object_type)}"
            )
        if isinstance(parsed, AddFieldOp) and parsed.create_update_action:
            fname = (
                _normalize_x_field_name(parsed.field_name, parsed.label_zh, {})
                if self.require_x_prefix
                else _normalize_clean_field_name(parsed.field_name, parsed.label_zh, {})
            )
            return f"set_{_pascal_to_snake(parsed.object_type)}_{fname}"
        return None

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
            fname = (
                _normalize_x_field_name(parsed.field_name, label_zh, cur_cls.model_fields)
                if self.require_x_prefix
                else _normalize_clean_field_name(parsed.field_name, label_zh, cur_cls.model_fields)
            )
            clean_actor_role = _validate_actor_role_decl(spec_now, parsed.field_type, parsed.actor_role)
            py_type, field_default, is_req, json_default, base_ann = _build_pydantic_field_spec(
                parsed.field_type,
                "default" in parsed.model_fields_set,
                parsed.default,
                actor_role=clean_actor_role,
                force_optional=bool(self.require_x_prefix),
                explicit_required=parsed.required,
                value_types=ov._spec.value_types,
            )
            if (
                parsed.non_negative
                and isinstance(field_default, (int, float, Decimal))
                and not isinstance(field_default, bool)
                and field_default < 0
            ):
                raise InvariantError(
                    f"{parsed.object_type}.{fname} default={field_default} cannot be negative",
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

            ot_zh = str(obj_labels.get(parsed.object_type) or parsed.object_type)
            pk_name = cur_cls.primary_key_name()
            inferred_title = (
                _infer_title_field(
                    ot_zh,
                    pk_name,
                    [(fname, label_zh, parsed.field_type)],
                )
                if ov._spec.get_object_type_def(parsed.object_type).title_field is None
                else None
            )
            ov.extend_object(
                parsed.object_type,
                fields={fname: (py_type, field_default)},
                owned_fields=(fname,),
                non_negative_fields=(fname,) if parsed.non_negative else (),
                masked_fields=masked_map,
                title_field=inferred_title,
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
                    **{pk_name: (str, ...), fname: (base_ann, ...)},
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

            return {
                "op_id": f"OP-{prior_ops_count + 1:03d}",
                "op": "add_field",
                "object_type": parsed.object_type,
                "object_label_zh": ot_zh,
                "field_name": fname,
                "label_zh": label_zh,
                "field_type": parsed.field_type,
                "actor_role": clean_actor_role,
                "required": is_req,
                "default": json_default,
                "non_negative": bool(parsed.non_negative),
                "masked_allowed_roles": clean_roles,
                "create_update_action": bool(parsed.create_update_action),
                "generated_action": action_name,
                "generated_action_label_zh": action_label_zh,
                "primary_key": pk_name,
                "summary": f"{ot_zh}（{parsed.object_type}）· {'更新' if parsed.replace else '新增'}字段「{label_zh}」（{fname}）",
            }

        if isinstance(parsed, AddValueTypeOp):
            vt_name = parsed.name.strip()
            label_zh = parsed.label_zh.strip()
            if not label_zh:
                raise InvariantError("label_zh must not be empty", code="INVALID_PARAMETER")
            if vt_name in ("ValueObject", "ValueTypeDef", "OntologyObject", "ObjectType", "ObjectTypeDef", "BaseModel") or not _PASCAL_IDENT_RE.match(vt_name):
                raise InvariantError(f"invalid value type name {vt_name!r}", code="INVALID_PARAMETER")

            model_fields_spec: dict[str, tuple[Any, Any]] = {}
            normalized_fields: list[dict[str, Any]] = []
            field_disp: dict[str, str] = {}
            field_overrides: dict[str, str] = {}
            for fld in parsed.fields:
                clean_fname = _normalize_ascii_snake(fld.name)
                if not clean_fname or not clean_fname[0].isalpha() or keyword.iskeyword(clean_fname):
                    raise InvariantError(f"invalid field name {fld.name!r}", code="INVALID_FIELD_NAME")
                flabel = fld.label_zh.strip() or clean_fname
                if clean_fname in model_fields_spec:
                    raise InvariantError(f"duplicate field {clean_fname!r}", code="OVERLAY_FIELD_COLLISION")
                clean_actor_role = _validate_actor_role_decl(spec_now, fld.field_type, fld.actor_role)
                fann, fdefault, is_req, json_default, _ = _build_pydantic_field_spec(
                    fld.field_type,
                    "default" in fld.model_fields_set,
                    fld.default,
                    actor_role=clean_actor_role,
                    force_optional=False,
                    explicit_required=fld.required,
                    value_types=ov._spec.value_types,
                )
                if (
                    fld.non_negative
                    and fld.field_type in ("int", "float", "Decimal")
                    and json_default is not None
                    and not isinstance(json_default, bool)
                    and float(json_default) < 0
                ):
                    raise InvariantError(
                        f"{vt_name}.{clean_fname} default={json_default} cannot be negative",
                        code="NEGATIVE_DEFAULT_FORBIDDEN",
                    )
                if fld.non_negative and fld.field_type in ("int", "float", "Decimal"):
                    if is_req:
                        fdefault = Field(..., ge=0)
                    elif hasattr(fdefault, "default_factory") and getattr(fdefault, "default_factory", None) is not None:
                        fdefault = Field(default_factory=fdefault.default_factory, ge=0)
                    else:
                        fdefault = Field(default=fdefault, ge=0)
                model_fields_spec[clean_fname] = (fann, fdefault)
                normalized_fields.append(
                    {
                        "name": clean_fname,
                        "label_zh": flabel,
                        "field_type": fld.field_type,
                        "actor_role": clean_actor_role,
                        "required": is_req,
                        "default": json_default,
                        "non_negative": bool(fld.non_negative),
                    }
                )
                field_disp[clean_fname] = flabel
                field_overrides[f"{vt_name}.{clean_fname}"] = flabel

            new_vt_cls: type[ValueObject] = create_model(
                vt_name,
                __base__=ValueObject,
                __module__="builder_workspace_overlay",
                **model_fields_spec,
            )
            if parsed.description.strip():
                new_vt_cls.__doc__ = parsed.description.strip()
            ov.add_value_type(new_vt_cls)
            ov.update_display(
                {
                    "value_types": {vt_name: label_zh},
                    "fields": field_disp,
                    "field_overrides": field_overrides,
                }
            )
            verb_vt = "更新" if parsed.replace else "新增"
            return {
                "op_id": f"OP-{prior_ops_count + 1:03d}",
                "op": "add_value_type",
                "name": vt_name,
                "label_zh": label_zh,
                "description": parsed.description.strip(),
                "fields": normalized_fields,
                "summary": f"{verb_vt}复合值对象「{label_zh}」（{vt_name}）",
            }

        if isinstance(parsed, AddObjectTypeOp):
            ot_name = parsed.name.strip()
            label_zh = parsed.label_zh.strip()
            if not label_zh:
                raise InvariantError("label_zh must not be empty", code="INVALID_PARAMETER")
            if ot_name in ("OntologyObject", "ObjectType", "ObjectTypeDef", "ValueObject", "ValueTypeDef", "BaseModel") or not _PASCAL_IDENT_RE.match(ot_name):
                raise InvariantError(f"invalid object type name {ot_name!r}", code="INVALID_PARAMETER")

            parent_def = ov._spec.get_any_type_def(parsed.extends) if parsed.extends else None
            base_cls: type[OntologyObject] = (
                parent_def.model_cls if parent_def is not None else OntologyObject
            )
            if parent_def is not None and not parent_def.abstract:
                pk_name = parent_def.primary_key
            else:
                pk_name = parsed.primary_key.strip() or "id"
                if keyword.iskeyword(pk_name) or not _SNAKE_IDENT_RE.match(pk_name):
                    raise InvariantError(f"invalid primary_key {pk_name!r}", code="INVALID_PARAMETER")

            model_fields_spec: dict[str, tuple[Any, Any]] = {}
            emit_pk_field = pk_name not in base_cls.model_fields
            if emit_pk_field:
                model_fields_spec[pk_name] = (str, ...)

            normalized_fields: list[dict[str, Any]] = []
            non_neg_fields: list[str] = []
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
                clean_actor_role = _validate_actor_role_decl(spec_now, fld.field_type, fld.actor_role)
                fann, fdefault, is_req, json_default, _ = _build_pydantic_field_spec(
                    fld.field_type,
                    "default" in fld.model_fields_set,
                    fld.default,
                    actor_role=clean_actor_role,
                    force_optional=False,
                    explicit_required=fld.required,
                    value_types=ov._spec.value_types,
                )
                if (
                    fld.non_negative
                    and isinstance(fdefault, (int, float, Decimal))
                    and not isinstance(fdefault, bool)
                    and fdefault < 0
                ):
                    raise InvariantError(
                        f"{ot_name}.{clean_fname} default={fdefault} cannot be negative",
                        code="NEGATIVE_DEFAULT_FORBIDDEN",
                    )
                if fld.non_negative:
                    non_neg_fields.append(clean_fname)
                model_fields_spec[clean_fname] = (fann, fdefault)
                normalized_fields.append(
                    {
                        "name": clean_fname,
                        "label_zh": flabel,
                        "field_type": fld.field_type,
                        "actor_role": clean_actor_role,
                        "required": is_req,
                        "default": json_default,
                        "non_negative": bool(fld.non_negative),
                    }
                )
                field_disp[clean_fname] = flabel
                field_overrides[f"{ot_name}.{clean_fname}"] = flabel

            norm_transitions: dict[str, list[str]] | None = None
            explicitly_stateless = (
                parsed.transitions is not None
                and len(parsed.transitions) == 0
                and not [str(s).strip() for s in (parsed.initial_statuses or []) if str(s).strip()]
            )
            if parsed.transitions is not None and not explicitly_stateless:
                norm_transitions = {
                    str(k).strip(): [str(dst).strip() for dst in (v or ()) if str(dst).strip()]
                    for k, v in parsed.transitions.items()
                    if str(k).strip()
                }
                for dst_list in list(norm_transitions.values()):
                    for dst in dst_list:
                        norm_transitions.setdefault(dst, [])
                inits = [str(s).strip() for s in (parsed.initial_statuses or []) if str(s).strip()]
                if not inits and norm_transitions:
                    inits = [next(iter(norm_transitions))]
                _validate_fsm_liveness(ot_name, inits, norm_transitions)
                if "status" not in base_cls.model_fields and "status" not in model_fields_spec:
                    model_fields_spec["status"] = (str, inits[0] if inits else "active")
                    normalized_fields.append(
                        {
                            "name": "status",
                            "label_zh": "状态",
                            "field_type": "str",
                            "default": inits[0] if inits else "active",
                            "non_negative": False,
                        }
                    )
                    field_disp.setdefault("status", "状态")
                    field_overrides.setdefault(f"{ot_name}.status", "状态")
            else:
                inits = list(parsed.initial_statuses or [])

            clean_sec_fields = list(
                dict.fromkeys(str(sf).strip() for sf in parsed.security_tag_fields if str(sf).strip())
            )
            all_known_fields = set(base_cls.model_fields.keys()) | set(model_fields_spec.keys())
            unknown_sec = sorted(set(clean_sec_fields) - all_known_fields)
            if unknown_sec:
                raise InvariantError(
                    f"{ot_name} security_tag_fields {unknown_sec} do not exist",
                    code="UNKNOWN_FIELD",
                )

            new_cls: type[ObjectType] = create_model(
                ot_name,
                __base__=base_cls,
                __module__="builder_workspace_overlay",
                **model_fields_spec,
            )
            if parsed.description.strip():
                new_cls.__doc__ = parsed.description.strip()
            new_cls.__primary_key__ = pk_name
            inferred_title = _infer_title_field(
                label_zh,
                pk_name,
                [(str(f["name"]), str(f["label_zh"]), str(f["field_type"])) for f in normalized_fields],
            )
            if inferred_title and (parent_def is None or not parent_def.title_field):
                new_cls.__title__ = inferred_title
            new_cls.__owned__ = True
            eff_agg = (
                bool(parsed.aggregate_root)
                if "aggregate_root" in parsed.model_fields_set
                else bool(parent_def.aggregate_root if parent_def is not None else False)
            )
            new_cls.__aggregate_root__ = eff_agg
            if non_neg_fields:
                base_nn = parent_def.non_negative_fields if parent_def is not None else ()
                new_cls.__non_negative_fields__ = tuple(dict.fromkeys([*base_nn, *non_neg_fields]))
            if clean_sec_fields:
                base_st = parent_def.security_tag_fields if parent_def is not None else ()
                new_cls.__security_tag_fields__ = tuple(dict.fromkeys([*base_st, *clean_sec_fields]))
            if inits:
                new_cls.__initial_statuses__ = tuple(inits)
            if norm_transitions is not None:
                new_cls.__status_field__ = "status"
                new_cls.__transitions__ = {str(k): tuple(v) for k, v in norm_transitions.items()}

            pk_default_lbl = f"{label_zh}编号"
            field_overrides.setdefault(f"{ot_name}.{pk_name}", pk_default_lbl)
            field_disp.setdefault(f"{ot_name}.{pk_name}", pk_default_lbl)
            if pk_name not in (spec_now.display.get("fields") or {}):
                field_disp.setdefault(pk_name, pk_default_lbl)

            ov.add_object_type(new_cls)
            ov.update_display(
                {
                    "objects": {ot_name: label_zh},
                    "fields": field_disp,
                    "field_overrides": field_overrides,
                }
            )
            verb_ot = "更新" if parsed.replace else "新增"
            return {
                "op_id": f"OP-{prior_ops_count + 1:03d}",
                "op": "add_object_type",
                "name": ot_name,
                "label_zh": label_zh,
                "primary_key": pk_name,
                "extends": parsed.extends,
                "emit_pk_field": emit_pk_field,
                "aggregate_root": eff_agg,
                "security_tag_fields": clean_sec_fields,
                "fields": normalized_fields,
                "initial_statuses": inits if parsed.initial_statuses is not None or norm_transitions is not None else None,
                "transitions": dict(norm_transitions) if norm_transitions is not None else None,
                "summary": f"{verb_ot}领域对象「{label_zh}」（{ot_name}）",
            }

        if isinstance(parsed, AddLinkOp):
            label_zh = parsed.label_zh.strip()
            if not label_zh:
                raise InvariantError("label_zh must not be empty", code="INVALID_PARAMETER")
            if parsed.composition and parsed.multiple:
                raise InvariantError(
                    "composition link must be a single parent reference (multiple=False)",
                    code="INVALID_PARAMETER",
                )
            if parsed.composition and parsed.object_type == parsed.target_object_type:
                raise InvariantError(
                    "composition child_detail cannot reference itself as parent",
                    code="INVALID_PARAMETER",
                )
            if parsed.is_security_tag and parsed.multiple:
                raise InvariantError(
                    "is_security_tag cannot be enabled on multi-select link",
                    code="INVALID_PARAMETER",
                )
            cur_cls = ov.get_object_type(parsed.object_type)
            ov.get_object_type(parsed.target_object_type)
            fname = (
                _normalize_x_field_name(parsed.field_name, label_zh, cur_cls.model_fields)
                if self.require_x_prefix
                else _normalize_clean_field_name(parsed.field_name, label_zh, cur_cls.model_fields)
            )
            if parsed.composition:
                ann = ObjectProperty.composed_of(parsed.target_object_type)
            elif parsed.multiple:
                ann = ObjectProperty[tuple[parsed.target_object_type, ...]]  # type: ignore[valid-type]
            else:
                ann = ObjectProperty[parsed.target_object_type]  # type: ignore[valid-type]
            eff_required = (
                True
                if (parsed.required is True or (parsed.composition and parsed.required is None))
                else False
            )
            if eff_required:
                link_default: Any = Field(..., min_length=1)
            else:
                link_default = () if parsed.multiple else ""
            ov.extend_object(
                parsed.object_type,
                fields={fname: (ann, link_default)},
                owned_fields=(fname,),
                security_tag_fields=(fname,) if parsed.is_security_tag else (),
            )
            existing_global_fields = spec_now.display.get("fields") or {}
            all_pks = {c.primary_key_name() for c in spec_now.object_types.values()}
            link_fields_disp: dict[str, str] = {f"{parsed.object_type}.{fname}": label_zh}
            if fname not in existing_global_fields and fname not in all_pks:
                link_fields_disp[fname] = label_zh
            ov.update_display(
                {
                    "fields": link_fields_disp,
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
                "required": eff_required,
                "composition": bool(parsed.composition),
                "is_security_tag": bool(parsed.is_security_tag),
                "summary": f"{src_zh} → {dst_zh} · {'更新' if parsed.replace else '新增'}关联「{label_zh}」（{fname}）",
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
            clean_delegates = list(
                dict.fromkeys(str(d).strip() for d in parsed.allowed_delegate_roles if str(d).strip())
            )
            if parsed.kind == "external":
                if clean_delegates:
                    raise InvariantError(
                        "external role cannot set allowed_delegate_roles",
                        code="INVALID_PARAMETER",
                    )
                for tgt in clean_targets:
                    tdef = spec_now.roles.get(tgt)
                    if tdef is None or tdef.kind != "internal" or not tdef.accepts_external:
                        raise InvariantError(
                            f"external role {rname!r} allowed_target_roles entry {tgt!r} must be an internal accepts_external=True role",
                            code="EXTERNAL_TARGET_ROLE_FORBIDDEN",
                        )
            else:
                clean_targets = []
                for dlg in clean_delegates:
                    if dlg == rname:
                        raise InvariantError(
                            f"role {rname!r} cannot delegate to itself",
                            code="INVALID_PARAMETER",
                        )
                    ddef = spec_now.roles.get(dlg)
                    if ddef is None:
                        raise InvariantError(
                            f"unknown delegate role {dlg!r}",
                            code="UNKNOWN_ROLE",
                        )
                    if ddef.kind != "internal":
                        raise InvariantError(
                            f"delegate role {dlg!r} must be an internal role",
                            code="INVALID_PARAMETER",
                        )
            clean_disclosure = str(parsed.disclosure_view or "").strip()
            if parsed.kind != "external" and clean_disclosure:
                raise InvariantError(
                    "internal role cannot specify disclosure_view; only external roles declare disclosure_view",
                    code="INVALID_PARAMETER",
                )
            clean_sop = str(parsed.sop or "").strip()
            if parsed.kind == "external" and clean_sop:
                raise InvariantError(
                    "external role cannot specify sop; only internal roles declare sop",
                    code="INVALID_PARAMETER",
                )
            desc = parsed.description.strip() or label_zh
            ov.add_role(
                rname,
                desc,
                kind=parsed.kind,
                accepts_external=bool(parsed.accepts_external),
                allowed_target_roles=tuple(clean_targets),
                allowed_delegate_roles=tuple(clean_delegates),
            )
            role_patch: dict[str, Any] = {}
            if clean_disclosure and clean_disclosure in spec_now.views:
                role_patch["disclosure_view"] = clean_disclosure
            if clean_sop:
                role_patch["sop"] = clean_sop
            if role_patch:
                try:
                    spec_now.add_role(
                        spec_now.roles[rname].model_copy(update=role_patch)
                    )
                except ValueError as exc:
                    raise InvariantError(str(exc), code="INVALID_PARAMETER") from exc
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
                "allowed_delegate_roles": clean_delegates,
                "disclosure_view": clean_disclosure,
                "sop": clean_sop,
                "summary": f"新增岗位角色「{label_zh}」{suffix}（{rname}）",
            }

        if isinstance(parsed, SetRoleSopOp):
            rname = _normalize_ascii_snake(parsed.role)
            rdef = spec_now.roles.get(rname)
            if rdef is None:
                raise InvariantError(f"unknown role {parsed.role!r}", code="UNKNOWN_ROLE")
            if rdef.kind != "internal":
                raise InvariantError(
                    f"external role {rname!r} cannot specify sop; only internal roles declare sop",
                    code="INVALID_PARAMETER",
                )
            clean_sop = str(parsed.sop or "").strip()
            spec_now.roles[rname] = rdef.model_copy(update={"sop": clean_sop})
            r_label = str(((spec_now.display or {}).get("roles") or {}).get(rname) or rname)
            return {
                "op_id": f"OP-{prior_ops_count + 1:03d}",
                "op": "set_role_sop",
                "role": rname,
                "sop": clean_sop,
                "summary": (
                    f"更新岗位「{r_label}」SOP（{rname}）"
                    if clean_sop
                    else f"清空岗位「{r_label}」SOP（{rname}）"
                ),
            }

        if isinstance(parsed, AddScopedViewOp):
            vname = _normalize_ascii_snake(parsed.name)
            if not _SNAKE_IDENT_RE.match(vname) or keyword.iskeyword(vname):
                raise InvariantError(f"invalid view name {parsed.name!r}", code="INVALID_PARAMETER")
            clean_ots = list(dict.fromkeys(str(o).strip() for o in parsed.object_types if str(o).strip()))
            clean_acts = list(dict.fromkeys(str(a).strip() for a in parsed.actions if str(a).strip()))
            clean_roles = list(dict.fromkeys(str(r).strip() for r in parsed.roles if str(r).strip()))
            vdesc = parsed.description.strip() or vname
            try:
                spec_now.register_view(
                    ScopedViewSpec(
                        name=vname,
                        description=vdesc,
                        roles=tuple(clean_roles),
                        object_types=tuple(clean_ots),
                        actions=tuple(clean_acts),
                        include_reachable_objects=bool(parsed.include_reachable_objects),
                    )
                )
            except (ValueError, OpenOntologyError) as exc:
                raise InvariantError(str(exc), code="INVALID_PARAMETER") from exc
            return {
                "op_id": f"OP-{prior_ops_count + 1:03d}",
                "op": "add_view",
                "name": vname,
                "description": vdesc,
                "object_types": clean_ots,
                "actions": clean_acts,
                "roles": clean_roles,
                "include_reachable_objects": bool(parsed.include_reachable_objects),
                "summary": f"声明受控视图「{vname}」（对象：{', '.join(clean_ots) or '无'}）",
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

        if isinstance(parsed, AddCreateActionOp):
            label_zh = parsed.label_zh.strip()
            if not label_zh:
                raise InvariantError("label_zh must not be empty", code="INVALID_PARAMETER")
            cur_cls = ov.get_object_type(parsed.object_type)
            pk_name = cur_cls.primary_key_name()
            act_name = (
                _normalize_ascii_snake(parsed.action_name)
                if parsed.action_name.strip()
                else f"create_{_pascal_to_snake(parsed.object_type)}"
            )
            if not _SNAKE_IDENT_RE.match(act_name) or keyword.iskeyword(act_name):
                raise InvariantError(f"invalid action_name {parsed.action_name!r}", code="INVALID_PARAMETER")
            if act_name in spec_now.actions or act_name in spec_now.edit_functions:
                raise InvariantError(f"action {act_name!r} already exists", code="OVERLAY_ACTION_COLLISION")

            clean_roles = list(dict.fromkeys(str(r).strip() for r in parsed.allowed_roles if str(r).strip()))
            if clean_roles:
                if spec_now.roles:
                    unknown = sorted(set(clean_roles) - set(spec_now.roles))
                    if unknown:
                        raise InvariantError(f"unknown allowed_roles {unknown}", code="UNKNOWN_ROLE")
                eff_roles = tuple(clean_roles)
            else:
                eff_roles = (
                    tuple(r for r, rd in spec_now.roles.items() if rd.kind != "external")
                    if spec_now.roles
                    else ()
                )

            cur_def = ov._spec.get_object_type_def(parsed.object_type)
            inits = tuple(cur_def.initial_statuses or ())
            status_field = cur_def.status_field or ("status" if inits else None)
            if parsed.initial_status is not None and parsed.initial_status.strip():
                req_init = parsed.initial_status.strip()
                if inits and req_init not in inits:
                    raise InvariantError(
                        f"{parsed.object_type} initial_status {req_init!r} not in {list(inits)!r}",
                        code="INVALID_FSM_TRANSITION",
                    )
                eff_init: str | None = req_init
            elif inits:
                eff_init = inits[0]
            else:
                eff_init = None

            param_defs: dict[str, tuple[Any, Any]] = {pk_name: (str, "")}
            param_field_specs: list[dict[str, Any]] = []
            multi_links: set[str] = set()
            non_neg_set = frozenset(cur_def.non_negative_fields)
            explicit_create_fields = [
                str(f).strip()
                for f in (parsed.write_fields or ())
                if str(f).strip() and str(f).strip() != pk_name and str(f).strip() != status_field
            ]
            if explicit_create_fields:
                for cf in explicit_create_fields:
                    if cf not in cur_cls.model_fields:
                        raise InvariantError(
                            f"create action {act_name!r} references unknown field {cf!r} on {parsed.object_type}",
                            code="FIELD_NOT_FOUND",
                        )
            explicit_create_set = set(explicit_create_fields)
            for fn, finfo in cur_cls.model_fields.items():
                if fn == pk_name:
                    continue
                if fn == status_field and eff_init is not None:
                    continue
                if explicit_create_set and fn not in explicit_create_set and not finfo.is_required():
                    continue
                op_meta = extract_object_property_meta(finfo)
                if op_meta is not None:
                    _, is_multiple = op_meta
                    is_req_lnk = bool(finfo.is_required())
                    if is_multiple:
                        fdef_lnk: Any = Field(..., min_length=1) if is_req_lnk else Field(default_factory=list)
                        param_defs[fn] = (list[str], fdef_lnk)
                        multi_links.add(fn)
                        param_field_specs.append(
                            {
                                "name": fn,
                                "py_type": "list[str]",
                                "required": is_req_lnk,
                                "default": None if is_req_lnk else [],
                                "min_length_1": is_req_lnk,
                            }
                        )
                    else:
                        fdef_s: Any = (
                            Field(..., min_length=1)
                            if is_req_lnk
                            else ("" if finfo.default is None else str(finfo.default))
                        )
                        param_defs[fn] = (str, fdef_s)
                        param_field_specs.append(
                            {
                                "name": fn,
                                "py_type": "str",
                                "required": is_req_lnk,
                                "default": None if is_req_lnk else fdef_s,
                                "min_length_1": is_req_lnk,
                            }
                        )
                else:
                    is_nullable = (
                        not finfo.is_required()
                        and finfo.default_factory is None
                        and finfo.default is None
                    )
                    param_ann, py_t = _resolve_action_param_type(finfo, optional_nullable=is_nullable)
                    if finfo.is_required():
                        fdef: Any = ...
                        spec_default: Any = None
                        is_param_req = True
                    elif finfo.default_factory is not None:
                        fdef = Field(default_factory=finfo.default_factory)
                        spec_default = _serialize_spec_default(finfo.default_factory())
                        is_param_req = False
                    elif finfo.default is None:
                        fdef = None
                        spec_default = None
                        is_param_req = False
                    else:
                        fdef = finfo.default
                        spec_default = _serialize_spec_default(finfo.default)
                        is_param_req = False
                    param_defs[fn] = (param_ann, fdef)
                    param_field_specs.append(
                        {
                            "name": fn,
                            "py_type": py_t,
                            "required": is_param_req,
                            "default": spec_default,
                        }
                    )

            fld_lbls_now = spec_now.display.get("fields") or {}
            fld_ovs_now = spec_now.display.get("field_overrides") or {}
            compiled_guards = _compile_action_guards(
                ov,
                cur_cls,
                parsed.object_type,
                parsed.guards,
                spec_now,
                obj_labels,
                fld_lbls_now,
                fld_ovs_now,
            )
            compiled_linked_effects = _compile_linked_effects(
                ov, cur_cls, parsed.object_type, parsed.linked_effects
            )
            touched_ots = tuple(
                dict.fromkeys(
                    [parsed.object_type, *(le["target_object_type"] for le in compiled_linked_effects)]
                )
            )
            params_cls = create_model(
                f"Create_{parsed.object_type}_{prior_ops_count + 1}_Params",
                __module__="builder_workspace_overlay",
                **param_defs,
            )
            creator = _make_object_creator(
                parsed.object_type,
                pk_name,
                tuple(p["name"] for p in param_field_specs),
                frozenset(multi_links),
                non_neg_set,
                status_field,
                eff_init,
                tuple(compiled_guards),
                tuple(compiled_linked_effects),
                action_label_zh=label_zh,
            )
            clean_ext_roles = list(
                dict.fromkeys(str(r).strip() for r in parsed.allowed_external_roles if str(r).strip())
            )
            if parsed.allow_external_origin is False and clean_ext_roles:
                raise InvariantError(
                    f"action {act_name!r} cannot specify allowed_external_roles when allow_external_origin=False",
                    code="INVALID_PARAMETER",
                )
            eff_allow_ext = True if parsed.allow_external_origin is None else bool(parsed.allow_external_origin)
            ov.add_edit_function(
                act_name,
                params=params_cls,
                description=label_zh,
                touched_object_types=touched_ots,
            )(creator)
            ov.add_action(
                act_name,
                edit_function=act_name,
                allowed_roles=eff_roles,
                affects_source=False,
                description=label_zh,
                touched_object_types=touched_ots,
                allow_external_origin=eff_allow_ext,
                allowed_external_roles=clean_ext_roles,
            )
            ov.update_display({"actions": {act_name: label_zh}, "edit_functions": {act_name: label_zh}})
            ot_zh = str(obj_labels.get(parsed.object_type) or parsed.object_type)
            verb = "更新" if parsed.replace else "新增"
            return {
                "op_id": f"OP-{prior_ops_count + 1:03d}",
                "op": "add_create_action",
                "object_type": parsed.object_type,
                "primary_key": pk_name,
                "action_name": act_name,
                "label_zh": label_zh,
                "allowed_roles": list(eff_roles),
                "explicit_allow_external_origin": parsed.allow_external_origin,
                "allow_external_origin": eff_allow_ext,
                "allowed_external_roles": clean_ext_roles,
                "status_field": status_field,
                "initial_status": eff_init,
                "param_fields": param_field_specs,
                "multi_link_fields": sorted(multi_links),
                "non_negative_fields": sorted(non_neg_set),
                "guards": compiled_guards,
                "linked_effects": compiled_linked_effects,
                "touched_object_types": list(touched_ots),
                "summary": f"{ot_zh} · {verb}创建动作「{label_zh}」（{act_name}）",
            }

        if isinstance(parsed, AddTransitionActionOp):
            label_zh = parsed.label_zh.strip()
            if not label_zh:
                raise InvariantError("label_zh must not be empty", code="INVALID_PARAMETER")
            cur_cls = ov.get_object_type(parsed.object_type)
            pk_name = cur_cls.primary_key_name()
            act_name = (
                _normalize_ascii_snake(parsed.action_name)
                if parsed.action_name.strip()
                else f"transition_{_pascal_to_snake(parsed.object_type)}_{prior_ops_count + 1}"
            )
            if not _SNAKE_IDENT_RE.match(act_name) or keyword.iskeyword(act_name):
                raise InvariantError(f"invalid action_name {parsed.action_name!r}", code="INVALID_PARAMETER")
            if act_name in spec_now.actions or act_name in spec_now.edit_functions:
                raise InvariantError(f"action {act_name!r} already exists", code="OVERLAY_ACTION_COLLISION")

            trans_map: dict[str, tuple[str, ...]] = dict(getattr(cur_cls, "__transitions__", None) or {})
            if not trans_map:
                raise InvariantError(
                    f"{parsed.object_type} has no declared status transitions",
                    code="INVALID_FSM_TRANSITION",
                )
            status_field = str(getattr(cur_cls, "__status_field__", None) or "status")
            clean_from = list(dict.fromkeys(str(s).strip() for s in parsed.from_statuses if str(s).strip()))
            to_st = str(parsed.to_status or "").strip()
            if not clean_from or not to_st:
                raise InvariantError("from_statuses and to_status must be non-empty", code="INVALID_PARAMETER")
            for fst in clean_from:
                if fst not in trans_map or to_st not in trans_map[fst]:
                    raise InvariantError(
                        f"illegal FSM edge {fst!r} -> {to_st!r} on {parsed.object_type}",
                        code="INVALID_FSM_TRANSITION",
                    )

            clean_roles = list(dict.fromkeys(str(r).strip() for r in parsed.allowed_roles if str(r).strip()))
            if clean_roles:
                if spec_now.roles:
                    unknown = sorted(set(clean_roles) - set(spec_now.roles))
                    if unknown:
                        raise InvariantError(f"unknown allowed_roles {unknown}", code="UNKNOWN_ROLE")
                eff_roles = tuple(clean_roles)
            else:
                eff_roles = (
                    tuple(r for r, rd in spec_now.roles.items() if rd.kind != "external")
                    if spec_now.roles
                    else ()
                )

            clean_wfields = list(dict.fromkeys(str(w).strip() for w in parsed.write_fields if str(w).strip()))
            param_defs = {pk_name: (str, ...)}
            write_field_specs: list[dict[str, Any]] = []
            multi_links = set()
            cur_def = ov._spec.get_object_type_def(parsed.object_type)
            non_neg_set = frozenset(cur_def.non_negative_fields)
            for wf in clean_wfields:
                if wf in (pk_name, status_field) or wf not in cur_cls.model_fields:
                    raise InvariantError(
                        f"invalid write_field {wf!r} on {parsed.object_type}",
                        code="UNKNOWN_FIELD" if wf not in cur_cls.model_fields else "INVALID_PARAMETER",
                    )
                finfo = cur_cls.model_fields[wf]
                op_meta = extract_object_property_meta(finfo)
                if op_meta is not None:
                    _, is_multiple = op_meta
                    is_req_lnk = bool(finfo.is_required())
                    wf_def: Any = Field(..., min_length=1) if is_req_lnk else ...
                    if is_multiple:
                        param_defs[wf] = (list[str], wf_def)
                        multi_links.add(wf)
                        write_field_specs.append(
                            {"name": wf, "py_type": "list[str]", "min_length_1": is_req_lnk}
                        )
                    else:
                        param_defs[wf] = (str, wf_def)
                        write_field_specs.append(
                            {"name": wf, "py_type": "str", "min_length_1": is_req_lnk}
                        )
                else:
                    param_ann, py_t = _resolve_action_param_type(finfo, optional_nullable=False)
                    param_defs[wf] = (param_ann, ...)
                    write_field_specs.append({"name": wf, "py_type": py_t})

            fld_lbls_now = spec_now.display.get("fields") or {}
            fld_ovs_now = spec_now.display.get("field_overrides") or {}
            compiled_guards = _compile_action_guards(
                ov,
                cur_cls,
                parsed.object_type,
                parsed.guards,
                spec_now,
                obj_labels,
                fld_lbls_now,
                fld_ovs_now,
            )

            compiled_linked_effects = _compile_linked_effects(
                ov, cur_cls, parsed.object_type, parsed.linked_effects
            )
            touched_ots = tuple(
                dict.fromkeys(
                    [parsed.object_type, *(le["target_object_type"] for le in compiled_linked_effects)]
                )
            )
            params_cls = create_model(
                f"Transition_{parsed.object_type}_{act_name}_{prior_ops_count + 1}_Params",
                __module__="builder_workspace_overlay",
                **param_defs,
            )
            handler = _make_transition_handler(
                parsed.object_type,
                pk_name,
                status_field,
                tuple(clean_from),
                to_st,
                tuple(clean_wfields),
                frozenset(multi_links),
                non_neg_set,
                tuple(compiled_guards),
                tuple(compiled_linked_effects),
                action_label_zh=label_zh,
            )
            clean_ext_roles = list(
                dict.fromkeys(str(r).strip() for r in parsed.allowed_external_roles if str(r).strip())
            )
            if parsed.allow_external_origin is False and clean_ext_roles:
                raise InvariantError(
                    f"action {act_name!r} cannot specify allowed_external_roles when allow_external_origin=False",
                    code="INVALID_PARAMETER",
                )
            eff_allow_ext = True if parsed.allow_external_origin is None else bool(parsed.allow_external_origin)
            ov.add_edit_function(
                act_name,
                params=params_cls,
                description=label_zh,
                touched_object_types=touched_ots,
            )(handler)
            ov.add_action(
                act_name,
                edit_function=act_name,
                allowed_roles=eff_roles,
                affects_source=False,
                description=label_zh,
                touched_object_types=touched_ots,
                allow_external_origin=eff_allow_ext,
                allowed_external_roles=clean_ext_roles,
            )
            ov.update_display({"actions": {act_name: label_zh}, "edit_functions": {act_name: label_zh}})
            ot_zh = str(obj_labels.get(parsed.object_type) or parsed.object_type)
            verb = "更新" if parsed.replace else "新增"
            return {
                "op_id": f"OP-{prior_ops_count + 1:03d}",
                "op": "add_transition_action",
                "object_type": parsed.object_type,
                "primary_key": pk_name,
                "status_field": status_field,
                "action_name": act_name,
                "label_zh": label_zh,
                "from_statuses": clean_from,
                "to_status": to_st,
                "allowed_roles": list(eff_roles),
                "explicit_allow_external_origin": parsed.allow_external_origin,
                "allow_external_origin": eff_allow_ext,
                "allowed_external_roles": clean_ext_roles,
                "write_fields": write_field_specs,
                "multi_link_fields": sorted(multi_links),
                "non_negative_fields": sorted(non_neg_set),
                "guards": compiled_guards,
                "linked_effects": compiled_linked_effects,
                "touched_object_types": list(touched_ots),
                "summary": f"{ot_zh} · {verb}流转动作「{label_zh}」（{'/'.join(clean_from)} → {to_st}）",
            }

        if isinstance(parsed, AddUpdateActionOp):
            label_zh = parsed.label_zh.strip()
            if not label_zh:
                raise InvariantError("label_zh must not be empty", code="INVALID_PARAMETER")
            cur_def = ov._spec.get_object_type_def(parsed.object_type)
            cur_cls = cur_def.model_cls
            pk_name = cur_def.primary_key
            act_name = (
                _normalize_ascii_snake(parsed.action_name)
                if parsed.action_name.strip()
                else f"update_{_pascal_to_snake(parsed.object_type)}"
            )
            if not _SNAKE_IDENT_RE.match(act_name) or keyword.iskeyword(act_name):
                raise InvariantError(f"invalid action_name {parsed.action_name!r}", code="INVALID_PARAMETER")
            if act_name in spec_now.actions or act_name in spec_now.edit_functions:
                raise InvariantError(f"action {act_name!r} already exists", code="OVERLAY_ACTION_COLLISION")

            trans_map: dict[str, tuple[str, ...]] = dict(cur_def.transitions)
            status_field: str | None = (
                str(cur_def.status_field or "status") if trans_map else None
            )
            clean_allowed_sts = list(
                dict.fromkeys(str(s).strip() for s in parsed.allowed_statuses if str(s).strip())
            )
            if clean_allowed_sts:
                if not trans_map:
                    raise InvariantError(
                        f"{parsed.object_type} has no declared status transitions for allowed_statuses",
                        code="INVALID_FSM_TRANSITION",
                    )
                for ast_s in clean_allowed_sts:
                    if ast_s not in trans_map:
                        raise InvariantError(
                            f"unknown allowed_status {ast_s!r} on {parsed.object_type}",
                            code="INVALID_FSM_TRANSITION",
                        )

            clean_roles = list(dict.fromkeys(str(r).strip() for r in parsed.allowed_roles if str(r).strip()))
            if clean_roles:
                if spec_now.roles:
                    unknown = sorted(set(clean_roles) - set(spec_now.roles))
                    if unknown:
                        raise InvariantError(f"unknown allowed_roles {unknown}", code="UNKNOWN_ROLE")
                eff_roles = tuple(clean_roles)
            else:
                eff_roles = (
                    tuple(r for r, rd in spec_now.roles.items() if rd.kind != "external")
                    if spec_now.roles
                    else ()
                )

            clean_wfields = list(dict.fromkeys(str(w).strip() for w in parsed.write_fields if str(w).strip()))
            if not clean_wfields:
                raise InvariantError(
                    "add_update_action requires non-empty write_fields",
                    code="INVALID_PARAMETER",
                )
            param_defs = {pk_name: (str, ...)}
            write_field_specs: list[dict[str, Any]] = []
            multi_links = set()
            cur_def = ov._spec.get_object_type_def(parsed.object_type)
            non_neg_set = frozenset(cur_def.non_negative_fields)
            for wf in clean_wfields:
                if wf == pk_name or (status_field and wf == status_field) or wf not in cur_cls.model_fields:
                    raise InvariantError(
                        f"invalid write_field {wf!r} on {parsed.object_type}",
                        code="UNKNOWN_FIELD" if wf not in cur_cls.model_fields else "INVALID_PARAMETER",
                    )
                finfo = cur_cls.model_fields[wf]
                op_meta = extract_object_property_meta(finfo)
                if op_meta is not None:
                    _, is_multiple = op_meta
                    is_req_lnk = bool(finfo.is_required())
                    wf_def: Any = Field(..., min_length=1) if is_req_lnk else ...
                    if is_multiple:
                        param_defs[wf] = (list[str], wf_def)
                        multi_links.add(wf)
                        write_field_specs.append(
                            {"name": wf, "py_type": "list[str]", "min_length_1": is_req_lnk}
                        )
                    else:
                        param_defs[wf] = (str, wf_def)
                        write_field_specs.append(
                            {"name": wf, "py_type": "str", "min_length_1": is_req_lnk}
                        )
                else:
                    param_ann, py_t = _resolve_action_param_type(finfo, optional_nullable=False)
                    param_defs[wf] = (param_ann, ...)
                    write_field_specs.append({"name": wf, "py_type": py_t})

            fld_lbls_now = spec_now.display.get("fields") or {}
            fld_ovs_now = spec_now.display.get("field_overrides") or {}
            compiled_guards = _compile_action_guards(
                ov,
                cur_cls,
                parsed.object_type,
                parsed.guards,
                spec_now,
                obj_labels,
                fld_lbls_now,
                fld_ovs_now,
            )

            compiled_linked_effects = _compile_linked_effects(
                ov, cur_cls, parsed.object_type, parsed.linked_effects
            )
            touched_ots = tuple(
                dict.fromkeys(
                    [parsed.object_type, *(le["target_object_type"] for le in compiled_linked_effects)]
                )
            )
            params_cls = create_model(
                f"Update_{parsed.object_type}_{act_name}_{prior_ops_count + 1}_Params",
                __module__="builder_workspace_overlay",
                **param_defs,
            )
            handler = _make_update_handler(
                parsed.object_type,
                pk_name,
                status_field,
                tuple(clean_allowed_sts),
                tuple(clean_wfields),
                frozenset(multi_links),
                non_neg_set,
                tuple(compiled_guards),
                tuple(compiled_linked_effects),
                action_label_zh=label_zh,
            )
            clean_ext_roles = list(
                dict.fromkeys(str(r).strip() for r in parsed.allowed_external_roles if str(r).strip())
            )
            if parsed.allow_external_origin is False and clean_ext_roles:
                raise InvariantError(
                    f"action {act_name!r} cannot specify allowed_external_roles when allow_external_origin=False",
                    code="INVALID_PARAMETER",
                )
            eff_allow_ext = True if parsed.allow_external_origin is None else bool(parsed.allow_external_origin)
            desc_txt = parsed.description.strip() or label_zh
            ov.add_edit_function(
                act_name,
                params=params_cls,
                description=desc_txt,
                touched_object_types=touched_ots,
            )(handler)
            ov.add_action(
                act_name,
                edit_function=act_name,
                allowed_roles=eff_roles,
                affects_source=False,
                description=desc_txt,
                touched_object_types=touched_ots,
                allow_external_origin=eff_allow_ext,
                allowed_external_roles=clean_ext_roles,
            )
            ov.update_display({"actions": {act_name: label_zh}, "edit_functions": {act_name: label_zh}})
            ot_zh = str(obj_labels.get(parsed.object_type) or parsed.object_type)
            st_hint = f" · 限状态 {'/'.join(clean_allowed_sts)}" if clean_allowed_sts else ""
            verb = "更新" if parsed.replace else "新增"
            return {
                "op_id": f"OP-{prior_ops_count + 1:03d}",
                "op": "add_update_action",
                "object_type": parsed.object_type,
                "primary_key": pk_name,
                "status_field": status_field,
                "action_name": act_name,
                "label_zh": label_zh,
                "allowed_statuses": clean_allowed_sts,
                "allowed_roles": list(eff_roles),
                "explicit_allow_external_origin": parsed.allow_external_origin,
                "allow_external_origin": eff_allow_ext,
                "allowed_external_roles": clean_ext_roles,
                "write_fields": write_field_specs,
                "multi_link_fields": sorted(multi_links),
                "non_negative_fields": sorted(non_neg_set),
                "guards": compiled_guards,
                "linked_effects": compiled_linked_effects,
                "touched_object_types": list(touched_ots),
                "summary": f"{ot_zh} · {verb}修订动作「{label_zh}」（共 {len(write_field_specs)} 项字段{st_hint}）",
            }

        raise InvariantError("unsupported builder operation", code="INVALID_PARAMETER")

    def _build_candidate_spec(
        self,
        ops: Sequence[Mapping[str, Any]],
        *,
        custom_logic_code: str | None = None,
    ) -> tuple[OntologySpec, list[dict[str, Any]], dict[int, dict[str, Any]], CustomLogicOverlayProxy]:
        eff_custom_logic = (
            self._custom_logic_code
            if custom_logic_code is None
            else str(custom_logic_code or "").lstrip("\ufeff").strip()
        )
        parsed_list = [self._validate_raw_op(raw_op) for raw_op in ops]
        effective_entries: list[tuple[int, BaseModel]] = []
        removed_step_results: dict[int, dict[str, Any]] = {}
        cascaded_actions: set[str] = set()
        cascaded_ots: set[str] = set()

        def _strip_dropped_fields_from_action_ep(
            ep: BaseModel,
            dropped_local_fields: set[str],
            dropped_target_ots: set[str],
        ) -> BaseModel:
            updates_ep: dict[str, Any] = {}
            if isinstance(ep, (AddCreateActionOp, AddUpdateActionOp, AddTransitionActionOp)) and dropped_local_fields:
                new_wf = [w for w in ep.write_fields if str(w).strip() not in dropped_local_fields]
                if len(new_wf) != len(ep.write_fields):
                    updates_ep["write_fields"] = new_wf
                new_gds = [
                    g
                    for g in ep.guards
                    if str(g.field).strip() not in dropped_local_fields
                    and str(g.link_field).strip() not in dropped_local_fields
                ]
                if len(new_gds) != len(ep.guards):
                    updates_ep["guards"] = new_gds
            if isinstance(ep, (AddCreateActionOp, AddUpdateActionOp, AddTransitionActionOp)):
                new_les = [
                    le
                    for le in ep.linked_effects
                    if str(le.link_field).strip() not in dropped_local_fields
                    and str(le.amount_field).strip() not in dropped_local_fields
                ]
                if len(new_les) != len(ep.linked_effects):
                    updates_ep["linked_effects"] = new_les
            _ = dropped_target_ots
            return ep.model_copy(update=updates_ep) if updates_ep else ep

        for raw_idx, parsed in enumerate(parsed_list):
            if isinstance(parsed, RemoveActionOp):
                target_act = _normalize_ascii_snake(parsed.action_name or parsed.name)
                if not target_act:
                    raise InvariantError(
                        "remove_action requires non-empty action_name",
                        code="INVALID_PARAMETER",
                    )
                found_idx = next(
                    (
                        i
                        for i, (_, ep) in enumerate(effective_entries)
                        if self._op_resolved_action_name(ep) == target_act
                    ),
                    None,
                )
                if found_idx is None:
                    if target_act in cascaded_actions:
                        removed_step_results[raw_idx] = {
                            "op_id": f"OP-{raw_idx + 1:03d}",
                            "op": "remove_action",
                            "action_name": target_act,
                            "object_type": "",
                            "removed_label_zh": target_act,
                            "already_cascaded": True,
                            "summary": f"业务动作「{target_act}」已随所属领域对象一并级联移除",
                        }
                        continue
                    raise InvariantError(
                        f"action {target_act!r} not found in workspace",
                        code="UNKNOWN_ACTION",
                    )
                orig_ridx, matched_ep = effective_entries[found_idx]
                if isinstance(matched_ep, AddFieldOp):
                    effective_entries[found_idx] = (
                        orig_ridx,
                        matched_ep.model_copy(update={"create_update_action": False}),
                    )
                    rem_lbl = f"设置{matched_ep.object_type}的{matched_ep.label_zh}"
                    rem_ot = matched_ep.object_type
                else:
                    effective_entries.pop(found_idx)
                    rem_lbl = str(getattr(matched_ep, "label_zh", "") or target_act)
                    rem_ot = str(getattr(matched_ep, "object_type", "") or "")
                cascaded_actions.add(target_act)
                removed_step_results[raw_idx] = {
                    "op_id": f"OP-{raw_idx + 1:03d}",
                    "op": "remove_action",
                    "action_name": target_act,
                    "object_type": rem_ot,
                    "removed_label_zh": rem_lbl,
                    "summary": f"移除冗余业务动作「{rem_lbl}」（{target_act}）",
                }
            elif isinstance(parsed, RemoveObjectTypeOp):
                target_ot = (parsed.name or parsed.object_type).strip()
                if not target_ot or target_ot == "WorkItem":
                    raise InvariantError(
                        f"invalid object_type {target_ot!r} for remove_object_type",
                        code="INVALID_PARAMETER",
                    )
                ot_entries = {
                    ep.name.strip(): ep
                    for _, ep in effective_entries
                    if isinstance(ep, AddObjectTypeOp)
                }
                if target_ot not in ot_entries:
                    if target_ot in cascaded_ots:
                        removed_step_results[raw_idx] = {
                            "op_id": f"OP-{raw_idx + 1:03d}",
                            "op": "remove_object_type",
                            "object_type": target_ot,
                            "already_cascaded": True,
                            "summary": f"领域对象「{target_ot}」已级联摘除",
                        }
                        continue
                    raise InvariantError(
                        f"object_type {target_ot!r} not found in workspace",
                        code="UNKNOWN_OBJECT_TYPE",
                    )
                to_drop_ots: set[str] = {target_ot}
                subtypes_found = [
                    ot_n
                    for ot_n, ot_ep in ot_entries.items()
                    if ot_n != target_ot and (ot_ep.extends or "").strip() == target_ot
                ]
                inbound_links = [
                    (
                        ep.object_type.strip(),
                        _normalize_clean_field_name(ep.field_name, ep.label_zh, {}),
                    )
                    for _, ep in effective_entries
                    if isinstance(ep, AddLinkOp)
                    and ep.object_type.strip() != target_ot
                    and ep.target_object_type.strip() == target_ot
                ]
                if not parsed.cascade and (subtypes_found or inbound_links):
                    raise InvariantError(
                        f"cannot remove {target_ot!r} without cascade=True; referenced by subtypes={subtypes_found}, links={inbound_links}",
                        code="CONCEPT_IN_USE",
                    )
                while True:
                    added_sub = False
                    for ot_n, ot_ep in ot_entries.items():
                        if ot_n not in to_drop_ots and (ot_ep.extends or "").strip() in to_drop_ots:
                            to_drop_ots.add(ot_n)
                            added_sub = True
                    if not added_sub:
                        break
                cascaded_ots.update(to_drop_ots)
                rem_ot_label = ot_entries[target_ot].label_zh.strip() or target_ot

                dropped_inbound_by_ot: dict[str, set[str]] = {}
                removed_acts_here: list[str] = []
                removed_links_here: list[str] = []
                next_entries: list[tuple[int, BaseModel]] = []
                for orig_i, ep in effective_entries:
                    if isinstance(ep, AddObjectTypeOp) and ep.name.strip() in to_drop_ots:
                        continue
                    if isinstance(ep, (AddFieldOp, SetFieldMaskingOp)) and ep.object_type.strip() in to_drop_ots:
                        r_act = self._op_resolved_action_name(ep)
                        if r_act:
                            cascaded_actions.add(r_act)
                            removed_acts_here.append(r_act)
                        continue
                    if isinstance(ep, AddLinkOp):
                        src_ot = ep.object_type.strip()
                        tgt_ot_l = ep.target_object_type.strip()
                        if src_ot in to_drop_ots:
                            continue
                        if tgt_ot_l in to_drop_ots:
                            lf_resolved = (
                                _normalize_x_field_name(ep.field_name, ep.label_zh, {})
                                if self.require_x_prefix
                                else _normalize_clean_field_name(ep.field_name, ep.label_zh, {})
                            )
                            dropped_inbound_by_ot.setdefault(src_ot, set()).add(lf_resolved)
                            removed_links_here.append(f"{src_ot}.{lf_resolved}")
                            continue
                    if isinstance(ep, (AddCreateActionOp, AddUpdateActionOp, AddTransitionActionOp)):
                        if ep.object_type.strip() in to_drop_ots:
                            r_act = self._op_resolved_action_name(ep)
                            if r_act:
                                cascaded_actions.add(r_act)
                                removed_acts_here.append(r_act)
                            continue
                    if isinstance(ep, SetDisplayLabelOp):
                        cat = ep.category
                        k_str = ep.key.strip()
                        if cat == "objects" and k_str in to_drop_ots:
                            continue
                        if cat == "fields" and "." in k_str and k_str.split(".", 1)[0] in to_drop_ots:
                            continue
                        if cat == "actions" and k_str in cascaded_actions:
                            continue
                    next_entries.append((orig_i, ep))

                if dropped_inbound_by_ot:
                    cleaned_entries: list[tuple[int, BaseModel]] = []
                    for orig_i, ep in next_entries:
                        ep_ot = str(getattr(ep, "object_type", "") or "").strip()
                        d_fields = dropped_inbound_by_ot.get(ep_ot)
                        if d_fields and isinstance(
                            ep, (AddCreateActionOp, AddUpdateActionOp, AddTransitionActionOp)
                        ):
                            ep = _strip_dropped_fields_from_action_ep(ep, d_fields, to_drop_ots)
                            if isinstance(ep, AddUpdateActionOp) and not ep.write_fields:
                                r_act = self._op_resolved_action_name(ep)
                                if r_act:
                                    cascaded_actions.add(r_act)
                                    removed_acts_here.append(r_act)
                                continue
                        cleaned_entries.append((orig_i, ep))
                    next_entries = cleaned_entries

                effective_entries = next_entries
                removed_step_results[raw_idx] = {
                    "op_id": f"OP-{raw_idx + 1:03d}",
                    "op": "remove_object_type",
                    "object_type": target_ot,
                    "removed_label_zh": rem_ot_label,
                    "cascaded_object_types": sorted(to_drop_ots),
                    "cascaded_actions": removed_acts_here,
                    "cascaded_inbound_links": removed_links_here,
                    "summary": f"摘除领域对象「{rem_ot_label}」（{target_ot}）及关联动作 {len(removed_acts_here)} 项、入向关联 {len(removed_links_here)} 项",
                }
            elif isinstance(parsed, RemoveRoleOp):
                target_role = _normalize_ascii_snake(parsed.name or parsed.role)
                if not target_role or target_role in ("admin", "system"):
                    raise InvariantError(
                        f"cannot remove reserved or empty role {target_role!r}",
                        code="INVALID_PARAMETER",
                    )
                role_idx = next(
                    (
                        i
                        for i, (_, ep) in enumerate(effective_entries)
                        if isinstance(ep, AddRoleOp) and _normalize_ascii_snake(ep.name) == target_role
                    ),
                    None,
                )
                if role_idx is None:
                    raise InvariantError(
                        f"role {target_role!r} not found in workspace",
                        code="UNKNOWN_ROLE",
                    )
                rem_role_ep = effective_entries[role_idx][1]
                rem_role_lbl = str(getattr(rem_role_ep, "label_zh", "") or target_role)
                if not parsed.cascade:
                    refs: list[str] = []
                    for _, ep in effective_entries:
                        if isinstance(ep, (AddCreateActionOp, AddUpdateActionOp, AddTransitionActionOp)):
                            if target_role in ep.allowed_roles or target_role in ep.allowed_external_roles:
                                refs.append(self._op_resolved_action_name(ep) or ep.label_zh)
                    if refs:
                        raise InvariantError(
                            f"cannot remove role {target_role!r} without cascade=True; referenced by {refs}",
                            code="CONCEPT_IN_USE",
                        )

                reassigned_admin_actions: list[str] = []
                next_r_entries: list[tuple[int, BaseModel]] = []
                for orig_i, ep in effective_entries:
                    if isinstance(ep, AddRoleOp):
                        if _normalize_ascii_snake(ep.name) == target_role:
                            continue
                        new_tgt = [r for r in ep.allowed_target_roles if _normalize_ascii_snake(r) != target_role]
                        new_del = [r for r in ep.allowed_delegate_roles if _normalize_ascii_snake(r) != target_role]
                        if new_tgt != ep.allowed_target_roles or new_del != ep.allowed_delegate_roles:
                            ep = ep.model_copy(
                                update={
                                    "allowed_target_roles": new_tgt,
                                    "allowed_delegate_roles": new_del,
                                }
                            )
                    elif isinstance(ep, AddFieldOp) and ep.masked_allowed_roles is not None:
                        new_m = [r for r in ep.masked_allowed_roles if _normalize_ascii_snake(r) != target_role]
                        if ep.masked_allowed_roles and not new_m:
                            new_m = ["admin"]
                        if new_m != ep.masked_allowed_roles:
                            ep = ep.model_copy(update={"masked_allowed_roles": new_m})
                    elif isinstance(ep, SetFieldMaskingOp):
                        new_m2 = [r for r in ep.allowed_roles if _normalize_ascii_snake(r) != target_role]
                        if ep.allowed_roles and not new_m2:
                            new_m2 = ["admin"]
                        if new_m2 != ep.allowed_roles:
                            ep = ep.model_copy(update={"allowed_roles": new_m2})
                    elif isinstance(ep, SetDisplayLabelOp) and ep.category == "roles" and ep.key.strip() == target_role:
                        continue
                    elif isinstance(ep, SetRoleSopOp) and _normalize_ascii_snake(ep.role) == target_role:
                        continue
                    elif isinstance(ep, (AddCreateActionOp, AddUpdateActionOp, AddTransitionActionOp)):
                        upd_a: dict[str, Any] = {}
                        if ep.allowed_roles:
                            filt_r = [r for r in ep.allowed_roles if _normalize_ascii_snake(r) != target_role]
                            if not filt_r:
                                filt_r = ["admin"]
                                reassigned_admin_actions.append(self._op_resolved_action_name(ep) or ep.label_zh)
                            if filt_r != ep.allowed_roles:
                                upd_a["allowed_roles"] = filt_r
                        if ep.allowed_external_roles:
                            filt_er = [r for r in ep.allowed_external_roles if _normalize_ascii_snake(r) != target_role]
                            if filt_er != ep.allowed_external_roles:
                                upd_a["allowed_external_roles"] = filt_er
                        if isinstance(ep, (AddUpdateActionOp, AddTransitionActionOp)) and ep.guards:
                            new_gds_r = [
                                g.model_copy(
                                    update={
                                        "bypass_roles": [
                                            br for br in g.bypass_roles if _normalize_ascii_snake(br) != target_role
                                        ]
                                    }
                                )
                                if g.bypass_roles and any(_normalize_ascii_snake(br) == target_role for br in g.bypass_roles)
                                else g
                                for g in ep.guards
                            ]
                            if new_gds_r != ep.guards:
                                upd_a["guards"] = new_gds_r
                        if upd_a:
                            ep = ep.model_copy(update=upd_a)
                    next_r_entries.append((orig_i, ep))

                effective_entries = next_r_entries
                removed_step_results[raw_idx] = {
                    "op_id": f"OP-{raw_idx + 1:03d}",
                    "op": "remove_role",
                    "role": target_role,
                    "removed_label_zh": rem_role_lbl,
                    "orphaned_actions_reassigned_to_admin": reassigned_admin_actions,
                    "summary": f"摘除岗位角色「{rem_role_lbl}」（{target_role}）并同步清理权限与白名单引用",
                }
            elif isinstance(parsed, (RemoveFieldOp, RemoveLinkOp)):
                target_ot_f = parsed.object_type.strip()
                raw_fname = (parsed.field_name or parsed.field or parsed.name).strip()
                target_fn = (
                    _normalize_x_field_name(raw_fname, raw_fname, {})
                    if self.require_x_prefix
                    else _normalize_clean_field_name(raw_fname, raw_fname, {})
                )
                if not target_ot_f or not target_fn:
                    raise InvariantError(
                        f"{parsed.op} requires non-empty object_type and field_name",
                        code="INVALID_PARAMETER",
                    )
                ot_ep_match = next(
                    (
                        ep
                        for _, ep in effective_entries
                        if isinstance(ep, AddObjectTypeOp) and ep.name.strip() == target_ot_f
                    ),
                    None,
                )
                if ot_ep_match is not None:
                    pk_cand = _normalize_clean_field_name(ot_ep_match.primary_key or "id", "id", {})
                    if target_fn == pk_cand or (target_fn == "status" and ot_ep_match.transitions):
                        raise InvariantError(
                            f"cannot remove primary key or active FSM status field {target_ot_f}.{target_fn}",
                            code="INVALID_PARAMETER",
                        )

                removed_any_fld = False
                next_f_entries: list[tuple[int, BaseModel]] = []
                for orig_i, ep in effective_entries:
                    if isinstance(ep, AddObjectTypeOp) and ep.name.strip() == target_ot_f:
                        kept_flds = [
                            f
                            for f in ep.fields
                            if (
                                _normalize_x_field_name(f.name, f.label_zh or f.name, {})
                                if self.require_x_prefix
                                else _normalize_clean_field_name(f.name, f.label_zh or f.name, {})
                            )
                            != target_fn
                        ]
                        kept_sec = [s for s in ep.security_tag_fields if s.strip() != target_fn]
                        if len(kept_flds) != len(ep.fields):
                            removed_any_fld = True
                        if len(kept_flds) != len(ep.fields) or kept_sec != ep.security_tag_fields:
                            ep = ep.model_copy(
                                update={"fields": kept_flds, "security_tag_fields": kept_sec}
                            )
                    elif isinstance(ep, AddFieldOp) and ep.object_type.strip() == target_ot_f:
                        fn_e = (
                            _normalize_x_field_name(ep.field_name, ep.label_zh, {})
                            if self.require_x_prefix
                            else _normalize_clean_field_name(ep.field_name, ep.label_zh, {})
                        )
                        if fn_e == target_fn:
                            removed_any_fld = True
                            r_act = self._op_resolved_action_name(ep)
                            if r_act:
                                cascaded_actions.add(r_act)
                            continue
                    elif isinstance(ep, AddLinkOp) and ep.object_type.strip() == target_ot_f:
                        fn_l = (
                            _normalize_x_field_name(ep.field_name, ep.label_zh, {})
                            if self.require_x_prefix
                            else _normalize_clean_field_name(ep.field_name, ep.label_zh, {})
                        )
                        if fn_l == target_fn:
                            removed_any_fld = True
                            continue
                    elif isinstance(ep, SetFieldMaskingOp) and ep.object_type.strip() == target_ot_f:
                        if ep.field_name.strip() == target_fn:
                            continue
                    elif isinstance(ep, SetDisplayLabelOp) and ep.category == "fields":
                        if ep.key.strip() in (target_fn, f"{target_ot_f}.{target_fn}"):
                            continue
                    elif isinstance(ep, (AddCreateActionOp, AddUpdateActionOp, AddTransitionActionOp)):
                        if ep.object_type.strip() == target_ot_f:
                            ep = _strip_dropped_fields_from_action_ep(ep, {target_fn}, set())
                            if isinstance(ep, AddUpdateActionOp) and not ep.write_fields:
                                r_act = self._op_resolved_action_name(ep)
                                if r_act:
                                    cascaded_actions.add(r_act)
                                continue
                        elif any(le.target_field.strip() == target_fn for le in ep.linked_effects):
                            ep = ep.model_copy(
                                update={
                                    "linked_effects": [
                                        le for le in ep.linked_effects if le.target_field.strip() != target_fn
                                    ]
                                }
                            )
                    next_f_entries.append((orig_i, ep))

                if not removed_any_fld and target_ot_f not in cascaded_ots:
                    raise InvariantError(
                        f"field or link {target_ot_f}.{target_fn} not found in workspace",
                        code="UNKNOWN_FIELD",
                    )
                effective_entries = next_f_entries
                removed_step_results[raw_idx] = {
                    "op_id": f"OP-{raw_idx + 1:03d}",
                    "op": parsed.op,
                    "object_type": target_ot_f,
                    "field_name": target_fn,
                    "summary": f"从「{target_ot_f}」摘除属性/关联「{target_fn}」并清理相关门禁与写字段引用",
                }
            elif isinstance(parsed, RemoveScopedViewOp):
                target_view = _normalize_ascii_snake(parsed.name or parsed.view_name)
                if not target_view:
                    raise InvariantError(
                        "remove_view requires non-empty name",
                        code="INVALID_PARAMETER",
                    )
                matched_views = [
                    i
                    for i, (_, ep) in enumerate(effective_entries)
                    if isinstance(ep, AddScopedViewOp) and _normalize_ascii_snake(ep.name) == target_view
                ]
                if not matched_views:
                    raise InvariantError(
                        f"view {target_view!r} not found in workspace",
                        code="INVALID_PARAMETER",
                    )
                next_v_entries: list[tuple[int, BaseModel]] = []
                for orig_i, ep in effective_entries:
                    if isinstance(ep, AddScopedViewOp) and _normalize_ascii_snake(ep.name) == target_view:
                        continue
                    if isinstance(ep, AddRoleOp) and _normalize_ascii_snake(ep.disclosure_view) == target_view:
                        ep = ep.model_copy(update={"disclosure_view": ""})
                    next_v_entries.append((orig_i, ep))
                effective_entries = next_v_entries
                removed_step_results[raw_idx] = {
                    "op_id": f"OP-{raw_idx + 1:03d}",
                    "op": "remove_view",
                    "name": target_view,
                    "summary": f"移除受控视图「{target_view}」",
                }
            elif isinstance(parsed, AddRoleOp) and parsed.replace:
                target_rname = _normalize_ascii_snake(parsed.name)
                found_r_idx = next(
                    (
                        i
                        for i, (_, ep) in enumerate(effective_entries)
                        if isinstance(ep, AddRoleOp) and _normalize_ascii_snake(ep.name) == target_rname
                    ),
                    None,
                )
                if found_r_idx is not None:
                    _, prev_r_ep = effective_entries[found_r_idx]
                    raw_keys = set(ops[raw_idx].keys()) if isinstance(ops[raw_idx], Mapping) else set()
                    inherit_r_updates: dict[str, Any] = {}
                    if not parsed.label_zh.strip() and prev_r_ep.label_zh.strip():
                        inherit_r_updates["label_zh"] = prev_r_ep.label_zh
                    for inh_attr in (
                        "description",
                        "kind",
                        "accepts_external",
                        "allowed_target_roles",
                        "allowed_delegate_roles",
                        "disclosure_view",
                        "sop",
                    ):
                        if inh_attr not in raw_keys:
                            inherit_r_updates[inh_attr] = copy.deepcopy(getattr(prev_r_ep, inh_attr))
                    merged_role = (
                        parsed.model_copy(update=inherit_r_updates) if inherit_r_updates else parsed
                    )
                    effective_entries[found_r_idx] = (raw_idx, merged_role)
                    if "sop" in raw_keys:
                        effective_entries = [
                            (oi, ep)
                            for oi, ep in effective_entries
                            if not (isinstance(ep, SetRoleSopOp) and _normalize_ascii_snake(ep.role) == target_rname)
                        ]
                else:
                    effective_entries.append((raw_idx, parsed))
            elif isinstance(parsed, SetRoleSopOp):
                target_rname_s = _normalize_ascii_snake(parsed.role)
                found_sop_idx = next(
                    (
                        i
                        for i, (_, ep) in enumerate(effective_entries)
                        if isinstance(ep, SetRoleSopOp) and _normalize_ascii_snake(ep.role) == target_rname_s
                    ),
                    None,
                )
                if found_sop_idx is not None:
                    effective_entries[found_sop_idx] = (raw_idx, parsed)
                else:
                    effective_entries.append((raw_idx, parsed))
            elif isinstance(parsed, AddScopedViewOp) and parsed.replace:
                target_vname = _normalize_ascii_snake(parsed.name)
                found_v_idx = next(
                    (
                        i
                        for i, (_, ep) in enumerate(effective_entries)
                        if isinstance(ep, AddScopedViewOp) and _normalize_ascii_snake(ep.name) == target_vname
                    ),
                    None,
                )
                if found_v_idx is not None:
                    effective_entries.pop(found_v_idx)
                effective_entries.append((raw_idx, parsed))
            elif isinstance(parsed, AddValueTypeOp) and parsed.replace:
                target_vt = parsed.name.strip()
                found_vt_idx = next(
                    (
                        i
                        for i, (_, ep) in enumerate(effective_entries)
                        if isinstance(ep, AddValueTypeOp) and ep.name.strip() == target_vt
                    ),
                    None,
                )
                if found_vt_idx is not None:
                    _, prev_vt_ep = effective_entries[found_vt_idx]
                    raw_keys = set(ops[raw_idx].keys()) if isinstance(ops[raw_idx], Mapping) else set()
                    vt_updates: dict[str, Any] = {}
                    if not parsed.label_zh.strip() and prev_vt_ep.label_zh.strip():
                        vt_updates["label_zh"] = prev_vt_ep.label_zh
                    for inh_attr in ("description", "fields"):
                        if inh_attr not in raw_keys:
                            vt_updates[inh_attr] = copy.deepcopy(getattr(prev_vt_ep, inh_attr))
                    merged_vt = parsed.model_copy(update=vt_updates) if vt_updates else parsed
                    effective_entries[found_vt_idx] = (raw_idx, merged_vt)
                else:
                    effective_entries.append((raw_idx, parsed))
            elif isinstance(parsed, AddObjectTypeOp) and parsed.replace:
                target_ot = parsed.name.strip()
                found_idx = next(
                    (
                        i
                        for i, (_, ep) in enumerate(effective_entries)
                        if isinstance(ep, AddObjectTypeOp) and ep.name.strip() == target_ot
                    ),
                    None,
                )
                if found_idx is not None:
                    _, prev_ot_ep = effective_entries[found_idx]
                    raw_keys = set(ops[raw_idx].keys()) if isinstance(ops[raw_idx], Mapping) else set()
                    inherit_updates: dict[str, Any] = {}
                    if not parsed.label_zh.strip() and prev_ot_ep.label_zh.strip():
                        inherit_updates["label_zh"] = prev_ot_ep.label_zh
                    for inh_attr in (
                        "description",
                        "primary_key",
                        "extends",
                        "aggregate_root",
                        "security_tag_fields",
                        "fields",
                        "initial_statuses",
                        "transitions",
                    ):
                        if inh_attr not in raw_keys:
                            inherit_updates[inh_attr] = copy.deepcopy(getattr(prev_ot_ep, inh_attr))
                    if "security_tag_fields" in inherit_updates and inherit_updates["security_tag_fields"]:
                        kept_field_names = {
                            (
                                _normalize_x_field_name(f.name, f.label_zh or f.name, {})
                                if self.require_x_prefix
                                else _normalize_clean_field_name(f.name, f.label_zh or f.name, {})
                            )
                            for f in inherit_updates.get("fields", parsed.fields)
                        }
                        moved_links = {
                            (
                                _normalize_x_field_name(ep.field_name, ep.label_zh, {})
                                if self.require_x_prefix
                                else _normalize_clean_field_name(ep.field_name, ep.label_zh, {})
                            )
                            for _, ep in effective_entries
                            if isinstance(ep, AddLinkOp) and ep.object_type.strip() == target_ot
                        }
                        inherit_updates["security_tag_fields"] = [
                            sf
                            for sf in inherit_updates["security_tag_fields"]
                            if sf in kept_field_names or sf not in moved_links
                        ]
                    explicitly_stateless_rep = (
                        parsed.transitions is not None
                        and len(parsed.transitions) == 0
                        and not [str(s).strip() for s in (parsed.initial_statuses or []) if str(s).strip()]
                    )
                    if explicitly_stateless_rep and "fields" in inherit_updates:
                        inherit_updates["fields"] = [
                            f for f in inherit_updates["fields"] if str(f.name).strip() != "status"
                        ]
                    merged_ot = (
                        parsed.model_copy(update=inherit_updates) if inherit_updates else parsed
                    )
                    effective_entries[found_idx] = (raw_idx, merged_ot)
                else:
                    effective_entries.append((raw_idx, parsed))
            elif isinstance(parsed, AddFieldOp) and parsed.replace:
                target_ot_f = parsed.object_type.strip()
                label_zh_f = parsed.label_zh.strip()
                if not label_zh_f:
                    raise InvariantError("label_zh must not be empty", code="INVALID_PARAMETER")
                raw_fn = parsed.field_name or label_zh_f
                target_fn = (
                    _normalize_x_field_name(raw_fn, label_zh_f, {})
                    if self.require_x_prefix
                    else _normalize_clean_field_name(raw_fn, label_zh_f, {})
                )
                if not target_ot_f or not target_fn:
                    raise InvariantError("add_field requires non-empty object_type and field_name", code="INVALID_PARAMETER")
                ot_ep_match = next(
                    (
                        ep
                        for _, ep in effective_entries
                        if isinstance(ep, AddObjectTypeOp) and ep.name.strip() == target_ot_f
                    ),
                    None,
                )
                if ot_ep_match is not None:
                    pk_cand = _normalize_clean_field_name(ot_ep_match.primary_key or "id", "id", {})
                    if target_fn == pk_cand or (target_fn == "status" and ot_ep_match.transitions):
                        raise InvariantError(
                            f"cannot replace primary key or active FSM status field {target_ot_f}.{target_fn}",
                            code="INVALID_PARAMETER",
                        )
                updated_inline = False
                inline_ot_zh = target_ot_f
                inline_pk = "id"
                next_af_entries: list[tuple[int, BaseModel]] = []
                replaced_extra_idx: int | None = None
                for i_pos, (orig_i, ep) in enumerate(effective_entries):
                    if isinstance(ep, SetDisplayLabelOp) and ep.category == "fields" and ep.key.strip() in (target_fn, f"{target_ot_f}.{target_fn}"):
                        continue
                    if isinstance(ep, AddObjectTypeOp) and ep.name.strip() == target_ot_f:
                        inline_ot_zh = ep.label_zh.strip() or target_ot_f
                        inline_pk = _normalize_clean_field_name(ep.primary_key or "id", "id", {})
                        new_fields: list[ObjectFieldDecl] = []
                        for f in ep.fields:
                            fn_cur = (
                                _normalize_x_field_name(f.name, f.label_zh or f.name, {})
                                if self.require_x_prefix
                                else _normalize_clean_field_name(f.name, f.label_zh or f.name, {})
                            )
                            if fn_cur == target_fn:
                                updated_inline = True
                                decl_kw: dict[str, Any] = {
                                    "name": target_fn,
                                    "label_zh": label_zh_f,
                                    "field_type": parsed.field_type,
                                    "actor_role": parsed.actor_role,
                                    "required": parsed.required,
                                    "non_negative": parsed.non_negative,
                                }
                                if "default" in parsed.model_fields_set:
                                    decl_kw["default"] = parsed.default
                                new_fields.append(ObjectFieldDecl(**decl_kw))
                            else:
                                new_fields.append(f)
                        if updated_inline:
                            ep = ep.model_copy(update={"fields": new_fields})
                    elif isinstance(ep, (AddFieldOp, AddLinkOp)) and ep.object_type.strip() == target_ot_f:
                        fn_cur = (
                            _normalize_x_field_name(ep.field_name, ep.label_zh, {})
                            if self.require_x_prefix
                            else _normalize_clean_field_name(ep.field_name, ep.label_zh, {})
                        )
                        if fn_cur == target_fn:
                            if not updated_inline and replaced_extra_idx is None:
                                replaced_extra_idx = len(next_af_entries)
                                next_af_entries.append((raw_idx, parsed.model_copy(update={"field_name": target_fn})))
                            continue
                    next_af_entries.append((orig_i, ep))
                if updated_inline:
                    if parsed.masked_allowed_roles is not None:
                        next_af_entries = [
                            (oi, ep)
                            for oi, ep in next_af_entries
                            if not (isinstance(ep, SetFieldMaskingOp) and ep.object_type.strip() == target_ot_f and ep.field_name.strip() == target_fn)
                        ]
                        next_af_entries.append(
                            (-1 - raw_idx, SetFieldMaskingOp(object_type=target_ot_f, field_name=target_fn, allowed_roles=list(parsed.masked_allowed_roles)))
                        )
                    removed_step_results[raw_idx] = {
                        "op_id": f"OP-{raw_idx + 1:03d}",
                        "op": "add_field",
                        "object_type": target_ot_f,
                        "object_label_zh": inline_ot_zh,
                        "field_name": target_fn,
                        "label_zh": label_zh_f,
                        "field_type": parsed.field_type,
                        "actor_role": parsed.actor_role,
                        "required": bool(parsed.required) if parsed.required is not None else ("default" not in parsed.model_fields_set),
                        "default": parsed.default if "default" in parsed.model_fields_set else None,
                        "non_negative": bool(parsed.non_negative),
                        "masked_allowed_roles": list(parsed.masked_allowed_roles) if parsed.masked_allowed_roles is not None else None,
                        "create_update_action": False,
                        "generated_action": None,
                        "generated_action_label_zh": None,
                        "primary_key": inline_pk,
                        "replaced": True,
                        "summary": f"{inline_ot_zh}（{target_ot_f}）· 更新字段「{label_zh_f}」（{target_fn}）",
                    }
                elif replaced_extra_idx is None:
                    next_af_entries.append((raw_idx, parsed.model_copy(update={"field_name": target_fn})))
                effective_entries = next_af_entries
            elif isinstance(parsed, AddLinkOp) and parsed.replace:
                target_ot_l = parsed.object_type.strip()
                label_zh_l = parsed.label_zh.strip()
                if not label_zh_l:
                    raise InvariantError("label_zh must not be empty", code="INVALID_PARAMETER")
                raw_fn_l = parsed.field_name or label_zh_l
                target_fn_l = (
                    _normalize_x_field_name(raw_fn_l, label_zh_l, {})
                    if self.require_x_prefix
                    else _normalize_clean_field_name(raw_fn_l, label_zh_l, {})
                )
                if not target_ot_l or not target_fn_l:
                    raise InvariantError("add_link requires non-empty object_type and field_name", code="INVALID_PARAMETER")
                ot_ep_l = next(
                    (
                        ep
                        for _, ep in effective_entries
                        if isinstance(ep, AddObjectTypeOp) and ep.name.strip() == target_ot_l
                    ),
                    None,
                )
                if ot_ep_l is not None:
                    pk_cand_l = _normalize_clean_field_name(ot_ep_l.primary_key or "id", "id", {})
                    if target_fn_l == pk_cand_l or (target_fn_l == "status" and ot_ep_l.transitions):
                        raise InvariantError(
                            f"cannot replace primary key or active FSM status field {target_ot_l}.{target_fn_l}",
                            code="INVALID_PARAMETER",
                        )
                raw_keys_l = set(ops[raw_idx].keys()) if isinstance(ops[raw_idx], Mapping) else set()
                was_sec_tag = False
                next_al_entries: list[tuple[int, BaseModel]] = []
                for orig_i, ep in effective_entries:
                    if isinstance(ep, SetDisplayLabelOp) and ep.category == "fields" and ep.key.strip() in (target_fn_l, f"{target_ot_l}.{target_fn_l}"):
                        continue
                    if isinstance(ep, AddObjectTypeOp) and ep.name.strip() == target_ot_l:
                        kept_flds = [
                            f
                            for f in ep.fields
                            if (
                                _normalize_x_field_name(f.name, f.label_zh or f.name, {})
                                if self.require_x_prefix
                                else _normalize_clean_field_name(f.name, f.label_zh or f.name, {})
                            )
                            != target_fn_l
                        ]
                        if target_fn_l in ep.security_tag_fields:
                            was_sec_tag = True
                        kept_sec = [s for s in ep.security_tag_fields if s.strip() != target_fn_l]
                        if len(kept_flds) != len(ep.fields) or kept_sec != ep.security_tag_fields:
                            ep = ep.model_copy(update={"fields": kept_flds, "security_tag_fields": kept_sec})
                    elif isinstance(ep, (AddFieldOp, AddLinkOp)) and ep.object_type.strip() == target_ot_l:
                        fn_cur_l = (
                            _normalize_x_field_name(ep.field_name, ep.label_zh, {})
                            if self.require_x_prefix
                            else _normalize_clean_field_name(ep.field_name, ep.label_zh, {})
                        )
                        if fn_cur_l == target_fn_l:
                            if isinstance(ep, AddLinkOp) and ep.is_security_tag:
                                was_sec_tag = True
                            continue
                    next_al_entries.append((orig_i, ep))
                eff_link_parsed = (
                    parsed.model_copy(update={"field_name": target_fn_l, "is_security_tag": True})
                    if (was_sec_tag and "is_security_tag" not in raw_keys_l)
                    else parsed.model_copy(update={"field_name": target_fn_l})
                )
                next_al_entries.append((raw_idx, eff_link_parsed))
                effective_entries = next_al_entries
            elif (
                isinstance(parsed, (AddCreateActionOp, AddUpdateActionOp, AddTransitionActionOp))
                and parsed.replace
            ):
                if isinstance(parsed, AddTransitionActionOp) and not parsed.action_name.strip():
                    p_lbl = parsed.label_zh.strip()
                    p_from = [str(s).strip() for s in parsed.from_statuses if str(s).strip()]
                    p_to = parsed.to_status.strip()
                    cand_matches = [
                        (i, ep)
                        for i, (_, ep) in enumerate(effective_entries)
                        if isinstance(ep, AddTransitionActionOp)
                        and ep.object_type.strip() == parsed.object_type.strip()
                    ]
                    by_lbl = [m for m in cand_matches if p_lbl and m[1].label_zh.strip() == p_lbl]
                    by_edge = [
                        m
                        for m in cand_matches
                        if [str(s).strip() for s in m[1].from_statuses if str(s).strip()] == p_from
                        and m[1].to_status.strip() == p_to
                    ]
                    chosen = by_lbl[0] if len(by_lbl) == 1 else (by_edge[0] if len(by_edge) == 1 else None)
                    if chosen is not None:
                        inh_aname = self._op_resolved_action_name(chosen[1]) or f"transition_{_pascal_to_snake(parsed.object_type)}_{chosen[0] + 1}"
                        parsed = parsed.model_copy(
                            update={
                                "action_name": inh_aname,
                                **({"label_zh": chosen[1].label_zh} if not p_lbl else {}),
                            }
                        )
                        found_idx: int | None = chosen[0]
                    else:
                        found_idx = None
                elif isinstance(parsed, AddUpdateActionOp) and not parsed.action_name.strip():
                    p_lbl = parsed.label_zh.strip()
                    cand_upd = [
                        (i, ep)
                        for i, (_, ep) in enumerate(effective_entries)
                        if isinstance(ep, AddUpdateActionOp)
                        and ep.object_type.strip() == parsed.object_type.strip()
                    ]
                    by_lbl_u = [m for m in cand_upd if p_lbl and m[1].label_zh.strip() == p_lbl]
                    chosen_u = by_lbl_u[0] if len(by_lbl_u) == 1 else (cand_upd[0] if len(cand_upd) == 1 else None)
                    if chosen_u is not None:
                        inh_uname = self._op_resolved_action_name(chosen_u[1])
                        parsed = parsed.model_copy(
                            update={
                                "action_name": inh_uname,
                                **({"label_zh": chosen_u[1].label_zh} if not p_lbl else {}),
                            }
                        )
                        found_idx = chosen_u[0]
                    else:
                        found_idx = None
                else:
                    target_act = self._op_resolved_action_name(parsed)
                    found_idx = next(
                        (
                            i
                            for i, (_, ep) in enumerate(effective_entries)
                            if target_act and self._op_resolved_action_name(ep) == target_act
                        ),
                        None,
                    )
                if found_idx is not None:
                    orig_ridx, matched_ep = effective_entries[found_idx]
                    if isinstance(matched_ep, AddFieldOp):
                        effective_entries[found_idx] = (
                            orig_ridx,
                            matched_ep.model_copy(update={"create_update_action": False}),
                        )
                    else:
                        effective_entries.pop(found_idx)
                effective_entries.append((raw_idx, parsed))
            else:
                effective_entries.append((raw_idx, parsed))

        if not effective_entries and not eff_custom_logic:
            restored = OntologySpec(
                read_only_source=self.base_spec.read_only_source,
                extends=(self.base_spec,),
            )
            restored.display = copy.deepcopy(self._base_display)
            existing_disjoint = tuple(getattr(self.base_spec, "__disjoint_types__", ()) or ())
            if existing_disjoint:
                setattr(restored, "__disjoint_types__", existing_disjoint)
            if self.mode == "greenfield" and self.include_work_item_primitives:
                register_work_item_primitives(restored)
            return restored, [], dict(removed_step_results), CustomLogicOverlayProxy(OverlayBuilder(self.base_spec))

        ov = OverlayBuilder(
            self.base_spec,
            overlay_id=self.model_id or "builder_live_overlay",
            require_x_prefix=self.require_x_prefix,
        )
        last_schema_pos: dict[str, int] = {}
        for pos, (_ridx, ep) in enumerate(effective_entries):
            if isinstance(ep, (AddFieldOp, AddLinkOp)):
                last_schema_pos[ep.object_type.strip()] = pos
        ordered_entries: list[tuple[int, int, BaseModel]] = []
        deferred_creates: dict[int, list[tuple[int, int, BaseModel]]] = {}
        deferred_views: list[tuple[int, int, BaseModel]] = []
        for pos, (ridx, ep) in enumerate(effective_entries):
            if isinstance(ep, AddScopedViewOp):
                deferred_views.append((pos, ridx, ep))
                continue
            if isinstance(
                ep,
                (AddCreateActionOp, AddUpdateActionOp, AddTransitionActionOp, SetFieldMaskingOp),
            ):
                target_pos = last_schema_pos.get(ep.object_type.strip(), -1)
                if target_pos > pos:
                    deferred_creates.setdefault(target_pos, []).append((pos, ridx, ep))
                    continue
            ordered_entries.append((pos, ridx, ep))
            if pos in deferred_creates:
                ordered_entries.extend(deferred_creates.pop(pos))
        ordered_entries.extend(deferred_views)

        added_schema_fields_by_ot: dict[str, list[tuple[int, str]]] = {}
        normalized_ops: list[dict[str, Any]] = []
        step_by_raw_idx: dict[int, dict[str, Any]] = dict(removed_step_results)
        for idx, (orig_pos, orig_raw_idx, parsed) in enumerate(ordered_entries):
            eff_parsed = parsed
            if isinstance(parsed, AddCreateActionOp) and parsed.write_fields:
                ot_key = parsed.object_type.strip()
                existing_wf = {str(w).strip() for w in parsed.write_fields if str(w).strip()}
                post_added = list(
                    dict.fromkeys(
                        fn
                        for f_pos, fn in added_schema_fields_by_ot.get(ot_key, ())
                        if f_pos > orig_pos and fn not in existing_wf
                    )
                )
                if post_added:
                    eff_parsed = parsed.model_copy(
                        update={"write_fields": [*parsed.write_fields, *post_added]}
                    )
            norm = self._apply_one_to_builder(ov, eff_parsed, idx)
            if isinstance(parsed, (AddFieldOp, AddLinkOp)):
                resolved_fn = str(norm.get("field_name") or "").strip()
                if resolved_fn:
                    added_schema_fields_by_ot.setdefault(
                        parsed.object_type.strip(), []
                    ).append((orig_pos, resolved_fn))
            if getattr(parsed, "replace", False):
                norm["replaced"] = True
            normalized_ops.append(norm)
            step_by_raw_idx[orig_raw_idx] = norm
        cl_proxy = _execute_custom_logic_overlay(ov, eff_custom_logic)
        candidate = ov.build()
        # Bind any deferred external role disclosure_view & internal role sop declarations after ov.build()
        for norm in normalized_ops:
            op_name = norm.get("op")
            if op_name == "add_role":
                dv = str(norm.get("disclosure_view") or "").strip()
                sop_v = str(norm.get("sop") or "").strip()
                rname = str(norm.get("name") or "").strip()
                if rname in candidate.roles:
                    upd_r: dict[str, Any] = {}
                    if dv and candidate.roles[rname].disclosure_view != dv:
                        upd_r["disclosure_view"] = dv
                    if sop_v and candidate.roles[rname].sop != sop_v:
                        upd_r["sop"] = sop_v
                    if upd_r:
                        try:
                            candidate.add_role(candidate.roles[rname].model_copy(update=upd_r))
                        except ValueError as exc:
                            raise InvariantError(str(exc), code="INVALID_PARAMETER") from exc
            elif op_name == "set_role_sop":
                rname = str(norm.get("role") or "").strip()
                sop_v = str(norm.get("sop") or "").strip()
                if rname in candidate.roles and candidate.roles[rname].sop != sop_v:
                    candidate.roles[rname] = candidate.roles[rname].model_copy(update={"sop": sop_v})
        ext_roles = {r for r, rd in candidate.roles.items() if rd.kind == "external"}
        win_roles = {
            r for r, rd in candidate.roles.items() if rd.kind == "internal" and rd.accepts_external
        }
        base_act_names = set(self.base_spec.actions.keys())
        overlay_act_names = [an for an in candidate.actions if an not in base_act_names]
        has_window_owned_action = bool(
            ext_roles
            and win_roles
            and any(
                bool(set(candidate.actions[an].allowed_roles) & win_roles)
                for an in overlay_act_names
                if candidate.actions[an].allowed_roles
            )
        )
        if has_window_owned_action:
            for norm in normalized_ops:
                act_n = str(norm.get("action_name") or norm.get("update_action") or "").strip()
                if not act_n or act_n not in candidate.actions:
                    continue
                if norm.get("explicit_allow_external_origin") is not None:
                    continue
                if act_n in cl_proxy.explicit_allow_ext_actions:
                    continue
                act_def = candidate.actions[act_n]
                if (
                    act_def.allowed_roles
                    and not (set(act_def.allowed_roles) & win_roles)
                    and not act_def.allowed_external_roles
                ):
                    candidate.actions[act_n] = act_def.model_copy(
                        update={"allow_external_origin": False}
                    )
                    norm["allow_external_origin"] = False
            for c_act in cl_proxy.registered_actions:
                if c_act in cl_proxy.explicit_allow_ext_actions or c_act not in candidate.actions:
                    continue
                c_def = candidate.actions[c_act]
                if (
                    c_def.allowed_roles
                    and not (set(c_def.allowed_roles) & win_roles)
                    and not c_def.allowed_external_roles
                ):
                    candidate.actions[c_act] = c_def.model_copy(
                        update={"allow_external_origin": False}
                    )
        if self.mode == "greenfield" and self.include_work_item_primitives:
            register_work_item_primitives(candidate)
        return candidate, normalized_ops, step_by_raw_idx, cl_proxy

    @staticmethod
    def prune_dropped_fields(
        rt: Any,
        prev_spec: OntologySpec,
        new_spec: OntologySpec,
    ) -> None:
        """Purge dropped ObjectTypes/links/registry rows and strip retracted fields from stored M0 objects."""
        if rt is None:
            return
        dropped_ots = set(prev_spec.object_types.keys()) - set(new_spec.object_types.keys())
        dropped_props = set(prev_spec.object_properties.keys()) - set(new_spec.object_properties.keys())
        dropped_acts = set(prev_spec.actions.keys()) - set(new_spec.actions.keys())
        dropped_fns = set(prev_spec.functions.keys()) - set(new_spec.functions.keys())
        dropped_roles = set(prev_spec.roles.keys()) - set(new_spec.roles.keys())

        if dropped_ots or dropped_props or dropped_acts or dropped_fns or dropped_roles:
            try:
                with rt._write_gate() as conn:
                    if hasattr(conn, "execute"):
                        for dot in sorted(dropped_ots):
                            conn.execute("DELETE FROM ontology_objects WHERE object_type = ?", (dot,))
                            conn.execute(
                                "DELETE FROM ontology_links WHERE source_type = ? OR target_type = ?",
                                (dot, dot),
                            )
                            conn.execute("DELETE FROM ontology_overlay WHERE object_type = ?", (dot,))
                            conn.execute(
                                "DELETE FROM ontology_registry WHERE kind = 'object_type' AND name = ?",
                                (dot,),
                            )
                        for dprop in sorted(dropped_props):
                            conn.execute("DELETE FROM ontology_links WHERE link_type = ?", (dprop,))
                            conn.execute(
                                "DELETE FROM ontology_registry WHERE kind = 'object_property' AND name = ?",
                                (dprop,),
                            )
                        for dact in sorted(dropped_acts):
                            conn.execute(
                                "DELETE FROM ontology_registry WHERE kind = 'action' AND name = ?",
                                (dact,),
                            )
                        for dfn in sorted(dropped_fns):
                            conn.execute(
                                "DELETE FROM ontology_registry WHERE kind = 'function' AND name = ?",
                                (dfn,),
                            )
                        if (dropped_roles or dropped_ots) and "WorkItem" in new_spec.object_types:
                            wi_rows = conn.execute(
                                "SELECT object_id, properties_json FROM ontology_objects WHERE object_type = 'WorkItem'"
                            ).fetchall()
                            for wi_oid, wi_pjson in wi_rows:
                                try:
                                    wi_p = json.loads(wi_pjson or "{}")
                                except Exception:
                                    continue
                                if (
                                    str(wi_p.get("assignee_role") or "") in dropped_roles
                                    or str(wi_p.get("target_object_type") or "") in dropped_ots
                                ):
                                    conn.execute(
                                        "DELETE FROM ontology_objects WHERE object_type = 'WorkItem' AND object_id = ?",
                                        (str(wi_oid),),
                                    )
            except Exception:
                pass

        for ot_name, new_cls in new_spec.object_types.items():
            prev_cls = prev_spec.object_types.get(ot_name)
            if prev_cls is None:
                continue
            dropped = set(prev_cls.model_fields.keys()) - set(new_cls.model_fields.keys())
            prev_def_ot = prev_spec.get_object_type_def(ot_name)
            new_def_ot = new_spec.get_object_type_def(ot_name)
            prev_sec = set(prev_def_ot.security_tag_fields)
            new_sec = set(new_def_ot.security_tag_fields)
            prev_props = set(prev_def_ot.object_properties.keys())
            new_props = set(new_def_ot.object_properties.keys())
            common_fields = set(prev_cls.model_fields.keys()) & set(new_cls.model_fields.keys())
            types_changed = any(
                str(prev_cls.model_fields[k].annotation) != str(new_cls.model_fields[k].annotation)
                for k in common_fields
            )
            needs_resync = bool(
                dropped
                or prev_sec != new_sec
                or prev_props != new_props
                or types_changed
            )
            if not needs_resync:
                continue
            for loaded in rt.load_all(ot_name):
                if (
                    any(df in loaded.data for df in dropped)
                    or prev_sec != new_sec
                    or prev_props != new_props
                    or types_changed
                ):
                    cleaned_data = {
                        k: v for k, v in loaded.data.items() if k in new_cls.model_fields
                    }
                    try:
                        cleaned_obj = new_cls.model_validate(cleaned_data)
                        rt.put_object(cleaned_obj)
                    except ValidationError:
                        chash = hashlib.sha256(
                            json.dumps(
                                cleaned_data,
                                ensure_ascii=False,
                                sort_keys=True,
                                separators=(",", ":"),
                            ).encode("utf-8")
                        ).hexdigest()
                        with rt._write_gate() as conn:
                            rt._store.update_object_occ(
                                conn,
                                object_type=ot_name,
                                object_id=loaded.object_id,
                                expected_version=loaded.version,
                                title=loaded.title,
                                properties=cleaned_data,
                                security_tags=loaded.security_tags,
                                content_hash=chash,
                                updated_at=rt._utcnow(),
                            )

    def _activate_candidate(
        self,
        candidate_spec: OntologySpec,
        normalized_ops: list[dict[str, Any]],
        raw_ops: list[dict[str, Any]],
        *,
        custom_logic_code: str | None = None,
    ) -> None:
        if self._static_checker is not None:
            report = self._static_checker(candidate_spec)
            if isinstance(report, Mapping) and str(report.get("verdict") or "") not in ("", "HEALTHY"):
                issue_msgs: list[str] = []
                for chk in report.get("checks") or ():
                    if isinstance(chk, Mapping) and chk.get("status") != "PASS":
                        for iss in chk.get("issues") or ():
                            if isinstance(iss, Mapping):
                                issue_msgs.append(
                                    f"{iss.get('target')}:{iss.get('code')} ({iss.get('detail')})"
                                )
                suffix = f": {'; '.join(issue_msgs[:5])}" if issue_msgs else ""
                raise InvariantError(
                    f"candidate extension failed deterministic model health check{suffix}",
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
        if custom_logic_code is not None:
            self._custom_logic_code = custom_logic_code
        if self._on_spec_activated is not None:
            self._on_spec_activated(candidate_spec)

    def apply_op(self, raw_op: Mapping[str, Any]) -> dict[str, Any]:
        with self._lock:
            parsed = self._validate_raw_op(raw_op)
            dumped = _dump_raw_op(parsed)
            candidate_raw = [*self._raw_ops, dumped]
            candidate_spec, normalized, step_by_raw_idx, _ = self._build_candidate_spec(candidate_raw)
            self._activate_candidate(candidate_spec, normalized, candidate_raw)
            last_idx = len(candidate_raw) - 1
            return copy.deepcopy(step_by_raw_idx[last_idx])

    def apply_batch(self, raw_ops: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        if not isinstance(raw_ops, Sequence) or isinstance(raw_ops, (str, bytes)):
            raise InvariantError("ops must be a non-empty list of operations", code="INVALID_PARAMETER")
        if len(raw_ops) == 0 or len(raw_ops) > 200:
            raise InvariantError(
                "ops must contain between 1 and 200 operations per batch",
                code="INVALID_PARAMETER",
            )
        with self._lock:
            parsed_batch = [
                _dump_raw_op(self._validate_raw_op(item))
                for item in raw_ops
            ]
            start_idx = len(self._raw_ops)
            candidate_raw = [*self._raw_ops, *parsed_batch]
            candidate_spec, normalized, step_by_raw_idx, _ = self._build_candidate_spec(candidate_raw)
            self._activate_candidate(candidate_spec, normalized, candidate_raw)
            return [
                copy.deepcopy(
                    step_by_raw_idx.get(
                        r_i,
                        {
                            "op": candidate_raw[r_i].get("op", ""),
                            "summary": f"已合并步骤 {candidate_raw[r_i].get('op', '')}",
                        },
                    )
                )
                for r_i in range(start_idx, len(candidate_raw))
            ]

    def undo(self) -> dict[str, Any] | None:
        with self._lock:
            if not self._raw_ops:
                return None
            removed = (
                copy.deepcopy(self._ops[-1])
                if self._ops and len(self._ops) == len(self._raw_ops)
                else copy.deepcopy(self._raw_ops[-1])
            )
            candidate_raw = list(self._raw_ops[:-1])
            candidate_spec, normalized, _, _ = self._build_candidate_spec(candidate_raw)
            self._activate_candidate(candidate_spec, normalized, candidate_raw)
            return removed

    def reset(self) -> list[dict[str, Any]]:
        with self._lock:
            removed = self.list_ops()
            candidate_spec, normalized, _, _ = self._build_candidate_spec([], custom_logic_code="")
            self._activate_candidate(candidate_spec, normalized, [], custom_logic_code="")
            return removed

    def export_python_code(self) -> str:
        with self._lock:
            ops_snapshot = self.list_ops()
            custom_logic_snapshot = self._custom_logic_code
            is_greenfield = self.mode == "greenfield"
            req_x = self.require_x_prefix
            inc_wi = self.include_work_item_primitives
            mid = self.model_id or "greenfield_model"
            title = _safe_comment(self.title_zh or mid)
            base_roles = [
                (r, rd.description)
                for r, rd in self.base_spec.roles.items()
            ]

        cl_body_lines: list[str] = []
        if custom_logic_snapshot:
            for cl_line in custom_logic_snapshot.splitlines():
                if re.match(r"^\s*from\s+__future__\s+import\b", cl_line):
                    continue
                cl_body_lines.append(cl_line)

        if is_greenfield:
            lines: list[str] = [
                f'"""Standalone OpenOntology Model: {title} (generated cleanly by Builder)."""',
                "",
                "from __future__ import annotations",
                "",
            ]
            if cl_body_lines:
                lines.extend(
                    [
                        "import datetime as _oo_dt",
                        "from datetime import date, datetime, timedelta, timezone",
                        "from decimal import Decimal",
                        "from typing import Any, Literal, Mapping, Optional, Sequence",
                        "from uuid import UUID",
                        "",
                        "from pydantic import AnyUrl, BaseModel, ConfigDict, Field",
                        "",
                        "from open_ontology.builder_workspace import CustomLogicOverlayProxy",
                        "from open_ontology.spec import Actor, ActorRef, InvariantError, ObjectNotFoundError, ObjectProperty, ObjectType, OntologySpec, PermissionDeniedError, ScopedViewSpec, ValueObject",
                    ]
                )
            else:
                lines.extend(
                    [
                        "import datetime as _oo_dt",
                        "from decimal import Decimal",
                        "from typing import Any",
                        "from uuid import UUID",
                        "",
                        "from pydantic import AnyUrl, BaseModel, Field",
                        "",
                        "from open_ontology import ActorRef, InvariantError, ObjectProperty, ObjectType, OntologySpec, ValueObject",
                        "from open_ontology.spec import ScopedViewSpec",
                    ]
                )
            if inc_wi:
                lines.append("from open_ontology.inbox import register_work_item_primitives")
            if self._archetype_import_stmt:
                lines.append(self._archetype_import_stmt)
            lines.extend(["from open_ontology.overlay import OverlayBuilder", ""])
            if cl_body_lines:
                lines.extend(["", "# --- Custom Logic Overlay (custom_logic.py) ---", *cl_body_lines, ""])
            lines.extend(
                [
                    "",
                    f"def build_{mid}_ontology() -> OntologySpec:",
                    f'    """Build standalone domain ontology {title!r}."""',
                    "    base_spec = OntologySpec(extends=(_archetype_spec,))" if self._archetype_import_stmt else "    base_spec = OntologySpec()",
                ]
            )
            if base_roles:
                for rname, rdesc in base_roles:
                    lines.append(f"    if {rname!r} not in base_spec.roles: base_spec.role({rname!r}, {rdesc!r})")
                lines.append(
                    f"    base_spec.update_display({{'roles': {{{', '.join(f'{r!r}: {(d or r)!r}' for r, d in base_roles)}}}}})"
                )
            else:
                lines.append("    if 'admin' not in base_spec.roles: base_spec.role('admin', '系统管理员')")
                lines.append("    base_spec.update_display({'roles': {'admin': '系统管理员'}})")
            lines.append(
                f"    ov = OverlayBuilder(base_spec, overlay_id={mid!r}, require_x_prefix={req_x!r})"
            )
        else:
            lines = [
                '"""Deterministic OpenOntology Overlay Extension (generated cleanly by Builder)."""',
                "",
                "from __future__ import annotations",
                "",
            ]
            if cl_body_lines:
                lines.extend(
                    [
                        "import datetime as _oo_dt",
                        "from datetime import date, datetime, timedelta, timezone",
                        "from decimal import Decimal",
                        "from typing import Any, Literal, Mapping, Optional, Sequence",
                        "from uuid import UUID",
                        "",
                        "from pydantic import AnyUrl, BaseModel, ConfigDict, Field",
                        "",
                        "from open_ontology.builder_workspace import CustomLogicOverlayProxy",
                        "from open_ontology.spec import Actor, ActorRef, InvariantError, ObjectNotFoundError, ObjectProperty, ObjectType, OntologySpec, PermissionDeniedError, ScopedViewSpec, ValueObject",
                    ]
                )
            else:
                lines.extend(
                    [
                        "import datetime as _oo_dt",
                        "from decimal import Decimal",
                        "from typing import Any",
                        "from uuid import UUID",
                        "",
                        "from pydantic import AnyUrl, BaseModel, Field",
                        "",
                        "from open_ontology import ActorRef, InvariantError, ObjectProperty, ObjectType, OntologySpec, ValueObject",
                        "from open_ontology.spec import ScopedViewSpec",
                    ]
                )
            lines.extend(["from open_ontology.overlay import OverlayBuilder", ""])
            if cl_body_lines:
                lines.extend(["", "# --- Custom Logic Overlay (custom_logic.py) ---", *cl_body_lines, ""])
            lines.extend(
                [
                    "",
                    "def apply_builder_overlay(base_spec: OntologySpec) -> OntologySpec:",
                    '    """Apply monotonically validated workspace extensions to a frozen base spec."""',
                    f"    ov = OverlayBuilder(base_spec, overlay_id='builder_live_overlay', require_x_prefix={req_x!r})",
                ]
            )
        if not ops_snapshot and not cl_body_lines:
            if is_greenfield and inc_wi:
                lines.append("    built = ov.build()")
                lines.append("    register_work_item_primitives(built)")
                lines.append("    return built")
            else:
                lines.append("    return ov.build()")
            if is_greenfield:
                lines.extend(["", "", f"spec = build_{mid}_ontology()"])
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
                a_role = str(op.get("actor_role") or "")
                is_req = bool(op.get("required", False))
                fdefault = op["default"]
                is_nullable = not is_req and fdefault is None
                py_ann_expr = _py_export_field_type(ftype, actor_role=a_role, nullable=is_nullable)
                py_base_expr = _py_export_field_type(ftype, actor_role=a_role, nullable=False)
                def_expr = "..." if is_req else _py_export_default_expr(ftype, fdefault)
                non_neg = bool(op.get("non_negative", False))
                masked_roles = op.get("masked_allowed_roles")
                label_zh = op["label_zh"]
                lines.append("    ov.extend_object(")
                lines.append(f"        {ot_name!r},")
                lines.append(f"        fields={{{fname!r}: ({py_ann_expr}, {def_expr})}},")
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
                    lines.append(f"        {fname}: {py_base_expr}")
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
                            f"        if isinstance(val, (int, float, Decimal)) and not isinstance(val, bool) and val < 0:"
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
            elif kind == "add_value_type":
                vt_name = op["name"]
                lines.append(f"    class {vt_name}(ValueObject):")
                if op.get("description"):
                    lines.append(f"        {op['description']!r}")
                if not op.get("fields"):
                    lines.append("        pass")
                for fld in op.get("fields") or ():
                    f_req = bool(fld.get("required", False))
                    f_type = str(fld.get("field_type") or "str")
                    f_role = str(fld.get("actor_role") or "")
                    f_def = fld.get("default")
                    f_nn = bool(fld.get("non_negative", False)) and f_type in ("int", "float", "Decimal")
                    f_null = not f_req and f_def is None
                    f_ann = _py_export_field_type(f_type, actor_role=f_role, nullable=f_null)
                    if f_req:
                        if f_nn:
                            lines.append(f"        {fld['name']}: {f_ann} = Field(..., ge=0)")
                        else:
                            lines.append(f"        {fld['name']}: {f_ann}")
                    else:
                        def_expr = _py_export_default_expr(f_type, f_def)
                        if f_nn:
                            lines.append(f"        {fld['name']}: {f_ann} = Field(default={def_expr}, ge=0)")
                        else:
                            lines.append(f"        {fld['name']}: {f_ann} = {def_expr}")
                lines.append(f"    ov.add_value_type({vt_name})")
                vfdisp = {fld["name"]: fld["label_zh"] for fld in op.get("fields") or ()}
                vfov = {f"{vt_name}.{fld['name']}": fld["label_zh"] for fld in op.get("fields") or ()}
                lines.append(
                    "    ov.update_display({"
                    f"'value_types': {{{vt_name!r}: {op['label_zh']!r}}}, "
                    f"'fields': {vfdisp!r}, "
                    f"'field_overrides': {vfov!r}"
                    "})"
                )
            elif kind == "add_object_type":
                ot_name = op["name"]
                pk_name = op["primary_key"]
                extends_name = op.get("extends")
                base_expr = "ObjectType"
                if extends_name:
                    base_var = f"_BaseObj_{idx}"
                    lines.append(f"    {base_var} = ov.get_any_object_type({extends_name!r})")
                    base_expr = base_var
                lines.append(f"    class {ot_name}({base_expr}):")
                lines.append(f"        __primary_key__ = {pk_name!r}")
                lines.append("        __owned__ = True")
                if op.get("aggregate_root"):
                    lines.append("        __aggregate_root__ = True")
                nn_flds = tuple(fld["name"] for fld in (op.get("fields") or ()) if fld.get("non_negative"))
                if nn_flds:
                    lines.append(f"        __non_negative_fields__ = {nn_flds!r}")
                if op.get("security_tag_fields"):
                    lines.append(f"        __security_tag_fields__ = {tuple(op['security_tag_fields'])!r}")
                if op.get("initial_statuses"):
                    lines.append(f"        __initial_statuses__ = {tuple(op['initial_statuses'])!r}")
                if op.get("transitions") is not None:
                    lines.append("        __status_field__ = 'status'")
                    trans_repr = {str(k): tuple(v) for k, v in op["transitions"].items()}
                    lines.append(f"        __transitions__ = {trans_repr!r}")
                if op.get("emit_pk_field", not extends_name):
                    lines.append(f"        {pk_name}: str")
                for fld in op.get("fields") or ():
                    f_req = bool(fld.get("required", False))
                    f_type = str(fld.get("field_type") or "str")
                    f_role = str(fld.get("actor_role") or "")
                    f_def = fld.get("default")
                    f_null = not f_req and f_def is None
                    f_ann = _py_export_field_type(f_type, actor_role=f_role, nullable=f_null)
                    if f_req:
                        lines.append(f"        {fld['name']}: {f_ann}")
                    else:
                        lines.append(
                            f"        {fld['name']}: {f_ann} = {_py_export_default_expr(f_type, f_def)}"
                        )
                lines.append(f"    ov.add_object_type({ot_name})")
                fdisp = {fld["name"]: fld["label_zh"] for fld in op.get("fields") or ()}
                pk_lbl = f"{op['label_zh']}编号"
                fdisp.setdefault(f"{ot_name}.{pk_name}", pk_lbl)
                fov = {
                    f"{ot_name}.{pk_name}": pk_lbl,
                    **{f"{ot_name}.{fld['name']}": fld["label_zh"] for fld in op.get("fields") or ()},
                }
                lines.append(
                    "    ov.update_display({"
                    f"'objects': {{{ot_name!r}: {op['label_zh']!r}}}, "
                    f"'fields': {fdisp!r}, "
                    f"'field_overrides': {fov!r}"
                    "})"
                )
            elif kind == "add_link":
                ot_name = op["object_type"]
                fname = op["field_name"]
                target_ot = op["target_object_type"]
                multiple = bool(op.get("multiple", False))
                is_comp = bool(op.get("composition", False))
                is_req_lnk = bool(op.get("required", False))
                if is_comp:
                    ann_expr = f"ObjectProperty.composed_of({target_ot!r})"
                elif multiple:
                    ann_expr = f"ObjectProperty[tuple[{target_ot!r}, ...]]"
                else:
                    ann_expr = f"ObjectProperty[{target_ot!r}]"
                def_expr = (
                    "Field(..., min_length=1)"
                    if is_req_lnk
                    else ("()" if multiple else "''")
                )
                label_zh = op["label_zh"]
                sec_arg = (
                    f", security_tag_fields=({fname!r},)"
                    if op.get("is_security_tag")
                    else ""
                )
                lines.append(
                    f"    ov.extend_object({ot_name!r}, fields={{{fname!r}: ({ann_expr}, {def_expr})}}, owned_fields=({fname!r},){sec_arg})"
                )
                lines.append(
                    "    ov.update_display({"
                    f"'fields': {{{f'{ot_name}.{fname}'!r}: {label_zh!r}}}, "
                    f"'field_overrides': {{{f'{ot_name}.{fname}'!r}: {label_zh!r}}}, "
                    f"'object_properties': {{{f'{ot_name}.{fname}'!r}: {label_zh!r}}}"
                    "})"
                )
            elif kind == "add_role":
                r_kind = str(op.get("kind") or "internal")
                r_accepts = bool(op.get("accepts_external", False))
                r_targets = tuple(op.get("allowed_target_roles") or ())
                r_delegates = tuple(op.get("allowed_delegate_roles") or ())
                if r_kind == "internal" and not r_accepts and not r_targets and not r_delegates:
                    lines.append(f"    ov.add_role({op['name']!r}, {op['description']!r})")
                else:
                    lines.append(
                        f"    ov.add_role({op['name']!r}, {op['description']!r}, "
                        f"kind={r_kind!r}, accepts_external={r_accepts!r}, "
                        f"allowed_target_roles={r_targets!r}, allowed_delegate_roles={r_delegates!r})"
                    )
                lines.append(f"    ov.update_display({{'roles': {{{op['name']!r}: {op['label_zh']!r}}}}})")
            elif kind == "add_view":
                lines.append(
                    "    ov.build().register_view(ScopedViewSpec("
                    f"name={op['name']!r}, description={op.get('description', '')!r}, "
                    f"roles={tuple(op.get('roles') or ())!r}, "
                    f"object_types={tuple(op.get('object_types') or ())!r}, "
                    f"actions={tuple(op.get('actions') or ())!r}, "
                    f"include_reachable_objects={bool(op.get('include_reachable_objects', False))!r}))"
                )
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
            elif kind == "add_create_action":
                ot_name = op["object_type"]
                pk_name = op["primary_key"]
                act_name = op["action_name"]
                act_label = op["label_zh"]
                le_list = list(op.get("linked_effects") or ())
                touched_ots = tuple(
                    dict.fromkeys([ot_name, *(le["target_object_type"] for le in le_list)])
                )
                id_prefix = _derive_genesis_prefix(ot_name)
                param_cls_name = f"_Create{idx}Params"
                fn_name = f"_create_handler_{idx}"
                lines.append(f"    class {param_cls_name}(BaseModel):")
                lines.append(f"        {pk_name}: str = ''")
                for pf in op.get("param_fields") or ():
                    pf_req = bool(pf.get("required", False))
                    pf_def = pf.get("default")
                    if pf.get("min_length_1"):
                        lines.append(f"        {pf['name']}: {pf['py_type']} = Field(..., min_length=1)")
                    elif pf_req or (pf_def is None and "| None" not in str(pf["py_type"])):
                        lines.append(f"        {pf['name']}: {pf['py_type']}")
                    else:
                        lines.append(
                            f"        {pf['name']}: {pf['py_type']} = {_py_export_default_expr(str(pf['py_type']), pf_def)}"
                        )
                lines.append("")
                lines.append("    @ov.add_edit_function(")
                lines.append(f"        {act_name!r},")
                lines.append(f"        params={param_cls_name},")
                lines.append(f"        description={act_label!r},")
                lines.append(f"        touched_object_types={touched_ots!r},")
                lines.append("    )")
                lines.append(f"    def {fn_name}(ctx: Any, params: {param_cls_name}) -> None:")
                lines.append(f"        cls = ctx.spec.get_object_type({ot_name!r})")
                lines.append(f"        pk_val = str(getattr(params, {pk_name!r}, '') or '').strip()")
                lines.append("        if pk_val:")
                lines.append(f"            if ctx.get(cls, pk_val) is not None or ctx.loader.load_object({ot_name!r}, pk_val) is not None:")
                lines.append(f"                raise InvariantError(f'{ot_name}:{{pk_val}} already exists', code='DUPLICATE_OBJECT_ID')")
                lines.append("        else:")
                lines.append(f"            _loaded_rows = ctx.loader.load_all({ot_name!r})")
                lines.append("            _existing_ids = {str(r.object_id) for r in _loaded_rows}")
                lines.append("            _seq = len(_loaded_rows) + 1")
                lines.append("            for _eid in _existing_ids:")
                lines.append(f"                if _eid.startswith({f'{id_prefix}-'!r}) and _eid[{len(id_prefix) + 1}:].isdigit():")
                lines.append(f"                    _seq = max(_seq, int(_eid[{len(id_prefix) + 1}:]) + 1)")
                lines.append("            while True:")
                lines.append(f"                _cand = f'{id_prefix}-{{_seq:04d}}'")
                lines.append(f"                if _cand not in _existing_ids and ctx.get(cls, _cand) is None and ctx.loader.load_object({ot_name!r}, _cand) is None:")
                lines.append("                    pk_val = _cand")
                lines.append("                    break")
                lines.append("                _seq += 1")
                lines.append(f"        row_kwargs: dict[str, Any] = {{{pk_name!r}: pk_val}}")
                ml_set = set(op.get("multi_link_fields") or ())
                nn_set = set(op.get("non_negative_fields") or ())
                for pf in op.get("param_fields") or ():
                    fn = pf["name"]
                    lines.append(f"        val_{fn} = getattr(params, {fn!r})")
                    if fn in ml_set:
                        lines.append(f"        if isinstance(val_{fn}, list):")
                        lines.append(f"            val_{fn} = tuple(str(x) for x in val_{fn} if str(x))")
                    if fn in nn_set:
                        lines.append(f"        if isinstance(val_{fn}, (int, float, Decimal)) and not isinstance(val_{fn}, bool) and val_{fn} < 0:")
                        lines.append(f"            raise InvariantError({f'{ot_name}.{fn} cannot be negative'!r}, code='NON_NEGATIVE_VIOLATION')")
                    lines.append(f"        row_kwargs[{fn!r}] = val_{fn}")
                if op.get("status_field") and op.get("initial_status") is not None:
                    lines.append(f"        row_kwargs[{op['status_field']!r}] = {op['initial_status']!r}")
                lines.append("        candidate_obj = cls(**row_kwargs)")
                _emit_compiled_guards_py_lines(
                    lines,
                    op.get("guards") or (),
                    obj_var="candidate_obj",
                    updates_var=None,
                )
                lines.append("        created_obj = ctx.create(candidate_obj)")
                _emit_linked_effects_py_lines(lines, "created_obj", le_list)
                lines.append("")
                lines.append("    ov.add_action(")
                lines.append(f"        {act_name!r},")
                lines.append(f"        edit_function={act_name!r},")
                lines.append(f"        allowed_roles={tuple(op.get('allowed_roles') or ())!r},")
                lines.append("        affects_source=False,")
                lines.append(f"        description={act_label!r},")
                lines.append(f"        touched_object_types={touched_ots!r},")
                if op.get("allow_external_origin") is False:
                    lines.append("        allow_external_origin=False,")
                if op.get("allowed_external_roles"):
                    lines.append(f"        allowed_external_roles={tuple(op['allowed_external_roles'])!r},")
                lines.append("    )")
                lines.append(
                    f"    ov.update_display({{'actions': {{{act_name!r}: {act_label!r}}}, 'edit_functions': {{{act_name!r}: {act_label!r}}}}})"
                )
            elif kind == "add_transition_action":
                ot_name = op["object_type"]
                pk_name = op["primary_key"]
                sf = op["status_field"]
                act_name = op["action_name"]
                act_label = op["label_zh"]
                from_sts = tuple(op["from_statuses"])
                to_st = op["to_status"]
                le_list = list(op.get("linked_effects") or ())
                touched_ots = tuple(
                    dict.fromkeys([ot_name, *(le["target_object_type"] for le in le_list)])
                )
                param_cls_name = f"_Trans{idx}Params"
                fn_name = f"_trans_handler_{idx}"
                lines.append(f"    class {param_cls_name}(BaseModel):")
                lines.append(f"        {pk_name}: str")
                for wf in op.get("write_fields") or ():
                    if wf.get("min_length_1"):
                        lines.append(f"        {wf['name']}: {wf['py_type']} = Field(..., min_length=1)")
                    else:
                        lines.append(f"        {wf['name']}: {wf['py_type']}")
                lines.append("")
                lines.append("    @ov.add_edit_function(")
                lines.append(f"        {act_name!r},")
                lines.append(f"        params={param_cls_name},")
                lines.append(f"        description={act_label!r},")
                lines.append(f"        touched_object_types={touched_ots!r},")
                lines.append("    )")
                lines.append(f"    def {fn_name}(ctx: Any, params: {param_cls_name}) -> None:")
                lines.append(f"        cls = ctx.spec.get_object_type({ot_name!r})")
                lines.append(f"        obj = ctx.require(cls, getattr(params, {pk_name!r}))")
                from_txt = "/".join(from_sts)
                lines.append(f"        cur_st = str(getattr(obj, {sf!r}, '') or '')")
                lines.append(f"        if cur_st not in {from_sts!r}:")
                lines.append(
                    f"            raise InvariantError(f'当前处于「{{cur_st}}」状态，无法执行「{act_label}」（仅允许在 {from_txt} 状态下执行）', code='INVALID_STATUS_TRANSITION')"
                )
                lines.append(f"        updates: dict[str, Any] = {{{sf!r}: {to_st!r}}}")
                ml_set = set(op.get("multi_link_fields") or ())
                nn_set = set(op.get("non_negative_fields") or ())
                for wf in op.get("write_fields") or ():
                    wfn = wf["name"]
                    lines.append(f"        w_{wfn} = getattr(params, {wfn!r})")
                    if wfn in ml_set:
                        lines.append(f"        if isinstance(w_{wfn}, list):")
                        lines.append(f"            w_{wfn} = tuple(str(x) for x in w_{wfn} if str(x))")
                    if wfn in nn_set:
                        lines.append(f"        if isinstance(w_{wfn}, (int, float, Decimal)) and not isinstance(w_{wfn}, bool) and w_{wfn} < 0:")
                        lines.append(f"            raise InvariantError({f'{ot_name}.{wfn} cannot be negative'!r}, code='NON_NEGATIVE_VIOLATION')")
                    lines.append(f"        updates[{wfn!r}] = w_{wfn}")
                _emit_compiled_guards_py_lines(lines, op.get("guards") or ())
                lines.append("        updated_obj = ctx.modify(obj, **updates)")
                _emit_linked_effects_py_lines(lines, "updated_obj", le_list)
                lines.append(f"    {fn_name}.__from_statuses__ = {from_sts!r}")
                lines.append(f"    {fn_name}.__to_status__ = {to_st!r}")
                lines.append("")
                lines.append("    ov.add_action(")
                lines.append(f"        {act_name!r},")
                lines.append(f"        edit_function={act_name!r},")
                lines.append(f"        allowed_roles={tuple(op.get('allowed_roles') or ())!r},")
                lines.append("        affects_source=False,")
                lines.append(f"        description={act_label!r},")
                lines.append(f"        touched_object_types={touched_ots!r},")
                if op.get("allow_external_origin") is False:
                    lines.append("        allow_external_origin=False,")
                if op.get("allowed_external_roles"):
                    lines.append(f"        allowed_external_roles={tuple(op['allowed_external_roles'])!r},")
                lines.append("    )")
                lines.append(
                    f"    ov.update_display({{'actions': {{{act_name!r}: {act_label!r}}}, 'edit_functions': {{{act_name!r}: {act_label!r}}}}})"
                )
            elif kind == "add_update_action":
                ot_name = op["object_type"]
                pk_name = op["primary_key"]
                sf = op.get("status_field")
                act_name = op["action_name"]
                act_label = op["label_zh"]
                allowed_sts = tuple(op.get("allowed_statuses") or ())
                le_list = list(op.get("linked_effects") or ())
                touched_ots = tuple(
                    dict.fromkeys([ot_name, *(le["target_object_type"] for le in le_list)])
                )
                param_cls_name = f"_Update{idx}Params"
                fn_name = f"_update_handler_{idx}"
                lines.append(f"    class {param_cls_name}(BaseModel):")
                lines.append(f"        {pk_name}: str")
                for wf in op.get("write_fields") or ():
                    if wf.get("min_length_1"):
                        lines.append(f"        {wf['name']}: {wf['py_type']} = Field(..., min_length=1)")
                    else:
                        lines.append(f"        {wf['name']}: {wf['py_type']}")
                lines.append("")
                lines.append("    @ov.add_edit_function(")
                lines.append(f"        {act_name!r},")
                lines.append(f"        params={param_cls_name},")
                lines.append(f"        description={act_label!r},")
                lines.append(f"        touched_object_types={touched_ots!r},")
                lines.append("    )")
                lines.append(f"    def {fn_name}(ctx: Any, params: {param_cls_name}) -> None:")
                lines.append(f"        cls = ctx.spec.get_object_type({ot_name!r})")
                lines.append(f"        obj = ctx.require(cls, getattr(params, {pk_name!r}))")
                if allowed_sts and sf:
                    allowed_txt = "/".join(allowed_sts)
                    lines.append(f"        cur_st = str(getattr(obj, {sf!r}, '') or '')")
                    lines.append(f"        if cur_st not in {allowed_sts!r}:")
                    lines.append(
                        f"            raise InvariantError(f'当前处于「{{cur_st}}」状态，无法执行「{act_label}」（仅限状态：{allowed_txt}）', code='INVALID_STATUS_TRANSITION')"
                    )
                lines.append("        updates: dict[str, Any] = {}")
                ml_set = set(op.get("multi_link_fields") or ())
                nn_set = set(op.get("non_negative_fields") or ())
                for wf in op.get("write_fields") or ():
                    wfn = wf["name"]
                    lines.append(f"        w_{wfn} = getattr(params, {wfn!r})")
                    if wfn in ml_set:
                        lines.append(f"        if isinstance(w_{wfn}, list):")
                        lines.append(f"            w_{wfn} = tuple(str(x) for x in w_{wfn} if str(x))")
                    if wfn in nn_set:
                        lines.append(f"        if isinstance(w_{wfn}, (int, float, Decimal)) and not isinstance(w_{wfn}, bool) and w_{wfn} < 0:")
                        lines.append(f"            raise InvariantError({f'{ot_name}.{wfn} cannot be negative'!r}, code='NON_NEGATIVE_VIOLATION')")
                    lines.append(f"        updates[{wfn!r}] = w_{wfn}")
                _emit_compiled_guards_py_lines(lines, op.get("guards") or ())
                lines.append("        updated_obj = ctx.modify(obj, **updates)")
                _emit_linked_effects_py_lines(lines, "updated_obj", le_list)
                lines.append("")
                lines.append("    ov.add_action(")
                lines.append(f"        {act_name!r},")
                lines.append(f"        edit_function={act_name!r},")
                lines.append(f"        allowed_roles={tuple(op.get('allowed_roles') or ())!r},")
                lines.append("        affects_source=False,")
                lines.append(f"        description={act_label!r},")
                lines.append(f"        touched_object_types={touched_ots!r},")
                if op.get("allow_external_origin") is False:
                    lines.append("        allow_external_origin=False,")
                if op.get("allowed_external_roles"):
                    lines.append(f"        allowed_external_roles={tuple(op['allowed_external_roles'])!r},")
                lines.append("    )")
                lines.append(
                    f"    ov.update_display({{'actions': {{{act_name!r}: {act_label!r}}}, 'edit_functions': {{{act_name!r}: {act_label!r}}}}})"
                )

        lines.append("")
        deferred_dvs = [
            (str(op["name"]), str(op["disclosure_view"]))
            for op in ops_snapshot
            if op.get("op") == "add_role" and str(op.get("disclosure_view") or "").strip()
        ]
        deferred_sops_map: dict[str, str] = {}
        for op in ops_snapshot:
            if op.get("op") == "add_role":
                _s = str(op.get("sop") or "").strip()
                if _s:
                    deferred_sops_map[str(op["name"])] = _s
            elif op.get("op") == "set_role_sop":
                _rn = str(op.get("role") or "").strip()
                _s = str(op.get("sop") or "").strip()
                if _s:
                    deferred_sops_map[_rn] = _s
                else:
                    deferred_sops_map.pop(_rn, None)
        deferred_sops = list(deferred_sops_map.items())
        if cl_body_lines:
            lines.append("    _cl_proxy = CustomLogicOverlayProxy(ov)")
            lines.append("    register_custom_logic(_cl_proxy)")
            lines.append("    built = ov.build()")
            for _rn, _dv in deferred_dvs:
                lines.append(f"    built.add_role(built.roles[{_rn!r}].model_copy(update={{'disclosure_view': {_dv!r}}}))")
            for _rn, _sp in deferred_sops:
                lines.append(f"    built.add_role(built.roles[{_rn!r}].model_copy(update={{'sop': {_sp!r}}}))")
            lines.append("    _ext_r = {r for r, rd in built.roles.items() if rd.kind == 'external'}")
            lines.append("    _win_r = {r for r, rd in built.roles.items() if rd.kind == 'internal' and rd.accepts_external}")
            lines.append("    if _ext_r and _win_r and any(bool(set(a.allowed_roles) & _win_r) for a in built.actions.values() if a.allowed_roles):")
            lines.append("        for _ca in _cl_proxy.registered_actions:")
            lines.append("            if _ca not in _cl_proxy.explicit_allow_ext_actions and _ca in built.actions:")
            lines.append("                _cd = built.actions[_ca]")
            lines.append("                if _cd.allowed_roles and not (set(_cd.allowed_roles) & _win_r) and not _cd.allowed_external_roles:")
            lines.append("                    built.actions[_ca] = _cd.model_copy(update={'allow_external_origin': False})")
            if is_greenfield and inc_wi:
                lines.append("    register_work_item_primitives(built)")
            lines.append("    return built")
        elif is_greenfield and inc_wi:
            lines.append("    built = ov.build()")
            for _rn, _dv in deferred_dvs:
                lines.append(f"    built.add_role(built.roles[{_rn!r}].model_copy(update={{'disclosure_view': {_dv!r}}}))")
            for _rn, _sp in deferred_sops:
                lines.append(f"    built.add_role(built.roles[{_rn!r}].model_copy(update={{'sop': {_sp!r}}}))")
            lines.append("    register_work_item_primitives(built)")
            lines.append("    return built")
        else:
            if deferred_dvs or deferred_sops:
                lines.append("    built = ov.build()")
                for _rn, _dv in deferred_dvs:
                    lines.append(f"    built.add_role(built.roles[{_rn!r}].model_copy(update={{'disclosure_view': {_dv!r}}}))")
                for _rn, _sp in deferred_sops:
                    lines.append(f"    built.add_role(built.roles[{_rn!r}].model_copy(update={{'sop': {_sp!r}}}))")
                lines.append("    return built")
            else:
                lines.append("    return ov.build()")
        if is_greenfield:
            lines.extend(["", "", f"spec = build_{mid}_ontology()"])
        code = "\n".join(lines) + "\n"
        ast.parse(code)
        return code
