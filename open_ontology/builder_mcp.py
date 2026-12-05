"""Pure M2 Builder MCP Server over ``ConsoleService`` & ``BuilderWorkspace``.

Exposes OpenOntology's declarative live modeling, static health verification,
isolated counterfactual sandboxes, coverage simulation, feedback triage,
Code-First Python overlay export, and offline HTML blueprint rendering over:

1. **Streamable HTTP** mounted thinly at ``POST /mcp/builder`` on ``ConsoleServer``
   (sharing the same in-process ``ConsoleService`` and ``OntologyRuntime``).
2. **Stdio NDJSON** CLI via ``python3 -m open_ontology.builder_mcp --spec <module:factory>``.

Strictly zero new third-party dependencies and zero imports from Pure Runtime.
"""

from __future__ import annotations

import argparse
import ast
import asyncio
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
import copy
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
import hashlib
import hmac
import html
import inspect
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import threading
import time
from types import UnionType
from typing import Any, Callable, Mapping, Sequence, TextIO, Union, get_args, get_origin
import uuid

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import ValidationError

from .actor_adapters import ActorAdapterRegistry, describe_role_workbench, redact_text_for_caller
from .blueprint import export_spec_blueprint
from .counter_protocol import CounterNegotiationProtocol, PeerMasterData, build_disclosure_packet
from .inbox import RoleInbox, discover_work_item_types
from .builder_workspace import (
    BUILDER_LIVE_EDIT_DISABLED,
    AddCreateActionOp,
    AddFieldOp,
    AddLinkOp,
    AddObjectTypeOp,
    AddRoleOp,
    AddScopedViewOp,
    AddTransitionActionOp,
    AddUpdateActionOp,
    AddValueTypeOp,
    BuilderWorkspace,
    LinkedEffectDecl,
    RemoveActionOp,
    RemoveFieldOp,
    RemoveLinkOp,
    RemoveObjectTypeOp,
    RemoveRoleOp,
    RemoveScopedViewOp,
    SetDisplayLabelOp,
    SetFieldMaskingOp,
    SetRoleSopOp,
    _NEUTRAL_REQUIRED_BACKFILLS,
    _PRIMITIVE_TYPES,
    _coerce_primitive_default,
    _coerce_typed_field_value,
    _pascal_to_snake,
)
from .console_server import (
    ConsoleService,
    DemoActorProfile,
    _diff_summary,
    _format_validation_error_zh,
    _translate_error_hint,
    start_console_server,
)
from .console_surfaces import SURFACE_DISABLED, GradientLedger
from .runtime import OntologyRuntime
from .sandbox import EditBatch
from .simulation_test import (
    InternalStepSpec,
    OntologySimulationTester,
    ScenarioExpectation,
    SeedOverrideSpec,
    SimulationTestRequest,
)
from .spec import (
    Actor,
    InvariantError,
    ObjectNotFoundError,
    OntologySpec,
    OpenOntologyError,
    PermissionDeniedError,
    extract_actor_ref_meta,
    extract_auto_id_meta,
    extract_object_property_details,
    extract_object_property_meta,
    extract_value_object_meta,
)

_ORIG_SIMTEST_RUN_SIMULATION = OntologySimulationTester.run_simulation

SUPPORTED_PROTOCOL_VERSIONS: tuple[str, ...] = (
    "2025-11-25",
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)
DEFAULT_PROTOCOL_VERSION: str = "2025-03-26"
SERVER_NAME: str = "openontology-builder"
SERVER_VERSION: str = "0.1.0"

_PARSE_ERROR = -32700
_INVALID_REQUEST = -32600
_METHOD_NOT_FOUND = -32601
_INVALID_PARAMS = -32602
_INTERNAL_ERROR = -32603

_BUSINESS_HINT_MAP: dict[str, str] = {
    "BUILDER_LIVE_EDIT_DISABLED": "当前环境已关闭在线建模修改权限（只读蓝图模式），如需调整模型请切换至可写建模环境。",
    "SURFACE_DISABLED": "当前运行环境未启用建模工作台入口。",
    "OVERLAY_FIELD_COLLISION": "该业务对象上已存在同名字段，请更换字段标识或直接查看已有字段。",
    "INVALID_FIELD_NAME": "字段标识格式不符合规范，请使用字母开头的英文或拼音短名。",
    "INVALID_PARAMETER": "提交的建模参数不完整或格式有误，请核对后重试。",
    "UNKNOWN_ROLE": "指定的岗位角色尚未在模型中定义，请先新增该岗位角色或选择已有角色。",
    "UNKNOWN_FIELD": "目标业务对象上不存在该字段，请先核对对象字段清单。",
    "OBJECT_TYPE_NOT_FOUND": "未找到对应的业务对象类型，请先核对当前业务蓝图。",
    "UNKNOWN_OBJECT_TYPE": "未找到对应的业务对象类型，请先核对当前业务蓝图。",
    "OBJECT_NOT_FOUND": "未找到指定的业务记录或反馈条目，请核对编号后重试。",
    "MASKED_FIELD_INDEX_FORBIDDEN": "该字段已被用作高频索引列，为避免查询旁路泄漏，不能直接设为脱敏字段。",
    "MASKED_FIELD_FILTER_FORBIDDEN": "该字段对当前岗位处于保密脱敏状态，禁止作为筛选、比对或排序条件以防旁路泄密。",
    "BUILDER_STATIC_CHECK_FAILED": "本次变更未通过模型结构健康检查，已自动拦截并保持原模型完整无损。",
    "EXTERNAL_TARGET_ROLE_FORBIDDEN": "外部角色仅允许联系已开启对外窗口权限的内部岗位。",
    "NON_NEGATIVE_VIOLATION": "该数值字段不允许填写负数，请核对输入数值。",
    "NEGATIVE_DEFAULT_FORBIDDEN": "非负数值字段的默认值不能为负数。",
    "DUPLICATE_OBJECT_ID": "已存在相同主键编号的业务记录，请更换编号后重试。",
    "INVALID_FSM_TRANSITION": "指定的领域对象状态或流转边未在生命周期状态机中声明，请先核对状态流转定义。",
    "INVALID_STATUS_TRANSITION": "当前领域对象状态不满足该流转动作的前置状态要求。",
    "OVERLAY_ACTION_COLLISION": "模型中已存在同名业务动作，请更换动作名称或传入 replace=true 原地修订。",
    "UNKNOWN_ACTION": "未找到指定的业务动作定义，请先核对当前模型动作清单。",
    "MODEL_ALREADY_EXISTS": "该模型目录已存在且包含既有业务规则与账本数据；请直接在原模型上增量修订或执行数据迁移，避免重建冲掉业务数据。",
    "MIGRATION_VALIDATION_FAILED": "实例账本数据迁移未通过模型完整性校验，已自动全量回滚并保持原账本无损，请核对迁移规则或目标状态值。",
    "GREENFIELD_ONLY_OPERATION": "批量注入样例业务数据仅支持在从零新建的独立模型环境中使用，已拦截以避免污染现有系统数据。",
    "PERMISSION_DENIED": "当前账号暂无执行该操作的权限。",
    "CONFIRM_REQUIRED": "新建空白模型或清空全部在线建模扩展属于不可逆重置操作，请确认后再执行。",
    "SANDBOX_NOT_FOUND": "指定的推演沙盘不存在或已过期回收，请重新创建沙盘后再试。",
    "SANDBOX_STEP_LIMIT_EXCEEDED": "单次沙盘推演步数超过上限（最多 20 步），请拆分后分批推演。",
    "SANDBOX_LIMIT_EXCEEDED": "当前活跃沙盘数量已达上限，请先销毁不再使用的沙盘后再创建。",
    "SIMTEST_TIMEOUT": "全角色覆盖仿真已超过单次交互等待上限，请缩小刺激轮次或稍后重试。",
    "EXPORT_PATH_FORBIDDEN": "导出路径超出当前工作区允许范围，请输出至工作区产物目录内。",
    "EXPORT_AST_INVALID": "导出的扩展代码未通过语法校验，已拦截写入以保护交付产物，请核对当前建模扩展定义。",
    "UNKNOWN_TOOL": "请求的工具名称不存在，请检查可用工具清单。",
    "GUARD_THRESHOLD_INVERTED": "门禁门槛运算符方向写反了：field_threshold 的 op 表示「允许直接放行的条件」（例如『超过 300 元须店长审批』应填 op='le'、value=300、bypass_roles=['store_manager']，表示 ≤300 直接放行、>300 须店长审批），请翻转 op 后重试。",
    "NOT_IMPLEMENTED": "该建模能力尚未在此版本切片中启用。",
}

_APPLY_OP_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "op": {
            "type": "string",
            "enum": [
                "add_field",
                "add_value_type",
                "add_object_type",
                "add_link",
                "add_role",
                "set_role_sop",
                "add_view",
                "remove_view",
                "set_field_masking",
                "set_display_label",
                "add_create_action",
                "add_update_action",
                "add_transition_action",
                "remove_action",
                "remove_object_type",
                "remove_role",
                "remove_field",
                "remove_link",
            ],
        },
        "object_type": {"type": "string"},
        "field_name": {"type": "string"},
        "field": {"type": "string"},
        "role": {"type": "string"},
        "cascade": {"type": "boolean", "default": True},
        "label_zh": {"type": "string"},
        "field_type": {
            "type": "string",
            "description": (
                "Field type: str, int, float, Decimal, bool, date, datetime, time, UUID, AnyUrl, "
                "list[str], dict[str, Any], actor_ref, or any registered ValueObject name V / list[V]."
            ),
        },
        "actor_role": {"type": "string"},
        "required": {"type": "boolean"},
        "default": {
            "anyOf": [
                {"type": "string"},
                {"type": "number"},
                {"type": "boolean"},
                {"type": "array"},
                {"type": "object"},
                {"type": "null"},
            ]
        },
        "non_negative": {"type": "boolean"},
        "masked_allowed_roles": {"type": "array", "items": {"type": "string"}},
        "create_update_action": {"type": "boolean", "default": False},
        "name": {"type": "string"},
        "view_name": {"type": "string"},
        "primary_key": {"type": "string"},
        "extends": {"type": "string"},
        "aggregate_root": {"type": "boolean"},
        "security_tag_fields": {"type": "array", "items": {"type": "string"}},
        "fields": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "label_zh": {"type": "string"},
                    "field_type": {
                        "type": "string",
                        "description": (
                            "Field type: str, int, float, Decimal, bool, date, datetime, time, UUID, AnyUrl, "
                            "list[str], dict[str, Any], actor_ref, or registered ValueObject name V / list[V]."
                        ),
                    },
                    "actor_role": {"type": "string"},
                    "required": {"type": "boolean"},
                    "default": {
                        "anyOf": [
                            {"type": "string"},
                            {"type": "number"},
                            {"type": "boolean"},
                            {"type": "array"},
                            {"type": "object"},
                            {"type": "null"},
                        ]
                    },
                    "non_negative": {"type": "boolean"},
                },
                "required": ["name"],
                "additionalProperties": False,
            },
        },
        "initial_statuses": {
            "type": "array",
            "items": {"type": "string"},
            "description": "起始状态列表；请直接使用清晰的中文业务状态名（如 待受理、待报价），严禁使用英文蛇形状态码。",
        },
        "transitions": {
            "type": "object",
            "additionalProperties": {"type": "array", "items": {"type": "string"}},
            "description": "各状态可达后继状态映射；键和值均请直接使用清晰的中文业务状态名（如 待报价 -> 报价中 -> 已确认 -> 已完成），严禁中英混用。",
        },
        "target_object_type": {"type": "string"},
        "multiple": {"type": "boolean"},
        "composition": {
            "type": "boolean",
            "description": "设为 true 表示 1:N 主从明细归属外键（子对象记录强依附于目标主表对象）。",
        },
        "is_security_tag": {
            "type": "boolean",
            "description": "设为 true 可将该关联外键字段直接作为行级安全隔离标记（如按主诊医生/分店隔离行数据）。",
        },
        "description": {"type": "string"},
        "kind": {"type": "string", "enum": ["internal", "external"]},
        "accepts_external": {"type": "boolean"},
        "allowed_target_roles": {"type": "array", "items": {"type": "string"}},
        "allowed_delegate_roles": {"type": "array", "items": {"type": "string"}},
        "disclosure_view": {"type": "string"},
        "role": {"type": "string"},
        "sop": {"type": "string"},
        "object_types": {"type": "array", "items": {"type": "string"}},
        "actions": {"type": "array", "items": {"type": "string"}},
        "roles": {"type": "array", "items": {"type": "string"}},
        "include_reachable_objects": {"type": "boolean"},
        "allowed_roles": {"type": "array", "items": {"type": "string"}},
        "allow_external_origin": {"type": "boolean"},
        "allowed_external_roles": {"type": "array", "items": {"type": "string"}},
        "category": {
            "type": "string",
            "enum": ["objects", "fields", "actions", "roles", "statuses"],
        },
        "key": {"type": "string"},
        "action_name": {"type": "string"},
        "initial_status": {"type": "string"},
        "allowed_statuses": {"type": "array", "items": {"type": "string"}},
        "from_statuses": {"type": "array", "items": {"type": "string"}},
        "to_status": {"type": "string"},
        "write_fields": {"type": "array", "items": {"type": "string"}},
        "guards": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": ["field_threshold", "linked_status", "field_non_empty"],
                    },
                    "field": {"type": "string"},
                    "op": {
                        "type": "string",
                        "enum": ["le", "lt", "ge", "gt", "eq", "ne"],
                        "description": (
                            "PASSING (allowed) comparison condition — NOT the violation/trigger condition! "
                            "For 'discount > 300 requires manager approval', normal staff are allowed when discount <= 300, "
                            "so you MUST set op='le', value=300, bypass_roles=['store_manager'] (NEVER op='gt')."
                        ),
                    },
                    "value": {"type": "number"},
                    "bypass_roles": {"type": "array", "items": {"type": "string"}},
                    "link_field": {"type": "string"},
                    "required_statuses": {"type": "array", "items": {"type": "string"}},
                    "error_code": {"type": "string"},
                    "message": {"type": "string"},
                },
                "required": ["kind"],
                "additionalProperties": False,
            },
        },
        "linked_effects": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": ["transition_linked", "adjust_linked_number"],
                    },
                    "link_field": {"type": "string"},
                    "to_status": {"type": "string"},
                    "allowed_from_statuses": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "target_field": {"type": "string"},
                    "mode": {
                        "type": "string",
                        "enum": ["decrement", "increment", "set"],
                        "default": "decrement",
                    },
                    "amount_field": {"type": "string"},
                    "constant_value": {
                        "anyOf": [
                            {"type": "number"},
                            {"type": "null"},
                        ]
                    },
                    "error_code": {"type": "string"},
                    "message": {"type": "string"},
                },
                "required": ["kind", "link_field"],
                "additionalProperties": False,
            },
        },
        "replace": {"type": "boolean", "default": False},
    },
    "required": ["op"],
    "additionalProperties": False,
}

_MIGRATE_M0_STEP_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "op": {
            "type": "string",
            "enum": [
                "backfill_defaults",
                "rename_field",
                "map_values",
                "cast_field",
                "sync_from_linked",
                "delete_field",
            ],
        },
        "object_type": {"type": "string"},
        "old_field": {"type": "string"},
        "new_field": {"type": "string"},
        "from_field": {"type": "string"},
        "to_field": {"type": "string"},
        "field": {"type": "string"},
        "mapping": {"type": "object"},
        "default_value": {
            "anyOf": [
                {"type": "string"},
                {"type": "number"},
                {"type": "boolean"},
                {"type": "null"},
            ]
        },
        "target_type": {
            "type": "string",
            "enum": ["str", "int", "float", "bool"],
        },
        "source_object_type": {"type": "string"},
        "source_field": {"type": "string"},
        "link_field": {"type": "string"},
        "when_source_field": {"type": "string", "default": "status"},
        "when_source_in": {
            "type": "array",
            "items": {
                "anyOf": [
                    {"type": "string"},
                    {"type": "number"},
                    {"type": "boolean"},
                ]
            },
        },
        "target_field": {"type": "string", "default": "status"},
        "set_value": {
            "anyOf": [
                {"type": "string"},
                {"type": "number"},
                {"type": "boolean"},
            ]
        },
    },
    "required": ["op"],
    "additionalProperties": False,
}

_VALID_QUERY_FILTER_OPS: frozenset[str] = frozenset(
    {"eq", "ne", "lt", "le", "gt", "ge", "contains", "in"}
)

_OBJECT_QUERY_FILTER_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "field": {
            "type": "string",
            "description": "Target field name on the object type.",
        },
        "op": {
            "type": "string",
            "enum": ["eq", "ne", "lt", "le", "gt", "ge", "contains", "in"],
            "default": "eq",
        },
        "value": {
            "anyOf": [
                {"type": "string"},
                {"type": "number"},
                {"type": "boolean"},
                {"type": "array"},
                {"type": "null"},
            ]
        },
        "other_field": {
            "type": "string",
            "description": (
                "Optional second field name on the same instance to compare against "
                "(e.g. comparing current quantity against safety threshold)."
            ),
        },
    },
    "required": ["field"],
    "additionalProperties": False,
}

_BUILDER_TOOL_DEFINITIONS: tuple[dict[str, Any], ...] = (
    {
        "name": "builder_get_blueprint",
        "description": (
            "Read the current business model blueprint. Returns a compact overview of object types, "
            "fields, masking rules, relations, FSM transitions, actions, invariants, and roles. "
            "Pass object_type to drill down into full details and sample records for one object type."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "object_type": {
                    "type": "string",
                    "description": "Optional exact ObjectType name to inspect in full detail.",
                },
                "include_fields": {
                    "type": "boolean",
                    "default": True,
                    "description": "Whether to include field lists in overview mode.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_static_check",
        "description": (
            "Run deterministic structural health check on the active model (FSM reachability/liveness, "
            "dangling references, role/permission consistency, orphan checks) and return HEALTHY or UNHEALTHY."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "force_refresh": {
                    "type": "boolean",
                    "default": False,
                    "description": "Bypass cache and recompute all deterministic checks.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_render_blueprint_html",
        "description": (
            "Render a zero-external-CDN, self-contained interactive single-file HTML blueprint document "
            "(object topology SVG, FSM transition diagrams, role & field-masking matrix, static health status) "
            "for offline export when explicitly requested by the user."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "output_path": {
                    "type": "string",
                    "description": (
                        "Optional output HTML path inside workspace when write_file=true "
                        "(defaults to .openontology/artifacts/blueprint-latest.html)."
                    ),
                },
                "focus_object_type": {
                    "type": "string",
                    "description": "Optional ObjectType name highlighted by default in the HTML view.",
                },
                "write_file": {
                    "type": "boolean",
                    "default": True,
                    "description": (
                        "Whether to write an offline HTML file into the workspace."
                    ),
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_get_overlay_state",
        "description": (
            "Inspect the current live modeling overlay stack: applied ops, op_count, can_undo, "
            "and whether live editing is enabled."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_create_ontology",
        "description": (
            "Create a brand-new domain-agnostic ontology in its own persistent directory "
            "(one-model-one-directory, zero overwrite of existing models, clean greenfield mode, "
            "optional WorkItem collaboration inbox primitives). No confirmation prompt needed."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "model_id": {
                    "type": "string",
                    "description": "ASCII snake_case directory/model identifier (e.g. 'equipment_repair').",
                },
                "title_zh": {
                    "type": "string",
                    "description": "Chinese business title of the ontology.",
                },
                "starter": {
                    "type": "string",
                    "enum": ["blank_with_workcard", "blank"],
                    "default": "blank_with_workcard",
                    "description": "Whether to include Pure M2 WorkItem collaboration primitives for inbox & simulation.",
                },
                "archetype_pack": {
                    "type": "string",
                    "description": "Optional injected M1 archetype pack id (e.g. 'business'). Omit for blank starter.",
                },
                "confirm": {
                    "type": "boolean",
                    "default": True,
                    "description": "Optional confirmation flag (defaults to true; pass false only to abort).",
                },
                "overwrite_existing": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "Must remain false unless intentionally wiping an existing model directory. "
                        "To evolve an existing model, use builder_apply_batch (with replace=true or remove_action) "
                        "and builder_migrate_m0 instead."
                    ),
                },
            },
            "required": ["model_id", "title_zh"],
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_list_ontologies",
        "description": (
            "List all persisted ontology model directories and show which model is currently active."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_switch_ontology",
        "description": (
            "Switch the active persistent OntologyRuntime to an existing model directory by model_id."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "model_id": {
                    "type": "string",
                    "description": "Target model directory identifier to activate.",
                },
            },
            "required": ["model_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_manage_actors",
        "description": (
            "Manage M0 actor staffing & FDE actor adapter mounting (list, add, remove, mount, "
            "unmount, pause, resume, process_inbox, chat) across both human employees and "
            "digital employee actors bound via ActorAdapter SPI."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "op": {
                    "type": "string",
                    "enum": [
                        "list",
                        "add",
                        "remove",
                        "mount",
                        "unmount",
                        "pause",
                        "resume",
                        "process_inbox",
                        "chat",
                    ],
                },
                "actor_id": {"type": "string"},
                "display_name": {"type": "string"},
                "role": {"type": "string"},
                "title": {"type": "string"},
                "unit_name": {"type": "string"},
                "actor_kind": {
                    "type": "string",
                    "enum": ["human", "agent", "service"],
                    "default": "human",
                },
                "clearance_tags": {
                    "type": "array",
                    "items": {"type": "string"},
                },
                "adapter_kind": {"type": "string"},
                "autonomy_mode": {
                    "type": "string",
                    "enum": ["AUTO", "COPILOT"],
                },
                "auto_inbox": {"type": "boolean"},
                "allowed_capabilities": {
                    "type": "array",
                    "items": {"type": "string"},
                },
                "adapter_options": {"type": "object"},
                "message": {"type": "string"},
                "seed_item_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                },
                "instance_id": {"type": "string"},
                "actors": {
                    "type": "array",
                    "description": "Batch list of actors to add in one call when op='add'.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "actor_id": {"type": "string"},
                            "display_name": {"type": "string"},
                            "role": {"type": "string"},
                            "title": {"type": "string"},
                            "unit_name": {"type": "string"},
                            "actor_kind": {
                                "type": "string",
                                "enum": ["human", "agent", "service"],
                            },
                            "clearance_tags": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                        },
                        "required": ["actor_id", "display_name", "role"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["op"],
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_manage_instances",
        "description": (
            "Manage independent M0 SQLite instance ledgers under the active ontology model directory "
            "(1 M1 model : N independent M0 .db instances such as 'main' and 'scratch'). "
            "Supports list, create, switch, clone, reset_scratch, and remove."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "op": {
                    "type": "string",
                    "enum": ["list", "create", "switch", "clone", "reset_scratch", "remove"],
                },
                "instance_id": {
                    "type": "string",
                    "description": "Target instance identifier (e.g. 'main', 'scratch'). Defaults to 'scratch' for reset_scratch.",
                },
                "title_zh": {
                    "type": "string",
                    "description": "Optional Chinese display title for the instance ledger.",
                },
                "kind": {
                    "type": "string",
                    "enum": ["business", "scratch"],
                    "default": "business",
                },
                "source_instance_id": {
                    "type": "string",
                    "description": "Source instance_id when op='clone' (defaults to 'main').",
                },
            },
            "required": ["op"],
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_migrate_m0",
        "description": (
            "Engine-level atomic O(|M0|) data migration and cross-object state reconciliation over SQLite "
            "instance databases (zero LLM row-by-row token cost). Supports backfill_defaults, rename_field, "
            "map_values, cast_field, sync_from_linked, and delete_field; validates all rows & invariants "
            "before committing and rolls back atomically on any violation."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "steps": {
                    "type": "array",
                    "items": _MIGRATE_M0_STEP_SCHEMA,
                },
                "instance_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional target instance IDs (defaults to [active_instance_id], or ['*'] for all).",
                },
                "dry_run": {
                    "type": "boolean",
                    "default": False,
                },
            },
            "required": ["steps"],
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_seed_sample",
        "description": (
            "Seed validated M0 sample records (up to 50 per call) into a domain object type in greenfield mode "
            "so counter role-play, sandboxes, and full-role simulations have realistic test data."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "object_type": {"type": "string"},
                "records": {
                    "type": "array",
                    "items": {"type": "object"},
                },
            },
            "required": ["object_type", "records"],
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_apply_op",
        "description": (
            "Apply a SINGLE monotonic declarative live modeling operation through BuilderWorkspace "
            "(add_field, add_object_type, add_link, add_role, set_field_masking, set_display_label, "
            "add_create_action, add_update_action, add_transition_action). "
            "IMPORTANT: Whenever applying 2 or more operations, ALWAYS call builder_apply_batch in 1 atomic pass "
            "instead of looping multiple builder_apply_op calls."
        ),
        "inputSchema": _APPLY_OP_ITEM_SCHEMA,
    },
    {
        "name": "builder_apply_batch",
        "description": (
            "Jupyter-cell style atomic batch modeling: compile, validate, and activate up to 200 declarative "
            "operations (roles, domain objects, links, masking, create/update/transition actions) in a single fast pass. "
            "Rolls back the entire batch if any operation fails."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "ops": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 200,
                    "items": _APPLY_OP_ITEM_SCHEMA,
                },
            },
            "required": ["ops"],
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_query_objects",
        "description": (
            "Governed read-only object search, structured filtering, cross-field comparison (other_field), "
            "sorting, and pagination over the active OntologyRuntime. Enforces row-level security (RLS), "
            "column masking, and anti-oracle side-channel protection (filtering or sorting on masked fields is forbidden)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "object_type": {
                    "type": "string",
                    "description": "Exact ObjectType name to query.",
                },
                "actor_id": {
                    "type": "string",
                    "description": "Optional demo actor_id whose RLS & column-masking lens should be applied.",
                },
                "object_id": {
                    "type": "string",
                    "description": "Optional exact primary-key lookup.",
                },
                "query": {
                    "type": "string",
                    "description": (
                        "Optional whitespace-tokenized case-insensitive keyword search across unmasked fields."
                    ),
                },
                "filters": {
                    "type": "array",
                    "items": _OBJECT_QUERY_FILTER_ITEM_SCHEMA,
                    "description": "Optional structured field or cross-field filters (ANDed together).",
                },
                "sort_by": {
                    "type": "string",
                    "description": "Optional unmasked field name to sort by.",
                },
                "sort_desc": {
                    "type": "boolean",
                    "default": False,
                    "description": "Sort descending when true.",
                },
                "limit": {
                    "type": "integer",
                    "default": 20,
                    "description": "Page size (clamped 1..100).",
                },
                "offset": {
                    "type": "integer",
                    "default": 0,
                    "description": "Pagination offset (>= 0).",
                },
            },
            "required": ["object_type"],
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_custom_logic",
        "description": (
            "Read, write, or clear the active model directory's sandboxed Python custom logic overlay "
            "(`ontologies/<model_id>/custom_logic.py`, strictly jailed inside the active model directory). "
            "Entrypoint: `def register_custom_logic(ov):`. Supported registrations: "
            "(1) `ov.add_precondition(action_name, fn, description='...')` where `def fn(batch, params) -> None:`; "
            "(2) `@ov.invariant('name', code='CODE', description='...')` where `def check(view) -> None:`; "
            "(3) `@ov.transition_invariant('name', code='CODE', description='...')` where `def check(diff, view) -> None:`; "
            "(4) `@ov.add_edit_function(...)` + `ov.add_action(...)`. "
            "Read-only helpers exposed on `batch` / `view` (`EditBatch` / `InvariantView`): "
            "`batch.get('ObjectType', object_id)`, `batch.query('ObjectType')`, "
            "`batch.query_linked(obj, 'link_field', 'TargetType')`, `batch.actor` (e.g. `batch.actor.role`, `batch.actor.actor_id`). "
            "MANDATORY REJECTION CONTRACT: import `from open_ontology.spec import InvariantError` and reject invalid business rules by calling "
            "`raise InvariantError('清晰中文原因', code='CUSTOM_CODE')` — NEVER raise bare `ValueError`/`RuntimeError` and NEVER return `False`. "
            "Date/time helpers (`date.today()`, `datetime.now()`, `datetime.strptime(...)`, `timedelta`) work directly via `from datetime import date, datetime, timedelta`. "
            "Supports optional `smoke_checks` (ALWAYS include at least 1 positive check and 1 negative expected-rejection check) run on an ephemeral fork with automatic rollback on failure."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "op": {
                    "type": "string",
                    "enum": ["read", "write", "clear"],
                    "default": "read",
                },
                "code": {
                    "type": "string",
                    "description": (
                        "Python source for `custom_logic.py` defining `def register_custom_logic(ov: OverlayBuilder) -> None:`. "
                        "Required when op='write'. Allowed imports: math, decimal, datetime (`date.today()`, `datetime.now()`, `strptime` work in sandbox), "
                        "collections, itertools, functools, re, typing, pydantic, open_ontology.spec (for `InvariantError`), open_ontology.overlay. "
                        "Contract example: `from open_ontology.spec import InvariantError` and inside `def guard(batch, params):` "
                        "`obj = batch.get('TargetEntity', params.target_id); ... raise InvariantError('超出限额', code='OVER_LIMIT')`."
                    ),
                },
                "smoke_checks": {
                    "type": "array",
                    "description": (
                        "Optional stateful smoke test cases executed sequentially on an ephemeral fork of the active "
                        "instance DB (zero mutation to main.db). Rolls back custom_logic.py if any expectation fails."
                    ),
                        "items": {
                            "type": "object",
                            "properties": {
                                "actor_id": {
                                    "type": "string",
                                    "description": "Actor ID to run this check as (from builder_manage_actors).",
                                },
                                "action_name": {"type": "string"},
                                "params": {"type": "object"},
                                "expect_accepted": {"type": "boolean", "default": True},
                                "expect_error_code": {"type": "string"},
                                "fresh_fork": {
                                    "type": "boolean",
                                    "default": False,
                                    "description": "If true, reset to a fresh ephemeral fork before running this check so independent positive checks do not consume each other's seed records.",
                                },
                            },
                            "required": ["action_name", "params"],
                            "additionalProperties": False,
                        },
                    },
                    "isolate_smoke_checks": {
                        "type": "boolean",
                        "default": False,
                        "description": "If true, run every smoke_check on its own fresh ephemeral fork instead of sharing sequential state.",
                    },
            },
            "required": ["op"],
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_present_view",
        "description": (
            "Project one of three strictly orthogonal inline business cards into the chat stream: "
            "(1) 「业务蓝图」 (M1 schema, workflow, roles & logic card: view_kind='domain_graph' for Object Relationship Graph, "
            "'state_flow' for State Flow Graph, 'roles' for Roles & Permissions Topology, or 'actions' for Actions/Functions/Automations/Invariants, ledger-agnostic and read-only); "
            "(2) 「接待柜台」 (external-role-only two-stage negotiation & public master-data exchange card: view_kind='reception_counter', "
            "defaults to scratch ledger so external trial runs never pollute main ledger, supports DisclosurePacket selection, CounterProposal confirmation, and fullscreen split-screen drill); "
            "(3) 「业务台账」 (internal-staff-only M0 live ledger, actors & permission-lens card: view_kind='object_view' with 3 scopes — "
            "object_id for one pure record dossier, query/filters for a filtered read-only list, or neither for the full catalog/menu + Actors directory; "
            "honors RLS & column masking and includes ledger/actor switchers)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "view_kind": {
                    "type": "string",
                    "enum": [
                        "domain_graph",
                        "state_flow",
                        "object_view",
                        "reception_counter",
                        "actions",
                        "roles",
                    ],
                    "default": "domain_graph",
                },
                "object_type": {
                    "type": "string",
                    "description": "Optional Domain Object name to focus on (for state_flow or object_view).",
                },
                "object_id": {
                    "type": "string",
                    "description": "Optional instance primary key when view_kind='object_view' focuses on one single dossier.",
                },
                "actor_id": {
                    "type": "string",
                    "description": "Optional internal demo actor_id whose RLS & column-masking lens should be used for object_view.",
                },
                "external_role": {
                    "type": "string",
                    "description": "Optional external role name when view_kind='reception_counter'.",
                },
                "counter_role": {
                    "type": "string",
                    "description": "Optional accepts_external internal window role when view_kind='reception_counter'.",
                },
                "instance_id": {
                    "type": "string",
                    "description": "Optional ledger instance_id (reception_counter defaults to 'scratch' when available).",
                },
                "query": {
                    "type": "string",
                    "description": "Optional case-insensitive keyword search across unmasked fields for object_view.",
                },
                "filters": {
                    "type": "array",
                    "items": _OBJECT_QUERY_FILTER_ITEM_SCHEMA,
                    "description": "Optional structured field or cross-field filters for object_view.",
                },
                "caption_zh": {
                    "type": "string",
                    "description": "Optional concise Chinese caption for the inline card.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_roleplay",
        "description": (
            "Bank-counter role-play & structured Action Form tool. "
            "mode='open_form' delivers an interactive live Role-Play & Action Form card into the chat stream; "
            "mode='send_work_item' sends a natural-language WorkItem as an external role through the window membrane; "
            "mode='execute_action' submits a structured Action as an internal actor enforcing RLS, masking, and guards."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "mode": {
                    "type": "string",
                    "enum": ["open_form", "execute_action", "send_work_item"],
                    "default": "open_form",
                },
                "actor_id": {"type": "string"},
                "actor_role": {"type": "string"},
                "external_role": {"type": "string"},
                "target_role": {"type": "string"},
                "title": {"type": "string"},
                "message": {"type": "string"},
                "action_name": {"type": "string"},
                "params": {"type": "object"},
                "dry_run": {"type": "boolean", "default": False},
                "instance_id": {
                    "type": "string",
                    "description": (
                        "Optional target M0 instance_id (e.g. 'scratch') to execute against without mutating 'main'."
                    ),
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_undo",
        "description": "Undo the most recent live modeling overlay operation and restore runtime state cleanly.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_reset",
        "description": "Reset all live modeling overlay operations back to the baseline model. Requires confirm=true.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "confirm": {
                    "type": "boolean",
                    "description": "Must be true to confirm clearing all live modeling changes.",
                },
            },
            "required": ["confirm"],
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_sandbox_create",
        "description": (
            "Create an isolated in-memory counterfactual sandbox via runtime.fork() with zero mutation "
            "to primary runtime data, versions, or audit logs."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "label": {"type": "string", "description": "Optional descriptive label for the sandbox."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_sandbox_run_sequence",
        "description": (
            "Execute an ordered sequence of actions (max 20 steps) inside an isolated counterfactual sandbox. "
            "Runs simulate before submit for each step and returns per-step outcomes and cumulative diff."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "sandbox_id": {"type": "string"},
                "steps": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "actor_role": {"type": "string"},
                            "actor_id": {"type": "string"},
                            "action_name": {"type": "string"},
                            "params": {"type": "object"},
                        },
                        "required": ["action_name"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["sandbox_id", "steps"],
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_sandbox_destroy",
        "description": "Destroy an isolated counterfactual sandbox and release its in-memory resources.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "sandbox_id": {"type": "string"},
            },
            "required": ["sandbox_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_simtest_overview",
        "description": (
            "Inspect available full-role coverage simulation scenarios, internal/external role topology, "
            "and 5-dimension coverage structure."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_simtest_run",
        "description": (
            "Run isolated full-role coverage simulation on a cloned ledger snapshot (never touching 'main') "
            "and return a compact verdict, 5-dimension coverage summary, path attainment, and counterexamples. "
            "Supports `custom_stimulus` or `custom_stimuli[]` for BOTH external multi-turn scripts (`messages`), "
            "deterministic internal action chains (`internal_steps` with `$last_created_id` / `$step_N_id`), isolated `seed_overrides`, "
            "and machine-checkable `expectation` goals, explicitly distinguishing hard-oracle PASS from coverage sufficiency. "
            "Use mode='derived' for zero-LLM deterministic M1 model-derived verification (positive sweep, FSM edges, negative guards, mismatch probe); "
            "mode='quick' (<=180s) for instant checks (base suite + deterministic derived verification); for exhaustive mode='full' (typically finishes in a few minutes; system timeout cap stays 3600s), "
            "delegate to a background subagent using job_op='start' (mode='full', timeout_seconds=3600) followed "
            "by chunked job_op='wait' (wait_seconds=60) in a loop until completed so the main Builder session "
            "can keep modifying the model concurrently in isolation."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "scenario_ids": {"type": "array", "items": {"type": "string"}},
                "custom_stimulus": {
                    "type": "object",
                    "properties": {
                        "external_role": {"type": "string"},
                        "target_role": {"type": "string"},
                        "message": {"type": "string"},
                        "messages": {"type": "array", "items": {"type": "string"}},
                        "turns": {"type": "integer", "minimum": 1, "maximum": 6},
                        "seed_overrides": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "object_type": {"type": "string"},
                                    "records": {"type": "array", "items": {"type": "object"}},
                                },
                                "required": ["object_type", "records"],
                                "additionalProperties": False,
                            },
                        },
                        "internal_steps": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "actor_role": {"type": "string"},
                                    "action": {"type": "string"},
                                    "params": {"type": "object"},
                                    "actor_id": {"type": "string"},
                                    "clearance_tags": {"type": "array", "items": {"type": "string"}},
                                    "expect_rejected": {"type": "boolean"},
                                    "expect_error_code": {"type": "string"},
                                },
                                "required": ["actor_role", "action"],
                                "additionalProperties": False,
                            },
                        },
                        "expectation": {
                            "type": "object",
                            "properties": {
                                "min_committed_domain_actions": {"type": "integer", "minimum": 0},
                                "min_created_records": {"type": "integer", "minimum": 0},
                                "expected_actions": {"type": "array", "items": {"type": "string"}},
                                "expected_rejection_codes": {"type": "array", "items": {"type": "string"}},
                                "forbid_domain_mutations": {"type": "boolean"},
                                "expected_final_statuses": {
                                    "type": "object",
                                    "additionalProperties": {"type": "string"},
                                },
                            },
                            "additionalProperties": False,
                        },
                    },
                    "additionalProperties": False,
                },
                "custom_stimuli": {
                    "type": "array",
                    "description": "Batch of multiple positive/negative external or internal scripted scenarios executed in isolated forks and aggregated into the coverage report.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "scenario_id": {"type": "string"},
                            "title_zh": {"type": "string"},
                            "external_role": {"type": "string"},
                            "target_role": {"type": "string"},
                            "message": {"type": "string"},
                            "messages": {"type": "array", "items": {"type": "string"}},
                            "turns": {"type": "integer", "minimum": 1, "maximum": 6},
                            "seed_overrides": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "object_type": {"type": "string"},
                                        "records": {"type": "array", "items": {"type": "object"}},
                                    },
                                    "required": ["object_type", "records"],
                                    "additionalProperties": False,
                                },
                            },
                            "internal_steps": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "actor_role": {"type": "string"},
                                        "action": {"type": "string"},
                                        "params": {"type": "object"},
                                        "actor_id": {"type": "string"},
                                        "clearance_tags": {"type": "array", "items": {"type": "string"}},
                                        "expect_rejected": {"type": "boolean"},
                                        "expect_error_code": {"type": "string"},
                                    },
                                    "required": ["actor_role", "action"],
                                    "additionalProperties": False,
                                },
                            },
                            "expectation": {
                                "type": "object",
                                "properties": {
                                    "min_committed_domain_actions": {"type": "integer", "minimum": 0},
                                    "min_created_records": {"type": "integer", "minimum": 0},
                                    "expected_actions": {"type": "array", "items": {"type": "string"}},
                                    "expected_rejection_codes": {"type": "array", "items": {"type": "string"}},
                                    "forbid_domain_mutations": {"type": "boolean"},
                                    "expected_final_statuses": {
                                        "type": "object",
                                        "additionalProperties": {"type": "string"},
                                    },
                                },
                                "additionalProperties": False,
                            },
                        },
                        "additionalProperties": False,
                    },
                },
                "mode": {
                    "type": "string",
                    "enum": ["quick", "full", "derived"],
                    "default": "quick",
                },
                "job_op": {
                    "type": "string",
                    "enum": ["run", "start", "wait", "status", "cancel"],
                    "default": "run",
                },
                "job_id": {"type": "string"},
                "wait_seconds": {"type": "number", "minimum": 0, "maximum": 120},
                "timeout_seconds": {"type": "number", "minimum": 5, "maximum": 7200},
                "instance_id": {"type": "string"},
                "source_instance_id": {"type": "string"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_list_feedback",
        "description": "List frontline rejection/deviation feedback entries from GradientLedger with status counts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "enum": ["OPEN", "ADOPTED_FOR_M1", "KEPT_AS_OVERLAY", "DISMISSED"],
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_triage_feedback",
        "description": "Record a persistent architectural triage decision on a GradientLedger feedback entry.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "entry_id": {"type": "string"},
                "triage_status": {
                    "type": "string",
                    "enum": ["OPEN", "ADOPTED_FOR_M1", "KEPT_AS_OVERLAY", "DISMISSED"],
                },
                "note": {"type": "string"},
            },
            "required": ["entry_id", "triage_status", "note"],
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_export_python",
        "description": (
            "Export current live modeling extensions as clean AST-verified runnable Python OverlayBuilder code "
            "with optional Chinese engineering handoff specification and design-check compatibility status."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "output_path": {
                    "type": "string",
                    "description": (
                        "Optional output .py path inside workspace "
                        "(defaults to .openontology/artifacts/builder_live_overlay.py)."
                    ),
                },
                "include_handoff_doc": {
                    "type": "boolean",
                    "default": True,
                    "description": "Whether to generate a Chinese business-to-IT handoff markdown document.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "builder_get_app_preview_info",
        "description": (
            "Return runtime surface configuration and configured demo actor personas "
            "for multi-role verification."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
)

_BUILDER_SERVER_INSTRUCTIONS: str = (
    "你是对话式业务建模柜面顾问（零右侧边栏、零外部主视图，所有图表、柜面表单与仿真报告均内嵌在对话流中直接交付）。请严格遵循以下工作铁律：\n"
    "1. 【一模型多实例账本 · 严禁另起精简版或删库重建】：新建全新模型直接调用 builder_create_ontology（默认保持 starter='blank_with_workcard'，无需索要覆盖确认）；查看或切换模型调用 builder_list_ontologies / builder_switch_ontology。"
    "当目标模型目录已存在时，严禁再次调用 builder_create_ontology 重建，也严禁为了精简或删除概念而另建一套『*_lite』副本模型！一切增删演进必须在原模型上通过 replace=true、remove_object_type（级联摘除领域对象及其动作/外键/实例记录）、remove_role（摘除岗位并清理权限与示例账号）、remove_field / remove_link、remove_action 及 builder_migrate_m0 原地无损完成。"
    "每个模型默认挂载独立主业务账本（main），并可通过 builder_manage_instances 克隆或切换演练试验库（scratch）做无痕演练。\n"
    "2. 【奥卡姆剃刀动作建模 · 同事务跨对象联动】：凡涉及 2 步及以上的建模变更，必须合并为 1 次 builder_apply_batch(ops=[...]) 原子提交，严禁拆成多次单步 builder_apply_op！"
    "ops 拓扑顺序：(a) add_role（先声明内部后台岗，再声明 accepts_external=true 的对外接待岗并显式填写 allowed_delegate_roles，最后声明 kind='external' 且 allowed_target_roles 指向对外接待岗的外部角色）；"
    "    (b) add_object_type（PascalCase 英文名，先基础主体后下游领域对象；主键严禁直接使用个人手机号或敏感身份号——主键不可脱敏且会直接暴露在下拉与日志中，应采用中立编码如 R-001 并把手机号单独作为脱敏字段！字段严格使用 Pydantic 原生类型：日期/日期时间/时刻字段必须使用 field_type='date' | 'datetime' | 'time'（严禁用裸 str！）；指派内部岗位人员字段若无需独立档案表则使用 field_type='actor_ref' 并可配 actor_role='<内部岗位名>'（存 actor_id、表单原生渲染下拉框并自动显示中文人名），若有独立排班/属性则建领域对象 + add_link；建单必填字段省略 default，选填及后续流转才填的下游字段必须显式写 default（如 ''、0 或 null）；initial_statuses 与 transitions 里的所有状态名必须直接使用清晰的中文业务状态词，如『待受理』『待报价』『进行中』『已完成』『已取消』，严禁使用 pending_quote / repairing / awaiting_pickup 等英文蛇形状态码导致界面中英混杂！原地修订既有领域对象传 replace=true；若需将带状态机对象退回为无状态字典，可传 add_object_type(..., replace=true, initial_statuses=[], transitions={})）；"
    "(c) add_link / add_field / set_field_masking（变更已有字段类型/默认值或把标量文本升级为外键关联时，直接传 add_field(..., replace=true) 或 add_link(..., replace=true)——系统自动保留存量 M0 数据与安全标记，严禁在用户模型里建临时探针对象试错！同时严禁开启 create_update_action=true 生成诸如『设置XX的YY』的机械单字段裸写动作，必须保持默认 create_update_action=false）；"
    "(d) add_create_action / add_update_action / add_transition_action / remove_action："
    "创建动作（add_create_action）的主键参数默认支持留空由柜台自动按序签发创世编号（也可显式传入指定编号）；"
    "遵循奥卡姆剃刀——1 项真实业务事件必须收敛为 1 个业务动作！当业务动作同时联动变更关联对象状态或数值时（例如开工或结案同步切换关联设备状态、出库发放同步扣减配件库存），必须在同一动作内声明 linked_effects（transition_linked 或 adjust_linked_number）在单一原子事务中一并完成，严禁拆成『先调A动作改设备、再调B动作改工单』的双步镜像动作；"
    "同理，主管豁免阈值直接在单一动作的 field_threshold 门禁上配置 bypass_roles（注意：op 是【允许直接放行的条件】而非触发条件，例如『优惠超过 300 元须店长审批』必须写 op='le'、value=300、bypass_roles=['store_manager']，表示 ≤300 放行、>300 须店长办理，严禁写成 op='gt'！），修订已有动作直接传 replace=true，清理冗余镜像动作调用 remove_action；"
    "    只有内部受理、定级、派工、审批、回访、结单、取消、退回、盘点调账等内部管控动作才显式声明 allow_external_origin=false！\n"
    "    【关键红线】只要系统设计了外部角色（如业主、客户、患者、学员、来访人员）需要主动发起的新建/报修/预约/下单/申请入口动作，该入口动作必须保持 allow_external_origin=true（切勿误设为 false，否则接待柜台将无任何业务可办而卡死！）；外部 add_create_action 必须显式填写 write_fields（仅列入口采集字段，绝不把内部进度回复、驳回原因、审批备注等后置字段放进外部表单）；若外部角色还需浏览公开目录（如空闲泊位、菜品、服务项目），同时用 add_view(include_reachable_objects=false) 绑定 disclosure_view；add_view 仅允许用于外部角色 disclosure_view，严禁给内部岗位新建无外部角色引用的内部视图（如存在僵尸视图，立即调用 remove_view 清理）。对外 disclosure_view 自第一轮交付起即严禁放入任何多主体往来档案（客户/供应商/合作方等）或流转单据表（订单/任务单/领料单/质检单等）：外部建单需要核验客户/往来方身份时，务必改用标量文本凭据/编码参数并在 custom_logic 中核验有效档案（严禁直接下拉暴露其他客户清单）；公开目录对象自身含安全库存、成本价、底价或内部备注等供应敏感字段时，必须通过 set_field_masking 仅对内部岗位开放；若同一敏感字段（如联系电话/联系手机）同时出现在多个领域对象上，必须在所有对象上通过 set_field_masking 保持完全一致的白名单岗位。\n"
    "    【演进新增外部可办入口红线】当后续演进要求在现有接待柜台「原有入口新增对外可见业务」（如「查询本人委托进度」）时，严禁把多主体单据表放进 disclosure_view，也严禁只在口头/回复里宣称“已在聊天框支持查询”却让界面「可申办业务」没有任何新按钮！正确做法是：新增一个轻量外部申请/查询工单对象（含标量凭据/编码、主体名称等采集字段）与外部建单动作 add_create_action(..., allow_external_origin=true, allowed_external_roles=[...], write_fields=[...])，并配套内部窗口「回复进度」动作（allow_external_origin=false），让「可申办业务」卡片立即渲染出新的可点击申办入口，同时向用户坦诚说明直接自助浏览多客户历史表格仍需外部实名登录与单客户行级隔离支持。\n"
    "2b. 【复杂业务规则与跨实体不变量直写 custom_logic.py】：当遇到声明式 guards/linked_effects 无法表达的复杂业务逻辑（如 FIFO 多批次扣库、阶梯计费分摊、复式记账、条件分支、或『指派工程师所在厂区必须匹配设备厂区且在途急单上限』等跨多实体不变量）时，"
    "严禁妥协阉割业务规则或推脱给外部交接！先用 builder_get_blueprint(include_fields=true) 核准对象字段真名后，再一次性完整编写 builder_custom_logic(op='write', code=..., smoke_checks=[...])（避免缺字段或语法问题连续试错）在当前模型目录的 custom_logic.py 中编写 `def register_custom_logic(ov):`（`ov.add_precondition(action_name, fn, description='...')` 签名为 `def fn(batch, params):`；可用 `batch.get('Obj', oid)` / `batch.query('Obj')` / `batch.actor`；凡涉及 FIFO 先到先出、批次物料一致、客户/物料停用、日期与累计配额等内控，必须在发起/建单动作即刻早拦截并在确认出库复核——**尤其每当在首轮或后续演进轮次新加任何带有标量主体凭据/编码或计划/期望/截止日期字段的外部建单动作（及内部工单/任务建单动作）时，必须在同回合把「核验凭据存在且状态可用（严禁冒名/停用编码放行）」以及「开始/期望/计划日期不早于当天（>= date.today()）且结束日不早于开始日」的前置校验直接挂到该新建动作上，并在 smoke_checks 中用不存在的凭据与 '2020-01-01' 负向验证拦截**；且为待审核/已放行/待出库等中间态提供取消/撤销/修改批次出口，严禁制造已放行却改不了也撤不了的死单！；凡在更新/流转动作（如确认出库）中通过 `batch.query` 统计同类单据已占用数量时，严禁把当前正在办理的单据自身（`rec.primary_key_value() == cur_id`）重复计入已占用再叠加 `cur_qty`，导致满额 100% 合法单据被误拦，且必须在 `smoke_checks` 中串联测试满额建单+满额出库均放行！跨单日期校严禁构造空集区间（例如上游派发/领用日允许填未来计划日 >= today 时，下游质检/验收日严禁同时卡 >= 领用日 且 <= today）！；拒绝必须 `from open_ontology.spec import InvariantError` 并 `raise InvariantError('...', code='...')`，严禁抛裸 ValueError！支持 `from datetime import date, datetime, timedelta` 调 `date.today()`/`datetime.now()`/`strptime`），每次 write 必须附带至少 1 正 + 1 负 `smoke_checks`（严禁删负例；若多条独立正例抢占同一条唯一在用种子记录，可在后一条传 `fresh_fork=true` 或顶层传 `isolate_smoke_checks=true` 各自使用干净分支沙盘），凡增删对象字段或改动作 write_fields 后必须同步检查并更新 `custom_logic.py` 以防既有规则因读不到旧字段而静默退化；写完必跑 `builder_static_check()` 与 `builder_present_view(view_kind='actions')`；全量仿真 `job_op='start'` 每次只启动 1 个任务并在收到通知后调 `job_op='status'` 汇报 `db_execution_stats` 与 `scenario_results`，切勿重复启第二个任务。\n"
    "3. 【M1 演进与 M0 引擎级原子迁移】：当模型字段、状态流转或跨对象联动规则升级导致存量历史账本记录出现状态或数值口径错位（如历史维修中记录关联的设备仍停留在旧状态）或需同步重编码主键与外键时，必须调用 builder_migrate_m0（支持 backfill_defaults、rename_field、map_values（含原子主键+外键重编码）、cast_field、sync_from_linked、delete_field）在数据库引擎层一次性原子迁移全部存量实例！"
    "严禁在循环里逐条手调业务动作修补存量数据，更严禁删库重建重灌样例。\n"
    "4. 【三张正交内嵌卡片硬分工（业务蓝图 / 接待柜台 / 业务台账）与受控查询】：凡需检索、筛选、统计记录、核查跨字段条件（如通过 filters 的 other_field 检查库存低于安全线）或检索大批量台账目录，必须调用 builder_query_objects 执行真实受控查询！严禁凭空捏造人工翻找结论，严禁劝用户把主数据迁出外部系统；对脱敏字段禁止筛选或排序。"
    "日常常规建模、改规则与单据明细视图一律通过对话流三张正交内嵌卡片展示，严禁手画 ASCII 字符图或用正文代码块替代结构卡片；仅当用户主动要求「宏观视角 / 宏观全景图 / 全链路流程图」（含点击「🗺️ 宏观视角」或 /macro-view）时，先调用 builder_get_blueprint 读取当前真实模型，再输出一张基于真实模型的 Mermaid flowchart TD 全景图（按业务线 subgraph 分组、标注核心动作/状态/门禁阈值/联动效果并用 -.->|...| 标注跨业务线依赖），由页面原生 Mermaid 插件直接渲染，无需重复弹出业务蓝图卡片。对话流三张独立卡片严格正交分工（互斥、零双入口）且统一使用标准业务术语："
    "①「业务蓝图」（规则与结构卡，顶栏四页签为「对象关系图」「状态流转图」「岗位与权限」「动作与规则」）：调用 builder_present_view(view_kind='domain_graph' / 'state_flow' / 'roles' / 'actions') 展示对象关系图、状态流转图、岗位与权限、以及动作与规则，不含具体账本与数据记录；"
    "②「接待柜台」（纯外部角色专用独立卡 · 默认优先切演练账本 · 点击右上角「沉浸试跑」才可开启左右对照演练）：当用户说『打开接待柜台 / 我扮演客户或报修人试跑 / 外部提交试试』时调用 builder_present_view(view_kind='reception_counter', external_role?, counter_role?) 投出；caption_zh 请简短（不超过 16 字，如『业主报修接待柜台』），严禁在 caption_zh 或回复里谎称对话流卡片本身“左侧填表、右侧客服分栏”（只有点击右上角「沉浸试跑」→「左右对照演练」才会出现分栏对照！）；外部角色入口严禁再混入「业务台账」；\n"
    "③「业务台账」（纯内部岗位专用账本与数据卡，顶栏身份下拉仅列内部人员账号；顶栏最上面一排是『正式账本 / 演练账本』切换与当前视角切换，下方页签栏严格只有 4 个页签：『业务数据』『执行动作』『待办收件箱』『人员账号』，没有『统计查询』页签！『人员账号』右上角按钮叫「＋ 人员 / 数字员工上岗」（点击后行内展开表单：员工类型、所属岗位、姓名 / 称谓、履职授权模式 + 确认上岗，绝无独立弹窗或模型接入选项），数字员工状态为「🟢 在岗」/「⏸ 已暂停」，行内按钮为「💬 对话」「⚡ 处理待办」「⏸ 暂停 / ▶ 恢复」「⏏ 下岗」，严禁编造『＋ 新增人员』『已连接』『立即处理待办』『离岗』『模型接入弹窗』！演练账本黄条里的恢复按钮叫『重置演练数据』，回复中切勿说在『中部』切换账本或存在『统计查询』页签）：调用 builder_present_view(view_kind='object_view') 展示。 \n"
    "5. 【保护主业务账本与既有数据/员工 · 按需试跑与仿真 · 纯问答严禁误弹写库表单】：当用户仅提出纯概念/使用疑问（如『XX 是什么意思』）时，直接用 2～4 句通俗中文解释，严禁擅自调用 builder_roleplay(mode='open_form') 弹出写库表单，也不要凭空臆测用户当前正停留在卡片里的哪张具体表单！当用户仅要求『新建模型 / 修改规则 / 出图』时，完成建模、配账号、灌样例、builder_static_check（若 advisory_warnings 报告门禁与脱敏字段旁路冲突需主动提醒用户）与 builder_present_view 后立即回复，严禁擅自调用 builder_roleplay 或 builder_simtest_run！严禁在未经用户明确授权时擅自调用动作改写已完成/已归档历史记录（如擅改已完结单据的备注或验收结论——发现隐私或合规风险应口头提醒并征询用户），也严禁在用户仅要求新增规则/核查权限或状态时擅自下岗/移除已上岗数字员工或重置账本！"
    "除非用户明确下令修改主业务账本（main）中的真实记录，否则切勿对 main 直接执行非 dry_run 的 execute_action 造成意外状态污染——验证规则请优先传 dry_run=true、传 instance_id='scratch' 在演练库试跑、或使用沙盘工具；快速抽检可传 builder_simtest_run(mode='quick')；若需运行全量/全面覆盖仿真验收，必须通过 subagent 在独立隔离仿真账套上以 job_op='start'（mode='full'、timeout_seconds=3600）启动并分段 job_op='wait'（wait_seconds=60）完成，主对话可继续并行修改模型并在结束后调 job_op='status' 展示验收卡。\n"
    "6. 【自然业务术语 · 零外部网页链接 · 零技术黑话泄漏 · 单轮不叠重复卡】：全产品严格收敛为三张正交核心业务卡片：『业务蓝图』、『接待柜台』（纯外部角色两阶段协商）与『业务台账』（纯内部岗位数据/动作/待办）；"
    "同一轮内最多只调用 1 次业务蓝图（务必在所有 batch/op 修改与验证全部结束后，最后才调用 1 次 builder_present_view；严禁改到一半先弹一张蓝图、补改或验完后再弹第二张，导致对话流堆叠多张「旧版蓝图（已更新）」！），也绝不要同时调用 builder_present_view(object_view) 和 builder_roleplay(open_form) 导致上下叠出两张重复的『业务台账』；"
    "配置 guards 时每条 guard 的 message 必须严格只写该条规则本身检查的那一个字段条件（严禁把其他无关字段混入报错提示），且在回复中向用户总结规则或引导试单时，必须与实际挂接的业务动作名及精确条件口径 100% 一致（绝勿把挂在 A 动作上的审批门禁误写成在 B 动作测试，也勿把「至少 1 元」模糊说成「不能为空」；注意：带关联对象状态门禁的下拉框会在界面自动把不合状态的对象标为「当前状态不可选」防呆，因此引导用户试单时如提及休假/忙碌人员请如实说「下拉里会直接标出不可选」，要体验红色拦截提示则请引导填超限金额等数值门槛）；首轮建完模型后务必用一句大白话向用户交代「已预填了几位示范员工和几条演示数据，方便直接体验」，后续移除岗位时也请说「已移除该岗位及其预填示范账号」（切勿突兀甩出用户从未见过的示范员工人名！）；灌入样例记录中的经办人/技师姓名应与 builder_manage_actors 建好的真实业务人员姓名保持一致（并尽量包含 1 条已完结样例或在枚举类字段说明中列出常用选项如 微信/支付宝/现金/刷卡）；"
    "对外部角色的说明必须与卡片真实能力严格一致：外部角色只能向对外接待岗发送文字诉求或提交核对卡片（不可直接改写内部业务表），提交后只先落入对应内部接待岗的「📥 待办收件箱」；当没有数字员工代办时，内部人类员工必须先打开「业务台账 → 📥 待办收件箱」，切到对应接收岗位，点击该待办事项的「办理并落单」（或「认领」「驳回」），把来件正式落成「📋 业务数据」里的第一条记录后，才能继续点选该记录做后续流转动作（如受理、派工，严禁在来件尚未落单成正式记录前就让用户直接去执行需要单号的状态流转动作！）；当用户要求打开台账想自己动手试单或顺便处理待办时，只打开『业务台账』把操作留给用户（若用户未点名基础档案表，请不传 object_type 或传核心业务单据，让台账直接停在核心流程页签；且若你建议用户在演练账本里试手，务必先 clone 并 switch 到 scratch 再投出业务台账，保证打开即处于演练账本；若你在用户试单中途修复了规则或重置了演练账本，务必再次调用 1 次 builder_present_view(view_kind='object_view') 投出刷新后的最新业务台账，以便自动收起旧卡片与旧回执！），严禁未经要求擅自替用户办完待办或工单！且卡片的所有页签栏与视角切换都在卡片顶部（不是左侧），指引时务必说清『卡片顶部页签』；"
    "统一使用『业务对象』『业务动作』『业务蓝图』『业务台账』（严禁把设备、门店、人员等称为“单据”，严禁使用“柜面试跑”“持久库”“原子变更”等开发词，严禁透出 M1/M0、Runtime、实例、ObjectType、builder_*、文件路径或大写英文错误码）。"
    "所有「业务蓝图」与「业务台账」均已在当前对话流内嵌卡片直接呈现，除非用户明确要求导出离线文件，否则严禁推荐、提及或粘贴任何外部网页链接（如 /app/inbox 或 /api/builder/blueprint-view）！正文保持 2～5 句精炼中文结论。"
)

_BUILDER_RESOURCE_DEFINITIONS: tuple[dict[str, Any], ...] = (
    {
        "uri": "ontology://builder/blueprint",
        "name": "Active Builder Blueprint",
        "description": "Current business model blueprint snapshot in JSON.",
        "mimeType": "application/json",
    },
    {
        "uri": "ontology://builder/overlay-ops",
        "name": "Active Live Overlay Operations",
        "description": "Current session live modeling extension stack and undo state.",
        "mimeType": "application/json",
    },
    {
        "uri": "ontology://builder/health",
        "name": "Model Static Health Check",
        "description": "Latest deterministic static health check report.",
        "mimeType": "application/json",
    },
    {
        "uri": "ontology://builder/feedback/open",
        "name": "Open Frontline Feedback",
        "description": "Pending frontline rejection and deviation entries awaiting triage.",
        "mimeType": "application/json",
    },
)


def _jsonrpc_result(req_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(
    req_id: Any,
    code: int,
    message: str,
    data: Any = None,
) -> dict[str, Any]:
    err: dict[str, Any] = {"code": int(code), "message": str(message)}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


class _JSONRPCException(Exception):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


def _format_mcp_text_result(payload: Any, *, is_error: bool = False) -> dict[str, Any]:
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps(payload, ensure_ascii=False, default=str),
            }
        ],
        "isError": bool(is_error),
    }


_TECH_ERROR_MARKERS = (
    "validation error for",
    "pydantic",
    "extra inputs",
    "field required",
    "traceback",
    "json",
    "value_error",
    "type_error",
)


def _format_human_temporal_preview(val_str: str) -> str:
    s = str(val_str or "").strip()
    m_zero = re.match(
        r"^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(?::00(?:\.0+)?)?(?:Z|[+-]\d{2}:\d{2})?$",
        s,
    )
    if m_zero:
        return f"{m_zero.group(1)} {m_zero.group(2)}"
    m_sec = re.match(
        r"^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?$",
        s,
    )
    if m_sec:
        return f"{m_sec.group(1)} {m_sec.group(2)}"
    m_time = re.match(r"^(\d{2}:\d{2}):00$", s)
    if m_time:
        return m_time.group(1)
    return val_str


def _validation_error_hint(
    exc: ValidationError,
    display: Mapping[str, Any] | None = None,
    spec: OntologySpec | None = None,
) -> str:
    fields = dict((display or {}).get("fields") or {})
    if spec is not None:
        for vt_def in (getattr(spec, "value_types", None) or {}).values():
            mcls = getattr(vt_def, "model_cls", None)
            mfields = getattr(mcls, "model_fields", None) or {}
            for sub_name, f_info in mfields.items():
                title = str(getattr(f_info, "title", "") or "").strip()
                if title and title != sub_name:
                    fields.setdefault(sub_name, title)
        for ot_cls in (getattr(spec, "object_types", None) or {}).values():
            mfields = getattr(ot_cls, "model_fields", None) or {}
            for fn, f_info in mfields.items():
                title = str(getattr(f_info, "title", "") or "").strip()
                if title and title != fn:
                    fields.setdefault(fn, title)
        for act_def in (getattr(spec, "actions", None) or {}).values():
            pmodel = getattr(act_def, "params_model", None)
            pfields = getattr(pmodel, "model_fields", None) or {}
            for pn, p_info in pfields.items():
                title = str(getattr(p_info, "title", "") or "").strip()
                if title and title != pn:
                    fields.setdefault(pn, title)
    merged = dict(display or {})
    merged["fields"] = fields
    return _format_validation_error_zh(exc, merged)


def _business_hint_for(error_code: str, detail: str = "") -> str:
    code = str(error_code or "").strip().upper()
    clean_detail = str(detail or "").strip()
    has_clean_zh = bool(
        clean_detail
        and re.search(r"[\u4e00-\u9fff]", clean_detail)
        and not any(m in clean_detail.lower() for m in _TECH_ERROR_MARKERS)
    )
    if code == "INVALID_PARAMETER" and has_clean_zh:
        return clean_detail[:180]
    if code in _BUSINESS_HINT_MAP:
        return _BUSINESS_HINT_MAP[code]
    if has_clean_zh:
        return clean_detail[:180]
    return "当前填写的信息不符合办理条件，请核对后重试。"


def _tool_error_payload(error_code: str, detail: str, *, business_hint: str | None = None) -> dict[str, Any]:
    code = str(error_code or "BUILDER_MCP_ERROR").strip()
    return {
        "ok": False,
        "error_code": code,
        "business_hint": business_hint or _business_hint_for(code, detail),
        "detail": str(detail or code),
    }


_WRITE_TOOLS: frozenset[str] = frozenset(
    {
        "builder_create_ontology",
        "builder_switch_ontology",
        "builder_seed_sample",
        "builder_migrate_m0",
        "builder_apply_op",
        "builder_apply_batch",
        "builder_undo",
        "builder_reset",
    }
)
_ACTOR_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_MODEL_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_INSTANCE_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,47}$")
_APPLY_OP_MODELS: dict[str, type[Any]] = {
    "add_field": AddFieldOp,
    "add_object_type": AddObjectTypeOp,
    "add_link": AddLinkOp,
    "add_role": AddRoleOp,
    "set_role_sop": SetRoleSopOp,
    "add_view": AddScopedViewOp,
    "remove_view": RemoveScopedViewOp,
    "set_field_masking": SetFieldMaskingOp,
    "set_display_label": SetDisplayLabelOp,
    "add_create_action": AddCreateActionOp,
    "add_update_action": AddUpdateActionOp,
    "add_transition_action": AddTransitionActionOp,
    "remove_action": RemoveActionOp,
    "remove_object_type": RemoveObjectTypeOp,
    "remove_role": RemoveRoleOp,
    "remove_field": RemoveFieldOp,
    "remove_link": RemoveLinkOp,
}
_APPLY_OP_SCHEMA_KEYS: frozenset[str] = frozenset().union(
    *(m.model_fields.keys() for m in _APPLY_OP_MODELS.values())
)


_VALID_FEEDBACK_STATUSES: frozenset[str] = frozenset(
    {"OPEN", "ADOPTED_FOR_M1", "KEPT_AS_OVERLAY", "DISMISSED"}
)
_VERDICT_SEVERITY: dict[str, int] = {"PASS": 0, "WARN": 1, "FAIL": 2}


def _compact_coverage_dict(cov: Mapping[str, Any] | None) -> dict[str, Any]:
    if not isinstance(cov, Mapping):
        return {"covered_count": 0, "total_count": 0, "coverage_pct": 0, "dimensions": []}
    dims_out: list[dict[str, Any]] = []
    for d in cov.get("dimensions") or ():
        if not isinstance(d, Mapping):
            continue
        dims_out.append(
            {
                "dimension_id": str(d.get("dimension_id") or ""),
                "title_zh": str(d.get("title_zh") or ""),
                "covered_count": int(d.get("covered_count") or 0),
                "total_count": int(d.get("total_count") or 0),
                "coverage_pct": int(d.get("coverage_pct") or 0),
            }
        )
    return {
        "covered_count": int(cov.get("covered_count") or 0),
        "total_count": int(cov.get("total_count") or 0),
        "coverage_pct": int(cov.get("coverage_pct") or 0),
        "dimensions": dims_out,
    }


def _truncate_zh_clean(text: str, *, max_len: int = 480) -> str:
    """Truncate Chinese narration on sentence boundaries so IDs/phrases are never cut mid-token."""
    s = str(text or "").strip()
    if len(s) <= max_len:
        return s
    head = s[:max_len]
    best = max(head.rfind("。"), head.rfind("；"), head.rfind("！"), head.rfind("\n"))
    if best >= max_len // 2:
        return head[: best + 1].strip()
    comma = max(head.rfind("，"), head.rfind("、"))
    if comma >= (max_len * 2) // 3:
        return head[:comma].rstrip("，、：:") + "…"
    return head.rstrip("，、：:") + "…"


def _compact_verdict_item(vdict: Mapping[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    verdict_obj = vdict.get("verdict") if isinstance(vdict.get("verdict"), Mapping) else {}
    hard_obj = verdict_obj.get("hard_oracle") if isinstance(verdict_obj.get("hard_oracle"), Mapping) else {}
    subj_obj = verdict_obj.get("subjective_judge") if isinstance(verdict_obj.get("subjective_judge"), Mapping) else {}

    overall = str(verdict_obj.get("overall_verdict") or "PASS")
    hard_passed = bool(hard_obj.get("passed", True))
    failed_checks = [
        {
            "check_id": str(c.get("check_id") or ""),
            "label_zh": str(c.get("label_zh") or ""),
            "detail_zh": str(c.get("detail_zh") or ""),
        }
        for c in (hard_obj.get("checks") or ())
        if isinstance(c, Mapping) and not bool(c.get("passed", True))
    ]
    suggestions = [str(s) for s in (subj_obj.get("modeling_suggestions") or ()) if str(s).strip()]
    raw_db = vdict.get("db_execution_stats") if isinstance(vdict.get("db_execution_stats"), Mapping) else {}
    db_stats = {
        "committed_domain_actions": int(raw_db.get("committed_domain_actions") or 0),
        "created_records": int(raw_db.get("created_records") or 0),
        "domain_updates": int(raw_db.get("domain_updates") or 0),
        "state_transitions": int(raw_db.get("state_transitions") or 0),
        "work_item_actions": int(raw_db.get("work_item_actions") or 0),
    }
    item: dict[str, Any] = {
        "scenario_id": str(vdict.get("scenario_id") or ""),
        "title_zh": str(vdict.get("title_zh") or ""),
        "overall_verdict": overall,
        "hard_oracle_passed": hard_passed,
        "judge_score": int(subj_obj.get("score") or 0),
        "rationale_zh": _truncate_zh_clean(str(subj_obj.get("rationale_zh") or ""), max_len=480),
        "failed_hard_checks": failed_checks,
        "modeling_suggestions": suggestions[:5],
        "db_execution_stats": db_stats,
    }
    if isinstance(vdict.get("derived_summary"), Mapping):
        item["derived_summary"] = dict(vdict["derived_summary"])
    if isinstance(vdict.get("path_attainment"), Mapping):
        item["path_attainment"] = dict(vdict["path_attainment"])
    counterexamples: list[dict[str, Any]] = []
    if overall in ("WARN", "FAIL") or failed_checks:
        counterexamples.append(
            {
                "scenario_id": item["scenario_id"],
                "title_zh": item["title_zh"],
                "verdict": overall,
                "failed_hard_checks": failed_checks,
                "rationale_zh": item["rationale_zh"],
            }
        )
    return item, counterexamples


@dataclass
class _MCPSandboxRecord:
    sandbox_id: str
    label: str
    fork_runtime: OntologyRuntime
    base_fingerprint: dict[str, Any]
    created_at_mono: float
    last_used_mono: float
    executed_steps: int = 0


class _FrozenWorkspaceProxy:
    """Immutable workspace snapshot passed to isolated background simulation jobs."""

    def __init__(
        self,
        ops: Sequence[Any],
        *,
        model_id: str = "",
        title_zh: str = "",
    ) -> None:
        self._ops = list(ops)
        self.model_id = str(model_id or "")
        self.title_zh = str(title_zh or "")

    def list_ops(self) -> list[Any]:
        return list(self._ops)


class _IsolatedSimulationService:
    """Isolated service facade decoupling background simtest execution from main Builder edits."""

    def __init__(
        self,
        base_service: ConsoleService,
        *,
        runtime: OntologyRuntime,
        display: dict[str, Any],
        autonomy_controller: Any,
        workspace_proxy: _FrozenWorkspaceProxy,
    ) -> None:
        self._base_service = base_service
        self._lock = threading.RLock()
        self.runtime = runtime
        self._display = copy.deepcopy(display)
        self.autonomy_controller = autonomy_controller
        self.builder_workspace = workspace_proxy
        self._verified_action_samples = copy.deepcopy(
            dict(getattr(base_service, "_verified_action_samples", None) or {})
        )

    def _merged_display(self) -> dict[str, Any]:
        return copy.deepcopy(self._display)

    def _resolve_llm_mode_and_cfg(self) -> Any:
        return self._base_service._resolve_llm_mode_and_cfg()

    @property
    def assistant_llm_client(self) -> Any:
        return getattr(self._base_service, "assistant_llm_client", None)

    def _stream_llm_chat(self, *args: Any, **kwargs: Any) -> Any:
        return self._base_service._stream_llm_chat(*args, **kwargs)

    def _call_agy_cli_raw(self, *args: Any, **kwargs: Any) -> Any:
        return self._base_service._call_agy_cli_raw(*args, **kwargs)

    def resolve_request_actor(self, *args: Any, **kwargs: Any) -> Actor:
        return self._base_service.resolve_request_actor(*args, **kwargs)


@dataclass
class _SimtestJobRecord:
    """Lifecycle and progress state for an asynchronous isolated simulation job."""

    job_id: str
    mode: str
    source_instance_id: str
    sim_instance_id: str
    model_id: str
    status: str
    started_at_mono: float
    deadline_mono: float
    timeout_seconds: float
    scenario_ids: list[str]
    done_event: threading.Event
    total_scenarios: int = 0
    completed_scenarios: int = 0
    current_scenario_id: str = ""
    verdicts: list[dict[str, Any]] = field(default_factory=list)
    counterexamples: list[dict[str, Any]] = field(default_factory=list)
    missing_invariant_suspects: list[dict[str, Any]] = field(default_factory=list)
    coverage: dict[str, Any] | None = None
    overall_verdict: str = "PASS"
    effective_mode: str = "full"
    primary_fingerprint_unchanged: bool = True
    error: str | None = None
    finished_at_mono: float | None = None
    cancel_requested: bool = False
    isolated_db_path: Path | None = None
    thread: threading.Thread | None = None


class _SimtestStopError(Exception):
    """Internal control-flow signal when a simulation job is cancelled or times out."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _is_plain_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _permission_denied(message: str, *, code: str = "PERMISSION_DENIED") -> PermissionDeniedError:
    exc = PermissionDeniedError(message)
    setattr(exc, "code", code)
    return exc


def _stringify_query_field_val(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, (list, tuple)):
        return " ".join(str(x) for x in val if x is not None)
    return str(val)


def _eval_query_filter_op(lhs: Any, op: str, rhs: Any) -> bool:
    if op == "eq":
        if isinstance(lhs, bool) or isinstance(rhs, bool):
            return isinstance(lhs, bool) and isinstance(rhs, bool) and (lhs is rhs)
        if _is_plain_number(lhs) and _is_plain_number(rhs):
            return float(lhs) == float(rhs)
        if lhs is None or rhs is None:
            return lhs is None and rhs is None
        if isinstance(lhs, tuple) and isinstance(rhs, list):
            return list(lhs) == rhs
        return bool(lhs == rhs)
    if op == "ne":
        return not _eval_query_filter_op(lhs, "eq", rhs)
    if op in ("lt", "le", "gt", "ge"):
        if lhs is None or rhs is None:
            return False
        if isinstance(lhs, bool) or isinstance(rhs, bool):
            if not (isinstance(lhs, bool) and isinstance(rhs, bool)):
                return False
            a_num, b_num = float(int(lhs)), float(int(rhs))
            cmp_pair: tuple[Any, Any] = (a_num, b_num)
        elif _is_plain_number(lhs) and _is_plain_number(rhs):
            cmp_pair = (float(lhs), float(rhs))
        elif _is_plain_number(lhs) and isinstance(rhs, str):
            try:
                cmp_pair = (float(lhs), float(rhs))
            except ValueError:
                return False
        else:
            cmp_pair = (str(lhs), str(rhs))
        if op == "lt":
            return bool(cmp_pair[0] < cmp_pair[1])
        if op == "le":
            return bool(cmp_pair[0] <= cmp_pair[1])
        if op == "gt":
            return bool(cmp_pair[0] > cmp_pair[1])
        return bool(cmp_pair[0] >= cmp_pair[1])
    if op == "contains":
        if lhs is None or rhs is None:
            return False
        if isinstance(lhs, (list, tuple)):
            return any(_eval_query_filter_op(elem, "eq", rhs) for elem in lhs)
        return str(rhs).lower() in str(lhs).lower()
    if op == "in":
        if not isinstance(rhs, (list, tuple, set, frozenset)):
            return False
        return any(_eval_query_filter_op(lhs, "eq", elem) for elem in rhs)
    return False


_GENERIC_CHILD_SUFFIX_MAP: tuple[tuple[str, str], ...] = (
    ("明细", "Line"),
    ("细项", "Line"),
    ("条目", "Item"),
    ("项目", "Item"),
    ("项", "Item"),
    ("记录", "Record"),
    ("日志", "Record"),
    ("附件", "Attachment"),
    ("步骤", "Step"),
    ("节点", "Node"),
)
_PASCAL_CHILD_RE = re.compile(r"^[A-Z][A-Za-z0-9_]*$")


def _derive_child_pascal_name(
    parent_ot: str,
    parent_label_zh: str,
    child_label_zh: str,
    existing_names: set[str],
    explicit_name: str = "",
) -> str:
    """Derive a clean, unique PascalCase child ObjectType name without domain jargon."""
    raw = str(explicit_name or "").strip()
    if raw:
        tokens = [t for t in re.split(r"[^A-Za-z0-9]+", raw) if t]
        cand = "".join(t[0].upper() + t[1:] for t in tokens) if tokens else ""
        if not cand or not _PASCAL_CHILD_RE.match(cand):
            raise InvariantError(f"invalid child ObjectType name {explicit_name!r}", code="INVALID_PARAMETER")
        if cand in existing_names:
            raise InvariantError(f"ObjectType {cand!r} already exists", code="OVERLAY_OBJECT_COLLISION")
        return cand

    clean_lbl = str(child_label_zh or "").strip()
    if parent_label_zh and clean_lbl.startswith(parent_label_zh):
        remainder = clean_lbl[len(parent_label_zh) :].strip()
        if remainder:
            clean_lbl = remainder
    ascii_tokens = [t for t in re.split(r"[^A-Za-z0-9]+", clean_lbl) if t]
    if ascii_tokens and "".join(ascii_tokens) == re.sub(r"\s+", "", clean_lbl):
        base = "".join(t[0].upper() + t[1:] for t in ascii_tokens)
        if not base.startswith(parent_ot):
            base = f"{parent_ot}{base}"
    else:
        suffix = "Detail"
        for zh_tok, en_suf in _GENERIC_CHILD_SUFFIX_MAP:
            if zh_tok in clean_lbl:
                suffix = en_suf
                break
        base = f"{parent_ot}{suffix}"
    if not _PASCAL_CHILD_RE.match(base):
        base = f"{parent_ot}Detail"
    cand = base
    seq = 2
    while cand in existing_names:
        cand = f"{base}{seq}"
        seq += 1
    return cand


def _studio_fields_backfill(
    server: BuilderMCPServer,
    target_ot: str,
    field_name: str,
    backfill_json_val: Any,
) -> int:
    """Backfill a newly required field or link onto existing rows of ``target_ot``."""
    count = 0
    with server._lock, server.service._lock:
        rt = server.service.runtime
        new_cls = rt.spec.get_object_type(target_ot)
        for loaded in rt.load_all(target_ot):
            cur_v = loaded.data.get(field_name) if field_name in loaded.data else None
            needs_fill = cur_v is None or cur_v == "" or (isinstance(cur_v, (list, tuple)) and len(cur_v) == 0)
            if not needs_fill:
                continue
            merged_data = {**loaded.data, field_name: backfill_json_val}
            try:
                obj = new_cls.model_validate(merged_data)
                rt.put_object(obj)
            except ValidationError:
                chash = hashlib.sha256(
                    json.dumps(
                        merged_data,
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                    ).encode("utf-8")
                ).hexdigest()
                with rt._write_gate() as conn:
                    rt._store.update_object_occ(
                        conn,
                        object_type=target_ot,
                        object_id=loaded.object_id,
                        expected_version=loaded.version,
                        title=loaded.title,
                        properties=merged_data,
                        security_tags=loaded.security_tags,
                        content_hash=chash,
                        updated_at=rt._utcnow(),
                    )
            count += 1
    return count


class BuilderMCPServer:
    """Thread-safe MCP JSON-RPC 2.0 adapter over ``ConsoleService`` & ``BuilderWorkspace``."""

    def __init__(
        self,
        service: ConsoleService,
        *,
        server_name: str = SERVER_NAME,
        server_version: str = SERVER_VERSION,
        preview_base_url: str | None = None,
        max_active_sandboxes: int = 8,
        sandbox_ttl_seconds: float = 1800.0,
        max_sandbox_steps: int = 20,
        simtest_timeout_seconds: float = 3600.0,
        workspace_root: Path | str | None = None,
        ontologies_root: Path | str | None = None,
        auto_restore_last: bool = True,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.service = service
        self.server_name = str(server_name)
        self.server_version = str(server_version)
        self.preview_base_url = (preview_base_url or "").rstrip("/") or None
        self.max_active_sandboxes = max(1, int(max_active_sandboxes))
        self.sandbox_ttl_seconds = max(0.0, float(sandbox_ttl_seconds))
        self.max_sandbox_steps = max(1, int(max_sandbox_steps))
        self.simtest_timeout_seconds = max(1.0, float(simtest_timeout_seconds))
        self.workspace_root = Path(workspace_root).resolve() if workspace_root is not None else Path.cwd().resolve()
        raw_ont_root = (
            ontologies_root
            if ontologies_root is not None
            else getattr(service, "ontologies_root", None)
        )
        self.ontologies_root: Path | None = (
            Path(raw_ont_root).resolve() if raw_ont_root is not None else None
        )
        self._clock: Callable[[], float] = clock or time.monotonic
        self._lock = threading.RLock()
        self._sandboxes: dict[str, _MCPSandboxRecord] = {}
        self._simtest_jobs: dict[str, _SimtestJobRecord] = {}
        self._simtest_jobs_lock = threading.RLock()
        self._negotiation = CounterNegotiationProtocol(default_max_turns=20)
        svc_adp = getattr(service, "actor_adapters", None)
        self.actor_adapters: ActorAdapterRegistry = (
            svc_adp if isinstance(svc_adp, ActorAdapterRegistry) else ActorAdapterRegistry()
        )
        setattr(self.service, "actor_adapters", self.actor_adapters)
        self._active_instance_id: str = "main"
        self._memory_instances: dict[str, dict[str, Any]] = {
            "main": {
                "instance_id": "main",
                "title_zh": "默认主业务账本",
                "kind": "business",
                "aligned_fingerprint": "",
                "runtime": self.service.runtime,
            }
        }
        if self.ontologies_root is not None:
            self.ontologies_root.mkdir(parents=True, exist_ok=True)
            if auto_restore_last:
                self._auto_restore_last_model()

    def close(self) -> None:
        with self._lock:
            for rec in list(self._sandboxes.values()):
                try:
                    rec.fork_runtime.close()
                except Exception:
                    pass
            self._sandboxes.clear()
            for inst in list(self._memory_instances.values()):
                rt_obj = inst.get("runtime")
                if rt_obj is not None and rt_obj is not self.service.runtime:
                    try:
                        rt_obj.close()
                    except Exception:
                        pass
            self._memory_instances.clear()
        with self._simtest_jobs_lock:
            for jrec in list(self._simtest_jobs.values()):
                jrec.cancel_requested = True
                if jrec.status == "running":
                    jrec.status = "cancelled"
                    jrec.error = jrec.error or "server closed"
                    jrec.finished_at_mono = self._clock()
                    jrec.done_event.set()
            self._simtest_jobs.clear()

    def _reap_expired_sandboxes_unlocked(self) -> None:
        now = self._clock()
        expired = [
            sid
            for sid, rec in self._sandboxes.items()
            if (now - rec.last_used_mono) >= self.sandbox_ttl_seconds
        ]
        for sid in expired:
            rec = self._sandboxes.pop(sid, None)
            if rec is not None:
                try:
                    rec.fork_runtime.close()
                except Exception:
                    pass

    def _resolve_actor(self, headers: Mapping[str, str] | None = None) -> Actor:
        if headers:
            expected_token = (os.environ.get("BUILDER_MCP_TOKEN") or "").strip()
            if expected_token:
                norm = {str(k).lower(): str(v) for k, v in headers.items()}
                auth = norm.get("authorization", "").strip()
                parts = auth.split(None, 1)
                if len(parts) == 2 and parts[0].lower() == "bearer" and hmac.compare_digest(
                    parts[1].strip(), expected_token
                ):
                    return self.service.default_actor
            return self.service.resolve_request_actor(headers)
        return self.service.default_actor

    def _enrich_object_fields(self, ot_entry: Mapping[str, Any]) -> list[dict[str, Any]]:
        ot_name = str(ot_entry.get("name") or "")
        masked_map = (
            self.service.runtime.spec.get_object_type_def(ot_name).masked_fields
            if ot_name in self.service.runtime.spec.object_types
            else {}
        )
        disp = self.service._merged_display()
        fld_ovs = disp.get("field_overrides") or {}
        fld_lbls = disp.get("fields") or {}
        obj_lbls = disp.get("objects") or {}
        ot_lbl = str(obj_lbls.get(ot_name) or ot_entry.get("display_label") or ot_name)
        enriched: list[dict[str, Any]] = []
        for fld in ot_entry.get("fields") or ():
            fname = str(fld.get("name") or "")
            is_pk = bool(fld.get("is_primary_key", False))
            scoped_lbl = fld_ovs.get(f"{ot_name}.{fname}") or fld_lbls.get(f"{ot_name}.{fname}")
            if scoped_lbl:
                resolved_lbl = str(scoped_lbl)
            elif is_pk and (not fld.get("display_label") or fld.get("display_label") == fname):
                resolved_lbl = f"{ot_lbl}编号"
            else:
                resolved_lbl = str(fld.get("display_label") or fname)
            allowed = masked_map.get(fname)
            enriched.append(
                {
                    "name": fname,
                    "display_label": resolved_lbl,
                    "type": str(fld.get("type") or "Any"),
                    "required": bool(fld.get("required", False)),
                    "is_primary_key": is_pk,
                    "is_status_field": bool(fld.get("is_status_field", False)),
                    "ownership": str(fld.get("ownership") or "ontology_owned"),
                    "masked": allowed is not None,
                    "masked_allowed_roles": list(allowed) if allowed is not None else None,
                }
            )
        return enriched

    def _tool_get_blueprint(self, actor: Actor, args: Mapping[str, Any]) -> dict[str, Any]:
        bp = self.service.get_blueprint(actor)
        ot_filter = str(args.get("object_type") or "").strip()
        include_fields = bool(args.get("include_fields", True))

        if ot_filter:
            match = next((o for o in bp["object_types"] if o["name"] == ot_filter), None)
            if match is None:
                available = [o["name"] for o in bp["object_types"]]
                raise ObjectNotFoundError(
                    f"object_type {ot_filter!r} not found; available={available}"
                )
            enriched_fields = self._enrich_object_fields(match)
            outgoing_links = [l for l in bp["links"] if l["source"] == ot_filter]
            incoming_links = [l for l in bp["links"] if l["target"] == ot_filter]
            related_actions = [
                {
                    "name": a["name"],
                    "display_label": a["display_label"],
                    "description": a["description"],
                    "allowed_roles": a["allowed_roles"],
                    "touched_object_types": a["touched_object_types"],
                    "params_schema": a.get("params_schema") or {},
                }
                for a in bp["actions"]
                if ot_filter in (a.get("touched_object_types") or ())
            ]
            sample_records: list[dict[str, Any]] = []
            with self.service._lock:
                cls = self.service.runtime.spec.object_types.get(ot_filter)
                if cls is not None:
                    objs = self.service.runtime.query_objects(cls, actor)
                    for obj in objs[:8]:
                        sample_records.append(
                            self.service._serialize_instance(self.service.runtime, cls, obj)
                        )
            return {
                "ok": True,
                "spec_name": bp["spec_name"],
                "spec_version": bp["spec_version"],
                "blueprint_fingerprint": bp["blueprint_fingerprint"],
                "object_type": {
                    "name": match["name"],
                    "display_label": match["display_label"],
                    "description": match.get("description", ""),
                    "extends": match.get("extends"),
                    "superclasses": match.get("superclasses", []),
                    "archetype": match.get("archetype"),
                    "archetype_label": match.get("archetype_label", ""),
                    "append_only": bool(match.get("append_only", False)),
                    "primary_key": match["primary_key"],
                    "status_field": match.get("status_field"),
                    "initial_statuses": match.get("initial_statuses", []),
                    "transitions": match.get("transitions", {}),
                    "terminal_statuses": match.get("terminal_statuses", []),
                    "visible_count": match.get("visible_count", 0),
                    "fields": enriched_fields,
                },
                "outgoing_links": outgoing_links,
                "incoming_links": incoming_links,
                "actions": related_actions,
                "invariants": [
                    {"name": i["name"], "code": i["code"], "description": i["description"]}
                    for i in bp["invariants"]
                ],
                "roles": bp["roles"],
                "sample_records": sample_records,
            }

        compact_ots: list[dict[str, Any]] = []
        for o in bp["object_types"]:
            enriched_fields = self._enrich_object_fields(o)
            item: dict[str, Any] = {
                "name": o["name"],
                "display_label": o["display_label"],
                "primary_key": o["primary_key"],
                "extends": o.get("extends"),
                "superclasses": o.get("superclasses", []),
                "archetype": o.get("archetype"),
                "archetype_label": o.get("archetype_label", ""),
                "append_only": bool(o.get("append_only", False)),
                "status_field": o.get("status_field"),
                "initial_statuses": o.get("initial_statuses", []),
                "transitions": o.get("transitions", {}),
                "visible_count": o.get("visible_count", 0),
                "field_count": len(enriched_fields),
            }
            if include_fields:
                item["fields"] = enriched_fields
            compact_ots.append(item)

        compact_actions: list[dict[str, Any]] = []
        for a in bp["actions"]:
            pschema = a.get("params_schema") or {}
            compact_actions.append(
                {
                    "name": a["name"],
                    "display_label": a["display_label"],
                    "allowed_roles": a["allowed_roles"],
                    "touched_object_types": a["touched_object_types"],
                    "required_params": list(pschema.get("required") or ()),
                }
            )

        summary = {
            **dict(bp["summary"]),
            "role_count": len(bp["roles"]),
        }
        return {
            "ok": True,
            "spec_name": bp["spec_name"],
            "spec_version": bp["spec_version"],
            "blueprint_fingerprint": bp["blueprint_fingerprint"],
            "summary": summary,
            "available_archetype_packs": sorted((getattr(self.service, "archetype_packs", None) or {}).keys()),
            "archetypes": self._describe_spec_archetypes(self.service.runtime.spec),
            "value_types": bp.get("value_types", []),
            "roles": bp["roles"],
            "object_types": compact_ots,
            "links": [
                {
                    "source": l["source"],
                    "field": l["field"],
                    "display_label": l["display_label"],
                    "target": l["target"],
                    "cardinality": l["cardinality"],
                    "required": bool(l.get("required", False)),
                    "composition": bool(l.get("composition", False)),
                }
                for l in bp["links"]
            ],
            "actions": compact_actions,
            "invariants": [
                {"name": i["name"], "code": i["code"], "description": i["description"]}
                for i in bp["invariants"]
            ],
        }

    def _resolve_friendly_title(self, ot_name: str, oid: str, obj: Any = None) -> str:
        """Resolve a human-readable display title for ``ot_name``/``oid`` with ``name`` fallback."""
        t = str(self.service._resolve_object_title(ot_name, oid) or "").strip()
        if t and t != oid:
            return t
        loaded = obj if obj is not None else self.service.runtime.load_object(ot_name, oid)
        if loaded is None:
            return ""
        props = getattr(loaded, "data", None)
        if not isinstance(props, Mapping):
            props = getattr(loaded, "properties", None)
        mapping: Mapping[str, Any] = props if isinstance(props, Mapping) else {}
        if not mapping and hasattr(loaded, "model_dump"):
            mapping = loaded.model_dump(mode="python")
        for fk_n in ("name", "display_name", "full_name"):
            cand = mapping.get(fk_n) if mapping else getattr(loaded, fk_n, None)
            if isinstance(cand, str) and cand.strip() and cand.strip() != oid:
                return cand.strip()
        for fk_n, cand in mapping.items():
            if (
                fk_n.endswith("_name")
                and isinstance(cand, str)
                and cand.strip()
                and cand.strip() != oid
            ):
                return cand.strip()
        for fk_n in ("title", "memo", "subject"):
            cand = mapping.get(fk_n) if mapping else getattr(loaded, fk_n, None)
            if isinstance(cand, str) and cand.strip() and cand.strip() != oid:
                return cand.strip()
        for fk_n, cand in mapping.items():
            if (
                fk_n.endswith("_title")
                and isinstance(cand, str)
                and cand.strip()
                and cand.strip() != oid
            ):
                return cand.strip()
        return ""

    def _tool_static_check(self, actor: Actor, args: Mapping[str, Any]) -> dict[str, Any]:
        from open_ontology.counter_protocol import (
            _resolve_param_link_target,
            resolve_external_requestable_actions,
        )
        from open_ontology.role_agent import validate_window_intake_action

        report = self.service.run_static_check(
            actor,
            force_refresh=bool(args.get("force_refresh", False)),
        )
        warnings = list(report.get("advisory_warnings") or [])
        spec = self.service.runtime.spec
        disp = self.service._merged_display()
        disp_roles = disp.get("roles") or {}
        disp_actions = disp.get("actions") or {}
        win_roles = [r for r, rd in spec.roles.items() if rd.kind == "internal" and rd.accepts_external]
        if win_roles:
            for rname, rdef in spec.roles.items():
                if rdef.kind != "external":
                    continue
                rlabel = str(disp_roles.get(rname) or rdef.description or rname)
                req_acts = resolve_external_requestable_actions(spec, rname)
                if not req_acts:
                    warnings.append(
                        {
                            "code": "EXTERNAL_ROLE_NO_REQUESTABLE_ACTIONS",
                            "severity": "warning",
                            "role": rname,
                            "message": (
                                f"外部角色「{rlabel}」当前没有任何开放申办的外部业务动作（allow_external_origin=true），"
                                "在接待柜台中将无法提交业务申请！请确认客户入口动作（如登记/预约/下单/报修）保持 allow_external_origin=true。"
                            ),
                        }
                    )
                    continue
                reachable_wins = [
                    w
                    for w in win_roles
                    if (not rdef.allowed_target_roles or w in rdef.allowed_target_roles)
                ]
                for w in reachable_wins:
                    wdef = spec.roles[w]
                    wlabel = str(disp_roles.get(w) or wdef.description or w)
                    win_actor = Actor(
                        actor_id=f"static-win-{w}",
                        role=w,
                        clearance_tags={"*"},
                        actor_kind="service",
                    )
                    for act in req_acts:
                        try:
                            validate_window_intake_action(self.service.runtime, win_actor, rname, act.name)
                        except OpenOntologyError:
                            act_lbl = str(disp_actions.get(act.name) or act.name)
                            warnings.append(
                                {
                                    "code": "EXTERNAL_ACTION_WINDOW_UNREACHABLE",
                                    "severity": "warning",
                                    "role": w,
                                    "external_role": rname,
                                    "action": act.name,
                                    "message": (
                                        f"对外可申办动作「{act_lbl}」（{act.name}）允许外部角色「{rlabel}」发起，"
                                        f"但接待窗口岗「{wlabel}」（{w}）未在 allowed_roles 中获授权且无法转派，"
                                        "会导致外部用户在接待柜台提交时被安全核验拒办！请立即将"
                                        f"「{w}」加入动作「{act.name}」的 allowed_roles。"
                                    ),
                                }
                            )
        # External intake structural traps: undisclosed link targets & internal-account gates
        disp_fields_all = disp.get("fields") or {}
        disp_objs_all = disp.get("objects") or {}
        internal_acct_re = re.compile(
            r"(?:申请人账号|内部账号|员工账号|员工工号|内部工号|"
            r"applicant_account|requester_account|staff_account|employee_account|internal_account)",
            re.I,
        )
        ext_party_dir_re = re.compile(
            r"(?:客户|顾客|往来单位|往来方|合作方|供应商|分销商|经销商|会员|患者|病患|租户|业主|买方|卖方|"
            r"party|tenant|buyer|vendor|client|counterparty|dealer|distributor)",
            re.I,
        )
        warned_undisclosed_links: set[tuple[str, str, str, str]] = set()
        warned_internal_acct_traps: set[tuple[str, str]] = set()
        for rname, rdef in spec.roles.items():
            if rdef.kind != "external":
                continue
            rlabel = str(disp_roles.get(rname) or rdef.description or rname)
            req_acts = resolve_external_requestable_actions(spec, rname)
            if not req_acts:
                continue
            view_name = str(rdef.disclosure_view or "").strip()
            disclosed_ots = (
                set(spec.get_view(view_name).object_types or ())
                if (view_name and view_name in spec.views)
                else set()
            )
            for act in req_acts:
                act_lbl = str(disp_actions.get(act.name) or act.name)
                touched_ots = tuple(getattr(act, "touched_object_types", ()) or ())
                primary_ot = touched_ots[0] if touched_ots else ""
                pk_skip = (
                    spec.get_object_type_def(primary_ot).primary_key
                    if primary_ot and primary_ot in spec.object_types
                    else ""
                )
                criteria_blobs: list[str] = [str(getattr(act, "description", "") or "")]
                for crit in getattr(act, "submission_criteria", ()) or ():
                    if isinstance(crit, Mapping):
                        criteria_blobs.extend(
                            str(crit.get(k) or "")
                            for k in ("message", "summary_zh", "description", "label", "field")
                        )
                act_text_blob = "\n".join(criteria_blobs)
                trap_hit = (
                    "内部申请请填写" in act_text_blob
                    or bool(internal_acct_re.search(act_text_blob))
                )
                for pname, pfield in (getattr(act.params, "model_fields", {}) or {}).items():
                    fld_lbl = str(
                        disp_fields_all.get(f"{primary_ot}.{pname}")
                        or disp_fields_all.get(pname)
                        or getattr(pfield, "description", "")
                        or pname
                    )
                    if internal_acct_re.search(f"{pname} {fld_lbl}"):
                        trap_hit = True
                    if pk_skip and pname == pk_skip:
                        continue
                    target_ot = _resolve_param_link_target(spec, act, pname)
                    if target_ot and target_ot in spec.object_types and target_ot not in disclosed_ots:
                        key_u = (rname, act.name, pname, target_ot)
                        if key_u not in warned_undisclosed_links:
                            warned_undisclosed_links.add(key_u)
                            tgt_lbl = str(disp_objs_all.get(target_ot) or target_ot)
                            is_party_dir = bool(ext_party_dir_re.search(f"{target_ot} {tgt_lbl}"))
                            view_hint = (
                                f"在「{view_name}」的 object_types 中补充「{target_ot}」（add_view(..., replace=True)）"
                                if view_name
                                else f"新建公开视图 add_view(include_reachable_objects=false, object_types=[..., '{target_ot}']) 并用 add_role('{rname}', disclosure_view=..., replace=True) 绑定"
                            )
                            warnings.append(
                                {
                                    "code": "EXTERNAL_ACTION_LINK_TARGET_UNDISCLOSED",
                                    "severity": "warning",
                                    "external_role": rname,
                                    "action": act.name,
                                    "field": pname,
                                    "target_object_type": target_ot,
                                    "message": (
                                        f"外部角色「{rlabel}」的可申办动作「{act_lbl}」（{act.name}）包含关联字段「{fld_lbl}」（{pname} -> {tgt_lbl}/{target_ot}），"
                                        + (
                                            f"该对象属于多外部主体往来目录，严禁将其放入「{view_name or 'disclosure_view'}」（否则不同外部访客会互相看到彼此名称与信息）！"
                                            f"请将「{pname}」移出外部建单动作的 write_fields，改为让外部访客填写标量自报字段（如单位名称/联系人/电话或编码），由内部岗位受理后再匹配关联「{tgt_lbl}」。"
                                            if is_party_dir
                                            else (
                                                f"但「{target_ot}」尚未加入外部角色的 disclosure_view 公开目录，会导致接待柜台表单无法选择或隐藏该字段！"
                                                f"请{view_hint}；或若该字段确属内部后置指派，请将「{pname}」移出外部建单动作的 write_fields。"
                                            )
                                        )
                                    ),
                                }
                            )
                if trap_hit and (rname, act.name) not in warned_internal_acct_traps:
                    warned_internal_acct_traps.add((rname, act.name))
                    warnings.append(
                        {
                            "code": "EXTERNAL_INTAKE_INTERNAL_ACCOUNT_TRAP",
                            "severity": "warning",
                            "external_role": rname,
                            "action": act.name,
                            "message": (
                                f"对外开放动作「{act_lbl}」（{act.name}）要求外部角色「{rlabel}」填写或校验内部「申请人账号/工号」，"
                                "而外部用户没有内部员工账号且接待柜台预演以窗口代理身份运行，这会直接阻断外部用户在接待柜台提交！"
                                "请从对外入口动作中移除内部账号字段与「内部申请请填写…」前置阻断（内部提单可由后台自动采集操作者身份并排除预演代理，或单独提供内部提交入口）。"
                            ),
                        }
                    )
        ext_pii_re = re.compile(
            r"(?:phone|mobile|tel|email|address|contract|wechat|passport|bank|"
            r"电话|手机|联系人|联系方式|邮箱|地址|合同|协议|身份证|银行卡)",
            re.I,
        )
        ext_supply_cost_re = re.compile(
            r"(?:safety_stock|reorder_point|min_stock|max_stock|unit_cost|cost_price|"
            r"purchase_price|base_cost|margin|profit|internal_note|internal_remark|"
            r"安全库存|最低库存|警戒库存|警戒水位|采购价|成本价|底价|毛利|利润|内部备注)",
            re.I,
        )
        warned_ext_pii: set[tuple[str, str, str]] = set()
        warned_ext_supply: set[tuple[str, str, str]] = set()
        warned_ext_party_dir: set[tuple[str, str, str]] = set()
        warned_ext_tx_table: set[tuple[str, str, str]] = set()
        ext_created_ots: set[str] = {
            str(op.object_type)
            for op in self.service.builder_workspace.list_ops()
            if isinstance(op, AddCreateActionOp) and getattr(op, "allow_external_origin", False)
        }
        for ext_r_n, ext_r_d in spec.roles.items():
            if ext_r_d.kind == "external":
                for req_a in resolve_external_requestable_actions(spec, ext_r_n):
                    if getattr(req_a, "action_kind", "") == "create" or str(req_a.name).startswith("create_"):
                        for tot in (getattr(req_a, "touched_object_types", ()) or ()):
                            if tot and tot != "WorkItem":
                                ext_created_ots.add(str(tot))
        party_dir_ots: set[str] = {
            str(ot_n)
            for ot_n in spec.object_types
            if ot_n != "WorkItem"
            and ext_party_dir_re.search(f"{ot_n} {disp_objs_all.get(ot_n) or ot_n}")
        }
        multi_tenant_tx_ots: set[str] = set()
        for ot_n, ot_cls_mt in spec.object_types.items():
            if ot_n == "WorkItem" or ot_n in party_dir_ots:
                continue
            if ot_n in ext_created_ots:
                multi_tenant_tx_ots.add(ot_n)
                continue
            for _fn_mt, finfo_mt in (ot_cls_mt.model_fields or {}).items():
                actor_meta = extract_actor_ref_meta(finfo_mt)
                if actor_meta and actor_meta[0]:
                    multi_tenant_tx_ots.add(ot_n)
                    break
                prop_meta = extract_object_property_meta(finfo_mt)
                if prop_meta is not None and str(prop_meta[0]) in (party_dir_ots | ext_created_ots):
                    multi_tenant_tx_ots.add(ot_n)
                    break
        for rname, rdef in spec.roles.items():
            if rdef.kind != "external":
                continue
            view_name = str(rdef.disclosure_view or "").strip()
            if not view_name or view_name not in spec.views:
                continue
            rlabel = str(disp_roles.get(rname) or rdef.description or rname)
            for ot_n in (spec.get_view(view_name).object_types or ()):
                if ot_n == "WorkItem" or ot_n not in spec.object_types:
                    continue
                ot_lbl = str(disp_objs_all.get(ot_n) or ot_n)
                if ext_party_dir_re.search(f"{ot_n} {ot_lbl}") and (rname, view_name, ot_n) not in warned_ext_party_dir:
                    warned_ext_party_dir.add((rname, view_name, ot_n))
                    warnings.append(
                        {
                            "code": "EXTERNAL_VIEW_EXPOSES_PEER_PARTY_DIRECTORY",
                            "severity": "error",
                            "external_role": rname,
                            "view": view_name,
                            "object_type": ot_n,
                            "message": (
                                f"外部角色「{rlabel}」的公开视图「{view_name}」暴露了多主体往来目录对象「{ot_lbl}」（{ot_n}）。"
                                "即使已对电话/地址脱敏，把该类目录放进所有外部访客共享的 disclosure_view 仍会让客户乙直接看到客户甲的名称、等级、合作备注等商业信息，构成跨外部主体横向泄露！"
                                f"请立即调用 add_view(..., replace=True) 将「{ot_n}」移出「{view_name}」（公开视图仅保留公共产品/物料/服务目录），并在外部申办动作中改用标量文本参数录入申请方信息。"
                            ),
                        }
                    )
                elif ot_n in multi_tenant_tx_ots and (rname, view_name, ot_n) not in warned_ext_tx_table:
                    warned_ext_tx_table.add((rname, view_name, ot_n))
                    warnings.append(
                        {
                            "code": "EXTERNAL_VIEW_EXPOSES_MULTI_TENANT_RECORDS",
                            "severity": "error",
                            "external_role": rname,
                            "view": view_name,
                            "object_type": ot_n,
                            "message": (
                                f"外部角色「{rlabel}」的公开视图「{view_name}」包含业务单据/履约流转对象「{ot_lbl}」（{ot_n}）。"
                                "由于 disclosure_view 对该外部角色所有访客共享且尚未绑定单客户实名行级隔离，把包含往来方单号、需求量、交期或内部经办人的流转单据放进公开目录，"
                                "会导致任意外部访客直接看穿其他客户全部订单与内部领料/质检进度！"
                                f"请立即调用 add_view(..., replace=True) 将「{ot_n}」移出「{view_name}」，仅保留公共产品/物料/服务目录，并向用户如实说明"
                                "「跨客户自助查本人进度需要外部实名身份与单客户行级隔离支持，当前可通过接待柜台对话向受控窗口咨询」。"
                            ),
                        }
                    )
                ot_def = spec.get_object_type_def(ot_n)
                masked_map = ot_def.masked_fields
                pk_name = ot_def.primary_key
                exposed_fields: list[str] = []
                exposed_internal_fields: list[str] = []
                for fname, finfo in (ot_def.model_cls.model_fields or {}).items():
                    if fname in (pk_name, "status", "version"):
                        continue
                    if fname in masked_map:
                        allowed_for_field = {str(r) for r in (masked_map.get(fname) or ())}
                        if rname not in allowed_for_field:
                            continue
                    fld_lbl = str(
                        disp_fields_all.get(f"{ot_n}.{fname}")
                        or disp_fields_all.get(fname)
                        or getattr(finfo, "description", "")
                        or fname
                    )
                    if ext_pii_re.search(f"{fname} {fld_lbl}"):
                        exposed_fields.append(f"{fld_lbl}({fname})")
                    elif ext_supply_cost_re.search(f"{fname} {fld_lbl}"):
                        exposed_internal_fields.append(f"{fld_lbl}({fname})")
                if exposed_fields and (rname, view_name, ot_n) not in warned_ext_pii:
                    warned_ext_pii.add((rname, view_name, ot_n))
                    ot_lbl = str(disp_objs_all.get(ot_n) or ot_n)
                    warnings.append(
                        {
                            "code": "EXTERNAL_VIEW_EXPOSES_UNMASKED_CONTACT_OR_CONTRACT",
                            "severity": "warning",
                            "external_role": rname,
                            "view": view_name,
                            "object_type": ot_n,
                            "fields": exposed_fields,
                            "message": (
                                f"外部角色「{rlabel}」的公开视图「{view_name}」包含对象「{ot_lbl}」（{ot_n}），"
                                f"且未脱敏暴露联系/合同类字段：{', '.join(exposed_fields)}。"
                                "由于 disclosure_view 对该外部角色所有访客共享，将多方联系人、电话或合同字段放入公开目录会导致不同外部访客互相看到彼此信息！"
                                f"建议将非公开目录对象从「{view_name}」移除（改在外部建单动作的填写参数中录入），"
                                "或使用 set_field_masking 仅对内部岗位开放这些字段。"
                            ),
                        }
                    )
                if exposed_internal_fields and (rname, view_name, ot_n) not in warned_ext_supply:
                    warned_ext_supply.add((rname, view_name, ot_n))
                    ot_lbl = str(disp_objs_all.get(ot_n) or ot_n)
                    warnings.append(
                        {
                            "code": "EXTERNAL_VIEW_EXPOSES_INTERNAL_SUPPLY_OR_COST",
                            "severity": "warning",
                            "external_role": rname,
                            "view": view_name,
                            "object_type": ot_n,
                            "fields": exposed_internal_fields,
                            "message": (
                                f"外部角色「{rlabel}」的公开视图「{view_name}」包含对象「{ot_lbl}」（{ot_n}），"
                                f"且对外暴露了内部供应水位/成本/内部备注字段：{', '.join(exposed_internal_fields)}。"
                                "外部公开目录不应泄露企业内部安全库存、备货水位、采购成本或内部备注！"
                                f"请立即调用 set_field_masking(object_type='{ot_n}', field_name=..., allowed_roles=[<内部岗位>]) "
                                "将这些内部字段仅对内部岗位可见。"
                            ),
                        }
                    )
        row_iso_re = re.compile(
            r"(?:自己名下|名下预约|名下工单|名下单据|自己负责|本人名下|各自名下|所属分店|本分店|本门店|本部门|所属部门|只看自己|仅自己|主诊.*可见|按主诊)"
        )
        domain_sec_fields: list[tuple[str, str]] = []
        for ot_n in spec.object_types:
            if ot_n == "WorkItem":
                continue
            for sf in spec.get_object_type_def(ot_n).security_tag_fields:
                domain_sec_fields.append((ot_n, sf))
        for rname, rdef in spec.roles.items():
            if rdef.kind != "internal" or rname in self.service.admin_roles:
                continue
            if not row_iso_re.search(str(rdef.description or "")):
                continue
            role_actors = [
                prof.to_actor(self.service.org_directory)
                for aid in self.service._demo_order
                if (prof := self.service._demo_profiles.get(aid)) is not None
                and prof.role == rname
            ]
            all_wildcard = bool(role_actors) and all("*" in a.clearance_tags for a in role_actors)
            if not domain_sec_fields or all_wildcard:
                rlabel = str(disp_roles.get(rname) or rname)
                warnings.append(
                    {
                        "code": "ROW_ISOLATION_NOT_ENFORCED",
                        "severity": "warning",
                        "role": rname,
                                "message": (
                                    f"岗位「{rlabel}」的定位说明要求按行隔离查看（如仅见自己名下/本分店记录），"
                                    "但当前模型尚未在对应对象关联外键上启用行级隔离（security_tag_fields / add_link 的 is_security_tag=true），"
                                    "或该岗位示范账号仍持有通配权限 ['*']，会导致跨人/跨组织越权查看敏感字段！"
                                    "请立即在归属关联上设 is_security_tag=true，并将该岗位示范账号的 clearance_tags 改为精确标签（如 ['<字段名>:<归属编号>']）。"
                                ),
                            }
                        )
        sys_actor_sc = Actor(
            actor_id="__static_check__",
            role="system",
            clearance_tags={"*"},
        )
        bp_sc = self.service.get_blueprint(actor)
        bp_ot_meta = {str(o.get("name") or ""): o for o in (bp_sc.get("object_types") or ())}
        seeded_by_ot: dict[str, list[tuple[str, str, str]]] = {}
        terminal_by_ot: dict[str, set[str]] = {}
        for ot_n, ot_cls in spec.object_types.items():
            if ot_n == "WorkItem":
                continue
            ot_m = bp_ot_meta.get(ot_n) or {}
            st_f = str(ot_m.get("status_field") or "status").strip() or "status"
            terminal_by_ot[ot_n] = {str(st) for st in (ot_m.get("terminal_statuses") or ())}
            recs_out: list[tuple[str, str, str]] = []
            try:
                objs = self.service.runtime.query_objects(ot_cls, sys_actor_sc)
            except Exception:
                objs = []
            for obj in objs:
                pk_val = str(obj.primary_key_value() or "").strip()
                if not pk_val:
                    continue
                title_val = self._resolve_friendly_title(ot_n, pk_val, obj=obj) or pk_val
                st_val = str(getattr(obj, st_f, "") or "").strip()
                recs_out.append((pk_val, title_val, st_val))
            seeded_by_ot[ot_n] = recs_out

        actors_by_role: dict[str, list[Actor]] = {}
        for aid in self.service._demo_order:
            prof = self.service._demo_profiles.get(aid)
            if prof is None or prof.role in self.service.admin_roles:
                continue
            rdef_a = spec.roles.get(prof.role)
            if rdef_a is None or rdef_a.kind != "internal":
                continue
            act_obj = prof.to_actor(self.service.org_directory)
            actors_by_role.setdefault(prof.role, []).append(act_obj)

        warned_rls_roles = {
            str(w.get("role") or "")
            for w in warnings
            if w.get("code") == "ROW_ISOLATION_NOT_ENFORCED"
        }
        warned_staff_pairs: set[tuple[str, str]] = set()
        unavailable_status_re = re.compile(
            r"(?:^停.|^休.|离职|请假|冻结|注销|下线|禁用|关闭|失效|暂停|unavailable|inactive|suspended|disabled|closed|paused)",
            re.I,
        )
        disp_objs = (spec.display or {}).get("objects") or {}
        for ot_n, ot_cls in spec.object_types.items():
            if ot_n == "WorkItem":
                continue
            ot_def = spec.get_object_type_def(ot_n)
            masked_map = ot_def.masked_fields
            authorized_roles_for_ot: set[str] = {
                str(r)
                for mroles in masked_map.values()
                for r in (mroles or ())
                if str(r) not in self.service.admin_roles
            }
            sec_tag_set = {str(sf) for sf in ot_def.security_tag_fields}
            for f_name, f_info in ot_cls.model_fields.items():
                meta = extract_object_property_meta(f_info)
                if meta is None or not meta[0]:
                    continue
                ref_ot = str(meta[0])
                ref_recs = seeded_by_ot.get(ref_ot) or []
                if not ref_recs:
                    continue
                ref_titles = {t for _pk, t, _st in ref_recs if t}
                for rname, role_actors in actors_by_role.items():
                    actor_names = {str(a.display_name or "").strip() for a in role_actors if a.display_name}
                    if not (ref_titles & actor_names):
                        continue
                    if rname in authorized_roles_for_ot and rname not in warned_rls_roles:
                        all_wildcard_r = bool(role_actors) and all("*" in a.clearance_tags for a in role_actors)
                        if f_name not in sec_tag_set or all_wildcard_r:
                            warned_rls_roles.add(rname)
                            rlabel = str(disp_roles.get(rname) or rname)
                            ot_lbl = str(disp_objs.get(ot_n) or ot_n)
                            ref_lbl = str(disp_objs.get(ref_ot) or ref_ot)
                            warnings.append(
                                {
                                    "code": "ROW_ISOLATION_NOT_ENFORCED",
                                    "severity": "warning",
                                    "role": rname,
                                    "message": (
                                        f"对象「{ot_lbl}」（{ot_n}）包含敏感脱敏字段且经外键「{f_name}」归属于「{ref_lbl}」（{ref_ot}），"
                                        f"而岗位「{rlabel}」有权查看这些敏感字段，当前却尚未在「{ot_n}.{f_name}」启用行级隔离（is_security_tag=true）"
                                        "或该岗位账号仍持有通配权限 ['*']，会导致该岗位人员跨人查看非本人负责记录的敏感字段！"
                                        f"请立即将「{ot_n}.{f_name}」设为 is_security_tag=true，并将「{rlabel}」全部在岗账号的 clearance_tags 改为 ['{f_name}:<编号>']。"
                                    ),
                                }
                            )
                    if (ref_ot, rname) not in warned_staff_pairs:
                        warned_staff_pairs.add((ref_ot, rname))
                        term_set = terminal_by_ot.get(ref_ot) or set()
                        tag_suffixes = {
                            str(tag).split(":", 1)[1].strip()
                            for a in role_actors
                            for tag in a.clearance_tags
                            if ":" in str(tag)
                        }
                        missing_active: list[str] = []
                        for pk_v, title_v, st_v in ref_recs:
                            if st_v and (st_v in term_set or unavailable_status_re.search(st_v)):
                                continue
                            if (title_v and title_v in actor_names) or pk_v in tag_suffixes:
                                continue
                            missing_active.append(f"{title_v}({pk_v})" if title_v and title_v != pk_v else pk_v)
                        if missing_active:
                            rlabel = str(disp_roles.get(rname) or rname)
                            ref_lbl = str(disp_objs.get(ref_ot) or ref_ot)
                            warnings.append(
                                {
                                    "code": "STAFF_ACTOR_COVERAGE_INCOMPLETE",
                                    "severity": "warning",
                                    "role": rname,
                                    "object_type": ref_ot,
                                    "missing": missing_active,
                                    "message": (
                                        f"「{ref_lbl}」（{ref_ot}）中有以下在岗/可用人员尚未配置「{rlabel}」登录账号："
                                        f"{'、'.join(missing_active)}。若业务分派给这些人员，台账将无人能以对应身份登录接办！"
                                        f"请立即调用 builder_manage_actors 为上述人员补齐账号；若已开启行级隔离，请同步为其设置精确 clearance_tags（['{f_name}:<编号>']）。"
                                    ),
                                }
                            )
        # Gate A: Same field masked on one ObjectType must be masked consistently across sibling ObjectTypes
        masked_sources: dict[str, list[tuple[str, set[str]]]] = {}
        for ot_n in spec.object_types:
            if ot_n == "WorkItem":
                continue
            ot_def_m = spec.get_object_type_def(ot_n)
            for mk_f, mk_roles in (ot_def_m.masked_fields or {}).items():
                allowed_non_adm = {
                    str(r)
                    for r in (mk_roles or ())
                    if str(r) not in self.service.admin_roles
                }
                masked_sources.setdefault(str(mk_f), []).append((ot_n, allowed_non_adm))
        warned_mask_drift: set[tuple[str, str]] = set()
        for mk_f, src_list in masked_sources.items():
            for ot_b, ot_b_cls in spec.object_types.items():
                if ot_b == "WorkItem" or mk_f not in getattr(ot_b_cls, "model_fields", {}):
                    continue
                ot_b_def = spec.get_object_type_def(ot_b)
                ot_b_lbl = str(disp_objs_all.get(ot_b) or ot_b)
                fld_lbl = str(
                    disp_fields_all.get(f"{ot_b}.{mk_f}")
                    or disp_fields_all.get(mk_f)
                    or mk_f
                )
                if mk_f not in ot_b_def.masked_fields:
                    src_ot, src_roles = src_list[0]
                    src_lbl = str(disp_objs_all.get(src_ot) or src_ot)
                    if (ot_b, mk_f) not in warned_mask_drift:
                        warned_mask_drift.add((ot_b, mk_f))
                        warnings.append(
                            {
                                "code": "INCONSISTENT_FIELD_MASKING_ACROSS_OBJECTS",
                                "severity": "error",
                                "object_type": ot_b,
                                "field_name": mk_f,
                                "reference_object_type": src_ot,
                                "message": (
                                    f"敏感字段「{fld_lbl}」（{mk_f}）已在「{src_lbl}」（{src_ot}）配置脱敏白名单（允许角色：{sorted(src_roles)}），"
                                    f"但在「{ot_b_lbl}」（{ot_b}）上完全未配置脱敏，会导致无权限岗位经「{ot_b_lbl}」台账或待办收件箱直接看到明文敏感值！"
                                    f"请立即调用 set_field_masking(object_type='{ot_b}', field_name='{mk_f}', allowed_roles={sorted(src_roles)!r}) 对齐跨对象脱敏范围。"
                                ),
                            }
                        )
                else:
                    roles_b = {
                        str(r)
                        for r in (ot_b_def.masked_fields.get(mk_f) or ())
                        if str(r) not in self.service.admin_roles
                    }
                    for src_ot, src_roles in src_list:
                        if src_ot == ot_b:
                            continue
                        extra_roles = sorted(roles_b - src_roles)
                        if extra_roles and (ot_b, mk_f) not in warned_mask_drift:
                            warned_mask_drift.add((ot_b, mk_f))
                            src_lbl = str(disp_objs_all.get(src_ot) or src_ot)
                            warnings.append(
                                {
                                    "code": "INCONSISTENT_FIELD_MASKING_ACROSS_OBJECTS",
                                    "severity": "error",
                                    "object_type": ot_b,
                                    "field_name": mk_f,
                                    "reference_object_type": src_ot,
                                    "extra_roles": extra_roles,
                                    "message": (
                                        f"敏感字段「{fld_lbl}」（{mk_f}）在「{ot_b_lbl}」（{ot_b}）的白名单包含了「{src_lbl}」（{src_ot}）未授权的岗位 {extra_roles}，"
                                        f"会导致这些岗位通过「{ot_b_lbl}」或收件箱旁路看到在「{src_lbl}」受限的敏感信息！"
                                        f"请调用 set_field_masking 对齐两类对象的 allowed_roles。"
                                    ),
                                }
                            )

        # Gate B: Orphan unreferenced ScopedViews not bound to any external role's disclosure_view
        referenced_views = {
            str(rdef.disclosure_view or "").strip()
            for rdef in spec.roles.values()
            if str(getattr(rdef, "disclosure_view", "") or "").strip()
        }
        for vname in sorted(spec.views):
            if vname not in referenced_views:
                warnings.append(
                    {
                        "code": "ORPHAN_UNREFERENCED_VIEW",
                        "severity": "error",
                        "view": vname,
                        "message": (
                            f"视图「{vname}」未被任何外部角色的 disclosure_view 引用，属于冗余/僵尸视图。"
                            "add_view 仅用于绑定外部角色公开目录，内部岗位查询请直接使用台账与检索而不要新建内部视图！"
                            f"请立即调用 remove_view(name='{vname}') 清理，或用 add_role(..., disclosure_view='{vname}', replace=True) 绑定至对应外部角色。"
                        ),
                    }
                )

        # Gate C: External create intake carrying scalar credential or date fields with zero preconditions
        def _has_temporal_type(ann: Any) -> bool:
            if ann in (date, datetime):
                return True
            orig = get_origin(ann)
            if orig in (Union, UnionType):
                return any(_has_temporal_type(a) for a in get_args(ann) if a is not type(None))
            return False

        ext_cred_param_re = re.compile(
            r"(?:credential|code$|_no$|_code$|凭据|编码|编号)",
            re.IGNORECASE,
        )
        for act_name, act_def in spec.actions.items():
            if not getattr(act_def, "allow_external_origin", False):
                continue
            if getattr(act_def, "submission_criteria", ()) or ():
                continue
            touched = tuple(getattr(act_def, "touched_object_types", ()) or ())
            if not touched:
                continue
            primary_ot = str(touched[0]).strip()
            if not primary_ot or primary_ot == "WorkItem" or primary_ot not in spec.object_types:
                continue
            ot_cls_ext = spec.object_types[primary_ot]
            pk_ext = spec.get_object_type_def(primary_ot).primary_key
            pfields_ext = getattr(act_def.params, "model_fields", {}) or {}
            pk_info_ext = pfields_ext.get(pk_ext) if pk_ext else None
            is_ext_create = bool(
                not pk_ext
                or pk_info_ext is None
                or extract_auto_id_meta(pk_info_ext)
                or not pk_info_ext.is_required()
            )
            if not is_ext_create:
                continue
            cred_fields: list[str] = []
            date_fields: list[str] = []
            for fname, finfo in pfields_ext.items():
                if fname in (pk_ext, "status", "version"):
                    continue
                if extract_auto_id_meta(finfo) or extract_actor_ref_meta(finfo)[0]:
                    continue
                if extract_object_property_meta(finfo) is not None:
                    continue
                if _has_temporal_type(getattr(finfo, "annotation", None)):
                    date_fields.append(fname)
                else:
                    flbl = str(
                        disp_fields_all.get(f"{primary_ot}.{fname}")
                        or disp_fields_all.get(fname)
                        or getattr(finfo, "description", "")
                        or fname
                    )
                    if ext_cred_param_re.search(f"{fname} {flbl}"):
                        cred_fields.append(fname)
            if cred_fields or date_fields:
                act_lbl = str(disp_actions.get(act_name) or act_name)
                warnings.append(
                    {
                        "code": "EXTERNAL_INTAKE_UNVALIDATED_CREDENTIAL_OR_DATE",
                        "severity": "warning",
                        "action": act_name,
                        "object_type": primary_ot,
                        "fields": cred_fields + date_fields,
                        "message": (
                            f"对外新建动作「{act_lbl}」（{act_name}）包含标量凭据/编码或日期字段 {cred_fields + date_fields}，"
                            "但当前尚未配置前置业务校验！请立即通过 custom_logic 为该动作补充主体凭据存在性/可用状态核验"
                            "以及日期不得早于当天（>= 今天）与起止自洽校验，并附带负向冒烟校验。"
                        ),
                    }
                )

        verdict = str(report.get("verdict") or "HEALTHY")
        if any(str(w.get("severity") or "").lower() == "error" for w in warnings):
            verdict = "FAIL"
        elif verdict == "HEALTHY" and any(
            str(w.get("code") or "") in (
                "EXTERNAL_VIEW_EXPOSES_UNMASKED_CONTACT_OR_CONTRACT",
                "EXTERNAL_VIEW_EXPOSES_INTERNAL_SUPPLY_OR_COST",
            )
            for w in warnings
        ):
            verdict = "WARN"
        return {
            "ok": True,
            "verdict": verdict,
            "cached": bool(report.get("cached", False)),
            "blueprint_fingerprint": report.get("blueprint_fingerprint", ""),
            "summary": report.get("summary") or {},
            "checks": report.get("checks") or [],
            "advisory_warnings": warnings,
            "fsm_details": report.get("fsm_details") or [],
        }

    def _tool_get_app_preview_info(
        self,
        actor: Actor,
        *,
        base_url: str | None = None,
    ) -> dict[str, Any]:
        del actor
        with self.service._lock:
            display = self.service._merged_display()
            role_labels = display.get("roles") or {}
            resolved_base = (
                (base_url or "").rstrip("/")
                or self.preview_base_url
                or "http://127.0.0.1:8765"
            )
            demo_actors: list[dict[str, Any]] = []
            for aid in self.service._demo_order:
                prof = self.service._demo_profiles[aid]
                resolved = prof.to_actor(self.service.org_directory)
                demo_actors.append(
                    {
                        "actor_id": resolved.actor_id,
                        "role": resolved.role,
                        "role_label": str(role_labels.get(resolved.role) or resolved.role),
                        "display_name": prof.display_name or resolved.display_name or resolved.actor_id,
                        "title": prof.title or prof.display_name or str(role_labels.get(resolved.role) or resolved.role),
                    }
                )
            surfaces = list(self.service.enabled_surfaces)
            app_enabled = "app" in surfaces
            builder_enabled = "builder" in surfaces
            return {
                "ok": True,
                "app_enabled": app_enabled,
                "base_url": resolved_base,
                "app_inbox_url": f"{resolved_base}/app/inbox" if app_enabled else None,
                "blueprint_view_url": (
                    f"{resolved_base}/api/builder/blueprint-view" if builder_enabled else None
                ),
                "enabled_surfaces": surfaces,
                "demo_actor_switch": bool(self.service.demo_actor_switch),
                "demo_actors": demo_actors,
            }

    def _tool_get_overlay_state(self) -> dict[str, Any]:
        state = self.service.builder_workspace.get_state()
        return {
            "ok": True,
            "allow_live_edit": bool(self.service.allow_live_builder_edit),
            **state,
        }

    def _serialize_demo_actors_unlocked(self) -> list[dict[str, Any]]:
        display = self.service._merged_display()
        role_labels = display.get("roles") or {}
        items: list[dict[str, Any]] = []
        for aid in self.service._demo_order:
            prof = self.service._demo_profiles.get(aid)
            if prof is None:
                continue
            resolved = prof.to_actor(self.service.org_directory)
            items.append(
                {
                    "actor_id": resolved.actor_id,
                    "display_name": prof.display_name or resolved.display_name or resolved.actor_id,
                    "role": resolved.role,
                    "role_label": str(role_labels.get(resolved.role) or resolved.role),
                    "title": prof.title or prof.display_name or str(role_labels.get(resolved.role) or resolved.role),
                    "unit_name": prof.unit_name,
                    "actor_kind": resolved.actor_kind,
                    "clearance_tags": sorted(resolved.clearance_tags),
                }
            )
        return items

    def _active_model_dir_unlocked(self) -> Path | None:
        if self.ontologies_root is None or self.service.builder_workspace.mode != "greenfield":
            return None
        mid = str(self.service.builder_workspace.model_id or "").strip()
        if not mid or not _MODEL_ID_RE.match(mid):
            return None
        return self.ontologies_root / mid

    @staticmethod
    def _unlink_sqlite_files(db_file: Path) -> None:
        for suffix in ("", "-wal", "-shm", "-journal"):
            cand = db_file.parent / f"{db_file.name}{suffix}"
            if cand.is_symlink() or cand.exists():
                try:
                    cand.unlink()
                except OSError:
                    pass

    @staticmethod
    def _ensure_legacy_runtime_link(mdir: Path, main_db: Path) -> None:
        leg_db = mdir / "runtime.db"
        if not main_db.exists():
            return
        if leg_db.is_symlink():
            return
        if not leg_db.exists():
            try:
                leg_db.symlink_to(Path("instances") / "main.db")
            except OSError:
                shutil.copy2(main_db, leg_db)

    @staticmethod
    def _backup_sqlite_file(src_conn_or_path: sqlite3.Connection | Path, dst_path: Path) -> None:
        dst_path.parent.mkdir(parents=True, exist_ok=True)
        BuilderMCPServer._unlink_sqlite_files(dst_path)
        dst_conn = sqlite3.connect(str(dst_path))
        try:
            if isinstance(src_conn_or_path, sqlite3.Connection):
                src_conn_or_path.backup(dst_conn)
            else:
                src_conn = sqlite3.connect(str(src_conn_or_path))
                try:
                    src_conn.backup(dst_conn)
                finally:
                    src_conn.close()
        finally:
            dst_conn.close()

    def _ensure_instances_layout_unlocked(
        self,
        mdir: Path,
        *,
        current_fp: str = "",
    ) -> dict[str, Any]:
        inst_dir = mdir / "instances"
        inst_dir.mkdir(parents=True, exist_ok=True)
        main_db = inst_dir / "main.db"
        leg_db = mdir / "runtime.db"
        now_ts = round(time.time(), 3)

        if not main_db.exists() and leg_db.exists() and not leg_db.is_symlink():
            self._backup_sqlite_file(leg_db, main_db)
            self._unlink_sqlite_files(leg_db)
            self._ensure_legacy_runtime_link(mdir, main_db)
        else:
            self._ensure_legacy_runtime_link(mdir, main_db)

        reg_file = inst_dir / "registry.json"
        reg: dict[str, Any] = {}
        dirty = False
        if reg_file.is_file():
            try:
                loaded_reg = json.loads(reg_file.read_text(encoding="utf-8"))
                if isinstance(loaded_reg, Mapping):
                    reg = dict(loaded_reg)
            except Exception:
                reg = {}
        if not reg:
            reg = {
                "version": 1,
                "active_instance_id": "main",
                "instances": [],
            }
            dirty = True

        raw_list = reg.get("instances")
        inst_list: list[dict[str, Any]] = (
            [dict(x) for x in raw_list if isinstance(x, Mapping) and x.get("instance_id")]
            if isinstance(raw_list, list)
            else []
        )
        has_main = any(str(x.get("instance_id")) == "main" for x in inst_list)
        if not has_main:
            inst_list.insert(
                0,
                {
                    "instance_id": "main",
                    "title_zh": "默认主业务账本",
                    "kind": "business",
                    "aligned_fingerprint": current_fp,
                    "created_at": now_ts,
                    "updated_at": now_ts,
                },
            )
            dirty = True
        elif current_fp:
            for item in inst_list:
                if item.get("instance_id") == "main" and not item.get("aligned_fingerprint"):
                    item["aligned_fingerprint"] = current_fp
                    dirty = True

        reg["version"] = 1
        reg["instances"] = inst_list
        if not str(reg.get("active_instance_id") or "").strip():
            reg["active_instance_id"] = "main"
            dirty = True

        if dirty or not reg_file.is_file():
            reg_file.write_text(
                json.dumps(reg, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        return reg

    @staticmethod
    def _save_instances_registry_unlocked(mdir: Path, reg: Mapping[str, Any]) -> None:
        inst_dir = mdir / "instances"
        inst_dir.mkdir(parents=True, exist_ok=True)
        (inst_dir / "registry.json").write_text(
            json.dumps(dict(reg), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def _count_domain_objects_for_instance_unlocked(
        self,
        iid: str,
        *,
        db_file: Path | None = None,
    ) -> int:
        if iid == self._active_instance_id and self.service.runtime.is_open:
            total = self.service.runtime.count_objects()
            wi_cnt = (
                self.service.runtime.count_objects("WorkItem")
                if "WorkItem" in self.service.runtime.spec.object_types
                else 0
            )
            return max(0, total - wi_cnt)
        if db_file is not None and db_file.is_file():
            try:
                conn = sqlite3.connect(str(db_file))
                try:
                    has_tbl = conn.execute(
                        "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='ontology_objects'"
                    ).fetchone()
                    if not has_tbl or not has_tbl[0]:
                        return 0
                    row = conn.execute(
                        "SELECT COUNT(*) FROM ontology_objects WHERE object_type != 'WorkItem'"
                    ).fetchone()
                    return int(row[0]) if row else 0
                finally:
                    conn.close()
            except Exception:
                return 0
        mem_rec = self._memory_instances.get(iid)
        if mem_rec is not None and mem_rec.get("runtime") is not None:
            rt_m: OntologyRuntime = mem_rec["runtime"]
            if rt_m.is_open:
                total = rt_m.count_objects()
                wi_cnt = rt_m.count_objects("WorkItem") if "WorkItem" in rt_m.spec.object_types else 0
                return max(0, total - wi_cnt)
        return 0

    def _get_instances_state_unlocked(
        self,
        *,
        current_fp: str = "",
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        mdir = self._active_model_dir_unlocked()
        if mdir is not None and mdir.is_dir():
            reg = self._ensure_instances_layout_unlocked(mdir, current_fp=current_fp)
            inst_dir = mdir / "instances"
            out_list: list[dict[str, Any]] = []
            for item in reg.get("instances") or ():
                iid = str(item.get("instance_id") or "")
                if not iid:
                    continue
                cnt = self._count_domain_objects_for_instance_unlocked(
                    iid, db_file=inst_dir / f"{iid}.db"
                )
                out_list.append(
                    {
                        "instance_id": iid,
                        "title_zh": str(item.get("title_zh") or iid),
                        "kind": str(item.get("kind") or ("scratch" if iid == "scratch" else "business")),
                        "aligned_fingerprint": str(item.get("aligned_fingerprint") or current_fp),
                        "is_active": iid == self._active_instance_id,
                        "object_count": cnt,
                    }
                )
            active_entry = next(
                (x for x in out_list if x["instance_id"] == self._active_instance_id),
                out_list[0]
                if out_list
                else {
                    "instance_id": "main",
                    "title_zh": "默认主业务账本",
                    "kind": "business",
                    "aligned_fingerprint": current_fp,
                    "is_active": True,
                    "object_count": 0,
                },
            )
            active_summary = {
                k: v for k, v in active_entry.items() if k != "is_active"
            }
            return active_summary, out_list

        if "main" not in self._memory_instances:
            self._memory_instances["main"] = {
                "instance_id": "main",
                "title_zh": "默认主业务账本",
                "kind": "business",
                "aligned_fingerprint": current_fp,
                "runtime": self.service.runtime,
            }
        out_mem: list[dict[str, Any]] = []
        for iid, item in self._memory_instances.items():
            cnt = self._count_domain_objects_for_instance_unlocked(iid)
            out_mem.append(
                {
                    "instance_id": iid,
                    "title_zh": str(item.get("title_zh") or iid),
                    "kind": str(item.get("kind") or ("scratch" if iid == "scratch" else "business")),
                    "aligned_fingerprint": str(item.get("aligned_fingerprint") or current_fp),
                    "is_active": iid == self._active_instance_id,
                    "object_count": cnt,
                }
            )
        active_mem = next((x for x in out_mem if x["instance_id"] == self._active_instance_id), out_mem[0])
        return {k: v for k, v in active_mem.items() if k != "is_active"}, out_mem

    @staticmethod
    def _sync_runtime_m0_baseline_unlocked(rt: OntologyRuntime | None) -> bool:
        if rt is None or not rt.is_open:
            return True
        rt._store.ensure_spec_storage(rt.spec)
        rt._sync_registry()
        all_aligned = True
        for ot_name, cls in rt.spec.object_types.items():
            if ot_name == "WorkItem":
                continue
            loaded_rows = rt.load_all(ot_name)
            if not loaded_rows:
                continue
            ot_def = rt.spec.get_object_type_def(ot_name)
            trans_map = dict(ot_def.transitions)
            status_field = str(ot_def.status_field or "status") if trans_map else None
            with rt._write_gate() as conn:
                for loaded in loaded_rows:
                    merged_props = dict(loaded.data)
                    for fname, finfo in cls.model_fields.items():
                        if fname not in merged_props and not finfo.is_required():
                            if finfo.default_factory is not None:
                                merged_props[fname] = finfo.default_factory()
                            else:
                                merged_props[fname] = copy.deepcopy(finfo.default)
                    try:
                        obj = cls.model_validate(merged_props)
                    except ValidationError:
                        all_aligned = False
                        continue
                    if status_field is not None:
                        st_val = str(getattr(obj, status_field, "") or "")
                        if st_val not in trans_map:
                            all_aligned = False
                    new_props = obj.to_properties()
                    new_tags = obj.security_tags()
                    new_title = obj.title_value()
                    if (
                        new_props != loaded.data
                        or list(new_tags) != list(loaded.security_tags)
                        or new_title != loaded.title
                    ):
                        chash = hashlib.sha256(
                            json.dumps(
                                new_props,
                                ensure_ascii=False,
                                sort_keys=True,
                                separators=(",", ":"),
                            ).encode("utf-8")
                        ).hexdigest()
                        rt._store.update_object_occ(
                            conn,
                            object_type=ot_name,
                            object_id=loaded.object_id,
                            expected_version=loaded.version,
                            title=new_title,
                            properties=new_props,
                            security_tags=new_tags,
                            content_hash=chash,
                            updated_at=rt._utcnow(),
                        )
                    rt._sync_overlay(conn, ot_name, loaded.object_id, new_props)
                    rt._sync_object_property_links(conn, cls, loaded.object_id, new_props)
        return all_aligned

    def _mark_active_instance_aligned_unlocked(self, bp_fp: str) -> None:
        if not bp_fp:
            return
        mdir = self._active_model_dir_unlocked()
        if mdir is not None and mdir.is_dir():
            reg = self._ensure_instances_layout_unlocked(mdir, current_fp=bp_fp)
            changed = False
            now_ts = round(time.time(), 3)
            for item in reg.get("instances") or ():
                if str(item.get("instance_id")) == self._active_instance_id:
                    if item.get("aligned_fingerprint") != bp_fp:
                        item["aligned_fingerprint"] = bp_fp
                        item["updated_at"] = now_ts
                        changed = True
            if changed:
                self._save_instances_registry_unlocked(mdir, reg)
        elif self._active_instance_id in self._memory_instances:
            self._memory_instances[self._active_instance_id]["aligned_fingerprint"] = bp_fp

    def _jailed_custom_logic_path_unlocked(self, mdir: Path) -> Path:
        if self.ontologies_root is None:
            raise InvariantError(
                "multi-directory ontology storage is not configured on this server",
                code="INVALID_PARAMETER",
            )
        root_resolved = self.ontologies_root.resolve()
        mdir_resolved = mdir.resolve()
        if mdir_resolved == root_resolved or not mdir_resolved.is_relative_to(root_resolved):
            raise PermissionDeniedError(
                f"model directory {str(mdir)!r} escapes ontologies root",
                code="MODEL_DIR_SANDBOX_VIOLATION",
            )
        target = (mdir_resolved / "custom_logic.py").resolve()
        if target.parent != mdir_resolved or target.name != "custom_logic.py":
            raise PermissionDeniedError(
                "custom_logic path escapes active model directory",
                code="MODEL_DIR_SANDBOX_VIOLATION",
            )
        return target

    def _resolve_archetype_pack_unlocked(
        self, raw_pack: Any
    ) -> tuple[OntologySpec, str, str]:
        pack_id = str(raw_pack or "").strip()
        if not pack_id:
            return OntologySpec(), "", ""
        packs = getattr(self.service, "archetype_packs", None) or {}
        if pack_id not in packs:
            raise InvariantError(
                f"unknown archetype_pack {pack_id!r}; available={sorted(packs)}",
                code="INVALID_PARAMETER",
            )
        pack_spec, import_stmt = packs[pack_id]
        return OntologySpec(extends=(pack_spec,)), pack_id, str(import_stmt or "")

    def _describe_spec_archetypes(self, spec: OntologySpec) -> list[dict[str, str]]:
        disp = self.service._merged_display() if spec is self.service.runtime.spec else (spec.display or {})
        obj_lbls = disp.get("objects") or {}
        out: list[dict[str, str]] = []
        for aname, adef in sorted(spec.abstract_type_defs.items()):
            doc = str(getattr(adef.model_cls, "__doc__", "") or "").strip().splitlines()
            out.append(
                {
                    "name": aname,
                    "display_label": str(obj_lbls.get(aname) or aname),
                    "description": doc[0].strip() if doc else "",
                }
            )
        return out

    def _persist_active_model_unlocked(self) -> Path | None:
        if self.ontologies_root is None or self.service.builder_workspace.mode != "greenfield":
            return None
        mid = str(self.service.builder_workspace.model_id or "").strip()
        if not mid or not _MODEL_ID_RE.match(mid):
            return None
        mdir = self.ontologies_root / mid
        mdir.mkdir(parents=True, exist_ok=True)
        now_ts = round(time.time(), 3)
        manifest_file = mdir / "manifest.json"
        created_ts = now_ts
        if manifest_file.is_file():
            try:
                old_m = json.loads(manifest_file.read_text(encoding="utf-8"))
                if isinstance(old_m, Mapping) and isinstance(old_m.get("created_at"), (int, float)):
                    created_ts = float(old_m["created_at"])
            except Exception:
                pass
        spec_now = self.service.runtime.spec
        dom_ot_cnt = sum(1 for k in spec_now.object_types if k != "WorkItem")
        dom_act_cnt = sum(
            1
            for a in spec_now.actions.values()
            if "WorkItem" not in (a.touched_object_types or ())
        )
        title_zh = (
            str(self.service.builder_workspace.title_zh or "").strip()
            or str(self.service.app_title or "").strip()
            or mid
        )
        inc_wi = bool(self.service.builder_workspace.include_work_item_primitives)
        reg = self._ensure_instances_layout_unlocked(mdir)
        if reg.get("active_instance_id") != self._active_instance_id:
            reg["active_instance_id"] = self._active_instance_id
            self._save_instances_registry_unlocked(mdir, reg)
        custom_logic_txt = self.service.builder_workspace.get_custom_logic()
        manifest = {
            "version": 1,
            "model_id": mid,
            "title_zh": title_zh,
            "starter": "blank_with_workcard" if inc_wi else "blank",
            "archetype_pack": str(getattr(self.service.builder_workspace, "archetype_pack", "") or ""),
            "include_work_item_primitives": inc_wi,
            "has_custom_logic": bool(custom_logic_txt),
            "active_instance_id": self._active_instance_id,
            "object_type_count": dom_ot_cnt,
            "action_count": dom_act_cnt,
            "role_count": len(spec_now.roles),
            "op_count": len(self.service.builder_workspace.list_ops()),
            "created_at": created_ts,
            "updated_at": now_ts,
        }
        manifest_file.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        (mdir / "ops_journal.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "model_id": mid,
                    "raw_ops": self.service.builder_workspace.list_raw_ops(),
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        cl_file = self._jailed_custom_logic_path_unlocked(mdir)
        if custom_logic_txt:
            cl_file.write_text(custom_logic_txt.rstrip() + "\n", encoding="utf-8")
        elif cl_file.exists():
            cl_file.unlink()
        (mdir / "actors.json").write_text(
            json.dumps(
                {"actors": self._serialize_demo_actors_unlocked()},
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        try:
            py_code = self.service.builder_workspace.export_python_code()
            (mdir / "ontology.py").write_text(py_code, encoding="utf-8")
            (mdir / "generated_ontology.py").write_text(py_code, encoding="utf-8")
        except Exception:
            pass
        (mdir / "feedback.jsonl").touch(exist_ok=True)
        (self.ontologies_root / ".active_state.json").write_text(
            json.dumps({"last_model_id": mid, "updated_at": now_ts}, ensure_ascii=False, indent=2)
            + "\n",
            encoding="utf-8",
        )
        return mdir

    def _mount_persisted_model_dir(self, model_id: str) -> dict[str, Any]:
        if self.ontologies_root is None:
            raise InvariantError(
                "multi-directory ontology storage is not configured on this server",
                code="INVALID_PARAMETER",
            )
        clean_mid = re.sub(r"[^a-z0-9_]+", "_", str(model_id or "").strip().lower()).strip("_")
        if not clean_mid or not _MODEL_ID_RE.match(clean_mid):
            raise InvariantError(f"invalid model_id {model_id!r}", code="INVALID_PARAMETER")
        mdir = self.ontologies_root / clean_mid
        manifest_file = mdir / "manifest.json"
        if not manifest_file.is_file():
            raise ObjectNotFoundError(f"ontology directory {clean_mid!r} not found")

        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        title_zh = str(manifest.get("title_zh") or clean_mid).strip()
        include_wi = bool(manifest.get("include_work_item_primitives", True))
        saved_pack = str(manifest.get("archetype_pack") or "").strip()
        raw_ops: list[dict[str, Any]] = []
        journal_file = mdir / "ops_journal.json"
        if journal_file.is_file():
            jdata = json.loads(journal_file.read_text(encoding="utf-8"))
            if isinstance(jdata, Mapping) and isinstance(jdata.get("raw_ops"), list):
                raw_ops = list(jdata["raw_ops"])

        saved_custom_logic = ""
        cl_file = self._jailed_custom_logic_path_unlocked(mdir)
        if cl_file.is_file():
            saved_custom_logic = cl_file.read_text(encoding="utf-8")

        saved_actors: list[dict[str, Any]] = []
        actors_file = mdir / "actors.json"
        if actors_file.is_file():
            adata = json.loads(actors_file.read_text(encoding="utf-8"))
            if isinstance(adata, Mapping) and isinstance(adata.get("actors"), list):
                saved_actors = list(adata["actors"])

        self.service.stop_worker_autopilot()
        with self._lock:
            for rec in list(self._sandboxes.values()):
                try:
                    rec.fork_runtime.close()
                except Exception:
                    pass
            self._sandboxes.clear()

            with self.service._lock:
                for sbx in list(self.service._sandboxes.values()):
                    try:
                        sbx.fork_runtime.close()
                    except Exception:
                        pass
                self.service._sandboxes.clear()
                self.service._static_check_cache.clear()
                self.service._preview_cache.clear()
                self.service._verified_action_samples = {}

                old_rt = self.service.runtime
                if old_rt is not None and old_rt.is_open:
                    old_db_raw = str(getattr(old_rt, "db_path", "") or "")
                    if old_db_raw and old_db_raw != ":memory:":
                        try:
                            if Path(old_db_raw).resolve().is_relative_to(mdir.resolve()):
                                old_rt.close()
                        except Exception:
                            pass

                reg = self._ensure_instances_layout_unlocked(mdir)
                inst_dir = mdir / "instances"
                req_iid = str(
                    manifest.get("active_instance_id")
                    or reg.get("active_instance_id")
                    or "main"
                ).strip().lower()
                if req_iid != "main" and not (inst_dir / f"{req_iid}.db").is_file():
                    req_iid = "main"
                self._active_instance_id = req_iid
                db_file = inst_dir / f"{req_iid}.db"

                base_spec, eff_pack, pack_import_stmt = self._resolve_archetype_pack_unlocked(saved_pack)
                if "admin" not in base_spec.roles:
                    base_spec.role("admin", "系统管理员")
                base_spec.update_display(
                    {
                        "ontologies": {clean_mid: title_zh},
                        "roles": {"admin": "系统管理员"},
                    }
                )
                new_rt = OntologyRuntime(base_spec, db_path=str(db_file))
                if req_iid == "main":
                    self._ensure_legacy_runtime_link(mdir, db_file)
                self.service.runtime = new_rt
                self.service.gradient_ledger = GradientLedger(path=mdir / "feedback.jsonl")
                self.service.org_directory = None
                self.service.demo_actor_switch = True
                self.service.app_title = title_zh
                self.service.pack_hint = ""
                self.service.card_renderer = None
                self.service.quick_prompts = []
                self.service.sandbox_presets = []
                self.service.quick_orders = []

                profiles: dict[str, DemoActorProfile] = {}
                order: list[str] = []
                for item in saved_actors:
                    if not isinstance(item, Mapping):
                        continue
                    aid = str(item.get("actor_id") or "").strip()
                    rname = str(item.get("role") or "").strip()
                    if not aid or not rname:
                        continue
                    ctags = tuple(
                        str(t).strip()
                        for t in (item.get("clearance_tags") or ("*",))
                        if str(t).strip()
                    ) or ("*",)
                    akind = str(item.get("actor_kind") or "human").strip().lower()
                    if akind not in ("human", "agent", "service"):
                        akind = "human"
                    profiles[aid] = DemoActorProfile(
                        actor_id=aid,
                        display_name=str(item.get("display_name") or aid),
                        role=rname,
                        unit_name=str(item.get("unit_name") or ""),
                        title=str(item.get("title") or item.get("display_name") or aid),
                        clearance_tags=ctags,
                        actor_kind=akind,  # type: ignore[arg-type]
                    )
                    order.append(aid)
                if "act-admin" not in profiles:
                    profiles["act-admin"] = DemoActorProfile(
                        actor_id="act-admin",
                        display_name="系统管理员",
                        role="admin",
                        title="系统管理员",
                        clearance_tags=("*",),
                    )
                    order.insert(0, "act-admin")

                self.service._demo_profiles = profiles
                self.service._demo_order = order
                self.service.default_actor = profiles[order[0]].to_actor(None)

                self.service.builder_workspace.reconfigure_base(
                    base_spec,
                    runtime=new_rt,
                    mode="greenfield",
                    include_work_item_primitives=include_wi,
                    model_id=clean_mid,
                    title_zh=title_zh,
                    archetype_pack=eff_pack,
                    archetype_import_stmt=pack_import_stmt,
                    initial_raw_ops=raw_ops,
                    initial_custom_logic=saved_custom_logic,
                )
                self._sync_runtime_m0_baseline_unlocked(new_rt)
                self.service.work_queue_binding = self.service._infer_work_queue_binding()
                fp = self.service.get_blueprint(self.service.default_actor)["blueprint_fingerprint"]
                self._ensure_instances_layout_unlocked(mdir, current_fp=fp)
                self._persist_active_model_unlocked()
                spec_now = self.service.runtime.spec
                dom_ots = [k for k in spec_now.object_types if k != "WorkItem"]
                dom_acts = [
                    k
                    for k, a in spec_now.actions.items()
                    if "WorkItem" not in (a.touched_object_types or ())
                ]
                try:
                    if old_rt is not new_rt:
                        old_rt.close()
                except Exception:
                    pass

        return {
            "ok": True,
            "model_id": clean_mid,
            "title_zh": title_zh,
            "model_dir": str(mdir),
            "active_instance_id": self._active_instance_id,
            "object_type_count": len(dom_ots),
            "action_count": len(dom_acts),
            "role_count": len(spec_now.roles),
            "op_count": len(raw_ops),
            "blueprint_fingerprint": fp,
        }

    def _auto_restore_last_model(self) -> None:
        if self.ontologies_root is None or not self.ontologies_root.is_dir():
            return
        target_mid = ""
        active_file = self.ontologies_root / ".active_state.json"
        if active_file.is_file():
            try:
                st = json.loads(active_file.read_text(encoding="utf-8"))
                cand = str(st.get("last_model_id") or "").strip()
                if cand and (self.ontologies_root / cand / "manifest.json").is_file():
                    target_mid = cand
            except Exception:
                pass
        if not target_mid:
            candidates: list[tuple[float, str]] = []
            for sub in self.ontologies_root.iterdir():
                mf = sub / "manifest.json"
                if sub.is_dir() and mf.is_file():
                    try:
                        mdata = json.loads(mf.read_text(encoding="utf-8"))
                        ts = float(mdata.get("updated_at") or 0.0)
                        candidates.append((ts, sub.name))
                    except Exception:
                        continue
            if candidates:
                candidates.sort(reverse=True)
                target_mid = candidates[0][1]
        if target_mid:
            try:
                self._mount_persisted_model_dir(target_mid)
            except Exception:
                pass

    def _tool_list_ontologies(self) -> dict[str, Any]:
        ws_state = self.service.builder_workspace.get_state()
        active_mid = str(ws_state.get("model_id") or "").strip()
        active_title = str(ws_state.get("title_zh") or self.service.app_title or "").strip()
        items: list[dict[str, Any]] = []
        if self.ontologies_root is not None and self.ontologies_root.is_dir():
            for sub in sorted(self.ontologies_root.iterdir()):
                mf = sub / "manifest.json"
                if not sub.is_dir() or not mf.is_file():
                    continue
                try:
                    mdata = json.loads(mf.read_text(encoding="utf-8"))
                except Exception:
                    continue
                mid = str(mdata.get("model_id") or sub.name)
                items.append(
                    {
                        "model_id": mid,
                        "title_zh": str(mdata.get("title_zh") or mid),
                        "model_dir": str(sub),
                        "object_type_count": int(mdata.get("object_type_count") or 0),
                        "action_count": int(mdata.get("action_count") or 0),
                        "role_count": int(mdata.get("role_count") or 0),
                        "op_count": int(mdata.get("op_count") or 0),
                        "updated_at": float(mdata.get("updated_at") or 0.0),
                        "is_active": mid == active_mid,
                    }
                )
            items.sort(key=lambda x: (not x["is_active"], -x["updated_at"], x["model_id"]))
        elif active_mid:
            spec_now = self.service.runtime.spec
            items.append(
                {
                    "model_id": active_mid,
                    "title_zh": active_title or active_mid,
                    "model_dir": None,
                    "object_type_count": sum(1 for k in spec_now.object_types if k != "WorkItem"),
                    "action_count": sum(
                        1
                        for a in spec_now.actions.values()
                        if "WorkItem" not in (a.touched_object_types or ())
                    ),
                    "role_count": len(spec_now.roles),
                    "op_count": int(ws_state.get("op_count") or 0),
                    "updated_at": 0.0,
                    "is_active": True,
                }
            )
        return {
            "ok": True,
            "ontologies_root": str(self.ontologies_root) if self.ontologies_root is not None else None,
            "active_model_id": active_mid or None,
            "active_title_zh": active_title or None,
            "count": len(items),
            "ontologies": items,
        }

    def _tool_switch_ontology(self, args: Mapping[str, Any]) -> dict[str, Any]:
        target_mid = str(args.get("model_id") or "").strip()
        if not target_mid:
            raise InvariantError("builder_switch_ontology requires non-empty 'model_id'", code="INVALID_PARAMETER")
        return self._mount_persisted_model_dir(target_mid)

    def _tool_create_ontology(self, actor: Actor, args: Mapping[str, Any]) -> dict[str, Any]:
        del actor
        if args.get("confirm", True) is not True:
            raise InvariantError(
                "builder_create_ontology aborted because confirm=false was passed",
                code="CONFIRM_REQUIRED",
            )
        raw_mid = str(args.get("model_id") or "").strip().lower()
        clean_mid = re.sub(r"[^a-z0-9_]+", "_", raw_mid).strip("_")
        if not clean_mid or not _MODEL_ID_RE.match(clean_mid):
            raise InvariantError(
                f"invalid model_id {args.get('model_id')!r}; expected ASCII snake_case identifier",
                code="INVALID_PARAMETER",
            )
        title_zh = str(args.get("title_zh") or "").strip()
        if not title_zh:
            raise InvariantError("title_zh must not be empty", code="INVALID_PARAMETER")
        starter = str(args.get("starter") or "blank_with_workcard").strip()
        if starter not in ("blank_with_workcard", "blank"):
            raise InvariantError(
                f"invalid starter {starter!r}; expected 'blank_with_workcard' or 'blank'",
                code="INVALID_PARAMETER",
            )
        include_wi = starter == "blank_with_workcard"
        overwrite_existing = args.get("overwrite_existing") is True
        if self.ontologies_root is not None and not overwrite_existing:
            cand_dir = self.ontologies_root / clean_mid
            if (
                (cand_dir / "manifest.json").is_file()
                or (cand_dir / "instances" / "main.db").is_file()
                or (cand_dir / "runtime.db").exists()
            ):
                raise InvariantError(
                    f"model directory {clean_mid!r} already exists; evolve it in place or pass overwrite_existing=true",
                    code="MODEL_ALREADY_EXISTS",
                )

        self.service.stop_worker_autopilot()
        model_dir: Path | None = None
        with self._lock:
            for rec in list(self._sandboxes.values()):
                try:
                    rec.fork_runtime.close()
                except Exception:
                    pass
            self._sandboxes.clear()

            with self.service._lock:
                for sbx in list(self.service._sandboxes.values()):
                    try:
                        sbx.fork_runtime.close()
                    except Exception:
                        pass
                self.service._sandboxes.clear()
                self.service._static_check_cache.clear()
                self.service._preview_cache.clear()
                self.service._verified_action_samples = {}

                base_spec, eff_pack, pack_import_stmt = self._resolve_archetype_pack_unlocked(
                    args.get("archetype_pack")
                )
                if "admin" not in base_spec.roles:
                    base_spec.role("admin", "系统管理员")
                base_spec.update_display(
                    {
                        "ontologies": {clean_mid: title_zh},
                        "roles": {"admin": "系统管理员"},
                    }
                )
                old_rt = self.service.runtime
                self._active_instance_id = "main"
                if self.ontologies_root is not None:
                    model_dir = self.ontologies_root / clean_mid
                    model_dir.mkdir(parents=True, exist_ok=True)
                    if old_rt is not None and old_rt.is_open:
                        old_db_raw = str(getattr(old_rt, "db_path", "") or "")
                        if old_db_raw and old_db_raw != ":memory:":
                            try:
                                if Path(old_db_raw).resolve().is_relative_to(model_dir.resolve()):
                                    old_rt.close()
                            except Exception:
                                pass
                    self._unlink_sqlite_files(model_dir / "runtime.db")
                    inst_dir = model_dir / "instances"
                    if inst_dir.exists():
                        shutil.rmtree(inst_dir, ignore_errors=True)
                    inst_dir.mkdir(parents=True, exist_ok=True)
                    db_target = inst_dir / "main.db"
                    fb_file = model_dir / "feedback.jsonl"
                    fb_file.write_text("", encoding="utf-8")
                    new_rt = OntologyRuntime(base_spec, db_path=str(db_target))
                    self._ensure_legacy_runtime_link(model_dir, db_target)
                    now_ts = round(time.time(), 3)
                    self._save_instances_registry_unlocked(
                        model_dir,
                        {
                            "version": 1,
                            "active_instance_id": "main",
                            "instances": [
                                {
                                    "instance_id": "main",
                                    "title_zh": "默认主业务账本",
                                    "kind": "business",
                                    "aligned_fingerprint": "",
                                    "created_at": now_ts,
                                    "updated_at": now_ts,
                                }
                            ],
                        },
                    )
                    self.service.gradient_ledger = GradientLedger(path=fb_file)
                else:
                    for inst in list(self._memory_instances.values()):
                        rt_m = inst.get("runtime")
                        if rt_m is not None and rt_m is not old_rt:
                            try:
                                rt_m.close()
                            except Exception:
                                pass
                    new_rt = OntologyRuntime(base_spec, db_path=":memory:")
                    self._memory_instances = {
                        "main": {
                            "instance_id": "main",
                            "title_zh": "默认主业务账本",
                            "kind": "business",
                            "aligned_fingerprint": "",
                            "runtime": new_rt,
                        }
                    }

                self.service.runtime = new_rt
                self.service.org_directory = None
                self.service.demo_actor_switch = True
                self.service.app_title = title_zh
                self.service.pack_hint = ""
                self.service.card_renderer = None
                self.service.quick_prompts = []
                self.service.sandbox_presets = []
                self.service.quick_orders = []

                admin_prof = DemoActorProfile(
                    actor_id="act-admin",
                    display_name="系统管理员",
                    role="admin",
                    title="系统管理员",
                    clearance_tags=("*",),
                )
                admin_actor = admin_prof.to_actor(None)
                self.service._demo_profiles = {"act-admin": admin_prof}
                self.service._demo_order = ["act-admin"]
                self.service.default_actor = admin_actor

                self.service.builder_workspace.reconfigure_base(
                    base_spec,
                    runtime=new_rt,
                    mode="greenfield",
                    include_work_item_primitives=include_wi,
                    model_id=clean_mid,
                    title_zh=title_zh,
                    archetype_pack=eff_pack,
                    archetype_import_stmt=pack_import_stmt,
                )
                self.service.work_queue_binding = self.service._infer_work_queue_binding()
                persisted_dir = self._persist_active_model_unlocked()
                fp = self.service.get_blueprint(admin_actor)["blueprint_fingerprint"]
                roles_now = list(self.service.runtime.spec.roles.keys())
                ots_now = list(self.service.runtime.spec.object_types.keys())
                archetypes_now = self._describe_spec_archetypes(self.service.runtime.spec)
                try:
                    if old_rt is not new_rt:
                        old_rt.close()
                except Exception:
                    pass

        return {
            "ok": True,
            "mode": "greenfield",
            "model_id": clean_mid,
            "title_zh": title_zh,
            "model_dir": str(persisted_dir) if persisted_dir is not None else None,
            "starter": starter,
            "archetype_pack": eff_pack or None,
            "available_archetypes": archetypes_now,
            "include_work_item_primitives": include_wi,
            "roles": roles_now,
            "object_types": ots_now,
            "default_actor_id": "act-admin",
            "blueprint_fingerprint": fp,
        }

    def _run_with_active_or_instance_runtime(
        self,
        instance_id: str | None,
        fn: Callable[[OntologyRuntime], Any],
    ) -> Any:
        with self._lock, self.service._lock:
            target_rt, _eid, should_close = self._open_roleplay_runtime_unlocked(instance_id)
            try:
                return fn(target_rt)
            finally:
                if should_close:
                    target_rt.close()

    @staticmethod
    def _normalize_clearance_tags(raw_tags: Any) -> list[str]:
        if raw_tags is None:
            return ["*"]
        items = raw_tags if isinstance(raw_tags, (list, tuple)) else [raw_tags]
        normalized: list[str] = []
        for raw_t in items:
            t = str(raw_t or "").strip()
            if not t:
                continue
            if t == "*" or re.search(r"(全部|所有|全局|不限)", t):
                t = "*"
            if t not in normalized:
                normalized.append(t)
        return normalized or ["*"]

    def _tool_manage_actors(self, args: Mapping[str, Any]) -> dict[str, Any]:
        op = str(args.get("op") or "").strip().lower()
        valid_ops = (
            "list",
            "add",
            "remove",
            "mount",
            "update_mount",
            "unmount",
            "pause",
            "resume",
            "process_inbox",
            "chat",
        )
        if op not in valid_ops:
            raise InvariantError(
                f"invalid builder_manage_actors op {op!r}; expected one of {valid_ops}",
                code="INVALID_PARAMETER",
            )
        if op in ("process_inbox", "chat"):
            coro = (
                self._studio_actors_chat_async(args)
                if op == "chat"
                else self._studio_actors_process_inbox_async(args)
            )
            try:
                asyncio.get_running_loop()
                has_loop = True
            except RuntimeError:
                has_loop = False
            if not has_loop:
                return asyncio.run(coro)
            with ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(asyncio.run, coro).result()

        with self._lock, self.service._lock:
            mdir = self._active_model_dir_unlocked()
            iid = str(args.get("instance_id") or self._active_instance_id).strip().lower() or "main"
            disp = self.service._merged_display()
            spec_now = self.service.runtime.spec

            if op == "list":
                actors = self._serialize_demo_actors_unlocked()
                mounted = self.actor_adapters.serialize_for_snapshot(
                    spec_now, mdir, iid, display=disp
                )
                return {
                    "ok": True,
                    "demo_actor_switch": bool(self.service.demo_actor_switch),
                    "actor_count": len(actors),
                    "actors": actors,
                    "mounted_actors": mounted,
                    "registered_adapter_kinds": self.actor_adapters.list_adapter_kinds(),
                }

            explicit_iid = str(args.get("instance_id") or "").strip().lower()
            sibling_iids: list[str] = []
            if not explicit_iid and mdir is not None and (mdir / "instances").is_dir():
                for cand_iid in ("main", "scratch"):
                    if cand_iid != iid and (mdir / "instances" / f"{cand_iid}.db").is_file():
                        sibling_iids.append(cand_iid)

            if op == "mount":
                rec = self.actor_adapters.mount_actor(
                    spec=spec_now,
                    mdir=mdir,
                    instance_id=iid,
                    role=str(args.get("role") or "").strip(),
                    adapter_kind=str(args.get("adapter_kind") or "").strip(),
                    actor_id=str(args.get("actor_id") or "").strip(),
                    display_name=str(args.get("display_name") or "").strip(),
                    unit_name=str(args.get("unit_name") or "").strip(),
                    clearance_tags=self._normalize_clearance_tags(args.get("clearance_tags")),
                    autonomy_mode=str(args.get("autonomy_mode") or "AUTO").strip().upper(),  # type: ignore[arg-type]
                    auto_inbox=bool(args.get("auto_inbox", True)),
                    allowed_capabilities=list(args.get("allowed_capabilities") or ()),
                    adapter_options=args.get("adapter_options")
                    if isinstance(args.get("adapter_options"), Mapping)
                    else None,
                    display=disp,
                )
                for sib_iid in sibling_iids:
                    try:
                        self.actor_adapters.mount_actor(
                            spec=spec_now,
                            mdir=mdir,
                            instance_id=sib_iid,
                            role=rec.role,
                            adapter_kind=rec.adapter_kind,
                            actor_id=rec.actor_id,
                            display_name=rec.display_name,
                            unit_name=rec.unit_name,
                            clearance_tags=list(rec.clearance_tags),
                            autonomy_mode=rec.autonomy_mode,
                            auto_inbox=rec.auto_inbox,
                            allowed_capabilities=list(rec.allowed_capabilities),
                            adapter_options=dict(rec.adapter_options),
                            display=disp,
                        )
                    except OpenOntologyError:
                        pass
                self.service._preview_cache.clear()
                mounted = self.actor_adapters.serialize_for_snapshot(
                    spec_now, mdir, iid, display=disp
                )
                return {
                    "ok": True,
                    "op": "mount",
                    "instance_id": iid,
                    "mounted": next((m for m in mounted if m["actor_id"] == rec.actor_id), rec.model_dump(mode="json")),
                    "mounted_actors": mounted,
                }

            if op == "update_mount":
                aid_u = str(args.get("actor_id") or "").strip()
                if not aid_u:
                    raise InvariantError("update_mount requires non-empty actor_id", code="INVALID_PARAMETER")
                upd_kwargs = {
                    "display_name": args.get("display_name"),
                    "unit_name": args.get("unit_name"),
                    "clearance_tags": (
                        self._normalize_clearance_tags(args.get("clearance_tags"))
                        if args.get("clearance_tags") is not None
                        else None
                    ),
                    "autonomy_mode": (
                        str(args["autonomy_mode"]).strip().upper()  # type: ignore[arg-type]
                        if args.get("autonomy_mode") is not None
                        else None
                    ),
                    "auto_inbox": args.get("auto_inbox"),
                    "allowed_capabilities": args.get("allowed_capabilities"),
                    "adapter_options": (
                        args.get("adapter_options")
                        if isinstance(args.get("adapter_options"), Mapping)
                        else None
                    ),
                    "status": (
                        str(args["status"]).strip().upper()  # type: ignore[arg-type]
                        if args.get("status") is not None
                        else None
                    ),
                    "display": disp,
                }
                rec_u = self.actor_adapters.update_mount(
                    spec=spec_now,
                    mdir=mdir,
                    instance_id=iid,
                    actor_id=aid_u,
                    **upd_kwargs,
                )
                for sib_iid in sibling_iids:
                    try:
                        self.actor_adapters.update_mount(
                            spec=spec_now,
                            mdir=mdir,
                            instance_id=sib_iid,
                            actor_id=aid_u,
                            **upd_kwargs,
                        )
                    except OpenOntologyError:
                        pass
                self.service._preview_cache.clear()
                mounted = self.actor_adapters.serialize_for_snapshot(
                    spec_now, mdir, iid, display=disp
                )
                return {
                    "ok": True,
                    "op": "update_mount",
                    "instance_id": iid,
                    "mounted": next((m for m in mounted if m["actor_id"] == rec_u.actor_id), rec_u.model_dump(mode="json")),
                    "mounted_actors": mounted,
                }

            if op in ("pause", "resume", "unmount"):
                aid_m = str(args.get("actor_id") or "").strip()
                if not aid_m:
                    raise InvariantError(f"{op} requires non-empty actor_id", code="INVALID_PARAMETER")
                if op == "unmount":
                    removed = self.actor_adapters.unmount_actor(mdir, iid, aid_m)
                    for sib_iid in sibling_iids:
                        try:
                            self.actor_adapters.unmount_actor(mdir, sib_iid, aid_m)
                        except OpenOntologyError:
                            pass
                    self.service._preview_cache.clear()
                    mounted = self.actor_adapters.serialize_for_snapshot(
                        spec_now, mdir, iid, display=disp
                    )
                    return {
                        "ok": True,
                        "op": "unmount",
                        "instance_id": iid,
                        "removed_actor_id": removed.actor_id,
                        "mounted_actors": mounted,
                    }
                new_st = "PAUSED" if op == "pause" else "ONLINE"
                updated = self.actor_adapters.set_status(mdir, iid, aid_m, new_st)  # type: ignore[arg-type]
                for sib_iid in sibling_iids:
                    try:
                        self.actor_adapters.set_status(mdir, sib_iid, aid_m, new_st)  # type: ignore[arg-type]
                    except OpenOntologyError:
                        pass
                self.service._preview_cache.clear()
                mounted = self.actor_adapters.serialize_for_snapshot(
                    spec_now, mdir, iid, display=disp
                )
                return {
                    "ok": True,
                    "op": op,
                    "instance_id": iid,
                    "actor_id": updated.actor_id,
                    "status": updated.status,
                    "mounted_actors": mounted,
                }

            if op == "add":
                batch_items = args.get("actors")
                items_to_add = (
                    list(batch_items)
                    if isinstance(batch_items, list) and len(batch_items) > 0
                    else [args]
                )
                added_ids: list[str] = []
                for item in items_to_add:
                    if not isinstance(item, Mapping):
                        raise InvariantError("each actor entry must be an object", code="INVALID_PARAMETER")
                    aid = str(item.get("actor_id") or "").strip()
                    if not aid or not _ACTOR_ID_RE.match(aid):
                        raise InvariantError(
                            f"invalid actor_id {item.get('actor_id')!r}",
                            code="INVALID_PARAMETER",
                        )
                    dname = str(item.get("display_name") or "").strip()
                    if not dname:
                        raise InvariantError("display_name must not be empty", code="INVALID_PARAMETER")
                    rname = str(item.get("role") or "").strip()
                    if not rname or rname not in self.service.runtime.spec.roles:
                        raise InvariantError(
                            f"role {rname!r} is not declared in current ontology",
                            code="UNKNOWN_ROLE",
                        )
                    raw_tags = item.get("clearance_tags")
                    if raw_tags is None:
                        clean_tags: tuple[str, ...] = ("*",)
                    elif isinstance(raw_tags, list):
                        clean_tags = tuple(self._normalize_clearance_tags(raw_tags))
                    else:
                        raise InvariantError("clearance_tags must be a list of strings", code="INVALID_PARAMETER")
                    title = str(item.get("title") or "").strip() or dname
                    uname = str(item.get("unit_name") or "").strip()
                    akind = str(item.get("actor_kind") or "human").strip().lower()
                    if akind not in ("human", "agent", "service"):
                        raise InvariantError(f"invalid actor_kind {akind!r}", code="INVALID_PARAMETER")
                    prof = DemoActorProfile(
                        actor_id=aid,
                        display_name=dname,
                        role=rname,
                        unit_name=uname,
                        title=title,
                        clearance_tags=clean_tags,
                        actor_kind=akind,  # type: ignore[arg-type]
                    )
                    # Replace auto-synthesized placeholder actor ("XX示例账号") once a real named actor is added for this role
                    if not dname.endswith("示例账号"):
                        stale_placeholders = [
                            k
                            for k, p in self.service._demo_profiles.items()
                            if k != aid and p.role == rname and str(p.display_name).endswith("示例账号")
                        ]
                        for sp_id in stale_placeholders:
                            self.service._demo_profiles.pop(sp_id, None)
                            self.service._demo_order = [x for x in self.service._demo_order if x != sp_id]
                    self.service._demo_profiles[aid] = prof
                    if aid not in self.service._demo_order:
                        self.service._demo_order.append(aid)
                    added_ids.append(aid)
                self.service.demo_actor_switch = True
                self._persist_active_model_unlocked()
                actors = self._serialize_demo_actors_unlocked()
                added_list = [x for x in actors if x["actor_id"] in added_ids]
                return {
                    "ok": True,
                    "added": added_list[0] if len(added_ids) == 1 and added_list else {"actor_id": added_ids[0]},
                    "added_actors": added_list,
                    "actor_count": len(actors),
                    "actors": actors,
                }

            aid = str(args.get("actor_id") or "").strip()
            if not aid:
                raise InvariantError("remove requires non-empty actor_id", code="INVALID_PARAMETER")
            target_prof = self.service._demo_profiles.get(aid)
            if target_prof is None:
                raise ObjectNotFoundError(f"demo actor {aid!r} not found")
            if target_prof.role in self.service.admin_roles:
                remaining_admins = [
                    k
                    for k, p in self.service._demo_profiles.items()
                    if k != aid and p.role in self.service.admin_roles
                ]
                if not remaining_admins:
                    raise InvariantError(
                        "cannot remove the last remaining admin actor",
                        code="INVALID_PARAMETER",
                    )
            self.service._demo_profiles.pop(aid, None)
            self.service._demo_order = [k for k in self.service._demo_order if k != aid]
            if self.service.default_actor.actor_id == aid and self.service._demo_order:
                first_prof = self.service._demo_profiles[self.service._demo_order[0]]
                self.service.default_actor = first_prof.to_actor(self.service.org_directory)
            self._persist_active_model_unlocked()
            actors = self._serialize_demo_actors_unlocked()
            return {
                "ok": True,
                "removed_actor_id": aid,
                "actor_count": len(actors),
                "actors": actors,
            }

    def _tool_seed_sample(self, actor: Actor, args: Mapping[str, Any]) -> dict[str, Any]:
        del actor
        if self.service.builder_workspace.mode != "greenfield":
            raise InvariantError(
                "builder_seed_sample is only permitted when BuilderWorkspace is in greenfield mode",
                code="GREENFIELD_ONLY_OPERATION",
            )
        ot_name = str(args.get("object_type") or "").strip()
        raw_records = args.get("records")
        if not ot_name:
            raise InvariantError("object_type is required", code="INVALID_PARAMETER")
        if not isinstance(raw_records, list) or len(raw_records) == 0 or len(raw_records) > 50:
            raise InvariantError(
                "records must be a non-empty list of at most 50 objects",
                code="INVALID_PARAMETER",
            )

        with self.service._lock:
            if ot_name not in self.service.runtime.spec.object_types:
                raise InvariantError(f"unknown object_type {ot_name!r}", code="UNKNOWN_OBJECT_TYPE")
            ot_def = self.service.runtime.spec.get_object_type_def(ot_name)
            cls = ot_def.model_cls
            non_neg_set = frozenset(ot_def.non_negative_fields)
            trans_map = dict(ot_def.transitions)
            status_field = str(ot_def.status_field or "status") if trans_map else None

            validated_objs: list[Any] = []
            batch_pks: set[str] = set()
            for idx, rec in enumerate(raw_records, start=1):
                if not isinstance(rec, Mapping):
                    raise InvariantError(f"record #{idx} must be an object", code="INVALID_PARAMETER")
                rec_dict = dict(rec)
                for fn in non_neg_set:
                    val = rec_dict.get(fn)
                    if isinstance(val, (int, float)) and not isinstance(val, bool) and val < 0:
                        raise InvariantError(
                            f"{ot_name}.{fn}={val} cannot be negative",
                            code="NON_NEGATIVE_VIOLATION",
                        )
                obj = cls.model_validate(rec_dict)
                oid = obj.primary_key_value()
                if oid in batch_pks:
                    raise InvariantError(
                        f"duplicate primary key {oid!r} in seed batch",
                        code="DUPLICATE_OBJECT_ID",
                    )
                if status_field is not None:
                    st_val = str(getattr(obj, status_field, "") or "")
                    if st_val not in trans_map:
                        raise InvariantError(
                            f"invalid status {st_val!r} on {ot_name}; expected one of {list(trans_map)!r}",
                            code="INVALID_STATUS_TRANSITION",
                        )
                batch_pks.add(oid)
                validated_objs.append(obj)

            link_fields: list[tuple[str, str, bool]] = []
            for fname, finfo in cls.model_fields.items():
                op_meta = extract_object_property_meta(finfo)
                if op_meta is not None:
                    link_fields.append((fname, op_meta[0], op_meta[1]))

            if link_fields:
                for obj in validated_objs:
                    for fname, target_ot, is_mult in link_fields:
                        raw_ref = getattr(obj, fname, None)
                        if is_mult and isinstance(raw_ref, (list, tuple)):
                            tids = [str(x).strip() for x in raw_ref if str(x).strip()]
                        else:
                            sref = str(raw_ref or "").strip()
                            tids = [sref] if sref else []
                        for tid in tids:
                            in_batch = target_ot == ot_name and tid in batch_pks
                            if not in_batch and self.service.runtime.load_object(target_ot, tid) is None:
                                raise ObjectNotFoundError(
                                    f"linked {target_ot}:{tid} referenced by {ot_name}.{fname} does not exist"
                                )

            seeded_ids: list[str] = []
            for obj in validated_objs:
                self.service.runtime.put_object(obj)
                seeded_ids.append(obj.primary_key_value())
            self.service._preview_cache.clear()
            self._persist_active_model_unlocked()
            return {
                "ok": True,
                "object_type": ot_name,
                "seeded_count": len(seeded_ids),
                "seeded_ids": seeded_ids,
            }

    @staticmethod
    def _clean_raw_op_payload(args: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(args, Mapping) or not str(args.get("op") or "").strip():
            raise InvariantError("operation requires non-empty 'op'", code="INVALID_PARAMETER")
        op_kind = str(args.get("op") or "").strip()
        op_model = _APPLY_OP_MODELS.get(op_kind)
        if op_model is not None:
            own_keys = set(op_model.model_fields.keys())
            return {
                k: v
                for k, v in args.items()
                if not (v is None and k in _APPLY_OP_SCHEMA_KEYS and k not in own_keys)
            }
        return dict(args)

    def _sync_role_actors_unlocked(self, applied_ops: Sequence[Mapping[str, Any]]) -> None:
        valid_roles = set(self.service.runtime.spec.roles.keys())
        mdir = self._active_model_dir_unlocked()
        for aid in list(self.service._demo_profiles.keys()):
            prof_cur = self.service._demo_profiles[aid]
            if aid != "act-admin" and prof_cur.role not in valid_roles:
                self.service._demo_profiles.pop(aid, None)
                self.service._demo_order = [x for x in self.service._demo_order if x != aid]
        for ma in self.actor_adapters.list_mounted(mdir, self._active_instance_id):
            if ma.role not in valid_roles:
                self.actor_adapters.unmount_by_role(mdir, self._active_instance_id, ma.role)
        if not self.service._demo_order or self.service.default_actor.role not in valid_roles:
            first_aid = self.service._demo_order[0] if self.service._demo_order else "act-admin"
            if first_aid in self.service._demo_profiles:
                self.service.default_actor = self.service._demo_profiles[first_aid].to_actor(
                    self.service.org_directory
                )

        for applied in applied_ops:
            if applied.get("op") == "add_role" and applied.get("kind") == "internal":
                rname = str(applied.get("name") or "").strip()
                rlabel = str(applied.get("label_zh") or rname).strip()
                has_role_actor = any(
                    p.role == rname for p in self.service._demo_profiles.values()
                )
                if rname and not has_role_actor:
                    base_aid = f"act-{rname.replace('_', '-')}"
                    aid = base_aid
                    seq = 2
                    while aid in self.service._demo_profiles:
                        aid = f"{base_aid}-{seq}"
                        seq += 1
                    prof = DemoActorProfile(
                        actor_id=aid,
                        display_name=f"{rlabel}示例账号",
                        role=rname,
                        title=rlabel,
                        clearance_tags=("*",),
                    )
                    self.service._demo_profiles[aid] = prof
                    self.service._demo_order.append(aid)
        if self.service.work_queue_binding is None:
            self.service.work_queue_binding = self.service._infer_work_queue_binding()

    def _prune_sibling_instance_dbs_unlocked(
        self,
        prev_spec: OntologySpec,
        new_spec: OntologySpec,
    ) -> None:
        mdir = self._active_model_dir_unlocked()
        if mdir is None or not (mdir / "instances").is_dir():
            return
        dropped_any = bool(
            (set(prev_spec.object_types) - set(new_spec.object_types))
            or (set(prev_spec.object_properties) ^ set(new_spec.object_properties))
            or (set(prev_spec.actions) - set(new_spec.actions))
            or (set(prev_spec.roles) - set(new_spec.roles))
            or any(
                (
                    set(prev_spec.object_types[ot].model_fields)
                    - set(new_spec.object_types[ot].model_fields)
                )
                or (
                    set(prev_spec.get_object_type_def(ot).security_tag_fields)
                    != set(new_spec.get_object_type_def(ot).security_tag_fields)
                )
                or any(
                    str(prev_spec.object_types[ot].model_fields[k].annotation)
                    != str(new_spec.object_types[ot].model_fields[k].annotation)
                    for k in (
                        set(prev_spec.object_types[ot].model_fields)
                        & set(new_spec.object_types[ot].model_fields)
                    )
                )
                for ot in (set(prev_spec.object_types) & set(new_spec.object_types))
            )
        )
        if not dropped_any:
            return
        for db_file in sorted((mdir / "instances").glob("*.db")):
            if db_file.stem == self._active_instance_id:
                continue
            sib_rt: OntologyRuntime | None = None
            try:
                sib_rt = OntologyRuntime(new_spec, db_path=str(db_file))
                BuilderWorkspace.prune_dropped_fields(sib_rt, prev_spec, new_spec)
            except Exception:
                pass
            finally:
                if sib_rt is not None:
                    sib_rt.close()

    def _tool_apply_op(
        self,
        actor: Actor,
        args: Mapping[str, Any],
        *,
        on_spec_applied: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        if not isinstance(args, Mapping) or not str(args.get("op") or "").strip():
            raise InvariantError("builder_apply_op requires non-empty 'op'", code="INVALID_PARAMETER")
        cleaned_args = self._clean_raw_op_payload(args)
        prev_spec = self.service.runtime.spec
        applied = self.service.builder_workspace.apply_op(cleaned_args)
        if on_spec_applied is not None:
            on_spec_applied(applied)
        fp = self.service.get_blueprint(actor)["blueprint_fingerprint"]
        with self.service._lock:
            self._sync_role_actors_unlocked([applied])
            self._prune_sibling_instance_dbs_unlocked(prev_spec, self.service.runtime.spec)
            if self._sync_runtime_m0_baseline_unlocked(self.service.runtime):
                self._mark_active_instance_aligned_unlocked(fp)
            self.service._preview_cache.clear()
            self._persist_active_model_unlocked()
        state = self.service.builder_workspace.get_state()
        return {
            "ok": True,
            "applied": applied,
            **state,
            "blueprint_fingerprint": fp,
        }

    def _tool_apply_batch(self, actor: Actor, args: Mapping[str, Any]) -> dict[str, Any]:
        raw_ops = args.get("ops")
        if not isinstance(raw_ops, list) or len(raw_ops) == 0:
            raise InvariantError("builder_apply_batch requires a non-empty 'ops' list", code="INVALID_PARAMETER")
        cleaned_ops = [self._clean_raw_op_payload(item) for item in raw_ops]
        prev_spec = self.service.runtime.spec
        applied_list = self.service.builder_workspace.apply_batch(cleaned_ops)
        fp = self.service.get_blueprint(actor)["blueprint_fingerprint"]
        with self.service._lock:
            self._sync_role_actors_unlocked(applied_list)
            self._prune_sibling_instance_dbs_unlocked(prev_spec, self.service.runtime.spec)
            if self._sync_runtime_m0_baseline_unlocked(self.service.runtime):
                self._mark_active_instance_aligned_unlocked(fp)
            self.service._preview_cache.clear()
            self._persist_active_model_unlocked()
            spec_now = self.service.runtime.spec
            dom_ot_cnt = sum(1 for k in spec_now.object_types if k != "WorkItem")
            dom_act_cnt = sum(
                1
                for a in spec_now.actions.values()
                if "WorkItem" not in (a.touched_object_types or ())
            )
            role_cnt = len(spec_now.roles)
        state = self.service.builder_workspace.get_state()
        return {
            "ok": True,
            "applied_count": len(applied_list),
            "applied_summaries": [str(op.get("summary") or op.get("op") or "") for op in applied_list],
            "applied": applied_list,
            "object_type_count": dom_ot_cnt,
            "action_count": dom_act_cnt,
            "role_count": role_cnt,
            "model_id": state.get("model_id"),
            "title_zh": state.get("title_zh"),
            "op_count": state.get("op_count"),
            "can_undo": state.get("can_undo"),
            "blueprint_fingerprint": fp,
        }

    def _tool_custom_logic(self, actor: Actor, args: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(args, Mapping):
            raise InvariantError("arguments must be a JSON object", code="INVALID_PARAMETER")
        op = str(args.get("op") or "read").strip().lower()
        if op not in ("read", "write", "clear"):
            raise InvariantError(
                f"invalid builder_custom_logic op {op!r}; expected read|write|clear",
                code="INVALID_PARAMETER",
            )

        ws = self.service.builder_workspace
        with self._lock, self.service._lock:
            mdir = self._active_model_dir_unlocked()
            cl_rel_path = (
                str(self._jailed_custom_logic_path_unlocked(mdir).relative_to(self.ontologies_root.resolve()))
                if (mdir is not None and self.ontologies_root is not None)
                else "custom_logic.py"
            )
            if op == "read":
                cur_code = ws.get_custom_logic()
                return {
                    "ok": True,
                    "op": "read",
                    "model_id": ws.model_id,
                    "custom_logic_file": cl_rel_path,
                    "has_custom_logic": bool(cur_code),
                    "line_count": len(cur_code.splitlines()) if cur_code else 0,
                    "code": cur_code,
                }

            if op == "clear":
                summary = ws.set_custom_logic("")
                fp = self.service.get_blueprint(actor)["blueprint_fingerprint"]
                if self._sync_runtime_m0_baseline_unlocked(self.service.runtime):
                    self._mark_active_instance_aligned_unlocked(fp)
                self.service._preview_cache.clear()
                self.service._static_check_cache.clear()
                self.service._verified_action_samples = {}
                self._persist_active_model_unlocked()
                return {
                    "ok": True,
                    "op": "clear",
                    "model_id": ws.model_id,
                    "custom_logic_file": cl_rel_path,
                    **summary,
                    "blueprint_fingerprint": fp,
                }

            raw_code = args.get("code")
            if not isinstance(raw_code, str) or not raw_code.strip():
                raise InvariantError(
                    "builder_custom_logic(op='write') requires non-empty Python 'code' string",
                    code="INVALID_PARAMETER",
                )

            prev_code = ws.get_custom_logic()
            summary = ws.set_custom_logic(raw_code)

            smoke_results: list[dict[str, Any]] = []
            positive_samples: dict[str, dict[str, Any]] = {}
            raw_smoke = args.get("smoke_checks")
            isolate_all = bool(args.get("isolate_smoke_checks", False))
            if raw_smoke is not None:
                if not isinstance(raw_smoke, list):
                    ws.set_custom_logic(prev_code)
                    raise InvariantError("smoke_checks must be a list", code="INVALID_PARAMETER")
                fork_rt = self.service.runtime.fork()
                try:
                    for s_idx, chk in enumerate(raw_smoke, start=1):
                        if not isinstance(chk, Mapping):
                            raise InvariantError(
                                f"smoke_checks[{s_idx}] must be an object", code="INVALID_PARAMETER"
                            )
                        if s_idx > 1 and (isolate_all or bool(chk.get("fresh_fork", False))):
                            fork_rt.close()
                            fork_rt = self.service.runtime.fork()
                        s_act = str(chk.get("action_name") or "").strip()
                        s_params = dict(chk.get("params") or {}) if isinstance(chk.get("params"), Mapping) else {}
                        s_aid = str(chk.get("actor_id") or "").strip()
                        exp_acc = bool(chk.get("expect_accepted", True))
                        exp_code = str(chk.get("expect_error_code") or "").strip()
                        if s_aid:
                            prof = self.service._demo_profiles.get(s_aid)
                            if prof is None:
                                raise ObjectNotFoundError(f"smoke_checks[{s_idx}] actor_id {s_aid!r} not found")
                            s_actor = prof.to_actor(self.service.org_directory)
                        else:
                            s_actor = self.service.default_actor
                        try:
                            run_rec = fork_rt.submit_action(
                                f"smoke-{s_idx}-{int(time.time() * 1000)}",
                                s_act,
                                s_params,
                                s_actor,
                            )
                            actual_acc = str(run_rec.get("status") or "") == "COMMITTED"
                            actual_code = ""
                            actual_err = ""
                        except OpenOntologyError as exc_s:
                            actual_acc = False
                            actual_code = str(getattr(exc_s, "code", None) or "REJECTED")
                            actual_err = str(exc_s)
                        except Exception as exc_raw:
                            raise InvariantError(
                                f"smoke_checks[{s_idx}] ({s_act}) raised non-domain {type(exc_raw).__name__}: {exc_raw}. "
                                "Custom logic MUST reject business rule violations by importing "
                                "`from open_ontology.spec import InvariantError` and raising "
                                "`InvariantError('清晰中文原因', code='CUSTOM_CODE')` — NOT bare ValueError/RuntimeError.",
                                code="CUSTOM_LOGIC_NON_INVARIANT_ERROR",
                            ) from exc_raw
                        if actual_acc != exp_acc or (not exp_acc and exp_code and actual_code != exp_code):
                            raise InvariantError(
                                f"smoke_checks[{s_idx}] ({s_act}) mismatch: expected accepted={exp_acc}"
                                + (f" error_code={exp_code!r}" if exp_code else "")
                                + f", got accepted={actual_acc} error_code={actual_code!r} ({actual_err})",
                                code="CUSTOM_LOGIC_SMOKE_CHECK_FAILED",
                            )
                        smoke_results.append(
                            {
                                "step": s_idx,
                                "action_name": s_act,
                                "actor_id": s_actor.actor_id,
                                "accepted": actual_acc,
                                "error_code": actual_code or None,
                            }
                        )
                        if exp_acc and actual_acc and s_act and s_params:
                            positive_samples[s_act] = dict(s_params)
                except Exception:
                    ws.set_custom_logic(prev_code)
                    raise
                finally:
                    fork_rt.close()

            valid_acts = set(self.service.runtime.spec.actions)
            existing_samples = getattr(self.service, "_verified_action_samples", None)
            merged_samples: dict[str, dict[str, Any]] = (
                {
                    str(k): dict(v)
                    for k, v in existing_samples.items()
                    if str(k) in valid_acts and isinstance(v, Mapping)
                }
                if isinstance(existing_samples, Mapping)
                else {}
            )
            for k, v in positive_samples.items():
                if k in valid_acts:
                    merged_samples[k] = dict(v)
            self.service._verified_action_samples = merged_samples

            fp = self.service.get_blueprint(actor)["blueprint_fingerprint"]
            if self._sync_runtime_m0_baseline_unlocked(self.service.runtime):
                self._mark_active_instance_aligned_unlocked(fp)
            self.service._preview_cache.clear()
            self.service._static_check_cache.clear()
            self._persist_active_model_unlocked()
            return {
                "ok": True,
                "op": "write",
                "model_id": ws.model_id,
                "custom_logic_file": cl_rel_path,
                **summary,
                "smoke_results": smoke_results,
                "blueprint_fingerprint": fp,
            }

    def _tool_undo(self, actor: Actor) -> dict[str, Any]:
        undone = self.service.builder_workspace.undo()
        fp = self.service.get_blueprint(actor)["blueprint_fingerprint"]
        with self.service._lock:
            if self._sync_runtime_m0_baseline_unlocked(self.service.runtime):
                self._mark_active_instance_aligned_unlocked(fp)
            self.service._preview_cache.clear()
            self.service._verified_action_samples = {}
            self._persist_active_model_unlocked()
        state = self.service.builder_workspace.get_state()
        return {
            "ok": True,
            "undone": undone,
            **state,
            "blueprint_fingerprint": fp,
        }

    def _tool_reset(self, actor: Actor, args: Mapping[str, Any]) -> dict[str, Any]:
        if args.get("confirm") is not True:
            raise InvariantError(
                "builder_reset requires confirm=true to clear all live overlay ops",
                code="CONFIRM_REQUIRED",
            )
        cleared = self.service.builder_workspace.reset()
        fp = self.service.get_blueprint(actor)["blueprint_fingerprint"]
        with self.service._lock:
            if self._sync_runtime_m0_baseline_unlocked(self.service.runtime):
                self._mark_active_instance_aligned_unlocked(fp)
            self.service._preview_cache.clear()
            self.service._verified_action_samples = {}
            self._persist_active_model_unlocked()
        state = self.service.builder_workspace.get_state()
        return {
            "ok": True,
            "cleared_count": len(cleared),
            **state,
            "blueprint_fingerprint": fp,
        }

    def _clear_all_sandboxes_unlocked(self) -> None:
        for rec in list(self._sandboxes.values()):
            try:
                rec.fork_runtime.close()
            except Exception:
                pass
        self._sandboxes.clear()
        for sbx in list(self.service._sandboxes.values()):
            try:
                sbx.fork_runtime.close()
            except Exception:
                pass
        self.service._sandboxes.clear()
        self.service._preview_cache.clear()

    def _tool_manage_instances(self, args: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(args, Mapping):
            raise InvariantError("arguments must be a JSON object", code="INVALID_PARAMETER")
        op = str(args.get("op") or "list").strip().lower()
        if op not in ("list", "create", "switch", "clone", "reset_scratch", "remove"):
            raise InvariantError(
                f"invalid builder_manage_instances op {op!r}; expected list|create|switch|clone|reset_scratch|remove",
                code="INVALID_PARAMETER",
            )
        if op != "list" and not self.service.allow_live_builder_edit:
            raise InvariantError(
                "live builder instance management is disabled on this server",
                code=BUILDER_LIVE_EDIT_DISABLED,
            )

        with self._lock, self.service._lock:
            bp_fp = self.service.get_blueprint(self.service.default_actor)["blueprint_fingerprint"]
            mdir = self._active_model_dir_unlocked()
            now_ts = round(time.time(), 3)

            if op == "list":
                active_inst, inst_list = self._get_instances_state_unlocked(current_fp=bp_fp)
                return {
                    "ok": True,
                    "op": "list",
                    "active_instance_id": active_inst["instance_id"],
                    "active_instance": active_inst,
                    "instances": inst_list,
                }

            if mdir is not None and mdir.is_dir():
                reg = self._ensure_instances_layout_unlocked(mdir, current_fp=bp_fp)
                inst_dir = mdir / "instances"
                entries: list[dict[str, Any]] = list(reg.get("instances") or [])

                if op == "create":
                    iid = str(args.get("instance_id") or "").strip().lower()
                    if not iid or not _INSTANCE_ID_RE.match(iid):
                        raise InvariantError(
                            f"invalid instance_id {args.get('instance_id')!r}",
                            code="INVALID_PARAMETER",
                        )
                    if any(str(x.get("instance_id")) == iid for x in entries):
                        raise InvariantError(
                            f"instance {iid!r} already exists",
                            code="INVALID_PARAMETER",
                        )
                    kind = str(
                        args.get("kind") or ("scratch" if iid == "scratch" else "business")
                    ).strip()
                    if kind not in ("business", "scratch"):
                        raise InvariantError(f"invalid kind {kind!r}", code="INVALID_PARAMETER")
                    title_zh = str(
                        args.get("title_zh")
                        or ("建模演练试验库" if kind == "scratch" else iid)
                    ).strip()
                    dst_db = inst_dir / f"{iid}.db"
                    self._unlink_sqlite_files(dst_db)
                    tmp_rt = OntologyRuntime(self.service.runtime.spec, db_path=str(dst_db))
                    tmp_rt.close()
                    entries.append(
                        {
                            "instance_id": iid,
                            "title_zh": title_zh,
                            "kind": kind,
                            "aligned_fingerprint": bp_fp,
                            "created_at": now_ts,
                            "updated_at": now_ts,
                        }
                    )
                    reg["instances"] = entries
                    self._save_instances_registry_unlocked(mdir, reg)
                    active_inst, inst_list = self._get_instances_state_unlocked(current_fp=bp_fp)
                    return {
                        "ok": True,
                        "op": "create",
                        "created_instance_id": iid,
                        "active_instance_id": active_inst["instance_id"],
                        "active_instance": active_inst,
                        "instances": inst_list,
                    }

                if op == "clone":
                    iid = str(args.get("instance_id") or "scratch").strip().lower()
                    if not iid or not _INSTANCE_ID_RE.match(iid):
                        raise InvariantError(
                            f"invalid instance_id {args.get('instance_id')!r}",
                            code="INVALID_PARAMETER",
                        )
                    if iid == "main":
                        raise InvariantError(
                            "cannot overwrite protected 'main' ledger via clone",
                            code="INVALID_PARAMETER",
                        )
                    src_iid = str(args.get("source_instance_id") or "main").strip().lower()
                    if src_iid == iid:
                        raise InvariantError(
                            "source_instance_id and instance_id must differ",
                            code="INVALID_PARAMETER",
                        )
                    src_entry = next(
                        (x for x in entries if str(x.get("instance_id")) == src_iid),
                        None,
                    )
                    src_db = inst_dir / f"{src_iid}.db"
                    if src_entry is None or not src_db.is_file():
                        raise ObjectNotFoundError(f"source instance {src_iid!r} not found")
                    kind = str(
                        args.get("kind") or ("scratch" if iid == "scratch" else "business")
                    ).strip()
                    if kind not in ("business", "scratch"):
                        raise InvariantError(f"invalid kind {kind!r}", code="INVALID_PARAMETER")
                    title_zh = str(
                        args.get("title_zh")
                        or ("建模演练试验库" if iid == "scratch" else f"{src_iid} 克隆账本")
                    ).strip()
                    dst_db = inst_dir / f"{iid}.db"
                    was_active = iid == self._active_instance_id
                    spec_keep = self.service.runtime.spec
                    if was_active:
                        self._clear_all_sandboxes_unlocked()
                        try:
                            self.service.runtime.close()
                        except Exception:
                            pass
                    src_handle: sqlite3.Connection | Path = (
                        self.service.runtime.connection
                        if (src_iid == self._active_instance_id and self.service.runtime.is_open)
                        else src_db
                    )
                    self._backup_sqlite_file(src_handle, dst_db)
                    existing_dst = next(
                        (x for x in entries if str(x.get("instance_id")) == iid),
                        None,
                    )
                    src_fp = str(src_entry.get("aligned_fingerprint") or bp_fp)
                    if existing_dst is not None:
                        existing_dst["title_zh"] = title_zh
                        existing_dst["kind"] = kind
                        existing_dst["aligned_fingerprint"] = src_fp
                        existing_dst["updated_at"] = now_ts
                    else:
                        entries.append(
                            {
                                "instance_id": iid,
                                "title_zh": title_zh,
                                "kind": kind,
                                "aligned_fingerprint": src_fp,
                                "created_at": now_ts,
                                "updated_at": now_ts,
                            }
                        )
                    reg["instances"] = entries
                    self._save_instances_registry_unlocked(mdir, reg)
                    self.actor_adapters.clone_instance(mdir, src_iid, iid)
                    if was_active:
                        new_rt = OntologyRuntime(spec_keep, db_path=str(dst_db))
                        self.service.runtime = new_rt
                        self.service.builder_workspace._runtime = new_rt
                        self._sync_runtime_m0_baseline_unlocked(new_rt)
                    active_inst, inst_list = self._get_instances_state_unlocked(current_fp=bp_fp)
                    return {
                        "ok": True,
                        "op": "clone",
                        "cloned_from": src_iid,
                        "instance_id": iid,
                        "active_instance_id": active_inst["instance_id"],
                        "active_instance": active_inst,
                        "instances": inst_list,
                    }

                if op == "switch":
                    iid = str(args.get("instance_id") or "").strip().lower()
                    if not iid:
                        raise InvariantError(
                            "switch requires non-empty 'instance_id'",
                            code="INVALID_PARAMETER",
                        )
                    target_entry = next(
                        (x for x in entries if str(x.get("instance_id")) == iid),
                        None,
                    )
                    dst_db = inst_dir / f"{iid}.db"
                    if target_entry is None or not dst_db.is_file():
                        raise ObjectNotFoundError(f"instance {iid!r} not found")
                    self._clear_all_sandboxes_unlocked()
                    if iid != self._active_instance_id or not self.service.runtime.is_open:
                        old_rt = self.service.runtime
                        spec_keep = old_rt.spec
                        new_rt = OntologyRuntime(spec_keep, db_path=str(dst_db))
                        # If switching to a scratch ledger that was created before seeding main,
                        # hydrate it from main so the user never lands in a baffling empty scratch ledger.
                        if str(target_entry.get("kind") or "") == "scratch" and (inst_dir / "main.db").is_file():
                            domain_ots = [
                                cls for n, cls in spec_keep.object_types.items() if n != "WorkItem"
                            ]
                            sys_actor = Actor(actor_id="sys-check", role="system")
                            scratch_has_rows = any(
                                len(new_rt.query_objects(cls, sys_actor)) > 0 for cls in domain_ots
                            )
                            if not scratch_has_rows and domain_ots:
                                main_src: sqlite3.Connection | Path = (
                                    old_rt.connection
                                    if (self._active_instance_id == "main" and old_rt.is_open)
                                    else (inst_dir / "main.db")
                                )
                                main_probe = (
                                    old_rt
                                    if (self._active_instance_id == "main" and old_rt.is_open)
                                    else OntologyRuntime(spec_keep, db_path=str(inst_dir / "main.db"))
                                )
                                try:
                                    main_has_rows = any(
                                        len(main_probe.query_objects(cls, sys_actor)) > 0
                                        for cls in domain_ots
                                    )
                                finally:
                                    if main_probe is not old_rt:
                                        main_probe.close()
                                if main_has_rows:
                                    new_rt.close()
                                    self._backup_sqlite_file(main_src, dst_db)
                                    new_rt = OntologyRuntime(spec_keep, db_path=str(dst_db))
                        self.service.runtime = new_rt
                        self.service.builder_workspace._runtime = new_rt
                        self._active_instance_id = iid
                        self._sync_runtime_m0_baseline_unlocked(new_rt)
                        try:
                            if old_rt is not new_rt:
                                old_rt.close()
                        except Exception:
                            pass
                    reg["active_instance_id"] = iid
                    self._save_instances_registry_unlocked(mdir, reg)
                    self._persist_active_model_unlocked()
                    active_inst, inst_list = self._get_instances_state_unlocked(current_fp=bp_fp)
                    return {
                        "ok": True,
                        "op": "switch",
                        "active_instance_id": active_inst["instance_id"],
                        "active_instance": active_inst,
                        "instances": inst_list,
                    }

                if op == "reset_scratch":
                    iid = str(
                        args.get("instance_id")
                        or ("scratch" if self._active_instance_id != "scratch" else self._active_instance_id)
                    ).strip().lower()
                    target_entry = next(
                        (x for x in entries if str(x.get("instance_id")) == iid),
                        None,
                    )
                    if target_entry is None:
                        raise ObjectNotFoundError(f"instance {iid!r} not found")
                    if iid == "main" or str(target_entry.get("kind") or "") != "scratch":
                        raise InvariantError(
                            "reset_scratch is only permitted on 'scratch' instances; business ledgers are protected",
                            code="INVALID_PARAMETER",
                        )
                    dst_db = inst_dir / f"{iid}.db"
                    spec_keep = self.service.runtime.spec
                    if iid == self._active_instance_id:
                        self._clear_all_sandboxes_unlocked()
                        old_rt = self.service.runtime
                        try:
                            old_rt.close()
                        except Exception:
                            pass
                        self._unlink_sqlite_files(dst_db)
                        new_rt = OntologyRuntime(spec_keep, db_path=str(dst_db))
                        self.service.runtime = new_rt
                        self.service.builder_workspace._runtime = new_rt
                    else:
                        self._unlink_sqlite_files(dst_db)
                        tmp_rt = OntologyRuntime(spec_keep, db_path=str(dst_db))
                        tmp_rt.close()
                    target_entry["aligned_fingerprint"] = bp_fp
                    target_entry["updated_at"] = now_ts
                    self._save_instances_registry_unlocked(mdir, reg)
                    self.actor_adapters.cleanup_instance(mdir, iid)
                    active_inst, inst_list = self._get_instances_state_unlocked(current_fp=bp_fp)
                    return {
                        "ok": True,
                        "op": "reset_scratch",
                        "reset_instance_id": iid,
                        "active_instance_id": active_inst["instance_id"],
                        "active_instance": active_inst,
                        "instances": inst_list,
                    }

                iid = str(args.get("instance_id") or "").strip().lower()
                if not iid:
                    raise InvariantError("remove requires non-empty 'instance_id'", code="INVALID_PARAMETER")
                if iid == "main":
                    raise InvariantError("cannot remove default 'main' instance", code="INVALID_PARAMETER")
                target_entry = next(
                    (x for x in entries if str(x.get("instance_id")) == iid),
                    None,
                )
                if target_entry is None:
                    raise ObjectNotFoundError(f"instance {iid!r} not found")
                if iid == self._active_instance_id:
                    self._clear_all_sandboxes_unlocked()
                    old_rt = self.service.runtime
                    new_rt = OntologyRuntime(old_rt.spec, db_path=str(inst_dir / "main.db"))
                    self.service.runtime = new_rt
                    self.service.builder_workspace._runtime = new_rt
                    self._active_instance_id = "main"
                    self._sync_runtime_m0_baseline_unlocked(new_rt)
                    try:
                        old_rt.close()
                    except Exception:
                        pass
                self._unlink_sqlite_files(inst_dir / f"{iid}.db")
                self.actor_adapters.cleanup_instance(mdir, iid)
                reg["instances"] = [x for x in entries if str(x.get("instance_id")) != iid]
                reg["active_instance_id"] = self._active_instance_id
                self._save_instances_registry_unlocked(mdir, reg)
                self._persist_active_model_unlocked()
                active_inst, inst_list = self._get_instances_state_unlocked(current_fp=bp_fp)
                return {
                    "ok": True,
                    "op": "remove",
                    "removed_instance_id": iid,
                    "active_instance_id": active_inst["instance_id"],
                    "active_instance": active_inst,
                    "instances": inst_list,
                }

            # In-memory fallback when ontologies_root is None
            if "main" not in self._memory_instances:
                self._memory_instances["main"] = {
                    "instance_id": "main",
                    "title_zh": "默认主业务账本",
                    "kind": "business",
                    "aligned_fingerprint": bp_fp,
                    "runtime": self.service.runtime,
                }
            if op == "create":
                iid = str(args.get("instance_id") or "").strip().lower()
                if not iid or not _INSTANCE_ID_RE.match(iid) or iid in self._memory_instances:
                    raise InvariantError(f"invalid or duplicate instance_id {iid!r}", code="INVALID_PARAMETER")
                kind = str(args.get("kind") or ("scratch" if iid == "scratch" else "business")).strip()
                title_zh = str(args.get("title_zh") or ("建模演练试验库" if kind == "scratch" else iid)).strip()
                self._memory_instances[iid] = {
                    "instance_id": iid,
                    "title_zh": title_zh,
                    "kind": kind,
                    "aligned_fingerprint": bp_fp,
                    "runtime": OntologyRuntime(self.service.runtime.spec, db_path=":memory:"),
                }
            elif op == "clone":
                iid = str(args.get("instance_id") or "scratch").strip().lower()
                src_iid = str(args.get("source_instance_id") or "main").strip().lower()
                if not iid or not _INSTANCE_ID_RE.match(iid) or iid == "main" or iid == src_iid:
                    raise InvariantError("invalid clone instance_id", code="INVALID_PARAMETER")
                if src_iid not in self._memory_instances:
                    raise ObjectNotFoundError(f"source instance {src_iid!r} not found")
                src_rt: OntologyRuntime = self._memory_instances[src_iid]["runtime"]
                new_mem_rt = OntologyRuntime(self.service.runtime.spec, db_path=":memory:")
                src_rt._store.copy_to_sqlite(new_mem_rt._conn)
                old_rec = self._memory_instances.get(iid)
                if old_rec is not None and old_rec.get("runtime") is not None:
                    try:
                        old_rec["runtime"].close()
                    except Exception:
                        pass
                kind = str(args.get("kind") or ("scratch" if iid == "scratch" else "business")).strip()
                title_zh = str(args.get("title_zh") or ("建模演练试验库" if iid == "scratch" else iid)).strip()
                self._memory_instances[iid] = {
                    "instance_id": iid,
                    "title_zh": title_zh,
                    "kind": kind,
                    "aligned_fingerprint": bp_fp,
                    "runtime": new_mem_rt,
                }
                self.actor_adapters.clone_instance(None, src_iid, iid)
                if iid == self._active_instance_id:
                    self.service.runtime = new_mem_rt
                    self.service.builder_workspace._runtime = new_mem_rt
            elif op == "switch":
                iid = str(args.get("instance_id") or "").strip().lower()
                if iid not in self._memory_instances:
                    raise ObjectNotFoundError(f"instance {iid!r} not found")
                self._clear_all_sandboxes_unlocked()
                target_rt = self._memory_instances[iid]["runtime"]
                target_rt.spec = self.service.runtime.spec
                self._sync_runtime_m0_baseline_unlocked(target_rt)
                self.service.runtime = target_rt
                self.service.builder_workspace._runtime = target_rt
                self._active_instance_id = iid
            elif op == "reset_scratch":
                iid = str(args.get("instance_id") or "scratch").strip().lower()
                if iid not in self._memory_instances:
                    raise ObjectNotFoundError(f"instance {iid!r} not found")
                if iid == "main" or self._memory_instances[iid].get("kind") != "scratch":
                    raise InvariantError("only scratch instances can be reset", code="INVALID_PARAMETER")
                old_rt = self._memory_instances[iid]["runtime"]
                fresh_rt = OntologyRuntime(self.service.runtime.spec, db_path=":memory:")
                self._memory_instances[iid]["runtime"] = fresh_rt
                self.actor_adapters.cleanup_instance(None, iid)
                if iid == self._active_instance_id:
                    self._clear_all_sandboxes_unlocked()
                    self.service.runtime = fresh_rt
                    self.service.builder_workspace._runtime = fresh_rt
                try:
                    old_rt.close()
                except Exception:
                    pass
            elif op == "remove":
                iid = str(args.get("instance_id") or "").strip().lower()
                if iid == "main":
                    raise InvariantError("cannot remove 'main'", code="INVALID_PARAMETER")
                if iid not in self._memory_instances:
                    raise ObjectNotFoundError(f"instance {iid!r} not found")
                rem_rec = self._memory_instances.pop(iid)
                self.actor_adapters.cleanup_instance(None, iid)
                if iid == self._active_instance_id:
                    main_rt = self._memory_instances["main"]["runtime"]
                    main_rt.spec = self.service.runtime.spec
                    self.service.runtime = main_rt
                    self.service.builder_workspace._runtime = main_rt
                    self._active_instance_id = "main"
                try:
                    rem_rec["runtime"].close()
                except Exception:
                    pass

            active_inst, inst_list = self._get_instances_state_unlocked(current_fp=bp_fp)
            return {
                "ok": True,
                "op": op,
                "active_instance_id": active_inst["instance_id"],
                "active_instance": active_inst,
                "instances": inst_list,
            }

    def _migrate_single_runtime_unlocked(
        self,
        rt: OntologyRuntime,
        steps: Sequence[Mapping[str, Any]],
        *,
        dry_run: bool,
    ) -> tuple[int, int]:
        spec_now = self.service.runtime.spec
        rt.spec = spec_now
        rt._store.ensure_spec_storage(spec_now)
        rt._sync_registry()

        stage_rt = OntologyRuntime(spec_now, db_path=":memory:")
        try:
            rt._store.copy_to_sqlite(stage_rt._conn)
            staged: dict[str, dict[str, dict[str, Any]]] = {}
            orig_data: dict[str, dict[str, dict[str, Any]]] = {}
            orig_meta: dict[str, dict[str, Any]] = {}
            pk_renames: dict[tuple[str, str], str] = {}
            scanned_records = 0

            for ot_name in spec_now.object_types:
                if ot_name == "WorkItem":
                    continue
                staged[ot_name] = {}
                orig_data[ot_name] = {}
                orig_meta[ot_name] = {}
                for loaded in stage_rt.load_all(ot_name):
                    oid = str(loaded.object_id)
                    staged[ot_name][oid] = copy.deepcopy(loaded.data)
                    orig_data[ot_name][oid] = copy.deepcopy(loaded.data)
                    orig_meta[ot_name][oid] = loaded
                    scanned_records += 1

            for s_idx, step in enumerate(steps, start=1):
                if not isinstance(step, Mapping):
                    raise InvariantError(f"migration step #{s_idx} must be an object", code="INVALID_PARAMETER")
                sop = str(step.get("op") or "").strip()
                if sop not in (
                    "backfill_defaults",
                    "rename_field",
                    "map_values",
                    "cast_field",
                    "sync_from_linked",
                    "delete_field",
                ):
                    raise InvariantError(f"unsupported migration op {sop!r}", code="INVALID_PARAMETER")

                if sop == "backfill_defaults":
                    target_ot_raw = str(step.get("object_type") or "").strip()
                    explicit_f = str(step.get("field") or "").strip()
                    has_explicit_def = "default_value" in step and step.get("default_value") is not None
                    if target_ot_raw:
                        if target_ot_raw not in spec_now.object_types:
                            raise InvariantError(
                                f"unknown object_type {target_ot_raw!r}",
                                code="UNKNOWN_OBJECT_TYPE",
                            )
                        target_ots = [target_ot_raw]
                    else:
                        target_ots = [k for k in spec_now.object_types if k != "WorkItem"]
                    for ot_n in target_ots:
                        cls = spec_now.object_types[ot_n]
                        if explicit_f:
                            if explicit_f not in cls.model_fields:
                                raise InvariantError(
                                    f"unknown field {explicit_f!r} on {ot_n}",
                                    code="UNKNOWN_FIELD",
                                )
                            finfo_ex = cls.model_fields[explicit_f]
                            for row_d in staged.get(ot_n, {}).values():
                                if (
                                    explicit_f not in row_d
                                    or row_d[explicit_f] is None
                                    or row_d[explicit_f] == ""
                                ):
                                    if has_explicit_def:
                                        row_d[explicit_f] = copy.deepcopy(step["default_value"])
                                    elif not finfo_ex.is_required():
                                        row_d[explicit_f] = (
                                            finfo_ex.default_factory()
                                            if finfo_ex.default_factory is not None
                                            else copy.deepcopy(finfo_ex.default)
                                        )
                        else:
                            for row_d in staged.get(ot_n, {}).values():
                                for fname, finfo in cls.model_fields.items():
                                    if not finfo.is_required() and (
                                        fname not in row_d
                                        or (row_d[fname] is None and finfo.default is not None)
                                    ):
                                        row_d[fname] = (
                                            finfo.default_factory()
                                            if finfo.default_factory is not None
                                            else copy.deepcopy(finfo.default)
                                        )

                elif sop == "rename_field":
                    ot_n = str(step.get("object_type") or "").strip()
                    from_f = str(step.get("from_field") or step.get("old_field") or "").strip()
                    to_f = str(step.get("to_field") or step.get("new_field") or "").strip()
                    if not ot_n or not from_f or not to_f:
                        raise InvariantError(
                            "rename_field requires object_type, old_field/from_field, and new_field/to_field",
                            code="INVALID_PARAMETER",
                        )
                    cls = spec_now.object_types.get(ot_n)
                    if cls is None:
                        raise InvariantError(f"unknown object_type {ot_n!r}", code="UNKNOWN_OBJECT_TYPE")
                    if to_f not in cls.model_fields:
                        raise InvariantError(f"unknown target field {to_f!r} on {ot_n}", code="UNKNOWN_FIELD")
                    for row_d in staged.get(ot_n, {}).values():
                        if from_f in row_d:
                            moved_v = row_d.pop(from_f)
                            row_d[to_f] = moved_v

                elif sop == "map_values":
                    ot_n = str(step.get("object_type") or "").strip()
                    fld = str(step.get("field") or "").strip()
                    mapping = step.get("mapping")
                    if not ot_n or not fld or not isinstance(mapping, Mapping):
                        raise InvariantError(
                            "map_values requires object_type, field, and mapping object",
                            code="INVALID_PARAMETER",
                        )
                    cls = spec_now.object_types.get(ot_n)
                    if cls is None:
                        raise InvariantError(f"unknown object_type {ot_n!r}", code="UNKNOWN_OBJECT_TYPE")
                    if fld not in cls.model_fields:
                        raise InvariantError(f"unknown field {fld!r} on {ot_n}", code="UNKNOWN_FIELD")
                    has_def = "default_value" in step and step.get("default_value") is not None
                    pk_name_mv = cls.primary_key_name()
                    if fld == pk_name_mv:
                        rekeyed: dict[str, dict[str, Any]] = {}
                        for cur_oid, row_d in list(staged.get(ot_n, {}).items()):
                            cur_v = row_d.get(fld, cur_oid)
                            new_val = cur_v
                            if not isinstance(cur_v, (list, dict)) and cur_v in mapping:
                                new_val = copy.deepcopy(mapping[cur_v])
                            elif cur_v is not None and str(cur_v) in mapping:
                                new_val = copy.deepcopy(mapping[str(cur_v)])
                            elif has_def:
                                new_val = copy.deepcopy(step["default_value"])
                            new_oid = str(new_val if new_val is not None else "").strip()
                            if not new_oid:
                                raise InvariantError(
                                    f"map_values produced empty primary key on {ot_n}:{cur_oid}",
                                    code="MIGRATION_VALIDATION_FAILED",
                                )
                            if new_oid in rekeyed:
                                raise InvariantError(
                                    f"map_values produced duplicate primary key {ot_n}:{new_oid}",
                                    code="MIGRATION_VALIDATION_FAILED",
                                )
                            row_d[fld] = new_oid
                            rekeyed[new_oid] = row_d
                            orig_oid = pk_renames.pop((ot_n, cur_oid), cur_oid)
                            if new_oid != orig_oid:
                                pk_renames[(ot_n, new_oid)] = orig_oid
                        staged[ot_n] = rekeyed
                    else:
                        for row_d in staged.get(ot_n, {}).values():
                            cur_v = row_d.get(fld)
                            if not isinstance(cur_v, (list, dict)) and cur_v in mapping:
                                row_d[fld] = copy.deepcopy(mapping[cur_v])
                            elif cur_v is not None and str(cur_v) in mapping:
                                row_d[fld] = copy.deepcopy(mapping[str(cur_v)])
                            elif has_def:
                                row_d[fld] = copy.deepcopy(step["default_value"])

                elif sop == "cast_field":
                    ot_n = str(step.get("object_type") or "").strip()
                    fld = str(step.get("field") or "").strip()
                    ttype = str(step.get("target_type") or "").strip()
                    if not ot_n or not fld or ttype not in ("str", "int", "float", "bool"):
                        raise InvariantError(
                            "cast_field requires object_type, field, and target_type in str|int|float|bool",
                            code="INVALID_PARAMETER",
                        )
                    cls = spec_now.object_types.get(ot_n)
                    if cls is None:
                        raise InvariantError(f"unknown object_type {ot_n!r}", code="UNKNOWN_OBJECT_TYPE")
                    if fld not in cls.model_fields:
                        raise InvariantError(f"unknown field {fld!r} on {ot_n}", code="UNKNOWN_FIELD")
                    for oid, row_d in staged.get(ot_n, {}).items():
                        if fld not in row_d or row_d[fld] is None:
                            continue
                        raw_v = row_d[fld]
                        try:
                            if ttype == "str":
                                row_d[fld] = str(raw_v)
                            elif ttype == "int":
                                if isinstance(raw_v, bool):
                                    row_d[fld] = int(raw_v)
                                else:
                                    row_d[fld] = int(float(raw_v))
                            elif ttype == "float":
                                row_d[fld] = float(raw_v)
                            else:
                                if isinstance(raw_v, str):
                                    s_low = raw_v.strip().lower()
                                    if s_low in ("true", "1", "yes", "on"):
                                        row_d[fld] = True
                                    elif s_low in ("false", "0", "no", "off", ""):
                                        row_d[fld] = False
                                    else:
                                        raise ValueError(f"cannot cast {raw_v!r} to bool")
                                else:
                                    row_d[fld] = bool(raw_v)
                        except (ValueError, TypeError) as exc:
                            raise InvariantError(
                                f"cast_field failed on {ot_n}:{oid}.{fld}={raw_v!r}: {exc}",
                                code="MIGRATION_VALIDATION_FAILED",
                            ) from exc

                elif sop == "sync_from_linked":
                    tgt_ot = str(step.get("object_type") or "").strip()
                    src_ot = str(step.get("source_object_type") or "").strip()
                    link_f = str(step.get("link_field") or "").strip()
                    tgt_f = str(step.get("target_field") or "").strip()
                    if not tgt_ot or not src_ot or not link_f or not tgt_f:
                        raise InvariantError(
                            "sync_from_linked requires object_type, source_object_type, link_field, and target_field",
                            code="INVALID_PARAMETER",
                        )
                    tgt_cls = spec_now.object_types.get(tgt_ot)
                    src_cls = spec_now.object_types.get(src_ot)
                    if tgt_cls is None or src_cls is None:
                        raise InvariantError(
                            f"unknown object_type in sync_from_linked ({tgt_ot!r} / {src_ot!r})",
                            code="UNKNOWN_OBJECT_TYPE",
                        )
                    if tgt_f not in tgt_cls.model_fields:
                        raise InvariantError(
                            f"unknown target_field {tgt_f!r} on {tgt_ot}",
                            code="UNKNOWN_FIELD",
                        )
                    src_val_field = str(step.get("source_field") or "").strip()
                    if src_val_field and src_val_field not in src_cls.model_fields:
                        raise InvariantError(
                            f"unknown source_field {src_val_field!r} on {src_ot}",
                            code="UNKNOWN_FIELD",
                        )
                    if not src_val_field and "set_value" not in step:
                        raise InvariantError(
                            "sync_from_linked requires either 'set_value' or 'source_field'",
                            code="INVALID_PARAMETER",
                        )
                    when_f = str(step.get("when_source_field") or "").strip()
                    when_in_raw = step.get("when_source_in")
                    when_in: list[Any] | None = (
                        list(when_in_raw) if isinstance(when_in_raw, (list, tuple)) else None
                    )
                    if when_f and when_f not in src_cls.model_fields:
                        raise InvariantError(
                            f"unknown when_source_field {when_f!r} on {src_ot}",
                            code="UNKNOWN_FIELD",
                        )

                    def _src_matches(s_row: Mapping[str, Any]) -> bool:
                        if not when_f:
                            return True
                        if when_in is None:
                            return bool(s_row.get(when_f))
                        return s_row.get(when_f) in when_in

                    def _extract_ids(raw_ref: Any) -> list[str]:
                        if isinstance(raw_ref, (list, tuple)):
                            return [str(x).strip() for x in raw_ref if str(x).strip()]
                        s_val = str(raw_ref or "").strip()
                        return [s_val] if s_val else []

                    rev_meta = (
                        extract_object_property_meta(src_cls.model_fields[link_f])
                        if link_f in src_cls.model_fields
                        else None
                    )
                    fwd_meta = (
                        extract_object_property_meta(tgt_cls.model_fields[link_f])
                        if link_f in tgt_cls.model_fields
                        else None
                    )
                    if rev_meta is not None and rev_meta[0] == tgt_ot:
                        for s_row in staged.get(src_ot, {}).values():
                            if not _src_matches(s_row):
                                continue
                            val_to_set = (
                                copy.deepcopy(s_row.get(src_val_field))
                                if src_val_field
                                else copy.deepcopy(step.get("set_value"))
                            )
                            for ref_tid in _extract_ids(s_row.get(link_f)):
                                if ref_tid in staged.get(tgt_ot, {}):
                                    staged[tgt_ot][ref_tid][tgt_f] = val_to_set
                    elif fwd_meta is not None and fwd_meta[0] == src_ot:
                        for t_row in staged.get(tgt_ot, {}).values():
                            for ref_sid in _extract_ids(t_row.get(link_f)):
                                s_row_cand = staged.get(src_ot, {}).get(ref_sid)
                                if s_row_cand is not None and _src_matches(s_row_cand):
                                    t_row[tgt_f] = (
                                        copy.deepcopy(s_row_cand.get(src_val_field))
                                        if src_val_field
                                        else copy.deepcopy(step.get("set_value"))
                                    )
                                    break
                    else:
                        raise InvariantError(
                            f"link_field {link_f!r} does not connect {src_ot} and {tgt_ot}",
                            code="UNKNOWN_FIELD",
                        )

                elif sop == "delete_field":
                    ot_n = str(step.get("object_type") or "").strip()
                    fld = str(step.get("field") or "").strip()
                    if not ot_n or not fld:
                        raise InvariantError(
                            "delete_field requires object_type and field",
                            code="INVALID_PARAMETER",
                        )
                    cls = spec_now.object_types.get(ot_n)
                    if cls is None:
                        raise InvariantError(f"unknown object_type {ot_n!r}", code="UNKNOWN_OBJECT_TYPE")
                    if fld == cls.primary_key_name():
                        raise InvariantError("cannot delete primary key field", code="INVALID_PARAMETER")
                    for row_d in staged.get(ot_n, {}).values():
                        row_d.pop(fld, None)

            # Remove old pre-rename primary-key rows from staging DB so FK & invariant checks see only migrated keys
            if pk_renames:
                with stage_rt._write_gate() as sconn:
                    for (r_ot, _r_new_oid), r_orig_oid in pk_renames.items():
                        sconn.execute(
                            "DELETE FROM ontology_objects WHERE object_type = ? AND object_id = ?",
                            (r_ot, r_orig_oid),
                        )
                        sconn.execute(
                            "DELETE FROM ontology_overlay WHERE object_type = ? AND object_id = ?",
                            (r_ot, r_orig_oid),
                        )
                        sconn.execute(
                            "DELETE FROM ontology_links WHERE (source_type = ? AND source_id = ?) OR (target_type = ? AND target_id = ?)",
                            (r_ot, r_orig_oid, r_ot, r_orig_oid),
                        )

            # Full post-migration M1 validation on staging runtime
            validated_changes: list[tuple[str, str, str, Any, Any]] = []
            for ot_name, cls in spec_now.object_types.items():
                if ot_name == "WorkItem":
                    continue
                ot_def = spec_now.get_object_type_def(ot_name)
                non_neg_set = frozenset(ot_def.non_negative_fields)
                trans_map = dict(ot_def.transitions)
                status_field = (
                    str(ot_def.status_field or "status") if trans_map else None
                )
                link_fields = [
                    (fn, meta[0], meta[1])
                    for fn, finfo in cls.model_fields.items()
                    if (meta := extract_object_property_meta(finfo)) is not None
                ]
                for oid, row_d in staged.get(ot_name, {}).items():
                    for fn in non_neg_set:
                        v_num = row_d.get(fn)
                        if isinstance(v_num, (int, float)) and not isinstance(v_num, bool) and v_num < 0:
                            raise InvariantError(
                                f"migration violated non-negative field {ot_name}:{oid}.{fn}={v_num}",
                                code="MIGRATION_VALIDATION_FAILED",
                            )
                    try:
                        obj = cls.model_validate(row_d)
                    except ValidationError as exc:
                        raise InvariantError(
                            f"migration schema validation failed on {ot_name}:{oid}: {exc}",
                            code="MIGRATION_VALIDATION_FAILED",
                        ) from exc
                    if status_field is not None:
                        st_val = str(getattr(obj, status_field, "") or "")
                        if st_val not in trans_map:
                            raise InvariantError(
                                f"migration produced invalid status {st_val!r} on {ot_name}:{oid}; allowed={list(trans_map)!r}",
                                code="MIGRATION_VALIDATION_FAILED",
                            )
                    for fn, target_ot, is_mult in link_fields:
                        raw_ref = getattr(obj, fn, None)
                        if is_mult and isinstance(raw_ref, (list, tuple)):
                            tids = [str(x).strip() for x in raw_ref if str(x).strip()]
                        else:
                            sref = str(raw_ref or "").strip()
                            tids = [sref] if sref else []
                        for tid in tids:
                            exists_in_stage = (
                                tid in staged.get(target_ot, {})
                                or stage_rt.load_object(target_ot, tid) is not None
                            )
                            if not exists_in_stage:
                                raise InvariantError(
                                    f"migration produced dangling link {ot_name}:{oid}.{fn} -> {target_ot}:{tid}",
                                    code="MIGRATION_VALIDATION_FAILED",
                                )
                    stage_rt.put_object(obj)
                    orig_oid = pk_renames.get((ot_name, oid), oid)
                    new_props = obj.to_properties()
                    old_loaded = orig_meta[ot_name][orig_oid]
                    if (
                        oid != orig_oid
                        or new_props != orig_data[ot_name][orig_oid]
                        or list(obj.security_tags()) != list(old_loaded.security_tags)
                        or obj.title_value() != old_loaded.title
                    ):
                        validated_changes.append((ot_name, orig_oid, oid, cls, obj))

            try:
                stage_rt.check_invariants()
            except OpenOntologyError as exc:
                raise InvariantError(
                    f"migration failed global invariant check: {exc}",
                    code="MIGRATION_VALIDATION_FAILED",
                ) from exc

            updated_records = len(validated_changes)
            if not dry_run and validated_changes:
                renamed_changes = [c for c in validated_changes if c[1] != c[2]]
                in_place_changes = [c for c in validated_changes if c[1] == c[2]]
                with rt._write_gate() as conn:
                    now_iso = rt._utcnow()
                    for ot_name, orig_oid, _new_oid, _cls, _obj in renamed_changes:
                        old_ver = int(orig_meta[ot_name][orig_oid].version)
                        del_cur = conn.execute(
                            "DELETE FROM ontology_objects WHERE object_type = ? AND object_id = ? AND version = ?",
                            (ot_name, orig_oid, old_ver),
                        )
                        if int(getattr(del_cur, "rowcount", 0)) != 1:
                            raise InvariantError(
                                f"concurrent modification detected on {ot_name}:{orig_oid} during migration",
                                code="MIGRATION_VALIDATION_FAILED",
                            )
                        conn.execute(
                            "DELETE FROM ontology_overlay WHERE object_type = ? AND object_id = ?",
                            (ot_name, orig_oid),
                        )
                        conn.execute(
                            "DELETE FROM ontology_links WHERE (source_type = ? AND source_id = ?) OR (target_type = ? AND target_id = ?)",
                            (ot_name, orig_oid, ot_name, orig_oid),
                        )
                    for ot_name, _orig_oid, new_oid, _cls, obj in renamed_changes:
                        new_props = obj.to_properties()
                        new_tags = obj.security_tags()
                        new_title = obj.title_value()
                        chash = hashlib.sha256(
                            json.dumps(
                                new_props,
                                ensure_ascii=False,
                                sort_keys=True,
                                separators=(",", ":"),
                            ).encode("utf-8")
                        ).hexdigest()
                        rt._store.insert_object(
                            conn,
                            object_type=ot_name,
                            object_id=new_oid,
                            title=new_title,
                            properties=new_props,
                            security_tags=new_tags,
                            content_hash=chash,
                            updated_at=now_iso,
                        )
                    for ot_name, orig_oid, new_oid, _cls, obj in in_place_changes:
                        new_props = obj.to_properties()
                        new_tags = obj.security_tags()
                        new_title = obj.title_value()
                        chash = hashlib.sha256(
                            json.dumps(
                                new_props,
                                ensure_ascii=False,
                                sort_keys=True,
                                separators=(",", ":"),
                            ).encode("utf-8")
                        ).hexdigest()
                        old_ver = int(orig_meta[ot_name][orig_oid].version)
                        rc = rt._store.update_object_occ(
                            conn,
                            object_type=ot_name,
                            object_id=orig_oid,
                            expected_version=old_ver,
                            title=new_title,
                            properties=new_props,
                            security_tags=new_tags,
                            content_hash=chash,
                            updated_at=now_iso,
                        )
                        if rc != 1:
                            raise InvariantError(
                                f"concurrent modification detected on {ot_name}:{orig_oid} during migration",
                                code="MIGRATION_VALIDATION_FAILED",
                            )
                    for ot_name, _orig_oid, new_oid, cls, obj in validated_changes:
                        new_props = obj.to_properties()
                        rt._sync_overlay(conn, ot_name, new_oid, new_props)
                        rt._sync_object_property_links(conn, cls, new_oid, new_props)
            return scanned_records, updated_records
        finally:
            stage_rt.close()

    def _tool_migrate_m0(self, actor: Actor, args: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(args, Mapping):
            raise InvariantError("arguments must be a JSON object", code="INVALID_PARAMETER")
        raw_steps = args.get("steps")
        if not isinstance(raw_steps, list) or len(raw_steps) == 0:
            raise InvariantError("builder_migrate_m0 requires a non-empty 'steps' list", code="INVALID_PARAMETER")
        dry_run = bool(args.get("dry_run", False))

        with self._lock, self.service._lock:
            bp_fp = self.service.get_blueprint(actor)["blueprint_fingerprint"]
            mdir = self._active_model_dir_unlocked()
            raw_iids = args.get("instance_ids")
            if raw_iids is None:
                req_iids = [self._active_instance_id]
            elif isinstance(raw_iids, list) and len(raw_iids) > 0:
                req_iids = [str(x).strip().lower() for x in raw_iids if str(x).strip()]
            else:
                raise InvariantError("instance_ids must be a non-empty list of strings", code="INVALID_PARAMETER")

            total_scanned = 0
            total_updated = 0
            migrated_ids: list[str] = []
            per_instance: list[dict[str, Any]] = []

            if mdir is not None and mdir.is_dir():
                reg = self._ensure_instances_layout_unlocked(mdir, current_fp=bp_fp)
                inst_dir = mdir / "instances"
                entries = list(reg.get("instances") or [])
                all_known = [str(x.get("instance_id")) for x in entries if x.get("instance_id")]
                target_iids = all_known if "*" in req_iids else list(dict.fromkeys(req_iids))
                for iid in target_iids:
                    if iid not in all_known or not (inst_dir / f"{iid}.db").is_file():
                        raise ObjectNotFoundError(f"instance {iid!r} not found")
                for iid in target_iids:
                    if iid == self._active_instance_id:
                        sc, up = self._migrate_single_runtime_unlocked(
                            self.service.runtime, raw_steps, dry_run=dry_run
                        )
                    else:
                        tmp_rt = OntologyRuntime(
                            self.service.runtime.spec,
                            db_path=str(inst_dir / f"{iid}.db"),
                        )
                        try:
                            sc, up = self._migrate_single_runtime_unlocked(
                                tmp_rt, raw_steps, dry_run=dry_run
                            )
                        finally:
                            tmp_rt.close()
                    total_scanned += sc
                    total_updated += up
                    migrated_ids.append(iid)
                    per_instance.append(
                        {"instance_id": iid, "scanned_records": sc, "updated_records": up}
                    )
                if not dry_run:
                    now_ts = round(time.time(), 3)
                    for item in entries:
                        if str(item.get("instance_id")) in migrated_ids:
                            item["aligned_fingerprint"] = bp_fp
                            item["updated_at"] = now_ts
                    reg["instances"] = entries
                    self._save_instances_registry_unlocked(mdir, reg)
                    self.service._preview_cache.clear()
                    self._persist_active_model_unlocked()
            else:
                if "main" not in self._memory_instances:
                    self._memory_instances["main"] = {
                        "instance_id": "main",
                        "title_zh": "默认主业务账本",
                        "kind": "business",
                        "aligned_fingerprint": bp_fp,
                        "runtime": self.service.runtime,
                    }
                all_mem = list(self._memory_instances.keys())
                target_iids = all_mem if "*" in req_iids else list(dict.fromkeys(req_iids))
                for iid in target_iids:
                    if iid not in self._memory_instances:
                        raise ObjectNotFoundError(f"instance {iid!r} not found")
                for iid in target_iids:
                    rt_m = self._memory_instances[iid]["runtime"]
                    sc, up = self._migrate_single_runtime_unlocked(
                        rt_m, raw_steps, dry_run=dry_run
                    )
                    total_scanned += sc
                    total_updated += up
                    migrated_ids.append(iid)
                    per_instance.append(
                        {"instance_id": iid, "scanned_records": sc, "updated_records": up}
                    )
                    if not dry_run:
                        self._memory_instances[iid]["aligned_fingerprint"] = bp_fp
                if not dry_run:
                    self.service._preview_cache.clear()

            return {
                "ok": True,
                "dry_run": dry_run,
                "migrated_instances": migrated_ids,
                "scanned_records": total_scanned,
                "updated_records": total_updated,
                "per_instance": per_instance,
                "blueprint_fingerprint": bp_fp,
            }

    @staticmethod
    def _format_linked_effect_summary_zh(
        eff: Mapping[str, Any],
        ot_by_name: Mapping[str, Mapping[str, Any]],
        field_labels: Mapping[str, str],
        field_overrides: Mapping[str, str],
        status_labels: Mapping[str, str],
        primary_ot: str,
    ) -> str:
        ekind = str(eff.get("kind") or "")
        tot = str(eff.get("target_object_type") or "")
        tgt_lbl = str(
            (ot_by_name.get(tot) or {}).get("display_label")
            or tot
            or eff.get("link_field")
            or ""
        )
        if ekind == "transition_linked":
            to_st = str(eff.get("to_status") or "")
            to_zh = str(status_labels.get(to_st) or to_st)
            return f"联动「{tgt_lbl}」→ {to_zh}"
        if ekind == "adjust_linked_number":
            tf = str(eff.get("target_field") or "")
            tf_lbl = str(field_overrides.get(f"{tot}.{tf}") or field_labels.get(tf) or tf)
            mode = str(eff.get("mode") or "decrement")
            mode_zh = {"decrement": "扣减", "increment": "增加", "set": "设为"}.get(mode, mode)
            af = str(eff.get("amount_field") or "")
            if af:
                af_lbl = str(
                    field_overrides.get(f"{primary_ot}.{af}") or field_labels.get(af) or af
                )
                return f"联动{mode_zh}「{tgt_lbl}·{tf_lbl}」（按{af_lbl}）"
            cval = eff.get("constant_value")
            return f"联动{mode_zh}「{tgt_lbl}·{tf_lbl}」（{cval}）"
        return str(eff.get("message") or ekind)

    @staticmethod
    def _format_guard_summary_zh(
        guard: Mapping[str, Any],
        field_labels: Mapping[str, str],
        role_labels: Mapping[str, str],
        status_labels: Mapping[str, str],
        allowed_roles: Sequence[str] = (),
    ) -> str:
        gkind = str(guard.get("kind") or "")
        op_zh = {"le": "不超过 ", "lt": "小于 ", "ge": "至少 ", "gt": "大于 ", "eq": "等于 ", "ne": "不等于 "}
        if gkind == "field_threshold":
            fld = str(guard.get("field") or "")
            flbl = str(field_labels.get(fld) or fld)
            raw_op = str(guard.get("op") or "le")
            raw_val = guard.get("value")
            val = (
                int(raw_val)
                if isinstance(raw_val, float)
                and not isinstance(raw_val, bool)
                and math.isfinite(raw_val)
                and raw_val.is_integer()
                else raw_val
            )
            allowed_set = {str(r) for r in (allowed_roles or ()) if str(r)}
            byp = [
                str(role_labels.get(str(r), str(r)))
                for r in (guard.get("bypass_roles") or ())
                if str(r) != "admin" and (not allowed_set or str(r) in allowed_set)
            ]
            byp_who = "/".join(byp)
            unit_suffix = (
                " 元"
                if any(tok in flbl for tok in ("金额", "费用", "报价", "总额", "合计", "单价", "价格", "货款", "定金", "押金", "实收", "应收", "预估费", "工时费"))
                and "元" not in flbl
                else ""
            )
            # Plain human Chinese phrasing for common approval threshold and positive-amount guards
            if raw_op == "le" and byp_who:
                return f"{flbl}超过 {val}{unit_suffix} 须由{byp_who}办理"
            if raw_op == "lt" and byp_who:
                return f"{flbl}达到 {val}{unit_suffix} 及以上须由{byp_who}办理"
            if (raw_op == "gt" and val == 0) or (raw_op == "ge" and isinstance(val, (int, float)) and 0 < float(val) <= 0.1):
                return f"{flbl}须大于 0（特殊情况可由{byp_who}放行）" if byp_who else f"{flbl}须大于 0"
            if raw_op == "ge" and byp_who:
                return f"{flbl}低于 {val}{unit_suffix} 须由{byp_who}办理"
            if raw_op == "gt" and byp_who:
                return f"{flbl}不超过 {val}{unit_suffix} 须由{byp_who}办理"
            if raw_op == "le":
                return f"{flbl}不能超过 {val}{unit_suffix}"
            op_txt = op_zh.get(raw_op, "不超过 ")
            byp_txt = f"（特殊情况可由{byp_who}放行）" if byp_who else ""
            return f"{flbl}{op_txt}{val}{unit_suffix}{byp_txt}"
        if gkind == "linked_status":
            lfld = str(guard.get("link_field") or "")
            llbl = str(field_labels.get(lfld) or lfld)
            rsts = [str(status_labels.get(str(s), str(s))) for s in (guard.get("required_statuses") or ())]
            return f"关联{llbl}须处于「{'/'.join(rsts)}」"
        if gkind == "field_non_empty":
            fld = str(guard.get("field") or "")
            flbl = str(field_labels.get(fld) or fld)
            return f"必须填写「{flbl}」"
        return str(guard.get("message") or gkind)

    def _build_studio_snapshot(
        self,
        actor: Actor,
        *,
        actor_id_override: str | None = None,
        base_url: str | None = None,
    ) -> dict[str, Any]:
        bp = self.service.get_blueprint(actor)
        health = self.service.run_static_check(actor, force_refresh=False)
        ops = self.service.builder_workspace.list_ops()
        merged_disp = self.service._merged_display()
        status_labels = dict(merged_disp.get("statuses") or {})
        field_labels = dict(merged_disp.get("fields") or {})
        field_overrides = dict(merged_disp.get("field_overrides") or {})
        vt_labels_map = dict(merged_disp.get("value_types") or {})
        obj_labels_map = dict(merged_disp.get("objects") or {})
        role_label_map: dict[str, str] = {
            str(r.get("name") or ""): str(r.get("display_label") or r.get("name") or "")
            for r in (bp.get("roles") or ())
        }

        op_by_action: dict[str, dict[str, Any]] = {}
        for op in ops:
            k = str(op.get("op") or "")
            if k in ("add_create_action", "add_update_action", "add_transition_action"):
                aname = str(op.get("action_name") or "")
                if aname:
                    op_by_action[aname] = op
            elif k == "add_field" and op.get("generated_action"):
                op_by_action[str(op["generated_action"])] = op

        raw_ots = list(bp.get("object_types") or ())
        has_domain_ots = any(str(o.get("name") or "") != "WorkItem" for o in raw_ots)
        enriched_ots: list[dict[str, Any]] = []
        ot_by_name: dict[str, dict[str, Any]] = {}
        for ot in raw_ots:
            ot_name = str(ot.get("name") or "")
            if has_domain_ots and ot_name == "WorkItem":
                continue
            tdef = self.service.runtime.spec.get_object_type_def(ot_name) if ot_name in self.service.runtime.spec.object_types else None
            cls = tdef.model_cls if tdef is not None else None
            sec_fields = list(tdef.security_tag_fields) if tdef is not None else []
            agg_root = bool(tdef.aggregate_root) if tdef is not None else False
            f_list: list[dict[str, Any]] = []
            for fld in self._enrich_object_fields(ot):
                allowed_raw = fld.get("masked_allowed_roles") or []
                allowed_zh = [role_label_map.get(str(r), str(r)) for r in allowed_raw]
                fname = fld["name"]
                link_target: str | None = None
                link_multiple = False
                link_composition = False
                is_actor_ref = False
                actor_role: str | None = None
                value_type: str | None = fld.get("value_type")
                value_multiple = bool(fld.get("multiple", False))
                fld_required = bool(fld.get("required", False))
                if cls is not None and fname in cls.model_fields:
                    finfo_ot = cls.model_fields[fname]
                    fld_required = bool(finfo_ot.is_required())
                    op_details = extract_object_property_details(finfo_ot)
                    if op_details is not None:
                        link_target = op_details.range
                        link_multiple = bool(op_details.multiple)
                        link_composition = bool(op_details.composition)
                    else:
                        is_actor_ref, actor_role = extract_actor_ref_meta(finfo_ot)
                        if not is_actor_ref:
                            vt_meta = extract_value_object_meta(finfo_ot)
                            if vt_meta is not None:
                                value_type = vt_meta[0].__name__
                                value_multiple = bool(vt_meta[1])
                value_type_label = (
                    str(vt_labels_map.get(value_type) or obj_labels_map.get(value_type) or value_type)
                    if value_type
                    else None
                )
                f_list.append(
                    {
                        **fld,
                        "required": fld_required,
                        "masked_allowed_labels": allowed_zh,
                        "link_target": link_target,
                        "link_multiple": link_multiple,
                        "link_composition": link_composition,
                        "is_actor_ref": is_actor_ref,
                        "actor_role": actor_role,
                        "value_type": value_type,
                        "value_type_label": value_type_label,
                        "value_multiple": value_multiple,
                    }
                )
            ot_dict = {
                "name": ot_name,
                "display_label": str(ot.get("display_label") or ot_name),
                "primary_key": str(ot.get("primary_key") or "id"),
                "extends": ot.get("extends"),
                "superclasses": list(ot.get("superclasses") or ()),
                "archetype": ot.get("archetype"),
                "archetype_label": str(ot.get("archetype_label") or ""),
                "append_only": bool(ot.get("append_only", False)),
                "title_field": ot.get("title_field"),
                "status_field": ot.get("status_field"),
                "initial_statuses": list(ot.get("initial_statuses") or ()),
                "transitions": dict(ot.get("transitions") or {}),
                "terminal_statuses": list(ot.get("terminal_statuses") or ()),
                "aggregate_root": agg_root,
                "security_tag_fields": sec_fields,
                "record_count": len(self.service.runtime.load_all(ot_name)),
                "fields": f_list,
            }
            enriched_ots.append(ot_dict)
            ot_by_name[ot_name] = ot_dict

        for ot_dict in enriched_ots:
            oname = ot_dict["name"]
            ot_dict["child_details"] = [
                {
                    "child_object_type": str(l["source"]),
                    "child_display_label": ot_by_name[l["source"]]["display_label"]
                    if l["source"] in ot_by_name
                    else str(l["source"]),
                    "child_field_name": str(l["field"]),
                    "display_label": str(l.get("display_label") or l["field"]),
                    "required": bool(l.get("required", True)),
                }
                for l in (bp.get("links") or ())
                if l.get("target") == oname and l.get("source") != "WorkItem" and bool(l.get("composition"))
            ]

        enriched_actions: list[dict[str, Any]] = []
        for a in bp.get("actions") or ():
            aname = str(a.get("name") or "")
            touched = list(a.get("touched_object_types") or ())
            primary_ot = touched[0] if touched else ""
            op_meta_rec = op_by_action.get(aname)
            akind = "custom"
            from_sts: list[str] = []
            allowed_sts: list[str] = []
            to_st: str | None = None
            init_st: str | None = None
            wfields: list[str] = []
            guards_out: list[dict[str, Any]] = []
            linked_effects_out: list[dict[str, Any]] = []
            if "WorkItem" in touched:
                if has_domain_ots:
                    continue
                akind = "work_item"
            elif op_meta_rec is not None:
                op_t = str(op_meta_rec.get("op") or "")
                if op_t == "add_create_action":
                    akind = "create"
                    init_st = op_meta_rec.get("initial_status")
                elif op_t in ("add_transition_action", "add_update_action"):
                    if op_t == "add_transition_action":
                        akind = "transition"
                        from_sts = list(op_meta_rec.get("from_statuses") or ())
                        to_st = str(op_meta_rec.get("to_status") or "") or None
                    else:
                        akind = "update"
                        allowed_sts = list(op_meta_rec.get("allowed_statuses") or ())
                    wfields = [
                        str(w.get("name") if isinstance(w, Mapping) else w)
                        for w in (op_meta_rec.get("write_fields") or ())
                    ]
                elif op_t == "add_field":
                    akind = "update"
                    wfields = [str(op_meta_rec.get("field_name") or "")]
                if op_t in ("add_create_action", "add_transition_action", "add_update_action"):
                    ot_fmap = {
                        **field_labels,
                        **{
                            k.split(".", 1)[1]: v
                            for k, v in field_overrides.items()
                            if k.startswith(f"{primary_ot}.")
                        },
                    }
                    for g in op_meta_rec.get("guards") or ():
                        if isinstance(g, Mapping):
                            guards_out.append(
                                {
                                    **dict(g),
                                    "summary_zh": self._format_guard_summary_zh(
                                        g,
                                        ot_fmap,
                                        role_label_map,
                                        status_labels,
                                        allowed_roles=list(a.get("allowed_roles") or ()),
                                    ),
                                }
                            )
                    for le in op_meta_rec.get("linked_effects") or ():
                        if isinstance(le, Mapping):
                            tot_le = str(le.get("target_object_type") or "")
                            linked_effects_out.append(
                                {
                                    **dict(le),
                                    "target_object_label": str(
                                        (ot_by_name.get(tot_le) or {}).get("display_label")
                                        or tot_le
                                    ),
                                    "summary_zh": self._format_linked_effect_summary_zh(
                                        le,
                                        ot_by_name,
                                        field_labels,
                                        field_overrides,
                                        status_labels,
                                        primary_ot,
                                    ),
                                }
                            )
            else:
                adef_live = self.service.runtime.spec.actions.get(aname)
                if adef_live is not None:
                    ef_live = self.service.runtime.spec.edit_functions.get(adef_live.edit_function)
                    if ef_live is not None and ef_live.handler is not None:
                        h_from = getattr(ef_live.handler, "__from_statuses__", None)
                        h_to = getattr(ef_live.handler, "__to_status__", None)
                        if h_from and h_to:
                            akind = "transition"
                            from_sts = [str(s) for s in h_from if str(s)]
                            to_st = str(h_to)

            # Surface custom Python preconditions (registered via ov.add_precondition / custom_logic.py)
            spec_adef_pre = self.service.runtime.spec.actions.get(aname)
            if spec_adef_pre is not None:
                seen_guard_texts = {
                    str(g.get("summary_zh") or g.get("message") or "").strip()
                    for g in guards_out
                }
                for crit in getattr(spec_adef_pre, "submission_criteria", ()) or ():
                    if isinstance(crit, Mapping):
                        c_desc = str(crit.get("summary_zh") or crit.get("message") or "").strip()
                    else:
                        c_desc = str(crit or "").strip()
                    if not c_desc:
                        continue
                    first_line = c_desc.splitlines()[0].strip()
                    if first_line and first_line not in seen_guard_texts:
                        seen_guard_texts.add(first_line)
                        guards_out.append(
                            {
                                "kind": "custom_precondition",
                                "message": first_line,
                                "summary_zh": first_line,
                            }
                        )
                for prec in getattr(spec_adef_pre, "preconditions", ()) or ():
                    p_desc = str(
                        getattr(prec, "description", "")
                        or getattr(prec, "message", "")
                        or (getattr(prec, "predicate", None).__doc__ or "")
                        or ""
                    ).strip()
                    if not p_desc:
                        continue
                    first_line = p_desc.splitlines()[0].strip()
                    if first_line and first_line not in seen_guard_texts:
                        seen_guard_texts.add(first_line)
                        guards_out.append(
                            {
                                "kind": "custom_precondition",
                                "message": first_line,
                                "summary_zh": first_line,
                            }
                        )
                if not guards_out:
                    desc_txt = str(getattr(spec_adef_pre, "description", "") or "").strip()
                    first_desc = next((ln.strip() for ln in desc_txt.splitlines() if ln.strip()), "")
                    if first_desc and re.search(
                        r"(?:须|必须|不得|不可|不能|晚于|早于|大于|小于|至少|超过|校验)",
                        first_desc,
                    ):
                        seen_guard_texts.add(first_desc)
                        guards_out.append(
                            {
                                "kind": "custom_precondition",
                                "message": first_desc,
                                "summary_zh": first_desc,
                            }
                        )

            pschema = copy.deepcopy(dict(a.get("params_schema") or {}))
            props = dict(pschema.get("properties") or {})
            req_list = [str(r) for r in (pschema.get("required") or ()) if str(r) in props]
            for g in guards_out:
                if g.get("kind") == "field_non_empty":
                    gf_n = str(g.get("field") or "").strip()
                    if gf_n and gf_n in props and gf_n not in req_list:
                        req_list.append(gf_n)
            if req_list:
                pschema["required"] = req_list
            param_links: dict[str, str] = {}
            param_link_multiples: dict[str, bool] = {}
            param_labels: dict[str, str] = {}
            cls_primary = self.service.runtime.spec.object_types.get(primary_ot) if primary_ot else None
            pk_primary = cls_primary.primary_key_name() if cls_primary is not None else ""
            for pname in props:
                ov_lbl = field_overrides.get(f"{primary_ot}.{pname}") or field_labels.get(pname)
                if pname == pk_primary and primary_ot in ot_by_name:
                    param_links[pname] = primary_ot
                    param_labels[pname] = ov_lbl or f"{ot_by_name[primary_ot]['display_label']}编号"
                elif cls_primary is not None and pname in cls_primary.model_fields:
                    fmeta = extract_object_property_meta(cls_primary.model_fields[pname])
                    if fmeta is not None:
                        param_links[pname] = fmeta[0]
                        if fmeta[1]:
                            param_link_multiples[pname] = True
                    param_labels[pname] = ov_lbl or pname
                else:
                    param_labels[pname] = ov_lbl or pname
                if pname in param_links and props.get(pname, {}).get("type") == "array":
                    param_link_multiples[pname] = True

            allowed_raw = list(a.get("allowed_roles") or ())
            spec_adef = self.service.runtime.spec.actions.get(aname)
            enriched_actions.append(
                {
                    "name": aname,
                    "display_label": str(a.get("display_label") or aname),
                    "description": str(a.get("description") or ""),
                    "action_kind": akind,
                    "edit_function": str(getattr(spec_adef, "edit_function", "") or ""),
                    "allow_external_origin": bool(
                        getattr(spec_adef, "allow_external_origin", True)
                    ),
                    "allowed_external_roles": list(
                        getattr(spec_adef, "allowed_external_roles", ()) or ()
                    ),
                    "touched_object_types": touched,
                    "primary_object_type": primary_ot,
                    "primary_object_label": ot_by_name[primary_ot]["display_label"]
                    if primary_ot in ot_by_name
                    else primary_ot,
                    "from_statuses": from_sts,
                    "allowed_statuses": allowed_sts,
                    "to_status": to_st,
                    "initial_status": init_st,
                    "write_fields": wfields,
                    "guards": guards_out,
                    "linked_effects": linked_effects_out,
                    "allowed_roles": allowed_raw,
                    "allowed_role_labels": [role_label_map.get(r, r) for r in allowed_raw],
                    "params_schema": pschema,
                    "param_links": param_links,
                    "param_link_multiples": param_link_multiples,
                    "param_labels": param_labels,
                }
            )

        with self.service._lock:
            demo_actors = self._serialize_demo_actors_unlocked()
            # Attach live domain scheduling/entity status (when an actor mirrors a staff/resource record)
            ref_target_ots: set[str] = set()
            for prop in self.service.runtime.spec.object_properties.values():
                rng = str(getattr(prop, "range", "") or "").strip()
                if rng and rng != "WorkItem":
                    ref_target_ots.add(rng)
            for _ot_n, _ocls in self.service.runtime.spec.object_types.items():
                if _ot_n == "WorkItem":
                    continue
                for _fld_info in getattr(_ocls, "model_fields", {}).values():
                    _fmeta = extract_object_property_meta(_fld_info)
                    if _fmeta and _fmeta[0] and _fmeta[0] != "WorkItem":
                        ref_target_ots.add(str(_fmeta[0]))
            status_probe = Actor(actor_id="studio_status_probe", role="system", clearance_tags={"*"})
            status_by_ot_pk: dict[tuple[str, str], tuple[str, str]] = {}
            status_by_title: dict[str, list[tuple[str, str]]] = {}
            for _rot in sorted(ref_target_ots):
                _rcls = self.service.runtime.spec.object_types.get(_rot)
                if _rcls is None or "status" not in getattr(_rcls, "model_fields", {}):
                    continue
                for _robj in self.service.runtime.query_objects(_rcls, status_probe):
                    _roid = str(_robj.primary_key_value() or "").strip()
                    _rprops = _robj.model_dump(mode="python")
                    _rst = str(_rprops.get("status") or "").strip()
                    if not _roid or not _rst:
                        continue
                    _rtitle = str(self._resolve_friendly_title(_rot, _roid, obj=_robj) or _roid).strip()
                    status_by_ot_pk[(_rot, _roid)] = (_rtitle, _rst)
                    if _rtitle and _rtitle != _roid:
                        status_by_title.setdefault(_rtitle, []).append((_roid, _rst))
            for _da in demo_actors:
                _da_name = str(_da.get("display_name") or "").strip()
                _matched_st = ""
                for _tg in _da.get("clearance_tags") or ():
                    if ":" not in str(_tg):
                        continue
                    _, _tg_oid = str(_tg).split(":", 1)
                    _tg_oid = _tg_oid.strip()
                    for (_rot, _roid), (_rtitle, _rst) in status_by_ot_pk.items():
                        if _roid == _tg_oid and (not _da_name or _rtitle == _da_name or _rtitle == _roid):
                            _matched_st = _rst
                            break
                    if _matched_st:
                        break
                if not _matched_st and _da_name and len(status_by_title.get(_da_name) or ()) == 1:
                    _matched_st = status_by_title[_da_name][0][1]
                if _matched_st:
                    _da["domain_status"] = _matched_st
                    _da["domain_status_label"] = str(status_labels.get(_matched_st, _matched_st))
            req_aid = str(actor_id_override or "").strip()
            if req_aid and req_aid in self.service._demo_profiles:
                view_actor = self.service._demo_profiles[req_aid].to_actor(self.service.org_directory)
            elif demo_actors:
                # Default to the first real business actor rather than synthetic 'admin'
                first_biz = next(
                    (
                        a
                        for a in demo_actors
                        if str(a.get("role") or "") not in self.service.admin_roles
                    ),
                    demo_actors[0],
                )
                first_aid = str(first_biz["actor_id"])
                view_actor = self.service._demo_profiles[first_aid].to_actor(self.service.org_directory)
            else:
                view_actor = actor

            visible_records_by_type: dict[str, list[dict[str, Any]]] = {}
            visible_counts_by_type: dict[str, int] = {}
            rt_query_actor = (
                Actor(
                    actor_id=view_actor.actor_id,
                    role="system",
                    clearance_tags=set(view_actor.clearance_tags),
                    display_name=view_actor.display_name,
                    actor_kind=view_actor.actor_kind,
                )
                if view_actor.role in self.service.admin_roles
                else view_actor
            )
            for ot_name, cls in self.service.runtime.spec.object_types.items():
                if ot_name == "WorkItem":
                    continue
                all_vis = self.service.runtime.query_objects(cls, rt_query_actor)
                visible_counts_by_type[ot_name] = len(all_vis)
                rows_out: list[dict[str, Any]] = []
                for obj in all_vis[:40]:
                    rows_out.append(self.service._sanitize_properties(obj.model_dump(mode="json")))
                visible_records_by_type[ot_name] = rows_out

            inbox_items: list[dict[str, Any]] = []
            _WI_STATUS_ZH = {
                "OPEN": "待处理",
                "CLAIMED": "已认领",
                "IN_PROGRESS": "处理中",
                "COMPLETED": "已完成",
                "REJECTED": "已驳回",
                "ESCALATED": "待核准",
                "CANCELLED": "已取消",
            }
            wi_cls = self.service.runtime.spec.object_types.get("WorkItem")
            if wi_cls is not None:
                actor_name_map = {
                    str(da.get("actor_id") or ""): str(da.get("display_name") or da.get("actor_id") or "")
                    for da in demo_actors
                    if da.get("actor_id")
                }
                action_labels_map = dict(merged_disp.get("actions") or {})
                object_labels_map = dict(merged_disp.get("objects") or {})
                is_adm = view_actor.role in self.service.admin_roles
                for wobj in self.service.runtime.query_objects(wi_cls, view_actor):
                    wdict = self.service._sanitize_properties(wobj.model_dump(mode="json"))
                    if is_adm or str(wdict.get("assignee_role") or "") == view_actor.role:
                        raw_sender = str(
                            wdict.get("sender_role")
                            or wdict.get("origin_role")
                            or wdict.get("external_role")
                            or wdict.get("from_role")
                            or ""
                        ).strip()
                        if not raw_sender and str(wdict.get("origin_kind") or "").lower() == "external":
                            sender_lbl = "外部客户"
                        else:
                            sender_lbl = role_label_map.get(raw_sender, raw_sender) or "外部客户"
                        raw_assignee = str(wdict.get("assignee_role") or "").strip()
                        assignee_lbl = role_label_map.get(raw_assignee, raw_assignee) or "—"
                        raw_st = str(wdict.get("status") or "OPEN").strip()
                        st_lbl = _WI_STATUS_ZH.get(raw_st.upper(), status_labels.get(raw_st, raw_st))
                        req_act = str(wdict.get("requested_action") or "").strip()
                        req_act_def = self.service.runtime.spec.actions.get(req_act) if req_act else None
                        req_act_lbl = (
                            str(action_labels_map.get(req_act) or "").strip()
                            or str(getattr(req_act_def, "description", "") or "").strip()
                            or req_act
                        )
                        tgt_ot = str(wdict.get("target_object_type") or "").strip()
                        touched_ots = (
                            [
                                str(x).strip()
                                for x in (getattr(req_act_def, "touched_object_types", ()) or ())
                                if str(x).strip()
                            ]
                            if req_act_def is not None
                            else []
                        )
                        if not tgt_ot and touched_ots:
                            tgt_ot = touched_ots[0]
                        action_ot_names: list[str] = list(
                            dict.fromkeys(touched_ots + ([tgt_ot] if tgt_ot else []))
                        )
                        tgt_ot_lbl = (
                            str((ot_by_name.get(tgt_ot) or {}).get("display_label") or "").strip()
                            or str(object_labels_map.get(tgt_ot) or "").strip()
                            or tgt_ot
                        )
                        valid_act_keys = set(req_act_def.params.model_fields.keys()) if req_act_def is not None else set()
                        valid_ot_keys: set[str] = set()
                        combined_masked_map: dict[str, set[str]] = {}
                        for otn in action_ot_names:
                            if otn not in self.service.runtime.spec.object_types:
                                continue
                            odef = self.service.runtime.spec.get_object_type_def(otn)
                            valid_ot_keys.update(odef.model_cls.model_fields.keys())
                            for mk, mroles in odef.masked_fields.items():
                                rset = {str(r) for r in (mroles or ())}
                                if mk in combined_masked_map:
                                    combined_masked_map[mk] = combined_masked_map[mk] & rset
                                else:
                                    combined_masked_map[mk] = set(rset)
                        valid_preview_keys = valid_act_keys | valid_ot_keys
                        redact_actor_obj = None if is_adm else view_actor

                        params_preview: list[dict[str, str]] = []
                        masked_secret_values: list[str] = []
                        raw_pjson = str(wdict.get("requested_params_json") or "").strip()
                        if raw_pjson and raw_pjson != "{}":
                            try:
                                parsed_p = json.loads(raw_pjson)
                            except Exception:
                                parsed_p = None
                            if isinstance(parsed_p, Mapping):
                                redacted_p_dict = dict(parsed_p)
                                for pk_key, pv_val in parsed_p.items():
                                    is_masked_param = (
                                        redact_actor_obj is not None
                                        and pk_key in combined_masked_map
                                        and redact_actor_obj.role not in combined_masked_map[pk_key]
                                    )
                                    if is_masked_param:
                                        redacted_p_dict[pk_key] = "***MASKED***"
                                        raw_sec = str(pv_val or "").strip()
                                        if len(raw_sec) >= 3:
                                            masked_secret_values.append(raw_sec)
                                    elif redact_actor_obj is not None and isinstance(pv_val, str):
                                        raw_str_val = pv_val.strip()
                                        if raw_str_val:
                                            redacted_raw = redact_text_for_caller(
                                                self.service.runtime,
                                                redact_actor_obj,
                                                raw_str_val,
                                            )
                                            if redacted_raw != raw_str_val:
                                                is_masked_param = True
                                                redacted_p_dict[pk_key] = "***MASKED***"
                                                if len(raw_str_val) >= 3:
                                                    masked_secret_values.append(raw_str_val)
                                    if len(params_preview) >= 10:
                                        continue
                                    if pv_val is None or (isinstance(pv_val, str) and not pv_val.strip()):
                                        continue
                                    if valid_preview_keys and str(pk_key) not in valid_preview_keys:
                                        continue
                                    p_lbl = ""
                                    for otn in action_ot_names:
                                        cand_lbl = str(field_overrides.get(f"{otn}.{pk_key}") or "").strip()
                                        if cand_lbl:
                                            p_lbl = cand_lbl
                                            break
                                    if not p_lbl:
                                        p_lbl = str(field_labels.get(pk_key) or "").strip() or str(pk_key)
                                    fmt_pv = (
                                        int(pv_val)
                                        if isinstance(pv_val, float)
                                        and not isinstance(pv_val, bool)
                                        and math.isfinite(pv_val)
                                        and pv_val.is_integer()
                                        else pv_val
                                    )
                                    val_str = (
                                        "🔒 仅授权可见"
                                        if is_masked_param
                                        else "是"
                                        if pv_val is True
                                        else "否"
                                        if pv_val is False
                                        else str(fmt_pv).strip()
                                    )
                                    if not is_masked_param and isinstance(pv_val, str) and val_str:
                                        ref_ot = ""
                                        for otn in action_ot_names:
                                            ocls = self.service.runtime.spec.object_types.get(otn)
                                            ofld = getattr(ocls, "model_fields", {}).get(pk_key) if ocls is not None else None
                                            if ofld is not None:
                                                meta = extract_object_property_meta(ofld)
                                                if meta is not None and meta[0]:
                                                    ref_ot = meta[0]
                                                    break
                                        if not ref_ot and req_act_def is not None:
                                            ap_fld = getattr(req_act_def.params, "model_fields", {}).get(pk_key)
                                            if ap_fld is not None:
                                                meta = extract_object_property_meta(ap_fld)
                                                if meta is not None and meta[0]:
                                                    ref_ot = meta[0]
                                        if not ref_ot:
                                            action_ref_ots: set[str] = set()
                                            for spec_act in self.service.runtime.spec.actions.values():
                                                p_cls = getattr(spec_act, "params", None)
                                                p_fld = getattr(p_cls, "model_fields", {}).get(pk_key) if p_cls is not None else None
                                                if p_fld is not None:
                                                    meta = extract_object_property_meta(p_fld)
                                                    if meta is not None and meta[0]:
                                                        action_ref_ots.add(meta[0])
                                            if len(action_ref_ots) == 1:
                                                ref_ot = next(iter(action_ref_ots))
                                        if not ref_ot:
                                            for ot_cand, ot_cand_cls in self.service.runtime.spec.object_types.items():
                                                try:
                                                    if ot_cand_cls.primary_key_name() == pk_key:
                                                        ref_ot = ot_cand
                                                        break
                                                except Exception:
                                                    pass
                                        if ref_ot:
                                            friendly = self._resolve_friendly_title(ref_ot, val_str)
                                            if friendly and friendly != val_str:
                                                val_str = f"{friendly}（{val_str}）"
                                        else:
                                            is_aref_param = False
                                            for otn in action_ot_names:
                                                ocls = self.service.runtime.spec.object_types.get(otn)
                                                ofld = getattr(ocls, "model_fields", {}).get(pk_key) if ocls is not None else None
                                                if ofld is not None and extract_actor_ref_meta(ofld)[0]:
                                                    is_aref_param = True
                                                    break
                                            if not is_aref_param and req_act_def is not None:
                                                ap_fld = getattr(req_act_def.params, "model_fields", {}).get(pk_key)
                                                if ap_fld is not None and extract_actor_ref_meta(ap_fld)[0]:
                                                    is_aref_param = True
                                            if is_aref_param and val_str in actor_name_map and actor_name_map[val_str]:
                                                val_str = actor_name_map[val_str]
                                            else:
                                                val_str = _format_human_temporal_preview(val_str)
                                    if redact_actor_obj is not None and not is_masked_param and val_str:
                                        redacted_preview = redact_text_for_caller(
                                            self.service.runtime,
                                            redact_actor_obj,
                                            val_str,
                                        )
                                        if redacted_preview != val_str:
                                            val_str = (
                                                "🔒 仅授权可见"
                                                if redacted_preview.strip() in ("（仅授权可见）", "🔒 仅授权可见")
                                                else redacted_preview
                                            )
                                            redacted_p_dict[pk_key] = "***MASKED***"
                                    params_preview.append(
                                        {"key": str(pk_key), "label": p_lbl, "value": val_str}
                                    )
                                if redact_actor_obj is not None and redacted_p_dict != parsed_p:
                                    wdict["requested_params_json"] = json.dumps(redacted_p_dict, ensure_ascii=False)
                        if redact_actor_obj is not None:
                            uniq_secrets = sorted(set(masked_secret_values), key=len, reverse=True)
                            for text_fld in (
                                "title",
                                "message",
                                "summary",
                                "description",
                                "copilot_advice",
                                "resolution_note",
                            ):
                                if wdict.get(text_fld):
                                    tval = str(wdict[text_fld])
                                    for sec_val in uniq_secrets:
                                        if sec_val and sec_val in tval:
                                            tval = tval.replace(sec_val, "🔒 仅授权可见")
                                    wdict[text_fld] = redact_text_for_caller(
                                        self.service.runtime, redact_actor_obj, tval
                                    )
                        _raw_tid = str(wdict.get("target_object_id") or "").strip()
                        if tgt_ot and _raw_tid:
                            _t_friendly = self._resolve_friendly_title(tgt_ot, _raw_tid)
                            _t_val = f"{_t_friendly}（{_raw_tid}）" if _t_friendly and _t_friendly != _raw_tid else _raw_tid
                            wdict["target_object_display"] = f"{tgt_ot_lbl} · {_t_val}" if tgt_ot_lbl else _t_val
                        if wdict.get("title"):
                            wdict["title"] = re.sub(
                                r"(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(?::00)?",
                                r"\1 \2",
                                str(wdict["title"]),
                            )
                        wdict["sender_role_label"] = sender_lbl
                        wdict["assignee_role_label"] = assignee_lbl
                        wdict["status_label"] = st_lbl
                        wdict["requested_action_label"] = req_act_lbl
                        wdict["requested_params_preview"] = params_preview
                        wdict["target_object_type_label"] = tgt_ot_lbl
                        inbox_items.append(wdict)

        roles_list: list[dict[str, Any]] = []
        external_roles: list[dict[str, Any]] = []
        window_roles: list[dict[str, Any]] = []
        disp_for_wb = self.service._merged_display()
        for r in bp.get("roles") or ():
            rname = str(r.get("name") or "")
            rdef = self.service.runtime.spec.roles.get(rname)
            r_kind = str(r.get("kind") or "internal")
            wb_caps: list[dict[str, Any]] = []
            if r_kind == "internal" and rdef is not None:
                try:
                    wb_contract = describe_role_workbench(
                        self.service.runtime.spec, rname, display=disp_for_wb
                    )
                    wb_caps = [
                        {
                            "capability_id": c.capability_id,
                            "label_zh": c.label_zh,
                            "category": c.category,
                            "mutating": bool(c.mutating),
                        }
                        for c in wb_contract.capabilities
                    ]
                except Exception:
                    wb_caps = []
            r_entry = {
                "name": rname,
                "display_label": str(r.get("display_label") or rname),
                "description": str(getattr(rdef, "description", "") or r.get("description") or ""),
                "kind": r_kind,
                "accepts_external": bool(r.get("accepts_external", False)),
                "allowed_target_roles": list(getattr(rdef, "allowed_target_roles", ()) or ()),
                "allowed_delegate_roles": list(getattr(rdef, "allowed_delegate_roles", ()) or ()),
                "disclosure_view": str(getattr(rdef, "disclosure_view", "") or ""),
                "sop": str(getattr(rdef, "sop", "") or r.get("sop") or "") if r_kind == "internal" else "",
                "workbench_capabilities": wb_caps,
            }
            roles_list.append(r_entry)
            if r_entry["kind"] == "external":
                external_roles.append(r_entry)
            elif r_entry["accepts_external"]:
                window_roles.append(r_entry)

        spec_live = self.service.runtime.spec
        action_by_ef: dict[str, list[dict[str, str]]] = {}
        for ea in enriched_actions:
            if ea["action_kind"] == "work_item":
                continue
            ef_name = str(ea.get("edit_function") or "")
            if ef_name:
                action_by_ef.setdefault(ef_name, []).append(
                    {"name": ea["name"], "display_label": ea["display_label"]}
                )

        functions_list: list[dict[str, Any]] = []
        for fn_name, fn_def in sorted(spec_live.functions.items()):
            pfields = (
                list(fn_def.params.model_fields.keys())
                if hasattr(fn_def.params, "model_fields")
                else []
            )
            pschema = (
                fn_def.params.model_json_schema()
                if hasattr(fn_def.params, "model_json_schema")
                else {"type": "object", "properties": {}, "required": []}
            )
            functions_list.append(
                {
                    "name": fn_name,
                    "kind": "query",
                    "read_only": bool(getattr(fn_def, "read_only", True)),
                    "description": str(getattr(fn_def, "description", "") or ""),
                    "params": pfields,
                    "params_schema": pschema,
                    "touched_object_types": [],
                    "touched_object_labels": [],
                    "bound_actions": [],
                }
            )
        for ef_name, ef_def in sorted(spec_live.edit_functions.items()):
            ef_touched = list(getattr(ef_def, "touched_object_types", ()) or ())
            if ef_touched == ["WorkItem"] or ef_name.endswith("_work_item") or ef_name in (
                "create_work_item",
                "delegate_work_item",
                "complete_work_item",
                "reject_work_item",
                "cancel_work_item",
                "work_item_create",
                "work_item_delegate",
                "work_item_complete",
                "work_item_reject",
                "work_item_cancel",
            ):
                continue
            pfields = (
                list(ef_def.params.model_fields.keys())
                if hasattr(ef_def.params, "model_fields")
                else []
            )
            functions_list.append(
                {
                    "name": ef_name,
                    "kind": "edit",
                    "read_only": False,
                    "description": str(getattr(ef_def, "description", "") or ""),
                    "params": pfields,
                    "touched_object_types": ef_touched,
                    "touched_object_labels": [
                        ot_by_name[t]["display_label"] if t in ot_by_name else t
                        for t in ef_touched
                    ],
                    "bound_actions": action_by_ef.get(ef_name, []),
                }
            )

        automations_list: list[dict[str, Any]] = []
        for au_name, au_def in sorted(spec_live.automations.items()):
            wot = str(getattr(au_def, "watch_object_type", "") or "")
            automations_list.append(
                {
                    "name": au_name,
                    "watch_object_type": wot,
                    "watch_object_label": ot_by_name[wot]["display_label"]
                    if wot in ot_by_name
                    else wot,
                    "description": str(getattr(au_def, "description", "") or ""),
                }
            )

        disp_invariants = merged_disp.get("invariants") or {}

        def _humanize_invariant_label(inv_name: str, desc: str) -> str:
            explicit = str(disp_invariants.get(inv_name) or "").strip()
            if explicit:
                return explicit
            clean_name = str(inv_name or "").strip()
            if clean_name and re.search(r"[\u4e00-\u9fff]", clean_name):
                return clean_name
            first_sent = re.split(r"[。；;\n]", str(desc or "").strip())[0].strip(" ：:，,")
            if 2 <= len(first_sent) <= 22:
                return first_sent
            if len(first_sent) > 22:
                clause = re.split(r"[，,]", first_sent)[0].strip()
                if 4 <= len(clause) <= 22:
                    return clause
                return first_sent[:20].rstrip() + "…"
            return "业务底线规则"

        invariants_list: list[dict[str, Any]] = []
        for inv_name, inv_def in sorted(spec_live.invariants.items()):
            if has_domain_ots and str(inv_name).startswith("work_item_"):
                continue
            inv_desc = str(getattr(inv_def, "description", "") or "")
            invariants_list.append(
                {
                    "name": inv_name,
                    "display_label": _humanize_invariant_label(inv_name, inv_desc),
                    "kind": "state",
                    "code": str(getattr(inv_def, "code", "") or ""),
                    "description": inv_desc,
                }
            )
        for tinv_name, tinv_def in sorted(spec_live.transition_invariants.items()):
            if has_domain_ots and str(tinv_name).startswith("work_item_"):
                continue
            tinv_desc = str(getattr(tinv_def, "description", "") or "")
            invariants_list.append(
                {
                    "name": tinv_name,
                    "display_label": _humanize_invariant_label(tinv_name, tinv_desc),
                    "kind": "transition",
                    "code": str(getattr(tinv_def, "code", "") or ""),
                    "description": tinv_desc,
                }
            )

        ws_state = self.service.builder_workspace.get_state()
        ont_list = self._tool_list_ontologies()
        bp_fp_str = str(bp.get("blueprint_fingerprint") or "")
        with self._lock, self.service._lock:
            active_inst_snap, inst_list_snap = self._get_instances_state_unlocked(
                current_fp=bp_fp_str
            )
            eff_mdir = self._active_model_dir_unlocked()
            eff_iid_snap = str(active_inst_snap.get("instance_id") or self._active_instance_id or "main")
            mounted_list_snap = self.actor_adapters.list_mounted(eff_mdir, eff_iid_snap)
            mounted_actors_snap = self.actor_adapters.serialize_for_snapshot(
                self.service.runtime.spec,
                eff_mdir,
                eff_iid_snap,
                display=disp_for_wb,
            )
            reg_adapters_snap = self.actor_adapters.list_adapter_kinds()
            actor_role_by_id_snap: dict[str, str] = {}
            actor_name_by_id_snap: dict[str, str] = {}
            for _hist_iid in ("main", eff_iid_snap):
                for _h_aid, _h_meta in self.actor_adapters.get_historical_actors(eff_mdir, _hist_iid).items():
                    if _h_meta.get("role"):
                        actor_role_by_id_snap[_h_aid] = _h_meta["role"]
                    if _h_meta.get("display_name"):
                        actor_name_by_id_snap[_h_aid] = _h_meta["display_name"]
            for a in demo_actors:
                _daid = str(a.get("actor_id") or "")
                if _daid and a.get("role"):
                    actor_role_by_id_snap[_daid] = str(a.get("role") or "")
                if _daid:
                    actor_name_by_id_snap[_daid] = str(a.get("display_name") or _daid)
            for _m_item in mounted_list_snap:
                actor_role_by_id_snap[_m_item.actor_id] = _m_item.role
                actor_name_by_id_snap[_m_item.actor_id] = _m_item.display_name or _m_item.actor_id

            def _resolve_actor_badge_label(raw_aid: str) -> str:
                if not raw_aid:
                    return ""
                known = actor_name_by_id_snap.get(raw_aid)
                if known and known != raw_aid:
                    return known
                m_agt = re.match(r"^(?:agt|bot|aa|oa)[-_](.+?)(?:[-_]\d+)?$", raw_aid)
                if m_agt:
                    cand_role = m_agt.group(1).replace("-", "_")
                    rlbl = role_label_map.get(cand_role) or ""
                    return f"{rlbl}（数字员工）" if rlbl else "数字员工"
                return known or raw_aid

            copilot_advice_map: dict[str, list[tuple[str, str]]] = {}
            for _m_item in mounted_list_snap:
                for _wid_k, _w_info in (_m_item.handled_work_items or {}).items():
                    if not isinstance(_w_info, Mapping):
                        continue
                    if _m_item.autonomy_mode == "COPILOT" or str(_w_info.get("status") or "") == "copilot_advice":
                        _adv_txt = str(_w_info.get("summary") or "").strip()
                        if _adv_txt:
                            _m_lbl = str(_m_item.display_name or _m_item.actor_id).strip()
                            copilot_advice_map.setdefault(str(_wid_k), []).append((_m_lbl, _adv_txt))
            for _wi in inbox_items:
                _wid_str = str(_wi.get("item_id") or "").strip()
                _adv_pairs = copilot_advice_map.get(_wid_str) or []
                if len(_adv_pairs) > 1:
                    _wi["copilot_advice"] = "；".join(
                        f"{lbl}：{txt}" if lbl else txt for lbl, txt in _adv_pairs
                    )
                elif len(_adv_pairs) == 1:
                    _wi["copilot_advice"] = _adv_pairs[0][1]
                else:
                    _wi["copilot_advice"] = ""
                _res_aid = str(_wi.get("resolved_by_actor_id") or "").strip()
                _wi["resolved_by_label"] = _resolve_actor_badge_label(_res_aid)
                _clm_aid = str(_wi.get("claimed_by_actor_id") or "").strip()
                _wi["claimed_by_label"] = _resolve_actor_badge_label(_clm_aid)
                _req_aid = str(_wi.get("requester_actor_id") or "").strip()
                _up_st = str(_wi.get("status") or "OPEN").strip().upper()
                _is_actionable_st = _up_st in ("OPEN", "CLAIMED", "IN_PROGRESS", "ESCALATED", "SLA_BREACHED")
                _role_ok = (view_actor.role in self.service.admin_roles) or (
                    str(_wi.get("assignee_role") or "") == view_actor.role
                )
                _not_other_claim = (
                    (not _clm_aid)
                    or (_clm_aid == view_actor.actor_id)
                    or (_up_st == "ESCALATED")
                    or (view_actor.role in self.service.admin_roles)
                )
                _card_kind = str(_wi.get("card_kind") or "EXECUTION").strip().upper()
                _sod_blocked = (_card_kind == "APPROVAL") and bool(_req_aid) and (_req_aid == view_actor.actor_id)
                _wi["can_claim"] = bool(_up_st == "OPEN" and _role_ok and not _clm_aid and not _sod_blocked)
                _wi["can_complete"] = bool(_is_actionable_st and _role_ok and _not_other_claim and not _sod_blocked)
                _wi["can_reject"] = bool(_is_actionable_st and _role_ok and _not_other_claim and not _sod_blocked)
                _has_explicit_sender = any(
                    str(_wi.get(k) or "").strip()
                    for k in ("sender_role", "origin_role", "external_role", "from_role")
                )
                if not _has_explicit_sender and _wi.get("sender_role_label") == "外部客户":
                    _ext_ref = str(_wi.get("external_ref") or "")
                    _req_role = actor_role_by_id_snap.get(_req_aid, "")
                    if not _req_role and _req_aid.startswith("rp-"):
                        _req_role = _req_aid[3:]
                    if _req_role and not _ext_ref.startswith("counter_session:"):
                        _wi["sender_role_label"] = role_label_map.get(_req_role, _req_role)
        resolved_base = (
            (base_url or "").rstrip("/")
            or (self.preview_base_url or "").rstrip("/")
            or "http://127.0.0.1:8765"
        )
        return {
            "ok": True,
            "base_url": resolved_base,
            "active_model": {
                "model_id": ws_state.get("model_id") or str(bp.get("spec_name") or ""),
                "title_zh": self._resolve_blueprint_title_zh(bp),
                "mode": ws_state.get("mode"),
                "op_count": ws_state.get("op_count", 0),
                "can_undo": ws_state.get("can_undo", False),
                "blueprint_fingerprint": bp_fp_str,
                "health_verdict": str(health.get("verdict") or "HEALTHY"),
            },
            "active_instance": active_inst_snap,
            "instances": inst_list_snap,
            "ontologies": ont_list["ontologies"],
            "active_actor": {
                "actor_id": view_actor.actor_id,
                "role": view_actor.role,
                "role_label": role_label_map.get(view_actor.role, view_actor.role),
                "clearance_tags": sorted(view_actor.clearance_tags),
            },
            "demo_actors": demo_actors,
            "mounted_actors": mounted_actors_snap,
            "registered_adapter_kinds": reg_adapters_snap,
            "roles": roles_list,
            "external_roles": external_roles,
            "window_roles": window_roles,
            "views": [
                {
                    "name": v.name,
                    "description": v.description,
                    "object_types": list(v.object_types),
                    "actions": list(v.actions),
                    "roles": list(v.roles),
                    "include_reachable_objects": bool(v.include_reachable_objects),
                }
                for v in self.service.runtime.spec.views.values()
            ],
            "status_labels": status_labels,
            "archetypes": self._describe_spec_archetypes(self.service.runtime.spec),
            "value_types": list(bp.get("value_types") or ()),
            "object_types": enriched_ots,
            "links": [
                {
                    "source": l["source"],
                    "field": l["field"],
                    "display_label": l["display_label"],
                    "target": l["target"],
                    "cardinality": l["cardinality"],
                    "required": bool(l.get("required", False)),
                    "composition": bool(l.get("composition", False)),
                }
                for l in (bp.get("links") or ())
            ],
            "actions": enriched_actions,
            "functions": functions_list,
            "automations": automations_list,
            "invariants": invariants_list,
            "visible_counts_by_type": visible_counts_by_type,
            "visible_records_by_type": visible_records_by_type,
            "inbox_items": inbox_items,
        }

    def _call_studio_function(
        self,
        actor: Actor,
        args: Mapping[str, Any],
    ) -> dict[str, Any]:
        fn_name = str(args.get("function_name") or args.get("name") or "").strip()
        if not fn_name:
            raise InvariantError("function_name is required", code="INVALID_PARAMETER")
        raw_params = args.get("params")
        if raw_params is None:
            params: dict[str, Any] = {}
        elif isinstance(raw_params, Mapping):
            params = dict(raw_params)
        else:
            raise InvariantError("params must be an object", code="INVALID_PARAMETER")

        req_aid = str(args.get("actor_id") or "").strip()
        req_inst = str(args.get("instance_id") or "").strip()
        with self._lock, self.service._lock:
            if req_aid:
                prof = self.service._demo_profiles.get(req_aid)
                if prof is None:
                    raise ObjectNotFoundError(f"actor_id {req_aid!r} not found")
                view_actor = prof.to_actor(self.service.org_directory)
            else:
                view_actor = actor

            rdef = self.service.runtime.spec.roles.get(view_actor.role)
            if rdef is not None and rdef.kind == "external":
                raise PermissionDeniedError(
                    "外部角色不可直接调用内部只读函数",
                    code="EXTERNAL_FUNCTION_FORBIDDEN",
                )

            rt_fn_actor = (
                Actor(
                    actor_id=view_actor.actor_id,
                    role="system",
                    clearance_tags=set(view_actor.clearance_tags),
                    display_name=view_actor.display_name,
                    actor_kind=view_actor.actor_kind,
                )
                if view_actor.role in self.service.admin_roles
                else view_actor
            )
            spec_live = self.service.runtime.spec
            if fn_name not in spec_live.functions:
                raise ObjectNotFoundError(f"function {fn_name!r} not found")

            target_rt = self.service.runtime
            temp_rt: OntologyRuntime | None = None
            try:
                if req_inst and self._active_model_dir_unlocked() is not None:
                    mdir = self._active_model_dir_unlocked()
                    assert mdir is not None
                    active_inst_info, _ = self._get_instances_state_unlocked()
                    cur_inst = str(active_inst_info.get("instance_id") or "main")
                    if req_inst != cur_inst:
                        inst_db = mdir / "instances" / f"{req_inst}.db"
                        if not inst_db.is_file():
                            raise ObjectNotFoundError(f"instance_id {req_inst!r} not found")
                        temp_rt = OntologyRuntime(spec_live, db_path=str(inst_db))
                        target_rt = temp_rt
                raw_out = target_rt.call_function(fn_name, params, actor=rt_fn_actor)
            finally:
                if temp_rt is not None:
                    temp_rt.close()

        def _json_safe(val: Any) -> Any:
            if hasattr(val, "model_dump"):
                return val.model_dump(mode="json")
            if isinstance(val, Mapping):
                return {str(k): _json_safe(v) for k, v in val.items()}
            if isinstance(val, (list, tuple, set)):
                return [_json_safe(v) for v in val]
            if isinstance(val, (str, int, float, bool)) or val is None:
                return val
            return str(val)

        return {
            "ok": True,
            "function_name": fn_name,
            "actor_id": view_actor.actor_id,
            "role": view_actor.role,
            "params": params,
            "result": _json_safe(raw_out),
        }

    def _execute_governed_object_query(
        self,
        actor: Actor,
        *,
        object_type: str,
        actor_id: str | None = None,
        object_id: str | None = None,
        query: str | None = None,
        filters: Sequence[Mapping[str, Any]] | None = None,
        sort_by: str | None = None,
        sort_desc: bool = False,
        limit: int = 20,
        offset: int = 0,
    ) -> dict[str, Any]:
        ot_name = str(object_type or "").strip()
        if not ot_name:
            raise InvariantError("object_type is required", code="INVALID_PARAMETER")

        with self.service._lock:
            cls = self.service.runtime.spec.object_types.get(ot_name)
            if cls is None:
                available = list(self.service.runtime.spec.object_types.keys())
                raise ObjectNotFoundError(
                    f"object_type {ot_name!r} not found; available={available}"
                )

            clean_aid = str(actor_id or "").strip()
            if clean_aid:
                prof = self.service._demo_profiles.get(clean_aid)
                if prof is None:
                    raise ObjectNotFoundError(f"actor_id {clean_aid!r} not found")
                view_actor = prof.to_actor(self.service.org_directory)
            else:
                view_actor = actor

            merged_disp = self.service._merged_display()
            obj_labels = merged_disp.get("objects") or {}
            ot_label = str(obj_labels.get(ot_name) or ot_name)
            pk_name = cls.primary_key_name()

            raw_masked = self.service.runtime.spec.get_object_type_def(ot_name).masked_fields

            def _is_field_masked(fname: str) -> bool:
                return bool(
                    fname in raw_masked
                    and view_actor.role not in self.service.admin_roles
                    and view_actor.role not in raw_masked[fname]
                )

            if filters is None:
                raw_filters: Sequence[Any] = ()
            elif isinstance(filters, Sequence) and not isinstance(filters, (str, bytes)):
                raw_filters = filters
            else:
                raise InvariantError(
                    "filters must be an array of filter objects",
                    code="INVALID_PARAMETER",
                )

            allowed_filter_keys = {"field", "op", "value", "other_field"}
            normalized_filters: list[dict[str, Any]] = []
            for idx, fitem in enumerate(raw_filters, start=1):
                if not isinstance(fitem, Mapping):
                    raise InvariantError(
                        f"filter #{idx} must be a JSON object",
                        code="INVALID_PARAMETER",
                    )
                extra_keys = sorted(set(fitem.keys()) - allowed_filter_keys)
                if extra_keys:
                    raise InvariantError(
                        f"filter #{idx} has unsupported keys {extra_keys}",
                        code="INVALID_PARAMETER",
                    )
                fname = str(fitem.get("field") or "").strip()
                if not fname:
                    raise InvariantError(
                        f"filter #{idx} requires non-empty 'field'",
                        code="INVALID_PARAMETER",
                    )
                if fname not in cls.model_fields:
                    raise InvariantError(
                        f"unknown field {fname!r} on {ot_name}",
                        code="UNKNOWN_FIELD",
                    )
                if _is_field_masked(fname):
                    raise _permission_denied(
                        f"cannot filter or sort on masked field {fname!r}",
                        code="MASKED_FIELD_FILTER_FORBIDDEN",
                    )

                op = str(fitem.get("op") or "eq").strip().lower()
                if op not in _VALID_QUERY_FILTER_OPS:
                    raise InvariantError(
                        f"unsupported filter op {op!r}; expected one of {sorted(_VALID_QUERY_FILTER_OPS)}",
                        code="INVALID_PARAMETER",
                    )

                other_f = str(fitem.get("other_field") or "").strip()
                if other_f:
                    if other_f not in cls.model_fields:
                        raise InvariantError(
                            f"unknown field {other_f!r} on {ot_name}",
                            code="UNKNOWN_FIELD",
                        )
                    if _is_field_masked(other_f):
                        raise _permission_denied(
                            f"cannot filter or sort on masked field {other_f!r}",
                            code="MASKED_FIELD_FILTER_FORBIDDEN",
                        )
                    normalized_filters.append(
                        {"field": fname, "op": op, "other_field": other_f}
                    )
                else:
                    fval = fitem.get("value")
                    if op == "in" and not isinstance(fval, list):
                        raise InvariantError(
                            "filter op 'in' requires an array 'value'",
                            code="INVALID_PARAMETER",
                        )
                    normalized_filters.append(
                        {"field": fname, "op": op, "value": fval}
                    )

            clean_sort = str(sort_by or "").strip()
            if clean_sort:
                if clean_sort not in cls.model_fields:
                    raise InvariantError(
                        f"unknown field {clean_sort!r} on {ot_name}",
                        code="UNKNOWN_FIELD",
                    )
                if _is_field_masked(clean_sort):
                    raise _permission_denied(
                        f"cannot filter or sort on masked field {clean_sort!r}",
                        code="MASKED_FIELD_FILTER_FORBIDDEN",
                    )

            if isinstance(limit, bool) or isinstance(offset, bool):
                raise InvariantError(
                    "limit and offset must be integers",
                    code="INVALID_PARAMETER",
                )
            eff_limit = max(1, min(100, int(20 if limit is None else limit)))
            eff_offset = max(0, int(0 if offset is None else offset))
            eff_sort_desc = bool(sort_desc)

            clean_oid = str(object_id or "").strip()
            clean_q = str(query or "").strip()
            q_tokens = [tok.lower() for tok in clean_q.split() if tok]
            unmasked_fields = [
                fn for fn in cls.model_fields if not _is_field_masked(fn)
            ]

            rt_query_actor = (
                Actor(
                    actor_id=view_actor.actor_id,
                    role="system",
                    clearance_tags=set(view_actor.clearance_tags),
                    display_name=view_actor.display_name,
                    actor_kind=view_actor.actor_kind,
                )
                if view_actor.role in self.service.admin_roles
                else view_actor
            )
            all_objs = self.service.runtime.query_objects(cls, rt_query_actor)
            total_visible = len(all_objs)

            matched: list[Any] = []
            for obj in all_objs:
                if clean_oid and str(obj.primary_key_value()) != clean_oid:
                    continue
                if q_tokens:
                    haystacks = [
                        _stringify_query_field_val(getattr(obj, fn, None)).lower()
                        for fn in unmasked_fields
                    ]
                    if not all(any(tok in hs for hs in haystacks) for tok in q_tokens):
                        continue
                if normalized_filters:
                    ok_all = True
                    for nf in normalized_filters:
                        lhs_v = getattr(obj, nf["field"], None)
                        rhs_v = (
                            getattr(obj, nf["other_field"], None)
                            if "other_field" in nf
                            else nf.get("value")
                        )
                        if not _eval_query_filter_op(lhs_v, nf["op"], rhs_v):
                            ok_all = False
                            break
                    if not ok_all:
                        continue
                matched.append(obj)

            if clean_sort:
                def _sort_key(item: Any) -> tuple[int, float, str]:
                    v = getattr(item, clean_sort, None)
                    if isinstance(v, bool):
                        return (0, 1.0 if v else 0.0, "")
                    if isinstance(v, (int, float)):
                        return (1, float(v), "")
                    if isinstance(v, (list, tuple)):
                        return (2, 0.0, ",".join(str(x) for x in v))
                    return (2, 0.0, str(v))

                non_null = [o for o in matched if getattr(o, clean_sort, None) is not None]
                nulls = [o for o in matched if getattr(o, clean_sort, None) is None]
                non_null.sort(key=_sort_key, reverse=eff_sort_desc)
                matched = [*non_null, *nulls]

            page_items = [
                self.service._sanitize_properties(obj.model_dump(mode="json"))
                for obj in matched[eff_offset : eff_offset + eff_limit]
            ]
            return {
                "ok": True,
                "object_type": ot_name,
                "display_label": ot_label,
                "primary_key": pk_name,
                "actor_id": view_actor.actor_id,
                "actor_role": view_actor.role,
                "object_id": clean_oid or None,
                "query": clean_q,
                "filters": normalized_filters,
                "total_visible": total_visible,
                "matched_count": len(matched),
                "offset": eff_offset,
                "limit": eff_limit,
                "has_more": (eff_offset + eff_limit) < len(matched),
                "items": page_items,
            }

    def _tool_query_objects(self, actor: Actor, args: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(args, Mapping):
            raise InvariantError("arguments must be a JSON object", code="INVALID_PARAMETER")
        raw_q = args.get("query")
        if raw_q is None and args.get("q") is not None:
            raw_q = args.get("q")
        raw_sort_desc = args.get("sort_desc", False)
        if not isinstance(raw_sort_desc, bool):
            raise InvariantError("sort_desc must be a boolean", code="INVALID_PARAMETER")
        raw_limit = args.get("limit", 20)
        raw_offset = args.get("offset", 0)
        if (raw_limit is not None and isinstance(raw_limit, bool)) or (
            raw_offset is not None and isinstance(raw_offset, bool)
        ):
            raise InvariantError("limit and offset must be integers", code="INVALID_PARAMETER")
        return self._execute_governed_object_query(
            actor,
            object_type=str(args.get("object_type") or ""),
            actor_id=str(args["actor_id"]) if args.get("actor_id") is not None else None,
            object_id=str(args["object_id"]) if args.get("object_id") is not None else None,
            query=str(raw_q) if raw_q is not None else None,
            filters=args.get("filters"),
            sort_by=str(args["sort_by"]) if args.get("sort_by") is not None else None,
            sort_desc=raw_sort_desc,
            limit=int(20 if raw_limit is None else raw_limit),
            offset=int(0 if raw_offset is None else raw_offset),
        )

    def _build_mermaid_projection(
        self,
        snap: Mapping[str, Any],
        view_kind: str,
        focus_ot: str | None = None,
        focus_oid: str | None = None,
        *,
        override_rows: Sequence[Mapping[str, Any]] | None = None,
    ) -> str:
        st_labels = snap.get("status_labels") or {}
        ots_all = list(snap.get("object_types") or ())
        dom_ots = [o for o in ots_all if o["name"] != "WorkItem"] or ots_all
        ot_labels = {o["name"]: o["display_label"] for o in ots_all}

        if view_kind == "domain_graph":
            lines = ["flowchart LR"]
            for o in dom_ots:
                fcnt = len(o.get("fields") or ())
                tcnt = len(o.get("transitions") or {})
                meta_txt = f"{fcnt}项属性 · {tcnt}个状态" if tcnt >= 2 else f"{fcnt}项属性"
                safe_lbl = str(o["display_label"]).replace('"', "'")
                lines.append(f'  {o["name"]}["{safe_lbl} ({meta_txt})"]')
            dom_names = {o["name"] for o in dom_ots}
            for lnk in snap.get("links") or ():
                src = str(lnk.get("source") or "")
                tgt = str(lnk.get("target") or "")
                if src in dom_names and tgt in dom_names:
                    llbl = str(lnk.get("display_label") or lnk.get("field") or "").replace("|", "/")
                    lines.append(f"  {tgt} -->|{llbl}| {src}")
            return "\n".join(lines)

        if view_kind == "state_flow":
            targets = [
                o
                for o in dom_ots
                if o.get("transitions") and (not focus_ot or o["name"] == focus_ot)
            ]
            if not targets and focus_ot:
                targets = [o for o in ots_all if o["name"] == focus_ot and o.get("transitions")]
            if not targets:
                return "stateDiagram-v2\n  direction LR\n  note right of [*]: 当前暂无带状态流转的领域对象"
            blocks: list[str] = []
            actions_all = list(snap.get("actions") or ())
            for o in targets:
                oname = o["name"]
                ozh = o["display_label"]
                trans = o.get("transitions") or {}
                inits = list(o.get("initial_statuses") or ())
                terms = set(o.get("terminal_statuses") or ())
                sub_lines = [f"stateDiagram-v2", "  direction LR", f"  %% 领域对象：{ozh} ({oname})"]
                create_acts = [
                    a
                    for a in actions_all
                    if a.get("action_kind") == "create" and a.get("primary_object_type") == oname
                ]
                for ist in inits:
                    izh = str(st_labels.get(ist) or ist)
                    if create_acts:
                        ca = create_acts[0]
                        rlbls = [r for r in (ca.get("allowed_role_labels") or ()) if r != "系统管理员"][:2]
                        r_txt = f" ({'/'.join(rlbls)})" if rlbls else ""
                        sub_lines.append(f"  [*] --> {izh} : ✦ {ca['display_label']}{r_txt}")
                    else:
                        sub_lines.append(f"  [*] --> {izh}")

                trans_acts = [
                    a
                    for a in actions_all
                    if a.get("action_kind") == "transition" and a.get("primary_object_type") == oname
                ]
                covered_pairs: set[tuple[str, str]] = set()
                for ta in trans_acts:
                    to_s = str(ta.get("to_status") or "")
                    to_zh = str(st_labels.get(to_s) or to_s)
                    rlbls = [r for r in (ta.get("allowed_role_labels") or ()) if r != "系统管理员"][:2]
                    g_txts = [f"🔒{g['summary_zh']}" for g in (ta.get("guards") or ()) if g.get("summary_zh")]
                    le_txts = [
                        f"🔗{le['summary_zh']}"
                        for le in (ta.get("linked_effects") or ())
                        if le.get("summary_zh")
                    ]
                    meta_parts = [*rlbls, *g_txts, *le_txts]
                    meta_suffix = f" [{' · '.join(meta_parts)}]" if meta_parts else ""
                    for fs in ta.get("from_statuses") or ():
                        fs_zh = str(st_labels.get(fs) or fs)
                        covered_pairs.add((str(fs), to_s))
                        sub_lines.append(f"  {fs_zh} --> {to_zh} : {ta['display_label']}{meta_suffix}")

                upd_acts = [
                    a
                    for a in actions_all
                    if a.get("action_kind") == "update"
                    and a.get("primary_object_type") == oname
                    and a.get("allowed_statuses")
                ]
                for ua in upd_acts:
                    rlbls = [r for r in (ua.get("allowed_role_labels") or ()) if r != "系统管理员"][:2]
                    g_txts = [f"🔒{g['summary_zh']}" for g in (ua.get("guards") or ()) if g.get("summary_zh")]
                    le_txts = [
                        f"🔗{le['summary_zh']}"
                        for le in (ua.get("linked_effects") or ())
                        if le.get("summary_zh")
                    ]
                    meta_parts = [*rlbls, *g_txts, *le_txts]
                    meta_suffix = f" [{' · '.join(meta_parts)}]" if meta_parts else ""
                    for ast_s in ua.get("allowed_statuses") or ():
                        ast_zh = str(st_labels.get(ast_s) or ast_s)
                        sub_lines.append(f"  {ast_zh} --> {ast_zh} : ✎ {ua['display_label']}{meta_suffix}")

                for fs, dsts in trans.items():
                    fs_zh = str(st_labels.get(fs) or fs)
                    for dst in dsts or ():
                        if (str(fs), str(dst)) not in covered_pairs:
                            dst_zh = str(st_labels.get(dst) or dst)
                            sub_lines.append(f"  {fs_zh} --> {dst_zh}")
                    if fs in terms or not dsts:
                        sub_lines.append(f"  {fs_zh} --> [*]")
                blocks.append("\n".join(sub_lines))
            return "\n\n".join(blocks)

        if view_kind == "object_view":
            target_ot = next((o for o in ots_all if o["name"] == focus_ot), None) or (
                dom_ots[0] if dom_ots else None
            )
            if target_ot is None:
                return "flowchart LR\n  EMPTY[\"当前暂无可阅览的领域对象\"]"
            ot_n = target_ot["name"]
            ot_lbl = str(target_ot["display_label"]).replace('"', "'")
            pk_n = target_ot["primary_key"]
            if override_rows is not None:
                rows = [dict(r) for r in override_rows]
            else:
                rows = list((snap.get("visible_records_by_type") or {}).get(ot_n) or ())
                if focus_oid:
                    rows = [r for r in rows if str(r.get(pk_n) or "") == focus_oid]
            act_role = str((snap.get("active_actor") or {}).get("role") or "")
            lines = [f"flowchart LR", f"  %% 只读对象视图：{ot_lbl} ({ot_n})"]
            if not rows:
                lines.append(f'  NONE["{ot_lbl}：当前视角暂无可见实例"]')
                return "\n".join(lines)
            for idx_r, row in enumerate(rows[:10]):
                rid = str(row.get(pk_n) or f"R{idx_r}")
                summary_parts: list[str] = []
                for fld in (target_ot.get("fields") or ())[:5]:
                    fn = fld["name"]
                    if fn == pk_n:
                        continue
                    fzh = fld.get("display_label") or fn
                    val = row.get(fn)
                    if fld.get("masked") and act_role != "admin" and act_role not in (fld.get("masked_allowed_roles") or ()):
                        summary_parts.append(f"{fzh}:🔒已脱敏")
                    else:
                        summary_parts.append(f"{fzh}:{val}")
                node_txt = f"{rid} | {' · '.join(summary_parts)}".replace('"', "'")
                lines.append(f'  OBJ_{idx_r}["📄 {node_txt}"]')
            return "\n".join(lines)

        if view_kind == "actions":
            lines = ["flowchart LR"]
            for a in snap.get("actions") or ():
                if a.get("action_kind") == "work_item":
                    continue
                p_ot = str(a.get("primary_object_type") or "Domain")
                p_lbl = str(ot_labels.get(p_ot) or p_ot).replace('"', "'")
                albl = str(a["display_label"]).replace('"', "'")
                lines.append(f'  ACT_{a["name"]}["⚡ {albl}"] --> {p_ot}["{p_lbl}"]')
            return "\n".join(lines)

        lines = ["flowchart LR"]
        roles_all = list(snap.get("roles") or ())
        dom_roles = [r for r in roles_all if r["name"] != "admin"] or roles_all
        dom_role_names = {r["name"] for r in dom_roles}
        for r in dom_roles:
            rname = r["name"]
            rlbl = str(r["display_label"]).replace('"', "'")
            tag = "外部发起方" if r["kind"] == "external" else ("对外窗口" if r["accepts_external"] else "内部岗位")
            lines.append(f'  R_{rname}["{rlbl} ({tag})"]')
            for tgt in r.get("allowed_target_roles") or ():
                if tgt in dom_role_names:
                    lines.append(f"  R_{rname} -->|外部来件| R_{tgt}")
            for dlg in r.get("allowed_delegate_roles") or ():
                if dlg in dom_role_names:
                    lines.append(f"  R_{rname} -->|内部流转| R_{dlg}")
        return "\n".join(lines)

    def _tool_present_view(
        self,
        actor: Actor,
        args: Mapping[str, Any],
        *,
        base_url: str | None = None,
    ) -> dict[str, Any]:
        vkind = str(args.get("view_kind") or "domain_graph").strip().lower()
        if vkind not in (
            "domain_graph",
            "state_flow",
            "object_view",
            "reception_counter",
            "actions",
            "roles",
        ):
            raise InvariantError(
                f"invalid view_kind {vkind!r}; expected domain_graph|state_flow|object_view|reception_counter|actions|roles",
                code="INVALID_PARAMETER",
            )
        focus_ot = str(args.get("object_type") or "").strip() or None
        if focus_ot and focus_ot not in self.service.runtime.spec.object_types:
            raise ObjectNotFoundError(f"domain object {focus_ot!r} not found")
        focus_oid = str(args.get("object_id") or "").strip() or None
        req_aid = str(args.get("actor_id") or "").strip() or None
        caption = str(args.get("caption_zh") or "").strip()
        if vkind == "reception_counter":
            req_iid = str(args.get("instance_id") or "scratch").strip().lower()
            if req_iid == "scratch" and self._active_instance_id != "scratch":
                try:
                    existing_iids = {
                        str(x.get("instance_id") or "")
                        for x in (self._tool_manage_instances({"op": "list"}).get("instances") or ())
                    }
                    if "scratch" not in existing_iids:
                        self._tool_manage_instances(
                            {
                                "op": "clone",
                                "source_instance_id": "main",
                                "instance_id": "scratch",
                                "kind": "scratch",
                                "title_zh": "演练账本",
                            }
                        )
                    self._tool_manage_instances({"op": "switch", "instance_id": "scratch"})
                except Exception:
                    pass
            elif req_iid and req_iid != self._active_instance_id:
                try:
                    self._tool_manage_instances({"op": "switch", "instance_id": req_iid})
                except Exception:
                    pass
            snap = self._build_studio_snapshot(actor, actor_id_override=req_aid, base_url=base_url)
            ext_roles = snap.get("external_roles") or []
            win_roles = snap.get("window_roles") or []
            req_ext = str(args.get("external_role") or "").strip()
            eff_ext = (
                req_ext
                if any(r.get("name") == req_ext for r in ext_roles)
                else (str(ext_roles[0]["name"]) if ext_roles else "")
            )
            ext_obj = next((r for r in ext_roles if r.get("name") == eff_ext), None)
            allowed_targets = list((ext_obj or {}).get("allowed_target_roles") or ())
            req_counter = str(args.get("counter_role") or "").strip()
            valid_win_names = [str(w.get("name") or "") for w in win_roles if w.get("name")]
            if req_counter and req_counter in valid_win_names:
                eff_counter = req_counter
            elif allowed_targets:
                eff_counter = next((t for t in allowed_targets if t in valid_win_names), allowed_targets[0])
            else:
                eff_counter = valid_win_names[0] if valid_win_names else ""
            from open_ontology.counter_protocol import resolve_external_requestable_actions

            req_acts = (
                resolve_external_requestable_actions(self.service.runtime.spec, eff_ext)
                if eff_ext
                else []
            )
            out_rc: dict[str, Any] = {
                "ok": True,
                "card_type": "oo_reception_counter",
                "view_kind": "reception_counter",
                "external_role": eff_ext,
                "counter_role": eff_counter,
                "instance_id": str((snap.get("active_instance") or {}).get("instance_id") or self._active_instance_id),
                "caption_zh": caption,
                "model_id": snap["active_model"]["model_id"],
                "title_zh": snap["active_model"]["title_zh"],
                "health_verdict": snap["active_model"]["health_verdict"],
                "blueprint_fingerprint": snap["active_model"]["blueprint_fingerprint"],
                "base_url": snap["base_url"],
                "requestable_action_count": len(req_acts),
                "requestable_actions": [a.name for a in req_acts],
            }
            if eff_ext and not req_acts:
                out_rc["warning_zh"] = (
                    f"⚠️ 外部角色「{eff_ext}」当前没有任何开放申办的入口动作（allow_external_origin=true），"
                    "用户打开接待柜台后将无法发起申请！若需支持外部提单，请把创建/申请入口动作设回 allow_external_origin=true。"
                )
            if len(json.dumps(snap, ensure_ascii=False, default=str).encode("utf-8")) <= 42000:
                out_rc["studio_snapshot"] = snap
            return out_rc
        snap = self._build_studio_snapshot(actor, actor_id_override=req_aid, base_url=base_url)
        if vkind == "object_view":
            dom_ots = [o for o in (snap.get("object_types") or ()) if o["name"] != "WorkItem"]
            dom_acts = [a for a in (snap.get("actions") or ()) if a.get("action_kind") != "work_item"]
            dom_ots_ranked = sorted(
                dom_ots,
                key=lambda o: (
                    len(o.get("transitions") or {}) * 10
                    + sum(1 for a in dom_acts if a.get("primary_object_type") == o["name"])
                ),
                reverse=True,
            )
            eff_ot = focus_ot or (dom_ots_ranked[0]["name"] if dom_ots_ranked else None)
            # When actor_id is not explicitly specified, pick the best front-desk / initial-stage internal actor
            # (prefer actors who can execute create or initial-status actions on eff_ot, or accepts_external window roles)
            # instead of blindly landing on an arbitrary backend role like QA inspector!
            if not req_aid:
                ext_role_names = {str(r.get("name") or "") for r in (snap.get("external_roles") or ())}
                win_role_names = {
                    str(r.get("name") or "")
                    for r in (snap.get("roles") or ())
                    if r.get("accepts_external")
                }
                demo_candidates = [
                    da
                    for da in (snap.get("demo_actors") or ())
                    if str(da.get("actor_id") or "") != "act-admin"
                    and str(da.get("role") or "") not in ("admin", *ext_role_names)
                ]
                if demo_candidates and eff_ot:
                    ot_obj = next((o for o in dom_ots if o["name"] == eff_ot), None)
                    init_sts = set((ot_obj or {}).get("initial_statuses") or ())
                    ot_acts = [a for a in dom_acts if a.get("primary_object_type") == eff_ot]
                    create_roles = {
                        r for a in ot_acts if a.get("action_kind") == "create" for r in (a.get("allowed_roles") or ())
                    }
                    init_step_roles = {
                        r
                        for a in ot_acts
                        if a.get("action_kind") == "transition"
                        and init_sts.intersection(a.get("from_statuses") or ())
                        for r in (a.get("allowed_roles") or ())
                    }
                    bypass_role_names = {
                        str(br)
                        for a in ot_acts
                        for g in (a.get("guards") or ())
                        for br in (g.get("bypass_roles") or ())
                    }
                    def _actor_open_score(da: Mapping[str, Any]) -> tuple[int, int, int, int]:
                        rn = str(da.get("role") or "")
                        return (
                            1 if rn in create_roles else 0,
                            1 if rn in win_role_names else 0,
                            1 if (rn in init_step_roles and rn not in bypass_role_names) else 0,
                            1 if rn in init_step_roles else 0,
                        )
                    best_da = max(demo_candidates, key=_actor_open_score)
                    if any(_actor_open_score(best_da)):
                        req_aid = str(best_da.get("actor_id") or "")
                        snap = self._build_studio_snapshot(actor, actor_id_override=req_aid, base_url=base_url)
            raw_query = args.get("query")
            raw_filters = args.get("filters")
            if eff_ot:
                snap_aid = str(snap["active_actor"]["actor_id"])
                eff_aid = req_aid or (
                    snap_aid if snap_aid in self.service._demo_profiles else None
                )
                qres = self._execute_governed_object_query(
                    actor,
                    object_type=eff_ot,
                    actor_id=eff_aid,
                    object_id=focus_oid,
                    query=str(raw_query) if raw_query is not None else None,
                    filters=raw_filters,
                    limit=15,
                    offset=0,
                )
            else:
                qres = {
                    "query": str(raw_query or "").strip(),
                    "filters": [],
                    "total_visible": 0,
                    "matched_count": 0,
                    "items": [],
                }
            clean_q = qres["query"]
            clean_filters = qres["filters"]
            view_scope = (
                "single"
                if focus_oid
                else ("filtered" if (clean_q or clean_filters) else "catalog")
            )
            mermaid_str = self._build_mermaid_projection(
                snap,
                vkind,
                eff_ot,
                focus_oid,
                override_rows=qres["items"],
            )
            return {
                "ok": True,
                "card_type": "oo_object_view",
                "view_kind": "object_view",
                "view_scope": view_scope,
                "read_only": True,
                "focus_object_type": eff_ot,
                "focus_object_id": focus_oid,
                "selected_actor_id": req_aid or snap["active_actor"]["actor_id"],
                "caption_zh": caption,
                "model_id": snap["active_model"]["model_id"],
                "title_zh": snap["active_model"]["title_zh"],
                "health_verdict": snap["active_model"]["health_verdict"],
                "blueprint_fingerprint": snap["active_model"]["blueprint_fingerprint"],
                "base_url": snap["base_url"],
                "query": clean_q,
                "filters": clean_filters,
                "total_visible": qres["total_visible"],
                "matched_count": qres["matched_count"],
                "mermaid": mermaid_str,
                "read_only_items": qres["items"],
            }
        mermaid_str = self._build_mermaid_projection(snap, vkind, focus_ot, focus_oid)
        out_payload: dict[str, Any] = {
            "ok": True,
            "card_type": "oo_diagram_view",
            "view_kind": vkind,
            "focus_object_type": focus_ot,
            "caption_zh": caption,
            "model_id": snap["active_model"]["model_id"],
            "title_zh": snap["active_model"]["title_zh"],
            "health_verdict": snap["active_model"]["health_verdict"],
            "blueprint_fingerprint": snap["active_model"]["blueprint_fingerprint"],
            "base_url": snap["base_url"],
            "mermaid": mermaid_str,
        }
        # Keep MCP tool result well below DSH's 50KB output-spill threshold; larger models fetch /api/builder/studio/state live
        if len(json.dumps(snap, ensure_ascii=False, default=str).encode("utf-8")) <= 42000:
            out_payload["studio_snapshot"] = snap
        return out_payload

    def _resolve_studio_external_actor_unlocked(
        self,
        external_role: str,
        *,
        actor_id: str | None = None,
        clearance_tags: Sequence[str] | None = None,
    ) -> Actor:
        clean_role = str(external_role or "").strip()
        rdef = self.service.runtime.spec.roles.get(clean_role)
        if rdef is None or rdef.kind != "external":
            raise InvariantError(
                f"role {clean_role!r} is not a declared external role",
                code="INVALID_PARAMETER",
            )
        clean_aid = str(actor_id or "").strip()
        tags = {str(t).strip() for t in (clearance_tags or ()) if str(t).strip()}
        if not clean_aid:
            for prof in self.service._demo_profiles.values():
                if prof.role == clean_role:
                    clean_aid = prof.actor_id
                    if not tags:
                        tags = set(prof.clearance_tags or ())
                    break
        if not clean_aid:
            clean_aid = f"ext-{clean_role}"
        disp = self.service._merged_display()
        rlbl = str((disp.get("roles") or {}).get(clean_role) or clean_role)
        return Actor(
            actor_id=clean_aid,
            role=clean_role,
            clearance_tags=tags,
            display_name=rlbl,
            actor_kind="human",
        )

    def _negotiation_labels_payload(self) -> dict[str, Any]:
        disp = self.service._merged_display()
        return {
            "objects": dict(disp.get("objects") or {}),
            "fields": dict(disp.get("fields") or {}),
            "field_overrides": dict(disp.get("field_overrides") or {}),
            "actions": dict(disp.get("actions") or {}),
            "roles": dict(disp.get("roles") or {}),
            "statuses": dict(disp.get("statuses") or {}),
        }

    def _studio_negotiation_open(self, body: Mapping[str, Any]) -> dict[str, Any]:
        with self._lock:
            ext_role = str(body.get("external_role") or "").strip()
            counter_role = str(body.get("counter_role") or "").strip()
            intent_text = str(body.get("intent_text") or body.get("message") or "").strip()
            req_iid = body.get("instance_id")
            raw_peer = body.get("peer_data")
            peer_obj = (
                PeerMasterData.model_validate(raw_peer)
                if isinstance(raw_peer, Mapping) and raw_peer
                else None
            )
            ext_actor = self._resolve_studio_external_actor_unlocked(
                ext_role,
                actor_id=str(body.get("actor_id") or "").strip() or None,
                clearance_tags=body.get("clearance_tags") if isinstance(body.get("clearance_tags"), list) else None,
            )
            target_rt, eff_iid, should_close = self._open_roleplay_runtime_unlocked(req_iid)
            try:
                turn = self._negotiation.open_session(
                    target_rt,
                    ext_actor,
                    counter_role,
                    intent_text,
                    peer_data=peer_obj,
                    max_turns=20,
                    world_id=f"{self.service.builder_workspace.model_id}:{eff_iid}",
                )
                sess = self._negotiation.get_session(turn.session_id)
                return {
                    "ok": True,
                    "instance_id": eff_iid,
                    "session": sess.model_dump(mode="json"),
                    "turn": turn.model_dump(mode="json"),
                    "labels": self._negotiation_labels_payload(),
                }
            finally:
                if should_close:
                    target_rt.close()

    def _studio_negotiation_refresh(self, body: Mapping[str, Any]) -> dict[str, Any]:
        with self._lock:
            session_id = str(body.get("session_id") or "").strip()
            sess_existing = None
            if session_id:
                try:
                    sess_existing = self._negotiation.get_session(session_id)
                except OpenOntologyError:
                    sess_existing = None
            ext_role = str(
                body.get("external_role")
                or (sess_existing.external_actor.role if sess_existing is not None else "")
                or ""
            ).strip()
            if not ext_role:
                raise InvariantError(
                    "external_role or valid session_id is required",
                    code="INVALID_PARAMETER",
                )
            req_actor_id = str(
                body.get("actor_id")
                or (sess_existing.external_actor.actor_id if sess_existing is not None else "")
                or ""
            ).strip() or None
            req_tags = (
                body.get("clearance_tags")
                if isinstance(body.get("clearance_tags"), list)
                else (
                    sorted(sess_existing.external_actor.clearance_tags)
                    if sess_existing is not None
                    else None
                )
            )
            ext_actor = self._resolve_studio_external_actor_unlocked(
                ext_role,
                actor_id=req_actor_id,
                clearance_tags=req_tags,
            )
            target_rt, eff_iid, should_close = self._open_roleplay_runtime_unlocked(
                body.get("instance_id")
            )
            try:
                pkt = build_disclosure_packet(target_rt, ext_actor)
                return {
                    "ok": True,
                    "instance_id": eff_iid,
                    "disclosure": pkt.model_dump(mode="json"),
                    "labels": self._negotiation_labels_payload(),
                }
            finally:
                if should_close:
                    target_rt.close()

    def _studio_negotiation_exchange(self, body: Mapping[str, Any]) -> dict[str, Any]:
        with self._lock:
            session_id = str(body.get("session_id") or "").strip()
            if not session_id:
                raise InvariantError("session_id is required", code="INVALID_PARAMETER")
            sess_existing = self._negotiation.get_session(session_id)
            ext_role = str(body.get("external_role") or sess_existing.external_actor.role).strip()
            ext_actor = self._resolve_studio_external_actor_unlocked(
                ext_role,
                actor_id=str(body.get("actor_id") or sess_existing.external_actor.actor_id).strip(),
                clearance_tags=sorted(sess_existing.external_actor.clearance_tags),
            )
            raw_peer = body.get("peer_data")
            peer_obj = (
                PeerMasterData.model_validate(raw_peer)
                if isinstance(raw_peer, Mapping) and raw_peer
                else None
            )
            raw_refs = body.get("referenced_records")
            parsed_refs: list[tuple[str, str, int]] | None = None
            if isinstance(raw_refs, list):
                parsed_refs = [
                    (str(item[0]), str(item[1]), int(item[2]))
                    for item in raw_refs
                    if isinstance(item, (list, tuple)) and len(item) == 3
                ]
            raw_params = body.get("proposed_params")
            req_iid = body.get("instance_id")
            target_rt, eff_iid, should_close = self._open_roleplay_runtime_unlocked(req_iid)
            try:
                turn = self._negotiation.exchange_turn(
                    target_rt,
                    session_id,
                    ext_actor,
                    str(body.get("utterance") or body.get("message") or ""),
                    peer_data=peer_obj,
                    target_action=str(body.get("target_action") or "").strip() or None,
                    proposed_params=dict(raw_params) if isinstance(raw_params, Mapping) else None,
                    referenced_records=parsed_refs,
                    display=self.service._merged_display(),
                )
                sess = self._negotiation.get_session(session_id)
                return {
                    "ok": True,
                    "instance_id": eff_iid,
                    "session": sess.model_dump(mode="json"),
                    "turn": turn.model_dump(mode="json"),
                    "labels": self._negotiation_labels_payload(),
                }
            finally:
                if should_close:
                    target_rt.close()

    async def _studio_negotiation_exchange_async(self, body: Mapping[str, Any]) -> dict[str, Any]:
        with self._lock, self.service._lock:
            session_id = str(body.get("session_id") or "").strip()
            if not session_id:
                raise InvariantError("session_id is required", code="INVALID_PARAMETER")
            sess_existing = self._negotiation.get_session(session_id)
            ext_role = str(body.get("external_role") or sess_existing.external_actor.role).strip()
            ext_actor = self._resolve_studio_external_actor_unlocked(
                ext_role,
                actor_id=str(body.get("actor_id") or sess_existing.external_actor.actor_id).strip(),
                clearance_tags=sorted(sess_existing.external_actor.clearance_tags),
            )
            raw_peer = body.get("peer_data")
            peer_obj = (
                PeerMasterData.model_validate(raw_peer)
                if isinstance(raw_peer, Mapping) and raw_peer
                else None
            )
            raw_refs = body.get("referenced_records")
            parsed_refs: list[tuple[str, str, int]] | None = None
            if isinstance(raw_refs, list):
                parsed_refs = [
                    (str(item[0]), str(item[1]), int(item[2]))
                    for item in raw_refs
                    if isinstance(item, (list, tuple)) and len(item) == 3
                ]
            raw_params = body.get("proposed_params")
            req_iid = body.get("instance_id")
            _rt_probe, eff_iid, should_close_probe = self._open_roleplay_runtime_unlocked(req_iid)
            if should_close_probe:
                _rt_probe.close()
            display_snap = self.service._merged_display()
            mdir = self._active_model_dir_unlocked()
            model_title = str(self.service.builder_workspace.title_zh or self.service.app_title or "")
            raw_imode = str(body.get("interaction_mode") or "auto").strip().lower()
            eff_imode = raw_imode if raw_imode in ("auto", "chat", "form") else "auto"

        outcome = await self.actor_adapters.dispatch_counter_turn(
            protocol=self._negotiation,
            session_id=session_id,
            external_actor=ext_actor,
            utterance=str(body.get("utterance") or body.get("message") or ""),
            run_with_runtime=lambda fn: self._run_with_active_or_instance_runtime(req_iid, fn),
            mdir=mdir,
            instance_id=eff_iid,
            peer_data=peer_obj,
            target_action=str(body.get("target_action") or "").strip() or None,
            proposed_params=dict(raw_params) if isinstance(raw_params, Mapping) else None,
            referenced_records=parsed_refs,
            display=display_snap,
            agent_mode=str(body.get("agent_mode") or "auto"),
            interaction_mode=eff_imode,  # type: ignore[arg-type]
            model_title=model_title,
        )
        return {
            "ok": True,
            "instance_id": eff_iid,
            "session": outcome.session.model_dump(mode="json"),
            "turn": outcome.turn.model_dump(mode="json"),
            "labels": self._negotiation_labels_payload(),
            "agent_mode_used": outcome.mode_used,
            "model_used": outcome.model_used,
            "tool_calls_count": outcome.tool_calls_count,
        }

    def _studio_negotiation_confirm(self, body: Mapping[str, Any]) -> dict[str, Any]:
        with self._lock, self.service._lock:
            session_id = str(body.get("session_id") or "").strip()
            if not session_id:
                raise InvariantError("session_id is required", code="INVALID_PARAMETER")
            sess_existing = self._negotiation.get_session(session_id)
            ext_role = str(body.get("external_role") or sess_existing.external_actor.role).strip()
            ext_actor = self._resolve_studio_external_actor_unlocked(
                ext_role,
                actor_id=str(body.get("actor_id") or sess_existing.external_actor.actor_id).strip(),
                clearance_tags=sorted(sess_existing.external_actor.clearance_tags),
            )
            proposal_id = str(body.get("proposal_id") or "").strip()
            proposal_digest = str(body.get("proposal_digest") or "").strip()
            idem_key = str(body.get("idempotency_key") or "").strip() or f"idem-{proposal_id}"
            req_iid = body.get("instance_id")
            target_rt, eff_iid, should_close = self._open_roleplay_runtime_unlocked(req_iid)
            try:
                result = self._negotiation.confirm_and_materialize(
                    target_rt,
                    session_id,
                    ext_actor,
                    proposal_id,
                    proposal_digest,
                    idem_key,
                )
                if result.materialized and not result.replayed:
                    self.service._preview_cache.clear()
                    if not should_close:
                        self._persist_active_model_unlocked()
                sess = self._negotiation.get_session(session_id)
                return {
                    "ok": result.ok,
                    "instance_id": eff_iid,
                    "result": result.model_dump(mode="json"),
                    "session": sess.model_dump(mode="json"),
                    "labels": self._negotiation_labels_payload(),
                }
            finally:
                if should_close:
                    target_rt.close()

    async def _studio_negotiation_confirm_async(self, body: Mapping[str, Any]) -> dict[str, Any]:
        payload = self._studio_negotiation_confirm(body)
        res_info = payload.get("result") or {}
        wid = str(res_info.get("work_item_id") or "").strip()
        if res_info.get("materialized") and wid:
            with self._lock, self.service._lock:
                mdir = self._active_model_dir_unlocked()
                eff_iid = str(payload.get("instance_id") or self._active_instance_id or "main")
                disp_snap = self.service._merged_display()
                m_title = str(self.service.builder_workspace.title_zh or self.service.app_title or "")
            try:
                auto_res = await self.actor_adapters.dispatch_inbox_events(
                    mdir=mdir,
                    instance_id=eff_iid,
                    run_with_runtime=lambda fn: self._run_with_active_or_instance_runtime(eff_iid, fn),
                    seed_item_ids=[wid],
                    display=disp_snap,
                    model_title=m_title,
                )
                payload["auto_dispatched"] = auto_res
                if auto_res.get("processed_count", 0) > 0:
                    with self._lock, self.service._lock:
                        self.service._preview_cache.clear()
            except Exception as exc:
                payload["auto_dispatched"] = {"ok": False, "error": str(exc), "processed_count": 0}
        return payload

    def _studio_role_sop(self, actor: Actor, body: Mapping[str, Any]) -> dict[str, Any]:
        if not self.service.allow_live_builder_edit:
            raise InvariantError(
                "live builder edits are disabled on this server",
                code=BUILDER_LIVE_EDIT_DISABLED,
            )
        rname = str(body.get("role") or body.get("name") or "").strip()
        if not rname:
            raise InvariantError("role is required", code="INVALID_PARAMETER")
        sop_text = str(body.get("sop") or "")
        res = self._tool_apply_op(actor, {"op": "set_role_sop", "role": rname, "sop": sop_text})
        snap = self._build_studio_snapshot(actor)
        role_entry = next((r for r in (snap.get("roles") or ()) if r.get("name") == rname), None)
        return {
            "ok": True,
            "role": rname,
            "sop": role_entry.get("sop", "") if role_entry else sop_text.strip(),
            "role_entry": role_entry,
            "applied": res.get("applied"),
            "studio_snapshot": snap,
        }

    def _studio_fields_manage(
        self,
        actor: Actor,
        body: Mapping[str, Any],
        *,
        base_url: str | None = None,
    ) -> dict[str, Any]:
        if not self.service.allow_live_builder_edit:
            raise InvariantError(
                "live builder edits are disabled on this server",
                code=BUILDER_LIVE_EDIT_DISABLED,
            )
        op = str(body.get("op") or "").strip().lower()
        if op not in ("add", "remove", "ensure_child_create_action"):
            raise InvariantError(
                "op must be 'add', 'remove', or 'ensure_child_create_action'",
                code="INVALID_PARAMETER",
            )
        ot_name = str(body.get("object_type") or "").strip()
        if not ot_name:
            raise InvariantError("object_type is required", code="INVALID_PARAMETER")
        req_aid = str(body.get("actor_id") or "").strip() or None

        def _snap_now() -> dict[str, Any]:
            return self._build_studio_snapshot(actor, actor_id_override=req_aid, base_url=base_url)

        with self._lock, self.service._lock:
            if ot_name not in self.service.runtime.spec.object_types:
                raise ObjectNotFoundError(f"object_type {ot_name!r} not found")
            existing_rows = self.service.runtime.load_all(ot_name)
            all_ot_names = set(self.service.runtime.spec.object_types.keys())
            merged_disp = self.service._merged_display()
            ot_zh = str((merged_disp.get("objects") or {}).get(ot_name) or ot_name)

        if op == "ensure_child_create_action":
            existing_ops = self.service.builder_workspace.list_ops()
            existing_create = next(
                (
                    str(item.get("action_name") or "")
                    for item in existing_ops
                    if item.get("op") == "add_create_action"
                    and item.get("object_type") == ot_name
                    and item.get("action_name")
                ),
                "",
            )
            existing_update = next(
                (
                    str(item.get("action_name") or "")
                    for item in existing_ops
                    if item.get("op") == "add_update_action"
                    and item.get("object_type") == ot_name
                    and item.get("action_name")
                ),
                "",
            )
            editable_child_fields: list[str] = []
            with self._lock, self.service._lock:
                spec_now = self.service.runtime.spec
                if not existing_create:
                    for aname, adef in spec_now.actions.items():
                        touched = list(getattr(adef, "touched_object_types", ()) or ())
                        if touched and touched[0] == ot_name and aname.startswith("create_"):
                            existing_create = aname
                            break
                if not existing_update:
                    for aname, adef in spec_now.actions.items():
                        touched = list(getattr(adef, "touched_object_types", ()) or ())
                        if touched and touched[0] == ot_name and aname.startswith("update_"):
                            existing_update = aname
                            break
                ot_def = spec_now.get_object_type_def(ot_name)
                if ot_def is not None and not existing_update:
                    comp_fk_fields = {
                        str(getattr(prop, "field_name", "") or "")
                        for prop in spec_now.object_properties.values()
                        if str(getattr(prop, "domain", "") or "") == ot_name
                        and bool(getattr(prop, "composition", False))
                    }
                    excluded = {ot_def.primary_key, ot_def.status_field} | comp_fk_fields
                    editable_child_fields = [
                        fname
                        for fname in ot_def.model_cls.model_fields
                        if fname not in excluded
                    ]

            pending_ops: list[dict[str, Any]] = []
            if not existing_create:
                pending_ops.append(
                    {
                        "op": "add_create_action",
                        "object_type": ot_name,
                        "label_zh": f"新增{ot_zh}",
                    }
                )
            if not existing_update and editable_child_fields:
                pending_ops.append(
                    {
                        "op": "add_update_action",
                        "object_type": ot_name,
                        "action_name": f"update_{_pascal_to_snake(ot_name)}",
                        "label_zh": f"修改{ot_zh}",
                        "write_fields": editable_child_fields,
                    }
                )
            if not pending_ops:
                snap = _snap_now()
                return {
                    "ok": True,
                    "op": "ensure_child_create_action",
                    "object_type": ot_name,
                    "action_name": existing_create,
                    "update_action_name": existing_update,
                    "created": False,
                    "studio_snapshot": snap,
                }
            if len(pending_ops) == 1:
                res = self._tool_apply_op(actor, pending_ops[0])
                applied = res.get("applied") if isinstance(res.get("applied"), Mapping) else {}
                act_name = existing_create or str(applied.get("action_name") or "")
            else:
                batch_res = self._tool_apply_batch(actor, {"ops": pending_ops})
                applied_list = list(batch_res.get("applied") or ())
                applied = applied_list[0] if applied_list else {}
                act_name = str(applied.get("action_name") or "")
            snap = _snap_now()
            return {
                "ok": True,
                "op": "ensure_child_create_action",
                "object_type": ot_name,
                "action_name": act_name,
                "created": not bool(existing_create),
                "applied": applied,
                "studio_snapshot": snap,
            }

        if op == "add":
            field_type = str(body.get("field_type") or "str").strip()
            raw_fname = str(body.get("field_name") or "").strip()

            if field_type in ("object_ref", "object_ref_multi"):
                label_zh = str(body.get("label_zh") or "").strip()
                if not label_zh:
                    raise InvariantError("label_zh is required", code="INVALID_PARAMETER")
                target_ot = str(body.get("target_object_type") or "").strip()
                if not target_ot or target_ot not in all_ot_names:
                    raise InvariantError(f"target_object_type {target_ot!r} not found", code="OBJECT_TYPE_NOT_FOUND")
                is_multiple = field_type == "object_ref_multi"
                is_req = bool(body.get("required", True))
                is_sec = bool(body.get("is_security_tag", False))
                if is_sec and is_multiple:
                    raise InvariantError("多选关联不支持设为行级隔离标签", code="INVALID_PARAMETER")

                bf_val: Any = None
                has_bf_payload = False
                if is_req and existing_rows:
                    with self._lock, self.service._lock:
                        target_pks = {r.object_id for r in self.service.runtime.load_all(target_ot)}
                    if not target_pks:
                        raise InvariantError(
                            f"当前「{ot_zh}」已有 {len(existing_rows)} 条记录，但关联目标「{target_ot}」暂无任何记录可供回填；请先录入目标记录或切换为「可选」",
                            code="BACKFILL_REQUIRED",
                        )
                    raw_bf = body.get("backfill_value")
                    if is_multiple:
                        if isinstance(raw_bf, (list, tuple)):
                            picked = [str(x).strip() for x in raw_bf if str(x).strip()]
                        elif isinstance(raw_bf, str) and raw_bf.strip():
                            picked = [x.strip() for x in re.split(r"[,，]", raw_bf) if x.strip()]
                        else:
                            picked = []
                        picked = list(dict.fromkeys(picked))
                        if not picked or any(p not in target_pks for p in picked):
                            raise InvariantError(
                                f"当前已有 {len(existing_rows)} 条记录，新增必填多选关联必须至少选择 1 条有效目标记录进行回填",
                                code="BACKFILL_REQUIRED",
                            )
                        bf_val = picked
                    else:
                        picked_one = str(raw_bf or "").strip()
                        if not picked_one or picked_one not in target_pks:
                            raise InvariantError(
                                f"当前已有 {len(existing_rows)} 条记录，新增必填关联必须选择 1 条有效目标记录进行回填",
                                code="BACKFILL_REQUIRED",
                            )
                        bf_val = picked_one
                    has_bf_payload = True

                link_payload: dict[str, Any] = {
                    "op": "add_link",
                    "object_type": ot_name,
                    "label_zh": label_zh,
                    "target_object_type": target_ot,
                    "multiple": is_multiple,
                    "required": is_req,
                    "composition": False,
                    "is_security_tag": is_sec,
                }
                if raw_fname:
                    link_payload["field_name"] = raw_fname
                backfilled = 0

                def _on_link_applied(applied_info: Mapping[str, Any]) -> None:
                    nonlocal backfilled
                    resolved_fn = str(applied_info.get("field_name") or raw_fname)
                    if is_req and has_bf_payload and resolved_fn:
                        backfilled = _studio_fields_backfill(self, ot_name, resolved_fn, bf_val)

                res = self._tool_apply_op(actor, link_payload, on_spec_applied=_on_link_applied)
                applied = res.get("applied") if isinstance(res.get("applied"), Mapping) else {}
                snap = _snap_now()
                return {
                    "ok": True,
                    "op": "add",
                    "object_type": ot_name,
                    "field_name": str(applied.get("field_name") or raw_fname),
                    "field_type": field_type,
                    "target_object_type": target_ot,
                    "multiple": is_multiple,
                    "required": is_req,
                    "backfilled_records": backfilled,
                    "applied": applied,
                    "studio_snapshot": snap,
                }

            if field_type == "child_detail":
                child_mode = str(
                    body.get("child_mode") or ("existing" if body.get("target_object_type") else "new")
                ).strip().lower()
                if child_mode not in ("existing", "new"):
                    raise InvariantError("child_mode must be 'existing' or 'new'", code="INVALID_PARAMETER")

                if child_mode == "existing":
                    child_ot = str(body.get("target_object_type") or "").strip()
                    if not child_ot or child_ot not in all_ot_names:
                        raise InvariantError(
                            f"target_object_type {child_ot!r} not found",
                            code="OBJECT_TYPE_NOT_FOUND",
                        )
                    if child_ot == ot_name:
                        raise InvariantError(
                            "子明细（一对多）不能将当前对象自身设为子对象",
                            code="INVALID_PARAMETER",
                        )
                    with self._lock, self.service._lock:
                        child_rows = self.service.runtime.load_all(child_ot)
                    parent_pks = {r.object_id for r in existing_rows}
                    child_bf_val = str(body.get("backfill_value") or "").strip()
                    if child_rows:
                        if not parent_pks:
                            raise InvariantError(
                                f"子对象「{child_ot}」已有 {len(child_rows)} 条记录，但主表「{ot_zh}」暂无记录可供归属回填；请先新建主表记录",
                                code="BACKFILL_REQUIRED",
                            )
                        if not child_bf_val or child_bf_val not in parent_pks:
                            raise InvariantError(
                                f"子对象「{child_ot}」已有 {len(child_rows)} 条存量记录，必须选择归属主表「{ot_zh}」记录进行回填",
                                code="BACKFILL_REQUIRED",
                            )
                    fk_label = str(body.get("label_zh") or "").strip() or f"所属{ot_zh}"
                    fk_raw = raw_fname or f"{_pascal_to_snake(ot_name)}_id"
                    backfilled = 0

                    def _on_child_fk_applied(applied_info: Mapping[str, Any]) -> None:
                        nonlocal backfilled
                        resolved_fn = str(applied_info.get("field_name") or fk_raw)
                        if child_rows and child_bf_val and resolved_fn:
                            backfilled = _studio_fields_backfill(self, child_ot, resolved_fn, child_bf_val)

                    res = self._tool_apply_op(
                        actor,
                        {
                            "op": "add_link",
                            "object_type": child_ot,
                            "field_name": fk_raw,
                            "label_zh": fk_label,
                            "target_object_type": ot_name,
                            "multiple": False,
                            "required": True,
                            "composition": True,
                        },
                        on_spec_applied=_on_child_fk_applied,
                    )
                    applied = res.get("applied") if isinstance(res.get("applied"), Mapping) else {}
                    snap = _snap_now()
                    child_lbl = str((merged_disp.get("objects") or {}).get(child_ot) or child_ot)
                    return {
                        "ok": True,
                        "op": "add",
                        "object_type": ot_name,
                        "field_type": "child_detail",
                        "child_mode": "existing",
                        "child_object_type": child_ot,
                        "child_display_label": child_lbl,
                        "child_field_name": str(applied.get("field_name") or fk_raw),
                        "created_new_child": False,
                        "backfilled_records": backfilled,
                        "applied": applied,
                        "studio_snapshot": snap,
                    }

                new_child_label = str(body.get("new_child_label_zh") or body.get("label_zh") or "").strip()
                if not new_child_label:
                    raise InvariantError("请填写新建子对象的中文名称", code="INVALID_PARAMETER")
                explicit_child_name = str(body.get("new_child_name") or raw_fname or "").strip()
                child_ot = _derive_child_pascal_name(
                    ot_name,
                    ot_zh,
                    new_child_label,
                    all_ot_names,
                    explicit_name=explicit_child_name,
                )
                child_pk = f"{_pascal_to_snake(child_ot)}_id"
                fk_label = f"所属{ot_zh}"
                fk_raw = f"{_pascal_to_snake(ot_name)}_id"
                batch_res = self._tool_apply_batch(
                    actor,
                    {
                        "ops": [
                            {
                                "op": "add_object_type",
                                "name": child_ot,
                                "label_zh": new_child_label,
                                "primary_key": child_pk,
                                "fields": [],
                            },
                            {
                                "op": "add_link",
                                "object_type": child_ot,
                                "field_name": fk_raw,
                                "label_zh": fk_label,
                                "target_object_type": ot_name,
                                "multiple": False,
                                "required": True,
                                "composition": True,
                            },
                        ]
                    },
                )
                applied_list = list(batch_res.get("applied") or ())
                applied_link = applied_list[-1] if applied_list else {}
                snap = _snap_now()
                return {
                    "ok": True,
                    "op": "add",
                    "object_type": ot_name,
                    "field_type": "child_detail",
                    "child_mode": "new",
                    "child_object_type": child_ot,
                    "child_display_label": new_child_label,
                    "child_field_name": str(applied_link.get("field_name") or fk_raw),
                    "created_new_child": True,
                    "backfilled_records": 0,
                    "applied": applied_link,
                    "studio_snapshot": snap,
                }

            label_zh = str(body.get("label_zh") or "").strip()
            if not label_zh:
                raise InvariantError("label_zh is required", code="INVALID_PARAMETER")
            if field_type not in _PRIMITIVE_TYPES:
                raise InvariantError(f"unsupported field_type {field_type!r}", code="INVALID_PARAMETER")
            is_req = bool(body.get("required", True))
            actor_role = str(body.get("actor_role") or "").strip()
            non_neg = bool(body.get("non_negative", False))

            bf_json_val: Any = None
            has_backfill_payload = False
            if is_req and existing_rows:
                raw_bf = body.get("backfill_value")
                has_bf = (
                    "backfill_value" in body
                    and raw_bf is not None
                    and (field_type == "str" or raw_bf != "")
                )
                if has_bf:
                    _, bf_json_val = _coerce_typed_field_value(
                        field_type,
                        raw_bf,
                        actor_role=actor_role,
                    )
                    has_backfill_payload = True
                elif field_type in _NEUTRAL_REQUIRED_BACKFILLS:
                    _, bf_json_val = _coerce_typed_field_value(
                        field_type,
                        _NEUTRAL_REQUIRED_BACKFILLS[field_type],
                    )
                    has_backfill_payload = True
                else:
                    raise InvariantError(
                        f"当前业务对象已有 {len(existing_rows)} 条存量记录，新增必填的 {field_type} 字段必须填写历史记录回填值，或切换为「可选」字段",
                        code="BACKFILL_REQUIRED",
                    )

            op_payload: dict[str, Any] = {
                "op": "add_field",
                "object_type": ot_name,
                "label_zh": label_zh,
                "field_type": field_type,
                "required": is_req,
                "non_negative": non_neg,
            }
            if raw_fname:
                op_payload["field_name"] = raw_fname
            if actor_role:
                op_payload["actor_role"] = actor_role
            if not is_req and "default" in body:
                raw_def = body.get("default")
                if raw_def is not None and (field_type == "str" or raw_def != ""):
                    op_payload["default"] = raw_def

            fname = raw_fname
            backfilled = 0

            def _backfill_existing_rows(applied_info: Mapping[str, Any]) -> None:
                nonlocal backfilled, fname
                fname = str(applied_info.get("field_name") or raw_fname)
                if is_req and has_backfill_payload and fname:
                    backfilled = _studio_fields_backfill(self, ot_name, fname, bf_json_val)

            res = self._tool_apply_op(
                actor,
                op_payload,
                on_spec_applied=_backfill_existing_rows,
            )
            applied = res.get("applied") if isinstance(res.get("applied"), Mapping) else {}
            fname = str(applied.get("field_name") or fname)
            snap = _snap_now()
            return {
                "ok": True,
                "op": "add",
                "object_type": ot_name,
                "field_name": fname,
                "required": is_req,
                "field_type": field_type,
                "backfilled_records": backfilled,
                "applied": applied,
                "studio_snapshot": snap,
            }

        detach_ot = str(body.get("detach_child_object_type") or "").strip()
        fname = str(body.get("field_name") or body.get("child_field_name") or body.get("field") or body.get("name") or "").strip()
        if not fname:
            raise InvariantError("field_name is required", code="INVALID_PARAMETER")
        if detach_ot:
            if detach_ot == ot_name or detach_ot not in all_ot_names:
                raise InvariantError(f"detach_child_object_type {detach_ot!r} not found", code="OBJECT_TYPE_NOT_FOUND")
            res = self._tool_apply_op(
                actor,
                {
                    "op": "remove_field",
                    "object_type": detach_ot,
                    "field_name": fname,
                },
            )
            snap = _snap_now()
            return {
                "ok": True,
                "op": "remove",
                "object_type": ot_name,
                "detached_child_object_type": detach_ot,
                "field_name": fname,
                "applied": res.get("applied"),
                "studio_snapshot": snap,
            }
        res = self._tool_apply_op(
            actor,
            {
                "op": "remove_field",
                "object_type": ot_name,
                "field_name": fname,
            },
        )
        snap = _snap_now()
        return {
            "ok": True,
            "op": "remove",
            "object_type": ot_name,
            "field_name": fname,
            "applied": res.get("applied"),
            "studio_snapshot": snap,
        }

    async def _studio_actors_manage_async(self, actor: Actor, body: Mapping[str, Any]) -> dict[str, Any]:
        del actor
        op = str(body.get("op") or "list").strip().lower()
        if op not in ("list", "add", "remove") and not self.service.allow_live_builder_edit and op != "history":
            raise InvariantError(
                "live actor adapter configuration is disabled on this server",
                code=BUILDER_LIVE_EDIT_DISABLED,
            )
        if op == "history":
            with self._lock, self.service._lock:
                mdir = self._active_model_dir_unlocked()
                iid = str(body.get("instance_id") or self._active_instance_id or "main").strip().lower() or "main"
                aid = str(body.get("actor_id") or "").strip()
                mounted = self.actor_adapters.get_mounted(mdir, iid, aid)
                adp = self.actor_adapters.get_adapter(mounted.adapter_kind)
            hist = await adp.get_history(
                mounted,
                instance_id=iid,
                model_dir=mdir,
                scope=str(body.get("scope") or "direct"),
            )
            return {"ok": True, "op": "history", "actor_id": aid, "instance_id": iid, "history": hist}

        if op == "reset_state":
            if not self.service.allow_live_builder_edit:
                raise InvariantError(
                    "live actor adapter configuration is disabled on this server",
                    code=BUILDER_LIVE_EDIT_DISABLED,
                )
            with self._lock, self.service._lock:
                mdir = self._active_model_dir_unlocked()
                iid = str(body.get("instance_id") or self._active_instance_id or "main").strip().lower() or "main"
                aid = str(body.get("actor_id") or "").strip()
                mounted = self.actor_adapters.get_mounted(mdir, iid, aid)
                adp = self.actor_adapters.get_adapter(mounted.adapter_kind)
            await adp.reset_state(
                mounted,
                instance_id=iid,
                model_dir=mdir,
                scope=str(body.get("scope") or "direct"),
            )
            return {"ok": True, "op": "reset_state", "actor_id": aid, "instance_id": iid}

        if op == "chat":
            return await self._studio_actors_chat_async(body)
        if op == "process_inbox":
            return await self._studio_actors_process_inbox_async(body)
        if op != "list" and not self.service.allow_live_builder_edit:
            raise InvariantError(
                "live builder actor management is disabled on this server",
                code=BUILDER_LIVE_EDIT_DISABLED,
            )
        out = self._tool_manage_actors(body)
        return out

    async def _studio_actors_chat_async(self, body: Mapping[str, Any]) -> dict[str, Any]:
        with self._lock, self.service._lock:
            mdir = self._active_model_dir_unlocked()
            req_iid = body.get("instance_id")
            _rt_p, eff_iid, should_close_p = self._open_roleplay_runtime_unlocked(req_iid)
            if should_close_p:
                _rt_p.close()
            disp_snap = self.service._merged_display()
            m_title = str(self.service.builder_workspace.title_zh or self.service.app_title or "")
            aid = str(body.get("actor_id") or "").strip()
            msg = str(body.get("message") or body.get("utterance") or "").strip()
            caller_aid = str(body.get("caller_actor_id") or "").strip()
            caller_actor: Actor | None = None
            if caller_aid:
                prof = self.service._demo_profiles.get(caller_aid)
                if prof is not None:
                    caller_actor = prof.to_actor(self.service.org_directory)
                else:
                    try:
                        caller_actor = self.actor_adapters.get_mounted(mdir, eff_iid, caller_aid).to_actor()
                    except Exception:
                        caller_actor = None

        res = await self.actor_adapters.dispatch_direct_message(
            mdir=mdir,
            instance_id=eff_iid,
            actor_id=aid,
            message=msg,
            run_with_runtime=lambda fn: self._run_with_active_or_instance_runtime(req_iid, fn),
            display=disp_snap,
            model_title=m_title,
            caller_actor=caller_actor,
        )
        if res.created_work_items:
            await self.actor_adapters.dispatch_inbox_events(
                mdir=mdir,
                instance_id=eff_iid,
                run_with_runtime=lambda fn: self._run_with_active_or_instance_runtime(req_iid, fn),
                seed_item_ids=res.created_work_items,
                display=disp_snap,
                model_title=m_title,
            )
        with self._lock, self.service._lock:
            self.service._preview_cache.clear()
        return {
            "ok": True,
            "instance_id": eff_iid,
            "actor_id": aid,
            "reply": res.reply,
            "mode_used": res.mode_used,
            "model_used": res.model_used,
            "tool_calls_count": res.tool_calls_count,
            "created_work_items": res.created_work_items,
            "history": res.history,
        }

    async def _studio_actors_process_inbox_async(self, body: Mapping[str, Any]) -> dict[str, Any]:
        with self._lock, self.service._lock:
            mdir = self._active_model_dir_unlocked()
            req_iid = body.get("instance_id")
            _rt_p, eff_iid, should_close_p = self._open_roleplay_runtime_unlocked(req_iid)
            if should_close_p:
                _rt_p.close()
            disp_snap = self.service._merged_display()
            m_title = str(self.service.builder_workspace.title_zh or self.service.app_title or "")
            target_aid = str(body.get("actor_id") or "").strip() or None
            raw_seeds = body.get("seed_item_ids")
            seeds = [str(s).strip() for s in raw_seeds] if isinstance(raw_seeds, list) else []
            allow_pytest = bool(body.get("allow_in_pytest", False))

        res = await self.actor_adapters.dispatch_inbox_events(
            mdir=mdir,
            instance_id=eff_iid,
            run_with_runtime=lambda fn: self._run_with_active_or_instance_runtime(req_iid, fn),
            seed_item_ids=seeds,
            target_actor_id=target_aid,
            display=disp_snap,
            model_title=m_title,
            allow_in_pytest=allow_pytest,
        )
        with self._lock, self.service._lock:
            self.service._preview_cache.clear()
            mounted_now = self.actor_adapters.serialize_for_snapshot(
                self.service.runtime.spec, mdir, eff_iid, display=disp_snap
            )
        return {**res, "instance_id": eff_iid, "mounted_actors": mounted_now}

    def _studio_inbox_resolve(self, actor: Actor, body: Mapping[str, Any]) -> dict[str, Any]:
        if not self.service.allow_live_builder_edit:
            raise InvariantError(
                "live inbox edits are disabled on this server",
                code=BUILDER_LIVE_EDIT_DISABLED,
            )
        item_id = str(body.get("item_id") or "").strip()
        if not item_id:
            raise InvariantError("item_id is required", code="INVALID_PARAMETER")
        decision = str(body.get("decision") or "complete").strip().lower()
        if decision not in ("claim", "complete", "approve", "accept", "reject", "decline"):
            raise InvariantError(
                f"invalid inbox resolve decision {decision!r}",
                code="INVALID_PARAMETER",
            )
        note = str(body.get("note") or body.get("resolution_note") or "").strip()
        req_aid = str(body.get("actor_id") or "").strip()
        req_role = str(body.get("actor_role") or "").strip()

        with self._lock, self.service._lock:
            target_rt, eff_iid, should_close = self._open_roleplay_runtime_unlocked(
                body.get("instance_id")
            )
            try:
                spec_now = target_rt.spec
                if req_aid:
                    prof = self.service._demo_profiles.get(req_aid)
                    if prof is not None:
                        exec_actor = prof.to_actor(self.service.org_directory)
                    elif req_role:
                        rdef_req = spec_now.roles.get(req_role)
                        if rdef_req is None:
                            raise InvariantError(f"unknown role {req_role!r}", code="UNKNOWN_ROLE")
                        exec_actor = Actor(
                            actor_id=req_aid,
                            role=req_role,
                            actor_kind="human",
                            clearance_tags={"*"},
                        )
                    else:
                        raise ObjectNotFoundError(f"actor_id {req_aid!r} not found")
                elif req_role:
                    rdef_req = spec_now.roles.get(req_role)
                    if rdef_req is None:
                        raise InvariantError(f"unknown role {req_role!r}", code="UNKNOWN_ROLE")
                    exec_actor = Actor(
                        actor_id=f"rp-{req_role}",
                        role=req_role,
                        actor_kind="human",
                        clearance_tags={"*"},
                    )
                else:
                    exec_actor = actor

                rdef_exec = spec_now.roles.get(exec_actor.role)
                if rdef_exec is not None and rdef_exec.kind == "external":
                    raise PermissionDeniedError(
                        f"external role {exec_actor.role!r} cannot resolve internal inbox items"
                    )

                res = RoleInbox.resolve_item(
                    target_rt,
                    item_id,
                    decision=decision,
                    note=note,
                    actor=exec_actor,
                    admin_roles=self.service.admin_roles,
                )
                self.service._preview_cache.clear()
                if not should_close:
                    self._persist_active_model_unlocked()

                merged_disp = self.service._merged_display()
                obj_labels = dict(merged_disp.get("objects") or {})
                act_labels = dict(merged_disp.get("actions") or {})
                created_out: list[dict[str, str]] = []
                updated_out: list[dict[str, str]] = []
                seen_created: set[tuple[str, str]] = set()
                seen_updated: set[tuple[str, str]] = set()
                wi_seeds: list[str] = []
                for run_key in ("action_run", "item_run", "cascaded_parent_run"):
                    run_obj = res.get(run_key)
                    if not isinstance(run_obj, Mapping):
                        continue
                    diff_obj = run_obj.get("object_diff")
                    if not isinstance(diff_obj, Mapping):
                        continue
                    for chg in diff_obj.get("object_changes") or ():
                        if not isinstance(chg, Mapping):
                            continue
                        ot = str(chg.get("object_type") or "").strip()
                        oid = str(chg.get("object_id") or "").strip()
                        kind = str(chg.get("kind") or "").strip().lower()
                        if not ot or not oid:
                            continue
                        if ot == "WorkItem":
                            if kind == "create":
                                wi_seeds.append(oid)
                            continue
                        entry = {
                            "object_type": ot,
                            "object_type_label": str(obj_labels.get(ot) or ot),
                            "object_id": oid,
                        }
                        if kind == "create":
                            if (ot, oid) not in seen_created:
                                seen_created.add((ot, oid))
                                created_out.append(entry)
                        else:
                            if (ot, oid) not in seen_updated and (ot, oid) not in seen_created:
                                seen_updated.add((ot, oid))
                                updated_out.append(entry)

                act_name = str(res.get("action") or "").strip()
                act_lbl = str(act_labels.get(act_name) or act_name)
                outcome = str(res.get("outcome") or "").strip().upper()
                if decision == "claim" or outcome == "CLAIMED":
                    msg_zh = f"已认领待办事项 {item_id}"
                elif decision in ("reject", "decline") or outcome == "REJECTED":
                    msg_zh = f"已驳回待办事项 {item_id}"
                elif created_out:
                    first_c = created_out[0]
                    msg_zh = f"已办结 {item_id}，并生成「{first_c['object_type_label']}」{first_c['object_id']}"
                elif updated_out:
                    first_u = updated_out[0]
                    msg_zh = f"已办结 {item_id}，并更新「{first_u['object_type_label']}」{first_u['object_id']}"
                else:
                    msg_zh = f"已办结待办事项 {item_id}"

                return {
                    "ok": bool(res.get("ok", True)),
                    "committed": bool(res.get("committed", True)),
                    "outcome": outcome or str(res.get("status") or ""),
                    "status": str(res.get("status") or outcome or ""),
                    "item_id": item_id,
                    "instance_id": eff_iid,
                    "action": act_name,
                    "action_label": act_lbl,
                    "created": created_out,
                    "updated": updated_out,
                    "message": msg_zh,
                    "_wi_seeds": wi_seeds,
                }
            finally:
                if should_close:
                    target_rt.close()

    async def _studio_inbox_resolve_async(
        self, actor: Actor, body: Mapping[str, Any]
    ) -> dict[str, Any]:
        payload = self._studio_inbox_resolve(actor, body)
        wi_seeds = [str(x).strip() for x in (payload.pop("_wi_seeds", None) or ()) if str(x).strip()]
        if wi_seeds and payload.get("committed"):
            with self._lock, self.service._lock:
                mdir = self._active_model_dir_unlocked()
                eff_iid = str(payload.get("instance_id") or self._active_instance_id or "main")
                disp_snap = self.service._merged_display()
                m_title = str(self.service.builder_workspace.title_zh or self.service.app_title or "")
            try:
                auto_res = await self.actor_adapters.dispatch_inbox_events(
                    mdir=mdir,
                    instance_id=eff_iid,
                    run_with_runtime=lambda fn: self._run_with_active_or_instance_runtime(eff_iid, fn),
                    seed_item_ids=wi_seeds,
                    display=disp_snap,
                    model_title=m_title,
                )
                payload["auto_dispatched"] = auto_res
                if auto_res.get("processed_count", 0) > 0:
                    with self._lock, self.service._lock:
                        self.service._preview_cache.clear()
            except Exception as exc:
                payload["auto_dispatched"] = {"ok": False, "error": str(exc), "processed_count": 0}
        return payload

    def _studio_negotiation_cancel(self, body: Mapping[str, Any]) -> dict[str, Any]:
        with self._lock:
            session_id = str(body.get("session_id") or "").strip()
            if not session_id:
                raise InvariantError("session_id is required", code="INVALID_PARAMETER")
            sess_existing = self._negotiation.get_session(session_id)
            ext_role = str(body.get("external_role") or sess_existing.external_actor.role).strip()
            ext_actor = self._resolve_studio_external_actor_unlocked(
                ext_role,
                actor_id=str(body.get("actor_id") or sess_existing.external_actor.actor_id).strip(),
                clearance_tags=sorted(sess_existing.external_actor.clearance_tags),
            )
            sess = self._negotiation.cancel_session(
                session_id,
                ext_actor,
                reason=str(body.get("reason") or ""),
            )
            return {
                "ok": True,
                "session": sess.model_dump(mode="json"),
                "labels": self._negotiation_labels_payload(),
            }

    def _studio_negotiation_get(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            sess = self._negotiation.get_session(session_id)
            return {
                "ok": True,
                "session": sess.model_dump(mode="json"),
                "labels": self._negotiation_labels_payload(),
            }

    def _open_roleplay_runtime_unlocked(
        self,
        req_iid_raw: Any,
    ) -> tuple[OntologyRuntime, str, bool]:
        req_iid = str(req_iid_raw or "").strip().lower()
        if not req_iid or req_iid == self._active_instance_id:
            return self.service.runtime, self._active_instance_id, False
        if not _INSTANCE_ID_RE.match(req_iid):
            raise InvariantError(f"invalid instance_id {req_iid_raw!r}", code="INVALID_PARAMETER")
        mdir = self._active_model_dir_unlocked()
        if mdir is not None and mdir.is_dir():
            bp_fp = self.service.get_blueprint(self.service.default_actor)["blueprint_fingerprint"]
            reg = self._ensure_instances_layout_unlocked(mdir, current_fp=bp_fp)
            inst_dir = mdir / "instances"
            entries = list(reg.get("instances") or [])
            known_ids = {str(x.get("instance_id")) for x in entries}
            if req_iid == "scratch" and "scratch" not in known_ids:
                src_handle: sqlite3.Connection | Path = (
                    self.service.runtime.connection
                    if (self._active_instance_id == "main" and self.service.runtime.is_open)
                    else (inst_dir / "main.db")
                )
                self._backup_sqlite_file(src_handle, inst_dir / "scratch.db")
                now_ts = round(time.time(), 3)
                entries.append(
                    {
                        "instance_id": "scratch",
                        "title_zh": "建模演练试验库",
                        "kind": "scratch",
                        "aligned_fingerprint": bp_fp,
                        "created_at": now_ts,
                        "updated_at": now_ts,
                    }
                )
                reg["instances"] = entries
                self._save_instances_registry_unlocked(mdir, reg)
                known_ids.add("scratch")
            if req_iid not in known_ids or not (inst_dir / f"{req_iid}.db").is_file():
                raise ObjectNotFoundError(f"instance_id {req_iid!r} not found")
            ext_rt = OntologyRuntime(
                self.service.runtime.spec,
                db_path=str(inst_dir / f"{req_iid}.db"),
            )
            self._sync_runtime_m0_baseline_unlocked(ext_rt)
            return ext_rt, req_iid, True

        if req_iid == "scratch" and "scratch" not in self._memory_instances:
            new_mem_rt = OntologyRuntime(self.service.runtime.spec, db_path=":memory:")
            self.service.runtime._store.copy_to_sqlite(new_mem_rt._conn)
            self._memory_instances["scratch"] = {
                "instance_id": "scratch",
                "title_zh": "建模演练试验库",
                "kind": "scratch",
                "aligned_fingerprint": "",
                "runtime": new_mem_rt,
            }
        if req_iid not in self._memory_instances:
            raise ObjectNotFoundError(f"instance_id {req_iid!r} not found")
        mem_rt: OntologyRuntime = self._memory_instances[req_iid]["runtime"]
        mem_rt.spec = self.service.runtime.spec
        self._sync_runtime_m0_baseline_unlocked(mem_rt)
        return mem_rt, req_iid, False

    def _tool_roleplay(
        self,
        actor: Actor,
        args: Mapping[str, Any],
        *,
        base_url: str | None = None,
    ) -> dict[str, Any]:
        mode = str(args.get("mode") or "open_form").strip().lower()
        if mode not in ("open_form", "execute_action", "send_work_item"):
            raise InvariantError(
                f"invalid builder_roleplay mode {mode!r}; expected open_form|execute_action|send_work_item",
                code="INVALID_PARAMETER",
            )
        dry_run = bool(args.get("dry_run", False))
        if mode in ("execute_action", "send_work_item") and not dry_run and not self.service.allow_live_builder_edit:
            raise InvariantError(
                "live builder roleplay writes are disabled on this server",
                code=BUILDER_LIVE_EDIT_DISABLED,
            )

        req_aid = str(args.get("actor_id") or "").strip()
        req_role = str(args.get("actor_role") or "").strip()
        if mode == "open_form":
            snap = self._build_studio_snapshot(
                actor,
                actor_id_override=req_aid or None,
                base_url=base_url,
            )
            return {
                "ok": True,
                "card_type": "oo_counter_form",
                "mode": "open_form",
                "base_url": snap["base_url"],
                "model_id": snap["active_model"]["model_id"],
                "title_zh": snap["active_model"]["title_zh"],
                "selected_actor_id": req_aid or snap["active_actor"]["actor_id"],
                "selected_action": str(args.get("action_name") or "").strip() or None,
                "prefill_params": dict(args.get("params") or {})
                if isinstance(args.get("params"), Mapping)
                else {},
            }

        display = self.service._merged_display()
        role_labels = display.get("roles") or {}
        field_labels = display.get("fields") or {}
        field_overrides = display.get("field_overrides") or {}
        action_labels = display.get("actions") or {}

        if mode == "send_work_item":
            ext_role = str(args.get("external_role") or "").strip()
            tgt_role = str(args.get("target_role") or "").strip()
            msg = str(args.get("message") or "").strip()
            title = str(args.get("title") or "").strip()
            if not ext_role or not tgt_role or not msg:
                raise InvariantError(
                    "send_work_item requires non-empty external_role, target_role, and message",
                    code="INVALID_PARAMETER",
                )
            with self._lock, self.service._lock:
                target_rt, eff_iid, should_close_rt = self._open_roleplay_runtime_unlocked(
                    args.get("instance_id")
                )
                try:
                    spec_now = target_rt.spec
                    rdef = spec_now.roles.get(ext_role)
                    if rdef is None:
                        raise InvariantError(f"unknown external_role {ext_role!r}", code="UNKNOWN_ROLE")
                    if rdef.kind != "external":
                        raise InvariantError(
                            f"role {ext_role!r} is internal; send_work_item is for external roles",
                            code="INVALID_PARAMETER",
                        )
                    if "open_work_item" not in spec_now.actions:
                        raise InvariantError(
                            "current ontology does not include WorkItem collaboration primitives",
                            code="INVALID_PARAMETER",
                        )
                    ext_actor = Actor(
                        actor_id=f"ext-{ext_role}",
                        role=ext_role,
                        actor_kind="human",
                        clearance_tags=set(),
                    )
                    wi_params = {
                        "title": title or msg[:48],
                        "card_kind": "MESSAGE",
                        "assignee_role": tgt_role,
                        "external_ref": msg,
                    }
                    try:
                        sim = target_rt.simulate_action("open_work_item", wi_params, ext_actor)
                    except OpenOntologyError as exc:
                        code = getattr(exc, "code", None) or "EXTERNAL_TARGET_ROLE_FORBIDDEN"
                        hint = _translate_error_hint(code, str(exc), display=display) or _business_hint_for(
                            code, str(exc)
                        )
                        return {
                            "ok": True,
                            "card_type": "oo_counter_receipt",
                            "mode": "send_work_item",
                            "accepted": False,
                            "instance_id": eff_iid,
                            "external_role": ext_role,
                            "external_role_label": str(role_labels.get(ext_role) or ext_role),
                            "target_role": tgt_role,
                            "target_role_label": str(role_labels.get(tgt_role) or tgt_role),
                            "message": msg,
                            "error_code": code,
                            "business_hint": hint,
                            "detail": str(exc),
                        }
                    if not sim.valid:
                        code = str(sim.error_code or "EXTERNAL_TARGET_ROLE_FORBIDDEN")
                        detail = str(sim.error or code)
                        hint = _translate_error_hint(code, detail, display=display) or _business_hint_for(
                            code, detail
                        )
                        return {
                            "ok": True,
                            "card_type": "oo_counter_receipt",
                            "mode": "send_work_item",
                            "accepted": False,
                            "instance_id": eff_iid,
                            "external_role": ext_role,
                            "external_role_label": str(role_labels.get(ext_role) or ext_role),
                            "target_role": tgt_role,
                            "target_role_label": str(role_labels.get(tgt_role) or tgt_role),
                            "message": msg,
                            "error_code": code,
                            "business_hint": hint,
                            "detail": detail,
                        }

                    created_wi: dict[str, Any] = {}
                    if not dry_run:
                        run_id = f"RP-WI-{uuid.uuid4().hex[:8].upper()}"
                        target_rt.submit_action(run_id, "open_work_item", wi_params, ext_actor)
                        self.service._preview_cache.clear()
                        self._persist_active_model_unlocked()
                    diff_wi = sim.diff.to_dict()
                    for chg in diff_wi.get("object_changes") or ():
                        if isinstance(chg, Mapping) and chg.get("kind") == "create" and isinstance(chg.get("after"), Mapping):
                            created_wi = self.service._sanitize_properties(dict(chg["after"]))
                            if not created_wi.get("item_id") and chg.get("object_id"):
                                created_wi["item_id"] = str(chg["object_id"])
                    for c_key, c_val in (diff_wi.get("created") or {}).items():
                        if isinstance(c_val, Mapping):
                            created_wi = self.service._sanitize_properties(dict(c_val))
                            if not created_wi.get("item_id") and ":" in str(c_key):
                                created_wi["item_id"] = str(c_key).split(":", 1)[1]
                    if not created_wi:
                        created_wi = dict(wi_params)
                    return {
                        "ok": True,
                        "card_type": "oo_counter_receipt",
                        "mode": "send_work_item",
                        "accepted": True,
                        "dry_run": dry_run,
                        "instance_id": eff_iid,
                        "external_role": ext_role,
                        "external_role_label": str(role_labels.get(ext_role) or ext_role),
                        "target_role": tgt_role,
                        "target_role_label": str(role_labels.get(tgt_role) or tgt_role),
                        "message": msg,
                        "work_item": created_wi,
                    }
                finally:
                    if should_close_rt:
                        target_rt.close()

        action_name = str(args.get("action_name") or "").strip()
        if not action_name:
            raise InvariantError("execute_action requires non-empty 'action_name'", code="INVALID_PARAMETER")
        raw_params = args.get("params")
        if raw_params is None:
            params_dict: dict[str, Any] = {}
        elif isinstance(raw_params, Mapping):
            params_dict = dict(raw_params)
        else:
            raise InvariantError("'params' must be a JSON object", code="INVALID_PARAMETER")

        with self._lock, self.service._lock:
            target_rt, eff_iid, should_close_rt = self._open_roleplay_runtime_unlocked(
                args.get("instance_id")
            )
            try:
                if req_aid:
                    prof = self.service._demo_profiles.get(req_aid)
                    if prof is None and not req_role:
                        raise ObjectNotFoundError(f"actor_id {req_aid!r} not found")
                    exec_actor = (
                        prof.to_actor(self.service.org_directory)
                        if prof is not None
                        else Actor(actor_id=req_aid, role=req_role, clearance_tags={"*"})
                    )
                    actor_disp = prof.display_name if prof is not None else req_aid
                elif req_role:
                    matched_prof = next(
                        (p for p in self.service._demo_profiles.values() if p.role == req_role),
                        None,
                    )
                    exec_actor = (
                        matched_prof.to_actor(self.service.org_directory)
                        if matched_prof is not None
                        else Actor(actor_id=f"rp-{req_role}", role=req_role, clearance_tags={"*"})
                    )
                    actor_disp = (
                        matched_prof.display_name
                        if matched_prof is not None
                        else str(role_labels.get(req_role) or req_role)
                    )
                else:
                    exec_actor = actor
                    actor_disp = actor.display_name or actor.actor_id

                act_lbl = str(action_labels.get(action_name) or action_name)
                role_lbl = str(role_labels.get(exec_actor.role) or exec_actor.role)

                def _mask_props_for_actor(ot_name: str, props: Mapping[str, Any]) -> dict[str, Any]:
                    out_p = self.service._sanitize_properties(dict(props))
                    tdef_m = target_rt.spec.get_object_type_def(ot_name) if ot_name in target_rt.spec.object_types else None
                    if tdef_m is not None and exec_actor.role not in self.service.admin_roles:
                        m_fields = tdef_m.masked_fields
                        m_defs = tdef_m.mask_defaults
                        for m_fn, m_roles in m_fields.items():
                            if m_fn in out_p and exec_actor.role not in m_roles:
                                f_info = tdef_m.model_cls.model_fields.get(m_fn)
                                ann_m = f_info.annotation if f_info is not None else str
                                if m_fn in m_defs:
                                    out_p[m_fn] = m_defs[m_fn]
                                elif ann_m is int:
                                    out_p[m_fn] = 0
                                elif ann_m is float:
                                    out_p[m_fn] = 0.0
                                elif ann_m is bool:
                                    out_p[m_fn] = False
                                else:
                                    out_p[m_fn] = "***"
                    return out_p

                before_map: dict[tuple[str, str], dict[str, Any]] = {}
                for ot_n, cls_obj in target_rt.spec.object_types.items():
                    for obj_inst in target_rt.query_objects(cls_obj, exec_actor):
                        before_map[(ot_n, str(obj_inst.primary_key_value()))] = self.service._sanitize_properties(
                            obj_inst.model_dump(mode="json")
                        )

                try:
                    sim = target_rt.simulate_action(action_name, params_dict, exec_actor)
                except ValidationError as exc:
                    return {
                        "ok": True,
                        "card_type": "oo_counter_receipt",
                        "mode": "execute_action",
                        "accepted": False,
                        "instance_id": eff_iid,
                        "actor_id": exec_actor.actor_id,
                        "actor_display_name": actor_disp,
                        "actor_role": exec_actor.role,
                        "actor_role_label": role_lbl,
                        "action_name": action_name,
                        "action_label_zh": act_lbl,
                        "submitted_params": params_dict,
                        "error_code": "INVALID_PARAMETER",
                        "business_hint": _validation_error_hint(exc, display, target_rt.spec),
                        "detail": str(exc),
                    }
                except OpenOntologyError as exc:
                    code = (
                        getattr(exc, "code", None)
                        or ("PERMISSION_DENIED" if isinstance(exc, PermissionDeniedError) else None)
                        or ("OBJECT_NOT_FOUND" if isinstance(exc, ObjectNotFoundError) else None)
                        or "ACTION_REJECTED"
                    )
                    hint = _translate_error_hint(code, str(exc), display=display) or _business_hint_for(
                        code, str(exc)
                    )
                    return {
                        "ok": True,
                        "card_type": "oo_counter_receipt",
                        "mode": "execute_action",
                        "accepted": False,
                        "instance_id": eff_iid,
                        "actor_id": exec_actor.actor_id,
                        "actor_display_name": actor_disp,
                        "actor_role": exec_actor.role,
                        "actor_role_label": role_lbl,
                        "action_name": action_name,
                        "action_label_zh": act_lbl,
                        "submitted_params": params_dict,
                        "error_code": code,
                        "business_hint": hint,
                        "detail": str(exc),
                    }

                if not sim.valid:
                    code = str(sim.error_code or "ACTION_REJECTED")
                    detail = str(sim.error or code)
                    hint = _translate_error_hint(code, detail, display=display) or _business_hint_for(
                        code, detail
                    )
                    return {
                        "ok": True,
                        "card_type": "oo_counter_receipt",
                        "mode": "execute_action",
                        "accepted": False,
                        "instance_id": eff_iid,
                        "actor_id": exec_actor.actor_id,
                        "actor_display_name": actor_disp,
                        "actor_role": exec_actor.role,
                        "actor_role_label": role_lbl,
                        "action_name": action_name,
                        "action_label_zh": act_lbl,
                        "submitted_params": params_dict,
                        "error_code": code,
                        "business_hint": hint,
                        "detail": detail,
                    }

                run_id: str | None = None
                if not dry_run:
                    run_id = f"RP-ACT-{uuid.uuid4().hex[:8].upper()}"
                    target_rt.submit_action(run_id, action_name, params_dict, exec_actor)
                    self.service._preview_cache.clear()
                    self._persist_active_model_unlocked()
                    after_map: dict[tuple[str, str], dict[str, Any]] = {}
                    for ot_n, cls_obj in target_rt.spec.object_types.items():
                        for obj_inst in target_rt.query_objects(cls_obj, exec_actor):
                            after_map[(ot_n, str(obj_inst.primary_key_value()))] = self.service._sanitize_properties(
                                obj_inst.model_dump(mode="json")
                            )
                else:
                    after_map = dict(before_map)
                    diff_d = sim.diff.to_dict()
                    for chg in diff_d.get("object_changes") or ():
                        if not isinstance(chg, Mapping):
                            continue
                        ot_n = str(chg.get("object_type") or "")
                        oid = str(chg.get("object_id") or "")
                        ckind = str(chg.get("kind") or "")
                        if ot_n and oid:
                            if ckind in ("create", "update") and isinstance(chg.get("after"), Mapping):
                                after_map[(ot_n, oid)] = _mask_props_for_actor(ot_n, chg["after"])
                            elif ckind == "delete":
                                after_map.pop((ot_n, oid), None)
                    for c_k, c_v in (diff_d.get("created") or {}).items():
                        if ":" in str(c_k) and isinstance(c_v, Mapping):
                            ot_n, oid = str(c_k).split(":", 1)
                            after_map[(ot_n, oid)] = _mask_props_for_actor(ot_n, c_v)
                    for m_k, m_v in (diff_d.get("modified") or {}).items():
                        if ":" in str(m_k) and isinstance(m_v, Mapping):
                            ot_n, oid = str(m_k).split(":", 1)
                            after_props = m_v.get("after") if isinstance(m_v.get("after"), Mapping) else m_v
                            after_map[(ot_n, oid)] = _mask_props_for_actor(ot_n, after_props)

                created_out: list[dict[str, Any]] = []
                updated_out: list[dict[str, Any]] = []
                obj_labels = display.get("objects") or {}
                for key_pair in sorted(set(before_map) | set(after_map)):
                    ot_n, oid = key_pair
                    b_props = before_map.get(key_pair)
                    a_props = after_map.get(key_pair)
                    ot_lbl = str(obj_labels.get(ot_n) or ot_n)
                    if b_props is None and a_props is not None:
                        created_out.append(
                            {
                                "object_type": ot_n,
                                "object_label_zh": ot_lbl,
                                "object_id": oid,
                                "after": a_props,
                            }
                        )
                    elif b_props is not None and a_props is not None and b_props != a_props:
                        deltas = [
                            {
                                "field": fk,
                                "field_label": str(
                                    field_overrides.get(f"{ot_n}.{fk}") or field_labels.get(fk) or fk
                                ),
                                "before": b_props.get(fk),
                                "after": a_props.get(fk),
                            }
                            for fk in sorted(set(b_props) | set(a_props))
                            if b_props.get(fk) != a_props.get(fk)
                        ]
                        updated_out.append(
                            {
                                "object_type": ot_n,
                                "object_label_zh": ot_lbl,
                                "object_id": oid,
                                "field_deltas": deltas,
                            }
                        )

                return {
                    "ok": True,
                    "card_type": "oo_counter_receipt",
                    "mode": "execute_action",
                    "accepted": True,
                    "dry_run": dry_run,
                    "instance_id": eff_iid,
                    "run_id": run_id,
                    "actor_id": exec_actor.actor_id,
                    "actor_display_name": actor_disp,
                    "actor_role": exec_actor.role,
                    "actor_role_label": role_lbl,
                    "action_name": action_name,
                    "action_label_zh": act_lbl,
                    "submitted_params": params_dict,
                    "created": created_out,
                    "updated": updated_out,
                }
            finally:
                if should_close_rt:
                    target_rt.close()

    def _resolve_sandbox_actor(
        self,
        fallback: Actor,
        *,
        actor_role: str | None = None,
        actor_id: str | None = None,
    ) -> Actor:
        clean_role = str(actor_role or "").strip()
        clean_id = str(actor_id or "").strip()
        if clean_id:
            prof = self.service._demo_profiles.get(clean_id)
            if prof is not None:
                resolved = prof.to_actor(self.service.org_directory)
                if clean_role and resolved.role != clean_role:
                    return Actor(
                        actor_id=clean_id,
                        role=clean_role,
                        clearance_tags=set(resolved.clearance_tags) or {"*"},
                    )
                return resolved
            if self.service.org_directory is not None:
                try:
                    resolved = self.service.org_directory.resolve_actor(clean_id)
                    if clean_role and resolved.role != clean_role:
                        return Actor(
                            actor_id=clean_id,
                            role=clean_role,
                            clearance_tags=set(resolved.clearance_tags) or {"*"},
                        )
                    return resolved
                except OpenOntologyError:
                    pass
            return Actor(
                actor_id=clean_id,
                role=clean_role or fallback.role,
                clearance_tags={"*"},
            )
        if clean_role:
            return Actor(
                actor_id=f"sbx-{clean_role}",
                role=clean_role,
                clearance_tags={"*"},
            )
        return fallback

    def _compute_sandbox_diff(
        self,
        fork_rt: OntologyRuntime,
        actor: Actor,
    ) -> dict[str, Any]:
        created: list[dict[str, Any]] = []
        updated: list[dict[str, Any]] = []
        deleted: list[dict[str, Any]] = []
        with self.service._lock:
            for ot_name, cls in fork_rt.spec.object_types.items():
                prim_cls = self.service.runtime.spec.object_types.get(ot_name)
                prim_map = (
                    {
                        obj.primary_key_value(): self.service._sanitize_properties(
                            obj.model_dump(mode="json")
                        )
                        for obj in self.service.runtime.query_objects(prim_cls, actor)
                    }
                    if prim_cls is not None
                    else {}
                )
                sbx_map = {
                    obj.primary_key_value(): self.service._sanitize_properties(
                        obj.model_dump(mode="json")
                    )
                    for obj in fork_rt.query_objects(cls, actor)
                }
                for oid in sorted(set(prim_map) | set(sbx_map)):
                    p_props = prim_map.get(oid)
                    s_props = sbx_map.get(oid)
                    if p_props is None and s_props is not None:
                        created.append(
                            {"object_type": ot_name, "object_id": oid, "after": s_props}
                        )
                    elif p_props is not None and s_props is None:
                        deleted.append(
                            {"object_type": ot_name, "object_id": oid, "before": p_props}
                        )
                    elif p_props != s_props and p_props is not None and s_props is not None:
                        deltas = [
                            {"field": k, "before": p_props.get(k), "after": s_props.get(k)}
                            for k in sorted(set(p_props) | set(s_props))
                            if p_props.get(k) != s_props.get(k)
                        ]
                        updated.append(
                            {
                                "object_type": ot_name,
                                "object_id": oid,
                                "field_deltas": deltas,
                            }
                        )
        return {
            "created": created,
            "updated": updated,
            "deleted": deleted,
            "total_changes": len(created) + len(updated) + len(deleted),
        }

    def _tool_sandbox_create(self, actor: Actor, args: Mapping[str, Any]) -> dict[str, Any]:
        label = str(args.get("label") or "").strip()
        with self._lock:
            self._reap_expired_sandboxes_unlocked()
            if len(self._sandboxes) >= self.max_active_sandboxes:
                raise InvariantError(
                    f"active sandbox limit ({self.max_active_sandboxes}) reached; destroy unused sandboxes first",
                    code="SANDBOX_LIMIT_EXCEEDED",
                )
            with self.service._lock:
                fork_rt = self.service.runtime.fork()
                base_fp = self.service.runtime.state_fingerprint()
                sample_ids: dict[str, list[str]] = {}
                for ot_name, cls in sorted(fork_rt.spec.object_types.items()):
                    objs = fork_rt.query_objects(cls, actor)
                    if objs:
                        sample_ids[ot_name] = [str(o.primary_key_value()) for o in objs[:5]]

            now = self._clock()
            sid = f"MSBX-{uuid.uuid4().hex[:8].upper()}"
            self._sandboxes[sid] = _MCPSandboxRecord(
                sandbox_id=sid,
                label=label,
                fork_runtime=fork_rt,
                base_fingerprint=base_fp,
                created_at_mono=now,
                last_used_mono=now,
            )
            return {
                "ok": True,
                "sandbox_id": sid,
                "label": label,
                "world_mode": fork_rt.world_mode,
                "active_sandbox_count": len(self._sandboxes),
                "ttl_seconds": self.sandbox_ttl_seconds,
                "base_fingerprint": base_fp,
                "sample_object_ids": sample_ids,
            }

    def _tool_sandbox_run_sequence(self, actor: Actor, args: Mapping[str, Any]) -> dict[str, Any]:
        sid = str(args.get("sandbox_id") or "").strip()
        raw_steps = args.get("steps")
        if not sid:
            raise InvariantError("builder_sandbox_run_sequence requires 'sandbox_id'", code="INVALID_PARAMETER")
        if not isinstance(raw_steps, list) or len(raw_steps) == 0:
            raise InvariantError("builder_sandbox_run_sequence requires non-empty 'steps'", code="INVALID_PARAMETER")
        if len(raw_steps) > self.max_sandbox_steps:
            raise InvariantError(
                f"step count {len(raw_steps)} exceeds max_sandbox_steps={self.max_sandbox_steps}",
                code="SANDBOX_STEP_LIMIT_EXCEEDED",
            )

        with self._lock:
            self._reap_expired_sandboxes_unlocked()
            rec = self._sandboxes.get(sid)
            if rec is None:
                raise InvariantError(f"sandbox {sid!r} not found or expired", code="SANDBOX_NOT_FOUND")
            rec.last_used_mono = self._clock()
            display = self.service._merged_display()

            step_results: list[dict[str, Any]] = []
            all_committed = True

            for idx, raw_step in enumerate(raw_steps, start=1):
                if not isinstance(raw_step, Mapping):
                    raise InvariantError(f"step #{idx} must be an object", code="INVALID_PARAMETER")
                action_name = str(raw_step.get("action_name") or "").strip()
                if not action_name:
                    raise InvariantError(f"step #{idx} requires 'action_name'", code="INVALID_PARAMETER")
                params = raw_step.get("params")
                if params is None:
                    params_dict: dict[str, Any] = {}
                elif isinstance(params, Mapping):
                    params_dict = dict(params)
                else:
                    raise InvariantError(f"step #{idx} 'params' must be an object", code="INVALID_PARAMETER")

                step_actor = self._resolve_sandbox_actor(
                    actor,
                    actor_role=raw_step.get("actor_role"),
                    actor_id=raw_step.get("actor_id"),
                )

                # Step A: Zero-side-effect dry-run simulation inside isolated fork
                try:
                    sim = rec.fork_runtime.simulate_action(action_name, params_dict, step_actor)
                except ValidationError as exc:
                    all_committed = False
                    step_results.append(
                        {
                            "step_index": idx,
                            "actor_role": step_actor.role,
                            "action_name": action_name,
                            "status": "REJECTED",
                            "simulated": True,
                            "committed": False,
                            "error_code": "INVALID_PARAMETER",
                            "business_hint": _validation_error_hint(exc, display, rec.fork_runtime.spec),
                            "detail": str(exc),
                            "changes": [],
                        }
                    )
                    break
                except OpenOntologyError as exc:
                    all_committed = False
                    code = (
                        getattr(exc, "code", None)
                        or ("PERMISSION_DENIED" if isinstance(exc, PermissionDeniedError) else None)
                        or ("OBJECT_NOT_FOUND" if isinstance(exc, ObjectNotFoundError) else None)
                        or "SANDBOX_STEP_REJECTED"
                    )
                    hint = _translate_error_hint(code, str(exc), display=display) or _business_hint_for(
                        code, str(exc)
                    )
                    step_results.append(
                        {
                            "step_index": idx,
                            "actor_role": step_actor.role,
                            "action_name": action_name,
                            "status": "REJECTED",
                            "simulated": True,
                            "committed": False,
                            "error_code": code,
                            "business_hint": hint,
                            "detail": str(exc),
                            "changes": [],
                        }
                    )
                    break

                if not sim.valid:
                    all_committed = False
                    code = str(sim.error_code or "SANDBOX_STEP_REJECTED")
                    detail = str(sim.error or code)
                    hint = _translate_error_hint(code, detail, display=display) or _business_hint_for(
                        code, detail
                    )
                    step_results.append(
                        {
                            "step_index": idx,
                            "actor_role": step_actor.role,
                            "action_name": action_name,
                            "status": "REJECTED",
                            "simulated": True,
                            "committed": False,
                            "error_code": code,
                            "business_hint": hint,
                            "detail": detail,
                            "changes": [],
                        }
                    )
                    break

                # Step B: Commit inside the isolated fork so subsequent steps observe mutated fork state
                rec.executed_steps += 1
                run_id = f"{sid}-S{rec.executed_steps}-{uuid.uuid4().hex[:6]}"
                try:
                    run = rec.fork_runtime.submit_action(run_id, action_name, params_dict, step_actor)
                except OpenOntologyError as exc:
                    all_committed = False
                    code = getattr(exc, "code", None) or "SANDBOX_STEP_REJECTED"
                    hint = _translate_error_hint(code, str(exc), display=display) or _business_hint_for(
                        code, str(exc)
                    )
                    step_results.append(
                        {
                            "step_index": idx,
                            "actor_role": step_actor.role,
                            "action_name": action_name,
                            "status": "REJECTED",
                            "simulated": True,
                            "committed": False,
                            "error_code": code,
                            "business_hint": hint,
                            "detail": str(exc),
                            "changes": [],
                        }
                    )
                    break

                diff_dict = run.get("object_diff") or {"object_changes": [], "link_changes": []}
                changes = _diff_summary(
                    diff_dict,
                    title_resolver=self.service._resolve_object_title,
                )
                step_results.append(
                    {
                        "step_index": idx,
                        "actor_role": step_actor.role,
                        "action_name": action_name,
                        "status": str(run.get("status", "COMMITTED")),
                        "simulated": True,
                        "committed": True,
                        "changes": changes,
                    }
                )

            cumulative_diff = self._compute_sandbox_diff(rec.fork_runtime, actor)
            with self.service._lock:
                primary_fp_now = self.service.runtime.state_fingerprint()
            unchanged = primary_fp_now == rec.base_fingerprint
            return {
                "ok": True,
                "sandbox_id": sid,
                "all_committed": all_committed,
                "executed_step_count": len(step_results),
                "step_results": step_results,
                "cumulative_diff": cumulative_diff,
                "primary_fingerprint_unchanged": unchanged,
                "zero_primary_mutation": unchanged,
            }

    def _tool_sandbox_destroy(self, args: Mapping[str, Any]) -> dict[str, Any]:
        sid = str(args.get("sandbox_id") or "").strip()
        if not sid:
            raise InvariantError("builder_sandbox_destroy requires 'sandbox_id'", code="INVALID_PARAMETER")
        with self._lock:
            self._reap_expired_sandboxes_unlocked()
            rec = self._sandboxes.pop(sid, None)
            if rec is None:
                raise InvariantError(f"sandbox {sid!r} not found or expired", code="SANDBOX_NOT_FOUND")
            try:
                rec.fork_runtime.close()
            except Exception:
                pass
            with self.service._lock:
                primary_fp_now = self.service.runtime.state_fingerprint()
            return {
                "ok": True,
                "sandbox_id": sid,
                "destroyed": True,
                "active_sandbox_count": len(self._sandboxes),
                "primary_fingerprint_unchanged": primary_fp_now == rec.base_fingerprint,
            }

    def _tool_simtest_overview(self, actor: Actor) -> dict[str, Any]:
        tester = OntologySimulationTester(self.service)
        ov = tester.get_overview(caller_actor=actor)
        cov = _compact_coverage_dict(ov.get("coverage"))

        def _compact_sc(sc: Mapping[str, Any]) -> dict[str, Any]:
            return {
                "scenario_id": str(sc.get("scenario_id") or ""),
                "title_zh": str(sc.get("title_zh") or ""),
                "category": str(sc.get("category") or ""),
                "description_zh": str(sc.get("description_zh") or "")[:200],
            }

        return {
            "ok": True,
            "topology": ov.get("topology") or {},
            "scenarios": [_compact_sc(s) for s in (ov.get("scenarios") or ())],
            "coverage_scenarios": [_compact_sc(s) for s in (ov.get("coverage_scenarios") or ())],
            "coverage_dimensions": [
                {
                    "dimension_id": d["dimension_id"],
                    "title_zh": d["title_zh"],
                    "total_count": d["total_count"],
                }
                for d in cov["dimensions"]
            ],
            "total_coverage_points": cov["total_count"],
        }

    @staticmethod
    def _merge_coverage_dicts(
        cov_a: Mapping[str, Any] | None,
        cov_b: Mapping[str, Any] | None,
    ) -> dict[str, Any] | None:
        if cov_a is None:
            return dict(cov_b) if cov_b is not None else None
        if cov_b is None:
            return dict(cov_a)
        dims_b = {
            str(d.get("dimension_id") or ""): d
            for d in (cov_b.get("dimensions") or ())
            if isinstance(d, Mapping)
        }
        merged_dims: list[dict[str, Any]] = []
        total_cov = 0
        total_pts = 0
        for da in cov_a.get("dimensions") or ():
            if not isinstance(da, Mapping):
                continue
            did = str(da.get("dimension_id") or "")
            db = dims_b.get(did)
            pts_a = list(da.get("points") or ())
            pts_b = list((db.get("points") if isinstance(db, Mapping) else None) or ())
            if pts_a or pts_b:
                pb_map = {
                    str(p.get("point_id") or ""): p
                    for p in pts_b
                    if isinstance(p, Mapping)
                }
                merged_pts: list[dict[str, Any]] = []
                seen_pids: set[str] = set()
                for pa in pts_a:
                    if not isinstance(pa, Mapping):
                        continue
                    pid = str(pa.get("point_id") or "")
                    seen_pids.add(pid)
                    pb = pb_map.get(pid)
                    is_cov = bool(pa.get("covered", False)) or bool(
                        pb.get("covered", False) if pb else False
                    )
                    hits = int(pa.get("hit_count") or 0) + int(
                        (pb.get("hit_count") if pb else 0) or 0
                    )
                    merged_pts.append({**dict(pa), "covered": is_cov, "hit_count": hits})
                for pid, pb in pb_map.items():
                    if pid not in seen_pids:
                        merged_pts.append(dict(pb))
                d_tot = len(merged_pts)
                d_cov = sum(1 for p in merged_pts if p.get("covered"))
                d_pct = int(round(100.0 * d_cov / d_tot)) if d_tot > 0 else 100
                merged_dims.append(
                    {
                        **dict(da),
                        "covered_count": d_cov,
                        "total_count": d_tot,
                        "coverage_pct": d_pct,
                        "points": merged_pts,
                    }
                )
            else:
                d_tot = max(
                    int(da.get("total_count") or 0),
                    int((db.get("total_count") if db else 0) or 0),
                )
                d_cov = min(
                    d_tot,
                    max(
                        int(da.get("covered_count") or 0),
                        int((db.get("covered_count") if db else 0) or 0),
                    ),
                )
                d_pct = int(round(100.0 * d_cov / d_tot)) if d_tot > 0 else 100
                merged_dims.append(
                    {
                        **dict(da),
                        "covered_count": d_cov,
                        "total_count": d_tot,
                        "coverage_pct": d_pct,
                    }
                )
            total_cov += merged_dims[-1]["covered_count"]
            total_pts += merged_dims[-1]["total_count"]
        if total_pts <= 0:
            total_pts = max(int(cov_a.get("total_count") or 0), int(cov_b.get("total_count") or 0))
            total_cov = min(
                total_pts,
                max(int(cov_a.get("covered_count") or 0), int(cov_b.get("covered_count") or 0)),
            ) if total_pts > 0 else 0
            fallback_pct = max(int(cov_a.get("coverage_pct") or 0), int(cov_b.get("coverage_pct") or 0))
            overall_pct = int(round(100.0 * total_cov / total_pts)) if total_pts > 0 else fallback_pct
        else:
            overall_pct = int(round(100.0 * total_cov / total_pts))
        return {
            "covered_count": total_cov,
            "total_count": total_pts,
            "coverage_pct": overall_pct,
            "dimensions": merged_dims,
        }

    def _prepare_isolated_sim_service(
        self,
        *,
        sim_instance_id: str | None = None,
        source_instance_id: str | None = None,
    ) -> tuple[_IsolatedSimulationService, OntologyRuntime, str, str, str, Path | None, dict[str, Any]]:
        """Clone ledger state and freeze model/display/autonomy/workspace for isolated simtest execution."""
        with self._lock, self.service._lock:
            src_iid = str(source_instance_id or self._active_instance_id or "main").strip().lower()
            if not src_iid or not _INSTANCE_ID_RE.match(src_iid):
                raise InvariantError(
                    f"invalid source_instance_id {source_instance_id!r}",
                    code="INVALID_PARAMETER",
                )
            if sim_instance_id is not None and str(sim_instance_id).strip():
                sim_iid = str(sim_instance_id).strip().lower()
                if not _INSTANCE_ID_RE.match(sim_iid):
                    raise InvariantError(
                        f"invalid instance_id {sim_instance_id!r}",
                        code="INVALID_PARAMETER",
                    )
                if sim_iid == "main" or sim_iid == src_iid:
                    raise InvariantError(
                        "isolated simulation instance_id must not be 'main' or match source_instance_id",
                        code="INVALID_PARAMETER",
                    )
            else:
                sim_iid = f"sim_{uuid.uuid4().hex[:8]}"

            spec_snap = self.service.runtime.spec
            display_snap = copy.deepcopy(self.service._merged_display())
            ws = getattr(self.service, "builder_workspace", None)
            ops_snap = copy.deepcopy(list(ws.list_ops())) if ws is not None else []
            model_id = str(getattr(ws, "model_id", "") or "")
            title_zh = str(getattr(ws, "title_zh", "") or "")
            ws_proxy = _FrozenWorkspaceProxy(ops_snap, model_id=model_id, title_zh=title_zh)

            base_ac = getattr(self.service, "autonomy_controller", None)
            if base_ac is not None and hasattr(base_ac, "policy"):
                pol = base_ac.policy
                pol_copy = pol.model_copy(deep=True) if hasattr(pol, "model_copy") else copy.deepcopy(pol)
                isolated_ac = type(base_ac)(
                    pol_copy,
                    ledger_path=None,
                    escalation_payload_builder=getattr(base_ac, "escalation_payload_builder", None),
                    value_extractor=getattr(base_ac, "value_extractor", None),
                )
            else:
                isolated_ac = None

            sim_db_path: Path | None = None
            if self.ontologies_root is not None:
                mdir = self._active_model_dir_unlocked()
                _ = self._ensure_instances_layout_unlocked(mdir)
                inst_dir = mdir / "instances"
                if src_iid == self._active_instance_id and self.service.runtime.is_open:
                    src_handle: sqlite3.Connection | Path = self.service.runtime.connection
                else:
                    src_db = inst_dir / f"{src_iid}.db"
                    if not src_db.is_file():
                        raise ObjectNotFoundError(f"source instance {src_iid!r} not found")
                    src_handle = src_db
                sim_dir = inst_dir / ".sim_jobs"
                sim_dir.mkdir(parents=True, exist_ok=True)
                sim_db_path = sim_dir / f"{sim_iid}_{uuid.uuid4().hex[:6]}.db"
                self._unlink_sqlite_files(sim_db_path)
                self._backup_sqlite_file(src_handle, sim_db_path)
                isolated_rt = OntologyRuntime(spec_snap, db_path=str(sim_db_path))
                source_fp = isolated_rt.state_fingerprint()
            else:
                if src_iid == self._active_instance_id:
                    src_rt = self.service.runtime
                else:
                    entry = self._memory_instances.get(src_iid)
                    if entry is None or entry.get("runtime") is None:
                        raise ObjectNotFoundError(f"source instance {src_iid!r} not found")
                    src_rt = entry["runtime"]
                source_fp = src_rt.state_fingerprint()
                isolated_rt = OntologyRuntime(spec_snap, db_path=":memory:")
                src_rt._store.copy_to_sqlite(isolated_rt._conn)

            isolated_svc = _IsolatedSimulationService(
                self.service,
                runtime=isolated_rt,
                display=display_snap,
                autonomy_controller=isolated_ac,
                workspace_proxy=ws_proxy,
            )
            return isolated_svc, isolated_rt, sim_iid, src_iid, model_id, sim_db_path, source_fp

    @staticmethod
    def _build_simtest_payload(
        *,
        eff_mode: str,
        raw_verdicts: Sequence[Mapping[str, Any]],
        raw_cov: Mapping[str, Any] | None,
        raw_suspects: Sequence[Mapping[str, Any]],
        primary_fingerprint_unchanged: bool,
        sim_instance_id: str,
        source_instance_id: str,
        elapsed_seconds: float,
    ) -> dict[str, Any]:
        scenario_results: list[dict[str, Any]] = []
        counterexamples: list[dict[str, Any]] = []
        worst_verdict = "PASS"
        for rv in raw_verdicts:
            if not isinstance(rv, Mapping):
                continue
            item, cex = _compact_verdict_item(rv)
            scenario_results.append(item)
            counterexamples.extend(cex)
            if _VERDICT_SEVERITY.get(item["overall_verdict"], 0) > _VERDICT_SEVERITY.get(
                worst_verdict, 0
            ):
                worst_verdict = item["overall_verdict"]

        for sp in raw_suspects:
            if isinstance(sp, Mapping):
                counterexamples.append(
                    {
                        "kind": "missing_invariant_suspect",
                        "action": str(sp.get("action") or ""),
                        "actor_role": str(sp.get("actor_role") or ""),
                        "risk_zh": str(sp.get("risk_zh") or ""),
                    }
                )

        scenario_verdicts = [
            {
                "scenario_id": s["scenario_id"],
                "title_zh": s["title_zh"],
                "verdict": s["overall_verdict"],
                "hard_oracle_passed": s["hard_oracle_passed"],
                "judge_score": s["judge_score"],
                "db_execution_stats": s.get("db_execution_stats") or {},
            }
            for s in scenario_results
        ]
        agg_db_stats = {
            "committed_domain_actions": sum(
                int((s.get("db_execution_stats") or {}).get("committed_domain_actions") or 0)
                for s in scenario_results
            ),
            "created_records": sum(
                int((s.get("db_execution_stats") or {}).get("created_records") or 0)
                for s in scenario_results
            ),
            "domain_updates": sum(
                int((s.get("db_execution_stats") or {}).get("domain_updates") or 0)
                for s in scenario_results
            ),
            "state_transitions": sum(
                int((s.get("db_execution_stats") or {}).get("state_transitions") or 0)
                for s in scenario_results
            ),
            "work_item_actions": sum(
                int((s.get("db_execution_stats") or {}).get("work_item_actions") or 0)
                for s in scenario_results
            ),
        }
        compact_cov = _compact_coverage_dict(raw_cov)
        cov_pct_raw = (compact_cov or {}).get("coverage_pct")
        cov_pct = int(cov_pct_raw) if isinstance(cov_pct_raw, (int, float)) else 0
        derived_summary_out: dict[str, Any] | None = next(
            (
                dict(s["derived_summary"])
                for s in scenario_results
                if isinstance(s.get("derived_summary"), Mapping)
            ),
            None,
        )
        fsm_dim = next(
            (
                d
                for d in ((compact_cov or {}).get("dimensions") or ())
                if isinstance(d, Mapping) and str(d.get("dimension_id") or "") == "fsm_edges"
            ),
            None,
        )
        if derived_summary_out is not None:
            f_hit = int(derived_summary_out.get("fsm_edges_hit") or 0)
            f_tot = int(derived_summary_out.get("fsm_edges_total") or 0)
            f_pct = int(derived_summary_out.get("fsm_path_attainment_pct") or 0)
        elif fsm_dim is not None:
            f_hit = int(fsm_dim.get("covered_count") or 0)
            f_tot = int(fsm_dim.get("total_count") or 0)
            f_pct = int(fsm_dim.get("coverage_pct") or 0)
        else:
            f_hit, f_tot, f_pct = 0, 0, 0
        path_attainment = {
            "fsm_edges_hit": f_hit,
            "fsm_edges_total": f_tot,
            "fsm_path_attainment_pct": f_pct,
        }
        hard_checks_passed = all(bool(s.get("hard_oracle_passed", True)) for s in scenario_results)
        coverage_sufficient = bool(compact_cov is not None and cov_pct >= 60)
        coverage_warning = ""
        if compact_cov is not None and not coverage_sufficient:
            if eff_mode in ("quick", "derived") or len(scenario_results) < 4:
                coverage_warning = (
                    f"【仅局部抽检 · 覆盖不足告警】本次仿真总覆盖率仅 {cov_pct}%（未达 60% 充分门槛），"
                    "当前通过仅代表已抽检场景通过结构校验，不代表全量业务状态流转与跨岗审批已全覆盖；"
                    "请在定稿前运行全面深度覆盖仿真验证。"
                )
            else:
                coverage_warning = (
                    f"【覆盖不足告警】本次仿真总覆盖率仅 {cov_pct}%（未达 60% 充分门槛），"
                    "仍有部分业务状态流转或跨岗协同分支未被实际跑通，建议补充专项测试或完善动作入口后复测。"
                )
        payload_ret: dict[str, Any] = {
            "ok": True,
            "mode": eff_mode,
            "verdict": worst_verdict,
            "overall_verdict": worst_verdict,
            "hard_checks_passed": hard_checks_passed,
            "coverage_sufficient": coverage_sufficient,
            "coverage_warning": coverage_warning,
            "scenario_count": len(scenario_results),
            "db_execution_stats": agg_db_stats,
            "path_attainment": path_attainment,
            "coverage": compact_cov,
            "primary_fingerprint_unchanged": bool(primary_fingerprint_unchanged),
            "isolated_ledger_unchanged": True,
            "sim_instance_id": sim_instance_id,
            "source_instance_id": source_instance_id,
            "elapsed_seconds": round(max(0.0, float(elapsed_seconds)), 2),
            "scenario_verdicts": scenario_verdicts,
            "scenario_results": scenario_results,
            "counterexamples": counterexamples[:15],
            "missing_invariant_suspects": [dict(s) for s in raw_suspects[:10] if isinstance(s, Mapping)],
        }
        if derived_summary_out is not None:
            payload_ret["derived_summary"] = derived_summary_out
        return payload_ret

    @staticmethod
    def _normalize_custom_stimuli(
        custom_stim: Any = None,
        custom_stimuli: Any = None,
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        raw_items: list[Any] = []
        if custom_stim is not None:
            if not isinstance(custom_stim, Mapping):
                raise InvariantError("custom_stimulus must be an object", code="INVALID_PARAMETER")
            raw_items.append(custom_stim)
        if custom_stimuli is not None:
            if not isinstance(custom_stimuli, (list, tuple)):
                raise InvariantError("custom_stimuli must be an array", code="INVALID_PARAMETER")
            raw_items.extend(custom_stimuli[:12])
        for idx, item in enumerate(raw_items):
            if not isinstance(item, Mapping):
                raise InvariantError(f"custom_stimuli[{idx}] must be an object", code="INVALID_PARAMETER")
            raw_msgs = item.get("messages")
            messages_clean: list[str] = []
            if raw_msgs is not None:
                if not isinstance(raw_msgs, (list, tuple)):
                    raise InvariantError(
                        f"custom_stimuli[{idx}].messages must be an array of strings",
                        code="INVALID_PARAMETER",
                    )
                messages_clean = [str(m).strip() for m in raw_msgs if str(m).strip()][:6]
            raw_seeds = item.get("seed_overrides")
            seed_overrides_clean: list[SeedOverrideSpec] = []
            if raw_seeds is not None:
                if not isinstance(raw_seeds, (list, tuple)):
                    raise InvariantError(
                        f"custom_stimuli[{idx}].seed_overrides must be an array",
                        code="INVALID_PARAMETER",
                    )
                for s_idx, s_raw in enumerate(raw_seeds[:12]):
                    try:
                        seed_overrides_clean.append(SeedOverrideSpec.model_validate(s_raw))
                    except Exception as exc:
                        raise InvariantError(
                            f"custom_stimuli[{idx}].seed_overrides[{s_idx}] is invalid: {exc}",
                            code="INVALID_PARAMETER",
                        ) from exc

            raw_steps = item.get("internal_steps")
            internal_steps_clean: list[InternalStepSpec] = []
            if raw_steps is not None:
                if not isinstance(raw_steps, (list, tuple)):
                    raise InvariantError(
                        f"custom_stimuli[{idx}].internal_steps must be an array",
                        code="INVALID_PARAMETER",
                    )
                for st_idx, st_raw in enumerate(raw_steps[:20]):
                    try:
                        internal_steps_clean.append(InternalStepSpec.model_validate(st_raw))
                    except Exception as exc:
                        raise InvariantError(
                            f"custom_stimuli[{idx}].internal_steps[{st_idx}] is invalid: {exc}",
                            code="INVALID_PARAMETER",
                        ) from exc

            msg = str(item.get("message") or "").strip()
            if not msg and messages_clean:
                msg = messages_clean[0]
            title_zh_clean = str(item.get("title_zh") or "").strip()
            if not msg and internal_steps_clean:
                msg = title_zh_clean or f"自定义内部动作链（{len(internal_steps_clean)} 步）"
            if not msg:
                raise InvariantError(
                    "custom_stimulus/custom_stimuli items require non-empty 'message', 'messages', or 'internal_steps'",
                    code="INVALID_PARAMETER",
                )
            exp_obj: ScenarioExpectation | None = None
            raw_exp = item.get("expectation")
            if raw_exp is not None:
                try:
                    exp_obj = ScenarioExpectation.model_validate(raw_exp)
                except Exception as exc:
                    raise InvariantError(
                        f"custom_stimuli[{idx}].expectation is invalid: {exc}",
                        code="INVALID_PARAMETER",
                    ) from exc
            if messages_clean and "turns" not in item:
                turns = len(messages_clean)
            else:
                turns = int(item.get("turns") or 2)
            out.append(
                {
                    "scenario_id": str(item.get("scenario_id") or f"custom_stimulus_{idx + 1}").strip(),
                    "title_zh": title_zh_clean,
                    "external_role": (str(item["external_role"]).strip() if item.get("external_role") else None),
                    "target_role": (str(item["target_role"]).strip() if item.get("target_role") else None),
                    "message": msg,
                    "messages": messages_clean,
                    "seed_overrides": seed_overrides_clean,
                    "internal_steps": internal_steps_clean,
                    "expectation": exp_obj,
                    "turns": max(1, min(6, turns)),
                }
            )
        return out

    def _execute_simtest_plan(
        self,
        tester: OntologySimulationTester,
        actor: Actor,
        *,
        mode_arg: str,
        raw_sids: Any,
        custom_stim: Mapping[str, Any] | None,
        custom_stimuli: Sequence[Mapping[str, Any]] | None = None,
        should_stop: Callable[[], str | None] | None = None,
        on_progress: Callable[..., None] | None = None,
    ) -> tuple[str, list[dict[str, Any]], Mapping[str, Any] | None, list[dict[str, Any]]]:
        fast_model: str | None = "deepseek-flash" if mode_arg == "quick" else None
        is_unpatched_runner = (
            "run_simulation" not in tester.__dict__
            and type(tester).run_simulation is _ORIG_SIMTEST_RUN_SIMULATION
        )

        def _check_stop() -> None:
            if should_stop is not None:
                reason = should_stop()
                if reason is not None:
                    raise _SimtestStopError(reason)

        def _run_req(req: SimulationTestRequest) -> dict[str, Any]:
            _check_stop()
            if not is_unpatched_runner:
                res = tester.run_simulation(req, caller_actor=actor)
                if on_progress is not None and isinstance(res, Mapping):
                    if isinstance(res.get("coverage"), Mapping):
                        on_progress(coverage=res["coverage"])
                    vs = res.get("verdicts")
                    if isinstance(vs, list) and vs:
                        for v in vs:
                            if isinstance(v, Mapping):
                                on_progress(verdict=v)
                    elif isinstance(res.get("verdict"), Mapping):
                        on_progress(verdict=res)
                _check_stop()
                return res

            last_verdict: dict[str, Any] | None = None
            all_verdicts: list[dict[str, Any]] = []
            suite_done: dict[str, Any] | None = None
            gen = tester.stream_simulation(req, caller_actor=actor)
            try:
                for ev_name, ev_data in gen:
                    if isinstance(ev_data, Mapping) and ev_data.get("scenario_id") and on_progress is not None:
                        on_progress(current_scenario_id=str(ev_data.get("scenario_id") or ""))
                    if ev_name == "coverage_update" and isinstance(ev_data, Mapping) and on_progress is not None:
                        on_progress(coverage=ev_data)
                    elif ev_name == "verdict" and isinstance(ev_data, Mapping):
                        v_copy = dict(ev_data)
                        last_verdict = v_copy
                        all_verdicts.append(v_copy)
                        if on_progress is not None:
                            on_progress(verdict=v_copy)
                    elif ev_name == "done" and isinstance(ev_data, Mapping):
                        suite_done = dict(ev_data)
                        if on_progress is not None and isinstance(suite_done.get("coverage"), Mapping):
                            on_progress(coverage=suite_done["coverage"])
                    _check_stop()
            finally:
                try:
                    gen.close()
                except Exception:
                    pass

            if req.mode in ("suite", "coverage_suite", "llm_dual_exploration"):
                if suite_done and isinstance(suite_done.get("suite_summary"), list):
                    order_map = {
                        str(r.get("scenario_id") or ""): i
                        for i, r in enumerate(suite_done["suite_summary"])
                    }
                    all_verdicts.sort(
                        key=lambda v: order_map.get(str(v.get("scenario_id") or ""), 9999)
                    )
                    if all_verdicts:
                        last_verdict = all_verdicts[-1]
                return {
                    "ok": True,
                    "mode": req.mode,
                    **(suite_done or {}),
                    "verdicts": all_verdicts,
                    "last_verdict": last_verdict,
                }
            return last_verdict or {"ok": False, "error": "simulation produced no verdict"}

        stim_list = self._normalize_custom_stimuli(custom_stim, custom_stimuli)
        if stim_list:
            custom_reqs = [
                (
                    st_i,
                    SimulationTestRequest(
                        mode="custom",
                        scenario_id=st_i["scenario_id"],
                        external_role=st_i["external_role"],
                        target_role=st_i["target_role"],
                        message=st_i["message"],
                        messages=list(st_i.get("messages") or ()),
                        seed_overrides=list(st_i.get("seed_overrides") or ()),
                        internal_steps=list(st_i.get("internal_steps") or ()),
                        expectation=st_i.get("expectation"),
                        max_turns=st_i["turns"],
                        judge_model=fast_model,
                        explorer_model=fast_model,
                    ),
                )
                for st_i in stim_list
            ]
            verdicts_acc: list[dict[str, Any]] = []
            merged_cov: Mapping[str, Any] | None = None
            suspects_acc: list[dict[str, Any]] = []

            def _absorb_res(res_obj: Mapping[str, Any]) -> None:
                nonlocal merged_cov
                merged_cov = self._merge_coverage_dicts(merged_cov, res_obj.get("coverage"))
                for sp in res_obj.get("missing_invariant_suspects") or ():
                    if sp not in suspects_acc:
                        suspects_acc.append(sp)

            if isinstance(raw_sids, list) and len(raw_sids) > 0:
                clean_sids = [str(s).strip() for s in raw_sids if str(s).strip()][:12]
                for sid in clean_sids:
                    if on_progress is not None:
                        on_progress(current_scenario_id=sid)
                    s_req = SimulationTestRequest(
                        mode="scenario",
                        scenario_id=sid,
                        judge_model=fast_model,
                        explorer_model=fast_model,
                    )
                    s_res = _run_req(s_req)
                    verdicts_acc.append(s_res)
                    _absorb_res(s_res)
            elif len(stim_list) == 1:
                sim_mode_base = "coverage_suite" if mode_arg == "full" else "suite"
                suite_req = SimulationTestRequest(
                    mode=sim_mode_base,
                    judge_model=fast_model,
                    explorer_model=fast_model,
                )
                suite_res = _run_req(suite_req)
                suite_verdicts = list(suite_res.get("verdicts") or ())
                if not suite_verdicts and isinstance(suite_res.get("last_verdict"), Mapping):
                    suite_verdicts = [dict(suite_res["last_verdict"])]
                verdicts_acc.extend(suite_verdicts)
                _absorb_res(suite_res)

            for idx_c, (st_meta, c_req) in enumerate(custom_reqs):
                if on_progress is not None:
                    on_progress(current_scenario_id=st_meta["scenario_id"])
                c_res = _run_req(c_req)
                if isinstance(c_res, Mapping):
                    c_item = dict(c_res)
                    if len(custom_reqs) > 1 or st_meta.get("scenario_id") != "custom_stimulus_1":
                        if not c_item.get("scenario_id") or str(c_item.get("scenario_id")) in (
                            "custom_external_stimulus",
                            "custom_internal_steps",
                            "happy_path",
                        ):
                            c_item["scenario_id"] = st_meta["scenario_id"]
                    if st_meta.get("title_zh"):
                        c_item["title_zh"] = st_meta["title_zh"]
                    elif len(custom_reqs) > 1:
                        c_item["title_zh"] = f"自定义剧本 {idx_c + 1}：{st_meta['message'][:28]}"
                    verdicts_acc.append(c_item)
                    _absorb_res(c_item)
            eff_ret_mode = "custom" if (isinstance(raw_sids, list) and len(raw_sids) > 0) or len(stim_list) > 1 else mode_arg
            return (eff_ret_mode, verdicts_acc, merged_cov, suspects_acc)

        if isinstance(raw_sids, list) and len(raw_sids) > 0:
            clean_sids = [str(s).strip() for s in raw_sids if str(s).strip()][:12]
            verdicts_out: list[dict[str, Any]] = []
            last_cov: Mapping[str, Any] | None = None
            suspects: list[dict[str, Any]] = []
            for sid in clean_sids:
                if on_progress is not None:
                    on_progress(current_scenario_id=sid)
                req = SimulationTestRequest(
                    mode="scenario",
                    scenario_id=sid,
                    judge_model=fast_model,
                    explorer_model=fast_model,
                )
                res = _run_req(req)
                verdicts_out.append(res)
                last_cov = self._merge_coverage_dicts(last_cov, res.get("coverage"))
                for sp in res.get("missing_invariant_suspects") or ():
                    if sp not in suspects:
                        suspects.append(sp)
            return ("scenario", verdicts_out, last_cov, suspects)

        if mode_arg == "derived":
            if on_progress is not None:
                on_progress(current_scenario_id="derived_model_sweep")
            d_req = SimulationTestRequest(mode="derived")
            d_res = _run_req(d_req)
            d_list = (
                [dict(d_res)]
                if isinstance(d_res, Mapping) and isinstance(d_res.get("verdict"), Mapping)
                else [dict(x) for x in (d_res.get("verdicts") or ()) if isinstance(x, Mapping)]
                if isinstance(d_res, Mapping)
                else []
            )
            return (
                "derived",
                d_list,
                d_res.get("coverage") if isinstance(d_res, Mapping) else None,
                list((d_res.get("missing_invariant_suspects") if isinstance(d_res, Mapping) else None) or ()),
            )

        sim_mode = "coverage_suite" if mode_arg == "full" else "suite"
        req = SimulationTestRequest(
            mode=sim_mode,
            judge_model=fast_model,
            explorer_model=fast_model,
        )
        res = _run_req(req)
        verdicts_list = list(res.get("verdicts") or ())
        if not verdicts_list and isinstance(res.get("last_verdict"), Mapping):
            verdicts_list = [dict(res["last_verdict"])]
        merged_cov_q = res.get("coverage")
        suspects_q = list(res.get("missing_invariant_suspects") or ())
        if mode_arg == "quick":
            if on_progress is not None:
                on_progress(current_scenario_id="derived_model_sweep")
            d_req = SimulationTestRequest(mode="derived")
            d_res = _run_req(d_req)
            if isinstance(d_res, Mapping) and d_res.get("verdict"):
                verdicts_list.append(dict(d_res))
                merged_cov_q = self._merge_coverage_dicts(merged_cov_q, d_res.get("coverage"))
                for sp in d_res.get("missing_invariant_suspects") or ():
                    if sp not in suspects_q:
                        suspects_q.append(sp)
        return (
            mode_arg,
            verdicts_list,
            merged_cov_q,
            suspects_q,
        )

    def _format_simtest_job_payload(
        self,
        rec: _SimtestJobRecord,
        *,
        job_op: str,
    ) -> dict[str, Any]:
        with self._simtest_jobs_lock:
            now_mono = self._clock()
            end_mono = rec.finished_at_mono if rec.finished_at_mono is not None else now_mono
            elapsed = max(0.0, end_mono - rec.started_at_mono)
            base: dict[str, Any] = {
                "ok": True,
                "job_op": job_op,
                "job_id": rec.job_id,
                "status": rec.status,
                "mode": rec.mode,
                "model_id": rec.model_id,
                "source_instance_id": rec.source_instance_id,
                "sim_instance_id": rec.sim_instance_id,
                "elapsed_seconds": round(elapsed, 2),
                "timeout_seconds": rec.timeout_seconds,
                "completed_scenarios": rec.completed_scenarios,
                "total_scenarios": rec.total_scenarios,
                "current_scenario_id": rec.current_scenario_id,
                "cancel_requested": rec.cancel_requested,
            }
            if rec.status == "completed":
                report = self._build_simtest_payload(
                    eff_mode=rec.effective_mode,
                    raw_verdicts=rec.verdicts,
                    raw_cov=rec.coverage,
                    raw_suspects=rec.missing_invariant_suspects,
                    primary_fingerprint_unchanged=rec.primary_fingerprint_unchanged,
                    sim_instance_id=rec.sim_instance_id,
                    source_instance_id=rec.source_instance_id,
                    elapsed_seconds=elapsed,
                )
                return {**report, **base, "status": "completed", "job_op": job_op}
            if rec.status in ("failed", "timeout", "cancelled"):
                base["error"] = rec.error or rec.status
                base["verdict"] = rec.overall_verdict
                base["overall_verdict"] = rec.overall_verdict
                if rec.coverage is not None:
                    base["coverage"] = _compact_coverage_dict(rec.coverage)
                if rec.verdicts:
                    partial_items = [_compact_verdict_item(v)[0] for v in rec.verdicts if isinstance(v, Mapping)]
                    base["scenario_results"] = partial_items
                    base["scenario_count"] = len(partial_items)
                return base
            if rec.coverage is not None:
                base["coverage"] = _compact_coverage_dict(rec.coverage)
            return base

    def _start_simtest_job(
        self,
        actor: Actor,
        *,
        mode_arg: str,
        raw_sids: Any,
        custom_stim: Mapping[str, Any] | None,
        custom_stimuli: Sequence[Mapping[str, Any]] | None = None,
        eff_timeout: float,
        sim_instance_id: str | None,
        source_instance_id: str | None,
    ) -> _SimtestJobRecord:
        stim_norm = self._normalize_custom_stimuli(custom_stim, custom_stimuli)
        (
            isolated_svc,
            isolated_rt,
            sim_iid,
            src_iid,
            model_id,
            sim_db_path,
            source_fp,
        ) = self._prepare_isolated_sim_service(
            sim_instance_id=sim_instance_id,
            source_instance_id=source_instance_id,
        )
        tester = OntologySimulationTester(isolated_svc)
        clean_sids = (
            [str(s).strip() for s in raw_sids if str(s).strip()][:12]
            if isinstance(raw_sids, list) and len(raw_sids) > 0
            else []
        )
        try:
            if clean_sids:
                total_sc = len(clean_sids) + len(stim_norm)
            elif len(stim_norm) > 1:
                total_sc = len(stim_norm)
            elif mode_arg == "derived":
                total_sc = 1
            else:
                ov = tester.get_overview(caller_actor=actor)
                if mode_arg == "full":
                    total_sc = (
                        len(ov.get("scenarios") or ())
                        + len(ov.get("coverage_scenarios") or ())
                        + len(stim_norm)
                    )
                else:
                    total_sc = len(ov.get("scenarios") or ()) + 1
        except Exception:
            total_sc = len(clean_sids) + len(stim_norm)

        started_mono = self._clock()
        job_id = f"simjob_{uuid.uuid4().hex[:10]}"
        done_event = threading.Event()
        rec = _SimtestJobRecord(
            job_id=job_id,
            mode=mode_arg,
            source_instance_id=src_iid,
            sim_instance_id=sim_iid,
            model_id=model_id,
            status="running",
            started_at_mono=started_mono,
            deadline_mono=started_mono + float(eff_timeout),
            timeout_seconds=float(eff_timeout),
            scenario_ids=clean_sids,
            done_event=done_event,
            total_scenarios=total_sc,
            isolated_db_path=sim_db_path,
        )
        with self._simtest_jobs_lock:
            if len(self._simtest_jobs) >= 32:
                finished_keys = [
                    k
                    for k, v in self._simtest_jobs.items()
                    if v.status != "running"
                ]
                for k in finished_keys[:-16]:
                    self._simtest_jobs.pop(k, None)
            self._simtest_jobs[job_id] = rec

        def _should_stop() -> str | None:
            if rec.cancel_requested:
                return "cancelled"
            if self._clock() >= rec.deadline_mono:
                return "timeout"
            return None

        def _on_progress(
            *,
            current_scenario_id: str | None = None,
            coverage: Mapping[str, Any] | None = None,
            verdict: Mapping[str, Any] | None = None,
        ) -> None:
            with self._simtest_jobs_lock:
                if current_scenario_id:
                    rec.current_scenario_id = current_scenario_id
                if coverage is not None:
                    rec.coverage = dict(coverage)
                if verdict is not None:
                    rec.verdicts.append(dict(verdict))
                    rec.completed_scenarios = len(rec.verdicts)
                    if rec.completed_scenarios > rec.total_scenarios:
                        rec.total_scenarios = rec.completed_scenarios
                    item, _ = _compact_verdict_item(verdict)
                    if _VERDICT_SEVERITY.get(item["overall_verdict"], 0) > _VERDICT_SEVERITY.get(
                        rec.overall_verdict, 0
                    ):
                        rec.overall_verdict = item["overall_verdict"]

        def _worker() -> None:
            try:
                eff_mode, raw_verdicts, raw_cov, raw_suspects = self._execute_simtest_plan(
                    tester,
                    actor,
                    mode_arg=mode_arg,
                    raw_sids=clean_sids,
                    custom_stim=custom_stim,
                    custom_stimuli=custom_stimuli,
                    should_stop=_should_stop,
                    on_progress=_on_progress,
                )
                iso_fp_after = isolated_rt.state_fingerprint()
                with self._simtest_jobs_lock:
                    if rec.cancel_requested or rec.status == "cancelled":
                        rec.status = "cancelled"
                        rec.error = rec.error or "cancelled by caller"
                    else:
                        rec.status = "completed"
                        rec.effective_mode = eff_mode
                        rec.verdicts = [dict(v) for v in raw_verdicts if isinstance(v, Mapping)]
                        rec.coverage = dict(raw_cov) if isinstance(raw_cov, Mapping) else rec.coverage
                        rec.missing_invariant_suspects = [
                            dict(s) for s in raw_suspects if isinstance(s, Mapping)
                        ]
                        rec.completed_scenarios = len(rec.verdicts)
                        if rec.total_scenarios < rec.completed_scenarios:
                            rec.total_scenarios = rec.completed_scenarios
                        rec.primary_fingerprint_unchanged = source_fp == iso_fp_after
                    rec.finished_at_mono = rec.finished_at_mono or self._clock()
            except _SimtestStopError as stop_exc:
                with self._simtest_jobs_lock:
                    if stop_exc.reason == "timeout" and not rec.cancel_requested:
                        rec.status = "timeout"
                        rec.error = f"simulation timed out after {rec.timeout_seconds}s"
                    else:
                        rec.status = "cancelled"
                        rec.error = rec.error or "cancelled by caller"
                    rec.finished_at_mono = rec.finished_at_mono or self._clock()
            except Exception as exc:
                with self._simtest_jobs_lock:
                    if rec.cancel_requested or rec.status == "cancelled":
                        rec.status = "cancelled"
                        rec.error = rec.error or "cancelled by caller"
                    else:
                        rec.status = "failed"
                        rec.error = f"{type(exc).__name__}: {exc}"
                    rec.finished_at_mono = rec.finished_at_mono or self._clock()
            finally:
                try:
                    isolated_rt.close()
                except Exception:
                    pass
                if sim_db_path is not None:
                    try:
                        self._unlink_sqlite_files(sim_db_path)
                    except Exception:
                        pass
                done_event.set()

        th = threading.Thread(
            target=_worker,
            name=f"oo-simtest-{job_id}",
            daemon=True,
        )
        rec.thread = th
        th.start()
        return rec

    def _tool_simtest_run(self, actor: Actor, args: Mapping[str, Any]) -> dict[str, Any]:
        job_op = str(args.get("job_op") or "run").strip().lower()
        if job_op not in ("run", "start", "wait", "status", "cancel"):
            raise InvariantError(f"invalid job_op {job_op!r}", code="INVALID_PARAMETER")

        if job_op == "status":
            raw_job_id = str(args.get("job_id") or "").strip()
            if not raw_job_id:
                with self._simtest_jobs_lock:
                    records = sorted(
                        self._simtest_jobs.values(),
                        key=lambda r: r.started_at_mono,
                        reverse=True,
                    )[:20]
                return {
                    "ok": True,
                    "job_op": "status",
                    "active_count": sum(1 for r in records if r.status == "running"),
                    "jobs": [
                        {
                            "job_id": r.job_id,
                            "status": r.status,
                            "mode": r.mode,
                            "model_id": r.model_id,
                            "source_instance_id": r.source_instance_id,
                            "sim_instance_id": r.sim_instance_id,
                            "completed_scenarios": r.completed_scenarios,
                            "total_scenarios": r.total_scenarios,
                            "elapsed_seconds": round(
                                max(0.0, (r.finished_at_mono or self._clock()) - r.started_at_mono),
                                2,
                            ),
                            "overall_verdict": r.overall_verdict,
                        }
                        for r in records
                    ],
                }
            with self._simtest_jobs_lock:
                rec = self._simtest_jobs.get(raw_job_id)
            if rec is None:
                raise ObjectNotFoundError(f"simtest job {raw_job_id!r} not found")
            return self._format_simtest_job_payload(rec, job_op="status")

        if job_op == "wait":
            raw_job_id = str(args.get("job_id") or "").strip()
            if not raw_job_id:
                raise InvariantError("wait requires non-empty 'job_id'", code="INVALID_PARAMETER")
            with self._simtest_jobs_lock:
                rec = self._simtest_jobs.get(raw_job_id)
            if rec is None:
                raise ObjectNotFoundError(f"simtest job {raw_job_id!r} not found")
            raw_wait = args.get("wait_seconds")
            wait_s = 60.0 if raw_wait is None else max(0.0, min(float(raw_wait), 120.0))
            rec.done_event.wait(timeout=wait_s)
            return self._format_simtest_job_payload(rec, job_op="wait")

        if job_op == "cancel":
            raw_job_id = str(args.get("job_id") or "").strip()
            if not raw_job_id:
                raise InvariantError("cancel requires non-empty 'job_id'", code="INVALID_PARAMETER")
            with self._simtest_jobs_lock:
                rec = self._simtest_jobs.get(raw_job_id)
                if rec is None:
                    raise ObjectNotFoundError(f"simtest job {raw_job_id!r} not found")
                rec.cancel_requested = True
                if rec.status == "running":
                    rec.status = "cancelled"
                    rec.error = rec.error or "cancelled by caller"
                    rec.finished_at_mono = rec.finished_at_mono or self._clock()
                    rec.done_event.set()
            return self._format_simtest_job_payload(rec, job_op="cancel")

        raw_sids = args.get("scenario_ids")
        custom_stim = args.get("custom_stimulus")
        custom_stim_list = args.get("custom_stimuli")
        self._normalize_custom_stimuli(custom_stim, custom_stim_list)
        mode_arg = str(args.get("mode") or "quick").strip().lower()
        if mode_arg not in ("quick", "full", "derived"):
            raise InvariantError(f"invalid simtest mode {mode_arg!r}", code="INVALID_PARAMETER")

        raw_timeout = args.get("timeout_seconds")
        if raw_timeout is not None:
            eff_timeout = max(5.0, min(float(raw_timeout), 7200.0))
        elif mode_arg == "derived":
            eff_timeout = min(float(self.simtest_timeout_seconds), 60.0)
        elif mode_arg == "quick":
            eff_timeout = min(float(self.simtest_timeout_seconds), 180.0)
        else:
            eff_timeout = float(self.simtest_timeout_seconds)

        sim_instance_arg = str(args.get("instance_id")).strip() if args.get("instance_id") else None
        src_instance_arg = (
            str(args.get("source_instance_id")).strip() if args.get("source_instance_id") else None
        )

        if job_op == "start":
            rec = self._start_simtest_job(
                actor,
                mode_arg=mode_arg,
                raw_sids=raw_sids,
                custom_stim=custom_stim,
                custom_stimuli=custom_stim_list,
                eff_timeout=eff_timeout,
                sim_instance_id=sim_instance_arg,
                source_instance_id=src_instance_arg,
            )
            return self._format_simtest_job_payload(rec, job_op="start")

        # Synchronous backward-compatible path (job_op == "run")
        with self.service._lock:
            fp_before = self.service.runtime.state_fingerprint()

        (
            isolated_svc,
            isolated_rt,
            sim_iid,
            src_iid,
            _model_id,
            sim_db_path,
            _source_fp,
        ) = self._prepare_isolated_sim_service(
            sim_instance_id=sim_instance_arg,
            source_instance_id=src_instance_arg,
        )
        tester = OntologySimulationTester(isolated_svc)
        started_mono = self._clock()
        deadline_mono = started_mono + float(eff_timeout)
        pool = ThreadPoolExecutor(max_workers=1)
        try:
            def _sync_should_stop() -> str | None:
                if self._clock() >= deadline_mono:
                    return "timeout"
                return None

            fut = pool.submit(
                self._execute_simtest_plan,
                tester,
                actor,
                mode_arg=mode_arg,
                raw_sids=raw_sids,
                custom_stim=custom_stim,
                custom_stimuli=custom_stim_list,
                should_stop=_sync_should_stop,
            )
            try:
                eff_mode, raw_verdicts, raw_cov, raw_suspects = fut.result(timeout=eff_timeout)
            except FutureTimeoutError:
                raise InvariantError(
                    f"simulation timed out after {eff_timeout}s",
                    code="SIMTEST_TIMEOUT",
                ) from None
            except _SimtestStopError as stop_exc:
                if stop_exc.reason == "timeout":
                    raise InvariantError(
                        f"simulation timed out after {eff_timeout}s",
                        code="SIMTEST_TIMEOUT",
                    ) from None
                raise
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
            try:
                isolated_rt.close()
            except Exception:
                pass
            if sim_db_path is not None:
                try:
                    self._unlink_sqlite_files(sim_db_path)
                except Exception:
                    pass

        with self.service._lock:
            fp_after = self.service.runtime.state_fingerprint()

        return self._build_simtest_payload(
            eff_mode=eff_mode,
            raw_verdicts=raw_verdicts,
            raw_cov=raw_cov,
            raw_suspects=raw_suspects,
            primary_fingerprint_unchanged=(fp_before == fp_after),
            sim_instance_id=sim_iid,
            source_instance_id=src_iid,
            elapsed_seconds=(self._clock() - started_mono),
        )

    def _feedback_summary_unlocked(self) -> dict[str, int]:
        all_entries = self.service.gradient_ledger.list_entries()
        return {
            "total_count": len(all_entries),
            "open_count": sum(1 for e in all_entries if e.triage_status == "OPEN"),
            "adopted_count": sum(1 for e in all_entries if e.triage_status == "ADOPTED_FOR_M1"),
            "overlay_count": sum(1 for e in all_entries if e.triage_status == "KEPT_AS_OVERLAY"),
            "dismissed_count": sum(1 for e in all_entries if e.triage_status == "DISMISSED"),
        }

    def _tool_list_feedback(self, args: Mapping[str, Any]) -> dict[str, Any]:
        raw_status = args.get("status")
        status_filter: str | None = None
        if raw_status is not None and str(raw_status).strip():
            cand = str(raw_status).strip().upper()
            if cand not in _VALID_FEEDBACK_STATUSES:
                raise InvariantError(f"invalid feedback status {raw_status!r}", code="INVALID_PARAMETER")
            status_filter = cand

        with self.service._lock:
            display = self.service._merged_display()
            act_labels = display.get("actions") or {}
            obj_labels = display.get("objects") or {}
            role_labels = display.get("roles") or {}
            filtered = self.service.gradient_ledger.list_entries(status=status_filter)
            items = [
                {
                    **e.model_dump(mode="json"),
                    "action_label": str(act_labels.get(e.action) or e.action),
                    "target_object_label": str(obj_labels.get(e.target_object_type) or e.target_object_type),
                    "actor_role_label": str(role_labels.get(e.actor_role) or e.actor_role),
                }
                for e in filtered
            ]
            return {
                "ok": True,
                "summary": self._feedback_summary_unlocked(),
                "items": items,
            }

    def _tool_triage_feedback(self, actor: Actor, args: Mapping[str, Any]) -> dict[str, Any]:
        entry_id = str(args.get("entry_id") or "").strip()
        raw_status = str(args.get("triage_status") or "").strip().upper()
        note = str(args.get("note") or "").strip()
        if not entry_id:
            raise InvariantError("builder_triage_feedback requires 'entry_id'", code="INVALID_PARAMETER")
        if raw_status not in _VALID_FEEDBACK_STATUSES:
            raise InvariantError(
                f"invalid triage_status {raw_status!r}; expected one of {sorted(_VALID_FEEDBACK_STATUSES)}",
                code="INVALID_PARAMETER",
            )
        with self.service._lock:
            updated = self.service.gradient_ledger.triage(
                entry_id,
                status=raw_status,  # type: ignore[arg-type]
                note=note,
                actor_id=actor.actor_id,
            )
            return {
                "ok": True,
                "entry": updated.model_dump(mode="json"),
                "summary": self._feedback_summary_unlocked(),
            }

    def _resolve_workspace_artifact_path(
        self,
        raw_path: Any,
        *,
        default_relative: str,
        required_suffix: str,
    ) -> tuple[Path, str]:
        root = self.workspace_root.resolve()
        raw_str = str(raw_path or "").strip()
        if not raw_str:
            candidate = (root / default_relative).resolve()
        else:
            p = Path(raw_str)
            candidate = p.resolve() if p.is_absolute() else (root / p).resolve()
        if not candidate.is_relative_to(root):
            raise InvariantError(
                f"artifact path {raw_str!r} escapes workspace root {str(root)!r}",
                code="EXPORT_PATH_FORBIDDEN",
            )
        if candidate.suffix.lower() != required_suffix.lower():
            raise InvariantError(
                f"artifact path must end with {required_suffix!r}, got {candidate.name!r}",
                code="INVALID_PARAMETER",
            )
        candidate.parent.mkdir(parents=True, exist_ok=True)
        rel_str = candidate.relative_to(root).as_posix()
        return candidate, rel_str

    def _build_handoff_markdown(
        self,
        bp: Mapping[str, Any],
        health: Mapping[str, Any],
        ops: Sequence[Mapping[str, Any]],
        py_rel_path: str,
    ) -> str:
        spec_name = str(bp.get("spec_name") or "business_model")
        spec_ver = str(bp.get("spec_version") or "1.0.0")
        verdict = str(health.get("verdict") or "HEALTHY")
        summary = bp.get("summary") or {}

        lines: list[str] = [
            f"# 业务模型扩展与研发交接说明书（{spec_name}）",
            "",
            "## 1. 模型变更总览",
            f"- 模型标识：`{spec_name}`（版本 `{spec_ver}`）",
            f"- 静态健康体检结论：**{verdict}**",
            f"- 当前规模：{summary.get('object_type_count', 0)} 类业务对象 · "
            f"{summary.get('link_count', 0)} 条对象关联 · "
            f"{summary.get('action_count', 0)} 项业务动作 · "
            f"{len(bp.get('roles') or ())} 个岗位角色",
            f"- 本次工作台已生效扩展数：**{len(ops)} 项**",
            f"- 对应原生扩展代码文件：`{py_rel_path}`",
            "",
            "## 2. 已生效业务模型扩展清单",
        ]
        if not ops:
            lines.append("- 当前会话暂无新增在线扩展操作，导出为基座恒等扩展模板。")
        else:
            lines.append("| 序号 | 操作类型 | 业务摘要 |")
            lines.append("| --- | --- | --- |")
            for idx, op in enumerate(ops, start=1):
                lines.append(
                    f"| {idx} | `{op.get('op', '')}` | {op.get('summary') or op.get('label_zh') or ''} |"
                )

        lines.extend(["", "## 3. 涉及业务对象与字段脱敏边界"])
        masked_rows: list[str] = []
        for ot in bp.get("object_types") or ():
            ot_label = str(ot.get("display_label") or ot.get("name") or "")
            enriched = self._enrich_object_fields(ot)
            for fld in enriched:
                if fld["masked"]:
                    roles_txt = "、".join(fld["masked_allowed_roles"] or []) or "无"
                    masked_rows.append(f"| {ot_label} | {fld['display_label']} | {roles_txt} |")
        if masked_rows:
            lines.append("| 业务对象 | 敏感字段 | 允许明文查看岗位 |")
            lines.append("| --- | --- | --- |")
            lines.extend(masked_rows)
        else:
            lines.append("- 当前模型未配置列级脱敏字段。")

        lines.extend(
            [
                "",
                "## 4. 复杂规则研发交接规范（由 IT 研发承接实现）",
                "对于超出在线受控建模边界的跨对象复杂计算公式、周期批处理或外部系统同步需求，请按以下四要素逐项对齐：",
                "1. **涉及业务单据与关键字段**：明确主表、关联单据及更新目标字段。",
                "2. **触发时机与状态约束**：明确在何种单据状态跃迁或审批通过节点触发。",
                "3. **精确计算口径与回滚要求**：明确档位边界（开闭区间）、精度舍入、冲抵顺序及失败原子回滚要求。",
                "4. **验收算例清单（建议 3～5 组边界值）**：",
                "",
                "| 算例编号 | 业务输入条件 | 预期计算结果 / 拦截行为 | 备注 |",
                "| --- | --- | --- | --- |",
                "| CASE-01 | 正常达标场景（填写具体数值） | 预期状态与金额变更 | 常规正向验收 |",
                "| CASE-02 | 档位边界临界值（填写阈值） | 预期命中精确档位 | 边界开闭区间 |",
                "| CASE-03 | 超限 / 违规异常场景 | 预期拦截并保持原单据零变更 | 负向安全门禁 |",
                "",
            ]
        )
        return "\n".join(lines)

    def _tool_export_python(self, actor: Actor, args: Mapping[str, Any]) -> dict[str, Any]:
        include_handoff = bool(args.get("include_handoff_doc", True))
        ws = self.service.builder_workspace
        is_greenfield = ws.mode == "greenfield"
        default_rel = (
            f".openontology/artifacts/{ws.model_id or 'greenfield'}_ontology.py"
            if is_greenfield
            else ".openontology/artifacts/builder_live_overlay.py"
        )
        py_path, py_rel = self._resolve_workspace_artifact_path(
            args.get("output_path"),
            default_relative=default_rel,
            required_suffix=".py",
        )

        raw_code = ws.export_python_code()
        code = (
            raw_code.rstrip() + "\n"
            if is_greenfield
            else raw_code.rstrip() + "\n\napply_customer_overlay = apply_builder_overlay\n"
        )
        try:
            ast.parse(code)
        except SyntaxError as exc:
            raise InvariantError(f"exported python failed ast.parse: {exc}", code="EXPORT_AST_INVALID") from None

        state = self.service.builder_workspace.get_state()
        health = self.service.run_static_check(actor, force_refresh=True)
        bp = self.service.get_blueprint(actor)
        with self.service._lock:
            spec_bp = export_spec_blueprint(self.service.runtime.spec)
            spec_bp_ok = len(spec_bp.object_types) >= 0

        design_ok = bool(health.get("verdict") == "HEALTHY" and spec_bp_ok)
        py_path.write_text(code, encoding="utf-8")

        handoff_path_str: str | None = None
        handoff_md: str | None = None
        if include_handoff:
            handoff_md = self._build_handoff_markdown(bp, health, state["ops"], py_rel)
            handoff_path = py_path.with_name("builder_handoff.md")
            handoff_path.write_text(handoff_md, encoding="utf-8")
            handoff_path_str = str(handoff_path)

        return {
            "ok": True,
            "filename": py_path.name,
            "output_path": str(py_path),
            "relative_path": py_rel,
            "op_count": int(state["op_count"]),
            "ast_valid": True,
            "design_check": {
                "ok": design_ok,
                "verdict": str(health.get("verdict") or "HEALTHY"),
                "blueprint_fingerprint": str(health.get("blueprint_fingerprint") or bp["blueprint_fingerprint"]),
                "passed_checks": int((health.get("summary") or {}).get("passed_checks") or 0),
                "total_checks": int((health.get("summary") or {}).get("total_checks") or 0),
            },
            "code": code,
            "handoff_doc_path": handoff_path_str,
            "handoff_markdown": handoff_md,
        }

    def _compute_layered_flow_positions(
        self,
        object_types: Sequence[Mapping[str, Any]],
        links: Sequence[Mapping[str, Any]],
    ) -> tuple[list[Mapping[str, Any]], dict[str, tuple[float, float]], dict[str, int], int, int]:
        has_domain_ot = any(str(o.get("name") or "") != "WorkItem" for o in object_types)
        visible_ots: list[Mapping[str, Any]] = [
            o for o in object_types if (not has_domain_ot or str(o.get("name") or "") != "WorkItem")
        ]
        if not visible_ots:
            return [], {}, {}, 860, 380

        ot_by_name = {str(o["name"]): o for o in visible_ots}
        ordered_names = [str(o["name"]) for o in visible_ots]

        # Foreign-key ObjectProperty links (src.field -> dst) mean `src` depends on `dst`,
        # so chronological upstream -> downstream flow is `dst -> src`.
        flow_children: dict[str, list[str]] = {n: [] for n in ordered_names}
        flow_parents: dict[str, list[str]] = {n: [] for n in ordered_names}
        for lnk in links:
            src = str(lnk.get("source") or "")
            dst = str(lnk.get("target") or "")
            if src in ot_by_name and dst in ot_by_name and src != dst:
                if src not in flow_children[dst]:
                    flow_children[dst].append(src)
                if dst not in flow_parents[src]:
                    flow_parents[src].append(dst)

        # Cycle-safe longest-path layering (capped to max 5 columns)
        in_deg = {n: len(flow_parents[n]) for n in ordered_names}
        layer: dict[str, int] = {n: 0 for n in ordered_names}
        ready = [n for n in ordered_names if in_deg[n] == 0]
        visited: set[str] = set()
        while len(visited) < len(ordered_names):
            if not ready:
                fallback = next(n for n in ordered_names if n not in visited)
                ready.append(fallback)
            cur = ready.pop(0)
            if cur in visited:
                continue
            visited.add(cur)
            for ch in flow_children[cur]:
                if ch not in visited:
                    layer[ch] = min(4, max(layer[ch], layer[cur] + 1))
                    in_deg[ch] -= 1
                    if in_deg[ch] <= 0:
                        ready.append(ch)

        # Pull root master archives closer only when spanning >2 columns
        for n in ordered_names:
            if not flow_parents[n] and flow_children[n]:
                min_child = min(layer[ch] for ch in flow_children[n])
                if min_child > 2:
                    layer[n] = min_child - 1

        # Compact non-empty layer indices to 0..K-1
        used_layers = sorted(set(layer.values()))
        remap = {old: idx for idx, old in enumerate(used_layers)}
        for n in ordered_names:
            layer[n] = remap[layer[n]]

        columns: dict[int, list[str]] = {i: [] for i in range(len(used_layers))}
        for n in ordered_names:
            columns[layer[n]].append(n)

        # Barycenter sweep to minimize edge crossings between adjacent columns
        rank_in_col: dict[str, float] = {}
        for col_idx in sorted(columns):
            col_nodes = columns[col_idx]
            if col_idx > 0:
                def _barycenter(node_name: str) -> tuple[float, int]:
                    neighbors = [p for p in flow_parents[node_name] if p in rank_in_col]
                    if not neighbors:
                        return (999.0, ordered_names.index(node_name))
                    return (
                        sum(rank_in_col[p] for p in neighbors) / len(neighbors),
                        ordered_names.index(node_name),
                    )
                col_nodes.sort(key=_barycenter)
            for r_i, nm in enumerate(col_nodes):
                rank_in_col[nm] = float(r_i)

        num_cols = max(1, len(columns))
        max_rows = max((len(v) for v in columns.values()), default=1)
        col_gap = 258.0
        row_gap = 92.0
        pad_x = 132.0
        top_band = 68.0
        width = int(max(780.0, pad_x * 2 + (num_cols - 1) * col_gap))
        height = int(max(380.0, top_band + 56.0 + max_rows * row_gap))

        coords: dict[str, tuple[float, float]] = {}
        usable_h = height - top_band - 36.0
        for col_idx, col_nodes in columns.items():
            x = width / 2.0 if num_cols == 1 else pad_x + col_idx * col_gap
            cnt = len(col_nodes)
            total_col_h = (cnt - 1) * row_gap
            start_y = top_band + max(36.0, (usable_h - total_col_h) / 2.0)
            for row_idx, nm in enumerate(col_nodes):
                coords[nm] = (x, start_y + row_idx * row_gap)

        return visible_ots, coords, layer, width, height

    def _build_topology_svg(
        self,
        object_types: Sequence[Mapping[str, Any]],
        links: Sequence[Mapping[str, Any]],
        focus_name: str | None,
    ) -> str:
        visible_ots, coords, layer_map, width, height = self._compute_layered_flow_positions(
            object_types, links
        )
        if not visible_ots:
            return '<p class="muted">当前模型暂无领域对象，请在对话中添加。</p>'

        box_w = 172.0
        box_h = 58.0
        num_cols = max(layer_map.values(), default=0) + 1

        parts: list[str] = [
            f'<svg id="topology-svg" viewBox="0 0 {width} {height}" width="100%" height="100%" '
            'role="img" aria-label="领域对象关系图">',
            "<defs>"
            '<marker id="arrow" viewBox="0 0 10 10" refX="8.5" refY="5" '
            'markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">'
            '<path d="M 0 1.2 L 9.5 5 L 0 8.8 z" fill="#64748b"/></marker>'
            '<marker id="arrow-active" viewBox="0 0 10 10" refX="8.5" refY="5" '
            'markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">'
            '<path d="M 0 1.2 L 9.5 5 L 0 8.8 z" fill="#2563eb"/></marker>'
            "</defs>",
            '<g id="topo-viewport">',
        ]

        # Subtle column swimlane headers when >= 2 layers exist (non-repeating middle layers)
        if num_cols >= 2:
            col_xs: dict[int, float] = {}
            for nm, (cx_v, _) in coords.items():
                col_xs.setdefault(layer_map[nm], cx_v)
            for col_i, cx_v in sorted(col_xs.items()):
                if col_i == 0:
                    col_lbl = "基础主体层"
                elif col_i == num_cols - 1 and num_cols >= 3:
                    col_lbl = "衍生与履约层"
                elif num_cols <= 3:
                    col_lbl = "核心领域层"
                else:
                    col_lbl = f"核心领域层 {col_i}"
                parts.append(
                    f'<rect x="{cx_v - 80:.1f}" y="14" width="160" height="24" rx="12" '
                    'fill="#f1f5f9" stroke="#e2e8f0" stroke-width="1"/>'
                    f'<text x="{cx_v:.1f}" y="30" text-anchor="middle" font-size="11" '
                    f'font-weight="600" fill="#475569">{col_lbl}</text>'
                )

        # Smooth cubic Bézier flow edges oriented left -> right (upstream -> downstream)
        pair_seen: dict[tuple[str, str], int] = {}
        for lnk in links:
            raw_src = str(lnk.get("source") or "")
            raw_dst = str(lnk.get("target") or "")
            if raw_src not in coords or raw_dst not in coords or raw_src == raw_dst:
                continue
            # Flow direction: prerequisite target -> dependent source
            u, v = raw_dst, raw_src
            x1, y1 = coords[u]
            x2, y2 = coords[v]
            pair_key = (min(u, v), max(u, v))
            idx_k = pair_seen.get(pair_key, 0)
            pair_seen[pair_key] = idx_k + 1
            y_off = (idx_k - 0.5) * 14.0 if idx_k > 0 else 0.0

            if abs(x2 - x1) > 40.0:
                dir_sign = 1.0 if x2 > x1 else -1.0
                sx = x1 + dir_sign * (box_w / 2.0)
                sy = y1 + y_off
                ex = x2 - dir_sign * (box_w / 2.0 + 3.0)
                ey = y2 + y_off
                bend = max(48.0, abs(ex - sx) * 0.45)
                cx1 = sx + dir_sign * bend
                cx2 = ex - dir_sign * bend
                d_attr = f"M {sx:.1f} {sy:.1f} C {cx1:.1f} {sy:.1f}, {cx2:.1f} {ey:.1f}, {ex:.1f} {ey:.1f}"
                lx = (sx + ex) / 2.0
                ly = (sy + ey) / 2.0 - 7.0
            else:
                dir_y = 1.0 if y2 >= y1 else -1.0
                sx, sy = x1, y1 + dir_y * (box_h / 2.0)
                ex, ey = x2, y2 - dir_y * (box_h / 2.0 + 3.0)
                d_attr = f"M {sx:.1f} {sy:.1f} Q {x1 + 36.0:.1f} {(sy + ey) / 2.0:.1f} {ex:.1f} {ey:.1f}"
                lx = x1 + 26.0
                ly = (sy + ey) / 2.0

            is_focus_edge = bool(focus_name and focus_name in (raw_src, raw_dst))
            e_stroke = "#2563eb" if is_focus_edge else "#94a3b8"
            e_marker = "url(#arrow-active)" if is_focus_edge else "url(#arrow)"
            lbl = html.escape(str(lnk.get("display_label") or ""))
            parts.append(
                f'<path class="topo-edge" data-src="{html.escape(raw_src)}" data-dst="{html.escape(raw_dst)}" '
                f'd="{d_attr}" fill="none" stroke="{e_stroke}" stroke-width="1.75" marker-end="{e_marker}"/>'
            )
            if lbl:
                pill_w = max(44.0, len(lbl) * 11.5 + 14.0)
                parts.append(
                    f'<rect x="{lx - pill_w / 2.0:.1f}" y="{ly - 10.0:.1f}" width="{pill_w:.1f}" height="17" '
                    'rx="8.5" fill="#ffffff" fill-opacity="0.92" stroke="#e2e8f0" stroke-width="0.8"/>'
                    f'<text x="{lx:.1f}" y="{ly + 2.0:.1f}" text-anchor="middle" '
                    f'font-size="10.5" fill="#475569">{lbl}</text>'
                )

        # Pure-Chinese Business Nodes (zero raw English class names in visible <text>)
        for ot in visible_ots:
            name = str(ot["name"])
            x, y = coords[name]
            nx = x - box_w / 2.0
            ny = y - box_h / 2.0
            is_focus = bool(focus_name and name == focus_name)
            trans_cnt = len(ot.get("transitions") or {})
            fld_cnt = len(ot.get("fields") or ())
            has_ext = any(
                f.get("ownership") == "overlay_extension" for f in (ot.get("fields") or ())
            )
            stroke = "#2563eb" if is_focus else ("#0d9488" if has_ext else "#cbd5e1")
            stroke_w = "2.6" if is_focus else "1.5"
            fill = "#eff6ff" if is_focus else ("#f0fdfa" if has_ext else "#ffffff")
            lbl_zh = html.escape(str(ot.get("display_label") or name))
            kind_tag = f"状态机对象 · {trans_cnt}阶段" if trans_cnt >= 2 else "基础实体"
            sub_txt = html.escape(f"{kind_tag} · {fld_cnt}项属性")
            parts.append(
                f'<g class="topo-node" data-ot="{html.escape(name)}" '
                f'data-layer="{layer_map[name]}" data-cx="{x:.1f}" data-cy="{y:.1f}" style="cursor:pointer">'
                f'<rect x="{nx:.1f}" y="{ny:.1f}" width="{box_w:.0f}" height="{box_h:.0f}" '
                f'rx="12" fill="{fill}" stroke="{stroke}" stroke-width="{stroke_w}"/>'
                f'<text x="{x:.1f}" y="{y - 4.0:.1f}" text-anchor="middle" font-size="13.5" '
                f'font-weight="650" fill="#0f172a">{lbl_zh}</text>'
                f'<text x="{x:.1f}" y="{y + 15.0:.1f}" text-anchor="middle" font-size="10.5" '
                f'fill="#64748b">{sub_txt}</text>'
                "</g>"
            )

        parts.append("</g></svg>")
        return "".join(parts)

    def _build_fsm_svgs(
        self,
        object_types: Sequence[Mapping[str, Any]],
        status_labels: Mapping[str, str] | None = None,
    ) -> str:
        st_map = status_labels or {}
        has_domain_fsm = any(
            bool(o.get("transitions")) and str(o.get("name") or "") != "WorkItem"
            for o in object_types
        )
        cards: list[str] = []
        for ot in object_types:
            trans = ot.get("transitions") or {}
            if not trans:
                continue
            ot_name = str(ot["name"])
            if has_domain_fsm and ot_name == "WorkItem":
                continue
            ot_zh = html.escape(str(ot.get("display_label") or ot_name))
            inits = set(str(s) for s in (ot.get("initial_statuses") or ()))
            terms = set(str(s) for s in (ot.get("terminal_statuses") or ()))
            states: list[str] = []
            for st in ot.get("initial_statuses") or ():
                if str(st) not in states:
                    states.append(str(st))
            for src, dsts in trans.items():
                if str(src) not in states:
                    states.append(str(src))
                for dst in dsts or ():
                    if str(dst) not in states:
                        states.append(str(dst))

            step_x = 152
            svg_w = max(420, 84 + len(states) * step_x)
            svg_h = 138
            pos = {st: (68 + i * step_x, 76) for i, st in enumerate(states)}
            svg_parts = [
                f'<svg viewBox="0 0 {svg_w} {svg_h}" width="100%" height="138">',
                "<defs>"
                f'<marker id="fsm-arr-{html.escape(ot_name)}" viewBox="0 0 10 10" refX="9" refY="5" '
                'markerWidth="6" markerHeight="6" orient="auto-start-reverse">'
                '<path d="M 0 1 L 10 5 L 0 9 z" fill="#2563eb"/></marker>'
                "</defs>",
            ]
            for src, dsts in trans.items():
                if str(src) not in pos:
                    continue
                x1, y1 = pos[str(src)]
                for dst in dsts or ():
                    if str(dst) not in pos:
                        continue
                    x2, y2 = pos[str(dst)]
                    if x2 > x1 and (x2 - x1) <= step_x + 4:
                        svg_parts.append(
                            f'<line x1="{x1 + 50}" y1="{y1}" x2="{x2 - 52}" y2="{y2}" '
                            f'stroke="#2563eb" stroke-width="1.6" marker-end="url(#fsm-arr-{html.escape(ot_name)})"/>'
                        )
                    else:
                        ctrl_y = 20 if x2 >= x1 else 128
                        mx = (x1 + x2) / 2.0
                        svg_parts.append(
                            f'<path d="M {x1} {y1 - 18 if ctrl_y < y1 else y1 + 18} '
                            f'Q {mx:.1f} {ctrl_y} {x2} {y2 - 18 if ctrl_y < y2 else y2 + 18}" '
                            f'fill="none" stroke="#60a5fa" stroke-width="1.4" stroke-dasharray="4 2" '
                            f'marker-end="url(#fsm-arr-{html.escape(ot_name)})"/>'
                        )
            for st in states:
                sx, sy = pos[st]
                fill = "#dcfce7" if st in inits else ("#f1f5f9" if st in terms else "#ffffff")
                stroke = "#16a34a" if st in inits else ("#475569" if st in terms else "#2563eb")
                st_zh = html.escape(str(st_map.get(st) or st))
                svg_parts.append(
                    f'<rect x="{sx - 48}" y="{sy - 18}" width="96" height="36" rx="18" '
                    f'fill="{fill}" stroke="{stroke}" stroke-width="1.8"/>'
                    f'<text x="{sx}" y="{sy + 4}" text-anchor="middle" font-size="12" '
                    f'font-weight="600" fill="#0f172a">{st_zh}</text>'
                )
            svg_parts.append("</svg>")
            cards.append(
                f'<div class="fsm-card" data-fsm-ot="{html.escape(ot_name)}">'
                f'<div class="fsm-title">{ot_zh} <span class="muted">· 共 {len(states)} 个流转状态</span></div>'
                f'{"".join(svg_parts)}</div>'
            )

        if not cards:
            return '<p class="muted">当前业务模型暂未配置状态流转规则。</p>'
        return "".join(cards)

    def _resolve_blueprint_title_zh(self, bp: Mapping[str, Any]) -> str:
        ws_title = str(getattr(self.service.builder_workspace, "title_zh", "") or "").strip()
        if ws_title:
            return ws_title
        app_title = str(getattr(self.service, "app_title", "") or "").strip()
        if app_title and "OpenOntology" not in app_title:
            return app_title
        disp_ont = (self.service._merged_display().get("ontologies") or {})
        spec_name = str(bp.get("spec_name") or "").strip()
        if spec_name and spec_name in disp_ont:
            return str(disp_ont[spec_name])
        return spec_name or "企业业务模型"

    def _render_blueprint_html_document(
        self,
        bp: Mapping[str, Any],
        health: Mapping[str, Any],
        ops: Sequence[Mapping[str, Any]],
        focus_object_type: str | None,
    ) -> str:
        del ops
        merged_disp = self.service._merged_display()
        status_labels = merged_disp.get("statuses") or {}
        role_label_map: dict[str, str] = {
            str(r.get("name") or ""): str(r.get("display_label") or r.get("name") or "")
            for r in (bp.get("roles") or ())
        }

        enriched_ots: list[dict[str, Any]] = []
        for ot in bp.get("object_types") or ():
            fields_enriched = []
            for fld in self._enrich_object_fields(ot):
                allowed_raw = fld.get("masked_allowed_roles") or []
                allowed_zh = [role_label_map.get(str(r), str(r)) for r in allowed_raw]
                fields_enriched.append({**fld, "masked_allowed_labels": allowed_zh})
            enriched_ots.append({**dict(ot), "fields": fields_enriched})

        domain_ots = [o for o in enriched_ots if o["name"] != "WorkItem"] or enriched_ots
        ot_names = [o["name"] for o in enriched_ots]
        resolved_focus = (
            focus_object_type
            if focus_object_type and focus_object_type in ot_names
            else (domain_ots[0]["name"] if domain_ots else "")
        )
        verdict = str(health.get("verdict") or "HEALTHY")
        verdict_zh = "结构体检通过" if verdict == "HEALTHY" else "存在结构隐患"
        badge_cls = "badge-ok" if verdict == "HEALTHY" else "badge-err"
        topo_svg = self._build_topology_svg(enriched_ots, bp.get("links") or (), resolved_focus)
        fsm_html = self._build_fsm_svgs(enriched_ots, status_labels=status_labels)

        role_rows: list[str] = []
        actions = list(bp.get("actions") or ())
        domain_actions = [
            a for a in actions if "WorkItem" not in (a.get("touched_object_types") or ())
        ] or actions
        for role in bp.get("roles") or ():
            rname = str(role.get("name") or "")
            rlabel = html.escape(str(role.get("display_label") or rname))
            kind_zh = "外部发起方" if role.get("kind") == "external" else (
                "对外接待岗" if role.get("accepts_external") else "内部后台岗"
            )
            act_cnt = sum(
                1
                for a in domain_actions
                if not a.get("allowed_roles") or rname in (a.get("allowed_roles") or ())
            )
            role_rows.append(
                f"<tr><td><strong>{rlabel}</strong></td>"
                f"<td><span class='tag-neutral'>{kind_zh}</span></td><td>{act_cnt} 项</td></tr>"
            )

        mask_rows: list[str] = []
        for ot in domain_ots:
            ot_lbl = html.escape(str(ot.get("display_label") or ot["name"]))
            for fld in ot["fields"]:
                if fld["masked"]:
                    roles_txt = html.escape("、".join(fld["masked_allowed_labels"] or []) or "无")
                    mask_rows.append(
                        f"<tr><td><strong>{ot_lbl}</strong></td><td>{html.escape(fld['display_label'])}</td>"
                        f"<td><span class='pill'>{roles_txt}</span></td></tr>"
                    )
        mask_tbody = (
            "".join(mask_rows)
            if mask_rows
            else "<tr><td colspan='3' class='muted'>当前模型未设置列级保密字段，所有字段按岗位行级范围可见。</td></tr>"
        )

        check_rows: list[str] = []
        for chk in health.get("checks") or ():
            passed = bool(chk.get("passed", True))
            st_badge = "<span class='badge-ok'>通过</span>" if passed else "<span class='badge-err'>需修复</span>"
            cname = html.escape(str(chk.get("title") or chk.get("label_zh") or chk.get("check_id") or ""))
            cdet = html.escape(str(chk.get("message") or chk.get("detail_zh") or ""))
            check_rows.append(f"<tr><td><strong>{cname}</strong></td><td>{st_badge}</td><td>{cdet}</td></tr>")

        safe_json = json.dumps(
            {
                "verdict": verdict,
                "object_types": enriched_ots,
                "status_labels": status_labels,
                "role_labels": role_label_map,
                "actions": [
                    {
                        "name": a["name"],
                        "display_label": a["display_label"],
                        "allowed_roles": [
                            role_label_map.get(str(r), str(r)) for r in (a.get("allowed_roles") or ())
                        ],
                        "touched_object_types": a["touched_object_types"],
                    }
                for a in actions
                ],
                "focus": resolved_focus,
            },
            ensure_ascii=False,
        ).replace("</", "<\\/")

        spec_title = html.escape(self._resolve_blueprint_title_zh(bp))
        summary = bp.get("summary") or {}
        biz_ot_count = len(domain_ots)
        link_count = int(summary.get("link_count") or len(bp.get("links") or ()))
        biz_act_count = len(domain_actions)
        role_count = len(bp.get("roles") or ())

        return (
            "<!DOCTYPE html>\n"
            '<html lang="zh-CN">\n<head>\n<meta charset="utf-8"/>\n'
            '<meta name="viewport" content="width=device-width,initial-scale=1"/>\n'
            f"<title>{spec_title} · 业务全景蓝图</title>\n"
            "<style>\n"
            "*{box-sizing:border-box}html,body{height:100%;margin:0;font-family:-apple-system,BlinkMacSystemFont,"
            "'PingFang SC','Microsoft YaHei',sans-serif;background:#f8fafc;color:#0f172a;line-height:1.5}\n"
            ".shell{display:flex;flex-direction:column;height:100vh;padding:12px 14px;gap:10px}\n"
            ".topbar{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;"
            "padding:10px 14px;background:#fff;border:1px solid #e2e8f0;border-radius:12px;flex:none}\n"
            ".brand{display:flex;align-items:center;gap:10px;flex-wrap:wrap}\n"
            ".title{font-size:15.5px;font-weight:700;color:#0f172a}\n"
            ".stats{font-size:12px;color:#64748b;display:flex;gap:8px;align-items:center}\n"
            ".tabs{display:inline-flex;background:#f1f5f9;padding:3px;border-radius:9px;gap:2px}\n"
            ".tab-btn{border:0;background:transparent;color:#475569;font-size:12px;font-weight:600;"
            "padding:5px 11px;border-radius:7px;cursor:pointer;transition:all .14s ease}\n"
            ".tab-btn.active{background:#fff;color:#0f172a;box-shadow:0 1px 2px rgba(15,23,42,.08)}\n"
            ".panel{display:none;flex:1;min-height:0}\n"
            ".panel.active{display:flex;flex-direction:column;flex:1;min-height:0}\n"
            ".topo-split{display:grid;grid-template-columns:minmax(0,1.75fr) minmax(250px,0.95fr);gap:10px;flex:1;min-height:0}\n"
            "@media(max-width:860px){.topo-split{grid-template-columns:1fr;overflow:auto}}\n"
            ".canvas-card{position:relative;background:#fff;border:1px solid #e2e8f0;border-radius:12px;"
            "overflow:hidden;display:flex;flex-direction:column;min-height:340px}\n"
            ".canvas-stage{flex:1;min-height:0;cursor:grab;user-select:none;background:"
            "radial-gradient(#e2e8f0 1px,transparent 1px) 0 0/18px 18px #fcfdff}\n"
            ".canvas-stage.dragging{cursor:grabbing}\n"
            ".zoom-bar{position:absolute;right:10px;bottom:10px;display:inline-flex;gap:4px;"
            "background:rgba(255,255,255,.92);border:1px solid #e2e8f0;border-radius:8px;padding:3px;box-shadow:0 2px 6px rgba(15,23,42,.06)}\n"
            ".zoom-btn{border:0;background:transparent;color:#334155;font-size:12px;font-weight:600;"
            "padding:4px 8px;border-radius:6px;cursor:pointer}\n"
            ".zoom-btn:hover{background:#f1f5f9}\n"
            ".side-card{background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:14px;overflow:auto;min-height:0}\n"
            ".scroll-area{background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:16px;overflow:auto;flex:1;min-height:0}\n"
            ".two-col{display:grid;grid-template-columns:1fr 1fr;gap:12px}\n"
            "@media(max-width:860px){.two-col{grid-template-columns:1fr}}\n"
            "h2{margin:0 0 10px;font-size:14px;font-weight:700;color:#1e293b}\n"
            ".muted{color:#64748b;font-size:12px}\n"
            ".badge-ok{display:inline-block;padding:2px 9px;border-radius:999px;background:#dcfce7;color:#166534;font-weight:600;font-size:11.5px}\n"
            ".badge-err{display:inline-block;padding:2px 9px;border-radius:999px;background:#fee2e2;color:#991b1b;font-weight:600;font-size:11.5px}\n"
            ".pill{display:inline-block;padding:2px 8px;border-radius:6px;background:#e0f2fe;color:#075985;font-size:11.5px}\n"
            ".tag-neutral{display:inline-block;padding:2px 8px;border-radius:6px;background:#f1f5f9;color:#475569;font-size:11.5px}\n"
            "table{width:100%;border-collapse:collapse;font-size:12.5px}\n"
            "th,td{text-align:left;padding:7px 9px;border-bottom:1px solid #f1f5f9}\n"
            "th{color:#475569;font-weight:600;background:#f8fafc}\n"
            ".fsm-card{border:1px solid #e2e8f0;border-radius:10px;padding:12px;margin-bottom:10px;background:#fcfdff}\n"
            ".fsm-title{font-weight:650;font-size:13.5px;margin-bottom:4px}\n"
            ".field-row{display:flex;justify-content:space-between;align-items:center;gap:6px;padding:6px 0;border-bottom:1px solid #f1f5f9;font-size:12.5px}\n"
            ".act-chip{display:inline-block;margin:2px 4px 2px 0;padding:3px 8px;border-radius:6px;background:#eff6ff;color:#1d4ed8;font-size:11.5px;font-weight:500}\n"
            ".stage-line{display:flex;flex-wrap:wrap;gap:4px;align-items:center;margin:8px 0 10px;padding:7px 9px;background:#f8fafc;border-radius:8px;font-size:11.5px}\n"
            "</style>\n</head>\n<body>\n<div class='shell'>\n"
            '<div class="topbar">'
            f'<div class="brand"><span class="title">{spec_title}</span>'
            f'<span class="{badge_cls}" data-verdict="{html.escape(verdict)}">{verdict_zh}</span>'
            f'<span class="stats">{biz_ot_count} 类领域对象 · {link_count} 条关联 · {biz_act_count} 项动作 · {role_count} 个岗位</span></div>'
            '<div class="tabs" role="tablist">'
            '<button type="button" class="tab-btn active" data-view-tab="topology">领域对象关系</button>'
            '<button type="button" class="tab-btn" data-view-tab="fsm">状态流转图</button>'
            '<button type="button" class="tab-btn" data-view-tab="matrix">岗位与保密</button>'
            '<button type="button" class="tab-btn" data-view-tab="health">体检报告</button>'
            "</div></div>\n"
            '<div class="panel active" data-view-panel="topology">'
            '<div class="topo-split">'
            f'<div class="canvas-card"><div class="canvas-stage" id="canvas-stage">{topo_svg}</div>'
            '<div class="zoom-bar">'
            '<button type="button" class="zoom-btn" data-zoom-action="in" title="放大">＋</button>'
            '<button type="button" class="zoom-btn" data-zoom-action="out" title="缩小">－</button>'
            '<button type="button" class="zoom-btn" data-zoom-action="reset" title="适应画布">适应画布</button>'
            "</div></div>"
            '<div class="side-card"><h2>领域对象详情（点击左侧节点切换）</h2><div id="inspector"></div></div>'
            "</div></div>\n"
            f'<div class="panel" data-view-panel="fsm"><div class="scroll-area"><h2>各领域对象生命周期状态流转闭环</h2>{fsm_html}</div></div>\n'
            '<div class="panel" data-view-panel="matrix"><div class="scroll-area"><div class="two-col">'
            "<div><h2>岗位角色分工</h2>"
            f"<table><thead><tr><th>岗位名称</th><th>角色定位</th><th>可执行动作</th></tr></thead><tbody>{''.join(role_rows)}</tbody></table></div>"
            "<div><h2>敏感字段保密白名单</h2>"
            f"<table><thead><tr><th>所属领域对象</th><th>保密字段</th><th>允许查看明文岗位</th></tr></thead><tbody>{mask_tbody}</tbody></table></div>"
            "</div></div></div>\n"
            '<div class="panel" data-view-panel="health"><div class="scroll-area"><h2>模型结构自动体检明细</h2>'
            f"<table><thead><tr><th>检查维度</th><th>结果</th><th>核查说明</th></tr></thead><tbody>{''.join(check_rows)}</tbody></table></div></div>\n"
            "</div>\n"
            f"<script>const DATA={safe_json};"
            "const TYPE_ZH={str:'文本',int:'整数',float:'数值',bool:'是/否'};"
            "function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');}"
            "function stZh(s){return (DATA.status_labels&&DATA.status_labels[s])||s;}"
            "function show(name){"
            "const pool=DATA.object_types.filter(o=>o.name!=='WorkItem');"
            "const list=pool.length?pool:DATA.object_types;"
            "const ot=DATA.object_types.find(o=>o.name===name)||list[0];"
            "const el=document.getElementById('inspector');if(!ot){el.innerHTML='<p class=\"muted\">暂无领域对象</p>';return;}"
            "document.querySelectorAll('.topo-node rect').forEach(r=>{r.setAttribute('stroke','#cbd5e1');r.setAttribute('stroke-width','1.5');r.setAttribute('fill','#ffffff');});"
            "const g=document.querySelector('.topo-node[data-ot=\"'+ot.name+'\"] rect');"
            "if(g){g.setAttribute('stroke','#2563eb');g.setAttribute('stroke-width','2.6');g.setAttribute('fill','#eff6ff');}"
            "let h='<div style=\"font-size:15px;font-weight:700\">'+esc(ot.display_label)+'</div>';"
            "const tr=ot.transitions||{};const sts=Object.keys(tr);"
            "if(sts.length){h+='<div class=\"stage-line\"><span class=\"muted\">流转阶段：</span>'+sts.map(s=>'<span class=\"tag-neutral\">'+esc(stZh(s))+'</span>').join(' → ')+'</div>';}"
            "const acts=DATA.actions.filter(a=>(a.touched_object_types||[]).includes(ot.name));"
            "if(acts.length){h+='<div style=\"margin:8px 0\"><div class=\"muted\" style=\"margin-bottom:4px\">关联业务动作</div>'+acts.map(a=>'<span class=\"act-chip\" title=\"可执行岗位：'+esc((a.allowed_roles||[]).join('、')||'内部岗位')+'\">'+esc(a.display_label)+'</span>').join('')+'</div>';}"
            "h+='<div style=\"margin-top:10px\"><div class=\"muted\" style=\"margin-bottom:4px\">属性字段（共 '+ot.fields.length+' 项）</div>';"
            "ot.fields.forEach(f=>{"
            "const tzh=TYPE_ZH[f.type]||'关联/文本';"
            "const flbl=(f.is_primary_key&&f.display_label===f.name)?(ot.display_label+'编号'):f.display_label;"
            "const pk=f.is_primary_key?'<span class=\"tag-neutral\">唯一编号</span>':'';"
            "const m=f.masked?'<span class=\"pill\">仅 '+esc((f.masked_allowed_labels||[]).join('、'))+' 可见</span>':'';"
            "const ext=f.ownership==='overlay_extension'?'<span class=\"badge-ok\">新增</span>':'';"
            "h+='<div class=\"field-row\"><span><strong>'+esc(flbl)+'</strong> <span class=\"muted\">· '+esc(tzh)+'</span></span><span>'+pk+' '+ext+' '+m+'</span></div>';"
            "});"
            "h+='</div>';el.innerHTML=h;}"
            "document.querySelectorAll('.topo-node').forEach(g=>g.addEventListener('click',()=>show(g.getAttribute('data-ot'))));"
            "document.querySelectorAll('[data-view-tab]').forEach(btn=>btn.addEventListener('click',()=>{"
            "const t=btn.getAttribute('data-view-tab');"
            "document.querySelectorAll('[data-view-tab]').forEach(b=>b.classList.toggle('active',b===btn));"
            "document.querySelectorAll('[data-view-panel]').forEach(p=>p.classList.toggle('active',p.getAttribute('data-view-panel')===t));"
            "}));"
            "(function(){const stage=document.getElementById('canvas-stage'),vp=document.getElementById('topo-viewport');"
            "if(!stage||!vp)return;let scale=1,tx=0,ty=0,drag=false,sx=0,sy=0;"
            "function apply(){vp.setAttribute('transform','translate('+tx.toFixed(1)+','+ty.toFixed(1)+') scale('+scale.toFixed(3)+')');}"
            "stage.addEventListener('wheel',e=>{e.preventDefault();const f=e.deltaY<0?1.12:0.89;"
            "scale=Math.max(0.5,Math.min(2.6,scale*f));apply();},{passive:false});"
            "stage.addEventListener('pointerdown',e=>{if(e.target.closest('.topo-node'))return;drag=true;sx=e.clientX-tx;sy=e.clientY-ty;stage.classList.add('dragging');stage.setPointerCapture(e.pointerId);});"
            "stage.addEventListener('pointermove',e=>{if(!drag)return;tx=e.clientX-sx;ty=e.clientY-sy;apply();});"
            "stage.addEventListener('pointerup',()=>{drag=false;stage.classList.remove('dragging');});"
            "document.querySelectorAll('[data-zoom-action]').forEach(b=>b.addEventListener('click',()=>{"
            "const a=b.getAttribute('data-zoom-action');"
            "if(a==='in')scale=Math.min(2.6,scale*1.18);else if(a==='out')scale=Math.max(0.5,scale*0.84);else{scale=1;tx=0;ty=0;}apply();"
            "}));})();"
            "show(DATA.focus);</script>\n</body>\n</html>\n"
        )

    def get_live_meta(
        self,
        actor: Actor,
        *,
        base_url: str | None = None,
    ) -> dict[str, Any]:
        bp = self.service.get_blueprint(actor)
        health = self.service.run_static_check(actor, force_refresh=False)
        resolved_base = (
            (base_url or "").rstrip("/")
            or (self.preview_base_url or "").rstrip("/")
            or "http://127.0.0.1:8765"
        )
        surfaces = list(self.service.enabled_surfaces)
        domain_ots = [
            o for o in (bp.get("object_types") or ()) if str(o.get("name") or "") != "WorkItem"
        ]
        with self._lock:
            active_instance_id = str(self._active_instance_id)
            model_id = str(getattr(self.service.builder_workspace, "model_id", "") or "")
        with self._simtest_jobs_lock:
            now_mono = self._clock()
            sorted_jobs = sorted(
                self._simtest_jobs.values(),
                key=lambda r: r.started_at_mono,
                reverse=True,
            )
            active_simtest_jobs = [
                {
                    "job_id": r.job_id,
                    "mode": r.mode,
                    "sim_instance_id": r.sim_instance_id,
                    "completed_scenarios": r.completed_scenarios,
                    "total_scenarios": r.total_scenarios,
                    "elapsed_seconds": round(max(0.0, now_mono - r.started_at_mono), 2),
                }
                for r in sorted_jobs
                if r.status == "running"
            ]
            latest_simtest_job: dict[str, Any] | None = None
            if sorted_jobs:
                top_job = sorted_jobs[0]
                end_mono = top_job.finished_at_mono if top_job.finished_at_mono is not None else now_mono
                latest_simtest_job = {
                    "job_id": top_job.job_id,
                    "status": top_job.status,
                    "mode": top_job.mode,
                    "sim_instance_id": top_job.sim_instance_id,
                    "overall_verdict": top_job.overall_verdict,
                    "completed_scenarios": top_job.completed_scenarios,
                    "total_scenarios": top_job.total_scenarios,
                    "elapsed_seconds": round(max(0.0, end_mono - top_job.started_at_mono), 2),
                }
        return {
            "ok": True,
            "model_id": model_id,
            "active_instance_id": active_instance_id,
            "has_external_roles": bool(
                any(str(r.get("kind") or "") == "external" for r in (bp.get("roles") or ()))
            ),
            "spec_name": str(bp.get("spec_name") or ""),
            "title_zh": self._resolve_blueprint_title_zh(bp),
            "mode": self.service.builder_workspace.mode,
            "blueprint_fingerprint": str(bp.get("blueprint_fingerprint") or ""),
            "health_verdict": str(health.get("verdict") or "HEALTHY"),
            "object_type_count": len(domain_ots) or len(bp.get("object_types") or ()),
            "link_count": len(bp.get("links") or ()),
            "role_count": len(bp.get("roles") or ()),
            "active_simtest_jobs": active_simtest_jobs,
            "active_simtest_count": len(active_simtest_jobs),
            "latest_simtest_job": latest_simtest_job,
            "blueprint_view_url": (
                f"{resolved_base}/api/builder/blueprint-view" if "builder" in surfaces else None
            ),
            "app_inbox_url": f"{resolved_base}/app/inbox" if "app" in surfaces else None,
        }

    def render_blueprint_html_document(
        self,
        actor: Actor,
        *,
        focus_object_type: str | None = None,
    ) -> str:
        focus_ot = str(focus_object_type or "").strip() or None
        bp = self.service.get_blueprint(actor)
        health = self.service.run_static_check(actor, force_refresh=False)
        ops = self.service.builder_workspace.list_ops()
        return self._render_blueprint_html_document(bp, health, ops, focus_ot)

    def _tool_render_blueprint_html(
        self,
        actor: Actor,
        args: Mapping[str, Any],
        *,
        base_url: str | None = None,
    ) -> dict[str, Any]:
        raw_write_file = args.get("write_file", True)
        if not isinstance(raw_write_file, bool):
            raise InvariantError(
                "write_file must be a boolean",
                code="INVALID_PARAMETER",
            )
        write_file = raw_write_file
        focus_ot = str(args.get("focus_object_type") or "").strip() or None
        bp = self.service.get_blueprint(actor)
        health = self.service.run_static_check(actor, force_refresh=False)
        ops = self.service.builder_workspace.list_ops()

        doc = self._render_blueprint_html_document(bp, health, ops, focus_ot)
        raw_bytes = doc.encode("utf-8")

        output_path_str: str | None = None
        relative_path_str: str | None = None
        bytes_written = 0
        if write_file:
            html_path, html_rel = self._resolve_workspace_artifact_path(
                args.get("output_path"),
                default_relative=".openontology/artifacts/blueprint-latest.html",
                required_suffix=".html",
            )
            html_path.write_bytes(raw_bytes)
            output_path_str = str(html_path)
            relative_path_str = html_rel
            bytes_written = len(raw_bytes)

        resolved_base = (base_url or "").rstrip("/") or (self.preview_base_url or "").rstrip("/")
        preview_url: str | None = None
        if resolved_base and "builder" in self.service.enabled_surfaces:
            preview_url = f"{resolved_base}/api/builder/blueprint-view"
            if focus_ot:
                encoded_focus = "".join(
                    chr(b)
                    if (
                        (65 <= b <= 90)
                        or (97 <= b <= 122)
                        or (48 <= b <= 57)
                        or b in (45, 46, 95, 126)
                    )
                    else f"%{b:02X}"
                    for b in focus_ot.encode("utf-8")
                )
                preview_url = f"{preview_url}?focus={encoded_focus}"

        summary = bp.get("summary") or {}
        return {
            "ok": True,
            "file_written": write_file,
            "preview_url": preview_url,
            "output_path": output_path_str,
            "relative_path": relative_path_str,
            "bytes_written": bytes_written,
            "blueprint_fingerprint": bp["blueprint_fingerprint"],
            "health_verdict": str(health.get("verdict") or "HEALTHY"),
            "focus_object_type": focus_ot,
            "object_type_count": int(summary.get("object_type_count") or len(bp.get("object_types") or ())),
            "link_count": int(summary.get("link_count") or len(bp.get("links") or ())),
            "fsm_object_count": int(summary.get("fsm_object_count") or 0),
            "zero_external_cdn": True,
        }

    def list_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": td["name"],
                "description": td["description"],
                "inputSchema": td["inputSchema"],
            }
            for td in _BUILDER_TOOL_DEFINITIONS
        ]

    def list_resources(self) -> list[dict[str, Any]]:
        return [dict(item) for item in _BUILDER_RESOURCE_DEFINITIONS]

    def read_resource(
        self,
        uri: str,
        *,
        headers: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        actor = self._resolve_actor(headers)
        if uri == "ontology://builder/blueprint":
            payload: Any = self.service.get_blueprint(actor)
        elif uri == "ontology://builder/overlay-ops":
            state = self.service.builder_workspace.get_state()
            payload = {
                "ok": True,
                "allow_live_edit": bool(self.service.allow_live_builder_edit),
                **state,
            }
        elif uri == "ontology://builder/health":
            payload = self.service.run_static_check(actor, force_refresh=False)
        elif uri == "ontology://builder/feedback/open":
            with self.service._lock:
                all_entries = self.service.gradient_ledger.list_entries()
                open_entries = self.service.gradient_ledger.list_entries(status="OPEN")
                payload = {
                    "ok": True,
                    "summary": {
                        "total_count": len(all_entries),
                        "open_count": len(open_entries),
                    },
                    "items": [e.model_dump(mode="json") for e in open_entries],
                }
        else:
            raise _JSONRPCException(_INVALID_PARAMS, f"unknown resource URI: {uri!r}")

        return {
            "contents": [
                {
                    "uri": uri,
                    "mimeType": "application/json",
                    "text": json.dumps(payload, ensure_ascii=False, default=str),
                }
            ]
        }

    def call_tool(
        self,
        tool_name: str,
        arguments: Mapping[str, Any] | None = None,
        *,
        headers: Mapping[str, str] | None = None,
        base_url: str | None = None,
    ) -> dict[str, Any]:
        known = {td["name"] for td in _BUILDER_TOOL_DEFINITIONS}
        if tool_name not in known:
            return _format_mcp_text_result(
                _tool_error_payload("UNKNOWN_TOOL", f"unknown tool {tool_name!r}"),
                is_error=True,
            )

        args = dict(arguments or {})
        try:
            actor = self._resolve_actor(headers)
            is_actor_mutation = (
                tool_name == "builder_manage_actors"
                and str(args.get("op") or "").strip().lower() != "list"
            )
            is_instance_mutation = (
                tool_name == "builder_manage_instances"
                and str(args.get("op") or "list").strip().lower() != "list"
            )
            is_roleplay_mutation = (
                tool_name == "builder_roleplay"
                and str(args.get("mode") or "open_form").strip().lower() in ("execute_action", "send_work_item")
                and not bool(args.get("dry_run", False))
            )
            is_custom_logic_mutation = (
                tool_name == "builder_custom_logic"
                and str(args.get("op") or "read").strip().lower() != "read"
            )
            if (
                tool_name in _WRITE_TOOLS
                or is_actor_mutation
                or is_instance_mutation
                or is_roleplay_mutation
                or is_custom_logic_mutation
            ) and not self.service.allow_live_builder_edit:
                return _format_mcp_text_result(
                    _tool_error_payload(
                        BUILDER_LIVE_EDIT_DISABLED,
                        "live builder edit is disabled on this server",
                    ),
                    is_error=True,
                )

            if tool_name == "builder_create_ontology":
                return _format_mcp_text_result(self._tool_create_ontology(actor, args), is_error=False)
            if tool_name == "builder_list_ontologies":
                return _format_mcp_text_result(self._tool_list_ontologies(), is_error=False)
            if tool_name == "builder_switch_ontology":
                return _format_mcp_text_result(self._tool_switch_ontology(args), is_error=False)
            if tool_name == "builder_manage_instances":
                return _format_mcp_text_result(self._tool_manage_instances(args), is_error=False)
            if tool_name == "builder_manage_actors":
                return _format_mcp_text_result(self._tool_manage_actors(args), is_error=False)
            if tool_name == "builder_seed_sample":
                return _format_mcp_text_result(self._tool_seed_sample(actor, args), is_error=False)
            if tool_name == "builder_migrate_m0":
                return _format_mcp_text_result(self._tool_migrate_m0(actor, args), is_error=False)
            if tool_name == "builder_get_blueprint":
                return _format_mcp_text_result(self._tool_get_blueprint(actor, args), is_error=False)
            if tool_name == "builder_query_objects":
                return _format_mcp_text_result(self._tool_query_objects(actor, args), is_error=False)
            if tool_name == "builder_static_check":
                return _format_mcp_text_result(self._tool_static_check(actor, args), is_error=False)
            if tool_name == "builder_get_app_preview_info":
                return _format_mcp_text_result(
                    self._tool_get_app_preview_info(actor, base_url=base_url),
                    is_error=False,
                )
            if tool_name == "builder_get_overlay_state":
                return _format_mcp_text_result(self._tool_get_overlay_state(), is_error=False)
            if tool_name == "builder_apply_op":
                return _format_mcp_text_result(self._tool_apply_op(actor, args), is_error=False)
            if tool_name == "builder_apply_batch":
                return _format_mcp_text_result(self._tool_apply_batch(actor, args), is_error=False)
            if tool_name == "builder_custom_logic":
                return _format_mcp_text_result(self._tool_custom_logic(actor, args), is_error=False)
            if tool_name == "builder_present_view":
                return _format_mcp_text_result(
                    self._tool_present_view(actor, args, base_url=base_url),
                    is_error=False,
                )
            if tool_name == "builder_roleplay":
                return _format_mcp_text_result(
                    self._tool_roleplay(actor, args, base_url=base_url),
                    is_error=False,
                )
            if tool_name == "builder_undo":
                return _format_mcp_text_result(self._tool_undo(actor), is_error=False)
            if tool_name == "builder_reset":
                return _format_mcp_text_result(self._tool_reset(actor, args), is_error=False)
            if tool_name == "builder_sandbox_create":
                return _format_mcp_text_result(self._tool_sandbox_create(actor, args), is_error=False)
            if tool_name == "builder_sandbox_run_sequence":
                return _format_mcp_text_result(
                    self._tool_sandbox_run_sequence(actor, args),
                    is_error=False,
                )
            if tool_name == "builder_sandbox_destroy":
                return _format_mcp_text_result(self._tool_sandbox_destroy(args), is_error=False)
            if tool_name == "builder_simtest_overview":
                return _format_mcp_text_result(self._tool_simtest_overview(actor), is_error=False)
            if tool_name == "builder_simtest_run":
                return _format_mcp_text_result(self._tool_simtest_run(actor, args), is_error=False)
            if tool_name == "builder_list_feedback":
                return _format_mcp_text_result(self._tool_list_feedback(args), is_error=False)
            if tool_name == "builder_triage_feedback":
                return _format_mcp_text_result(
                    self._tool_triage_feedback(actor, args),
                    is_error=False,
                )
            if tool_name == "builder_export_python":
                return _format_mcp_text_result(
                    self._tool_export_python(actor, args),
                    is_error=False,
                )
            if tool_name == "builder_render_blueprint_html":
                return _format_mcp_text_result(
                    self._tool_render_blueprint_html(actor, args, base_url=base_url),
                    is_error=False,
                )

            return _format_mcp_text_result(
                _tool_error_payload("NOT_IMPLEMENTED", f"tool {tool_name!r} is not implemented yet"),
                is_error=True,
            )
        except ValidationError as exc:
            return _format_mcp_text_result(
                _tool_error_payload("INVALID_PARAMETER", str(exc)),
                is_error=True,
            )
        except ObjectNotFoundError as exc:
            code = getattr(exc, "code", None) or (
                "OBJECT_TYPE_NOT_FOUND" if tool_name == "builder_get_blueprint" else "OBJECT_NOT_FOUND"
            )
            return _format_mcp_text_result(_tool_error_payload(code, str(exc)), is_error=True)
        except PermissionDeniedError as exc:
            code = getattr(exc, "code", None) or "PERMISSION_DENIED"
            return _format_mcp_text_result(_tool_error_payload(code, str(exc)), is_error=True)
        except OpenOntologyError as exc:
            code = getattr(exc, "code", None) or "BUILDER_OP_REJECTED"
            return _format_mcp_text_result(_tool_error_payload(code, str(exc)), is_error=True)
        except (ValueError, TypeError, KeyError) as exc:
            return _format_mcp_text_result(
                _tool_error_payload("INVALID_PARAMETER", str(exc)),
                is_error=True,
            )

    def _negotiate_protocol(self, requested: Any) -> str:
        if isinstance(requested, str) and requested in SUPPORTED_PROTOCOL_VERSIONS:
            return requested
        return DEFAULT_PROTOCOL_VERSION

    def _handle_single_rpc(
        self,
        msg: Any,
        *,
        headers: Mapping[str, str] | None = None,
        base_url: str | None = None,
    ) -> dict[str, Any] | None:
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            return _jsonrpc_error(None, _INVALID_REQUEST, "invalid JSON-RPC 2.0 envelope")

        method = msg.get("method")
        if not isinstance(method, str) or not method:
            return _jsonrpc_error(msg.get("id"), _INVALID_REQUEST, "missing method")

        has_id = "id" in msg and msg["id"] is not None
        req_id = msg.get("id")
        params = msg.get("params")
        if params is None:
            params_dict: dict[str, Any] = {}
        elif isinstance(params, dict):
            params_dict = params
        else:
            return (
                _jsonrpc_error(req_id, _INVALID_PARAMS, "params must be an object")
                if has_id
                else None
            )

        if not has_id:
            return None

        try:
            if method == "initialize":
                version = self._negotiate_protocol(params_dict.get("protocolVersion"))
                return _jsonrpc_result(
                    req_id,
                    {
                        "protocolVersion": version,
                        "capabilities": {
                            "tools": {"listChanged": False},
                            "resources": {"listChanged": False},
                        },
                        "serverInfo": {
                            "name": self.server_name,
                            "version": self.server_version,
                        },
                        "instructions": _BUILDER_SERVER_INSTRUCTIONS,
                    },
                )

            if method == "ping":
                return _jsonrpc_result(req_id, {})

            if method == "tools/list":
                return _jsonrpc_result(req_id, {"tools": self.list_tools()})

            if method == "tools/call":
                tname = params_dict.get("name")
                if not isinstance(tname, str) or not tname:
                    return _jsonrpc_error(
                        req_id, _INVALID_PARAMS, "tools/call requires string 'name'"
                    )
                targs = params_dict.get("arguments")
                if targs is not None and not isinstance(targs, dict):
                    return _jsonrpc_error(
                        req_id, _INVALID_PARAMS, "tools/call 'arguments' must be an object"
                    )
                res = self.call_tool(tname, targs or {}, headers=headers, base_url=base_url)
                return _jsonrpc_result(req_id, res)

            if method == "resources/list":
                return _jsonrpc_result(req_id, {"resources": self.list_resources()})

            if method == "resources/templates/list":
                return _jsonrpc_result(req_id, {"resourceTemplates": []})

            if method == "resources/read":
                uri = params_dict.get("uri")
                if not isinstance(uri, str) or not uri:
                    return _jsonrpc_error(
                        req_id, _INVALID_PARAMS, "resources/read requires string 'uri'"
                    )
                return _jsonrpc_result(req_id, self.read_resource(uri, headers=headers))

            if method == "notifications/initialized":
                return _jsonrpc_result(req_id, {})

            return _jsonrpc_error(req_id, _METHOD_NOT_FOUND, f"method not found: {method!r}")
        except PermissionDeniedError as exc:
            return _jsonrpc_error(req_id, _INVALID_REQUEST, str(exc), {"code": exc.code})
        except _JSONRPCException as exc:
            return _jsonrpc_error(req_id, exc.code, exc.message, exc.data)
        except Exception as exc:  # pragma: no cover - defensive transport boundary
            return _jsonrpc_error(req_id, _INTERNAL_ERROR, str(exc))

    def handle_jsonrpc_message(
        self,
        payload: Any,
        *,
        headers: Mapping[str, str] | None = None,
        base_url: str | None = None,
    ) -> dict[str, Any] | list[dict[str, Any]] | None:
        if isinstance(payload, list):
            if not payload:
                return _jsonrpc_error(None, _INVALID_REQUEST, "empty JSON-RPC batch")
            replies: list[dict[str, Any]] = []
            for item in payload:
                resp = self._handle_single_rpc(item, headers=headers, base_url=base_url)
                if resp is not None:
                    replies.append(resp)
            return replies if replies else None
        return self._handle_single_rpc(payload, headers=headers, base_url=base_url)

    def serve_stdio(
        self,
        stdin: TextIO | None = None,
        stdout: TextIO | None = None,
    ) -> None:
        serve_stdio(self, stdin=stdin, stdout=stdout)


def serve_stdio(
    server: BuilderMCPServer,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
) -> None:
    """Run strict NDJSON MCP JSON-RPC 2.0 loop over ``stdin`` / ``stdout``."""
    in_stream = stdin if stdin is not None else sys.stdin
    out_stream = stdout if stdout is not None else sys.stdout

    for raw_line in in_stream:
        line = raw_line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            err = _jsonrpc_error(None, _PARSE_ERROR, f"parse error: {exc}")
            out_stream.write(json.dumps(err, ensure_ascii=False) + "\n")
            out_stream.flush()
            continue

        reply = server.handle_jsonrpc_message(payload)
        if reply is not None:
            out_stream.write(json.dumps(reply, ensure_ascii=False) + "\n")
            out_stream.flush()


def create_builder_mcp_router(service: ConsoleService) -> APIRouter:
    """Create thin Streamable HTTP FastAPI router mounted at ``/mcp/builder``."""
    router = APIRouter()
    mcp_server = BuilderMCPServer(service)
    session_ids: set[str] = set()
    session_lock = threading.Lock()

    def _ensure_session_id(incoming: str | None) -> str:
        with session_lock:
            sid = (incoming or "").strip() or f"bmcp-{uuid.uuid4().hex[:16]}"
            session_ids.add(sid)
            return sid

    def _check_surface_enabled() -> JSONResponse | None:
        if "builder" not in service.enabled_surfaces:
            msg = _BUSINESS_HINT_MAP[SURFACE_DISABLED]
            return JSONResponse(
                status_code=404,
                content={
                    "ok": False,
                    "code": SURFACE_DISABLED,
                    "error_code": SURFACE_DISABLED,
                    "surface": "builder",
                    "message": msg,
                    "error": msg,
                    "hint_zh": msg,
                },
            )
        return None

    def _check_bearer_token(req: Request) -> JSONResponse | None:
        expected_token = (os.environ.get("BUILDER_MCP_TOKEN") or "").strip()
        if not expected_token:
            return None
        auth_header = (req.headers.get("authorization") or "").strip()
        parts = auth_header.split(None, 1)
        if (
            len(parts) != 2
            or parts[0].lower() != "bearer"
            or not hmac.compare_digest(parts[1].strip(), expected_token)
        ):
            return JSONResponse(
                status_code=401,
                content={
                    "ok": False,
                    "code": "AUTH_TOKEN_INVALID",
                    "error_code": "AUTH_TOKEN_INVALID",
                    "message": "Builder MCP Bearer token missing or invalid.",
                },
            )
        return None

    @router.post("/mcp/builder")
    async def mcp_builder_post(req: Request) -> Response:
        gated = _check_surface_enabled()
        if gated is not None:
            return gated
        auth_err = _check_bearer_token(req)
        if auth_err is not None:
            return auth_err
        raw_body = await req.body()
        try:
            decoded = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return JSONResponse(
                status_code=400,
                content=_jsonrpc_error(None, _PARSE_ERROR, f"parse error: {exc}"),
            )

        headers = {k: v for k, v in req.headers.items()}
        base_url = f"{req.url.scheme}://{req.url.netloc}" if req.url.netloc else None
        session_id = _ensure_session_id(req.headers.get("Mcp-Session-Id"))
        reply = await asyncio.to_thread(
            mcp_server.handle_jsonrpc_message,
            decoded,
            headers=headers,
            base_url=base_url,
        )
        if reply is None:
            return Response(status_code=202, headers={"Mcp-Session-Id": session_id})
        return JSONResponse(
            status_code=200,
            content=reply,
            headers={"Mcp-Session-Id": session_id, "Cache-Control": "no-store"},
        )

    @router.get("/mcp/builder")
    def mcp_builder_get() -> JSONResponse:
        gated = _check_surface_enabled()
        if gated is not None:
            return gated
        return JSONResponse(
            status_code=405,
            content={"error": "GET /mcp/builder SSE stream is not offered; use POST /mcp/builder"},
            headers={"Allow": "POST, DELETE"},
        )

    @router.delete("/mcp/builder")
    def mcp_builder_delete(req: Request) -> Response:
        gated = _check_surface_enabled()
        if gated is not None:
            return gated
        sid = (req.headers.get("Mcp-Session-Id") or "").strip()
        if sid:
            with session_lock:
                session_ids.discard(sid)
        return Response(status_code=204)

    @router.get("/api/builder/blueprint-view")
    def mcp_builder_blueprint_view(req: Request, focus: str | None = None) -> Response:
        gated = _check_surface_enabled()
        if gated is not None:
            return gated
        auth_err = _check_bearer_token(req)
        if auth_err is not None:
            return auth_err
        headers = {k: v for k, v in req.headers.items()}
        actor = mcp_server._resolve_actor(headers)
        doc = mcp_server.render_blueprint_html_document(actor, focus_object_type=focus)
        return HTMLResponse(
            content=doc,
            status_code=200,
            media_type="text/html; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/api/builder/live-meta")
    def mcp_builder_live_meta(req: Request) -> Response:
        gated = _check_surface_enabled()
        if gated is not None:
            return gated
        auth_err = _check_bearer_token(req)
        if auth_err is not None:
            return auth_err
        headers = {k: v for k, v in req.headers.items()}
        actor = mcp_server._resolve_actor(headers)
        base_url = f"{req.url.scheme}://{req.url.netloc}" if req.url.netloc else None
        payload = mcp_server.get_live_meta(actor, base_url=base_url)
        return JSONResponse(
            status_code=200,
            content=payload,
            headers={
                "Cache-Control": "no-store",
                "Access-Control-Allow-Origin": "*",
            },
        )

    _STUDIO_CORS_HEADERS = {
        "Cache-Control": "no-store",
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type, X-Actor-Id, Authorization",
    }

    @router.options("/api/builder/studio/{subpath:path}")
    def mcp_builder_studio_options(subpath: str) -> Response:
        del subpath
        return Response(status_code=204, headers=_STUDIO_CORS_HEADERS)

    @router.get("/api/builder/studio/state")
    def mcp_builder_studio_state(req: Request, actor_id: str | None = None) -> Response:
        gated = _check_surface_enabled()
        if gated is not None:
            return gated
        auth_err = _check_bearer_token(req)
        if auth_err is not None:
            return auth_err
        headers = {k: v for k, v in req.headers.items()}
        actor = mcp_server._resolve_actor(headers)
        base_url = f"{req.url.scheme}://{req.url.netloc}" if req.url.netloc else None
        payload = mcp_server._build_studio_snapshot(
            actor,
            actor_id_override=actor_id,
            base_url=base_url,
        )
        return JSONResponse(status_code=200, content=payload, headers=_STUDIO_CORS_HEADERS)

    def _dispatch_studio_query(req: Request, raw_args: Mapping[str, Any]) -> Response:
        headers = {k: v for k, v in req.headers.items()}
        actor = mcp_server._resolve_actor(headers)
        q_args = dict(raw_args)
        explicit_aid = str(q_args.get("actor_id") or "").strip()
        if explicit_aid:
            q_args["actor_id"] = explicit_aid
        else:
            q_args.pop("actor_id", None)
            with service._lock:
                demo_actors = mcp_server._serialize_demo_actors_unlocked()
                if demo_actors:
                    q_args["actor_id"] = str(demo_actors[0]["actor_id"])
        try:
            payload = mcp_server._tool_query_objects(actor, q_args)
            return JSONResponse(status_code=200, content=payload, headers=_STUDIO_CORS_HEADERS)
        except PermissionDeniedError as exc:
            code = getattr(exc, "code", None) or "PERMISSION_DENIED"
            return JSONResponse(
                status_code=403,
                content=_tool_error_payload(code, str(exc)),
                headers=_STUDIO_CORS_HEADERS,
            )
        except ObjectNotFoundError as exc:
            code = getattr(exc, "code", None) or "OBJECT_NOT_FOUND"
            return JSONResponse(
                status_code=404,
                content=_tool_error_payload(code, str(exc)),
                headers=_STUDIO_CORS_HEADERS,
            )
        except OpenOntologyError as exc:
            code = getattr(exc, "code", None) or "BUILDER_OP_REJECTED"
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload(code, str(exc)),
                headers=_STUDIO_CORS_HEADERS,
            )
        except (ValidationError, ValueError, TypeError) as exc:
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload("INVALID_PARAMETER", str(exc)),
                headers=_STUDIO_CORS_HEADERS,
            )

    @router.get("/api/builder/studio/query")
    def mcp_builder_studio_query_get(
        req: Request,
        object_type: str = "",
        actor_id: str | None = None,
        object_id: str | None = None,
        q: str | None = None,
        query: str | None = None,
        filters: str | None = None,
        sort_by: str | None = None,
        sort_desc: str | None = None,
        limit: str | None = None,
        offset: str | None = None,
    ) -> Response:
        gated = _check_surface_enabled()
        if gated is not None:
            return gated
        auth_err = _check_bearer_token(req)
        if auth_err is not None:
            return auth_err
        try:
            eff_sort_desc = False
            if sort_desc is not None and str(sort_desc).strip() != "":
                sval = str(sort_desc).strip().lower()
                if sval in ("true", "1", "yes", "on"):
                    eff_sort_desc = True
                elif sval in ("false", "0", "no", "off"):
                    eff_sort_desc = False
                else:
                    raise ValueError(f"invalid sort_desc {sort_desc!r}")
            eff_limit = int(limit) if (limit is not None and str(limit).strip() != "") else 20
            eff_offset = int(offset) if (offset is not None and str(offset).strip() != "") else 0
            parsed_filters: Any = None
            if filters is not None and str(filters).strip() != "":
                parsed_filters = json.loads(filters)
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload("INVALID_PARAMETER", str(exc)),
                headers=_STUDIO_CORS_HEADERS,
            )
        eff_q = query if query is not None else q
        q_args: dict[str, Any] = {
            "object_type": object_type,
            "actor_id": actor_id,
            "object_id": object_id,
            "query": eff_q,
            "sort_by": sort_by,
            "sort_desc": eff_sort_desc,
            "limit": eff_limit,
            "offset": eff_offset,
        }
        if parsed_filters is not None:
            q_args["filters"] = parsed_filters
        return _dispatch_studio_query(req, q_args)

    @router.post("/api/builder/studio/query")
    async def mcp_builder_studio_query_post(req: Request) -> Response:
        gated = _check_surface_enabled()
        if gated is not None:
            return gated
        auth_err = _check_bearer_token(req)
        if auth_err is not None:
            return auth_err
        try:
            body = json.loads((await req.body()).decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload("INVALID_PARAMETER", f"invalid JSON: {exc}"),
                headers=_STUDIO_CORS_HEADERS,
            )
        if not isinstance(body, Mapping):
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload("INVALID_PARAMETER", "request body must be an object"),
                headers=_STUDIO_CORS_HEADERS,
            )
        return _dispatch_studio_query(req, body)

    @router.post("/api/builder/studio/roleplay")
    async def mcp_builder_studio_roleplay(req: Request) -> Response:
        gated = _check_surface_enabled()
        if gated is not None:
            return gated
        auth_err = _check_bearer_token(req)
        if auth_err is not None:
            return auth_err
        try:
            body = json.loads((await req.body()).decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload("INVALID_PARAMETER", f"invalid JSON: {exc}"),
                headers=_STUDIO_CORS_HEADERS,
            )
        if not isinstance(body, Mapping):
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload("INVALID_PARAMETER", "request body must be an object"),
                headers=_STUDIO_CORS_HEADERS,
            )
        headers = {k: v for k, v in req.headers.items()}
        actor = mcp_server._resolve_actor(headers)
        base_url = f"{req.url.scheme}://{req.url.netloc}" if req.url.netloc else None
        try:
            payload = mcp_server._tool_roleplay(actor, body, base_url=base_url)
            if payload.get("accepted") and not payload.get("dry_run"):
                wi_seeds: list[str] = []
                wi_obj = payload.get("work_item")
                if isinstance(wi_obj, Mapping) and wi_obj.get("item_id"):
                    wi_seeds.append(str(wi_obj["item_id"]))
                for c_item in payload.get("created") or ():
                    if isinstance(c_item, Mapping) and c_item.get("object_type") == "WorkItem" and c_item.get("object_id"):
                        wi_seeds.append(str(c_item["object_id"]))
                if wi_seeds:
                    with mcp_server._lock, mcp_server.service._lock:
                        eff_iid = str(payload.get("instance_id") or mcp_server._active_instance_id or "main")
                        mdir_rp = mcp_server._active_model_dir_unlocked()
                        disp_rp = mcp_server.service._merged_display()
                        m_title_rp = str(mcp_server.service.builder_workspace.title_zh or mcp_server.service.app_title or "")
                    try:
                        auto_rp = await mcp_server.actor_adapters.dispatch_inbox_events(
                            mdir=mdir_rp,
                            instance_id=eff_iid,
                            run_with_runtime=lambda fn: mcp_server._run_with_active_or_instance_runtime(eff_iid, fn),
                            seed_item_ids=wi_seeds,
                            display=disp_rp,
                            model_title=m_title_rp,
                        )
                        payload["auto_dispatched"] = auto_rp
                    except Exception as exc:
                        payload["auto_dispatched"] = {"ok": False, "error": str(exc), "processed_count": 0}
            return JSONResponse(status_code=200, content=payload, headers=_STUDIO_CORS_HEADERS)
        except OpenOntologyError as exc:
            code = getattr(exc, "code", None) or "BUILDER_OP_REJECTED"
            err_body = _tool_error_payload(code, str(exc))
            err_body["accepted"] = False
            err_body["action_name"] = str(body.get("action_name") or "")
            err_body["actor_id"] = str(body.get("actor_id") or "")
            return JSONResponse(
                status_code=400,
                content=err_body,
                headers=_STUDIO_CORS_HEADERS,
            )
        except Exception as exc:
            err_body = _tool_error_payload("ACTION_VALIDATION_FAILED", str(exc))
            err_body["accepted"] = False
            err_body["action_name"] = str(body.get("action_name") or "")
            err_body["actor_id"] = str(body.get("actor_id") or "")
            return JSONResponse(
                status_code=400,
                content=err_body,
                headers=_STUDIO_CORS_HEADERS,
            )

    @router.post("/api/builder/studio/function")
    async def mcp_builder_studio_function(req: Request) -> Response:
        gated = _check_surface_enabled()
        if gated is not None:
            return gated
        auth_err = _check_bearer_token(req)
        if auth_err is not None:
            return auth_err
        try:
            body = json.loads((await req.body()).decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload("INVALID_PARAMETER", f"invalid JSON: {exc}"),
                headers=_STUDIO_CORS_HEADERS,
            )
        if not isinstance(body, Mapping):
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload("INVALID_PARAMETER", "request body must be an object"),
                headers=_STUDIO_CORS_HEADERS,
            )
        headers = {k: v for k, v in req.headers.items()}
        actor = mcp_server._resolve_actor(headers)
        try:
            payload = mcp_server._call_studio_function(actor, body)
            return JSONResponse(status_code=200, content=payload, headers=_STUDIO_CORS_HEADERS)
        except PermissionDeniedError as exc:
            code = getattr(exc, "code", None) or "PERMISSION_DENIED"
            return JSONResponse(
                status_code=403,
                content=_tool_error_payload(code, str(exc)),
                headers=_STUDIO_CORS_HEADERS,
            )
        except ObjectNotFoundError as exc:
            code = getattr(exc, "code", None) or "OBJECT_NOT_FOUND"
            return JSONResponse(
                status_code=404,
                content=_tool_error_payload(code, str(exc)),
                headers=_STUDIO_CORS_HEADERS,
            )
        except (OpenOntologyError, ValidationError, ValueError, TypeError) as exc:
            code = getattr(exc, "code", None) or "INVALID_PARAMETER"
            if isinstance(exc, ValidationError):
                hint = _validation_error_hint(
                    exc, mcp_server.service._merged_display(), mcp_server.service.runtime.spec
                )
            else:
                hint = _business_hint_for(code, str(exc))
                if code == "INVALID_PARAMETER" and hint == _BUSINESS_HINT_MAP.get("INVALID_PARAMETER"):
                    hint = "您提交的申请信息不完整或格式有误，请核对后重试。"
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload(code, str(exc), business_hint=hint),
                headers=_STUDIO_CORS_HEADERS,
            )

    @router.post("/api/builder/studio/switch")
    async def mcp_builder_studio_switch(req: Request) -> Response:
        gated = _check_surface_enabled()
        if gated is not None:
            return gated
        auth_err = _check_bearer_token(req)
        if auth_err is not None:
            return auth_err
        try:
            body = json.loads((await req.body()).decode("utf-8") or "{}")
            payload = mcp_server._tool_switch_ontology(body if isinstance(body, Mapping) else {})
            return JSONResponse(status_code=200, content=payload, headers=_STUDIO_CORS_HEADERS)
        except OpenOntologyError as exc:
            code = getattr(exc, "code", None) or "BUILDER_OP_REJECTED"
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload(code, str(exc)),
                headers=_STUDIO_CORS_HEADERS,
            )

    @router.post("/api/builder/studio/instances")
    async def mcp_builder_studio_instances(req: Request) -> Response:
        gated = _check_surface_enabled()
        if gated is not None:
            return gated
        auth_err = _check_bearer_token(req)
        if auth_err is not None:
            return auth_err
        try:
            body = json.loads((await req.body()).decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload("INVALID_PARAMETER", f"invalid JSON: {exc}"),
                headers=_STUDIO_CORS_HEADERS,
            )
        if not isinstance(body, Mapping):
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload("INVALID_PARAMETER", "request body must be an object"),
                headers=_STUDIO_CORS_HEADERS,
            )
        try:
            payload = mcp_server._tool_manage_instances(body)
            return JSONResponse(status_code=200, content=payload, headers=_STUDIO_CORS_HEADERS)
        except PermissionDeniedError as exc:
            code = getattr(exc, "code", None) or "PERMISSION_DENIED"
            return JSONResponse(
                status_code=403,
                content=_tool_error_payload(code, str(exc)),
                headers=_STUDIO_CORS_HEADERS,
            )
        except ObjectNotFoundError as exc:
            code = getattr(exc, "code", None) or "OBJECT_NOT_FOUND"
            return JSONResponse(
                status_code=404,
                content=_tool_error_payload(code, str(exc)),
                headers=_STUDIO_CORS_HEADERS,
            )
        except OpenOntologyError as exc:
            code = getattr(exc, "code", None) or "BUILDER_OP_REJECTED"
            status_code = 403 if code == BUILDER_LIVE_EDIT_DISABLED else 400
            return JSONResponse(
                status_code=status_code,
                content=_tool_error_payload(code, str(exc)),
                headers=_STUDIO_CORS_HEADERS,
            )

    @router.post("/api/builder/studio/undo")
    def mcp_builder_studio_undo(req: Request) -> Response:
        gated = _check_surface_enabled()
        if gated is not None:
            return gated
        auth_err = _check_bearer_token(req)
        if auth_err is not None:
            return auth_err
        headers = {k: v for k, v in req.headers.items()}
        actor = mcp_server._resolve_actor(headers)
        payload = mcp_server._tool_undo(actor)
        return JSONResponse(status_code=200, content=payload, headers=_STUDIO_CORS_HEADERS)

    async def _dispatch_negotiation(
        req: Request,
        fn: Callable[[Mapping[str, Any]], dict[str, Any]],
    ) -> Response:
        gated = _check_surface_enabled()
        if gated is not None:
            return gated
        auth_err = _check_bearer_token(req)
        if auth_err is not None:
            return auth_err
        try:
            body = json.loads((await req.body()).decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload("INVALID_PARAMETER", f"invalid JSON: {exc}"),
                headers=_STUDIO_CORS_HEADERS,
            )
        if not isinstance(body, Mapping):
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload("INVALID_PARAMETER", "request body must be an object"),
                headers=_STUDIO_CORS_HEADERS,
            )
        try:
            res = fn(body)
            payload = await res if inspect.isawaitable(res) else res
            return JSONResponse(status_code=200, content=payload, headers=_STUDIO_CORS_HEADERS)
        except PermissionDeniedError as exc:
            code = getattr(exc, "code", None) or "PERMISSION_DENIED"
            return JSONResponse(
                status_code=403,
                content=_tool_error_payload(code, str(exc)),
                headers=_STUDIO_CORS_HEADERS,
            )
        except ObjectNotFoundError as exc:
            code = getattr(exc, "code", None) or "OBJECT_NOT_FOUND"
            return JSONResponse(
                status_code=404,
                content=_tool_error_payload(code, str(exc)),
                headers=_STUDIO_CORS_HEADERS,
            )
        except (OpenOntologyError, ValidationError, ValueError, TypeError) as exc:
            code = getattr(exc, "code", None) or "INVALID_PARAMETER"
            if isinstance(exc, ValidationError):
                hint = _validation_error_hint(
                    exc, mcp_server.service._merged_display(), mcp_server.service.runtime.spec
                )
            else:
                hint = _business_hint_for(code, str(exc))
                if code == "INVALID_PARAMETER" and hint == _BUSINESS_HINT_MAP.get("INVALID_PARAMETER"):
                    hint = "您提交的申请信息不完整或格式有误，请核对后重试。"
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload(code, str(exc), business_hint=hint),
                headers=_STUDIO_CORS_HEADERS,
            )

    @router.post("/api/builder/studio/negotiation/open")
    async def mcp_builder_studio_neg_open(req: Request) -> Response:
        return await _dispatch_negotiation(req, mcp_server._studio_negotiation_open)

    @router.post("/api/builder/studio/negotiation/refresh")
    async def mcp_builder_studio_neg_refresh(req: Request) -> Response:
        return await _dispatch_negotiation(req, mcp_server._studio_negotiation_refresh)

    @router.post("/api/builder/studio/negotiation/exchange")
    async def mcp_builder_studio_neg_exchange(req: Request) -> Response:
        return await _dispatch_negotiation(req, mcp_server._studio_negotiation_exchange_async)

    @router.post("/api/builder/studio/negotiation/confirm")
    async def mcp_builder_studio_neg_confirm(req: Request) -> Response:
        return await _dispatch_negotiation(req, mcp_server._studio_negotiation_confirm_async)

    @router.post("/api/builder/studio/negotiation/cancel")
    async def mcp_builder_studio_neg_cancel(req: Request) -> Response:
        return await _dispatch_negotiation(req, mcp_server._studio_negotiation_cancel)

    @router.post("/api/builder/studio/role-sop")
    async def mcp_builder_studio_role_sop(req: Request) -> Response:
        gated = _check_surface_enabled()
        if gated is not None:
            return gated
        auth_err = _check_bearer_token(req)
        if auth_err is not None:
            return auth_err
        try:
            body = json.loads((await req.body()).decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload("INVALID_PARAMETER", f"invalid JSON: {exc}"),
                headers=_STUDIO_CORS_HEADERS,
            )
        if not isinstance(body, Mapping):
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload("INVALID_PARAMETER", "request body must be an object"),
                headers=_STUDIO_CORS_HEADERS,
            )
        actor = mcp_server._resolve_actor({k: v for k, v in req.headers.items()})
        try:
            payload = mcp_server._studio_role_sop(actor, body)
            return JSONResponse(status_code=200, content=payload, headers=_STUDIO_CORS_HEADERS)
        except OpenOntologyError as exc:
            code = getattr(exc, "code", None) or "INVALID_PARAMETER"
            status_code = 403 if code == BUILDER_LIVE_EDIT_DISABLED else 400
            return JSONResponse(
                status_code=status_code,
                content=_tool_error_payload(code, str(exc)),
                headers=_STUDIO_CORS_HEADERS,
            )

    @router.post("/api/builder/studio/fields")
    async def mcp_builder_studio_fields(req: Request) -> Response:
        gated = _check_surface_enabled()
        if gated is not None:
            return gated
        auth_err = _check_bearer_token(req)
        if auth_err is not None:
            return auth_err
        try:
            body = json.loads((await req.body()).decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload("INVALID_PARAMETER", f"invalid JSON: {exc}"),
                headers=_STUDIO_CORS_HEADERS,
            )
        if not isinstance(body, Mapping):
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload("INVALID_PARAMETER", "request body must be an object"),
                headers=_STUDIO_CORS_HEADERS,
            )
        actor = mcp_server._resolve_actor({k: v for k, v in req.headers.items()})
        base_url = f"{req.url.scheme}://{req.url.netloc}" if req.url.netloc else None
        try:
            payload = mcp_server._studio_fields_manage(actor, body, base_url=base_url)
            return JSONResponse(status_code=200, content=payload, headers=_STUDIO_CORS_HEADERS)
        except OpenOntologyError as exc:
            code = getattr(exc, "code", None) or "INVALID_PARAMETER"
            if code == BUILDER_LIVE_EDIT_DISABLED:
                status_code = 403
            elif isinstance(exc, ObjectNotFoundError):
                status_code = 404
            else:
                status_code = 400
            return JSONResponse(
                status_code=status_code,
                content=_tool_error_payload(code, str(exc)),
                headers=_STUDIO_CORS_HEADERS,
            )

    @router.post("/api/builder/studio/actors")
    async def mcp_builder_studio_actors(req: Request) -> Response:
        gated = _check_surface_enabled()
        if gated is not None:
            return gated
        auth_err = _check_bearer_token(req)
        if auth_err is not None:
            return auth_err
        try:
            body = json.loads((await req.body()).decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload("INVALID_PARAMETER", f"invalid JSON: {exc}"),
                headers=_STUDIO_CORS_HEADERS,
            )
        if not isinstance(body, Mapping):
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload("INVALID_PARAMETER", "request body must be an object"),
                headers=_STUDIO_CORS_HEADERS,
            )
        actor = mcp_server._resolve_actor({k: v for k, v in req.headers.items()})
        try:
            payload = await mcp_server._studio_actors_manage_async(actor, body)
            return JSONResponse(status_code=200, content=payload, headers=_STUDIO_CORS_HEADERS)
        except ObjectNotFoundError as exc:
            return JSONResponse(
                status_code=404,
                content=_tool_error_payload("OBJECT_NOT_FOUND", str(exc)),
                headers=_STUDIO_CORS_HEADERS,
            )
        except (OpenOntologyError, ValidationError, ValueError, TypeError) as exc:
            code = getattr(exc, "code", None) or "INVALID_PARAMETER"
            status_code = 403 if code == BUILDER_LIVE_EDIT_DISABLED else 400
            return JSONResponse(
                status_code=status_code,
                content=_tool_error_payload(code, str(exc)),
                headers=_STUDIO_CORS_HEADERS,
            )

    @router.post("/api/builder/studio/actors/chat")
    async def mcp_builder_studio_actors_chat(req: Request) -> Response:
        return await _dispatch_negotiation(req, mcp_server._studio_actors_chat_async)

    @router.post("/api/builder/studio/actors/process-inbox")
    async def mcp_builder_studio_actors_process_inbox(req: Request) -> Response:
        return await _dispatch_negotiation(req, mcp_server._studio_actors_process_inbox_async)

    @router.post("/api/builder/studio/inbox/resolve")
    async def mcp_builder_studio_inbox_resolve(req: Request) -> Response:
        gated = _check_surface_enabled()
        if gated is not None:
            return gated
        auth_err = _check_bearer_token(req)
        if auth_err is not None:
            return auth_err
        try:
            body = json.loads((await req.body()).decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload("INVALID_PARAMETER", f"invalid JSON: {exc}"),
                headers=_STUDIO_CORS_HEADERS,
            )
        if not isinstance(body, Mapping):
            return JSONResponse(
                status_code=400,
                content=_tool_error_payload("INVALID_PARAMETER", "request body must be an object"),
                headers=_STUDIO_CORS_HEADERS,
            )
        actor = mcp_server._resolve_actor({k: v for k, v in req.headers.items()})
        try:
            payload = await mcp_server._studio_inbox_resolve_async(actor, body)
            return JSONResponse(status_code=200, content=payload, headers=_STUDIO_CORS_HEADERS)
        except PermissionDeniedError as exc:
            code = getattr(exc, "code", None) or "PERMISSION_DENIED"
            err_body = _tool_error_payload(code, str(exc))
            err_body["business_hint"] = _translate_error_hint(
                code, str(exc), display=mcp_server.service._merged_display()
            )
            return JSONResponse(status_code=403, content=err_body, headers=_STUDIO_CORS_HEADERS)
        except ObjectNotFoundError as exc:
            code = getattr(exc, "code", None) or "OBJECT_NOT_FOUND"
            err_body = _tool_error_payload(code, str(exc))
            err_body["business_hint"] = _translate_error_hint(
                code, str(exc), display=mcp_server.service._merged_display()
            )
            return JSONResponse(status_code=404, content=err_body, headers=_STUDIO_CORS_HEADERS)
        except (OpenOntologyError, ValidationError, ValueError, TypeError) as exc:
            code = getattr(exc, "code", None) or "INVALID_PARAMETER"
            status_code = 403 if code == BUILDER_LIVE_EDIT_DISABLED else 400
            err_body = _tool_error_payload(code, str(exc))
            err_body["business_hint"] = _translate_error_hint(
                code, str(exc), display=mcp_server.service._merged_display()
            )
            return JSONResponse(status_code=status_code, content=err_body, headers=_STUDIO_CORS_HEADERS)

    @router.get("/api/builder/studio/negotiation/{session_id}")
    def mcp_builder_studio_neg_get(req: Request, session_id: str) -> Response:
        gated = _check_surface_enabled()
        if gated is not None:
            return gated
        auth_err = _check_bearer_token(req)
        if auth_err is not None:
            return auth_err
        try:
            payload = mcp_server._studio_negotiation_get(session_id)
            return JSONResponse(status_code=200, content=payload, headers=_STUDIO_CORS_HEADERS)
        except ObjectNotFoundError as exc:
            return JSONResponse(
                status_code=404,
                content=_tool_error_payload("OBJECT_NOT_FOUND", str(exc)),
                headers=_STUDIO_CORS_HEADERS,
            )

    return router


def _load_cli_service(spec_arg: str) -> ConsoleService:
    # Delegate dynamic symbol resolution to design.py to keep dynamic imports isolated.
    from .design import load_symbol_arg

    symbol = load_symbol_arg(spec_arg)
    produced = symbol() if callable(symbol) else symbol
    if isinstance(produced, ConsoleService):
        return produced
    if isinstance(produced, OntologyRuntime):
        return ConsoleService(
            produced,
            demo_actor_switch=True,
            enabled_surfaces=("builder", "app"),
            allow_live_builder_edit=True,
        )
    if isinstance(produced, OntologySpec):
        rt = OntologyRuntime(produced, db_path=":memory:")
        return ConsoleService(
            rt,
            demo_actor_switch=True,
            enabled_surfaces=("builder", "app"),
            allow_live_builder_edit=True,
        )
    raise TypeError(
        "--spec must resolve to a ConsoleService, OntologyRuntime, or OntologySpec"
    )


def _build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m open_ontology.builder_mcp",
        description="Run OpenOntology Builder MCP Server over stdio (with optional live /app preview server).",
    )
    parser.add_argument(
        "--spec",
        required=True,
        help="Python target 'module.path:symbol' returning ConsoleService, OntologyRuntime, or OntologySpec.",
    )
    parser.add_argument(
        "--preview-port",
        type=int,
        default=None,
        help="Optional loopback HTTP port for same-process live /app preview server.",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Bind host when --preview-port is specified (default: 127.0.0.1).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_cli_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    service = _load_cli_service(args.spec)
    preview_handle = None
    preview_base_url: str | None = None
    try:
        if args.preview_port is not None:
            preview_handle = start_console_server(
                service,
                host=args.host,
                port=int(args.preview_port),
                enabled_surfaces=("builder", "app"),
            )
            preview_base_url = preview_handle.base_url
            sys.stderr.write(f"Builder preview server listening on {preview_base_url}\n")
            sys.stderr.flush()
        server = BuilderMCPServer(service, preview_base_url=preview_base_url)
        server.serve_stdio()
        return 0
    finally:
        if preview_handle is not None:
            preview_handle.stop()
        else:
            service.close()
        try:
            service.runtime.close()
        except Exception:
            pass


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())


__all__ = [
    "BuilderMCPServer",
    "DEFAULT_PROTOCOL_VERSION",
    "SERVER_NAME",
    "SERVER_VERSION",
    "SUPPORTED_PROTOCOL_VERSIONS",
    "create_builder_mcp_router",
    "main",
    "serve_stdio",
]
