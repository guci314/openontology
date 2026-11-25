"""Pure M2 streaming AI-FDE implementation & mounting copilot over ``/api/fde/*``.

Strictly dual-gated (``fde`` physical surface + admin RBAC) and zero-``exec``:
* Inspects live Org / Role Agent / External Software topology.
* Mounts or updates org units & members via ``OrgDirectory.apply_delta``.
* Provisions or toggles Role Agent workers via ``RoleAgentRegistry`` with deterministic
  ``system_prompt`` compilation (defaulting safely to ``SHADOW`` mode).
* Verifies Sightline RLS & column masking live via ``OntologySqlShell``.
* Switches mounted ``DeviceDriverRegistry`` lifecycle states and deterministically
  generates AST-validated ``SourceBridge`` Python adapter scaffolds.
"""

from __future__ import annotations

import json
from typing import Any, Iterator, Mapping, Sequence
import uuid

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from .fde_surfaces import (
    _FDE_TO_DRIVER_STATUS,
    _build_fde_agents_snapshot,
    _build_fde_org_snapshot,
    _build_fde_software_snapshot,
    _extract_device_registry,
    _resolve_sightline_actor,
    provision_role_agent_instance,
    render_driver_scaffold,
)
from .adapter_prosecutor import ProsecutorAuditRequest, run_prosecutor_audit
from .org_authority import OrgMember, OrgUnit
from .spec import Actor, OpenOntologyError
from .sql_shell import OntologySqlShell

__all__ = [
    "FdeAssistantChatPayload",
    "create_fde_copilot_router",
    "stream_fde_copilot_chat",
]


class FdeAssistantChatPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = ""
    history: list[dict[str, Any]] = Field(default_factory=list)


def _format_sse_event(event_name: str, payload: Mapping[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(dict(payload), ensure_ascii=False)}\n\n"


def _iter_text_chunks(text: str, *, chunk_size: int = 12) -> Iterator[str]:
    cleaned = str(text or "")
    if not cleaned:
        return
    step = max(1, int(chunk_size))
    for i in range(0, len(cleaned), step):
        yield cleaned[i : i + step]


def _build_fde_copilot_tools() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": "inspect_fde_topology",
                "description": "只读检视当前组织架构（部门与成员）、岗位权限及在岗 RoleAgent 编队、外部软件驱动与对象路由归属。",
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "mount_org_member",
                "description": "挂载或调整人类与组织成员（调用 OrgDirectory.apply_delta 新增部门、新增/更新在岗人员或停用离职人员）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "user_id": {"type": "string", "description": "快捷单人挂载成员 ID"},
                        "display_name": {"type": "string", "description": "快捷单人显示姓名"},
                        "role": {"type": "string", "description": "目标模型岗位名（必须在 spec.roles 中）"},
                        "unit_id": {"type": "string", "description": "所属组织单元 ID（可选，默认挂载根或首个部门）"},
                        "title": {"type": "string", "description": "岗位头衔（可选）"},
                        "extra_clearance_tags": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "附加行级数据权限标签，如 ['*'] 或 ['sector:alpha']",
                        },
                        "active": {"type": "boolean", "description": "是否在岗激活"},
                        "upsert_units": {
                            "type": "array",
                            "items": {"type": "object"},
                            "description": "批量新增/更新组织单元列表",
                        },
                        "upsert_members": {
                            "type": "array",
                            "items": {"type": "object"},
                            "description": "批量新增/更新组织成员列表",
                        },
                        "deactivate_member_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "待停用成员 user_id 列表",
                        },
                    },
                    "additionalProperties": True,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "provision_role_agent",
                "description": "为模型中已声明的岗位招募并上岗 RoleAgent 实例（默认 SHADOW 实习观望态，确定性编译 system_prompt），或暂停/恢复/移除已有实例。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "operation": {
                            "type": "string",
                            "enum": ["provision", "pause", "resume", "remove"],
                            "description": "操作类型，默认 provision 招募上岗",
                        },
                        "worker_id": {"type": "string", "description": "已有 worker_id（用于 pause/resume/remove 或指定新 ID）"},
                        "role": {"type": "string", "description": "目标岗位 Role 名（provision 时必填）"},
                        "actor_id": {"type": "string", "description": "新建实例 Actor ID（可选，未填时自动建议）"},
                        "display_name": {"type": "string", "description": "数字员工中文显示名"},
                        "clearance_tags": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "行级安全范围标签列表，默认 ['*']",
                        },
                        "initial_mode": {
                            "type": "string",
                            "enum": ["SHADOW", "COPILOT_ESCALATE", "AUTO_UNDER_CEILING"],
                            "description": "初始安全自治档位，默认 SHADOW",
                        },
                        "max_value": {"type": "number", "description": "限额自动上限（AUTO_UNDER_CEILING 时可选）"},
                        "custom_instructions": {"type": "string", "description": "FDE 补充作业要求"},
                        "sync_to_org_directory": {
                            "type": "boolean",
                            "description": "是否同步记入组织目录（默认 false）",
                        },
                        "unit_id": {"type": "string", "description": "同步组织目录时挂载部门 ID"},
                    },
                    "additionalProperties": True,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "run_agent_sightline_sql",
                "description": "以指定岗位或刚上岗 Agent 视角运行只读 ANSI SQL，立即验真其 RLS 行级边界与列级脱敏效果。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "role": {"type": "string"},
                        "actor_id": {"type": "string"},
                        "sql": {"type": "string", "description": "仅允许只读 SELECT 语句"},
                        "clearance_tags": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["role", "sql"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "set_software_driver_status",
                "description": "在线热切换已挂载外部软件驱动的生命周期状态（MOUNTED / DRAINING / DETACHED）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "device_id": {"type": "string"},
                        "status": {"type": "string", "enum": ["MOUNTED", "DRAINING", "DETACHED"]},
                    },
                    "required": ["device_id", "status"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "generate_software_driver_scaffold",
                "description": "确定性生成外部软件 SourceBridge / MountedDevice Python 适配骨架代码与五关验证交接清单（通过 AST 校验，不直接 Web 热执行）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "device_id": {"type": "string"},
                        "system_name": {"type": "string"},
                        "kind": {"type": "string"},
                        "endpoint": {"type": "string"},
                        "owned_object_types": {"type": "array", "items": {"type": "string"}},
                        "shared_object_types": {"type": "array", "items": {"type": "string"}},
                        "handled_actions": {"type": "array", "items": {"type": "string"}},
                        "allow_source_revert": {"type": "boolean"},
                    },
                    "required": ["device_id"],
                    "additionalProperties": True,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "prosecute_software_adapter",
                "description": (
                    "外部软件适配器物理写足迹（ΔS_ext）与红队检察官联合审计："
                    "检测多步事务半截子漏写、越界写未声明表、草稿概念绑定、分/元量纲换算缺失，"
                    "以及多列候选口径灰区自动投递内部治理消歧工单。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "mode": {
                            "type": "string",
                            "enum": ["preset", "custom"],
                            "description": "审计模式：preset 运行内置 SQLite 沙箱用例；custom 对传入 Python 驱动源码执行纯 AST 静态审计。",
                        },
                        "preset_id": {
                            "type": "string",
                            "enum": [
                                "truncated_multistep_trap",
                                "gray_zone_dual_concept",
                                "verified_full_multistep",
                            ],
                        },
                        "driver_source": {"type": "string"},
                        "mapped_tables": {"type": "array", "items": {"type": "string"}},
                        "target_object_type": {"type": "string"},
                        "target_action": {"type": "string"},
                        "auto_open_work_item": {"type": "boolean"},
                        "judge_with_llm": {"type": "boolean"},
                    },
                    "additionalProperties": True,
                },
            },
        },
    ]


def _build_fde_copilot_system_prompt(service: Any, actor: Actor) -> str:
    spec = service.runtime.spec
    roles = [r for r in sorted(spec.roles) if r != "system"]
    obj_types = sorted(spec.object_types.keys())
    actions = sorted(spec.actions.keys())
    reg = getattr(service, "role_agent_registry", None)
    worker_count = len(reg.list_workers()) if reg is not None else 0
    return (
        "你是 OpenOntology FDE（现场实施工程师）三大挂载装配助手。\n"
        f"当前操作管理员：{actor.actor_id}（role={actor.role}），运行模式={service.runtime.world_mode}，"
        f"已声明岗位={roles}，已注册对象={obj_types}，已注册动作={actions}，当前在岗 Agent 数={worker_count}。\n\n"
        "职责与安全准则：\n"
        "1. 当 FDE 要求「挂人/组织」时，调用 `mount_org_member` 增改部门、人员或停用离职账号；\n"
        "2. 当 FDE 要求「挂岗位 Agent / 生成数字员工」时，优先调用 `provision_role_agent`（默认 `initial_mode='SHADOW'` 安全实习上岗），"
        "向 FDE 明确汇报生成的 `actor_id`、`worker_id`、权限标签范围与编译后的 `System Prompt` 关键约束，并可用 `run_agent_sightline_sql` 立即验真权限边界；\n"
        "3. 当 FDE 要求热切外部软件连接器时调 `set_software_driver_status`；当要求接入全新外部软件时，调用 `generate_software_driver_scaffold` 输出标准 Python 驱动骨架与离线五关交接清单，绝不宣称在 Web 内热执行未知外部代码；\n"
        "4. 当 FDE 要求审查外部适配器是否存在假阳性伪通过、漏写关联副表、越界写旁路表、量纲漂移或字段口径灰区时，调用 `prosecute_software_adapter` 执行 ΔS_ext 物理写足迹 + AST 红队检察官审计；\n"
        "5. 回答使用简明专业中文，严禁编造不存在的工具、字段、动作或 API 路径。"
    )


def _execute_fde_copilot_tool(
    service: Any,
    tool_name: str,
    args: Mapping[str, Any],
    actor: Actor,
    tool_trace: list[dict[str, Any]],
    applied_actions: list[dict[str, Any]],
) -> tuple[dict[str, Any], bool]:
    if tool_name == "prosecute_software_adapter":
        try:
            with service._lock:
                service._require_admin_ops(actor)
            raw_mode = str(args.get("mode") or "").strip().lower()
            if raw_mode not in ("preset", "custom"):
                raw_mode = (
                    "custom" if str(args.get("driver_source") or "").strip() else "preset"
                )
            req_obj = ProsecutorAuditRequest(
                mode=raw_mode,  # type: ignore[arg-type]
                preset_id=(
                    str(args.get("preset_id") or "truncated_multistep_trap").strip()
                    if raw_mode == "preset"
                    else None
                ),
                driver_source=str(args.get("driver_source") or ""),
                mapped_tables=[
                    str(t).strip()
                    for t in (args.get("mapped_tables") or ())
                    if str(t).strip()
                ],
                target_object_type=str(args.get("target_object_type") or "").strip(),
                target_action=str(args.get("target_action") or "").strip(),
                auto_open_work_item=bool(args.get("auto_open_work_item", True)),
                judge_with_llm=bool(args.get("judge_with_llm", True)),
            )
            report = run_prosecutor_audit(service, req_obj, caller_actor=actor)
            mutated = bool(report.spawned_work_item_id)
            if mutated:
                with service._lock:
                    service.notify_workers()
            summary = f"红队检察官审计 [{report.verdict}]：{report.summary_zh[:72]}"
            tool_trace.append({"tool": tool_name, "summary": summary, "ok": True})
            payload_dict = report.model_dump(mode="json")
            if mutated:
                applied_actions.append(
                    {
                        "kind": "adapter_prosecutor_disambiguation",
                        "summary": summary,
                        "verdict": report.verdict,
                        "work_item_id": report.spawned_work_item_id,
                        "assignee_role": report.spawned_work_item_role,
                    }
                )
            return (payload_dict, mutated)
        except (OpenOntologyError, ValueError, KeyError, TypeError) as exc:
            err_code = getattr(exc, "code", None) or "FDE_TOOL_ERROR"
            tool_trace.append(
                {
                    "tool": tool_name,
                    "summary": f"工具执行失败：{str(exc)[:60]}",
                    "ok": False,
                }
            )
            return ({"ok": False, "error_code": err_code, "error": str(exc)}, False)

    with service._lock:
        try:
            if tool_name == "inspect_fde_topology":
                org_snap = _build_fde_org_snapshot(service)
                agents_snap = _build_fde_agents_snapshot(service)
                sw_snap = _build_fde_software_snapshot(service)
                tool_trace.append(
                    {
                        "tool": tool_name,
                        "summary": (
                            f"检视 FDE 拓扑：{len(org_snap['members'])} 名成员 · "
                            f"{len(agents_snap['role_workers']['workers'])} 个在岗 Agent · "
                            f"{len(sw_snap['devices'])} 台外部驱动"
                        ),
                        "ok": True,
                    }
                )
                return (
                    {
                        "ok": True,
                        "world_mode": sw_snap["world_mode"],
                        "org": {
                            "org_bound": org_snap["org_bound"],
                            "snapshot_version": org_snap["snapshot_version"],
                            "units": org_snap["units"],
                            "members": org_snap["members"],
                            "sod_diagnostics": org_snap["sod_diagnostics"],
                        },
                        "roles": [
                            {
                                "role": a["role"],
                                "display_name": a["display_name"],
                                "autonomy_mode": a["autonomy_mode"],
                                "allowed_actions": [x["name"] for x in a["allowed_actions"]],
                                "masked_fields": a["masked_fields"],
                            }
                            for a in agents_snap["agents"]
                        ],
                        "role_workers": agents_snap["role_workers"]["workers"],
                        "software": {
                            "devices": sw_snap["devices"],
                            "object_routing": sw_snap["object_routing"],
                            "unbound_coupled_actions": sw_snap["unbound_coupled_actions"],
                        },
                    },
                    False,
                )

            if tool_name == "mount_org_member":
                org = service.org_directory
                if org is None:
                    raise ValueError("当前运行实例未挂载 OrgDirectory 组织目录")
                units_in = [OrgUnit(**dict(u)) for u in (args.get("upsert_units") or ())]
                members_in = [OrgMember(**dict(m)) for m in (args.get("upsert_members") or ())]
                deactivate_ids = [str(x).strip() for x in (args.get("deactivate_member_ids") or ()) if str(x).strip()]

                if args.get("user_id"):
                    existing_units = org.list_units()
                    all_unit_ids = {u.unit_id for u in existing_units} | {u.unit_id for u in units_in}
                    req_uid = str(args.get("unit_id") or "").strip()
                    if not req_uid and existing_units:
                        req_uid = existing_units[0].unit_id
                    elif not req_uid and units_in:
                        req_uid = units_in[0].unit_id
                    if not req_uid or req_uid not in all_unit_ids:
                        raise ValueError(f"未找到组织单元 {req_uid!r}")
                    m_role = str(args.get("role") or "").strip()
                    if m_role not in service.runtime.spec.roles or m_role == "system":
                        raise ValueError(f"岗位 {m_role!r} 未在模型 spec.roles 中声明")
                    members_in.append(
                        OrgMember(
                            user_id=str(args["user_id"]).strip(),
                            display_name=str(args.get("display_name") or args["user_id"]).strip(),
                            role=m_role,
                            unit_id=req_uid,
                            title=str(args.get("title") or "").strip(),
                            extra_clearance_tags=[
                                str(t).strip()
                                for t in (args.get("extra_clearance_tags") or ())
                                if str(t).strip()
                            ],
                            active=bool(args.get("active", True)),
                        )
                    )

                for m in members_in:
                    if m.role not in service.runtime.spec.roles or m.role == "system":
                        raise ValueError(f"岗位 {m.role!r} 未在模型 spec.roles 中声明")

                diff = org.apply_delta(
                    upsert_units=units_in,
                    upsert_members=members_in,
                    deactivate_user_ids=deactivate_ids,
                    source=f"fde_copilot:{actor.actor_id}",
                    preserve_existing_tokens=True,
                )
                diff_dict = diff.model_dump(mode="json")
                summary = (
                    f"组织目录同步完成（v{diff.version}）："
                    f"新增成员 {len(diff.added_members)} / 更新 {len(diff.updated_members)} / "
                    f"停用 {len(diff.deactivated_members)}"
                )
                tool_trace.append({"tool": tool_name, "summary": summary, "ok": True})
                applied_actions.append(
                    {
                        "kind": "org_mount",
                        "summary": summary,
                        "snapshot_version": diff.version,
                        "diff": diff_dict,
                    }
                )
                return ({"ok": True, "snapshot_version": diff.version, "diff": diff_dict}, True)

            if tool_name == "provision_role_agent":
                op = str(args.get("operation") or "provision").strip().lower()
                reg = getattr(service, "role_agent_registry", None)
                if reg is None:
                    raise ValueError("当前服务未配置 RoleAgentRegistry")
                if op in ("pause", "resume"):
                    wid = str(args.get("worker_id") or "").strip()
                    w = reg.set_worker_enabled(wid, op == "resume")
                    summary = (
                        f"已{'恢复上岗' if w.enabled else '下岗暂停'}岗位 Agent {w.display_name}（{w.worker_id}）"
                    )
                    tool_trace.append({"tool": tool_name, "summary": summary, "ok": True})
                    applied_actions.append(
                        {
                            "kind": "agent_toggle",
                            "summary": summary,
                            "worker_id": w.worker_id,
                            "enabled": bool(w.enabled),
                        }
                    )
                    return (
                        {"ok": True, "worker_id": w.worker_id, "enabled": bool(w.enabled)},
                        True,
                    )
                if op == "remove":
                    wid = str(args.get("worker_id") or "").strip()
                    w = reg.remove_worker(wid)
                    summary = f"已吊销移除岗位 Agent {w.display_name}（{w.worker_id}）"
                    tool_trace.append({"tool": tool_name, "summary": summary, "ok": True})
                    applied_actions.append(
                        {"kind": "agent_remove", "summary": summary, "worker_id": w.worker_id}
                    )
                    return ({"ok": True, "removed_worker_id": w.worker_id}, True)

                raw_tags = args.get("clearance_tags")
                tags = (
                    [str(t).strip() for t in raw_tags if str(t).strip()]
                    if isinstance(raw_tags, Sequence) and not isinstance(raw_tags, (str, bytes))
                    else None
                )
                raw_max = args.get("max_value")
                max_val = float(raw_max) if isinstance(raw_max, (int, float)) else None
                created = provision_role_agent_instance(
                    service,
                    role=str(args.get("role") or "").strip(),
                    actor_id=(str(args["actor_id"]) if args.get("actor_id") is not None else None),
                    display_name=str(args.get("display_name") or ""),
                    clearance_tags=tags,
                    initial_mode=str(args.get("initial_mode") or "SHADOW"),  # type: ignore[arg-type]
                    max_value=max_val,
                    custom_instructions=str(args.get("custom_instructions") or ""),
                    sync_to_org_directory=bool(args.get("sync_to_org_directory", False)),
                    unit_id=str(args.get("unit_id") or ""),
                    worker_id=(str(args["worker_id"]) if args.get("worker_id") else None),
                    provisioned_by=f"fde_copilot:{actor.actor_id}",
                )
                summary = (
                    f"已招募并上岗岗位 Agent「{created['display_name']}」"
                    f"（{created['actor_id']} / 岗位={created['role']} / 档位={created['autonomy_mode']}）"
                )
                tool_trace.append({"tool": tool_name, "summary": summary, "ok": True})
                applied_actions.append(
                    {
                        "kind": "agent_provision",
                        "summary": summary,
                        "worker_id": created["worker_id"],
                        "actor_id": created["actor_id"],
                        "role": created["role"],
                        "autonomy_mode": created["autonomy_mode"],
                        "clearance_tags": created["clearance_tags"],
                    }
                )
                return (
                    {
                        "ok": True,
                        "worker": {k: v for k, v in created.items() if k != "system_prompt"},
                        "system_prompt": created["system_prompt"],
                    },
                    True,
                )

            if tool_name == "run_agent_sightline_sql":
                raw_tags = args.get("clearance_tags")
                tags = (
                    [str(t).strip() for t in raw_tags if str(t).strip()]
                    if isinstance(raw_tags, Sequence) and not isinstance(raw_tags, (str, bytes))
                    else None
                )
                target_actor = _resolve_sightline_actor(
                    service,
                    role=str(args.get("role") or ""),
                    actor_id=str(args.get("actor_id") or "") or None,
                    clearance_tags=tags,
                )
                res = OntologySqlShell(service.runtime).query(str(args.get("sql") or ""), target_actor)
                tool_trace.append(
                    {
                        "tool": tool_name,
                        "summary": f"Sightline SQL ({target_actor.actor_id}) 返回 {res.row_count} 行",
                        "ok": True,
                    }
                )
                return (
                    {
                        "ok": True,
                        "actor": {
                            "actor_id": target_actor.actor_id,
                            "role": target_actor.role,
                            "clearance_tags": sorted(target_actor.clearance_tags),
                        },
                        "columns": list(res.columns),
                        "rows": [dict(r) for r in res.rows[:20]],
                        "row_count": int(res.row_count),
                        "masked_columns": list(res.masked_columns_applied),
                    },
                    False,
                )

            if tool_name == "set_software_driver_status":
                reg = _extract_device_registry(service)
                if reg is None:
                    raise ValueError("当前未挂载 DeviceDriverRegistry")
                did = str(args.get("device_id") or "").strip()
                st_in = str(args.get("status") or "").strip().upper()
                mapped = _FDE_TO_DRIVER_STATUS.get(st_in)
                if mapped is None:
                    raise ValueError(f"非法驱动状态 {st_in!r}")
                reg.set_status(did, mapped)
                summary = f"驱动 {did} 已切换至 {st_in}"
                tool_trace.append({"tool": tool_name, "summary": summary, "ok": True})
                applied_actions.append(
                    {"kind": "software_status", "summary": summary, "device_id": did, "status": st_in}
                )
                return ({"ok": True, "device_id": did, "status": st_in}, True)

            if tool_name == "generate_software_driver_scaffold":
                scaffold = render_driver_scaffold(
                    device_id=str(args.get("device_id") or ""),
                    system_name=str(args.get("system_name") or ""),
                    kind=str(args.get("kind") or "rest_api"),
                    endpoint=str(args.get("endpoint") or "https://external-system.example.internal/api"),
                    owned_object_types=list(args.get("owned_object_types") or ()),
                    shared_object_types=list(args.get("shared_object_types") or ()),
                    handled_actions=list(args.get("handled_actions") or ()),
                    allow_source_revert=bool(args.get("allow_source_revert", False)),
                    spec=service.runtime.spec,
                )
                summary = f"已生成外部软件驱动骨架 {scaffold['filename']}（AST 校验通过）"
                tool_trace.append({"tool": tool_name, "summary": summary, "ok": True})
                applied_actions.append(
                    {
                        "kind": "driver_scaffold",
                        "summary": summary,
                        "device_id": scaffold["device_id"],
                        "filename": scaffold["filename"],
                        "code": scaffold["code"],
                        "handover_checklist": scaffold["handover_checklist"],
                    }
                )
                return (scaffold, False)

            tool_trace.append({"tool": tool_name, "summary": f"未知工具 {tool_name}", "ok": False})
            return ({"ok": False, "error_code": "UNKNOWN_TOOL", "error": f"unsupported tool {tool_name!r}"}, False)
        except (OpenOntologyError, ValueError, KeyError, TypeError) as exc:
            err_code = getattr(exc, "code", None) or "FDE_TOOL_ERROR"
            tool_trace.append(
                {"tool": tool_name, "summary": f"工具执行失败：{str(exc)[:60]}", "ok": False}
            )
            return ({"ok": False, "error_code": err_code, "error": str(exc)}, False)


def stream_fde_copilot_chat(
    service: Any,
    payload: FdeAssistantChatPayload,
    actor: Actor,
) -> Iterator[str]:
    """Stream SSE events (tool/delta/done/error) for ``POST /api/fde/assistant/stream``."""
    try:
        with service._lock:
            question = (payload.message or "").strip()
            llm_ready, cfg, model_label = service._resolve_llm_mode_and_cfg()

        tool_trace: list[dict[str, Any]] = []
        applied_actions: list[dict[str, Any]] = []
        fde_mutated = False

        if not question or not llm_ready:
            topo, _ = _execute_fde_copilot_tool(
                service,
                "inspect_fde_topology",
                {},
                actor,
                tool_trace,
                applied_actions,
            )
            for tr in tool_trace:
                yield _format_sse_event("tool", tr)

            org_cnt = len(topo["org"]["members"]) if isinstance(topo.get("org"), Mapping) else 0
            worker_cnt = len(topo.get("role_workers") or ())
            role_names = ", ".join(r["role"] for r in (topo.get("roles") or ()))
            dev_cnt = len((topo.get("software") or {}).get("devices") or ())
            if not question:
                reply = (
                    f"您好！我是 AI-FDE 实施装配助手。当前系统共配置 {org_cnt} 名组织成员、"
                    f"{worker_cnt} 个在岗岗位 Agent（可用岗位：{role_names}）、{dev_cnt} 台外部软件驱动。"
                    "请直接告诉我需要挂载哪位成员、招募哪个岗位的数字员工，或生成外部系统驱动骨架。"
                )
            else:
                reply = (
                    f"当前处于离线装配辅助模式，已完成 FDE 全局拓扑核查（{org_cnt} 名成员 / {worker_cnt} 个岗位 Agent / {dev_cnt} 台外部软件驱动；可用岗位：{role_names}）。"
                    "您可以直接使用页面上的「生成岗位 Agent」「新增成员」或「生成外部驱动骨架」表单完成配置；配置在线模型密钥后，我还可自动调度工具链帮您一键装配。"
                )
            for ch in _iter_text_chunks(reply):
                yield _format_sse_event("delta", {"text": ch})
            yield _format_sse_event(
                "done",
                {
                    "ok": True,
                    "reply": reply,
                    "assistant_mode": "offline_fallback",
                    "assistant_model": None,
                    "tool_trace": tool_trace,
                    "applied_actions": applied_actions,
                    "fde_mutated": False,
                },
            )
            return

        with service._lock:
            sys_prompt = _build_fde_copilot_system_prompt(service, actor)
        tools = _build_fde_copilot_tools()
        history = service._sanitize_llm_history(payload.history)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": sys_prompt},
            *history,
            {"role": "user", "content": question},
        ]

        final_reply = ""
        llm_error_note = ""
        streamed_text = False
        resolved_model = model_label or "deepseek-flash"

        def _invoke_once(body: Mapping[str, Any]) -> Iterator[tuple[str, Any]]:
            if service.assistant_llm_client is not None:
                resp = service.assistant_llm_client(dict(body))
                choices = resp.get("choices") if isinstance(resp, Mapping) else None
                if not isinstance(choices, list) or not choices:
                    raise RuntimeError("LLM returned empty choices")
                msg = choices[0].get("message") if isinstance(choices[0], Mapping) else None
                if not isinstance(msg, Mapping):
                    raise RuntimeError("LLM returned invalid message")
                raw_tcs = msg.get("tool_calls") or []
                content_str = str(msg.get("content") or "")
                if not raw_tcs and content_str.strip():
                    for ch in _iter_text_chunks(content_str.strip()):
                        yield ("delta", ch)
                yield ("message", msg)
                return

            assert cfg is not None
            for ev in service._stream_llm_chat(cfg, body, timeout_s=45.0):
                if ev["type"] == "delta" and ev.get("text"):
                    yield ("delta", str(ev["text"]))
                elif ev["type"] == "message":
                    yield ("message", ev["message"])

        try:
            for _ in range(5):
                msg: Mapping[str, Any] = {}
                for kind, item in _invoke_once(
                    {
                        "model": resolved_model,
                        "messages": messages,
                        "tools": tools,
                        "tool_choice": "auto",
                        "temperature": 0.1,
                    }
                ):
                    if kind == "delta":
                        streamed_text = True
                        yield _format_sse_event("delta", {"text": item})
                    elif kind == "message":
                        msg = item
                raw_tool_calls = msg.get("tool_calls") or []
                if not raw_tool_calls:
                    final_reply = str(msg.get("content") or "").strip()
                    break

                assistant_turn: dict[str, Any] = {
                    "role": "assistant",
                    "content": msg.get("content") or "",
                    "tool_calls": [dict(tc) for tc in raw_tool_calls],
                }
                if msg.get("reasoning_content") is not None:
                    assistant_turn["reasoning_content"] = msg.get("reasoning_content")
                messages.append(assistant_turn)

                for tc in raw_tool_calls:
                    fn_info = tc.get("function") or {}
                    t_name = str(fn_info.get("name") or "")
                    raw_arg_str = fn_info.get("arguments") or "{}"
                    try:
                        parsed_args = (
                            json.loads(raw_arg_str)
                            if isinstance(raw_arg_str, str)
                            else dict(raw_arg_str)
                        )
                    except Exception:
                        parsed_args = {}
                    res_obj, mutated = _execute_fde_copilot_tool(
                        service,
                        t_name,
                        parsed_args if isinstance(parsed_args, Mapping) else {},
                        actor,
                        tool_trace,
                        applied_actions,
                    )
                    if mutated:
                        fde_mutated = True
                    if tool_trace:
                        yield _format_sse_event("tool", dict(tool_trace[-1]))
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": str(tc.get("id") or f"tc-{uuid.uuid4().hex[:8]}"),
                            "content": json.dumps(res_obj, ensure_ascii=False),
                        }
                    )
        except Exception as exc:
            llm_error_note = f"AI-FDE 装配助手调用异常：{exc}"

        reply_out = llm_error_note or final_reply or "已完成 FDE 装配请求。"
        if not streamed_text and reply_out:
            for ch in _iter_text_chunks(reply_out):
                yield _format_sse_event("delta", {"text": ch})

        yield _format_sse_event(
            "done",
            {
                "ok": True,
                "reply": reply_out,
                "assistant_mode": "llm_sandbox",
                "assistant_model": resolved_model,
                "tool_trace": tool_trace,
                "applied_actions": applied_actions,
                "fde_mutated": bool(fde_mutated),
            },
        )
    except Exception as exc:
        err_code = getattr(exc, "code", None) or "FDE_ASSISTANT_ERROR"
        yield _format_sse_event(
            "error",
            {"ok": False, "error_code": err_code, "message": str(exc)},
        )


def create_fde_copilot_router(service: Any) -> APIRouter:
    """Create strict admin-gated streaming AI-FDE assistant router."""
    router = APIRouter()

    @router.post("/api/fde/assistant/stream")
    def api_fde_assistant_stream(
        payload: FdeAssistantChatPayload,
        req: Request,
    ) -> StreamingResponse:
        with service._lock:
            actor = service.resolve_request_actor(
                req.headers,
                query_actor_id=req.query_params.get("actor_id"),
            )
            service._require_admin_ops(actor)
        return StreamingResponse(
            stream_fde_copilot_chat(service, payload, actor),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    return router
