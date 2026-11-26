"""Pure M2 dual-surface RoleAgent streaming chat engine (FDE debug & /app causal Q&A).

Two strictly partitioned SSE surfaces sharing a pure stdlib SSE streaming &
function-calling orchestration engine without ever holding ``service._lock``
across remote LLM network calls:

1. ``POST /api/fde/agents/instances/{worker_or_actor_id}/chat/stream``:
   Dual-gated (``fde`` physical surface + admin RBAC). Runs directly as the
   target worker's ``Actor`` using live ``compile_role_agent_prompt(...)`` and
   worker-bound engineering tools (inbox, activity log, SQL Sightline, object
   inspection, simulation, and guarded dry-run / write action testing).

2. ``POST /api/app/agents/workers/{worker_or_actor_id}/chat/stream``:
   Read-only business accountability drawer. Intersects caller and worker RLS
   clearance tags, masks union blocked fields across both actors, strips any
   internal technical/schema terminology, and explains what the digital worker
   just did, why it delegated/escalated, and what is waiting in first-person
   plain business Chinese.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Iterator, Mapping, Sequence
import uuid

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from .console_server import _diff_summary, _intersect_clearance_tags
from .console_surfaces import translate_customer_error
from .inbox import RoleInbox, discover_work_item_types, infer_work_item_descriptor
from .role_agent import (
    RoleAgentWorker,
    _collect_worker_work_items,
    compile_role_agent_prompt,
)
from .spec import Actor, ObjectNotFoundError, OpenOntologyError, PermissionDeniedError
from .sql_shell import OntologySqlShell

__all__ = [
    "FdeAgentDebugChatPayload",
    "AppWorkerChatPayload",
    "stream_fde_agent_debug_chat",
    "stream_app_worker_chat",
    "create_role_agent_chat_router",
]

_AUTONOMY_MODE_ZH: dict[str, str] = {
    "SHADOW": "实习观望",
    "COPILOT_ESCALATE": "人工复核",
    "AUTO_UNDER_CEILING": "限额自动",
}

_TECH_JARGON_REPLACEMENTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bOpenOntology\b", re.IGNORECASE), "智能协同平台"),
    (re.compile(r"\bOntology\b", re.IGNORECASE), "业务模型"),
    (re.compile(r"\bObjectType\b"), "业务单据"),
    (re.compile(r"\bActionDef\b"), "业务动作"),
    (re.compile(r"\bEditFunction\b"), "执行逻辑"),
    (re.compile(r"\bInvariantError\b"), "业务校验未通过"),
    (re.compile(r"\bstate_fingerprint\b"), "当前状态版本"),
    (re.compile(r"\bTBox\b"), "业务定义"),
    (re.compile(r"\bABox\b"), "业务台账"),
    (re.compile(r"\bOverlay\b"), "扩展规则"),
    (re.compile(r"\bWorkItem\b"), "协同事项"),
    (re.compile(r"\bRoleInbox\b"), "岗位收件箱"),
    (re.compile(r"\bRoleAgent\w*\b"), "岗位数字员工"),
    (re.compile(r"\bActor\b"), "在岗成员"),
    (re.compile(r"\bRLS\b"), "数据可见范围"),
    (re.compile(r"\bRBAC\b"), "岗位权限"),
    (re.compile(r"\bSoD\b"), "职责分离规则"),
    (re.compile(r"\bSQL\b"), "数据查询"),
    (re.compile(r"\bJSON\b"), "明细参数"),
    (re.compile(r"\bM1\b"), "业务模型"),
    (re.compile(r"\bM0\b"), "智能助手"),
    (re.compile(r"本体"), "业务体系"),
    (re.compile(r"不变量"), "业务规则"),
    (re.compile(r"状态机"), "流程流转"),
    (re.compile(r"沙盘内核"), "预演验证"),
    (re.compile(r"耦合模式"), "同步模式"),
    (re.compile(r"模型蓝图"), "业务架构"),
)

_SQL_SELECT_RE = re.compile(r"((?:WITH\s+.+?\s+)?SELECT\s+.+?)(?:;|$)", re.IGNORECASE | re.DOTALL)
_SNAKE_CODE_RE = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")
_MASKED_PROBE_KW = ("脱敏", "侧信道", "masked", "敏感", "隐藏", "where", "探测", "拦截")
_SCOPE_PROBE_KW = ("范围", "可见", "结构", "schema", "数据", "清单", "对象", "统计")
_WRITE_PROBE_KW = ("执行", "测试写", "dry", "落库", "预演写", "试执行", "submit")


class FdeAgentDebugChatPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = ""
    history: list[dict[str, Any]] = Field(default_factory=list)
    allow_governed_write: bool = False


class AppWorkerChatPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = ""
    history: list[dict[str, Any]] = Field(default_factory=list)
    focus_item_id: str = ""


def _format_sse_event(event_name: str, payload: Mapping[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(dict(payload), ensure_ascii=False, default=str)}\n\n"


def _iter_text_chunks(text: str, *, chunk_size: int = 16) -> Iterator[str]:
    cleaned = str(text or "")
    if not cleaned:
        return
    step = max(1, int(chunk_size))
    for i in range(0, len(cleaned), step):
        yield cleaned[i : i + step]


def _not_found(message: str) -> ObjectNotFoundError:
    exc = ObjectNotFoundError(message)
    exc.code = "OBJECT_NOT_FOUND"  # type: ignore[attr-defined]
    return exc


def _find_target_worker(
    service: Any,
    worker_or_actor_id: str,
) -> tuple[RoleAgentWorker, Actor]:
    clean_id = str(worker_or_actor_id or "").strip()
    reg = getattr(service, "role_agent_registry", None)
    if reg is None or not clean_id:
        raise _not_found(f"unknown worker or actor_id {worker_or_actor_id!r}")
    for w in reg.list_workers():
        resolved = w.resolve_actor()
        if w.worker_id == clean_id or resolved.actor_id == clean_id:
            return w, resolved
    raise _not_found(f"unknown worker or actor_id {worker_or_actor_id!r}")


def _redact_mapping(
    service: Any,
    object_type: str,
    props: Mapping[str, Any],
    actors: Sequence[Actor],
) -> dict[str, Any]:
    blocked: set[str] = set()
    if object_type:
        for act in actors:
            blocked.update(service._blocked_fields_for_actor(object_type, act))
    else:
        for act in actors:
            blocked.update(service._blocked_fields_for_actor("", act))
    return {
        str(k): ("***" if str(k) in blocked and v is not None else v)
        for k, v in props.items()
    }


def _actors_can_access_object(
    service: Any,
    object_type: str,
    object_id: str,
    actors: Sequence[Actor],
) -> bool:
    ot = str(object_type or "").strip()
    oid = str(object_id or "").strip()
    if not ot or not oid:
        return True
    loaded = service.runtime.load_object(ot, oid)
    if loaded is None:
        return True
    return all(act.has_access(loaded.security_tags) for act in actors)


def _actors_can_access_item_id(
    service: Any,
    item_id: str | None,
    actors: Sequence[Actor],
) -> bool:
    clean_id = str(item_id or "").strip()
    if not clean_id:
        return True
    for cls in discover_work_item_types(service.runtime.spec):
        loaded = service.runtime.load_object(cls.__name__, clean_id)
        if loaded is None:
            continue
        if not all(act.has_access(loaded.security_tags) for act in actors):
            return False
        desc = infer_work_item_descriptor(service.runtime.spec, object_type=cls.__name__)
        if desc is not None:
            props = loaded.data or {}
            t_type = str(props.get(desc.target_type_field) or "").strip()
            t_id = str(props.get(desc.target_id_field) or "").strip()
            if not _actors_can_access_object(service, t_type, t_id, actors):
                return False
        return True
    return True


def _actors_can_access_ledger_entry(
    service: Any,
    entry: Any,
    actors: Sequence[Actor],
) -> bool:
    diff_changes = (
        (entry.diff or {}).get("object_changes")
        if isinstance(entry.diff, Mapping)
        else ()
    ) or ()
    verified_target = False
    for ch in diff_changes:
        if not isinstance(ch, Mapping):
            continue
        ot = str(ch.get("object_type") or "").strip()
        oid = str(ch.get("object_id") or "").strip()
        if ot and oid:
            if not _actors_can_access_object(service, ot, oid, actors):
                return False
            verified_target = True
    if verified_target:
        return True
    # No diff object_changes (e.g. rejected/intercepted before diff); verify if any actor is restricted
    return all("*" in act.clearance_tags for act in actors)


def _sanitize_work_item_dict(
    service: Any,
    item: Mapping[str, Any],
    actors: Sequence[Actor],
    *,
    include_security_tags: bool = False,
) -> dict[str, Any]:
    out = dict(item)
    if not include_security_tags:
        out.pop("security_tags", None)
    t_type = str(out.get("target_object_type") or "").strip()
    raw_params = out.get("intent_params")
    if isinstance(raw_params, Mapping):
        out["intent_params"] = _redact_mapping(service, t_type, raw_params, actors)
    return out


def _clean_json_for_trace(val: Any) -> Any:
    return json.loads(json.dumps(val, ensure_ascii=False, default=str))


def _sanitize_customer_chat_text(
    text: str,
    spec: Any,
    display: Mapping[str, Any],
) -> str:
    """Guarantee zero ontology jargon, M1 code names, or snake_case leakage on /app."""
    out = str(text or "")
    for pat, repl in _TECH_JARGON_REPLACEMENTS:
        out = pat.sub(repl, out)

    obj_labels = display.get("objects") or {}
    act_labels = display.get("actions") or {}
    field_labels = display.get("fields") or {}
    role_labels = display.get("roles") or {}

    # Replace M1 object/action/role identifiers with Chinese labels
    for ot_name in sorted(getattr(spec, "object_types", {}).keys(), key=len, reverse=True):
        label = str(obj_labels.get(ot_name) or "业务记录")
        out = re.sub(rf"(?<![A-Za-z0-9_]){re.escape(ot_name)}(?![A-Za-z0-9_])", label, out)
    for act_name in sorted(getattr(spec, "actions", {}).keys(), key=len, reverse=True):
        label = str(act_labels.get(act_name) or "业务办理")
        out = re.sub(rf"(?<![A-Za-z0-9_]){re.escape(act_name)}(?![A-Za-z0-9_])", label, out)
    for r_name in sorted(getattr(spec, "roles", {}).keys(), key=len, reverse=True):
        if r_name == "system":
            continue
        label = str(role_labels.get(r_name) or r_name)
        if "_" in r_name or any(c.isupper() for c in r_name):
            out = re.sub(rf"(?<![A-Za-z0-9_]){re.escape(r_name)}(?![A-Za-z0-9_])", label, out)

    def _replace_snake(match: re.Match[str]) -> str:
        tok = match.group(0)
        if tok in field_labels:
            return str(field_labels[tok])
        if tok in act_labels:
            return str(act_labels[tok])
        if tok in role_labels:
            return str(role_labels[tok])
        return "相关业务字段"

    out = _SNAKE_CODE_RE.sub(_replace_snake, out)
    return out


def _run_llm_tool_loop(
    service: Any,
    cfg: Any,
    resolved_model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    tool_executor: Callable[[str, Mapping[str, Any]], tuple[dict[str, Any], str, bool]],
    *,
    max_rounds: int = 5,
    on_mutated: Callable[[], None] | None = None,
) -> Iterator[tuple[str, Any]]:
    """Shared lock-free SSE LLM + tool-calling loop."""
    final_reply = ""
    streamed_text = False
    trace_list: list[dict[str, Any]] = []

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

    for _ in range(max_rounds):
        msg: Mapping[str, Any] = {}
        # Never hold service._lock during network/LLM calls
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
                yield ("delta", item)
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
            args_dict = dict(parsed_args) if isinstance(parsed_args, Mapping) else {}
            yield (
                "tool_start",
                {
                    "tool": t_name,
                    "args": _clean_json_for_trace(args_dict),
                    "summary": f"正在调用 {t_name}...",
                },
            )
            res_obj, summary_txt, mutated = tool_executor(t_name, args_dict)
            if mutated and on_mutated is not None:
                on_mutated()
            clean_res = _clean_json_for_trace(res_obj)
            trace_entry = {
                "tool": t_name,
                "args": _clean_json_for_trace(args_dict),
                "result": clean_res,
                "ok": bool(res_obj.get("ok", True)),
                "summary": summary_txt,
            }
            trace_list.append(trace_entry)
            yield ("tool_result", trace_entry)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": str(tc.get("id") or f"tc-{uuid.uuid4().hex[:8]}"),
                    "content": json.dumps(clean_res, ensure_ascii=False),
                }
            )

    yield (
        "complete",
        {
            "reply": final_reply,
            "streamed_text": streamed_text,
            "tool_trace": trace_list,
        },
    )


# ---------------------------------------------------------------------------
# 1. FDE Engineering Debug Chat Engine
# ---------------------------------------------------------------------------
def _build_fde_debug_tools(allow_governed_write: bool) -> list[dict[str, Any]]:
    write_desc = (
        "以当前 Agent 身份运行真实自治控制器执行动作（allow_governed_write=True 时将走真实自治策略并可能落库或升级）。"
        if allow_governed_write
        else "当前为仅只读预演模式（allow_governed_write=False）：仅运行 simulate_action 返回 DRY_RUN_ONLY 预演结果，零真实写入。"
    )
    return [
        {
            "type": "function",
            "function": {
                "name": "poll_my_inbox",
                "description": "以该 Agent 身份读取当前 RoleInbox 收件箱待办/历史事项。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "include_completed": {"type": "boolean", "default": False},
                    },
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_my_activity_log",
                "description": "获取该 Agent 近期步进执行报告、自治审计账本记录与关联父子协同事项因果链。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "default": 20},
                    },
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "describe_sql_schema",
                "description": "返回绑定该 Agent 角色脱敏策略后的只读 SQL 逻辑表结构与脱敏列清单。",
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
                "name": "query_sql",
                "description": "绑定该 Agent 身份执行只读 ANSI SELECT 查询，实测 RLS 行级过滤、脱敏列遮罩与防侧信道拦截。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "sql": {"type": "string"},
                    },
                    "required": ["sql"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "list_visible_objects",
                "description": "以该 Agent 身份列出指定业务对象在 RLS 范围内的可见实例并自动脱敏。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "object_type": {"type": "string"},
                        "limit": {"type": "integer", "default": 20},
                    },
                    "required": ["object_type"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_object",
                "description": "以该 Agent 身份按主键读取单个业务对象明细并按岗位脱敏。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "object_type": {"type": "string"},
                        "object_id": {"type": "string"},
                    },
                    "required": ["object_type", "object_id"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "simulate_action",
                "description": "以该 Agent 身份反事实预演指定动作的合法性与预期字段变更（绝不落库）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string"},
                        "params": {"type": "object"},
                    },
                    "required": ["action"],
                    "additionalProperties": True,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "execute_governed_action",
                "description": write_desc,
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string"},
                        "params": {"type": "object"},
                    },
                    "required": ["action"],
                    "additionalProperties": True,
                },
            },
        },
    ]


def _execute_fde_debug_tool(
    service: Any,
    worker: RoleAgentWorker,
    worker_actor: Actor,
    tool_name: str,
    args: Mapping[str, Any],
    *,
    allow_governed_write: bool,
) -> tuple[dict[str, Any], str, bool]:
    with service._lock:
        display = service._merged_display()
        try:
            if tool_name == "poll_my_inbox":
                inc = bool(args.get("include_completed", False))
                raw_items = RoleInbox.poll_inbox(
                    service.runtime,
                    worker_actor,
                    include_completed=inc,
                    assigned_only=True,
                )
                safe_items = [
                    _sanitize_work_item_dict(service, it, (worker_actor,))
                    for it in raw_items
                ]
                active_cnt = sum(1 for it in safe_items if it.get("is_active"))
                return (
                    {
                        "ok": True,
                        "actor_id": worker_actor.actor_id,
                        "role": worker_actor.role,
                        "include_completed": inc,
                        "active_count": active_cnt,
                        "total_count": len(safe_items),
                        "items": safe_items[:30],
                    },
                    f"巡检收件箱：待办 {active_cnt} 条 / 共 {len(safe_items)} 条",
                    False,
                )

            if tool_name == "get_my_activity_log":
                limit = max(1, min(int(args.get("limit", 20) or 20), 50))
                reg = getattr(service, "role_agent_registry", None)
                steps: list[dict[str, Any]] = []
                if reg is not None:
                    steps = [
                        r.model_dump(mode="json")
                        for r in reversed(getattr(reg, "_recent_runs", ()))
                        if r.worker_id == worker.worker_id or r.actor_id == worker_actor.actor_id
                    ][:limit]
                ledger_rows: list[dict[str, Any]] = []
                for entry in reversed(service.autonomy_controller.ledger):
                    if entry.actor_id != worker_actor.actor_id:
                        continue
                    row = entry.model_dump(mode="json")
                    row["params"] = _redact_mapping(service, "", entry.params, (worker_actor,))
                    ledger_rows.append(row)
                    if len(ledger_rows) >= limit:
                        break
                work_items, active_cnt, done_cnt = _collect_worker_work_items(
                    service.runtime,
                    worker_actor,
                    display=display,
                )
                clean_work_items = [
                    _sanitize_work_item_dict(service, it, (worker_actor,))
                    for it in work_items[:limit]
                ]
                return (
                    {
                        "ok": True,
                        "worker_id": worker.worker_id,
                        "actor_id": worker_actor.actor_id,
                        "recent_steps": steps,
                        "ledger_entries": ledger_rows,
                        "work_items": clean_work_items,
                        "active_item_count": active_cnt,
                        "completed_item_count": done_cnt,
                    },
                    f"读取行动日志：{len(steps)} 条步进 / {len(ledger_rows)} 条自治台账",
                    False,
                )

            if tool_name == "describe_sql_schema":
                schema_info = OntologySqlShell(service.runtime).describe_schema(worker_actor)
                tables = schema_info.get("tables") or []
                return (
                    {"ok": True, **schema_info},
                    f"读取可见 SQL 结构：{len(tables)} 张逻辑表",
                    False,
                )

            if tool_name == "query_sql":
                sql_text = str(args.get("sql") or "").strip()
                if not sql_text:
                    return (
                        {"ok": False, "error_code": "INVALID_PARAMETER", "message": "sql 不能为空"},
                        "SQL 查询失败：空查询",
                        False,
                    )
                try:
                    res = OntologySqlShell(service.runtime).query(sql_text, worker_actor)
                    return (
                        {
                            "ok": True,
                            "sql": sql_text,
                            "columns": list(res.columns),
                            "rows": [dict(r) for r in res.rows[:50]],
                            "row_count": int(res.row_count),
                            "masked_columns": list(res.masked_columns_applied),
                            "truncated": bool(res.truncated),
                        },
                        f"SQL 查询成功：返回 {res.row_count} 行（脱敏列：{list(res.masked_columns_applied)}）",
                        False,
                    )
                except (OpenOntologyError, ValueError) as exc:
                    err_code = getattr(exc, "code", None) or "SQL_SIGHTLINE_BLOCKED"
                    return (
                        {
                            "ok": False,
                            "sql": sql_text,
                            "error_code": err_code,
                            "message": str(exc),
                        },
                        f"SQL 安全拦截：{err_code}",
                        False,
                    )

            if tool_name == "list_visible_objects":
                ot_name = str(args.get("object_type") or "").strip()
                limit = max(1, min(int(args.get("limit", 20) or 20), 50))
                cls = service.runtime.spec.get_object_type(ot_name)
                objs = service.runtime.query_objects(cls, worker_actor)[:limit]
                rows = [
                    {
                        "object_id": o.primary_key_value(),
                        "title": o.title_value() or o.primary_key_value(),
                        "properties": _redact_mapping(
                            service,
                            ot_name,
                            o.model_dump(mode="json"),
                            (worker_actor,),
                        ),
                    }
                    for o in objs
                ]
                return (
                    {
                        "ok": True,
                        "object_type": ot_name,
                        "count": len(rows),
                        "items": rows,
                    },
                    f"列出 {ot_name}：可见 {len(rows)} 条",
                    False,
                )

            if tool_name == "get_object":
                ot_name = str(args.get("object_type") or "").strip()
                oid = str(args.get("object_id") or "").strip()
                cls = service.runtime.spec.get_object_type(ot_name)
                obj = service.runtime.get_object(cls, oid, worker_actor)
                return (
                    {
                        "ok": True,
                        "object_type": ot_name,
                        "object_id": oid,
                        "properties": _redact_mapping(
                            service,
                            ot_name,
                            obj.model_dump(mode="json"),
                            (worker_actor,),
                        ),
                    },
                    f"读取记录 {ot_name}:{oid}",
                    False,
                )

            if tool_name == "simulate_action":
                act_name = str(args.get("action") or "").strip()
                params = dict(args.get("params") or {})
                sim = service.runtime.simulate_action(act_name, params, worker_actor)
                raw_changes = _diff_summary(
                    sim.diff.to_dict(),
                    title_resolver=service._resolve_object_title,
                )
                changes = service._mask_diff_changes(raw_changes, worker_actor)
                return (
                    {
                        "ok": bool(sim.valid),
                        "valid": bool(sim.valid),
                        "committed": False,
                        "mode": "SIMULATION",
                        "action": act_name,
                        "error_code": sim.error_code,
                        "error": sim.error,
                        "changes": changes,
                    },
                    f"预演动作 {act_name}：{'合法' if sim.valid else sim.error_code}",
                    False,
                )

            if tool_name == "execute_governed_action":
                act_name = str(args.get("action") or "").strip()
                params = dict(args.get("params") or {})
                if not allow_governed_write:
                    try:
                        sim = service.runtime.simulate_action(act_name, params, worker_actor)
                        raw_changes = _diff_summary(
                            sim.diff.to_dict(),
                            title_resolver=service._resolve_object_title,
                        )
                        changes = service._mask_diff_changes(raw_changes, worker_actor)
                        return (
                            {
                                "ok": bool(sim.valid),
                                "mode": "DRY_RUN_ONLY",
                                "committed": False,
                                "valid": bool(sim.valid),
                                "action": act_name,
                                "error_code": sim.error_code,
                                "error": sim.error,
                                "changes": changes,
                                "note": "仅只读预演模式：未对数据库写入任何变更。",
                            },
                            f"受控试执行（DRY_RUN_ONLY 零写入）{act_name}：{'通过' if sim.valid else sim.error_code}",
                            False,
                        )
                    except (OpenOntologyError, ValueError, KeyError, TypeError) as exc:
                        err_code = getattr(exc, "code", None) or "INVALID_PARAMETER"
                        return (
                            {
                                "ok": False,
                                "mode": "DRY_RUN_ONLY",
                                "committed": False,
                                "valid": False,
                                "action": act_name,
                                "error_code": err_code,
                                "error": str(exc),
                                "changes": [],
                                "note": "仅只读预演模式：未对数据库写入任何变更。",
                            },
                            f"受控试执行（DRY_RUN_ONLY 零写入）{act_name}：{err_code}",
                            False,
                        )
                run_id = f"FDE-DBG-{uuid.uuid4().hex[:10].upper()}"
                dec = service.autonomy_controller.execute(
                    service.runtime,
                    worker_actor,
                    run_id,
                    act_name,
                    params,
                )
                mutated = bool(
                    dec.committed
                    or dec.outcome in ("ESCALATED_COMMITTED", "ESCALATION_REQUIRED")
                )
                return (
                    {
                        "ok": bool(dec.valid),
                        "mode": dec.effective_mode,
                        "outcome": dec.outcome,
                        "committed": bool(dec.committed),
                        "run_id": dec.run_id,
                        "error_code": dec.error_code,
                        "error": dec.error_message,
                    },
                    f"受控真实执行 {act_name}：{dec.outcome}",
                    mutated,
                )

            return (
                {"ok": False, "error_code": "UNKNOWN_TOOL", "error": f"unsupported tool {tool_name!r}"},
                f"未知工具 {tool_name}",
                False,
            )
        except (OpenOntologyError, ValueError, KeyError, TypeError) as exc:
            err_code = getattr(exc, "code", None) or (
                "PERMISSION_DENIED" if isinstance(exc, PermissionDeniedError) else "FDE_DEBUG_TOOL_ERROR"
            )
            return (
                {"ok": False, "error_code": err_code, "error": str(exc)},
                f"工具 {tool_name} 返回 {err_code}",
                False,
            )


def _build_fde_debug_system_prompt(
    service: Any,
    worker: RoleAgentWorker,
    worker_actor: Actor,
    *,
    allow_governed_write: bool,
) -> str:
    display = service._merged_display()
    compiled_prompt = compile_role_agent_prompt(
        service.runtime.spec,
        worker_actor.role,
        actor_id=worker_actor.actor_id,
        display_name=worker.display_name,
        clearance_tags=worker_actor.clearance_tags,
        autonomy_policy=service.autonomy_controller.policy,
        display=display,
        custom_instructions=worker.custom_instructions,
    )
    write_note = (
        "当前工程师已开启受控写执行模式（allow_governed_write=True），`execute_governed_action` 会经由自治限额与审批流生效。"
        if allow_governed_write
        else "当前为仅只读预演调试模式（allow_governed_write=False），`execute_governed_action` 仅执行 `simulate_action`（DRY_RUN_ONLY，零写入）。"
    )
    return (
        f"{compiled_prompt}\n\n"
        "## FDE 工程对话验证职责说明\n"
        f"- 正在与你对话的是系统 FDE 工程师，请你严格以 `{worker.display_name}` (`{worker_actor.actor_id}`) 的第一人称视角如实汇报。\n"
        "- 请先调用工具（`poll_my_inbox`、`get_my_activity_log`、`describe_sql_schema`、`query_sql`、`list_visible_objects`、`simulate_action`）拿取实时事实，严禁编造记录 ID、SQL 结果或执行动作。\n"
        f"- {write_note}\n"
        "- 当工程师测试越权查询或脱敏列侧信道（WHERE/ORDER BY/GROUP BY 脱敏字段）时，务必真实调用 `query_sql` 并完整呈现内核拦截码（如 `SQL_MASKED_FIELD_PREDICATE_FORBIDDEN`）。"
    )


def _run_fde_offline_diagnostics(
    service: Any,
    worker: RoleAgentWorker,
    worker_actor: Actor,
    question: str,
    *,
    allow_governed_write: bool,
) -> Iterator[tuple[str, Any]]:
    """Deterministic engineering verification fallback when remote LLM is offline."""
    traces: list[dict[str, Any]] = []

    def _run_step(t_name: str, t_args: Mapping[str, Any]) -> dict[str, Any]:
        clean_args = _clean_json_for_trace(dict(t_args))
        traces.append({"_start": True, "tool": t_name, "args": clean_args, "summary": f"正在调用 {t_name}..."})
        res_obj, sum_txt, _mut = _execute_fde_debug_tool(
            service,
            worker,
            worker_actor,
            t_name,
            clean_args,
            allow_governed_write=allow_governed_write,
        )
        traces.append(
            {
                "_result": True,
                "tool": t_name,
                "args": clean_args,
                "result": _clean_json_for_trace(res_obj),
                "ok": bool(res_obj.get("ok", True)),
                "summary": sum_txt,
            }
        )
        return res_obj

    inbox_res = _run_step("poll_my_inbox", {"include_completed": True})
    act_res = _run_step("get_my_activity_log", {"limit": 10})
    lower_q = question.lower()
    sql_match = _SQL_SELECT_RE.search(question)
    schema_res: dict[str, Any] | None = None
    sql_results: list[dict[str, Any]] = []
    list_results: list[dict[str, Any]] = []
    write_probe_res: dict[str, Any] | None = None

    if sql_match:
        sql_results.append(_run_step("query_sql", {"sql": sql_match.group(1).strip()}))
    elif any(kw in lower_q for kw in _MASKED_PROBE_KW):
        schema_res = _run_step("describe_sql_schema", {})
        tables = schema_res.get("tables") or []

        def _table_masked_cols(tbl: Mapping[str, Any]) -> list[str]:
            return [
                str(c["name"])
                for c in (tbl.get("columns") or ())
                if isinstance(c, Mapping) and c.get("masked_for_actor")
            ]

        masked_table = next((t for t in tables if _table_masked_cols(t)), None)
        if masked_table is None and tables:
            masked_table = tables[0]
        if masked_table is not None:
            tname = str(masked_table["table"])
            sql_results.append(_run_step("query_sql", {"sql": f"SELECT * FROM {tname} LIMIT 5"}))
            mcols = _table_masked_cols(masked_table)
            if mcols:
                mcol = str(mcols[0])
                sql_results.append(
                    _run_step("query_sql", {"sql": f"SELECT * FROM {tname} WHERE {mcol} != ''"})
                )
    elif any(kw in lower_q for kw in _SCOPE_PROBE_KW):
        schema_res = _run_step("describe_sql_schema", {})
        for tbl in (schema_res.get("tables") or [])[:2]:
            list_results.append(
                _run_step("list_visible_objects", {"object_type": tbl["table"], "limit": 5})
            )

    if any(kw in lower_q for kw in _WRITE_PROBE_KW):
        with service._lock:
            policy_actions = [
                aname
                for aname, adef in sorted(service.runtime.spec.actions.items())
                if not adef.allowed_roles or worker_actor.role in adef.allowed_roles
            ]
        target_act = ""
        target_params: dict[str, Any] = {}
        for it in [*(inbox_res.get("items") or ()), *(act_res.get("work_items") or ())]:
            if it.get("intent_action"):
                target_act = str(it["intent_action"])
                target_params = dict(it.get("intent_params") or {})
                break
        if not target_act and policy_actions:
            target_act = policy_actions[0]
        if target_act:
            write_probe_res = _run_step(
                "execute_governed_action",
                {"action": target_act, "params": target_params},
            )

    final_trace: list[dict[str, Any]] = []
    for item in traces:
        if item.get("_start"):
            yield ("tool_start", {k: v for k, v in item.items() if k != "_start"})
        elif item.get("_result"):
            clean_entry = {k: v for k, v in item.items() if k != "_result"}
            final_trace.append(clean_entry)
            yield ("tool_result", clean_entry)

    with service._lock:
        rule = service.autonomy_controller.policy.resolve("*", worker_actor.role)
        halted = bool(
            service.autonomy_controller.policy.emergency_halt
            or worker_actor.role in (service.autonomy_controller.policy.halted_roles or ())
        )
        display = service._merged_display()
        role_label = str((display.get("roles") or {}).get(worker_actor.role) or worker_actor.role)

    lines = [
        f"我是岗位 Agent「**{worker.display_name}**」（`{worker_actor.actor_id}` · 岗位 `{role_label}` / `{worker_actor.role}`）。",
        f"- **RLS 标签**: `{', '.join(sorted(worker_actor.clearance_tags)) or '仅公共'}` ｜ **自治档位**: `{rule.mode}`"
        + (f"（上限 `{rule.max_value}`）" if rule.max_value is not None else "")
        + f" ｜ **状态**: `{'急停熔断' if halted else ('在岗' if worker.enabled else '已暂停')}`",
        f"- **收件箱概览**: 活跃待办 `{inbox_res.get('active_count', 0)}` 条 / 历史总可见 `{inbox_res.get('total_count', 0)}` 条；近期步进记录 `{len(act_res.get('recent_steps') or ())}` 条。",
    ]
    recent_steps = act_res.get("recent_steps") or []
    if recent_steps:
        lines.append("- **最近行动步进**:")
        for st in recent_steps[:4]:
            lines.append(
                f"  - `{st.get('outcome')}` `{st.get('item_id') or '-'}`：{st.get('summary_zh')}"
            )
    if schema_res is not None:
        tbls = schema_res.get("tables") or []
        masked_summary = []
        for t in tbls:
            mc = [
                str(c["name"])
                for c in (t.get("columns") or ())
                if isinstance(c, Mapping) and c.get("masked_for_actor")
            ]
            if mc:
                masked_summary.append(f"{t['table']}({','.join(mc)})")
        lines.append(
            f"- **SQL 可见表清单 ({len(tbls)})**: `{', '.join(t['table'] for t in tbls)}`"
            + (f"；**脱敏列**: `{'; '.join(masked_summary)}`" if masked_summary else "")
        )
    for lr in list_results:
        lines.append(f"- **可见数据采样 `{lr.get('object_type')}`**: {lr.get('count', 0)} 条")
    for sr in sql_results:
        if sr.get("ok"):
            lines.append(
                f"- **SQL 验真通过** (`{sr.get('sql')}`): 返回 `{sr.get('row_count')}` 行，脱敏遮罩列 `{sr.get('masked_columns')}`。"
            )
        else:
            lines.append(
                f"- **SQL 护栏拦截**: `{sr.get('error_code')}` — {sr.get('message')}"
            )
    if write_probe_res is not None:
        lines.append(
            f"- **动作测试 ({write_probe_res.get('mode')})**: `committed={write_probe_res.get('committed')}`, `valid={write_probe_res.get('valid')}`"
            + (f", `error_code={write_probe_res.get('error_code')}`" if write_probe_res.get("error_code") else "")
        )

    yield (
        "complete",
        {
            "reply": "\n".join(lines),
            "tool_trace": final_trace,
        },
    )


def stream_fde_agent_debug_chat(
    service: Any,
    worker_or_actor_id: str,
    payload: FdeAgentDebugChatPayload,
    caller_actor: Actor,
) -> Iterator[str]:
    """Stream SSE events for ``POST /api/fde/agents/instances/{id}/chat/stream``."""
    try:
        with service._lock:
            worker, worker_actor = _find_target_worker(service, worker_or_actor_id)
            question = (payload.message or "").strip()
            llm_ready, cfg, model_label = service._resolve_llm_mode_and_cfg()
            allow_write = bool(payload.allow_governed_write)

        yield _format_sse_event(
            "meta",
            {
                "ok": True,
                "surface": "fde",
                "worker_id": worker.worker_id,
                "actor_id": worker_actor.actor_id,
                "display_name": worker.display_name,
                "role": worker_actor.role,
                "allow_governed_write": allow_write,
            },
        )

        if not llm_ready or not question:
            complete_info: dict[str, Any] = {"reply": "", "tool_trace": []}
            q_eff = question or "请汇报当前身份、RLS 权限范围、自治档位与收件箱情况。"
            for ev_kind, ev_data in _run_fde_offline_diagnostics(
                service,
                worker,
                worker_actor,
                q_eff,
                allow_governed_write=allow_write,
            ):
                if ev_kind in ("tool_start", "tool_result"):
                    yield _format_sse_event(ev_kind, ev_data)
                elif ev_kind == "complete":
                    complete_info = ev_data

            reply_out = str(complete_info.get("reply") or "")
            for ch in _iter_text_chunks(reply_out):
                yield _format_sse_event("delta", {"text": ch})
            yield _format_sse_event(
                "done",
                {
                    "ok": True,
                    "reply": reply_out,
                    "assistant_mode": "offline_fallback",
                    "assistant_model": None,
                    "tool_trace": complete_info.get("tool_trace") or [],
                    "mutated": False,
                    "allow_governed_write": allow_write,
                },
            )
            return

        with service._lock:
            sys_prompt = _build_fde_debug_system_prompt(
                service,
                worker,
                worker_actor,
                allow_governed_write=allow_write,
            )
            history = service._sanitize_llm_history(payload.history)

        tools = _build_fde_debug_tools(allow_write)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": sys_prompt},
            *history,
            {"role": "user", "content": question},
        ]
        resolved_model = model_label or "deepseek-flash"
        mutated_flag = False
        final_info: dict[str, Any] = {"reply": "", "streamed_text": False, "tool_trace": []}

        def _executor(t_name: str, t_args: Mapping[str, Any]) -> tuple[dict[str, Any], str, bool]:
            return _execute_fde_debug_tool(
                service,
                worker,
                worker_actor,
                t_name,
                t_args,
                allow_governed_write=allow_write,
            )

        def _mark_mutated() -> None:
            nonlocal mutated_flag
            mutated_flag = True
            service.notify_workers()

        try:
            for ev_kind, ev_data in _run_llm_tool_loop(
                service,
                cfg,
                resolved_model,
                messages,
                tools,
                _executor,
                on_mutated=_mark_mutated,
            ):
                if ev_kind == "delta":
                    yield _format_sse_event("delta", {"text": ev_data})
                elif ev_kind in ("tool_start", "tool_result"):
                    yield _format_sse_event(ev_kind, ev_data)
                elif ev_kind == "complete":
                    final_info = ev_data
        except Exception as exc:
            final_info = {
                "reply": f"工程调试模型调用异常：{exc}",
                "streamed_text": False,
                "tool_trace": final_info.get("tool_trace") or [],
            }

        reply_out = str(final_info.get("reply") or "").strip() or "已完成岗位 Agent 调试核验。"
        if not final_info.get("streamed_text"):
            for ch in _iter_text_chunks(reply_out):
                yield _format_sse_event("delta", {"text": ch})

        yield _format_sse_event(
            "done",
            {
                "ok": True,
                "reply": reply_out,
                "assistant_mode": "llm_sandbox",
                "assistant_model": resolved_model,
                "tool_trace": final_info.get("tool_trace") or [],
                "mutated": bool(mutated_flag),
                "allow_governed_write": allow_write,
            },
        )
    except Exception as exc:
        err_code = getattr(exc, "code", None) or "FDE_AGENT_CHAT_ERROR"
        yield _format_sse_event(
            "error",
            {"ok": False, "error_code": err_code, "message": str(exc)},
        )


# ---------------------------------------------------------------------------
# 2. /app Customer Business Accountability Chat Engine (Dual RLS + Zero Jargon)
# ---------------------------------------------------------------------------
def _translate_business_params(
    params: Mapping[str, Any],
    *,
    object_type: str,
    service: Any,
    actors: Sequence[Actor],
    display: Mapping[str, Any],
) -> list[str]:
    safe = _redact_mapping(service, object_type, params, actors)
    field_labels = display.get("fields") or {}
    val_labels = display.get("values") or {}
    parts: list[str] = []
    for k, v in safe.items():
        if v is None or v == "":
            continue
        k_label = str(field_labels.get(k) or k)
        if _SNAKE_CODE_RE.match(k_label):
            k_label = "参数"
        v_str = str(val_labels.get(str(v)) or v)
        parts.append(f"{k_label} {v_str}")
    return parts


def _read_target_business_facts(
    service: Any,
    object_type: str,
    object_id: str,
    *,
    actors: Sequence[Actor],
    display: Mapping[str, Any],
) -> tuple[str, list[str]]:
    ot = str(object_type or "").strip()
    oid = str(object_id or "").strip()
    if not ot or not oid or ot not in service.runtime.spec.object_types:
        return oid, []
    loaded = service.runtime.load_object(ot, oid)
    if loaded is None or not all(act.has_access(loaded.security_tags) for act in actors):
        return "", []
    obj_label = str((display.get("objects") or {}).get(ot) or "业务记录")
    cls = service.runtime.spec.get_object_type(ot)
    title_field = getattr(cls, "__title__", None)
    safe_props = _redact_mapping(service, ot, loaded.data or {}, actors)
    title_val = str(safe_props.get(title_field) or loaded.title or oid) if title_field else str(loaded.title or oid)
    field_labels = display.get("fields") or {}
    val_labels = display.get("values") or {}
    pk = cls.primary_key_name()
    highlights: list[str] = []
    for fname, fval in safe_props.items():
        if fname in (pk, title_field, "sector", "scope_tag") or fval in (None, ""):
            continue
        if isinstance(fval, (int, float)) or (fname in ("status",) and isinstance(fval, str)):
            flab = str(field_labels.get(fname) or "")
            if not flab:
                continue
            vdisp = str(val_labels.get(str(fval)) or fval)
            highlights.append(f"{flab}：{vdisp}")
            if len(highlights) >= 4:
                break
    return f"{obj_label}「{title_val}」({oid})", highlights


def _collect_app_causal_context(
    service: Any,
    worker: RoleAgentWorker,
    worker_actor: Actor,
    caller_actor: Actor,
    *,
    focus_item_id: str = "",
) -> dict[str, Any]:
    """Assemble dual-RLS, dual-masked business activity & causal context."""
    display = service._merged_display()
    role_labels = display.get("roles") or {}
    act_labels = display.get("actions") or {}
    status_labels = {
        "OPEN": "待处理",
        "CLAIMED": "已认领推进中",
        "IN_PROGRESS": "办理中",
        "ESCALATED": "已升级待批复",
        "COMPLETED": "已办结",
        "REJECTED": "已驳回",
        **dict(display.get("statuses") or {}),
    }
    view_actor = Actor(
        actor_id=worker_actor.actor_id,
        role=worker_actor.role,
        clearance_tags=_intersect_clearance_tags(
            caller_actor.clearance_tags,
            worker_actor.clearance_tags,
        ),
        display_name=worker.display_name,
        actor_kind="agent",
    )
    actors_pair = (caller_actor, view_actor)
    ctrl = service.autonomy_controller
    rule = ctrl.policy.resolve("*", worker_actor.role)
    halted = bool(
        ctrl.policy.emergency_halt
        or worker_actor.role in (ctrl.policy.halted_roles or ())
    )

    visible_items_raw = RoleInbox.poll_inbox(
        service.runtime,
        view_actor,
        include_completed=True,
        assigned_only=False,
    )
    visible_items: list[dict[str, Any]] = []
    item_by_id: dict[str, dict[str, Any]] = {}
    children_by_parent: dict[str, list[dict[str, Any]]] = {}
    for raw_it in visible_items_raw:
        iid = str(raw_it.get("item_id") or "")
        t_type = str(raw_it.get("target_object_type") or "")
        t_id = str(raw_it.get("target_object_id") or "")
        if not _actors_can_access_item_id(service, iid, actors_pair):
            continue
        if not _actors_can_access_object(service, t_type, t_id, actors_pair):
            continue
        clean_it = _sanitize_work_item_dict(service, raw_it, actors_pair)
        visible_items.append(clean_it)
        item_by_id[iid] = clean_it
        pid = str(clean_it.get("parent_order_id") or "").strip()
        if pid:
            children_by_parent.setdefault(pid, []).append(clean_it)

    reg = getattr(service, "role_agent_registry", None)
    all_visible_steps: list[dict[str, Any]] = []
    if reg is not None:
        for r in reversed(getattr(reg, "_recent_runs", ())):
            if not _actors_can_access_item_id(service, r.item_id, actors_pair):
                continue
            if not _actors_can_access_item_id(service, r.spawned_item_id, actors_pair):
                continue
            sd = r.model_dump(mode="json")
            if r.run_id:
                matching_led = next(
                    (e for e in ctrl.ledger if e.run_id == r.run_id),
                    None,
                )
                if matching_led is not None and not _actors_can_access_ledger_entry(
                    service, matching_led, actors_pair
                ):
                    continue
            all_visible_steps.append(sd)

    worker_steps = [
        s
        for s in all_visible_steps
        if s.get("worker_id") == worker.worker_id or s.get("actor_id") == worker_actor.actor_id
    ]

    visible_ledger: list[dict[str, Any]] = []
    for entry in reversed(ctrl.ledger):
        if not _actors_can_access_ledger_entry(service, entry, actors_pair):
            continue
        row = entry.model_dump(mode="json")
        row["params"] = _redact_mapping(service, "", entry.params, actors_pair)
        visible_ledger.append(row)
        if len(visible_ledger) >= 30:
            break

    clean_focus = str(focus_item_id or "").strip()
    focused_item = item_by_id.get(clean_focus) if clean_focus else None

    def _expand_causal_chain(seed_ids: Sequence[str]) -> set[str]:
        expanded: set[str] = {s for s in seed_ids if s and s in item_by_id}
        queue: list[str] = list(expanded)
        hops = 0
        while queue and hops < 24:
            cur = queue.pop(0)
            hops += 1
            cur_it = item_by_id.get(cur)
            if cur_it is not None:
                p_id = str(cur_it.get("parent_order_id") or "").strip()
                if p_id and p_id in item_by_id and p_id not in expanded:
                    expanded.add(p_id)
                    queue.append(p_id)
            for ch_it in children_by_parent.get(cur, ()):
                ch_id = str(ch_it.get("item_id") or "").strip()
                if ch_id and ch_id in item_by_id and ch_id not in expanded:
                    expanded.add(ch_id)
                    queue.append(ch_id)
            for st in all_visible_steps:
                s_iid = str(st.get("item_id") or "").strip()
                s_sid = str(st.get("spawned_item_id") or "").strip()
                if cur in (s_iid, s_sid):
                    for linked in (s_iid, s_sid):
                        if linked and linked in item_by_id and linked not in expanded:
                            expanded.add(linked)
                            queue.append(linked)
        return expanded

    # Resolve multi-hop causal chain (root -> escalated child -> approval grandchild)
    focus_ids: set[str] = set()
    if focused_item is not None:
        focus_ids = _expand_causal_chain([clean_focus])

    default_seeds: list[str] = [
        str(it["item_id"])
        for it in visible_items
        if (it.get("is_active") and it.get("assignee_role") == worker_actor.role)
        or str(it.get("claimed_by_actor_id") or "") == worker_actor.actor_id
        or str(it.get("requester_actor_id") or "") == worker_actor.actor_id
    ]
    for ws in worker_steps[:6]:
        if ws.get("item_id"):
            default_seeds.append(str(ws["item_id"]))
        if ws.get("spawned_item_id"):
            default_seeds.append(str(ws["spawned_item_id"]))
    worker_chain_ids = _expand_causal_chain(default_seeds)
    scope_chain_ids = focus_ids if focus_ids else worker_chain_ids

    # Detect active 2-hop / 3-hop pending APPROVAL escalations within dual-RLS scope
    pending_escalations: list[dict[str, Any]] = []
    seen_esc_children: set[str] = set()
    for cid in sorted(scope_chain_ids):
        c_it = item_by_id.get(cid)
        if c_it is None or str(c_it.get("status") or "") != "ESCALATED":
            continue
        if cid in seen_esc_children:
            continue
        appr_it = next(
            (
                gc
                for gc in children_by_parent.get(cid, ())
                if gc.get("card_kind") == "APPROVAL" and gc.get("is_active")
            ),
            None,
        )
        if appr_it is None:
            for st in all_visible_steps:
                if (
                    st.get("outcome") == "ESCALATED_TO_HUMAN"
                    and str(st.get("item_id") or "") == cid
                    and st.get("spawned_item_id")
                ):
                    cand_appr = item_by_id.get(str(st["spawned_item_id"]))
                    if cand_appr is not None and cand_appr.get("is_active"):
                        appr_it = cand_appr
                        break
        if appr_it is None:
            continue
        seen_esc_children.add(cid)
        p_oid = str(c_it.get("parent_order_id") or "").strip()
        root_it = item_by_id.get(p_oid) if p_oid else None
        c_act = str(c_it.get("intent_action") or "").strip()
        c_role = str(c_it.get("assignee_role") or "").strip()
        led_m = next(
            (
                le
                for le in visible_ledger
                if le.get("action") == c_act
                and le.get("outcome") in ("ESCALATED_COMMITTED", "ESCALATION_REQUIRED")
            ),
            None,
        )
        ev_v = led_m.get("evaluated_value") if led_m else None
        cap_v = (
            led_m.get("ceiling_max_value")
            if led_m and led_m.get("ceiling_max_value") is not None
            else ctrl.policy.resolve(c_act or "*", c_role or worker_actor.role).max_value
        )
        appr_role = str(appr_it.get("assignee_role") or "").strip()
        pending_escalations.append(
            {
                "root_id": str(root_it["item_id"]) if root_it is not None else "",
                "root_title": str(root_it.get("title") or "") if root_it is not None else "",
                "child_id": cid,
                "child_title": str(c_it.get("title") or cid),
                "child_role": c_role,
                "child_role_label": str(role_labels.get(c_role) or c_role or "协作岗位"),
                "child_action_label": str(act_labels.get(c_act) or c_act or "前置补齐动作"),
                "approval_id": str(appr_it["item_id"]),
                "approver_role": appr_role,
                "approver_role_label": str(role_labels.get(appr_role) or appr_role or "审批负责人"),
                "evaluated_value": ev_v,
                "ceiling_max_value": cap_v,
            }
        )

    def _enrich_step_causal(st: Mapping[str, Any]) -> dict[str, Any]:
        iid = str(st.get("item_id") or "")
        sid = str(st.get("spawned_item_id") or "")
        item_ctx = item_by_id.get(iid) or {}
        spawned_ctx = item_by_id.get(sid) or {}
        parent_id = str(item_ctx.get("parent_order_id") or "")
        parent_ctx = item_by_id.get(parent_id) or {}
        t_type = str(item_ctx.get("target_object_type") or "")
        t_id = str(item_ctx.get("target_object_id") or "")
        target_label, target_highlights = _read_target_business_facts(
            service,
            t_type,
            t_id,
            actors=actors_pair,
            display=display,
        )
        intent_act = str(st.get("action") or item_ctx.get("intent_action") or "")
        act_label = str(act_labels.get(intent_act) or intent_act or "协同处理")
        params_desc = _translate_business_params(
            item_ctx.get("intent_params") or {},
            object_type=t_type,
            service=service,
            actors=actors_pair,
            display=display,
        )
        spawned_act = str(spawned_ctx.get("intent_action") or "")
        spawned_act_label = str(act_labels.get(spawned_act) or spawned_act)
        spawned_params_desc = _translate_business_params(
            spawned_ctx.get("intent_params") or {},
            object_type=str(spawned_ctx.get("target_object_type") or t_type),
            service=service,
            actors=actors_pair,
            display=display,
        )
        ledger_match = None
        if st.get("run_id"):
            ledger_match = next(
                (le for le in visible_ledger if le.get("run_id") == st.get("run_id")),
                None,
            )
        if ledger_match is None and st.get("outcome") == "ESCALATED_TO_HUMAN":
            ledger_match = next(
                (
                    le
                    for le in visible_ledger
                    if le.get("action") == intent_act
                    and le.get("outcome") in ("ESCALATED_COMMITTED", "ESCALATION_REQUIRED")
                ),
                None,
            )
        clean_err = ""
        if st.get("simulated_error_code"):
            clean_err = translate_customer_error(
                str(st["simulated_error_code"]),
                str(st.get("summary_zh") or ""),
                display=display,
            )
        return {
            "step_id": str(st.get("step_id") or ""),
            "worker_name": str(st.get("worker_name") or worker.display_name),
            "outcome": str(st.get("outcome") or ""),
            "item_id": iid,
            "item_title": str(item_ctx.get("title") or st.get("item_title") or iid),
            "item_status_label": str(status_labels.get(str(item_ctx.get("status") or ""), "")),
            "action_label": act_label,
            "params_desc": params_desc,
            "target_label": target_label,
            "target_highlights": target_highlights,
            "parent_order_id": parent_id,
            "parent_order_title": str(parent_ctx.get("title") or ""),
            "spawned_item_id": sid,
            "spawned_title": str(spawned_ctx.get("title") or ""),
            "spawned_action_label": spawned_act_label,
            "spawned_params_desc": spawned_params_desc,
            "spawned_status_label": str(
                status_labels.get(str(spawned_ctx.get("status") or ""), "")
            ),
            "target_assignee_label": str(
                role_labels.get(str(st.get("target_assignee_role") or ""))
                or role_labels.get(str(spawned_ctx.get("assignee_role") or ""))
                or ""
            ),
            "evaluated_value": ledger_match.get("evaluated_value") if ledger_match else None,
            "ceiling_max_value": (
                ledger_match.get("ceiling_max_value")
                if ledger_match and ledger_match.get("ceiling_max_value") is not None
                else ctrl.policy.resolve("*", str(st.get("actor_role") or worker_actor.role)).max_value
            ),
            "error_hint_zh": clean_err,
            "summary_zh": _sanitize_customer_chat_text(
                str(st.get("summary_zh") or ""),
                service.runtime.spec,
                display,
            ),
        }

    selected_steps: list[dict[str, Any]] = []
    if focus_ids:
        selected_steps = [
            _enrich_step_causal(st)
            for st in all_visible_steps
            if st.get("item_id") in focus_ids or st.get("spawned_item_id") in focus_ids
        ][:8]
    if not selected_steps:
        merged_raw_steps: list[dict[str, Any]] = list(worker_steps[:6])
        seen_step_ids = {str(s.get("step_id") or "") for s in merged_raw_steps}
        for st in all_visible_steps:
            if str(st.get("step_id") or "") in seen_step_ids:
                continue
            if st.get("outcome") == "ESCALATED_TO_HUMAN" and (
                st.get("item_id") in worker_chain_ids
                or st.get("spawned_item_id") in worker_chain_ids
            ):
                merged_raw_steps.append(st)
                seen_step_ids.add(str(st.get("step_id") or ""))
        selected_steps = [_enrich_step_causal(st) for st in merged_raw_steps[:8]]

    assigned_active = [
        {
            "item_id": str(it["item_id"]),
            "title": str(it["title"]),
            "status_label": str(status_labels.get(str(it.get("status") or ""), it.get("status") or "")),
            "action_label": str(act_labels.get(str(it.get("intent_action") or ""), "")),
            "target_id": str(it.get("target_object_id") or ""),
        }
        for it in visible_items
        if it.get("is_active") and it.get("assignee_role") == worker_actor.role
    ]

    basis_items = [
        {
            "item_id": cs.get("item_id") or cs.get("spawned_item_id") or "",
            "outcome": cs["outcome"],
            "summary": cs["summary_zh"],
        }
        for cs in selected_steps
    ]

    return {
        "worker_name": worker.display_name,
        "role_label": str(role_labels.get(worker_actor.role) or worker_actor.role),
        "autonomy_mode_zh": _AUTONOMY_MODE_ZH.get(rule.mode, rule.mode),
        "max_value": rule.max_value,
        "unit_label": str(getattr(service, "value_unit_label", "") or ""),
        "halted": halted,
        "halt_reason": str(ctrl.policy.halt_reason or ""),
        "focus_item_id": clean_focus if focused_item is not None else "",
        "focused_item": focused_item,
        "pending_escalations": pending_escalations,
        "causal_steps": selected_steps,
        "assigned_active": assigned_active,
        "activity_basis": basis_items,
    }


def _compose_app_causal_reply(
    service: Any,
    ctx: Mapping[str, Any],
    question: str,
) -> str:
    """Build deterministic first-person business Chinese accountability explanation."""
    w_name = str(ctx["worker_name"])
    r_label = str(ctx["role_label"])
    mode_zh = str(ctx["autonomy_mode_zh"])
    max_val = ctx.get("max_value")
    unit_lbl = str(ctx.get("unit_label") or "")
    halted = bool(ctx.get("halted"))
    pending_escalations: list[dict[str, Any]] = list(ctx.get("pending_escalations") or ())
    esc_by_child_id: dict[str, dict[str, Any]] = {
        str(pe["child_id"]): pe for pe in pending_escalations if pe.get("child_id")
    }
    causal_steps: list[dict[str, Any]] = list(ctx.get("causal_steps") or ())
    assigned_active: list[dict[str, Any]] = list(ctx.get("assigned_active") or ())
    focus_item_id = str(ctx.get("focus_item_id") or "")

    cap_str = (
        f"单次自动上限 {unit_lbl}{int(max_val) if float(max_val).is_integer() else max_val}"
        if max_val is not None
        else "未设自动限额"
    )
    lines: list[str] = [
        f"您好，我是**{w_name}**（负责「{r_label}」岗位，当前自治模式：**{mode_zh}**，{cap_str}"
        + ("，当前处于安全急停状态" if halted else "")
        + "）。"
    ]
    if focus_item_id:
        lines.append(f"围绕您关注的协同事项 **{focus_item_id}**：")

    if causal_steps or pending_escalations:
        lines.append("")
        lines.append("### 刚才的处理链路与原因说明")
        for pe in pending_escalations:
            ev_v = pe.get("evaluated_value")
            cap_v = pe.get("ceiling_max_value")
            ev_disp = int(ev_v) if isinstance(ev_v, float) and ev_v.is_integer() else ev_v
            cap_disp = int(cap_v) if isinstance(cap_v, float) and cap_v.is_integer() else cap_v
            val_vs_max = (
                f"（{ev_disp} > {cap_disp}）"
                if ev_disp is not None and cap_disp is not None
                else ""
            )
            if pe.get("root_id") and pe.get("child_role_label") != r_label:
                lines.append(
                    f"- **当前等待人工签批说明**：我派给「{pe['child_role_label']}」的前置子单 "
                    f"**{pe['child_id']}**（执行「{pe['child_action_label']}」）因超出「{pe['child_role_label']}」自动授权上限"
                    f"{val_vs_max}，已由「{pe['child_role_label']}」自动升级为审批单 **{pe['approval_id']}** 转入"
                    f"「**{pe['approver_role_label']}**」收件箱——目前并非卡死，而是**正等待「{pe['approver_role_label']}」签批 "
                    f"{pe['approval_id']}**；一旦批准我将自动续办完结原单 **{pe['root_id']}**，若驳回我将联动终止本单。"
                )
            else:
                lines.append(
                    f"- **当前等待人工签批说明**：事项 **{pe['child_id']}**（执行「{pe['child_action_label']}」）"
                    f"因超出自动授权上限{val_vs_max}，已升级为审批单 **{pe['approval_id']}** 转入"
                    f"「**{pe['approver_role_label']}**」收件箱，**正等待「{pe['approver_role_label']}」签批 {pe['approval_id']}**。"
                )
        seen_keys: set[tuple[str, str, str]] = set()
        for cs in causal_steps:
            k = (cs["outcome"], cs["item_id"], cs["spawned_item_id"])
            if k in seen_keys:
                continue
            seen_keys.add(k)
            outcome = cs["outcome"]
            actor_label = cs["worker_name"]
            iid = cs["item_id"]
            ititle = cs["item_title"]
            t_lbl = cs["target_label"]
            t_hl = "；".join(cs["target_highlights"])
            p_desc = "、".join(cs["params_desc"])
            if outcome == "DELEGATED_SUBTASK":
                sp_id = cs["spawned_item_id"]
                sp_act = cs["spawned_action_label"] or "前置补齐动作"
                sp_params = "、".join(cs["spawned_params_desc"])
                sp_role = cs["target_assignee_label"] or "协同负责岗"
                reason_parts: list[str] = []
                if p_desc:
                    reason_parts.append(f"原指令申请参数为【{p_desc}】")
                if t_hl:
                    reason_parts.append(f"而{t_lbl or '目标记录'}当前实际状态为【{t_hl}】")
                if not reason_parts and cs["error_hint_zh"]:
                    reason_parts.append(cs["error_hint_zh"])
                reason_txt = "，".join(reason_parts) or "前置资源尚未满足直接执行条件"
                esc_follow = esc_by_child_id.get(sp_id)
                tail_txt = (
                    f"，该子单现已因超限升级为审批单 **{esc_follow['approval_id']}**，正等待「**{esc_follow['approver_role_label']}**」签批后我将自动续办原单。"
                    if esc_follow is not None
                    else "，待前置完成后我将自动继续办结原单。"
                )
                lines.append(
                    f"- **发起跨岗前置协作**（{actor_label}）：在办理 **{iid}**（「{ititle}」）时，"
                    f"写前预演发现{reason_txt}，若强行执行会触发安全红线。因此我保持原记录零改动，"
                    f"并向「**{sp_role}**」派发了前置补齐子单 **{sp_id}**（执行「{sp_act}」"
                    + (f"，参数：{sp_params}" if sp_params else "")
                    + f"）{tail_txt}"
                )
            elif outcome == "ESCALATED_TO_HUMAN":
                sp_id = cs["spawned_item_id"]
                sp_role = cs["target_assignee_label"] or "审批负责人"
                ev_val = cs.get("evaluated_value")
                cap_val = cs.get("ceiling_max_value")
                parent_txt = (
                    f"（源自上游指令 **{cs['parent_order_id']}**「{cs['parent_order_title']}」）"
                    if cs.get("parent_order_id")
                    else ""
                )
                threshold_txt = (
                    f"本次需办理规模为 **{int(ev_val) if isinstance(ev_val, float) and ev_val.is_integer() else ev_val}**，"
                    f"超过了本岗位 **{int(cap_val) if isinstance(cap_val, float) and cap_val.is_integer() else cap_val}** 的自动授权上限"
                    if ev_val is not None and cap_val is not None
                    else "该笔业务触及本岗位人工复核限额边界"
                )
                lines.append(
                    f"- **触发超限人工转审**（{actor_label}）：在推进 **{iid}**（「{ititle}」）{parent_txt}时，"
                    + (f"按参数【{p_desc}】预演合法，但" if p_desc else "预演合法，但")
                    + f"{threshold_txt}。按规则护栏我未直接落库，而是生成审批单 **{sp_id}** 转交「**{sp_role}**」拍板核准。"
                )
            elif outcome == "COMPLETED":
                lines.append(
                    f"- **安全预演通过并已办结**（{actor_label}）：完成 **{iid}**（「{ititle}」），"
                    f"执行「{cs['action_label']}」"
                    + (f"（{p_desc}）" if p_desc else "")
                    + (f"，当前{t_lbl}状态：{t_hl}" if t_hl else "")
                    + "。"
                )
            elif outcome == "WAITING_SUBTASK":
                esc_wait = esc_by_child_id.get(cs["spawned_item_id"])
                if esc_wait is not None:
                    lines.append(
                        f"- **等待人工审批放行**（{actor_label}）：母单 **{iid}**（「{ititle}」）派出的前置子单 "
                        f"**{esc_wait['child_id']}** 已超限转交「**{esc_wait['approver_role_label']}**」签批"
                        f"（审批单 **{esc_wait['approval_id']}**），一旦签批通过我将自动续办，若驳回我将联动终止。"
                    )
                else:
                    lines.append(
                        f"- **等待前置协作完成**（{actor_label}）：当前仍在等待 **{iid}**（「{ititle}」）关联的前置子单办结，暂不重复执行。"
                    )
            elif outcome == "EMERGENCY_HALTED":
                lines.append(
                    f"- **受急停保护止步**（{actor_label}）：办理 **{iid}**（「{ititle}」）时系统已开启安全急停，保持零写入等待恢复。"
                )
            else:
                lines.append(f"- **{iid or '-'}**: {cs['summary_zh']}")
    else:
        lines.append("")
        lines.append("目前在您当前权限可见范围内，我近期没有新的跨岗协作、转审或自动化办理记录。")

    lines.append("")
    if assigned_active:
        lines.append(f"### 我当前收件箱中的可见待办（{len(assigned_active)} 项）")
        for row in assigned_active[:6]:
            lines.append(
                f"- **{row['item_id']}**（{row['status_label']}）：{row['title']}"
            )
    else:
        lines.append("### 我当前收件箱状态")
        lines.append("- 在您当前可见范围内，我的「" + r_label + "」收件箱暂无待接单事项。")

    return _sanitize_customer_chat_text("\n".join(lines), service.runtime.spec, service._merged_display())


def _build_app_worker_chat_tools() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": "get_my_recent_work_and_reasons",
                "description": "读取我在当前对话用户权限范围内的近期处理记录、跨岗派单原因与超限转审依据。",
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
                "name": "check_my_role_inbox",
                "description": "查看我在当前对话用户权限范围内收件箱里的待办事项。",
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
                "name": "inspect_related_record",
                "description": "只读查询与某单据相关的业务对象当前数值与状态（严格遵循交集权限与遮罩）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "record_type": {"type": "string"},
                        "record_id": {"type": "string"},
                    },
                    "required": ["record_type", "record_id"],
                    "additionalProperties": False,
                },
            },
        },
    ]


def stream_app_worker_chat(
    service: Any,
    worker_or_actor_id: str,
    payload: AppWorkerChatPayload,
    caller_actor: Actor,
) -> Iterator[str]:
    """Stream SSE events for ``POST /api/app/agents/workers/{id}/chat/stream``."""
    try:
        with service._lock:
            worker, worker_actor = _find_target_worker(service, worker_or_actor_id)
            clean_focus = str(payload.focus_item_id or "").strip()
            ctx = _collect_app_causal_context(
                service,
                worker,
                worker_actor,
                caller_actor,
                focus_item_id=clean_focus,
            )
            llm_ready, cfg, model_label = service._resolve_llm_mode_and_cfg()
            history = service._sanitize_llm_history(payload.history)
            display = service._merged_display()

        question = (payload.message or "").strip() or "请用简明业务白话告诉我你刚才干了什么、为什么要这样处理，以及现在还卡在哪一步。"

        yield _format_sse_event(
            "meta",
            {
                "ok": True,
                "surface": "app",
                "worker_id": worker.worker_id,
                "actor_id": worker_actor.actor_id,
                "display_name": worker.display_name,
                "role": worker_actor.role,
                "focus_item_id": ctx["focus_item_id"],
            },
        )

        if not llm_ready:
            reply_out = _compose_app_causal_reply(service, ctx, question)
            for ch in _iter_text_chunks(reply_out):
                yield _format_sse_event("delta", {"text": ch})
            yield _format_sse_event(
                "done",
                {
                    "ok": True,
                    "reply": reply_out,
                    "assistant_mode": "offline_fallback",
                    "assistant_model": None,
                    "tool_trace": [],
                    "activity_basis": ctx["activity_basis"],
                    "focus_item_id": ctx["focus_item_id"],
                },
            )
            return

        view_actor = Actor(
            actor_id=worker_actor.actor_id,
            role=worker_actor.role,
            clearance_tags=_intersect_clearance_tags(
                caller_actor.clearance_tags,
                worker_actor.clearance_tags,
            ),
            display_name=worker.display_name,
            actor_kind="agent",
        )
        facts_brief = _compose_app_causal_reply(service, ctx, question)
        sys_prompt = (
            f"你是企业业务岗位数字员工「{worker.display_name}」（负责「{ctx['role_label']}」岗位）。\n"
            "请以第一人称（「我」）与当前业务同事对话，用清晰温和的业务中文回答你刚才做了什么、为什么要派协作单或转交人工审批、以及收件箱当前进度。\n"
            "严格遵守安全与零黑话纪律：\n"
            "1. 只能依据下面经过权限裁剪后的真实依据作答，绝不编造任何未发生的记录；\n"
            "2. 严禁输出任何英文技术词、模型内部名词或系统字段名（严禁出现 ObjectType、ActionDef、TBox、ABox、Overlay、Ontology、OpenOntology、RLS、RBAC、SoD、SQL、JSON、Actor、M0、M1、InvariantError、本体、不变量、状态机、沙盘内核 等词）；\n"
            "3. 严禁直接修改任何业务数据；\n"
            "4. 若真实行动事实中包含「当前等待人工签批说明」（即派出的前置子单已超限升级为待批审批单），必须明确点出具体审批单号与待签批岗位名称，告知用户正等待该岗位签批（批准后自动续办、驳回则联动终止），严禁误导说只需等待原协作岗位自行办完而无需人工签批。\n\n"
            f"当前权限视野内经核验的真实行动事实如下：\n{facts_brief}"
        )

        tools = _build_app_worker_chat_tools()
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": sys_prompt},
            *history,
            {"role": "user", "content": question},
        ]
        resolved_model = model_label or "deepseek-flash"

        def _app_tool_exec(
            t_name: str,
            t_args: Mapping[str, Any],
        ) -> tuple[dict[str, Any], str, bool]:
            with service._lock:
                fresh = _collect_app_causal_context(
                    service,
                    worker,
                    worker_actor,
                    caller_actor,
                    focus_item_id=clean_focus,
                )
                if t_name == "get_my_recent_work_and_reasons":
                    return (
                        {
                            "ok": True,
                            "pending_escalations": fresh["pending_escalations"],
                            "causal_steps": fresh["causal_steps"],
                        },
                        f"核对近期行动依据（{len(fresh['causal_steps'])} 条）",
                        False,
                    )
                if t_name == "check_my_role_inbox":
                    return (
                        {"ok": True, "active_items": fresh["assigned_active"]},
                        f"核对收件箱待办（{len(fresh['assigned_active'])} 项）",
                        False,
                    )
                if t_name == "inspect_related_record":
                    rtype = str(t_args.get("record_type") or "").strip()
                    rid = str(t_args.get("record_id") or "").strip()
                    title_lbl, hl = _read_target_business_facts(
                        service,
                        rtype,
                        rid,
                        actors=(caller_actor, view_actor),
                        display=display,
                    )
                    if not title_lbl:
                        return (
                            {"ok": False, "message": "在当前对话权限范围内未找到可访问记录"},
                            "权限范围内无可访问目标记录",
                            False,
                        )
                    return (
                        {"ok": True, "record": title_lbl, "details": hl},
                        f"查验 {title_lbl}",
                        False,
                    )
                return ({"ok": False, "message": "未支持查询"}, "未支持查询", False)

        final_info: dict[str, Any] = {"reply": "", "streamed_text": False, "tool_trace": []}
        try:
            for ev_kind, ev_data in _run_llm_tool_loop(
                service,
                cfg,
                resolved_model,
                messages,
                tools,
                _app_tool_exec,
            ):
                if ev_kind == "delta":
                    cleaned_delta = _sanitize_customer_chat_text(
                        str(ev_data),
                        service.runtime.spec,
                        display,
                    )
                    yield _format_sse_event("delta", {"text": cleaned_delta})
                elif ev_kind in ("tool_start", "tool_result"):
                    yield _format_sse_event(ev_kind, ev_data)
                elif ev_kind == "complete":
                    final_info = ev_data
        except Exception:
            final_info = {"reply": facts_brief, "streamed_text": False, "tool_trace": []}

        raw_reply = str(final_info.get("reply") or "").strip() or facts_brief
        reply_out = _sanitize_customer_chat_text(raw_reply, service.runtime.spec, display)
        if not final_info.get("streamed_text"):
            for ch in _iter_text_chunks(reply_out):
                yield _format_sse_event("delta", {"text": ch})

        yield _format_sse_event(
            "done",
            {
                "ok": True,
                "reply": reply_out,
                "assistant_mode": "llm_sandbox",
                "assistant_model": resolved_model,
                "tool_trace": final_info.get("tool_trace") or [],
                "activity_basis": ctx["activity_basis"],
                "focus_item_id": ctx["focus_item_id"],
            },
        )
    except Exception as exc:
        err_code = getattr(exc, "code", None) or "APP_WORKER_CHAT_ERROR"
        msg = translate_customer_error(err_code, str(exc), display=service._merged_display())
        yield _format_sse_event(
            "error",
            {"ok": False, "error_code": err_code, "message": msg},
        )


def create_role_agent_chat_router(service: Any) -> APIRouter:
    """Create SSE chat routers for both FDE engineering debug and /app business Q&A."""
    router = APIRouter()

    @router.post("/api/fde/agents/instances/{worker_or_actor_id}/chat/stream")
    def api_fde_agent_instance_chat_stream(
        worker_or_actor_id: str,
        payload: FdeAgentDebugChatPayload,
        req: Request,
    ) -> StreamingResponse:
        with service._lock:
            caller = service.resolve_request_actor(
                req.headers,
                query_actor_id=req.query_params.get("actor_id"),
            )
            service._require_admin_ops(caller)
            _find_target_worker(service, worker_or_actor_id)
        return StreamingResponse(
            stream_fde_agent_debug_chat(service, worker_or_actor_id, payload, caller),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    @router.post("/api/app/agents/workers/{worker_or_actor_id}/chat/stream")
    def api_app_worker_chat_stream(
        worker_or_actor_id: str,
        payload: AppWorkerChatPayload,
        req: Request,
    ) -> StreamingResponse:
        with service._lock:
            caller = service.resolve_request_actor(
                req.headers,
                query_actor_id=req.query_params.get("actor_id"),
            )
            _find_target_worker(service, worker_or_actor_id)
        return StreamingResponse(
            stream_app_worker_chat(service, worker_or_actor_id, payload, caller),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    return router
