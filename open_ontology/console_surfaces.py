"""Pure M2 console surface partitioning, physical route gating, and customer error translation.

Separates the three top-level control surfaces while sharing a single ``ConsoleService`` core:
- ``app``: Customer business operation surface (plain business Chinese only, zero ontology jargon).
- ``builder``: Semantic model engineering & parallel counterfactual lab surface.
- ``fde``: Deployment, external system adapters, role sightlines, and deviation diagnostics.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable, Literal, Mapping

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse, Response

SurfaceId = Literal["app", "builder", "fde"]
VALID_SURFACES: tuple[SurfaceId, ...] = ("app", "builder", "fde")
SURFACE_DISABLED = "SURFACE_DISABLED"

__all__ = [
    "SurfaceId",
    "VALID_SURFACES",
    "SURFACE_DISABLED",
    "normalize_enabled_surfaces",
    "resolve_default_surface",
    "required_surface_for_api_path",
    "is_customer_app_request",
    "translate_customer_error",
    "create_surfaces_router",
    "create_surface_guard_middleware",
]

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_CAMEL_CLASS_RE = re.compile(r"\b[A-Z][A-Za-z0-9]*[a-z][A-Za-z0-9_]*\b")
_CLASS_ID_COLON_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*:[A-Za-z0-9_.-]+")
_TECH_EN_RE = re.compile(
    r"(?i)\b(ontology|openontology|tbox|abox|overlay|invariant|invarianterror|"
    r"pydantic|traceback|exception|objecttype|object_type|actiondef|action_def|"
    r"editfunction|edit_function|state_fingerprint|sourcebridge|source_bridge|"
    r"permissiondenied|objectnotfound)\b"
)
_TECH_ZH_RE = re.compile(r"(本体|不变量|状态机|沙盘内核|耦合模式|模型蓝图)")

_GENERIC_CUSTOMER_FALLBACK = "当前操作未满足业务校验条件，请核对单据状态与填写内容后重试（系统数据保持零改动）。"

_CUSTOMER_ERROR_MAP: dict[str, str] = {
    "PERMISSION_DENIED": "当前账号暂无执行该业务操作的权限，请联系主管或切换有权限的岗位账号。",
    "AUTH_TOKEN_MISSING": "尚未登录或登录凭据缺失，请重新登录后再试。",
    "AUTH_TOKEN_INVALID": "登录凭据已失效，请重新登录后再试。",
    "SOD_SELF_APPROVAL_FORBIDDEN": "为符合内控职责分离要求，本人提交的申请不能由本人审批通过。",
    "UNBOUND_SOURCE_BRIDGE": "外部业务系统连接尚未就绪，本次操作已安全中止，未写入任何数据。",
    "DEVICE_STATE_MISMATCH": "外部业务系统当前单据状态与待办记录不一致，请刷新页面核对最新状态。",
    "ILLEGAL_DOCUMENT_TRANSITION": "当前单据状态不支持该操作，请先完成前序流程或确认当前状态。",
    "ILLEGAL_STATE_TRANSITION": "当前单据状态不支持该操作，请确认前序流程已办理完成。",
    "INVALID_TRANSITION": "当前单据状态不支持此流转操作，请核对单据当前进度。",
    "OBJECT_NOT_FOUND": "未找到对应的业务单据记录，请核对单据编号后重试。",
    "OBJECT_TYPE_NOT_FOUND": "请求的业务单据类型不存在或当前不可用。",
    "INVALID_PARAMETER": "提交的业务参数不完整或格式有误，请检查必填项与数值范围后重试。",
    "ACTION_NOT_FOUND": "当前业务操作不存在或暂未开放。",
    "DUPLICATE_OBJECT": "相同编号的业务记录已存在，请勿重复创建。",
    "CONCURRENCY_CONFLICT": "该单据刚刚已被其他成员更新，请刷新页面确认最新内容后重试。",
    "APPEND_ONLY_VIOLATION": "该类凭证属于不可篡改历史台账，禁止修改或删除已有记录。",
    "READ_ONLY_SOURCE": "该业务数据由外部系统同步只读展示，不能在此直接改写。",
    "SURFACE_DISABLED": "当前运行环境未启用所请求的界面入口。",
}


def normalize_enabled_surfaces(
    enabled_surfaces: Iterable[str] | None = None,
) -> tuple[SurfaceId, ...]:
    """Validate and deduplicate configured console surfaces while preserving order."""
    if enabled_surfaces is None:
        return VALID_SURFACES
    seen: list[SurfaceId] = []
    valid_set = set(VALID_SURFACES)
    for raw in enabled_surfaces:
        item = str(raw).strip().lower()
        if item not in valid_set:
            raise ValueError(
                f"invalid console surface {raw!r}; expected one of {VALID_SURFACES}"
            )
        surf: SurfaceId = item  # type: ignore[assignment]
        if surf not in seen:
            seen.append(surf)
    if not seen:
        raise ValueError("enabled_surfaces must contain at least one valid surface")
    return tuple(seen)


def resolve_default_surface(
    enabled_surfaces: Iterable[str] | None = None,
) -> SurfaceId:
    """Resolve the default landing surface for the configured enabled surfaces."""
    normalized = normalize_enabled_surfaces(enabled_surfaces)
    if normalized == ("app",):
        return "app"
    return normalized[0]


def required_surface_for_api_path(path: str) -> SurfaceId | None:
    """Return the required surface for surface-scoped API routes, or ``None`` for shared APIs."""
    cleaned = str(path or "").split("?", 1)[0]
    if cleaned == "/api/app" or cleaned.startswith("/api/app/"):
        return "app"
    if (
        cleaned == "/api/blueprint"
        or cleaned.startswith("/api/blueprint/")
        or cleaned == "/api/builder"
        or cleaned.startswith("/api/builder/")
    ):
        return "builder"
    if cleaned == "/api/fde" or cleaned.startswith("/api/fde/"):
        return "fde"
    return None


def is_customer_app_request(
    path: str,
    headers: Mapping[str, str] | None = None,
) -> bool:
    """Return True when the caller belongs to the customer ``app`` surface."""
    cleaned = str(path or "").split("?", 1)[0]
    if cleaned == "/api/app" or cleaned.startswith("/api/app/"):
        return True
    if headers:
        for k, v in headers.items():
            if str(k).lower() == "x-surface" and str(v).strip().lower() == "app":
                return True
    return False


def _is_customer_safe_chinese(text: str) -> bool:
    candidate = str(text or "").strip()
    if not candidate or not _CJK_RE.search(candidate):
        return False
    if _CAMEL_CLASS_RE.search(candidate):
        return False
    if _CLASS_ID_COLON_RE.search(candidate):
        return False
    if _TECH_EN_RE.search(candidate):
        return False
    if _TECH_ZH_RE.search(candidate):
        return False
    if "_" in candidate:
        return False
    return True


def _sanitize_for_customer_text(text: str) -> str:
    """Strip internal developer wording from an otherwise CJK message if needed."""
    cleaned = str(text or "").strip()
    if _is_customer_safe_chinese(cleaned):
        return cleaned
    return _GENERIC_CUSTOMER_FALLBACK


def translate_customer_error(
    code: str,
    message: str,
    *,
    display: Mapping[str, Any] | None = None,
) -> str:
    """Translate any internal runtime error into safe, plain business Chinese for ``/app/*``."""
    norm_code = str(code or "").strip()
    norm_msg = str(message or "").strip()

    if "errors.pydantic.dev" in norm_msg or "validation error" in norm_msg.lower():
        return _CUSTOMER_ERROR_MAP["INVALID_PARAMETER"]

    if norm_code:
        custom_errors = (display or {}).get("errors") or {}
        if norm_code in custom_errors:
            custom_text = str(custom_errors[norm_code]).strip()
            if _is_customer_safe_chinese(custom_text):
                return custom_text
        if norm_code in _CUSTOMER_ERROR_MAP:
            return _CUSTOMER_ERROR_MAP[norm_code]
        if norm_code.startswith("APPROVAL_REQUIRED_"):
            return "该笔业务金额或风险等级已超出自动办理限额，请提交主管审批后再执行。"
        if "ASSIGNEE_MISMATCH" in norm_code:
            return "当前账号与该待办事项的指定审批岗位不一致，请切换至对应负责人账号办理。"
        if "NOT_ACTIVE" in norm_code:
            return "该审批事项已办结关闭，无需重复处理。"

    if _is_customer_safe_chinese(norm_msg):
        return _sanitize_for_customer_text(norm_msg)
    return _GENERIC_CUSTOMER_FALLBACK


def create_surfaces_router(service: Any) -> APIRouter:
    """Create thin surface health & blueprint-export router shared across console deployments."""
    router = APIRouter()

    @router.get("/api/app/health")
    def api_app_health() -> dict[str, Any]:
        return {"ok": True, "surface": "app", "status": "online"}

    @router.get("/api/builder/health")
    def api_builder_health() -> dict[str, Any]:
        return {"ok": True, "surface": "builder", "status": "online"}

    @router.get("/api/fde/health")
    def api_fde_health() -> dict[str, Any]:
        return {"ok": True, "surface": "fde", "status": "online"}

    @router.get("/api/blueprint/export")
    def api_blueprint_export(req: Request) -> dict[str, Any]:
        actor = service.resolve_request_actor(
            req.headers,
            query_actor_id=req.query_params.get("actor_id"),
        )
        return service.get_blueprint(actor)

    return router


def create_surface_guard_middleware(app: FastAPI, service: Any) -> None:
    """Attach physical surface gating (404 SURFACE_DISABLED) and app-surface error sanitization."""

    @app.middleware("http")
    async def _surface_guard_middleware(req: Request, call_next: Any) -> Response:
        req_surface = required_surface_for_api_path(req.url.path)
        if req_surface is not None and req_surface not in service.enabled_surfaces:
            return JSONResponse(
                status_code=404,
                content={
                    "ok": False,
                    "code": SURFACE_DISABLED,
                    "error_code": SURFACE_DISABLED,
                    "surface": req_surface,
                    "message": _CUSTOMER_ERROR_MAP[SURFACE_DISABLED],
                    "error": _CUSTOMER_ERROR_MAP[SURFACE_DISABLED],
                    "hint_zh": _CUSTOMER_ERROR_MAP[SURFACE_DISABLED],
                },
            )

        resp: Response = await call_next(req)
        if not is_customer_app_request(req.url.path, req.headers):
            return resp

        content_type = (resp.headers.get("content-type") or "").lower()
        if "application/json" not in content_type:
            return resp

        body_chunks: list[bytes] = []
        async for chunk in resp.body_iterator:
            if isinstance(chunk, (bytes, bytearray)):
                body_chunks.append(bytes(chunk))
            else:
                body_chunks.append(str(chunk).encode("utf-8"))
        raw_body = b"".join(body_chunks)

        if not raw_body:
            headers = {
                k: v for k, v in resp.headers.items() if k.lower() != "content-length"
            }
            return Response(
                content=raw_body,
                status_code=resp.status_code,
                headers=headers,
                media_type=resp.media_type,
            )

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception:
            headers = {
                k: v for k, v in resp.headers.items() if k.lower() != "content-length"
            }
            return Response(
                content=raw_body,
                status_code=resp.status_code,
                headers=headers,
                media_type=resp.media_type,
            )

        if isinstance(payload, dict):
            payload.pop("state_fingerprint", None)
            is_err = (
                resp.status_code >= 400
                or payload.get("ok") is False
                or payload.get("valid") is False
                or str(payload.get("status") or "").upper() == "REJECTED"
            )
            if is_err and payload.get("code") != SURFACE_DISABLED:
                err_code = str(payload.get("error_code") or payload.get("code") or "")
                raw_msg = str(
                    payload.get("error")
                    or payload.get("message")
                    or payload.get("hint_zh")
                    or payload.get("detail")
                    or ""
                )
                clean_msg = translate_customer_error(
                    err_code,
                    raw_msg,
                    display=service._merged_display(),
                )
                payload["message"] = clean_msg
                payload["error"] = clean_msg
                payload["hint_zh"] = clean_msg
                if isinstance(payload.get("detail"), str):
                    payload["detail"] = clean_msg

            headers = {
                k: v for k, v in resp.headers.items() if k.lower() != "content-length"
            }
            return JSONResponse(
                status_code=resp.status_code,
                content=payload,
                headers=headers,
            )

        headers = {
            k: v for k, v in resp.headers.items() if k.lower() != "content-length"
        }
        return Response(
            content=raw_body,
            status_code=resp.status_code,
            headers=headers,
            media_type=resp.media_type,
        )
