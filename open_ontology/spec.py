"""L3 declarative ontology primitives.

This module contains the *declaration* layer only:

* :class:`Actor`          -- caller identity + row level security predicate
* :class:`OntologyObject` -- pydantic base class for domain entities (alias :class:`ObjectType`)
* :class:`ObjectTypeDef`  -- immutable M2 descriptor for a registered object type
* :data:`AutoID`          -- system-generated identifier annotation
* :class:`ObjectProperty` -- OWL object property annotation & descriptor
* :class:`FunctionDef`    -- read-only computation
* :class:`EditFunctionDef` -- Turing-complete atomic write kernel
* :class:`ActionDef`      -- governed kinetic action
* :class:`OntologySpec`   -- registry / Python specification API

No SQL and no mutation lives here.
"""

from __future__ import annotations

import collections.abc as _cabc
import copy
from dataclasses import dataclass
import sys as _sys
import types as _types
from typing import (
    Annotated,
    Any,
    Callable,
    ClassVar,
    Iterable,
    Literal,
    Mapping,
    Sequence,
    Union,
    get_args,
    get_origin,
)

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    WithJsonSchema,
    create_model,
    field_validator,
    model_validator,
)
from pydantic.fields import FieldInfo

__all__ = [
    "Actor",
    "ActorRef",
    "AutoID",
    "ValueObject",
    "ValueTypeDef",
    "OntologyObject",
    "ObjectType",
    "ObjectTypeDef",
    "ObjectProperty",
    "InterfaceType",
    "RoleDef",
    "ScopedViewSpec",
    "compose_specs",
    "validate_role_message_routing",
    "FunctionDef",
    "EditFunctionDef",
    "ActionDef",
    "AutomationDef",
    "InvariantDef",
    "TransitionInvariantDef",
    "OntologySpec",
    "OpenOntologyError",
    "OntologyError",
    "PermissionDeniedError",
    "ObjectNotFoundError",
    "UnknownObjectTypeError",
    "UnknownValueTypeError",
    "UnknownObjectPropertyError",
    "UnknownRoleError",
    "ActionNotFoundError",
    "EditFunctionNotFoundError",
    "FunctionNotFoundError",
    "AutomationNotFoundError",
    "InvariantError",
    "ConcurrencyConflictError",
    "GovernanceViolationError",
    "ReindexConflictError",
    "extract_actor_ref_meta",
    "extract_object_property_details",
    "extract_object_property_meta",
    "extract_value_object_meta",
]


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------
class OpenOntologyError(Exception):
    """Base class for every OpenOntology error."""


# Literal alias used by the v3 specification.
OntologyError = OpenOntologyError


class PermissionDeniedError(OpenOntologyError):
    """Raised when RBAC or row level security rejects an operation."""


class ObjectNotFoundError(OpenOntologyError):
    """Raised when an object does not exist (or is not visible)."""


class UnknownObjectTypeError(OpenOntologyError):
    """Raised when a class / type name is not registered in the spec."""


class UnknownValueTypeError(OpenOntologyError):
    """Raised when a value type is not registered in the spec."""


class UnknownObjectPropertyError(OpenOntologyError):
    """Raised when an object property name is not registered in the spec."""


class ActionNotFoundError(OpenOntologyError):
    """Raised when an action is not registered in the spec."""


class EditFunctionNotFoundError(OpenOntologyError):
    """Raised when an edit function is not registered in the spec."""


class FunctionNotFoundError(OpenOntologyError):
    """Raised when a function is not registered in the spec."""


class AutomationNotFoundError(OpenOntologyError):
    """Raised when an automation is not registered in the spec."""


class UnknownRoleError(OpenOntologyError):
    """Raised when a role referenced by an action or object type is not declared."""


class InvariantError(OpenOntologyError):
    """Raised by action handlers when a business invariant is violated."""

    def __init__(self, message: str, code: str | None = None) -> None:
        self.code = code
        super().__init__(message)


class ConcurrencyConflictError(OpenOntologyError):
    """Raised when optimistic locking detects a stale write."""


class GovernanceViolationError(OpenOntologyError):
    """Raised when the physical write gate or authority boundary rejects a write."""

    def __init__(self, message: str, code: str | None = None) -> None:
        self.code = code
        super().__init__(message)


class ReindexConflictError(OpenOntologyError):
    """Raised when a snapshot reindex would orphan an ontology-owned patch."""


# ---------------------------------------------------------------------------
# Actor (RBAC + RLS)
# ---------------------------------------------------------------------------
class Actor(BaseModel):
    """Caller identity.

    ``clearance_tags`` is the row level security grant set.  A wildcard
    ``"*"`` grants access to every tagged object.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    actor_id: str
    role: str
    clearance_tags: set[str] = Field(default_factory=set)
    display_name: str = ""
    actor_kind: Literal["human", "agent", "service"] = "human"

    def label(self) -> str:
        """Return the human-readable actor label, falling back to ``actor_id``."""
        return self.display_name or self.actor_id

    # -- RLS ---------------------------------------------------------------
    def has_access(self, object_security_tags: Iterable[str] | None) -> bool:
        """Non-raising visibility check used by query filters."""
        tags = set(object_security_tags or [])
        if not tags:
            return True
        if "*" in self.clearance_tags:
            return True
        return tags.issubset(self.clearance_tags)

    def can_access(self, object_security_tags: Iterable[str] | None) -> bool:
        """Strict RLS predicate.  Raises on denial."""
        if self.has_access(object_security_tags):
            return True
        missing = sorted(set(object_security_tags or []) - self.clearance_tags)
        raise PermissionDeniedError(
            f"actor {self.actor_id!r} (role={self.role!r}) lacks clearance tags {missing}"
        )


# ---------------------------------------------------------------------------
# Object / link declarations
# ---------------------------------------------------------------------------
_UNSET = object()


def _compute_security_tags(obj: Any, security_tag_fields: Sequence[str]) -> list[str]:
    """Derive ``field:value`` security tags from configured fields (fail-closed on unassigned)."""
    tags: list[str] = []
    for field_name in security_tag_fields or ():
        value = getattr(obj, field_name, None)
        if value is None or value == "":
            tags.append(f"{field_name}:__unassigned__")
            continue
        values = value if isinstance(value, (list, tuple, set)) else [value]
        added = False
        for item in values:
            if item is None or item == "":
                continue
            tags.append(f"{field_name}:{item}")
            added = True
        if not added:
            tags.append(f"{field_name}:__unassigned__")
    return sorted(dict.fromkeys(tags))


class ValueObject(BaseModel):
    """Identity-less, immutable Pydantic value carrier owned by an :class:`OntologyObject`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    @classmethod
    def value_type_name(cls) -> str:
        return cls.__name__

    @classmethod
    def value_superclasses(cls) -> list[str]:
        """Return parent ``ValueObject`` subclass names along MRO (excluding ``ValueObject`` itself)."""
        return [
            base.__name__
            for base in cls.__mro__[1:]
            if isinstance(base, type)
            and issubclass(base, ValueObject)
            and base is not ValueObject
        ]

    def to_properties(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class ValueTypeDef(BaseModel):
    """Immutable M2 descriptor for one registered :class:`ValueObject` inside an ``OntologySpec``."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    name: str
    model_cls: type[ValueObject]
    superclasses: tuple[str, ...] = ()
    nested_value_types: tuple[str, ...] = ()
    description: str = ""


_VALUE_FORBIDDEN_ENTITY_ATTRS: tuple[str, ...] = (
    "__primary_key__",
    "__transitions__",
    "__initial_statuses__",
    "__status_field__",
    "__deletable_statuses__",
    "__aggregate_root__",
    "__append_only__",
    "__owned__",
    "__read_only_source__",
    "__security_tag_fields__",
    "__masked_fields__",
    "__indexed_fields__",
)


def _unwrap_annotated_optional(ann: Any) -> Any:
    while True:
        origin = get_origin(ann)
        if origin is Annotated:
            args = get_args(ann)
            ann = args[0] if args else ann
            continue
        if origin in (Union, _types.UnionType):
            non_none = [a for a in get_args(ann) if a is not type(None)]
            if len(non_none) == 1:
                ann = non_none[0]
                continue
        return ann


def _iter_embedded_model_classes(annotation: Any) -> list[type[BaseModel]]:
    """Collect embedded ``BaseModel`` subclasses inside ``annotation`` in declaration order."""
    out: list[type[BaseModel]] = []
    seen: set[type[BaseModel]] = set()

    def _visit(ann: Any) -> None:
        if ann is None or ann is type(None):
            return
        if isinstance(ann, type) and issubclass(ann, BaseModel):
            if ann not in seen:
                seen.add(ann)
                out.append(ann)
            return
        origin = get_origin(ann)
        if origin is Annotated:
            args = get_args(ann)
            if args:
                _visit(args[0])
            return
        if origin in (Union, _types.UnionType, list, tuple, set, frozenset, _cabc.Sequence, _cabc.Iterable):
            for arg in get_args(ann):
                if arg is not Ellipsis:
                    _visit(arg)
            return
        if origin in (dict, _cabc.Mapping):
            args = get_args(ann)
            for arg in args:
                _visit(arg)

    _visit(annotation)
    return out


def extract_value_object_meta(info_or_ann: Any) -> tuple[type[ValueObject], bool] | None:
    """Return ``(value_cls, multiple)`` if ``info_or_ann`` targets a concrete :class:`ValueObject`."""
    raw_ann = info_or_ann.annotation if isinstance(info_or_ann, FieldInfo) else info_or_ann
    if raw_ann is None:
        return None
    ann = _unwrap_annotated_optional(raw_ann)
    multiple = False
    origin = get_origin(ann)
    if origin in (list, tuple, set, frozenset, _cabc.Sequence):
        args = get_args(ann)
        if not args:
            return None
        if origin is tuple:
            if len(args) == 2 and args[1] is Ellipsis:
                elem = args[0]
            elif len(args) == 1:
                elem = args[0]
            else:
                return None
        else:
            elem = args[0]
        multiple = True
        ann = _unwrap_annotated_optional(elem)
    if isinstance(ann, type) and issubclass(ann, ValueObject) and ann is not ValueObject:
        return ann, multiple
    return None


class OntologyObject(BaseModel):
    """Pydantic host base class for ontology entity instances (M0/M1).

    Subclasses declare class metadata attributes or pass them to
    ``@spec.object_type(...)``::

        class Warehouse(OntologyObject):
            __primary_key__ = "warehouse_id"
            __title__ = "name"
            __security_tag_fields__ = ("region",)

            warehouse_id: str
            name: str
            region: str | None = None

    ``__security_tag_fields__`` values are turned into security tags of the
    form ``"<field>:<value>"`` (e.g. ``region:north``).
    """

    model_config = ConfigDict(extra="forbid")

    __primary_key__: str = "id"
    __title__: str | None = None
    __security_tag_fields__: tuple[str, ...] = ()
    __owned__: ClassVar[bool | dict[str, Any]] = False

    #: 该对象类型实现的接口名（由 ``spec.object_type()`` 校验必填字段）。
    __interfaces__: ClassVar[tuple[str, ...]] = ()
    #: 列级脱敏声明：``{字段名: (允许看明文的角色, ...)}``。
    __masked_fields__: ClassVar[dict[str, tuple[str, ...]]] = {}
    #: 可选的显式掩码值：``{字段名: 掩码值}``。
    __mask_defaults__: ClassVar[dict[str, Any]] = {}
    #: 显式声明的高频查询表达式索引字段（受 ``masked_fields ⊥ indexed_fields`` 防侧信道门禁约束）。
    __indexed_fields__: ClassVar[tuple[str, ...]] = ()
    #: 是否为聚合根：纯声明式导航元数据，由模型作者显式声明，
    #: 不从图拓扑 / 归属 / 主键 / 类型名 / 连边情况推断。
    __aggregate_root__: ClassVar[bool] = False
    #: 外部源平面是否只读：为 True 时允许 SnapshotIngestionDriver 写入外部快照，
    #: 禁止任何 Action 修改该对象类型的外部源字段、创建/删除底表行或写入非自有关系。
    __read_only_source__: ClassVar[bool] = False
    #: 抽象类型标记：仅看当前类自身 ``__dict__``（不沿 MRO 自动传递到具体子类），
    #: 注册到 ``spec.abstract_types`` 供子本体继承与多态遍历，不对应具体对象表。
    __abstract__: ClassVar[bool] = False
    #: 只追加不可变事实标记：一旦 create 落库，禁止后续 Action update/delete（时光机冲正除外）。
    __append_only__: ClassVar[bool] = False
    #: 可选声明式视图标签，用于 Scoped OSDK View 按上下文投影裁剪。
    __view_tags__: ClassVar[tuple[str, ...]] = ()
    #: 从字段 ``ObjectProperty[...]`` 注解自动提取的关系索引（按类型隔离）。
    __object_properties__: ClassVar[dict[str, "ObjectProperty"]] = {}
    #: 跨领域声明式约束默认值（由 ObjectTypeDef 正式收编）。
    __status_field__: ClassVar[str | None] = None
    __initial_statuses__: ClassVar[tuple[str, ...] | None] = None
    __transitions__: ClassVar[dict[str, tuple[str, ...]]] = {}
    __deletable_statuses__: ClassVar[tuple[str, ...] | None] = None
    __non_negative_fields__: ClassVar[tuple[str, ...]] = ()
    #: M1 上位原型自定义类元数据扩展属性名列表，注册时自动收口到 ObjectTypeDef.extensions。
    __meta_extension_attrs__: ClassVar[tuple[str, ...]] = ()

    @classmethod
    def __pydantic_init_subclass__(cls, **kwargs: Any) -> None:
        super().__pydantic_init_subclass__(**kwargs)
        if "__object_properties__" not in cls.__dict__:
            cls.__object_properties__ = {}

    # -- identity ----------------------------------------------------------
    @classmethod
    def object_type_name(cls) -> str:
        return cls.__name__

    @classmethod
    def primary_key_name(cls) -> str:
        return getattr(cls, "__primary_key__", "id")

    @classmethod
    def owned_spec(cls) -> bool | dict[str, Any]:
        """Return the field-level sovereignty declaration."""
        return getattr(cls, "__owned__", False)

    @classmethod
    def is_fully_owned(cls) -> bool:
        return cls.owned_spec() is True

    @classmethod
    def owned_field_defaults(cls) -> dict[str, Any]:
        owned = cls.owned_spec()
        if isinstance(owned, dict):
            return dict(owned)
        return {}

    @classmethod
    def is_aggregate_root(cls) -> bool:
        """聚合根是**声明**出来的，不是从图结构推断出来的。"""
        return bool(getattr(cls, "__aggregate_root__", False))

    @classmethod
    def is_read_only_source(cls) -> bool:
        """外部源平面是否声明为只读（仅允许快照摄入，禁止 Action 改写）。"""
        return bool(getattr(cls, "__read_only_source__", False))

    @classmethod
    def is_abstract(cls) -> bool:
        """仅检查当前类自身 ``__dict__`` 是否声明为抽象类型（不沿 MRO 传染给子类）。"""
        return bool(cls.__dict__.get("__abstract__", False))

    @classmethod
    def is_append_only(cls) -> bool:
        """对象是否声明为只追加不可变事实（沿 MRO 继承，子类可覆写）。"""
        return bool(getattr(cls, "__append_only__", False))

    @classmethod
    def ontology_superclasses(cls) -> list[str]:
        """沿 MRO 返回继承的上位 ``OntologyObject`` 类名列表（不含 ``OntologyObject`` 自身）。"""
        return [
            base.__name__
            for base in cls.__mro__[1:]
            if isinstance(base, type)
            and issubclass(base, OntologyObject)
            and base is not OntologyObject
        ]

    @classmethod
    def type_metadata(cls) -> dict[str, Any]:
        """``ontology_registry`` 持久化的 TYPE 元数据（JSON 安全，不含实例值）。"""
        return {
            "name": cls.__name__,
            "primary_key": cls.primary_key_name(),
            "title": getattr(cls, "__title__", None),
            "security_tag_fields": list(
                getattr(cls, "__security_tag_fields__", ()) or ()
            ),
            "aggregate_root": cls.is_aggregate_root(),
            "append_only": cls.is_append_only(),
        }

    def primary_key_value(self) -> str:
        value = getattr(self, self.primary_key_name(), None)
        if value is None or str(value) == "":
            raise ValueError(
                f"{type(self).__name__}.{self.primary_key_name()} is empty; "
                "a primary key is required"
            )
        return str(value)

    # -- presentation ------------------------------------------------------
    def title_value(self) -> str | None:
        title_field = getattr(type(self), "__title__", None)
        if not title_field:
            return None
        value = getattr(self, title_field, None)
        return None if value is None else str(value)

    def security_tags(self) -> list[str]:
        """Derive ``field:value`` security tags from configured fields (fail-closed on unassigned)."""
        return _compute_security_tags(
            self, tuple(getattr(type(self), "__security_tag_fields__", ()) or ())
        )

    # -- serialization -----------------------------------------------------
    def to_properties(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def source_properties(self) -> dict[str, Any]:
        """Base-row payload: strip every field declared in ``__owned__``."""
        data = self.to_properties()
        for field_name in self.owned_field_defaults():
            data.pop(field_name, None)
        return data


# 向后兼容别名：指向同一个类对象（绝不建空子类，守住 Gate 2c）。
ObjectType = OntologyObject


class ObjectTypeDef(BaseModel):
    """Immutable M2 descriptor for one registered OntologyObject class inside an OntologySpec."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    name: str
    model_cls: type[OntologyObject]
    abstract: bool = False
    superclasses: tuple[str, ...] = ()
    extends_type: str | None = None

    primary_key: str = "id"
    title_field: str | None = None
    aggregate_root: bool = False
    view_tags: tuple[str, ...] = ()

    owned: bool | dict[str, Any] = False
    read_only_source: bool = False
    append_only: bool = False
    interfaces: tuple[str, ...] = ()
    security_tag_fields: tuple[str, ...] = ()
    masked_fields: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    mask_defaults: dict[str, Any] = Field(default_factory=dict)
    indexed_fields: tuple[str, ...] = ()

    object_properties: dict[str, "ObjectProperty"] = Field(default_factory=dict)

    status_field: str | None = None
    initial_statuses: tuple[str, ...] | None = None
    transitions: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    deletable_statuses: tuple[str, ...] | None = None
    non_negative_fields: tuple[str, ...] = ()

    extensions: dict[str, Any] = Field(default_factory=dict)

    @property
    def is_fully_owned(self) -> bool:
        return self.owned is True

    def owned_spec(self) -> bool | dict[str, Any]:
        if isinstance(self.owned, dict):
            return dict(self.owned)
        return self.owned

    def owned_field_defaults(self) -> dict[str, Any]:
        if isinstance(self.owned, dict):
            return dict(self.owned)
        return {}

    def type_metadata(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "primary_key": self.primary_key,
            "title": self.title_field,
            "security_tag_fields": list(self.security_tag_fields),
            "aggregate_root": self.aggregate_root,
            "append_only": self.append_only,
        }

    def primary_key_value(self, obj: OntologyObject) -> str:
        value = getattr(obj, self.primary_key, None)
        if value is None or str(value) == "":
            raise ValueError(
                f"{self.name}.{self.primary_key} is empty; a primary key is required"
            )
        return str(value)

    def title_value(self, obj: OntologyObject) -> str | None:
        if not self.title_field:
            return None
        value = getattr(obj, self.title_field, None)
        return None if value is None else str(value)

    def security_tags(self, obj: OntologyObject) -> list[str]:
        return _compute_security_tags(obj, self.security_tag_fields)

    def source_properties(self, obj: OntologyObject) -> dict[str, Any]:
        data = obj.to_properties()
        for field_name in self.owned_field_defaults():
            data.pop(field_name, None)
        return data

    def with_object_property(self, prop: "ObjectProperty") -> "ObjectTypeDef":
        if not prop.field:
            return self
        new_props = dict(self.object_properties)
        new_props[prop.field] = prop
        return self.model_copy(update={"object_properties": new_props})

    def evolve(self, **updates: Any) -> "ObjectTypeDef":
        clean = dict(updates)
        if "masked_fields" in clean and clean["masked_fields"] is not None:
            clean["masked_fields"] = {
                str(k): tuple(v or ()) for k, v in dict(clean["masked_fields"]).items()
            }
        if "mask_defaults" in clean and clean["mask_defaults"] is not None:
            clean["mask_defaults"] = dict(clean["mask_defaults"])
        if "owned" in clean and isinstance(clean["owned"], dict):
            clean["owned"] = dict(clean["owned"])
        if "transitions" in clean and clean["transitions"] is not None:
            clean["transitions"] = {
                str(k): tuple(v) for k, v in dict(clean["transitions"]).items()
            }
        if "object_properties" in clean and clean["object_properties"] is not None:
            clean["object_properties"] = dict(clean["object_properties"])
        if "extensions" in clean and clean["extensions"] is not None:
            clean["extensions"] = copy.deepcopy(dict(clean["extensions"]))
        nxt = self.model_copy(update=clean)
        if nxt.read_only_source and nxt.is_fully_owned:
            raise ValueError(
                f"{nxt.name}: read_only_source=True cannot be combined "
                "with owned=True (fully owned types have no external source)"
            )
        overlap = set(nxt.indexed_fields) & set(nxt.masked_fields)
        if overlap:
            raise InvariantError(
                f"object type {nxt.name}.{sorted(overlap)[0]!r} is masked and cannot be indexed "
                "(masked_fields ⊥ indexed_fields side-channel gate)",
                code="MASKED_FIELD_INDEX_FORBIDDEN",
            )
        return nxt

    def derive_subclass(
        self,
        *,
        extra_fields: Mapping[str, tuple[Any, Any]] | None = None,
        module: str = "open_ontology_overlay",
    ) -> type[OntologyObject]:
        cloned: type[OntologyObject] = create_model(
            self.name,
            __base__=self.model_cls,
            __module__=module,
            **dict(extra_fields or {}),
        )
        cloned.__primary_key__ = self.primary_key
        cloned.__title__ = self.title_field
        cloned.__aggregate_root__ = self.aggregate_root
        cloned.__append_only__ = self.append_only
        cloned.__read_only_source__ = self.read_only_source
        cloned.__owned__ = copy.deepcopy(self.owned) if isinstance(self.owned, dict) else self.owned
        cloned.__interfaces__ = tuple(self.interfaces)
        cloned.__security_tag_fields__ = tuple(self.security_tag_fields)
        cloned.__masked_fields__ = {k: tuple(v) for k, v in self.masked_fields.items()}
        cloned.__mask_defaults__ = dict(self.mask_defaults)
        cloned.__indexed_fields__ = tuple(self.indexed_fields)
        cloned.__view_tags__ = tuple(self.view_tags)
        cloned.__status_field__ = self.status_field
        cloned.__initial_statuses__ = self.initial_statuses
        cloned.__transitions__ = {k: tuple(v) for k, v in self.transitions.items()}
        cloned.__deletable_statuses__ = self.deletable_statuses
        cloned.__non_negative_fields__ = tuple(self.non_negative_fields)
        cloned.__object_properties__ = dict(self.object_properties)
        if self.abstract:
            cloned.__abstract__ = True
        if self.extends_type:
            cloned.__extends_type__ = self.extends_type
        meta_attrs = tuple(getattr(self.model_cls, "__meta_extension_attrs__", ()) or ())
        for attr in meta_attrs:
            ext_key = attr.strip("_") or attr
            if ext_key in self.extensions:
                setattr(cloned, attr, copy.deepcopy(self.extensions[ext_key]))
        return cloned


@dataclass(frozen=True)
class _AutoIDMeta:
    prefix: str = ""


AutoID = Annotated[
    str,
    _AutoIDMeta(),
    WithJsonSchema({"type": "string", "auto_generated": True}),
]


@dataclass(frozen=True)
class _ActorRefMeta:
    role: str | None = None


class ActorRef(str):
    """Pydantic-native actor identifier field annotation (optionally role-scoped via ``ActorRef['role']``)."""

    @classmethod
    def __get_pydantic_core_schema__(cls, _source: Any, handler: Any) -> Any:
        return handler(str)

    @classmethod
    def __get_pydantic_json_schema__(cls, core_schema: Any, handler: Any) -> dict[str, Any]:
        js = dict(handler(core_schema))
        js.update({"type": "string", "property_kind": "actor_ref"})
        return js

    @classmethod
    def __class_getitem__(cls, role: str) -> Any:
        clean_role = str(role or "").strip()
        if clean_role:
            return Annotated[
                str,
                _ActorRefMeta(role=clean_role),
                WithJsonSchema(
                    {
                        "type": "string",
                        "property_kind": "actor_ref",
                        "actor_role": clean_role,
                    }
                ),
            ]
        return Annotated[
            str,
            _ActorRefMeta(role=None),
            WithJsonSchema({"type": "string", "property_kind": "actor_ref"}),
        ]


def _extract_actor_ref_from_annotation(annotation: Any) -> tuple[bool, str | None]:
    if annotation is None:
        return False, None
    if annotation is ActorRef:
        return True, None
    found = _walk_annotation_meta(annotation, _ActorRefMeta)
    if isinstance(found, _ActorRefMeta):
        return True, found.role
    origin = get_origin(annotation)
    if origin in (Union, _types.UnionType):
        for arg in get_args(annotation):
            if arg is type(None):
                continue
            hit, role = _extract_actor_ref_from_annotation(arg)
            if hit:
                return True, role
    return False, None


def extract_actor_ref_meta(info: FieldInfo) -> tuple[bool, str | None]:
    """Return ``(is_actor_ref, scoped_role)`` from a Pydantic ``FieldInfo``."""
    for meta in info.metadata:
        if isinstance(meta, _ActorRefMeta):
            return True, meta.role
    hit, role = _extract_actor_ref_from_annotation(info.annotation)
    if hit:
        return True, role
    extra = info.json_schema_extra
    if isinstance(extra, dict) and extra.get("property_kind") == "actor_ref":
        raw_role = str(extra.get("actor_role") or "").strip()
        return True, (raw_role or None)
    return False, None


@dataclass(frozen=True)
class _ObjectPropertyMeta:
    range: str
    multiple: bool = False
    property_name: str | None = None
    owned: bool | None = None
    composition: bool = False


def _resolve_target_name(target: Any) -> str:
    if isinstance(target, str):
        return target
    if hasattr(target, "__forward_arg__"):
        return str(target.__forward_arg__)
    if hasattr(target, "__name__"):
        return str(target.__name__)
    raise TypeError(
        f"ObjectProperty[...] expects an ObjectType class or name, got {target!r}"
    )


def _walk_annotation_meta(annotation: Any, target_cls: type[Any]) -> Any | None:
    if annotation is None:
        return None
    for item in getattr(annotation, "__metadata__", ()) or ():
        if isinstance(item, target_cls):
            return item
    origin = get_origin(annotation)
    if origin is Annotated:
        args = get_args(annotation)
        for meta in args[1:]:
            if isinstance(meta, target_cls):
                return meta
        if args:
            return _walk_annotation_meta(args[0], target_cls)
    if origin in (Union, _types.UnionType):
        for arg in get_args(annotation):
            if arg is type(None):
                continue
            found = _walk_annotation_meta(arg, target_cls)
            if found is not None:
                return found
    return None


def extract_auto_id_meta(info: FieldInfo) -> bool:
    for meta in info.metadata:
        if isinstance(meta, _AutoIDMeta):
            return True
        js = getattr(meta, "json_schema", None)
        if isinstance(js, dict) and js.get("auto_generated"):
            return True
    if _walk_annotation_meta(info.annotation, _AutoIDMeta) is not None:
        return True
    extra = info.json_schema_extra
    if isinstance(extra, dict) and extra.get("auto_generated"):
        return True
    return False


def extract_object_property_details(info: FieldInfo) -> _ObjectPropertyMeta | None:
    """Extract full ``_ObjectPropertyMeta`` (including ``composition``) from a FieldInfo."""
    for meta in info.metadata:
        if isinstance(meta, _ObjectPropertyMeta):
            return meta
    found = _walk_annotation_meta(info.annotation, _ObjectPropertyMeta)
    if isinstance(found, _ObjectPropertyMeta):
        return found
    extra = info.json_schema_extra
    if isinstance(extra, dict) and extra.get("property_kind") == "object" and extra.get("range"):
        return _ObjectPropertyMeta(
            range=str(extra["range"]),
            multiple=bool(extra.get("multiple", False)),
            composition=bool(extra.get("composition", False)),
        )
    return None


def extract_object_property_meta(info: FieldInfo) -> tuple[str, bool] | None:
    details = extract_object_property_details(info)
    if details is None:
        return None
    return details.range, details.multiple


class ObjectProperty(BaseModel):
    """OWL object property declaration & type annotation helper.

    As a field annotation on an :class:`ObjectType` or parameter model::

        assignee: ObjectProperty[Member] | None = None
        waits_for: ObjectProperty[tuple[Card, ...]] = ()
        parent_id: ObjectProperty.composed_of(Parent)

    As an explicit M2 descriptor (for many-to-many or unattached relations)::

        ObjectProperty(name="feeds", domain="ScrapLot", range="SteelCoil", cardinality="many-to-many")
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    domain: str
    range: str
    cardinality: Literal[
        "one-to-one", "one-to-many", "many-to-one", "many-to-many"
    ] = "many-to-many"
    owned: bool = False
    composition: bool = False
    field: str | None = None
    description: str = ""

    @classmethod
    def composed_of(cls, item: Any) -> Any:
        """Annotate a single-parent FK whose lifecycle is owned as 1:N composition."""
        origin = get_origin(item)
        if origin in (tuple, list, set, frozenset):
            raise TypeError("ObjectProperty.composed_of(Parent) expects a single parent ObjectType")
        target_name = _resolve_target_name(item)
        return Annotated[
            str,
            _ObjectPropertyMeta(range=target_name, multiple=False, composition=True),
            WithJsonSchema(
                {
                    "type": "string",
                    "property_kind": "object",
                    "range": target_name,
                    "multiple": False,
                    "composition": True,
                }
            ),
        ]

    @field_validator("domain", "range", mode="before")
    @classmethod
    def _coerce_type_name(cls, value: Any) -> str:
        return value.__name__ if isinstance(value, type) else str(value)

    @field_validator("cardinality", mode="before")
    @classmethod
    def _coerce_cardinality(cls, value: Any) -> str:
        return str(value).replace("_", "-")

    @classmethod
    def __class_getitem__(cls, item: Any) -> Any:
        origin = get_origin(item)
        if origin in (tuple, list, set, frozenset):
            args = get_args(item)
            if not args:
                raise TypeError("ObjectProperty[tuple[Target, ...]] requires a target type")
            target_name = _resolve_target_name(args[0])
            return Annotated[
                tuple[str, ...],
                _ObjectPropertyMeta(range=target_name, multiple=True),
                WithJsonSchema(
                    {
                        "type": "array",
                        "items": {"type": "string"},
                        "property_kind": "object",
                        "range": target_name,
                        "multiple": True,
                    }
                ),
            ]
        target_name = _resolve_target_name(item)
        return Annotated[
            str,
            _ObjectPropertyMeta(range=target_name, multiple=False),
            WithJsonSchema(
                {
                    "type": "string",
                    "property_kind": "object",
                    "range": target_name,
                    "multiple": False,
                }
            ),
        ]


class InterfaceType(BaseModel):
    """跨对象类型的多态接口声明（Palantir OSv2 Interface）。

    实现该接口的 ``ObjectType`` 必须在 ``__interfaces__`` 中列出接口名，
    并至少声明 ``required_fields`` 里的全部字段。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    required_fields: tuple[str, ...] = ()
    description: str = ""


class RoleDef(BaseModel):
    """Declarative role definition belonging to an ontology model (M1).

    Declares a named role in the ontology's authorization vocabulary, partitioning
    system-internal roles (optionally exposed as external-facing front-desk windows)
    from system-external actor roles.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    description: str = ""
    kind: Literal["internal", "external"] = "internal"
    accepts_external: bool = False
    allowed_target_roles: tuple[str, ...] = ()
    allowed_delegate_roles: tuple[str, ...] = ()
    disclosure_view: str = ""
    sop: str = ""

    @model_validator(mode="after")
    def _validate_boundary_flags(self) -> "RoleDef":
        clean_targets = tuple(
            dict.fromkeys(str(r).strip() for r in self.allowed_target_roles if str(r).strip())
        )
        if clean_targets != self.allowed_target_roles:
            object.__setattr__(self, "allowed_target_roles", clean_targets)
        clean_delegates = tuple(
            dict.fromkeys(str(r).strip() for r in self.allowed_delegate_roles if str(r).strip())
        )
        if clean_delegates != self.allowed_delegate_roles:
            object.__setattr__(self, "allowed_delegate_roles", clean_delegates)
        clean_disclosure = str(self.disclosure_view or "").strip()
        if clean_disclosure != self.disclosure_view:
            object.__setattr__(self, "disclosure_view", clean_disclosure)
        clean_sop = str(self.sop or "").strip()
        if clean_sop != self.sop:
            object.__setattr__(self, "sop", clean_sop)
        if self.kind == "external" and self.accepts_external:
            raise ValueError(f"external role {self.name!r} cannot set accepts_external=True")
        if self.kind == "external" and clean_delegates:
            raise ValueError(
                f"external role {self.name!r} cannot specify allowed_delegate_roles; "
                "only internal roles declare allowed_delegate_roles"
            )
        if self.kind == "internal" and clean_targets:
            raise ValueError(
                f"internal role {self.name!r} cannot specify allowed_target_roles; "
                "only external roles declare allowed_target_roles"
            )
        if self.kind != "external" and clean_disclosure:
            raise ValueError(
                f"internal role {self.name!r} cannot specify disclosure_view; "
                "only external roles declare disclosure_view"
            )
        if self.kind == "external" and clean_sop:
            raise ValueError(
                f"external role {self.name!r} cannot specify sop; only internal roles declare sop"
            )
        return self


class ScopedViewSpec(BaseModel):
    """Declarative consumption-layer projection (Scoped OSDK View) over an OntologySpec.

    Constrains which object types, actions, and functions a downstream consumer
    role or bounded context sees while preserving full underlying spec invariants.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    description: str = ""
    roles: tuple[str, ...] = ()
    view_tags: tuple[str, ...] = ()
    object_types: tuple[str, ...] = ()
    actions: tuple[str, ...] = ()
    functions: tuple[str, ...] = ()
    include_reachable_objects: bool = True


# ---------------------------------------------------------------------------
# Function / edit-function / action declarations
# ---------------------------------------------------------------------------
class FunctionDef(BaseModel):
    """Read-only computation registered on the spec."""

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid")

    name: str
    params: Any  # type[BaseModel]
    handler: Any  # Callable[[EditBatch, BaseModel], Any]
    description: str = ""
    read_only: bool = True
    view_tags: tuple[str, ...] = ()


class EditFunctionDef(BaseModel):
    """Atomic Turing-complete write transformation kernel (free of governance shell)."""

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid")

    name: str
    params: Any  # type[BaseModel]
    handler: Any  # Callable[[EditBatch, BaseModel], Any]
    description: str = ""
    touched_object_types: tuple[str, ...] = ()


class ActionDef(BaseModel):
    """Governed kinetic action registered on the spec."""

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid")

    name: str
    params: Any  # type[BaseModel]
    handler: Any  # Callable[[EditBatch, BaseModel], None]
    implementation_kind: Literal["edit_function"] = "edit_function"
    edit_function: str | None = None
    allowed_roles: tuple[str, ...] = ()
    revert_roles: tuple[str, ...] = ()
    allow_external_origin: bool = True
    allowed_external_roles: tuple[str, ...] = ()
    affects_source: bool = True
    visibility: Literal["public", "private"] = "public"
    description: str = ""
    view_tags: tuple[str, ...] = ()
    touched_object_types: tuple[str, ...] = ()
    submission_criteria: tuple[Any, ...] = ()

    @model_validator(mode="after")
    def _validate_implementation_binding(self) -> "ActionDef":
        if not isinstance(self.edit_function, str) or not self.edit_function.strip():
            raise ValueError(
                f"ActionDef {self.name!r} with implementation_kind='edit_function' "
                "requires a non-empty edit_function name"
            )
        clean_ext = tuple(
            dict.fromkeys(str(r).strip() for r in self.allowed_external_roles if str(r).strip())
        )
        if clean_ext != self.allowed_external_roles:
            object.__setattr__(self, "allowed_external_roles", clean_ext)
        if not self.allow_external_origin and clean_ext:
            raise ValueError(
                f"ActionDef {self.name!r} cannot specify allowed_external_roles "
                "when allow_external_origin=False"
            )
        return self


class AutomationDef(BaseModel):
    """事件驱动的条件反射声明（Palantir OSv2 Automation）。

    ``handler(runtime, obj, actor)`` 可以自由调用 ``runtime.call_function`` /
    ``runtime.submit_action``；返回值会原样记入触发历史。
    """

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid")

    name: str
    watch_object_type: str
    condition: Any  # Callable[[ObjectType], bool]
    handler: Any  # Callable[[OntologyRuntime, ObjectType, Actor], dict | None]
    description: str = ""


class InvariantDef(BaseModel):
    """Post-state invariant registered on the spec."""

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid")

    name: str
    handler: Any  # Callable[[InvariantView], Any]
    code: str | None = None
    description: str = ""


class TransitionInvariantDef(BaseModel):
    """State-transition invariant evaluated over ``ObjectDiff`` and post-state."""

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid")

    name: str
    handler: Any  # Callable[[ObjectDiff, InvariantView], Any] | Callable[[ObjectDiff], Any]
    code: str | None = None
    description: str = ""


def _object_mro_ancestors(cls: type[OntologyObject]) -> list[type[OntologyObject]]:
    return [
        base
        for base in reversed(cls.__mro__)
        if isinstance(base, type)
        and issubclass(base, OntologyObject)
        and base is not OntologyObject
    ]


def _merge_tuple_attr(ancestors: list[type[OntologyObject]], attr: str) -> tuple[str, ...]:
    merged: list[str] = []
    for base in ancestors:
        for item in base.__dict__.get(attr, ()) or ():
            if item not in merged:
                merged.append(item)
    return tuple(merged)


def _merge_dict_attr(
    ancestors: list[type[OntologyObject]],
    attr: str,
    valid_fields: Any,
    *,
    coerce_value: Callable[[Any], Any] | None = None,
) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for base in ancestors:
        raw = base.__dict__.get(attr)
        if not isinstance(raw, dict):
            continue
        for key, value in raw.items():
            if key in valid_fields:
                merged[key] = coerce_value(value) if coerce_value else value
    return merged


def _resolve_merged_owned(
    ancestors: list[type[OntologyObject]],
    valid_fields: Any,
) -> Any:
    if not ancestors:
        return False
    cls = ancestors[-1]
    own_local = cls.__dict__.get("__owned__", _UNSET)
    if isinstance(own_local, bool):
        return own_local
    if isinstance(own_local, dict):
        merged_owned = _merge_dict_attr(ancestors[:-1], "__owned__", valid_fields)
        merged_owned.update(own_local)
        return merged_owned

    dict_ancestors: list[dict[str, Any]] = []
    for base in reversed(ancestors[:-1]):
        val = base.__dict__.get("__owned__", _UNSET)
        if isinstance(val, bool):
            if not dict_ancestors:
                return val
            break
        if isinstance(val, dict):
            dict_ancestors.append(val)
    if dict_ancestors:
        merged_owned: dict[str, Any] = {}
        for raw in reversed(dict_ancestors):
            for key, value in raw.items():
                if key in valid_fields:
                    merged_owned[key] = value
        return merged_owned
    return _UNSET


def _merge_extension_attr(ancestors: list[type[OntologyObject]], attr: str) -> Any:
    values = [base.__dict__.get(attr, _UNSET) for base in ancestors if attr in base.__dict__]
    if not values:
        return _UNSET
    if all(isinstance(v, dict) for v in values):
        merged_dict: dict[str, Any] = {}
        for v in values:
            merged_dict.update(copy.deepcopy(v))
        return merged_dict
    if all(isinstance(v, (tuple, list)) for v in values):
        merged_list: list[Any] = []
        for v in values:
            for item in v:
                if item not in merged_list:
                    merged_list.append(item)
        return tuple(merged_list)
    return copy.deepcopy(values[-1])


def _build_object_type_def(
    cls: type[OntologyObject],
    *,
    existing_props: Mapping[str, ObjectProperty] | None = None,
    registered_defs: Mapping[str, ObjectTypeDef] | None = None,
    primary_key: str | Any = _UNSET,
    title_field: str | None | Any = _UNSET,
    aggregate_root: bool | Any = _UNSET,
    abstract: bool | Any = _UNSET,
    append_only: bool | Any = _UNSET,
    read_only_source: bool | Any = _UNSET,
    owned: bool | dict[str, Any] | Any = _UNSET,
    interfaces: Sequence[str] | Any = _UNSET,
    security_tag_fields: Sequence[str] | Any = _UNSET,
    masked_fields: Mapping[str, Sequence[str]] | Any = _UNSET,
    mask_defaults: Mapping[str, Any] | Any = _UNSET,
    indexed_fields: Sequence[str] | Any = _UNSET,
    view_tags: Sequence[str] | Any = _UNSET,
    status_field: str | None | Any = _UNSET,
    initial_statuses: Sequence[str] | None | Any = _UNSET,
    transitions: Mapping[str, Sequence[str]] | Any = _UNSET,
    deletable_statuses: Sequence[str] | None | Any = _UNSET,
    non_negative_fields: Sequence[str] | Any = _UNSET,
    extends_type: str | None | Any = _UNSET,
    extensions: Mapping[str, Any] | Any = _UNSET,
) -> ObjectTypeDef:
    """Resolve an immutable ``ObjectTypeDef`` from ``cls`` MRO and explicit overrides without mutating ``cls``."""
    ancestors = _object_mro_ancestors(cls)
    valid_fields = cls.model_fields
    reg_defs = registered_defs or {}

    def _resolve_scalar(cls_attr: str, def_attr: str, default: Any) -> Any:
        val = default
        for base in ancestors:
            if cls_attr in base.__dict__:
                val = base.__dict__[cls_attr]
            elif base is not cls and base.__name__ in reg_defs:
                val = getattr(reg_defs[base.__name__], def_attr)
        return val

    def _merge_tuple_with_defs(cls_attr: str, def_attr: str) -> tuple[str, ...]:
        merged: list[str] = []
        for base in ancestors:
            if base is not cls and base.__name__ in reg_defs:
                for item in getattr(reg_defs[base.__name__], def_attr, ()) or ():
                    if item not in merged:
                        merged.append(item)
            for item in base.__dict__.get(cls_attr, ()) or ():
                if item not in merged:
                    merged.append(item)
        return tuple(merged)

    def _merge_dict_with_defs(
        cls_attr: str,
        def_attr: str,
        *,
        filter_fields: bool = True,
        coerce_value: Callable[[Any], Any] | None = None,
    ) -> dict[str, Any]:
        merged: dict[str, Any] = {}
        for base in ancestors:
            if base is not cls and base.__name__ in reg_defs:
                raw_def = getattr(reg_defs[base.__name__], def_attr, None)
                if isinstance(raw_def, dict):
                    for key, value in raw_def.items():
                        if not filter_fields or key in valid_fields:
                            merged[key] = coerce_value(value) if coerce_value else value
            raw = base.__dict__.get(cls_attr)
            if isinstance(raw, dict):
                for key, value in raw.items():
                    if not filter_fields or key in valid_fields:
                        merged[key] = coerce_value(value) if coerce_value else value
        return merged

    if owned is not _UNSET:
        eff_owned: bool | dict[str, Any] = copy.deepcopy(owned) if isinstance(owned, dict) else bool(owned)
    else:
        eff_owned = False
        for base in ancestors:
            if "__owned__" in base.__dict__:
                bval = base.__dict__["__owned__"]
            elif base is not cls and base.__name__ in reg_defs:
                bval = reg_defs[base.__name__].owned
            else:
                continue
            if isinstance(bval, bool):
                eff_owned = bval
            elif isinstance(bval, dict):
                base_dict = dict(eff_owned) if isinstance(eff_owned, dict) else {}
                for k, v in bval.items():
                    if k in valid_fields:
                        base_dict[k] = v
                eff_owned = base_dict

    eff_interfaces = (
        tuple(interfaces)
        if interfaces is not _UNSET
        else _merge_tuple_with_defs("__interfaces__", "interfaces")
    )
    eff_masked = (
        {str(k): tuple(v or ()) for k, v in dict(masked_fields).items()}
        if masked_fields is not _UNSET
        else _merge_dict_with_defs(
            "__masked_fields__", "masked_fields", coerce_value=lambda v: tuple(v or ())
        )
    )
    eff_mask_defaults = (
        dict(mask_defaults)
        if mask_defaults is not _UNSET
        else _merge_dict_with_defs("__mask_defaults__", "mask_defaults")
    )
    eff_indexed = (
        tuple(indexed_fields)
        if indexed_fields is not _UNSET
        else _merge_tuple_with_defs("__indexed_fields__", "indexed_fields")
    )
    eff_sec_tags = (
        tuple(security_tag_fields)
        if security_tag_fields is not _UNSET
        else _merge_tuple_with_defs("__security_tag_fields__", "security_tag_fields")
    )
    eff_non_neg = (
        tuple(non_negative_fields)
        if non_negative_fields is not _UNSET
        else _merge_tuple_with_defs("__non_negative_fields__", "non_negative_fields")
    )
    eff_view_tags = (
        tuple(view_tags)
        if view_tags is not _UNSET
        else _merge_tuple_with_defs("__view_tags__", "view_tags")
    )

    raw_init = _resolve_scalar("__initial_statuses__", "initial_statuses", None)
    eff_init = (
        (tuple(initial_statuses) if initial_statuses is not None else None)
        if initial_statuses is not _UNSET
        else (tuple(raw_init) if raw_init is not None else None)
    )
    raw_del = _resolve_scalar("__deletable_statuses__", "deletable_statuses", None)
    eff_del = (
        (tuple(deletable_statuses) if deletable_statuses is not None else None)
        if deletable_statuses is not _UNSET
        else (tuple(raw_del) if raw_del is not None else None)
    )
    eff_trans = (
        {str(k): tuple(v) for k, v in dict(transitions).items()}
        if transitions is not _UNSET
        else _merge_dict_with_defs(
            "__transitions__", "transitions", filter_fields=False, coerce_value=lambda v: tuple(v)
        )
    )

    eff_extensions: dict[str, Any] = {}
    for base in ancestors:
        if base is not cls and base.__name__ in reg_defs:
            for k, v in reg_defs[base.__name__].extensions.items():
                eff_extensions[k] = copy.deepcopy(v)
    for attr in _merge_tuple_attr(ancestors, "__meta_extension_attrs__"):
        ext_val = _merge_extension_attr(ancestors, attr)
        if ext_val is not _UNSET:
            ext_key = attr.strip("_") or attr
            eff_extensions[ext_key] = ext_val
    if extensions is not _UNSET and extensions is not None:
        for k, v in dict(extensions).items():
            eff_extensions[str(k)] = copy.deepcopy(v)

    return ObjectTypeDef(
        name=cls.__name__,
        model_cls=cls,
        abstract=cls.is_abstract() if abstract is _UNSET else bool(abstract),
        superclasses=tuple(cls.ontology_superclasses()),
        extends_type=_resolve_scalar("__extends_type__", "extends_type", None) if extends_type is _UNSET else extends_type,
        primary_key=str(_resolve_scalar("__primary_key__", "primary_key", "id")) if primary_key is _UNSET else str(primary_key),
        title_field=_resolve_scalar("__title__", "title_field", None) if title_field is _UNSET else title_field,
        aggregate_root=bool(_resolve_scalar("__aggregate_root__", "aggregate_root", False)) if aggregate_root is _UNSET else bool(aggregate_root),
        view_tags=eff_view_tags,
        owned=eff_owned,
        read_only_source=bool(_resolve_scalar("__read_only_source__", "read_only_source", False)) if read_only_source is _UNSET else bool(read_only_source),
        append_only=bool(_resolve_scalar("__append_only__", "append_only", False)) if append_only is _UNSET else bool(append_only),
        interfaces=eff_interfaces,
        security_tag_fields=eff_sec_tags,
        masked_fields=eff_masked,
        mask_defaults=eff_mask_defaults,
        indexed_fields=eff_indexed,
        object_properties=dict(existing_props or {}),
        status_field=_resolve_scalar("__status_field__", "status_field", None) if status_field is _UNSET else status_field,
        initial_statuses=eff_init,
        transitions=eff_trans,
        deletable_statuses=eff_del,
        non_negative_fields=eff_non_neg,
        extensions=eff_extensions,
    )


def _merge_role_defs(
    existing: RoleDef,
    incoming: RoleDef,
    *,
    strict_conflict: bool = True,
) -> RoleDef:
    """Monotonically merge same-named RoleDefs across spec inheritance/composition."""
    if existing == incoming:
        return existing
    if existing.kind != incoming.kind:
        raise ValueError(
            f"conflicting role {existing.name!r} kind conflict when extending OntologySpec: "
            f"{existing.kind!r} vs {incoming.kind!r}"
        )
    if existing.description and incoming.description and existing.description != incoming.description:
        raise ValueError(f"conflicting role {existing.name!r} when extending OntologySpec")
    if (
        existing.disclosure_view
        and incoming.disclosure_view
        and existing.disclosure_view != incoming.disclosure_view
    ):
        raise ValueError(
            f"conflicting role {existing.name!r} disclosure_view when extending OntologySpec: "
            f"{existing.disclosure_view!r} vs {incoming.disclosure_view!r}"
        )
    if (
        strict_conflict
        and existing.sop
        and incoming.sop
        and existing.sop != incoming.sop
    ):
        raise ValueError(
            f"conflicting role {existing.name!r} sop when extending OntologySpec"
        )
    if (
        strict_conflict
        and (
            existing.kind,
            existing.accepts_external,
            existing.allowed_target_roles,
            existing.allowed_delegate_roles,
            existing.disclosure_view,
        )
        == (
            incoming.kind,
            incoming.accepts_external,
            incoming.allowed_target_roles,
            incoming.allowed_delegate_roles,
            incoming.disclosure_view,
        )
        and existing.description != incoming.description
    ):
        raise ValueError(f"conflicting role {existing.name!r} when extending OntologySpec")
    if "external" in (existing.kind, incoming.kind) and (
        existing.accepts_external or incoming.accepts_external
    ):
        raise ValueError(f"conflicting role {existing.name!r} when extending OntologySpec")
    merged_kind: Literal["internal", "external"] = existing.kind
    merged_accepts = (
        bool(existing.accepts_external or incoming.accepts_external)
        if merged_kind == "internal"
        else False
    )
    merged_targets = tuple(
        dict.fromkeys([*existing.allowed_target_roles, *incoming.allowed_target_roles])
    )
    merged_delegates = (
        tuple(
            dict.fromkeys([*existing.allowed_delegate_roles, *incoming.allowed_delegate_roles])
        )
        if merged_kind == "internal"
        else ()
    )
    merged_disclosure = (
        incoming.disclosure_view or existing.disclosure_view
        if merged_kind == "external"
        else ""
    )
    merged_sop = (
        incoming.sop or existing.sop
        if merged_kind == "internal"
        else ""
    )
    merged_desc = incoming.description or existing.description
    return RoleDef(
        name=existing.name,
        description=merged_desc,
        kind=merged_kind,
        accepts_external=merged_accepts,
        allowed_target_roles=merged_targets,
        allowed_delegate_roles=merged_delegates,
        disclosure_view=merged_disclosure,
        sop=merged_sop,
    )


def _merge_spec_registry(
    target: dict[str, Any],
    source: dict[str, Any],
    *,
    kind: str,
    identity: bool = False,
) -> None:
    for name, incoming in source.items():
        if name in target:
            existing = target[name]
            if kind == "role" and isinstance(existing, RoleDef) and isinstance(incoming, RoleDef):
                target[name] = _merge_role_defs(existing, incoming, strict_conflict=True)
                continue
            conflict = existing is not incoming if identity else existing != incoming
            if conflict:
                raise ValueError(
                    f"conflicting {kind} {name!r} when extending OntologySpec"
                )
        target[name] = incoming


# ---------------------------------------------------------------------------
# Spec registry
# ---------------------------------------------------------------------------
class OntologySpec:
    """Declarative registry for object types, object properties, functions, actions."""

    def __init__(
        self,
        read_only_source: bool = False,
        *,
        extends: Sequence["OntologySpec"] = (),
    ) -> None:
        self.read_only_source: bool = bool(read_only_source)
        self.parents: list[OntologySpec] = []
        self.abstract_types: dict[str, type[OntologyObject]] = {}
        self.object_types: dict[str, type[OntologyObject]] = {}
        self.abstract_type_defs: dict[str, ObjectTypeDef] = {}
        self.object_type_defs: dict[str, ObjectTypeDef] = {}
        self.value_types: dict[str, type[ValueObject]] = {}
        self.value_type_defs: dict[str, ValueTypeDef] = {}
        self.object_properties: dict[str, ObjectProperty] = {}
        self.interfaces: dict[str, InterfaceType] = {}
        self.roles: dict[str, RoleDef] = {}
        self.views: dict[str, ScopedViewSpec] = {}
        self.functions: dict[str, FunctionDef] = {}
        self.edit_functions: dict[str, EditFunctionDef] = {}
        self.actions: dict[str, ActionDef] = {}
        self.automations: dict[str, AutomationDef] = {}
        self.invariants: dict[str, InvariantDef] = {}
        self.transition_invariants: dict[str, TransitionInvariantDef] = {}
        #: 本蓝图自己的展示词条（中文名等）。展示层会把这些词条动态合并，
        #: 因此新增一个业务本体不需要修改任何内核文件。
        #: 结构：``{"objects": {...}, "object_properties": {...}, "fields": {...}, ...}``
        self.display: dict[str, dict[str, str]] = {}
        for parent in extends:
            self.extend(parent)

    def extend(self, parent: "OntologySpec") -> "OntologySpec":
        """Inherit abstract types, object types, relations, roles, invariants, and display."""
        if not isinstance(parent, OntologySpec):
            raise TypeError(f"extend() expects an OntologySpec, got {parent!r}")
        if parent is self:
            raise ValueError("an OntologySpec cannot extend itself")
        if parent in self.parents:
            return self
        self.parents.append(parent)
        _merge_spec_registry(self.abstract_types, parent.abstract_types, kind="abstract type", identity=True)
        _merge_spec_registry(self.object_types, parent.object_types, kind="object type", identity=True)
        _merge_spec_registry(self.abstract_type_defs, parent.abstract_type_defs, kind="abstract type def")
        _merge_spec_registry(self.object_type_defs, parent.object_type_defs, kind="object type def")
        _merge_spec_registry(self.value_types, parent.value_types, kind="value type", identity=True)
        _merge_spec_registry(self.value_type_defs, parent.value_type_defs, kind="value type def")
        _merge_spec_registry(self.object_properties, parent.object_properties, kind="object property")
        _merge_spec_registry(self.interfaces, parent.interfaces, kind="interface")
        _merge_spec_registry(self.roles, parent.roles, kind="role")
        _merge_spec_registry(self.views, parent.views, kind="view")
        for rdef in self.roles.values():
            self._validate_role_disclosure_view(rdef)
        _merge_spec_registry(self.invariants, parent.invariants, kind="invariant")
        _merge_spec_registry(
            self.transition_invariants,
            parent.transition_invariants,
            kind="transition invariant",
        )
        _merge_spec_registry(self.functions, parent.functions, kind="function")
        _merge_spec_registry(self.edit_functions, parent.edit_functions, kind="edit function")
        _merge_spec_registry(self.actions, parent.actions, kind="action")
        _merge_spec_registry(self.automations, parent.automations, kind="automation")
        for section, mapping in parent.display.items():
            bucket = self.display.setdefault(section, {})
            for key, value in mapping.items():
                bucket.setdefault(key, value)
        return self

    def update_display(self, mapping: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
        """Merge child display labels on top of inherited display dictionaries."""
        for section, entries in mapping.items():
            bucket = self.display.setdefault(section, {})
            bucket.update(entries)
        return self.display

    def _rebuild_model(self, model_cls: type[BaseModel]) -> None:
        if not getattr(model_cls, "__pydantic_complete__", True):
            frame_ns: dict[str, Any] = {}
            try:
                f = _sys._getframe(1)
                for _ in range(8):
                    if f is None:
                        break
                    for k, v in f.f_locals.items():
                        if isinstance(v, type) and issubclass(v, BaseModel):
                            frame_ns.setdefault(k, v)
                    for k, v in f.f_globals.items():
                        if not k.startswith("__"):
                            frame_ns.setdefault(k, v)
                    f = f.f_back
            except Exception:
                frame_ns = {}
            ns: dict[str, Any] = {
                **frame_ns,
                "ObjectProperty": ObjectProperty,
                "AutoID": AutoID,
                "ActorRef": ActorRef,
                **self.abstract_types,
                **self.object_types,
                **self.value_types,
            }
            if issubclass(model_cls, (OntologyObject, ValueObject)):
                ns[model_cls.__name__] = model_cls
            model_cls.model_rebuild(force=True, _types_namespace=ns)

    # -- object types ------------------------------------------------------
    def object_type(
        self,
        cls: type[OntologyObject] | None = None,
        *,
        primary_key: str | Any = _UNSET,
        title_field: str | None | Any = _UNSET,
        aggregate_root: bool | Any = _UNSET,
        abstract: bool | Any = _UNSET,
        append_only: bool | Any = _UNSET,
        read_only_source: bool | Any = _UNSET,
        owned: bool | dict[str, Any] | Any = _UNSET,
        interfaces: Sequence[str] | Any = _UNSET,
        security_tag_fields: Sequence[str] | Any = _UNSET,
        masked_fields: Mapping[str, Sequence[str]] | Any = _UNSET,
        mask_defaults: Mapping[str, Any] | Any = _UNSET,
        indexed_fields: Sequence[str] | Any = _UNSET,
        view_tags: Sequence[str] | Any = _UNSET,
        status_field: str | None | Any = _UNSET,
        initial_statuses: Sequence[str] | None | Any = _UNSET,
        transitions: Mapping[str, Sequence[str]] | Any = _UNSET,
        deletable_statuses: Sequence[str] | None | Any = _UNSET,
        non_negative_fields: Sequence[str] | Any = _UNSET,
        extends_type: str | None | Any = _UNSET,
        extensions: Mapping[str, Any] | Any = _UNSET,
    ) -> Any:
        def _register(target_cls: type[OntologyObject]) -> type[OntologyObject]:
            if isinstance(target_cls, type) and issubclass(target_cls, ValueObject):
                raise TypeError("object_type() expects an OntologyObject subclass, not a ValueObject")
            if not (isinstance(target_cls, type) and issubclass(target_cls, OntologyObject)):
                raise TypeError("object_type() expects an OntologyObject subclass")
            if target_cls.__name__ in self.value_types:
                raise ValueError(
                    f"conflicting object type {target_cls.__name__!r}: already registered as a ValueObject"
                )
            self._rebuild_model(target_cls)
            type_def = _build_object_type_def(
                target_cls,
                registered_defs={**self.abstract_type_defs, **self.object_type_defs},
                primary_key=primary_key,
                title_field=title_field,
                aggregate_root=aggregate_root,
                abstract=abstract,
                append_only=append_only,
                read_only_source=read_only_source,
                owned=owned,
                interfaces=interfaces,
                security_tag_fields=security_tag_fields,
                masked_fields=masked_fields,
                mask_defaults=mask_defaults,
                indexed_fields=indexed_fields,
                view_tags=view_tags,
                status_field=status_field,
                initial_statuses=initial_statuses,
                transitions=transitions,
                deletable_statuses=deletable_statuses,
                non_negative_fields=non_negative_fields,
                extends_type=extends_type,
                extensions=extensions,
            )
            if type_def.read_only_source and type_def.is_fully_owned:
                raise ValueError(
                    f"{target_cls.__name__}: __read_only_source__=True cannot be combined "
                    "with __owned__=True (fully owned types have no external source)"
                )
            self._validate_interfaces_def(type_def)
            for field_name, allowed in type_def.masked_fields.items():
                self._validate_roles(
                    allowed or (),
                    context=f"object type {target_cls.__name__} masked field {field_name!r}",
                )
            for field_name in type_def.indexed_fields:
                if field_name not in target_cls.model_fields:
                    raise InvariantError(
                        f"object type {target_cls.__name__} declares unknown __indexed_fields__ entry {field_name!r}",
                        code="UNKNOWN_INDEXED_FIELD",
                    )
                if field_name in type_def.masked_fields:
                    raise InvariantError(
                        f"object type {target_cls.__name__}.{field_name!r} is masked and cannot be indexed "
                        "(masked_fields ⊥ indexed_fields side-channel gate)",
                        code="MASKED_FIELD_INDEX_FORBIDDEN",
                    )
            self._validate_and_register_object_value_fields(type_def)
            if type_def.abstract:
                self.abstract_type_defs[target_cls.__name__] = type_def
                self.abstract_types[target_cls.__name__] = target_cls
                return target_cls
            extracted = self._extract_field_object_properties(target_cls, type_def.owned_spec())
            type_def = type_def.model_copy(update={"object_properties": extracted})
            self.object_type_defs[target_cls.__name__] = type_def
            self.object_types[target_cls.__name__] = target_cls
            return target_cls

        if cls is None:
            return _register
        return _register(cls)

    def _extract_field_object_properties(
        self,
        cls: type[OntologyObject],
        owned_spec: bool | dict[str, Any],
    ) -> dict[str, ObjectProperty]:
        extracted: dict[str, ObjectProperty] = {}
        for field_name, info in cls.model_fields.items():
            details = extract_object_property_details(info)
            if details is None:
                continue
            range_name, multiple = details.range, details.multiple
            if owned_spec is True:
                is_owned = True
            elif isinstance(owned_spec, dict):
                is_owned = bool(owned_spec.get(field_name, False))
            else:
                is_owned = False
            prop_name = f"{cls.__name__}.{field_name}"
            decl = ObjectProperty(
                name=prop_name,
                domain=cls.__name__,
                range=range_name,
                cardinality="many-to-many" if multiple else "many-to-one",
                owned=is_owned,
                composition=bool(details.composition),
                field=field_name,
                description=info.description or "",
            )
            extracted[field_name] = decl
            self.object_properties[decl.name] = decl
        return extracted

    def _collect_domain_props(
        self,
        ot_name: str,
        cls: type[OntologyObject],
    ) -> dict[str, ObjectProperty]:
        props = dict(getattr(cls, "__object_properties__", None) or {})
        for decl in self.object_properties.values():
            if decl.domain == ot_name and decl.field:
                props[decl.field] = decl
        return props

    def _validate_interfaces_def(self, type_def: ObjectTypeDef) -> None:
        cls = type_def.model_cls
        for interface_name in type_def.interfaces:
            if interface_name not in self.interfaces:
                raise UnknownObjectTypeError(
                    f"object type {type_def.name!r} declares unknown interface "
                    f"{interface_name!r}; register it with spec.interface() first"
                )
            required = self.interfaces[interface_name].required_fields
            missing = [name for name in required if name not in cls.model_fields]
            if missing:
                raise TypeError(
                    f"object type {type_def.name!r} implements interface "
                    f"{interface_name!r} but is missing required fields {missing}"
                )

    def _validate_interfaces(self, cls: type[OntologyObject]) -> None:
        for interface_name in getattr(cls, "__interfaces__", ()) or ():
            if interface_name not in self.interfaces:
                raise UnknownObjectTypeError(
                    f"object type {cls.__name__!r} declares unknown interface "
                    f"{interface_name!r}; register it with spec.interface() first"
                )
            required = self.interfaces[interface_name].required_fields
            missing = [name for name in required if name not in cls.model_fields]
            if missing:
                raise TypeError(
                    f"object type {cls.__name__!r} implements interface "
                    f"{interface_name!r} but is missing required fields {missing}"
                )

    def add_object_type(self, cls: type[OntologyObject]) -> type[OntologyObject]:
        return self.object_type(cls)

    # -- value objects -----------------------------------------------------
    def _validate_and_register_object_value_fields(self, type_def: ObjectTypeDef) -> None:
        cls = type_def.model_cls
        for fname, info in cls.model_fields.items():
            vt_meta = extract_value_object_meta(info)
            embedded_vts = [
                mcls
                for mcls in _iter_embedded_model_classes(info.annotation)
                if issubclass(mcls, ValueObject) and mcls is not ValueObject
            ]
            if vt_meta is None and not embedded_vts:
                continue
            if fname == type_def.primary_key:
                raise InvariantError(
                    f"object type {type_def.name}.{fname!r} is a ValueObject field and cannot be primary_key",
                    code="VALUE_OBJECT_CANNOT_BE_PRIMARY_KEY",
                )
            if type_def.status_field and fname == type_def.status_field:
                raise InvariantError(
                    f"object type {type_def.name}.{fname!r} is a ValueObject field and cannot be status_field",
                    code="VALUE_OBJECT_CANNOT_BE_STATUS_FIELD",
                )
            if fname in type_def.indexed_fields:
                raise InvariantError(
                    f"object type {type_def.name}.{fname!r} is a ValueObject field and cannot be indexed",
                    code="VALUE_OBJECT_CANNOT_BE_INDEXED",
                )
            if fname in type_def.security_tag_fields:
                raise InvariantError(
                    f"object type {type_def.name}.{fname!r} is a ValueObject field and cannot be a security tag field",
                    code="VALUE_OBJECT_CANNOT_BE_SECURITY_TAG",
                )
            seen_vts: list[type[ValueObject]] = []
            if vt_meta is not None:
                seen_vts.append(vt_meta[0])
            for vcls in embedded_vts:
                if vcls not in seen_vts:
                    seen_vts.append(vcls)
            for vcls in seen_vts:
                self._register_value_type(vcls)

    def _register_value_type(
        self,
        target_cls: type[ValueObject],
        *,
        description: str | None = None,
        visiting: set[str] | None = None,
    ) -> type[ValueObject]:
        if isinstance(target_cls, type) and issubclass(target_cls, OntologyObject):
            raise TypeError("value_type() expects a ValueObject subclass, not an OntologyObject")
        if not (isinstance(target_cls, type) and issubclass(target_cls, ValueObject) and target_cls is not ValueObject):
            raise TypeError("value_type() expects a concrete ValueObject subclass")
        vt_name = target_cls.__name__
        active_visiting = set(visiting or ())
        if vt_name in active_visiting:
            raise InvariantError(
                f"value type {vt_name!r} contains a cyclic ValueObject reference",
                code="VALUE_OBJECT_CYCLE_FORBIDDEN",
            )
        if target_cls.model_config.get("frozen") is not True:
            raise InvariantError(
                f"value type {vt_name!r} must keep frozen=True immutability",
                code="VALUE_OBJECT_MUST_BE_FROZEN",
            )
        if target_cls.model_config.get("extra") != "forbid":
            raise InvariantError(
                f"value type {vt_name!r} must keep extra='forbid'",
                code="VALUE_OBJECT_MUST_FORBID_EXTRA",
            )
        for base in target_cls.__mro__:
            if base is ValueObject or not (isinstance(base, type) and issubclass(base, ValueObject)):
                continue
            for forbidden_attr in _VALUE_FORBIDDEN_ENTITY_ATTRS:
                if forbidden_attr in base.__dict__:
                    raise InvariantError(
                        f"value type {vt_name!r} cannot declare entity metadata {forbidden_attr!r}",
                        code="VALUE_OBJECT_FORBIDS_IDENTITY",
                    )
        if vt_name in self.object_types or vt_name in self.abstract_types:
            raise ValueError(
                f"conflicting value type {vt_name!r}: already registered as an OntologyObject"
            )
        if vt_name in self.value_types:
            existing = self.value_types[vt_name]
            if existing is not target_cls:
                raise ValueError(f"conflicting value type {vt_name!r} in OntologySpec")
            return existing

        self._rebuild_model(target_cls)
        active_visiting.add(vt_name)
        nested_names: list[str] = []
        for fname, info in target_cls.model_fields.items():
            if extract_object_property_details(info) is not None:
                raise InvariantError(
                    f"value type {vt_name}.{fname!r} cannot declare ObjectProperty relations",
                    code="VALUE_OBJECT_FORBIDS_OBJECT_PROPERTY",
                )
            if extract_auto_id_meta(info):
                raise InvariantError(
                    f"value type {vt_name}.{fname!r} cannot declare AutoID",
                    code="VALUE_OBJECT_FORBIDS_AUTO_ID",
                )
            for mcls in _iter_embedded_model_classes(info.annotation):
                if issubclass(mcls, OntologyObject):
                    raise InvariantError(
                        f"value type {vt_name}.{fname!r} cannot embed OntologyObject {mcls.__name__!r}",
                        code="VALUE_OBJECT_FORBIDS_OBJECT_EMBED",
                    )
                if mcls is ValueObject:
                    raise TypeError(
                        f"value type {vt_name}.{fname!r} must reference a concrete ValueObject subclass"
                    )
                if issubclass(mcls, ValueObject):
                    if mcls.__name__ in active_visiting:
                        raise InvariantError(
                            f"value type {vt_name}.{fname!r} creates a cyclic ValueObject reference to {mcls.__name__!r}",
                            code="VALUE_OBJECT_CYCLE_FORBIDDEN",
                        )
                    self._register_value_type(mcls, visiting=active_visiting)
                    if mcls.__name__ not in nested_names:
                        nested_names.append(mcls.__name__)

        eff_desc = str(
            description if description is not None else (getattr(target_cls, "__doc__", "") or "")
        ).strip()
        vdef = ValueTypeDef(
            name=vt_name,
            model_cls=target_cls,
            superclasses=tuple(target_cls.value_superclasses()),
            nested_value_types=tuple(nested_names),
            description=eff_desc,
        )
        self.value_type_defs[vt_name] = vdef
        self.value_types[vt_name] = target_cls
        return target_cls

    def value_type(
        self,
        cls: type[ValueObject] | None = None,
        *,
        description: str | None = None,
    ) -> Any:
        def _register(target_cls: type[ValueObject]) -> type[ValueObject]:
            return self._register_value_type(target_cls, description=description)

        if cls is None:
            return _register
        return _register(cls)

    def add_value_type(self, cls: type[ValueObject]) -> type[ValueObject]:
        return self._register_value_type(cls)

    def get_value_type(self, cls_or_name: type[ValueObject] | str) -> type[ValueObject]:
        if isinstance(cls_or_name, str):
            if cls_or_name not in self.value_types:
                raise UnknownValueTypeError(f"unknown value type: {cls_or_name!r}")
            return self.value_types[cls_or_name]
        if not (isinstance(cls_or_name, type) and issubclass(cls_or_name, ValueObject)):
            raise UnknownValueTypeError(f"not a ValueObject subclass: {cls_or_name!r}")
        name = cls_or_name.__name__
        if name not in self.value_types:
            raise UnknownValueTypeError(f"value type not registered: {name!r}")
        return self.value_types[name]

    def get_value_type_def(self, cls_or_name: type[ValueObject] | str) -> ValueTypeDef:
        cls = self.get_value_type(cls_or_name)
        return self.value_type_defs[cls.__name__]

    def register_object_type_def(self, type_def: ObjectTypeDef) -> ObjectTypeDef:
        if type_def.read_only_source and type_def.is_fully_owned:
            raise ValueError(
                f"{type_def.name}: read_only_source=True cannot be combined "
                "with owned=True (fully owned types have no external source)"
            )
        overlap = set(type_def.indexed_fields) & set(type_def.masked_fields)
        if overlap:
            raise InvariantError(
                f"object type {type_def.name}.{sorted(overlap)[0]!r} is masked and cannot be indexed "
                "(masked_fields ⊥ indexed_fields side-channel gate)",
                code="MASKED_FIELD_INDEX_FORBIDDEN",
            )
        self._validate_and_register_object_value_fields(type_def)
        if type_def.abstract:
            self.abstract_type_defs[type_def.name] = type_def
            self.abstract_types[type_def.name] = type_def.model_cls
        else:
            self.object_type_defs[type_def.name] = type_def
            self.object_types[type_def.name] = type_def.model_cls
        return type_def

    def get_object_type(self, cls_or_name: type[OntologyObject] | str) -> type[OntologyObject]:
        if isinstance(cls_or_name, str):
            if cls_or_name in self.abstract_types:
                raise GovernanceViolationError(
                    f"abstract object type {cls_or_name!r} cannot be instantiated "
                    "or accessed as a concrete table"
                )
            if cls_or_name not in self.object_types:
                raise UnknownObjectTypeError(f"unknown object type: {cls_or_name!r}")
            return self.object_types[cls_or_name]
        if not issubclass(cls_or_name, OntologyObject):
            raise UnknownObjectTypeError(f"not an OntologyObject subclass: {cls_or_name!r}")
        name = cls_or_name.__name__
        if name in self.abstract_types or cls_or_name.is_abstract():
            raise GovernanceViolationError(
                f"abstract object type {name!r} cannot be instantiated "
                "or accessed as a concrete table"
            )
        if name not in self.object_types:
            raise UnknownObjectTypeError(f"object type not registered: {name!r}")
        return self.object_types[name]

    def get_object_type_def(self, cls_or_name: type[OntologyObject] | str) -> ObjectTypeDef:
        cls = self.get_object_type(cls_or_name)
        name = cls.__name__
        tdef = self.object_type_defs.get(name)
        if tdef is None or tdef.model_cls is not cls:
            tdef = _build_object_type_def(
                cls,
                existing_props=self._collect_domain_props(name, cls),
                registered_defs={**self.abstract_type_defs, **self.object_type_defs},
            )
            self.object_type_defs[name] = tdef
        return tdef

    def get_any_type_def(self, cls_or_name: type[OntologyObject] | str) -> ObjectTypeDef:
        if isinstance(cls_or_name, str):
            name = cls_or_name
        elif isinstance(cls_or_name, type) and issubclass(cls_or_name, OntologyObject):
            name = cls_or_name.__name__
        else:
            raise UnknownObjectTypeError(f"not an OntologyObject subclass: {cls_or_name!r}")
        if name in self.abstract_types:
            tdef = self.abstract_type_defs.get(name)
            cls = self.abstract_types[name]
            if tdef is None or tdef.model_cls is not cls:
                tdef = _build_object_type_def(cls)
                self.abstract_type_defs[name] = tdef
            return tdef
        if name in self.object_types:
            return self.get_object_type_def(name)
        raise UnknownObjectTypeError(f"unknown object type: {name!r}")

    def subtypes_of(self, base: type[OntologyObject] | str) -> list[type[OntologyObject]]:
        """Return all registered concrete subclasses of ``base`` (abstract or concrete)."""
        if isinstance(base, str):
            base_cls = self.abstract_types.get(base) or self.object_types.get(base)
            if base_cls is None:
                raise UnknownObjectTypeError(f"unknown object type: {base!r}")
        elif isinstance(base, type) and issubclass(base, OntologyObject):
            if (
                base is not OntologyObject
                and base.__name__ not in self.abstract_types
                and base.__name__ not in self.object_types
            ):
                raise UnknownObjectTypeError(
                    f"object type not registered: {base.__name__!r}"
                )
            base_cls = base
        else:
            raise UnknownObjectTypeError(f"not an OntologyObject subclass: {base!r}")
        return [
            cls
            for cls in self.object_types.values()
            if issubclass(cls, base_cls)
        ]

    # -- object properties -------------------------------------------------
    def add_object_property(
        self,
        prop: ObjectProperty | str,
        domain: str | type[OntologyObject] | None = None,
        range: str | type[OntologyObject] | None = None,
        **kwargs: Any,
    ) -> ObjectProperty:
        if isinstance(prop, ObjectProperty):
            decl = prop
        else:
            decl = ObjectProperty(name=prop, domain=domain, range=range, **kwargs)
        self.object_properties[decl.name] = decl
        if decl.field and decl.domain in self.object_types:
            dom_def = self.get_object_type_def(decl.domain)
            self.object_type_defs[decl.domain] = dom_def.with_object_property(decl)
        return decl

    def object_property(
        self,
        name: str,
        domain: str | type[OntologyObject],
        range: str | type[OntologyObject],
        **kwargs: Any,
    ) -> ObjectProperty:
        return self.add_object_property(name, domain=domain, range=range, **kwargs)

    def get_object_property(
        self,
        prop: str | ObjectProperty,
        domain: str | type[OntologyObject] | None = None,
    ) -> ObjectProperty:
        if isinstance(prop, ObjectProperty):
            if prop.name in self.object_properties:
                return self.object_properties[prop.name]
            raise UnknownObjectPropertyError(f"unknown object property: {prop.name!r}")
        name = str(prop)
        if name in self.object_properties:
            return self.object_properties[name]
        if domain is not None:
            dom_name = domain.__name__ if isinstance(domain, type) else str(domain)
            if dom_name in self.object_types:
                found = self.get_object_type_def(dom_name).object_properties.get(name)
                if found is not None:
                    return found
        matches = [
            decl for decl in self.object_properties.values() if decl.field == name
        ]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise UnknownObjectPropertyError(
                f"ambiguous object property {name!r}; use '<Domain>.{name}'"
            )
        raise UnknownObjectPropertyError(f"unknown object property: {name!r}")

    # -- interfaces --------------------------------------------------------
    def interface(
        self,
        name: str,
        required_fields: Sequence[str] = (),
        description: str = "",
    ) -> InterfaceType:
        decl = InterfaceType(
            name=name,
            required_fields=tuple(required_fields),
            description=description,
        )
        self.interfaces[decl.name] = decl
        return decl

    def add_interface(self, interface: InterfaceType) -> InterfaceType:
        self.interfaces[interface.name] = interface
        return interface

    def get_interface(self, interface: str | InterfaceType) -> InterfaceType:
        name = interface.name if isinstance(interface, InterfaceType) else str(interface)
        if name not in self.interfaces:
            raise UnknownObjectTypeError(f"unknown interface: {name!r}")
        return self.interfaces[name]

    # -- roles -------------------------------------------------------------
    def _validate_role_disclosure_view(self, role: RoleDef) -> None:
        if not role.disclosure_view:
            return
        if role.kind != "external":
            raise ValueError(
                f"internal role {role.name!r} cannot specify disclosure_view {role.disclosure_view!r}"
            )
        view_spec = self.views.get(role.disclosure_view)
        if view_spec is None:
            raise ValueError(
                f"external role {role.name!r} disclosure_view {role.disclosure_view!r} "
                "is not a registered ScopedViewSpec"
            )
        if view_spec.include_reachable_objects:
            raise ValueError(
                f"external role {role.name!r} disclosure_view {role.disclosure_view!r} "
                "must set include_reachable_objects=False"
            )

    def role(
        self,
        name: str,
        description: str = "",
        *,
        kind: Literal["internal", "external"] = "internal",
        accepts_external: bool = False,
        allowed_target_roles: Sequence[str] = (),
        allowed_delegate_roles: Sequence[str] = (),
        disclosure_view: str = "",
        sop: str = "",
    ) -> RoleDef:
        """Declare a model role on this ontology spec."""
        return self.add_role(
            RoleDef(
                name=name,
                description=description,
                kind=kind,
                accepts_external=accepts_external,
                allowed_target_roles=tuple(allowed_target_roles),
                allowed_delegate_roles=tuple(allowed_delegate_roles),
                disclosure_view=disclosure_view,
                sop=sop,
            )
        )

    declare_role = role

    def add_role(self, role: RoleDef) -> RoleDef:
        clean = role.name.strip()
        if not clean:
            raise ValueError("role name must not be empty")
        if clean != role.name:
            role = role.model_copy(update={"name": clean})
        if role.name in self.roles:
            role = _merge_role_defs(self.roles[role.name], role, strict_conflict=False)
        self._validate_role_disclosure_view(role)
        self.roles[role.name] = role
        return role

    def validate_message_routing(
        self,
        sender_actor: Actor,
        assignee_role: str,
        *,
        card_kind: str = "",
    ) -> None:
        """Enforce M2 internal/external Role boundary membrane for message delivery."""
        validate_role_message_routing(self, sender_actor, assignee_role, card_kind=card_kind)

    def get_role(self, role: str | RoleDef) -> RoleDef:
        name = role.name if isinstance(role, RoleDef) else str(role)
        if name not in self.roles:
            raise UnknownRoleError(f"unknown role: {name!r}")
        return self.roles[name]

    def _validate_roles(self, roles: Sequence[str], *, context: str) -> None:
        if not self.roles:
            return
        for role_name in roles:
            if role_name not in self.roles:
                raise UnknownRoleError(
                    f"{context}: unknown role {role_name!r} "
                    f"(declared roles: {sorted(self.roles)})"
                )

    def object_types_for_interface(self, interface: str | InterfaceType) -> list[type[OntologyObject]]:
        name = self.get_interface(interface).name
        return [
            cls
            for ot_name, cls in self.object_types.items()
            if name in self.get_object_type_def(ot_name).interfaces
        ]

    # -- scoped views ------------------------------------------------------
    def register_view(self, view: ScopedViewSpec) -> ScopedViewSpec:
        """Register a declarative Scoped OSDK View over this ontology spec."""
        clean = view.name.strip()
        if not clean:
            raise ValueError("view name must not be empty")
        self._validate_roles(view.roles, context=f"view {clean!r} roles")
        for ot_name in view.object_types:
            if ot_name not in self.object_types:
                raise UnknownObjectTypeError(
                    f"view {clean!r} references unknown object type {ot_name!r}"
                )
        for act_name in view.actions:
            if act_name not in self.actions:
                raise ActionNotFoundError(
                    f"view {clean!r} references unknown action {act_name!r}"
                )
        for fn_name in view.functions:
            if fn_name not in self.functions:
                raise FunctionNotFoundError(
                    f"view {clean!r} references unknown function {fn_name!r}"
                )
        if clean != view.name:
            view = view.model_copy(update={"name": clean})
        if view.include_reachable_objects:
            for rdef in self.roles.values():
                if rdef.disclosure_view == clean:
                    raise ValueError(
                        f"view {clean!r} is referenced as disclosure_view by external role "
                        f"{rdef.name!r} and must set include_reachable_objects=False"
                    )
        self.views[clean] = view
        return view

    def get_view(self, name: str) -> ScopedViewSpec:
        if name not in self.views:
            raise OpenOntologyError(f"unknown view: {name!r}")
        return self.views[name]

    # -- automations -------------------------------------------------------
    def automation(
        self,
        name: str,
        watch_object_type: type[ObjectType] | str,
        condition: Callable[[Any], bool],
        description: str = "",
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        watch = (
            watch_object_type
            if isinstance(watch_object_type, str)
            else watch_object_type.__name__
        )

        def decorator(handler: Callable[..., Any]) -> Callable[..., Any]:
            self.automations[name] = AutomationDef(
                name=name,
                watch_object_type=watch,
                condition=condition,
                handler=handler,
                description=description or (handler.__doc__ or "").strip(),
            )
            return handler

        return decorator

    def get_automation(self, name: str) -> AutomationDef:
        if name not in self.automations:
            raise AutomationNotFoundError(f"unknown automation: {name!r}")
        return self.automations[name]

    # -- invariants & transition invariants --------------------------------
    @staticmethod
    def _register_invariant_entry(
        registry: dict[str, Any],
        entry_cls: type[Any],
        name: str | Callable[..., Any],
        *,
        code: str | None = None,
        description: str = "",
        kind: str = "invariant",
    ) -> Callable[..., Any]:
        if callable(name):
            handler = name
            inv_name = handler.__name__
            registry[inv_name] = entry_cls(
                name=inv_name,
                handler=handler,
                code=code,
                description=description or (handler.__doc__ or "").strip(),
            )
            return handler

        inv_name = str(name).strip()
        if not inv_name:
            raise ValueError(f"{kind} name must not be empty")

        def decorator(handler: Callable[..., Any]) -> Callable[..., Any]:
            registry[inv_name] = entry_cls(
                name=inv_name,
                handler=handler,
                code=code,
                description=description or (handler.__doc__ or "").strip(),
            )
            return handler

        return decorator

    def invariant(
        self,
        name: str | Callable[..., Any],
        *,
        code: str | None = None,
        description: str = "",
    ) -> Callable[..., Any]:
        return self._register_invariant_entry(
            self.invariants,
            InvariantDef,
            name,
            code=code,
            description=description,
            kind="invariant",
        )

    def get_invariant(self, name: str) -> InvariantDef:
        if name not in self.invariants:
            raise OpenOntologyError(f"unknown invariant: {name!r}")
        return self.invariants[name]

    def transition_invariant(
        self,
        name: str | Callable[..., Any],
        *,
        code: str | None = None,
        description: str = "",
    ) -> Callable[..., Any]:
        return self._register_invariant_entry(
            self.transition_invariants,
            TransitionInvariantDef,
            name,
            code=code,
            description=description,
            kind="transition invariant",
        )

    def get_transition_invariant(self, name: str) -> TransitionInvariantDef:
        if name not in self.transition_invariants:
            raise OpenOntologyError(f"unknown transition invariant: {name!r}")
        return self.transition_invariants[name]

    # -- functions ---------------------------------------------------------
    def function(
        self,
        name: str,
        params: type[BaseModel],
        description: str = "",
        view_tags: Iterable[str] = (),
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        _validate_params(params, name)
        self._rebuild_model(params)

        def decorator(handler: Callable[..., Any]) -> Callable[..., Any]:
            self.functions[name] = FunctionDef(
                name=name,
                params=params,
                handler=handler,
                description=description or (handler.__doc__ or "").strip(),
                view_tags=tuple(view_tags),
            )
            return handler

        return decorator

    def get_function(self, name: str) -> FunctionDef:
        if name not in self.functions:
            raise FunctionNotFoundError(f"unknown function: {name!r}")
        return self.functions[name]

    # -- edit functions ----------------------------------------------------
    def edit_function(
        self,
        name: str,
        params: type[BaseModel],
        *,
        description: str = "",
        touched_object_types: Iterable[str] = (),
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Register a pure Turing-complete write kernel (free of governance shell)."""
        clean = str(name).strip()
        if not clean:
            raise ValueError("edit_function name must not be empty")
        _validate_params(params, clean)
        self._rebuild_model(params)
        merged_touched = tuple(dict.fromkeys(touched_object_types))

        def decorator(handler: Callable[..., Any]) -> Callable[..., Any]:
            self.edit_functions[clean] = EditFunctionDef(
                name=clean,
                params=params,
                handler=handler,
                description=description or (handler.__doc__ or "").strip(),
                touched_object_types=merged_touched,
            )
            return handler

        return decorator

    def get_edit_function(self, name: str) -> EditFunctionDef:
        if name not in self.edit_functions:
            raise EditFunctionNotFoundError(f"unknown edit function: {name!r}")
        return self.edit_functions[name]

    # -- actions -----------------------------------------------------------
    def declare_action(
        self,
        name: str,
        *,
        edit_function: str,
        allowed_roles: Sequence[str] = (),
        revert_roles: Sequence[str] = (),
        allow_external_origin: bool = True,
        allowed_external_roles: Sequence[str] = (),
        description: str = "",
        affects_source: bool = True,
        visibility: Literal["public", "private"] = "public",
        view_tags: Iterable[str] = (),
        touched_object_types: Iterable[str] = (),
        submission_criteria: Sequence[Any] = (),
        params: type[BaseModel] | None = None,
    ) -> ActionDef:
        """Bind a governed Action shell onto an already-registered EditFunctionDef."""
        clean = str(name).strip()
        if not clean:
            raise ValueError("action name must not be empty")
        if self.read_only_source and affects_source:
            raise GovernanceViolationError(
                f"action {clean!r} cannot declare affects_source=True on a "
                "read_only_source OntologySpec"
            )
        ef = self.get_edit_function(edit_function)
        if params is None:
            eff_params = ef.params
        else:
            _validate_params(params, clean)
            if params is not ef.params and not issubclass(params, ef.params):
                raise TypeError(
                    f"action {clean!r} params {params.__name__} must match or subclass "
                    f"edit_function {ef.name!r} params {ef.params.__name__}"
                )
            self._rebuild_model(params)
            eff_params = params
        self._validate_roles(allowed_roles, context=f"action {clean!r} allowed_roles")
        self._validate_roles(revert_roles, context=f"action {clean!r} revert_roles")
        if allowed_external_roles:
            self._validate_roles(
                allowed_external_roles,
                context=f"action {clean!r} allowed_external_roles",
            )
            if self.roles:
                for ext_r in allowed_external_roles:
                    if self.roles[ext_r].kind != "external":
                        raise ValueError(
                            f"action {clean!r} allowed_external_roles entry {ext_r!r} "
                            "must reference a role with kind='external'"
                        )
        eff_touched = tuple(dict.fromkeys(tuple(touched_object_types) or ef.touched_object_types))
        eff_desc = description or ef.description
        action_def = ActionDef(
            name=clean,
            params=eff_params,
            handler=ef.handler,
            implementation_kind="edit_function",
            edit_function=ef.name,
            allowed_roles=tuple(allowed_roles),
            revert_roles=tuple(revert_roles),
            allow_external_origin=bool(allow_external_origin),
            allowed_external_roles=tuple(allowed_external_roles),
            affects_source=affects_source,
            visibility=visibility,
            description=eff_desc,
            view_tags=tuple(view_tags),
            touched_object_types=eff_touched,
            submission_criteria=tuple(submission_criteria),
        )
        self.actions[clean] = action_def
        return action_def

    def get_action(self, name: str) -> ActionDef:
        if name not in self.actions:
            raise ActionNotFoundError(f"unknown action: {name!r}")
        return self.actions[name]

    # -- introspection -----------------------------------------------------
    def summary(self) -> dict[str, list[str]]:
        return {
            "object_types": sorted(self.object_types),
            "object_properties": sorted(self.object_properties),
            "interfaces": sorted(self.interfaces),
            "roles": sorted(self.roles),
            "views": sorted(self.views),
            "functions": sorted(self.functions),
            "edit_functions": sorted(self.edit_functions),
            "actions": sorted(self.actions),
            "automations": sorted(self.automations),
        }


def compose_specs(specs: Sequence[OntologySpec]) -> OntologySpec:
    """Compose multiple ``OntologySpec`` instances via monotonic inheritance."""
    return OntologySpec(extends=tuple(specs))


def validate_role_message_routing(
    spec: OntologySpec,
    sender_actor: Actor,
    assignee_role: str,
    *,
    card_kind: str = "",
) -> None:
    """Enforce the front-desk window firewall and internal delegation topology."""
    sender_role = str(getattr(sender_actor, "role", "") or "").strip()
    target_role = str(assignee_role or "").strip()
    sender_def = spec.roles.get(sender_role)
    target_def = spec.roles.get(target_role)
    if sender_def is not None and sender_def.kind == "external":
        if target_def is None or target_def.kind != "internal" or not target_def.accepts_external:
            raise InvariantError(
                f"external role {sender_role!r} cannot deliver work items directly to back-office or unknown role {target_role!r}; "
                "must target an accepts_external=True internal window role",
                code="EXTERNAL_TARGET_ROLE_FORBIDDEN",
            )
        if sender_def.allowed_target_roles and target_role not in sender_def.allowed_target_roles:
            raise InvariantError(
                f"external role {sender_role!r} cannot target role {target_role!r}; "
                f"allowed target window roles: {list(sender_def.allowed_target_roles)}",
                code="EXTERNAL_TARGET_ROLE_FORBIDDEN",
            )
        return
    if spec.roles and target_role and target_role != "system" and target_def is None:
        raise InvariantError(
            f"unknown target assignee_role {target_role!r}",
            code="EXTERNAL_TARGET_ROLE_FORBIDDEN",
        )
    clean_kind = str(card_kind or "").strip().upper()
    if (
        sender_def is not None
        and sender_def.kind == "internal"
        and sender_def.allowed_delegate_roles
        and target_def is not None
        and target_def.kind == "internal"
        and target_role != sender_role
        and clean_kind != "APPROVAL"
    ):
        if spec.roles:
            unknown_delegates = [
                r for r in sender_def.allowed_delegate_roles if r not in spec.roles
            ]
            if unknown_delegates:
                raise UnknownRoleError(
                    f"role {sender_role!r} allowed_delegate_roles references unknown roles {unknown_delegates}"
                )
        if target_role not in sender_def.allowed_delegate_roles:
            raise InvariantError(
                f"internal role {sender_role!r} cannot delegate WorkItem to internal role {target_role!r}; "
                f"allowed_delegate_roles={list(sender_def.allowed_delegate_roles)}",
                code="DELEGATION_TARGET_ROLE_FORBIDDEN",
            )


def _validate_params(params: Any, name: str) -> None:
    if not (isinstance(params, type) and issubclass(params, BaseModel)):
        raise TypeError(
            f"params for {name!r} must be a pydantic BaseModel subclass, "
            f"got {params!r}"
        )
