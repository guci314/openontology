"""Section 5.3: Real Enterprise High-Frequency Closed Loop (Live Org-Tree + IM Gateway + PG16 + SQL + Coupled ERP).

Unifies the production architecture end-to-end without polluting the Pure Runtime microkernel:
1. Code-First Enterprise Spec (``std_core + std_p2p + std_r2r + std_h2r``) extended via
   ``OverlayBuilder`` with plant-level ``org`` RLS tags, non-masked PG16 expression indexes,
   and masked procurement floor price (``x_cost_floor``) governed by ``masked ⊥ index`` and
   the SQL anti-side-channel gate.
2. Live WeCom / Feishu HTTP directory pull (``WeComOrgApiClient`` / ``FeishuOrgApiClient``)
   and HMAC-signed incremental contact-change webhooks that atomically hot-swap
   ``OrgDirectory`` and reconcile H2R (``Department``, ``JobPosition``, ``Employee``, and
   governed ``offboard_employee`` auto-revoking ``AuthorityMandate`` in one transaction).
3. Production HTTP Gateway (``EnterpriseClosedLoopGateway``) exposing:
   - ``GET  /health`` & ``GET /api/org/status``
   - ``POST /api/im/org-pull/<platform>``
   - ``POST /api/im/org-sync/<platform>``
   - ``POST /api/actions/governed-submit`` (Bearer token -> live RLS + tiered authority + outbound IM card HTTP push)
   - ``POST /api/im/callback/<platform>`` (HMAC + persistent anti-replay + SoD + live $t_1$ re-simulation + coupled settlement)
   - ``POST /api/query/sql`` (Bearer token -> read-only ANSI SQL semantic shell with live RLS, masking, and ``BY Object`` dedup)
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
from typing import Any, Callable, Iterator, Mapping
import urllib.request
import uuid

from open_ontology import (
    Actor,
    DeviceDriverRegistry,
    InvariantError,
    MountedDevice,
    OntologyRuntime,
    OntologySpec,
    PermissionDeniedError,
    SourceBridge,
)
from open_ontology.org_authority import (
    OrgAuthorityError,
    OrgDirectory,
    OrgSyncDiff,
    TieredAuthorityPolicy,
)
from open_ontology.overlay import OverlayBuilder
from open_ontology.sql_shell import OntologySqlShell

from examples.cn_org_workcard_bridge import (
    CallbackSecurityError,
    CnOrgWorkCardBridge,
    FeishuOrgApiClient,
    WeComOrgApiClient,
)
from examples.std_enterprise_world_model import build_org_rls_enterprise_spec

__all__ = [
    "DEFAULT_ROLE_CEILING_CENTS",
    "build_enterprise_closed_loop_spec",
    "reconcile_org_directory_into_h2r",
    "CoupledProductionErpLedger",
    "CoupledHrDirectoryLedger",
    "build_coupled_enterprise_bus",
    "make_http_card_dispatcher",
    "EnterpriseClosedLoopGateway",
    "ClosedLoopServerHandle",
    "start_closed_loop_gateway",
]

DEFAULT_ROLE_CEILING_CENTS: dict[str, int] = {
    "buyer": 10_000_000,               # 100,000 CNY
    "procurement_manager": 50_000_000, # 500,000 CNY
    "plant_manager": 50_000_000,       # 500,000 CNY
    "finance_director": 500_000_000,   # 5,000,000 CNY
    "hr_director": 500_000_000,
    "admin": 9_999_999_900,
}


def build_enterprise_closed_loop_spec() -> OntologySpec:
    """Build ``std_core + p2p + r2r + h2r`` with org RLS, expression indexes, and masked cost floor."""
    base = build_org_rls_enterprise_spec(
        domains=("p2p", "r2r", "h2r"),
        rls_object_types=("P2pPurchaseOrder",),
        model_id="enterprise_live_closed_loop",
    )
    ov = OverlayBuilder(
        base,
        overlay_id="enterprise_closed_loop_cost_security_overlay",
        require_x_prefix=True,
    )
    ov.extend_object(
        "P2pPurchaseOrder",
        fields={"x_cost_floor": (float, 0.0)},
        owned_fields=("x_cost_floor",),
        masked_fields={"x_cost_floor": ("finance", "finance_director", "admin")},
        indexed_fields=("status", "org"),
    )
    return ov.build()


# ---------------------------------------------------------------------------
# Live OrgDirectory -> H2R Ontology Reconciliation
# ---------------------------------------------------------------------------
def _topological_units(directory: OrgDirectory) -> list[Any]:
    units_by_id = {u.unit_id: u for u in directory.list_units()}
    ordered: list[Any] = []
    visited: set[str] = set()

    def _visit(uid: str) -> None:
        if uid in visited:
            return
        u = units_by_id[uid]
        if u.parent_id and u.parent_id in units_by_id:
            _visit(u.parent_id)
        visited.add(uid)
        ordered.append(u)

    for uid in sorted(units_by_id):
        _visit(uid)
    return ordered


def reconcile_org_directory_into_h2r(
    runtime: OntologyRuntime,
    directory: OrgDirectory,
    *,
    accounting_entity_id: str,
    actor: Actor,
    role_ceilings_cents: Mapping[str, int] | None = None,
    run_prefix: str = "H2R-SYNC",
) -> dict[str, Any]:
    """Reconcile live ``OrgDirectory`` state into H2R ``Department``/``JobPosition``/``Employee``.

    When a previously active ``Employee`` becomes inactive in ``directory``, invokes
    the governed ``offboard_employee`` action so all active ``AuthorityMandate``
    delegations are atomically revoked in the same transaction.
    """
    ceilings = dict(DEFAULT_ROLE_CEILING_CENTS)
    if role_ceilings_cents:
        ceilings.update({str(k): int(v) for k, v in role_ceilings_cents.items()})

    dept_cls = runtime.spec.get_object_type("Department")
    pos_cls = runtime.spec.get_object_type("JobPosition")
    emp_cls = runtime.spec.get_object_type("Employee")

    existing_depts = {d.department_id: d for d in runtime.query_objects("Department", actor)}
    existing_pos = {p.position_id: p for p in runtime.query_objects("JobPosition", actor)}
    existing_emps = {e.employee_id: e for e in runtime.query_objects("Employee", actor)}

    synced_depts: list[str] = []
    reparented_depts: list[str] = []
    synced_positions: list[str] = []
    synced_employees: list[str] = []
    reassigned_employees: list[str] = []
    offboarded_employees: list[str] = []
    revoked_mandates: list[str] = []

    # 1. Sync Departments in topological parent-first order
    for unit in _topological_units(directory):
        prev = existing_depts.get(unit.unit_id)
        if prev is None:
            runtime.put_object(
                dept_cls(
                    department_id=unit.unit_id,
                    accounting_entity=accounting_entity_id,
                    name=unit.name,
                    parent_department=unit.parent_id or None,
                    scope_tag=unit.scope_tag,
                    status="active",
                )
            )
            synced_depts.append(unit.unit_id)
        else:
            if (prev.parent_department or None) != (unit.parent_id or None):
                runtime.submit_action(
                    f"{run_prefix}-REPARENT-{unit.unit_id}-{uuid.uuid4().hex[:6]}",
                    "reparent_department",
                    {
                        "department_id": unit.unit_id,
                        "new_parent_id": unit.parent_id or "",
                    },
                    actor,
                )
                reparented_depts.append(unit.unit_id)
            if prev.name != unit.name or prev.scope_tag != unit.scope_tag:
                runtime.put_object(
                    dept_cls(
                        department_id=unit.unit_id,
                        accounting_entity=accounting_entity_id,
                        name=unit.name,
                        parent_department=unit.parent_id or None,
                        scope_tag=unit.scope_tag,
                        status="active",
                    )
                )
                synced_depts.append(unit.unit_id)

    # 2. Sync JobPositions & Employees (governing transfers & offboarding via H2R actions)
    for member in sorted(directory.list_members(), key=lambda m: m.user_id):
        pos_id = f"POS-{member.unit_id}-{member.role}"
        if pos_id not in existing_pos:
            pos_obj = pos_cls(
                position_id=pos_id,
                department=member.unit_id,
                title=member.title or member.role,
                role_name=member.role,
                approval_ceiling_cents=int(ceilings.get(member.role, 10_000_000)),
                status="active",
            )
            runtime.put_object(pos_obj)
            existing_pos[pos_id] = pos_obj
            synced_positions.append(pos_id)

        emp_id = f"EMP-{member.user_id}"
        prev_emp = existing_emps.get(emp_id)
        if prev_emp is None:
            runtime.put_object(
                emp_cls(
                    employee_id=emp_id,
                    department=member.unit_id,
                    position=pos_id,
                    full_name=member.display_name,
                    actor_id=member.user_id,
                    status="active" if member.active else "offboarded",
                )
            )
            synced_employees.append(emp_id)
            continue

        if not member.active and prev_emp.status in ("active", "suspended"):
            run = runtime.submit_action(
                f"{run_prefix}-OFFBOARD-{member.user_id}-{uuid.uuid4().hex[:6]}",
                "offboard_employee",
                {
                    "employee_id": emp_id,
                    "reason": f"revoked by live directory sync v{directory.snapshot_version}",
                },
                actor,
            )
            offboarded_employees.append(emp_id)
            for ch in (run.get("object_diff") or {}).get("object_changes", ()):
                if ch.get("object_type") == "AuthorityMandate":
                    after = ch.get("after") or {}
                    if after.get("status") == "revoked":
                        revoked_mandates.append(str(ch.get("object_id")))
        elif member.active and prev_emp.status == "active":
            if prev_emp.department != member.unit_id or prev_emp.position != pos_id:
                runtime.submit_action(
                    f"{run_prefix}-ASSIGN-{member.user_id}-{uuid.uuid4().hex[:6]}",
                    "assign_employee_position",
                    {
                        "employee_id": emp_id,
                        "department_id": member.unit_id,
                        "position_id": pos_id,
                        "activate": True,
                    },
                    actor,
                )
                reassigned_employees.append(emp_id)

    return {
        "directory_version": directory.snapshot_version,
        "synced_departments": synced_depts,
        "reparented_departments": reparented_depts,
        "synced_positions": synced_positions,
        "synced_employees": synced_employees,
        "reassigned_employees": reassigned_employees,
        "offboarded_employees": offboarded_employees,
        "revoked_mandates": revoked_mandates,
    }


# ---------------------------------------------------------------------------
# Coupled External Production ERP Ledger Bridge (Homomorphic actuate + observe)
# ---------------------------------------------------------------------------
class CoupledProductionErpLedger:
    """In-process external ERP ledger proving true coupled ``actuate`` + ``observe`` settlement.

    Tracks external source-of-truth rows independently of the ontology database,
    so any out-of-band drift or confirmation is independently verified via ``observe``.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.purchase_orders: dict[str, dict[str, Any]] = {}
        self.actuation_log: list[dict[str, Any]] = []

    def seed_po(self, po_id: str, fields: Mapping[str, Any]) -> None:
        with self._lock:
            self.purchase_orders[str(po_id)] = dict(fields)

    def inject_external_drift(self, po_id: str, patch: Mapping[str, Any]) -> None:
        """Simulate an out-of-band external ERP mutation (e.g. PO cancelled in ERP)."""
        with self._lock:
            row = self.purchase_orders.setdefault(str(po_id), {})
            row.update(dict(patch))

    def actuate(self, move: Mapping[str, Any]) -> None:
        action = str(move.get("action_type") or move.get("action") or "")
        params = dict(move.get("params") or {})
        with self._lock:
            self.actuation_log.append(
                {"run_id": move.get("run_id"), "action": action, "params": params}
            )
            if action == "confirm_p2p_order":
                po_id = str(params["po_id"])
                if po_id not in self.purchase_orders:
                    raise RuntimeError(f"ERP PO not found: {po_id}")
                if self.purchase_orders[po_id].get("status") == "draft":
                    self.purchase_orders[po_id]["status"] = "confirmed"

    def observe(self, move: Mapping[str, Any] | None = None) -> dict[str, list[dict[str, Any]]]:
        with self._lock:
            return {
                "P2pPurchaseOrder": [
                    {"po_id": pid, **dict(row)}
                    for pid, row in sorted(self.purchase_orders.items())
                ]
            }

    def as_source_bridge(self) -> SourceBridge:
        return SourceBridge(
            actuate=self.actuate,
            observe=self.observe,
            allow_source_revert=False,
        )


class CoupledHrDirectoryLedger:
    """External HR/IM source-of-truth ledger for H2R actions in ``world_mode='coupled'``.

    Maintains independent Department/Employee/AuthorityMandate rows synced via
    ``actuate`` + verified via ``observe`` under ``HomomorphicSettlementAspect``.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.departments: dict[str, dict[str, Any]] = {}
        self.employees: dict[str, dict[str, Any]] = {}
        self.mandates: dict[str, dict[str, Any]] = {}
        self.actuation_log: list[dict[str, Any]] = []

    def mirror_from_runtime(self, runtime: OntologyRuntime, actor: Actor) -> None:
        with self._lock:
            for d in runtime.query_objects("Department", actor):
                self.departments[d.department_id] = d.source_properties()
            for e in runtime.query_objects("Employee", actor):
                self.employees[e.employee_id] = e.source_properties()
            for m in runtime.query_objects("AuthorityMandate", actor):
                self.mandates[m.mandate_id] = m.source_properties()

    def actuate(self, move: Mapping[str, Any]) -> None:
        action = str(move.get("action_type") or move.get("action") or "")
        params = dict(move.get("params") or {})
        diff = move.get("object_diff") or {}
        with self._lock:
            self.actuation_log.append(
                {"run_id": move.get("run_id"), "action": action, "params": params}
            )
            for ch in diff.get("object_changes", ()):
                otype = str(ch.get("object_type") or "")
                oid = str(ch.get("object_id") or "")
                after = ch.get("after")
                if not isinstance(after, dict):
                    continue
                if otype == "Department":
                    self.departments[oid] = dict(after)
                elif otype == "Employee":
                    self.employees[oid] = dict(after)
                elif otype == "AuthorityMandate":
                    self.mandates[oid] = dict(after)

    def observe(self, move: Mapping[str, Any] | None = None) -> dict[str, list[dict[str, Any]]]:
        with self._lock:
            return {
                "Department": [dict(v) for _, v in sorted(self.departments.items())],
                "Employee": [dict(v) for _, v in sorted(self.employees.items())],
                "AuthorityMandate": [dict(v) for _, v in sorted(self.mandates.items())],
            }

    def as_source_bridge(self) -> SourceBridge:
        return SourceBridge(
            actuate=self.actuate,
            observe=self.observe,
            allow_source_revert=False,
        )


def build_coupled_enterprise_bus(
    erp_ledger: CoupledProductionErpLedger,
    hr_ledger: CoupledHrDirectoryLedger,
) -> DeviceDriverRegistry:
    """Mount independent ERP P2P and IM/HR directory devices onto one ``DeviceDriverRegistry``."""
    registry = DeviceDriverRegistry()
    registry.mount(
        MountedDevice(
            device_id="erp-p2p-ledger",
            name="Production ERP P2P Ledger",
            kind="erp_ledger",
            endpoint="inproc://erp-p2p",
            bridge=erp_ledger.as_source_bridge(),
            owned_object_types=("P2pPurchaseOrder", "P2pGoodsReceipt", "P2pVendorBill"),
            handled_actions=(
                "confirm_p2p_order",
                "record_p2p_receipt",
                "post_p2p_bill",
                "resolve_p2p_dispute",
                "reconcile_p2p_bill",
                "record_p2p_payment",
            ),
            allow_source_revert=False,
        )
    )
    registry.mount(
        MountedDevice(
            device_id="im-hr-directory",
            name="Enterprise IM & HR Directory",
            kind="hr_directory",
            endpoint="inproc://im-hr",
            bridge=hr_ledger.as_source_bridge(),
            owned_object_types=("Department", "JobPosition", "Employee", "AuthorityMandate"),
            handled_actions=(
                "reparent_department",
                "assign_employee_position",
                "grant_authority_mandate",
                "offboard_employee",
            ),
            allow_source_revert=False,
        )
    )
    return registry


def make_http_card_dispatcher(
    webhook_url: str,
    *,
    timeout: float = 5.0,
) -> Callable[[str, dict[str, Any]], dict[str, Any]]:
    """Return a real HTTP POST card dispatcher targeting an IM webhook URL."""
    target = str(webhook_url).strip()

    def _dispatch(platform: str, card_payload: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(
            {"platform": platform, "card": card_payload},
            ensure_ascii=False,
        ).encode("utf-8")
        req = urllib.request.Request(
            target,
            data=body,
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return {
                "http_status": resp.status,
                "response": json.loads(raw) if raw else {},
            }

    return _dispatch


# ---------------------------------------------------------------------------
# Live HTTP Enterprise Closed-Loop Gateway (Stdlib ThreadingHTTPServer)
# ---------------------------------------------------------------------------
class EnterpriseClosedLoopGateway:
    """Production HTTP gateway connecting live IM org-sync, WorkCard callbacks, and SQL shell."""

    def __init__(
        self,
        *,
        runtime: OntologyRuntime,
        directory: OrgDirectory,
        policy: TieredAuthorityPolicy,
        role_mapping: Mapping[str, str],
        callback_secrets: Mapping[str, str],
        accounting_entity_id: str,
        h2r_sync_actor: Actor | None = None,
        wecom_client: WeComOrgApiClient | None = None,
        feishu_client: FeishuOrgApiClient | None = None,
        scope_tag_overrides: Mapping[str, str] | None = None,
        token_hashes: Mapping[str, str] | None = None,
        nonce_store_path: str | Path | None = None,
        card_dispatcher: Callable[[str, dict[str, Any]], Any] | None = None,
        on_settled: Callable[[dict[str, Any]], Any] | None = None,
        max_clock_skew_sec: int = 300,
    ) -> None:
        self.runtime = runtime
        self.directory = directory
        self.policy = policy
        self.role_mapping = dict(role_mapping)
        self.callback_secrets = {str(k).lower(): str(v) for k, v in callback_secrets.items()}
        self.accounting_entity_id = str(accounting_entity_id)
        self.h2r_sync_actor = h2r_sync_actor or Actor(
            actor_id="h2r-sync-bot", role="hr_director", clearance_tags={"*"}
        )
        self.wecom_client = wecom_client
        self.feishu_client = feishu_client
        self.scope_tag_overrides = dict(scope_tag_overrides or {})
        self.token_hashes = dict(token_hashes or {})
        self._lock = threading.RLock()
        self.bridge = CnOrgWorkCardBridge(
            runtime=runtime,
            directory=directory,
            policy=policy,
            max_clock_skew_sec=max_clock_skew_sec,
            nonce_store_path=nonce_store_path,
            card_dispatcher=card_dispatcher,
            on_settled=on_settled,
        )
        self.sql_shell = OntologySqlShell(runtime)

    def _authenticate_bearer(self, headers: Mapping[str, str]) -> Actor:
        resolver = self.directory.build_mcp_actor_resolver()
        return resolver(headers)

    def pull_org_directory(self, platform: str) -> dict[str, Any]:
        plat = platform.strip().lower()
        with self._lock:
            if plat == "wecom":
                if self.wecom_client is None:
                    raise ValueError("WeComOrgApiClient is not configured")
                diff = self.wecom_client.sync_into(
                    self.directory,
                    role_mapping=self.role_mapping,
                    scope_tag_overrides=self.scope_tag_overrides,
                    token_hashes=self.token_hashes,
                )
            elif plat == "feishu":
                if self.feishu_client is None:
                    raise ValueError("FeishuOrgApiClient is not configured")
                diff = self.feishu_client.sync_into(
                    self.directory,
                    role_mapping=self.role_mapping,
                    scope_tag_overrides=self.scope_tag_overrides,
                    token_hashes=self.token_hashes,
                )
            else:
                raise ValueError(f"unsupported org-pull platform {platform!r}")

            h2r = reconcile_org_directory_into_h2r(
                self.runtime,
                self.directory,
                accounting_entity_id=self.accounting_entity_id,
                actor=self.h2r_sync_actor,
            )
            return {
                "ok": True,
                "platform": plat,
                "org_diff": diff.model_dump(mode="json"),
                "h2r_reconciliation": h2r,
            }

    def handle_org_sync_webhook(
        self,
        platform: str,
        payload_bytes: bytes,
        headers: Mapping[str, str],
    ) -> dict[str, Any]:
        plat = platform.strip().lower()
        secret = self.callback_secrets.get(plat)
        if not secret:
            raise CallbackSecurityError(
                f"no callback secret configured for platform {plat!r}",
                code="CALLBACK_SECRET_MISSING",
            )
        hdrs = {str(k).lower(): str(v) for k, v in headers.items()}
        with self._lock:
            diff: OrgSyncDiff = self.bridge.handle_org_change_webhook(
                plat,
                payload_bytes,
                signature=hdrs.get("x-im-signature", ""),
                timestamp=hdrs.get("x-im-timestamp", ""),
                nonce=hdrs.get("x-im-nonce", ""),
                secret=secret,
                role_mapping=self.role_mapping,
                scope_tag_overrides=self.scope_tag_overrides,
                token_hashes=self.token_hashes,
            )
            h2r = reconcile_org_directory_into_h2r(
                self.runtime,
                self.directory,
                accounting_entity_id=self.accounting_entity_id,
                actor=self.h2r_sync_actor,
            )
            return {
                "ok": True,
                "platform": plat,
                "org_diff": diff.model_dump(mode="json"),
                "h2r_reconciliation": h2r,
            }

    def handle_governed_submit(
        self,
        body: Mapping[str, Any],
        headers: Mapping[str, str],
    ) -> dict[str, Any]:
        with self._lock:
            actor = self._authenticate_bearer(headers)
            res = self.bridge.submit_or_escalate_with_org_authority(
                requester_user_id=actor.actor_id,
                target_unit_id=str(body["target_unit_id"]),
                run_id=str(body["run_id"]),
                action=str(body["action"]),
                params=dict(body.get("params") or {}),
                target_object_type=str(body["target_object_type"]),
                target_object_id=str(body["target_object_id"]),
                amount=float(body["amount"]),
                card_id=body.get("card_id"),
                shadow_mode=bool(body.get("shadow_mode", False)),
                title=body.get("title"),
            )
            return {"ok": True, **res}

    def handle_card_callback_http(
        self,
        platform: str,
        payload_bytes: bytes,
        headers: Mapping[str, str],
    ) -> dict[str, Any]:
        plat = platform.strip().lower()
        secret = self.callback_secrets.get(plat)
        if not secret:
            raise CallbackSecurityError(
                f"no callback secret configured for platform {plat!r}",
                code="CALLBACK_SECRET_MISSING",
            )
        hdrs = {str(k).lower(): str(v) for k, v in headers.items()}
        with self._lock:
            res = self.bridge.handle_card_callback(
                plat,
                payload_bytes,
                signature=hdrs.get("x-im-signature", ""),
                timestamp=hdrs.get("x-im-timestamp", ""),
                nonce=hdrs.get("x-im-nonce", ""),
                secret=secret,
            )
            return {"ok": True, **res}

    def handle_sql_query(
        self,
        body: Mapping[str, Any],
        headers: Mapping[str, str],
    ) -> dict[str, Any]:
        with self._lock:
            actor = self._authenticate_bearer(headers)
            sql = str(body.get("sql") or "")
            max_rows = body.get("max_rows")
            res = self.sql_shell.query(
                sql,
                actor,
                max_rows=int(max_rows) if max_rows is not None else None,
            )
            return {"ok": True, **res.to_dict()}

    def org_status(self) -> dict[str, Any]:
        with self._lock:
            units = self.directory.list_units()
            members = self.directory.list_members()
            return {
                "ok": True,
                "world_mode": self.runtime.world_mode,
                "snapshot_version": self.directory.snapshot_version,
                "unit_count": len(units),
                "active_member_count": sum(1 for m in members if m.active),
                "inactive_member_count": sum(1 for m in members if not m.active),
                "sync_history_count": len(self.directory.sync_history()),
            }


@dataclass
class ClosedLoopServerHandle:
    server: ThreadingHTTPServer
    thread: threading.Thread
    host: str
    port: int
    gateway: EnterpriseClosedLoopGateway

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5.0)


def _make_gateway_handler(gateway: EnterpriseClosedLoopGateway) -> type[BaseHTTPRequestHandler]:
    class _GatewayHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # pragma: no cover
            return

        def _send_json(self, status: int, payload: Any) -> None:
            raw = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(int(status))
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _read_body(self) -> bytes:
            clen = int(self.headers.get("Content-Length") or "0")
            return self.rfile.read(clen) if clen > 0 else b""

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path in ("/health", "/api/org/status"):
                self._send_json(HTTPStatus.OK, gateway.org_status())
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"not found: {path}"})

        def do_POST(self) -> None:
            path = self.path.split("?", 1)[0]
            body_bytes = self._read_body()
            headers = {k: v for k, v in self.headers.items()}
            try:
                if path.startswith("/api/im/org-pull/"):
                    plat = path.split("/api/im/org-pull/", 1)[1].strip("/")
                    self._send_json(HTTPStatus.OK, gateway.pull_org_directory(plat))
                    return
                if path.startswith("/api/im/org-sync/"):
                    plat = path.split("/api/im/org-sync/", 1)[1].strip("/")
                    self._send_json(
                        HTTPStatus.OK,
                        gateway.handle_org_sync_webhook(plat, body_bytes, headers),
                    )
                    return
                if path.startswith("/api/im/callback/"):
                    plat = path.split("/api/im/callback/", 1)[1].strip("/")
                    self._send_json(
                        HTTPStatus.OK,
                        gateway.handle_card_callback_http(plat, body_bytes, headers),
                    )
                    return
                if path == "/api/actions/governed-submit":
                    payload = json.loads(body_bytes.decode("utf-8") or "{}")
                    self._send_json(
                        HTTPStatus.OK,
                        gateway.handle_governed_submit(payload, headers),
                    )
                    return
                if path == "/api/query/sql":
                    payload = json.loads(body_bytes.decode("utf-8") or "{}")
                    self._send_json(
                        HTTPStatus.OK,
                        gateway.handle_sql_query(payload, headers),
                    )
                    return
                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"not found: {path}"})
            except (CallbackSecurityError, OrgAuthorityError, PermissionDeniedError) as exc:
                self._send_json(
                    HTTPStatus.FORBIDDEN,
                    {
                        "ok": False,
                        "error_type": type(exc).__name__,
                        "code": getattr(exc, "code", "PERMISSION_DENIED"),
                        "message": str(exc),
                    },
                )
            except InvariantError as exc:
                self._send_json(
                    HTTPStatus.CONFLICT,
                    {
                        "ok": False,
                        "error_type": type(exc).__name__,
                        "code": getattr(exc, "code", "INVARIANT_ERROR"),
                        "message": str(exc),
                    },
                )
            except (KeyError, ValueError, json.JSONDecodeError) as exc:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {
                        "ok": False,
                        "error_type": type(exc).__name__,
                        "code": "BAD_REQUEST",
                        "message": str(exc),
                    },
                )
            except Exception as exc:  # pragma: no cover
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {
                        "ok": False,
                        "error_type": type(exc).__name__,
                        "code": "INTERNAL_ERROR",
                        "message": str(exc),
                    },
                )

    return _GatewayHandler


@contextmanager
def start_closed_loop_gateway(
    gateway: EnterpriseClosedLoopGateway,
    *,
    host: str = "127.0.0.1",
    port: int = 0,
) -> Iterator[ClosedLoopServerHandle]:
    """Start ``EnterpriseClosedLoopGateway`` on a background thread and shut down cleanly."""

    class _ReusableHTTPServer(ThreadingHTTPServer):
        allow_reuse_address = True

    srv = _ReusableHTTPServer((host, int(port)), _make_gateway_handler(gateway))
    bound_host, bound_port = srv.server_address[0], int(srv.server_address[1])
    thr = threading.Thread(target=srv.serve_forever, daemon=True)
    thr.start()
    handle = ClosedLoopServerHandle(
        server=srv,
        thread=thr,
        host=str(bound_host),
        port=bound_port,
        gateway=gateway,
    )
    try:
        yield handle
    finally:
        handle.close()
