"""WO-UI-P2: MDA `/builder` <-> Zero-Ontology `/app` Closed Loop Verification Suite.

Covers:
1. Static Zero Ontology Leakage across ``web/src/primitives/**``,
   ``web/src/shells/CustomerShell.tsx``, and ``web/src/shells/customer/**``.
2. Per-role AutonomyDial precedence + Emergency Halt circuit breaker (fail-closed
   zero write + ledger ``EMERGENCY_HALTED`` + recovery) + admin preservation.
3. P1 hardening: ``enabled_surfaces=("app",)`` pure customer mode sanitizes errors
   WITHOUT requiring ``X-Surface: app`` header and returns ``404 SURFACE_DISABLED``
   on ``/api/builder/feedback``.
4. Full MDA closed loop API + orthogonal JSONL ``GradientLedger``:
   - ``GET /api/app/work-queue/{id}/preview`` returns field-level diffs
   - Customer surface empty-reason reject returns ``400 REJECT_REASON_REQUIRED``
   - Reject with reason writes JSONL ``GradientLedger`` (reloads cleanly)
   - ``GET /api/builder/feedback`` & ``POST /api/builder/feedback/{id}/triage``
5. SQL-backed ``GET /api/app/roi-summary`` respecting Actor RLS + generic 0-vendor
   ``GET /api/app/work-queue/{id}/card-payload`` (default & custom renderer).
6. Headless Chromium Playwright E2E closed loop across ``/app/workforce``,
   ``/app/inbox``, ``/builder/feedback``, and ``/app/roi`` with 0 console/page/HTTP errors.
"""

from __future__ import annotations

from pathlib import Path
import re
import sys
from typing import ClassVar

from fastapi.testclient import TestClient
from pydantic import BaseModel
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from examples.enterprise_console_app import build_console_service
from open_ontology import Actor, ObjectType, OntologyRuntime, OntologySpec
from open_ontology.autonomy import (
    ActionAutonomyRule,
    AutonomyPolicy,
)
from open_ontology.console_server import (
    ConsoleService,
    DemoActorProfile,
    WorkQueueBinding,
    create_console_app,
    start_console_server,
)
from open_ontology.console_surfaces import GradientLedger, SURFACE_DISABLED
from tests.test_three_interfaces_phase1 import (
    _assert_customer_text_clean,
    _collect_m1_distinctive_tokens,
    _scan_text_for_leakage,
)


# ---------------------------------------------------------------------------
# 1. Zero Ontology Leakage Static Gate (including web/src/shells/customer/)
# ---------------------------------------------------------------------------
def test_zero_ontology_leakage_phase2_customer_modules() -> None:
    m1_tokens = _collect_m1_distinctive_tokens()
    m1_re = re.compile(
        r"(?<![A-Za-z0-9_])(" + "|".join(re.escape(t) for t in m1_tokens) + r")(?![A-Za-z0-9_])"
    )
    customer_sub = ROOT / "web" / "src" / "shells" / "customer"
    sub_files = sorted(p for p in customer_sub.rglob("*") if p.is_file() and p.suffix in (".ts", ".tsx"))
    assert len(sub_files) >= 3

    targets = [
        *sorted(
            p
            for p in (ROOT / "web" / "src" / "primitives").rglob("*")
            if p.is_file() and p.suffix in (".ts", ".tsx")
        ),
        ROOT / "web" / "src" / "shells" / "CustomerShell.tsx",
        *sub_files,
    ]
    for path in targets:
        leaks = _scan_text_for_leakage(path.read_text(encoding="utf-8"), m1_re)
        assert leaks == {"tech": [], "m1": [], "vendor": []}, (
            f"Zero Ontology Leakage violated in {path.relative_to(ROOT)}: {leaks}"
        )


# ---------------------------------------------------------------------------
# 2. Per-Role Autonomy Dial & Emergency Halt Circuit Breaker
# ---------------------------------------------------------------------------
def test_per_role_autonomy_precedence_and_emergency_halt_fail_closed() -> None:
    svc = build_console_service(mode="standalone", demo_actor_switch=True)
    try:
        ctrl = svc.autonomy_controller
        cfo = svc._demo_profiles["act-cfo"].to_actor(svc.org_directory)
        north_pm = svc._demo_profiles["act-north-pm"].to_actor(svc.org_directory)

        # Configure distinct per-role rule precedence
        policy = AutonomyPolicy(
            default_mode="COPILOT_ESCALATE",
            rules=(
                ActionAutonomyRule(action="*", mode="COPILOT_ESCALATE"),
                ActionAutonomyRule(action="*", actor_role="finance_director", mode="SHADOW"),
                ActionAutonomyRule(
                    action="post_journal_entry",
                    actor_role="finance_director",
                    mode="AUTO_UNDER_CEILING",
                    max_value=1_000_000.0,
                ),
            ),
        )
        ctrl.policy = policy
        assert ctrl.policy.resolve("post_journal_entry", cfo.role).mode == "AUTO_UNDER_CEILING"
        assert ctrl.policy.resolve("other_op", cfo.role).mode == "SHADOW"
        assert ctrl.policy.resolve("post_journal_entry", north_pm.role).mode == "COPILOT_ESCALATE"

        # Reset to standard wildcard policy before testing /api/app/workforce/policy dial
        ctrl.policy = AutonomyPolicy(
            default_mode="AUTO_UNDER_CEILING",
            rules=(ActionAutonomyRule(action="*", mode="AUTO_UNDER_CEILING", max_value=500_000.0),),
        )

        # Test runtime halt fail-closed zero-write + EMERGENCY_HALTED ledger entry
        client = TestClient(create_console_app(svc))
        fp_before = svc.runtime.state_fingerprint()

        res_halt = client.post(
            "/api/app/workforce/policy",
            headers={"X-Actor-Id": "act-cfo"},
            json={"emergency_halt": True, "halt_reason": "季度盘点紧急熔断"},
        )
        assert res_halt.status_code == 200
        assert res_halt.json()["emergency_halt"] is True

        blocked = client.post(
            "/api/actions/submit",
            headers={"X-Actor-Id": "act-cfo", "X-Surface": "app"},
            json={"action": "post_journal_entry", "params": {"entry_id": "JE-TECH-50K"}},
        )
        assert blocked.status_code == 200
        bj = blocked.json()
        assert bj["ok"] is False
        assert bj["committed"] is False
        assert bj["outcome"] == "EMERGENCY_HALTED"
        assert bj["error_code"] == "EMERGENCY_HALTED"
        assert svc.runtime.state_fingerprint() == fp_before
        assert any(e.outcome == "EMERGENCY_HALTED" for e in ctrl.ledger)

        # Updating rules via admin preserves emergency_halt
        r_admin = client.put(
            "/api/admin/autonomy",
            headers={"X-Actor-Id": "act-cfo"},
            json={"default_mode": "AUTO_UNDER_CEILING", "max_value": 50000},
        )
        assert r_admin.status_code == 200
        assert ctrl.policy.emergency_halt is True

        # Unhalt global + halt single role -> only that role blocked
        client.post(
            "/api/app/workforce/policy",
            headers={"X-Actor-Id": "act-cfo"},
            json={"emergency_halt": False, "role": "finance_director", "halted": True},
        )
        role_blocked = ctrl.execute(
            svc.runtime,
            cfo,
            "RUN-ROLE-HALT",
            "post_journal_entry",
            {"entry_id": "JE-TECH-50K"},
        )
        assert role_blocked.outcome == "EMERGENCY_HALTED"
        assert svc.runtime.state_fingerprint() == fp_before

        # Unhalt role & dial back to SHADOW -> verify normal simulation executes without error
        client.post(
            "/api/app/workforce/policy",
            headers={"X-Actor-Id": "act-cfo"},
            json={
                "role": "finance_director",
                "halted": False,
                "mode": "SHADOW",
            },
        )
        res_shadow = client.post(
            "/api/actions/submit",
            headers={"X-Actor-Id": "act-cfo", "X-Surface": "app"},
            json={"action": "post_journal_entry", "params": {"entry_id": "JE-TECH-50K"}},
        )
        assert res_shadow.status_code == 200
        assert res_shadow.json()["outcome"] == "SHADOW_RECORDED"
        assert svc.runtime.state_fingerprint() == fp_before

        # Non-admin role cannot alter workforce policy
        denied = client.post(
            "/api/app/workforce/policy",
            headers={"X-Actor-Id": "act-wh"},
            json={"emergency_halt": True},
        )
        assert denied.status_code == 403
    finally:
        svc.close()


# ---------------------------------------------------------------------------
# 3. P1 Hardening: Pure Customer Deployment (`enabled_surfaces=("app",)`)
# ---------------------------------------------------------------------------
def test_pure_customer_mode_sanitizes_without_header_and_blocks_builder_feedback() -> None:
    svc = build_console_service(mode="standalone", demo_actor_switch=True)
    try:
        app = create_console_app(svc, enabled_surfaces=("app",))
        client = TestClient(app)

        # NO X-Surface header sent! Pure ("app",) deployment MUST still sanitize
        r_missing = client.get("/api/objects/P2pPurchaseOrder/PO-MISSING-999")
        assert r_missing.status_code == 404
        j_missing = r_missing.json()
        for forbidden in ("P2pPurchaseOrder", "PO-MISSING-999", "ObjectNotFound"):
            assert forbidden not in j_missing["message"]
            assert forbidden not in j_missing["error"]

        # Rejecting WorkCard without note MUST return 400 REJECT_REASON_REQUIRED even without header
        r_empty_reject = client.post(
            "/api/work-queue/WC-JE-BONUS-50K/resolve",
            headers={"X-Actor-Id": "act-cfo"},
            json={"decision": "reject", "note": "   "},
        )
        assert r_empty_reject.status_code == 400
        j_empty = r_empty_reject.json()
        assert j_empty["error_code"] == "REJECT_REASON_REQUIRED"
        assert "WorkCard" not in j_empty["message"]

        # Builder feedback endpoints MUST be physically unavailable (404 SURFACE_DISABLED)
        r_fb = client.get("/api/builder/feedback")
        assert r_fb.status_code == 404
        assert r_fb.json()["error_code"] == SURFACE_DISABLED
    finally:
        svc.close()


# ---------------------------------------------------------------------------
# 4. MDA Closed Loop API + JSONL GradientLedger Persistence
# ---------------------------------------------------------------------------
def test_mda_feedback_closed_loop_jsonl_persistence_and_triage(tmp_path: Path) -> None:
    ledger_file = tmp_path / "gradient_feedback.jsonl"
    base_svc = build_console_service(mode="standalone", demo_actor_switch=True)
    svc = ConsoleService(
        base_svc.runtime,
        default_actor=base_svc.default_actor,
        org_directory=base_svc.org_directory,
        autonomy_controller=base_svc.autonomy_controller,
        demo_actors=list(base_svc._demo_profiles.values()),
        demo_actor_switch=True,
        work_queue_binding=base_svc.work_queue_binding,
        gradient_ledger_path=ledger_file,
    )
    try:
        client = TestClient(create_console_app(svc))
        cfo_app = {"X-Actor-Id": "act-cfo", "X-Surface": "app"}

        # 1) Preview shows real field-level delta before approval
        r_prev = client.get("/api/app/work-queue/WC-JE-BONUS-50K/preview", headers=cfo_app)
        assert r_prev.status_code == 200
        j_prev = r_prev.json()
        assert j_prev["ok"] is True
        assert j_prev["valid"] is True
        assert len(j_prev["changes"]) >= 1
        assert any(
            d["field"] == "status" and d["after"] == "posted"
            for ch in j_prev["changes"]
            for d in ch.get("field_deltas", [])
        )

        # 2) Customer empty reject is blocked
        r_bad = client.post(
            "/api/work-queue/WC-JE-BONUS-50K/resolve",
            headers=cfo_app,
            json={"decision": "reject", "note": ""},
        )
        assert r_bad.status_code == 400
        assert r_bad.json()["error_code"] == "REJECT_REASON_REQUIRED"

        # 3) Customer reject with reason succeeds + persists JSONL GradientLedger
        reason_text = "缺少模具校准第三方验收单，暂缓入账"
        r_rej = client.post(
            "/api/work-queue/WC-JE-BONUS-50K/resolve",
            headers=cfo_app,
            json={"decision": "reject", "note": reason_text},
        )
        assert r_rej.status_code == 200
        j_rej = r_rej.json()
        assert j_rej["ok"] is True
        entry_id = j_rej["gradient_entry_id"]
        assert entry_id.startswith("GRD-")
        assert ledger_file.is_file()

        # Reloading GradientLedger from disk recovers exact entry & diff snapshot
        reloaded = GradientLedger(path=ledger_file)
        entries = reloaded.list_entries()
        assert len(entries) == 1
        assert entries[0].entry_id == entry_id
        assert entries[0].reason == reason_text
        assert len(entries[0].diff_summary) >= 1

        # 4) Builder lists feedback and triages to ADOPTED_FOR_M1
        r_list = client.get("/api/builder/feedback", headers={"X-Actor-Id": "act-cfo"})
        assert r_list.status_code == 200
        j_list = r_list.json()
        assert j_list["summary"]["open_count"] == 1
        assert j_list["items"][0]["entry_id"] == entry_id

        r_triage = client.post(
            f"/api/builder/feedback/{entry_id}/triage",
            headers={"X-Actor-Id": "act-cfo"},
            json={"status": "ADOPTED_FOR_M1", "note": "将在下一版补充验收附件不变量"},
        )
        assert r_triage.status_code == 200
        assert r_triage.json()["item"]["triage_status"] == "ADOPTED_FOR_M1"

        # Reload again from JSONL to verify triage persisted atomically
        reloaded_after = GradientLedger(path=ledger_file)
        assert reloaded_after.list_entries()[0].triage_status == "ADOPTED_FOR_M1"
    finally:
        svc.close()


# ---------------------------------------------------------------------------
# 5. SQL-Backed ROI Summary (RLS) & Pure M2 Card Payload
# ---------------------------------------------------------------------------
def test_sql_roi_summary_respects_rls_and_generic_card_payload() -> None:
    custom_called: list[dict[str, object]] = []

    def _custom_renderer(item_ctx, changes):
        custom_called.append({"id": item_ctx.get("item_id"), "n": len(changes)})
        return {"custom_vendor": "demo", "item_id": item_ctx.get("item_id"), "change_count": len(changes)}

    svc = build_console_service(mode="standalone", demo_actor_switch=True)
    try:
        m1_tokens = _collect_m1_distinctive_tokens()
        m1_re = re.compile(
            r"(?<![A-Za-z0-9_])(" + "|".join(re.escape(t) for t in m1_tokens) + r")(?![A-Za-z0-9_])"
        )
        client = TestClient(create_console_app(svc))

        # ROI RLS: CFO sees all plants + GL; north plant manager sees plant_north scope only
        r_cfo = client.get("/api/app/roi-summary", headers={"X-Actor-Id": "act-cfo"})
        r_north = client.get("/api/app/roi-summary", headers={"X-Actor-Id": "act-north-pm"})
        assert r_cfo.status_code == 200
        assert r_north.status_code == 200
        j_cfo = r_cfo.json()
        j_north = r_north.json()
        assert j_cfo["sql_queries_executed"] > 0
        assert j_north["sql_queries_executed"] > 0
        assert j_cfo["summary"]["total_visible_records"] > j_north["summary"]["total_visible_records"]

        # Default card payload is 0 vendor & 0 M1 ontology tokens
        r_card = client.get(
            "/api/app/work-queue/WC-JE-BONUS-50K/card-payload",
            headers={"X-Actor-Id": "act-cfo"},
        )
        assert r_card.status_code == 200
        card = r_card.json()["card"]
        assert card["schema_version"] == "1.0"
        _assert_customer_text_clean(str(card), m1_re, label="default card-payload")

        # Pluggable card_renderer hook delegates cleanly
        svc.card_renderer = _custom_renderer
        r_custom = client.get(
            "/api/app/work-queue/WC-JE-BONUS-50K/card-payload",
            headers={"X-Actor-Id": "act-cfo"},
        )
        assert r_custom.status_code == 200
        assert r_custom.json()["card"]["custom_vendor"] == "demo"
        assert len(custom_called) == 1
    finally:
        svc.close()


# ---------------------------------------------------------------------------
# 5b. Security Audit Regressions: Preview RBAC/Masking & Honest ROI Metrics
# ---------------------------------------------------------------------------
def test_preview_blocks_privilege_escalation_and_masks_sensitive_fields(tmp_path: Path) -> None:
    # A) Non-assignee / non-admin cannot escalate into assignee_role when previewing
    ent_svc = build_console_service(mode="standalone", demo_actor_switch=True)
    try:
        client = TestClient(create_console_app(ent_svc))
        # WC-PO-101-DISP belongs to plant_north (visible to act-north-pm / plant_manager)
        # but requested_action resolve_p2p_dispute is assigned to procurement_manager.
        r_prev = client.get(
            "/api/app/work-queue/WC-PO-101-DISP/preview",
            headers={"X-Actor-Id": "act-north-pm"},
        )
        assert r_prev.status_code == 200
        j_prev = r_prev.json()
        assert j_prev["valid"] is False
        assert j_prev["changes"] == []
        assert j_prev["error_code"] == "PERMISSION_DENIED"

        r_card = client.get(
            "/api/app/work-queue/WC-PO-101-DISP/card-payload",
            headers={"X-Actor-Id": "act-north-pm"},
        )
        assert r_card.status_code == 200
        assert r_card.json()["card"]["body"]["diff_changes"] == []
    finally:
        ent_svc.close()

    # B) __masked_fields__ and _SENSITIVE_FIELDS are redacted per actor.role in preview,
    #    card-payload, cache, and persisted GradientLedger JSONL
    spec = OntologySpec()
    spec.role("hr_assistant", "HR assistant")
    spec.role("finance_director", "Finance director")
    spec.role("admin", "Admin")

    @spec.object_type
    class CompRecord(ObjectType):
        __primary_key__: ClassVar[str] = "case_id"
        __title__: ClassVar[str] = "employee_name"
        __owned__: ClassVar[bool] = True
        __masked_fields__: ClassVar[dict[str, tuple[str, ...]]] = {
            "compensation_cents": ("finance_director",)
        }

        case_id: str
        employee_name: str
        compensation_cents: int
        password: str
        status: str = "OPEN"

    @spec.object_type
    class CaseTask(ObjectType):
        __primary_key__: ClassVar[str] = "card_id"
        __owned__: ClassVar[bool] = True

        card_id: str
        card_kind: str = "APPROVAL"
        target_object_type: str = "CompRecord"
        target_object_id: str = "SC-1"
        requested_action: str = "apply_comp"
        requested_params_json: str = '{"case_id": "SC-1", "compensation_cents": 350000}'
        requester_actor_id: str = "act-req"
        assignee_role: str = "hr_assistant"
        status: str = "OPEN"

    class ApplyCompParams(BaseModel):
        case_id: str
        compensation_cents: int

    class TaskNoteParams(BaseModel):
        card_id: str
        resolution_note: str = ""

    @spec.edit_function("apply_comp", ApplyCompParams, touched_object_types=("CompRecord",))
    def apply_comp(ctx, params: ApplyCompParams) -> None:
        rec = ctx.require(CompRecord, params.case_id)
        ctx.modify(
            rec,
            compensation_cents=params.compensation_cents,
            password="next-secret-password",
            status="APPLIED",
        )

    @spec.edit_function("accept_task", TaskNoteParams, touched_object_types=("CaseTask",))
    def accept_task(ctx, params: TaskNoteParams) -> None:
        task = ctx.require(CaseTask, params.card_id)
        ctx.modify(task, status="COMPLETED")

    @spec.edit_function("decline_task", TaskNoteParams, touched_object_types=("CaseTask",))
    def decline_task(ctx, params: TaskNoteParams) -> None:
        task = ctx.require(CaseTask, params.card_id)
        ctx.modify(task, status="REJECTED")

    spec.declare_action(
        "apply_comp",
        edit_function="apply_comp",
        allowed_roles=("hr_assistant", "finance_director", "admin"),
        affects_source=False,
    )
    spec.declare_action(
        "accept_task",
        edit_function="accept_task",
        allowed_roles=("hr_assistant", "finance_director", "admin"),
        affects_source=False,
    )
    spec.declare_action(
        "decline_task",
        edit_function="decline_task",
        allowed_roles=("hr_assistant", "finance_director", "admin"),
        affects_source=False,
    )

    rt = OntologyRuntime(spec, db_path=":memory:")
    admin = Actor(actor_id="sys-admin", role="admin", clearance_tags={"*"})
    rt.put_object(
        CompRecord(
            case_id="SC-1",
            employee_name="张三",
            compensation_cents=123456,
            password="init-secret-password",
        ),
        actor=admin,
    )
    rt.put_object(CaseTask(card_id="CT-1"), actor=admin)

    ledger_path = tmp_path / "masked_preview_ledger.jsonl"
    svc = ConsoleService(
        rt,
        demo_actor_switch=True,
        demo_actors=[
            DemoActorProfile(
                actor_id="act-hr",
                display_name="HR助理",
                role="hr_assistant",
                clearance_tags=("*",),
            ),
            DemoActorProfile(
                actor_id="act-fd",
                display_name="财务总监",
                role="finance_director",
                clearance_tags=("*",),
            ),
        ],
        work_queue_binding=WorkQueueBinding(
            object_type="CaseTask",
            accept_op="accept_task",
            decline_op="decline_task",
        ),
        gradient_ledger_path=ledger_path,
    )
    try:
        client = TestClient(create_console_app(svc))

        # Unauthorized role for compensation_cents: sees valid diff, but masked values only
        r_hr = client.get("/api/app/work-queue/CT-1/preview", headers={"X-Actor-Id": "act-hr"})
        assert r_hr.status_code == 200
        hr_json = r_hr.json()
        assert hr_json["valid"] is True
        hr_text = str(hr_json)
        for secret in ("123456", "350000", "init-secret-password", "next-secret-password"):
            assert secret not in hr_text

        comp_ch = hr_json["changes"][0]
        assert comp_ch["before"]["compensation_cents"] == "***"
        assert comp_ch["after"]["compensation_cents"] == "***"
        assert comp_ch["before"]["password"] == "***"
        assert comp_ch["after"]["password"] == "***"
        deltas_by_field = {d["field"]: d for d in comp_ch["field_deltas"]}
        assert deltas_by_field["compensation_cents"]["before"] == "***"
        assert deltas_by_field["compensation_cents"]["after"] == "***"
        assert deltas_by_field["password"]["before"] == "***"
        assert deltas_by_field["password"]["after"] == "***"
        assert deltas_by_field["status"]["after"] == "APPLIED"

        r_hr_card = client.get(
            "/api/app/work-queue/CT-1/card-payload",
            headers={"X-Actor-Id": "act-hr"},
        )
        assert r_hr_card.status_code == 200
        for secret in ("123456", "350000", "init-secret-password", "next-secret-password"):
            assert secret not in str(r_hr_card.json())

        # Same state_fingerprint, authorized role for compensation_cents still gets plaintext
        # (proves preview cache is keyed per role while still masking _SENSITIVE_FIELDS)
        r_fd = client.get("/api/app/work-queue/CT-1/preview", headers={"X-Actor-Id": "act-fd"})
        assert r_fd.status_code == 200
        fd_ch = r_fd.json()["changes"][0]
        assert fd_ch["before"]["compensation_cents"] == 123456
        assert fd_ch["after"]["compensation_cents"] == 350000
        assert fd_ch["before"]["password"] == "***"
        assert fd_ch["after"]["password"] == "***"

        # Customer reject by hr_assistant persists ONLY masked diff_summary to disk JSONL
        r_rej = client.post(
            "/api/work-queue/CT-1/resolve",
            headers={"X-Actor-Id": "act-hr", "X-Surface": "app"},
            json={"decision": "reject", "note": "调薪审批依据不足"},
        )
        assert r_rej.status_code == 200
        disk_blob = ledger_path.read_text(encoding="utf-8")
        assert "***" in disk_blob
        for secret in ("123456", "350000", "init-secret-password", "next-secret-password"):
            assert secret not in disk_blob
    finally:
        svc.close()


def test_roi_summary_honest_zero_auto_committed() -> None:
    svc = build_console_service(mode="standalone", demo_actor_switch=True)
    try:
        client = TestClient(create_console_app(svc))

        # Perform human work-card approval (recorded in runtime runs, NOT autonomy AUTO_COMMITTED)
        r_approve = client.post(
            "/api/work-queue/WC-JE-BONUS-50K/resolve",
            headers={"X-Actor-Id": "act-cfo", "X-Surface": "app"},
            json={"decision": "approve", "note": "财务总监人工核准"},
        )
        assert r_approve.status_code == 200

        r_roi = client.get("/api/app/roi-summary", headers={"X-Actor-Id": "act-cfo"})
        assert r_roi.status_code == 200
        summary = r_roi.json()["summary"]
        assert summary["committed_count"] >= 1
        assert summary["auto_committed_count"] == 0
    finally:
        svc.close()


# ---------------------------------------------------------------------------
# 6. Headless Chromium Playwright E2E Closed Loop
# ---------------------------------------------------------------------------
def test_playwright_phase2_mda_closed_loop(tmp_path: Path) -> None:
    pw = pytest.importorskip("playwright.sync_api")

    m1_tokens = _collect_m1_distinctive_tokens()
    m1_re = re.compile(
        r"(?<![A-Za-z0-9_])(" + "|".join(re.escape(t) for t in m1_tokens) + r")(?![A-Za-z0-9_])"
    )

    svc = build_console_service(mode="standalone", demo_actor_switch=True)
    svc.gradient_ledger = GradientLedger(path=tmp_path / "e2e_gradient.jsonl")
    handle = start_console_server(svc, port=0)
    try:
        with pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()

            console_errors: list[str] = []
            page_errors: list[str] = []
            failed_requests: list[str] = []
            bad_responses: list[str] = []

            page.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            page.on(
                "requestfailed",
                lambda req: failed_requests.append(f"{req.method} {req.url}"),
            )
            page.on(
                "response",
                lambda resp: bad_responses.append(f"{resp.status} {resp.url}")
                if resp.status >= 400
                else None,
            )

            # 1) /app/workforce: toggle Emergency Halt ON -> OFF + dial role mode
            page.goto(f"{handle.base_url}/app/workforce", wait_until="networkidle")
            page.wait_for_selector('[data-testid="emergency-halt-banner"]')
            with page.expect_response(lambda r: "/api/tbox" in r.url and r.status == 200):
                page.click('[data-testid="emergency-halt-toggle-btn"]')
            page.wait_for_function(
                "() => document.querySelector('[data-testid=\"emergency-halt-banner\"]')?.textContent?.includes('已触发全局急停熔断')"
            )
            page.wait_for_load_state("networkidle")
            with page.expect_response(lambda r: "/api/tbox" in r.url and r.status == 200):
                page.click('[data-testid="emergency-halt-toggle-btn"]')
            page.wait_for_function(
                "() => document.querySelector('[data-testid=\"emergency-halt-banner\"]')?.textContent?.includes('全岗位规则护栏生效中')"
            )
            page.wait_for_load_state("networkidle")
            with page.expect_response(lambda r: "/api/tbox" in r.url and r.status == 200):
                page.click('[data-testid="role-mode-finance_director-SHADOW"]')
            page.wait_for_timeout(150)
            page.wait_for_load_state("networkidle")
            _assert_customer_text_clean(page.inner_text("body"), m1_re, label="E2E /app/workforce")

            # 2) /app/inbox: verify diff preview + empty reject blocked locally + reject with reason
            page.click('[data-testid="app-nav-inbox"]')
            page.wait_for_selector('[data-testid="workcard-preview-WC-JE-BONUS-50K"]')
            page.wait_for_function(
                "() => document.querySelector('[data-testid=\"workcard-preview-WC-JE-BONUS-50K\"]')?.textContent?.includes('过账')"
            )
            page.wait_for_load_state("networkidle")
            _assert_customer_text_clean(page.inner_text("body"), m1_re, label="E2E /app/inbox")

            # Clicking reject without reason displays client-side guidance without 4xx network noise
            page.click('[data-testid="reject-WC-JE-BONUS-50K"]')
            page.wait_for_selector('[data-testid="workcard-error-WC-JE-BONUS-50K"]')

            # Fill reject reason & submit -> resolves work card + records GradientLedger
            reject_note = "缺少模具验收单附件，暂缓入账"
            page.fill('[data-testid="note-WC-JE-BONUS-50K"]', reject_note)
            with page.expect_response(lambda r: "/api/tbox" in r.url and r.status == 200):
                page.click('[data-testid="reject-WC-JE-BONUS-50K"]')
            page.wait_for_function(
                "() => !document.querySelector('[data-testid=\"workcard-WC-JE-BONUS-50K\"]')"
            )
            page.wait_for_timeout(150)
            page.wait_for_load_state("networkidle")

            # 3) /builder/feedback: inspect rejected feedback & triage to ADOPTED_FOR_M1
            page.goto(f"{handle.base_url}/builder/feedback", wait_until="networkidle")
            page.wait_for_selector('[data-testid="builder-feedback-page"]')
            page.wait_for_function(
                "() => document.body.innerText.includes('缺少模具验收单附件，暂缓入账')"
            )
            adopt_btn = page.locator('[data-testid^="triage-adopt-"]').first
            adopt_btn.click()
            page.wait_for_function(
                "() => document.body.innerText.includes('ADOPTED_FOR_M1')"
            )
            page.wait_for_load_state("networkidle")

            # 4) /app/roi: SQL-backed ROI renders cleanly without ontology terms
            page.goto(f"{handle.base_url}/app/roi", wait_until="networkidle")
            page.wait_for_selector('[data-testid="roi-total-records"]')
            page.wait_for_load_state("networkidle")
            _assert_customer_text_clean(page.inner_text("body"), m1_re, label="E2E /app/roi")

            assert console_errors == []
            assert page_errors == []
            assert failed_requests == []
            assert bad_responses == []
            browser.close()
    finally:
        handle.stop()
