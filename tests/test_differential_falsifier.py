"""Phase C (WO-08) 波普尔差分证伪器验收测试（Code-First 直连 OntologySpec 版）。

覆盖：
1. 红测 1（枚举双向映射错位）：错误 ``enum_map`` 导致物理 SQLite 写入/回读漂移，被 ``DifferentialFalsifier``
   100% 捕获 ``DIFFERENTIAL_STATE_MISMATCH`` 判 ``FALSIFIED``；修复映射后达 ``CORROBORATED``；
2. 红测 2（外键前缀错位）：错位 ``foreign_key_id`` 前缀导致失配，100% 判 ``FALSIFIED``；修复后达 ``CORROBORATED``；
3. 红测 3（漏掉客户风控 Python Overlay）：漏掉高优工单阻断 / 超 100k ``APPROVAL_REQUIRED_HIGH_VALUE_LOSS``
   覆层，红队对抗轨 100% 捕获 ``ADVERSARIAL_ESCAPE`` 判 ``FALSIFIED``；用 ``OverlayBuilder`` 补全后达 ``CORROBORATED``；
4. 红测 4（反伪安全红测 · 覆盖率不足硬拒）：只跑 1 条简单正常路径重复 10 次（0 报错、0 差分），仍因
   ``INSUFFICIENT_COVERAGE`` 硬判 ``FALSIFIED``；
5. 双实库端到端验收：真实 ``BottleCRM`` 临时副本与 Device B 异构 SQLite 均达 ``CORROBORATED``
   （源库 ``vendor_crm/bottlecrm.sqlite3`` SHA-256 零修改）。
"""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

import pytest

from examples.std_crm_ontology import spec as std_crm_spec
from open_ontology import Actor, InvariantError, OntologySpec, SourceBridge
from open_ontology.design import DeclarativeSQLiteDriverBridge, scout_readonly_sqlite_profile
from open_ontology.induction import (
    ActionExecutionBinding,
    AdapterMappingSpec,
    AdversarialProbe,
    DifferentialFalsifier,
    EntityMappingSpec,
    FalsificationCase,
    FieldTransformSpec,
    project_external_phenomenon,
)
from open_ontology.overlay import OverlayBuilder

REPO_ROOT = Path(__file__).resolve().parents[1]
BOTTLECRM_SQLITE_PATH = REPO_ROOT / "vendor_crm" / "bottlecrm.sqlite3"
CRM_SALES_ACTOR = Actor(actor_id="sales:rep-01", role="sales_rep")


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _apply_crm_customer_risk_overlay(base_spec: OntologySpec) -> OntologySpec:
    ov = OverlayBuilder(base_spec, overlay_id="crm_risk_guard_overlay")
    ov.extend_object("CrmAccount", fields={"x_vip_tier": (str, "STANDARD")}, owned_fields=("x_vip_tier",))

    def _guard_open_high_ticket_win(ctx: Any, params: Any) -> None:
        deal = ctx.require("CrmDeal", params.deal_id)
        ticket_cls = ctx.spec.get_object_type("CrmTicket")
        for tk in ctx.query(ticket_cls):
            if (
                str(tk.account) == str(deal.account)
                and tk.priority in ("HIGH", "URGENT")
                and tk.status in ("OPEN", "IN_PROGRESS")
            ):
                raise InvariantError(
                    f"Open {tk.priority} CrmTicket {tk.ticket_id} blocks win_crm_deal",
                    code="OPEN_CRITICAL_TICKET_BLOCKS_WIN",
                )

    def _guard_high_value_loss_steward(ctx: Any, params: Any) -> None:
        deal = ctx.require("CrmDeal", params.deal_id)
        if float(deal.amount) > 100_000.0 and ctx.actor.role not in ("steward", "sales_manager", "admin"):
            raise InvariantError(
                f"Losing deal {deal.deal_id} ({deal.amount}) > 100k requires steward/manager approval",
                code="APPROVAL_REQUIRED_HIGH_VALUE_LOSS",
            )

    ov.add_precondition("win_crm_deal", _guard_open_high_ticket_win)
    ov.add_precondition("lose_crm_deal", _guard_high_value_loss_steward)
    return ov.build()


def _build_device_b_heterogeneous_sqlite(db_path: Path) -> None:
    """Create a heterogeneous Device B SQLite DB with non-standard column/enum names & CHECK constraints."""
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE client_org (
                client_pk INTEGER PRIMARY KEY,
                org_title TEXT NOT NULL,
                iso_country TEXT NOT NULL DEFAULT 'CN',
                sector_code TEXT NOT NULL DEFAULT 'MFG'
            );
            CREATE TABLE biz_pipeline (
                pipe_pk INTEGER PRIMARY KEY,
                subject_line TEXT NOT NULL,
                client_fk INTEGER NOT NULL REFERENCES client_org(client_pk),
                deal_val REAL NOT NULL,
                phase_code TEXT NOT NULL CHECK (
                    phase_code IN ('phase_qual', 'phase_proposal', 'phase_negotiate', 'phase_won', 'phase_lost')
                )
            );
            CREATE TABLE service_issue (
                issue_pk INTEGER PRIMARY KEY,
                issue_title TEXT NOT NULL,
                client_fk INTEGER NOT NULL REFERENCES client_org(client_pk),
                sev_code TEXT NOT NULL CHECK (sev_code IN ('sev_low', 'sev_med', 'sev_high', 'sev_urgent')),
                state_code TEXT NOT NULL CHECK (state_code IN ('st_open', 'st_wip', 'st_done', 'st_closed'))
            );
            INSERT INTO client_org VALUES
                (101, '华北精密制造', 'CN', 'AUTO'),
                (102, '江南装备科技', 'CN', 'ROBOTICS'),
                (103, '南星医疗器械', 'CN', 'MEDICAL');
            INSERT INTO biz_pipeline VALUES
                (201, '产线改造项目', 101, 45000.0, 'phase_negotiate'),
                (202, '年度备件协议', 102, 18000.0, 'phase_proposal'),
                (203, '整厂自动化升级', 103, 250000.0, 'phase_qual');
            INSERT INTO service_issue VALUES
                (301, '伺服报警未消除', 101, 'sev_high', 'st_open'),
                (302, '文档版本咨询', 102, 'sev_low', 'st_wip'),
                (303, '紧急停线支持', 103, 'sev_urgent', 'st_open');
            """
        )
        conn.commit()
    finally:
        conn.close()


def _build_device_a_bottlecrm_mapping() -> AdapterMappingSpec:
    return AdapterMappingSpec(
        mapping_id="bottlecrm_device_a",
        source_kind="sqlite_bottlecrm",
        entity_mappings=[
            EntityMappingSpec(
                source_table="accounts",
                target_object_type="BusinessParty",
                id_transform=FieldTransformSpec(target_field="party_id", source_field="id", kind="id_prefix", prefix="PTY-"),
                field_transforms=[
                    FieldTransformSpec(target_field="legal_name", source_field="name", kind="direct", default=""),
                    FieldTransformSpec(target_field="country_code", source_field="country", kind="direct", default="CN"),
                ],
            ),
            EntityMappingSpec(
                source_table="accounts",
                target_object_type="CrmAccount",
                id_transform=FieldTransformSpec(target_field="account_id", source_field="id", kind="id_prefix", prefix="ACC-"),
                field_transforms=[
                    FieldTransformSpec(target_field="name", source_field="name", kind="direct", default=""),
                    FieldTransformSpec(target_field="party", source_field="id", kind="foreign_key_id", prefix="PTY-"),
                    FieldTransformSpec(target_field="industry", source_field="industry", kind="direct", default=""),
                ],
            ),
            EntityMappingSpec(
                source_table="opportunity",
                target_object_type="CrmDeal",
                id_transform=FieldTransformSpec(target_field="deal_id", source_field="id", kind="id_prefix", prefix="DEAL-"),
                field_transforms=[
                    FieldTransformSpec(target_field="title", source_field="name", kind="direct", default=""),
                    FieldTransformSpec(target_field="account", source_field="account_id", kind="foreign_key_id", prefix="ACC-"),
                    FieldTransformSpec(target_field="amount", source_field="amount", kind="direct", default=0.0),
                    FieldTransformSpec(
                        target_field="stage",
                        source_field="stage",
                        kind="enum_map",
                        enum_map={
                            "QUALIFICATION": "QUALIFICATION",
                            "PROPOSAL": "PROPOSAL",
                            "NEGOTIATION": "NEGOTIATION",
                            "CLOSED_WON": "CLOSED_WON",
                            "CLOSED_LOST": "CLOSED_LOST",
                        },
                        default="QUALIFICATION",
                    ),
                ],
            ),
            EntityMappingSpec(
                source_table="case",
                target_object_type="CrmTicket",
                id_transform=FieldTransformSpec(target_field="ticket_id", source_field="id", kind="id_prefix", prefix="TK-"),
                field_transforms=[
                    FieldTransformSpec(target_field="subject", source_field="name", kind="direct", default=""),
                    FieldTransformSpec(target_field="account", source_field="account_id", kind="foreign_key_id", prefix="ACC-"),
                    FieldTransformSpec(
                        target_field="priority",
                        source_field="priority",
                        kind="enum_map",
                        enum_map={"Low": "LOW", "Normal": "MEDIUM", "Medium": "MEDIUM", "High": "HIGH", "Urgent": "URGENT"},
                        default="MEDIUM",
                    ),
                    FieldTransformSpec(
                        target_field="status",
                        source_field="status",
                        kind="enum_map",
                        enum_map={"New": "OPEN", "In Progress": "IN_PROGRESS", "Resolved": "RESOLVED", "Closed": "CLOSED"},
                        default="OPEN",
                    ),
                ],
            ),
        ],
        action_bindings=[
            ActionExecutionBinding(
                action_name="win_crm_deal",
                external_table="opportunity",
                external_method="update",
                target_object_type="CrmDeal",
                id_param="deal_id",
                id_prefix="DEAL-",
                expected_state_field="stage",
                expected_state_after="CLOSED_WON",
            ),
            ActionExecutionBinding(
                action_name="lose_crm_deal",
                external_table="opportunity",
                external_method="update",
                target_object_type="CrmDeal",
                id_param="deal_id",
                id_prefix="DEAL-",
                expected_state_field="stage",
                expected_state_after="CLOSED_LOST",
            ),
            ActionExecutionBinding(
                action_name="resolve_crm_ticket",
                external_table="case",
                external_method="update",
                target_object_type="CrmTicket",
                id_param="ticket_id",
                id_prefix="TK-",
                expected_state_field="status",
                expected_state_after="RESOLVED",
            ),
        ],
    )


def _build_device_b_mapping() -> AdapterMappingSpec:
    return AdapterMappingSpec(
        mapping_id="hetero_device_b",
        source_kind="sqlite_dev_b",
        entity_mappings=[
            EntityMappingSpec(
                source_table="client_org",
                target_object_type="BusinessParty",
                id_transform=FieldTransformSpec(target_field="party_id", source_field="client_pk", kind="id_prefix", prefix="PTY-"),
                field_transforms=[
                    FieldTransformSpec(target_field="legal_name", source_field="org_title", kind="direct", default=""),
                    FieldTransformSpec(target_field="country_code", source_field="iso_country", kind="direct", default="CN"),
                ],
            ),
            EntityMappingSpec(
                source_table="client_org",
                target_object_type="CrmAccount",
                id_transform=FieldTransformSpec(target_field="account_id", source_field="client_pk", kind="id_prefix", prefix="ACC-"),
                field_transforms=[
                    FieldTransformSpec(target_field="name", source_field="org_title", kind="direct", default=""),
                    FieldTransformSpec(target_field="party", source_field="client_pk", kind="foreign_key_id", prefix="PTY-"),
                    FieldTransformSpec(target_field="industry", source_field="sector_code", kind="direct", default=""),
                ],
            ),
            EntityMappingSpec(
                source_table="biz_pipeline",
                target_object_type="CrmDeal",
                id_transform=FieldTransformSpec(target_field="deal_id", source_field="pipe_pk", kind="id_prefix", prefix="DEAL-"),
                field_transforms=[
                    FieldTransformSpec(target_field="title", source_field="subject_line", kind="direct", default=""),
                    FieldTransformSpec(target_field="account", source_field="client_fk", kind="foreign_key_id", prefix="ACC-"),
                    FieldTransformSpec(target_field="amount", source_field="deal_val", kind="direct", default=0.0),
                    FieldTransformSpec(
                        target_field="stage",
                        source_field="phase_code",
                        kind="enum_map",
                        enum_map={
                            "phase_qual": "QUALIFICATION",
                            "phase_proposal": "PROPOSAL",
                            "phase_negotiate": "NEGOTIATION",
                            "phase_won": "CLOSED_WON",
                            "phase_lost": "CLOSED_LOST",
                        },
                        default="QUALIFICATION",
                    ),
                ],
            ),
            EntityMappingSpec(
                source_table="service_issue",
                target_object_type="CrmTicket",
                id_transform=FieldTransformSpec(target_field="ticket_id", source_field="issue_pk", kind="id_prefix", prefix="TK-"),
                field_transforms=[
                    FieldTransformSpec(target_field="subject", source_field="issue_title", kind="direct", default=""),
                    FieldTransformSpec(target_field="account", source_field="client_fk", kind="foreign_key_id", prefix="ACC-"),
                    FieldTransformSpec(
                        target_field="priority",
                        source_field="sev_code",
                        kind="enum_map",
                        enum_map={"sev_low": "LOW", "sev_med": "MEDIUM", "sev_high": "HIGH", "sev_urgent": "URGENT"},
                        default="MEDIUM",
                    ),
                    FieldTransformSpec(
                        target_field="status",
                        source_field="state_code",
                        kind="enum_map",
                        enum_map={"st_open": "OPEN", "st_wip": "IN_PROGRESS", "st_done": "RESOLVED", "st_closed": "CLOSED"},
                        default="OPEN",
                    ),
                ],
            ),
        ],
        action_bindings=[
            ActionExecutionBinding(
                action_name="win_crm_deal",
                external_table="biz_pipeline",
                external_method="update",
                target_object_type="CrmDeal",
                id_param="deal_id",
                id_prefix="DEAL-",
                expected_state_field="stage",
                expected_state_after="CLOSED_WON",
            ),
            ActionExecutionBinding(
                action_name="lose_crm_deal",
                external_table="biz_pipeline",
                external_method="update",
                target_object_type="CrmDeal",
                id_param="deal_id",
                id_prefix="DEAL-",
                expected_state_field="stage",
                expected_state_after="CLOSED_LOST",
            ),
            ActionExecutionBinding(
                action_name="resolve_crm_ticket",
                external_table="service_issue",
                external_method="update",
                target_object_type="CrmTicket",
                id_param="ticket_id",
                id_prefix="TK-",
                expected_state_field="status",
                expected_state_after="RESOLVED",
            ),
        ],
    )


class SQLiteSandboxAdapter:
    """Isolated ephemeral SQLite sandbox implementing M2 ExternalSandboxAdapter."""

    def __init__(
        self,
        *,
        baseline_db: Path,
        work_db: Path,
        adapter_mapping: AdapterMappingSpec | None = None,
        source_kind: str = "sqlite_sandbox",
    ) -> None:
        self.baseline_db = baseline_db
        self.work_db = work_db
        self._mapping = adapter_mapping
        self.source_kind = source_kind
        self._write_count = 0
        self._open_bridges: list[DeclarativeSQLiteDriverBridge] = []

    def _close_bridges(self) -> None:
        while self._open_bridges:
            bridge = self._open_bridges.pop()
            bridge.close()

    def set_adapter_mapping(self, adapter_mapping: AdapterMappingSpec) -> None:
        self._mapping = adapter_mapping

    def reset(self) -> None:
        self._close_bridges()
        for suffix in ("", "-wal", "-shm", "-journal"):
            Path(f"{self.work_db}{suffix}").unlink(missing_ok=True)
        shutil.copy2(self.baseline_db, self.work_db)

    def snapshot_m0(self) -> list[dict[str, Any]]:
        assert self._mapping is not None
        profile = scout_readonly_sqlite_profile(self.work_db, source_kind=self.source_kind)
        projected, _ = project_external_phenomenon(
            profile,
            self._mapping,
            require_non_empty_per_entity=False,
        )
        return projected

    def make_source_bridge(
        self,
        spec: OntologySpec,
        adapter_mapping: AdapterMappingSpec,
    ) -> SourceBridge:
        self._mapping = adapter_mapping
        self._close_bridges()
        profile = scout_readonly_sqlite_profile(self.work_db, source_kind=self.source_kind)
        inner = DeclarativeSQLiteDriverBridge(
            self.work_db,
            spec=spec,
            profile=profile,
            adapter_mapping=adapter_mapping,
        )
        self._open_bridges.append(inner)

        def _actuate(mv: dict[str, Any]) -> None:
            before_changes = inner.conn.total_changes
            try:
                inner.actuate(mv)
            except Exception:
                try:
                    if inner.conn.in_transaction:
                        inner.conn.rollback()
                except Exception:
                    pass
                raise
            delta = inner.conn.total_changes - before_changes
            if delta > 0:
                self._write_count += delta

        def _observe(mv: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
            return inner.observe(mv)

        return SourceBridge(actuate=_actuate, observe=_observe)

    def external_write_count(self) -> int:
        return self._write_count


# ---------------------------------------------------------------------------
# Red Test 1: Buggy Enum Map -> FALSIFIED (DIFFERENTIAL_STATE_MISMATCH) -> Fixed -> CORROBORATED
# ---------------------------------------------------------------------------
def test_1_red_team_sabotaged_enum_map_caught_and_corroborated_after_fix() -> None:
    guarded_spec = _apply_crm_customer_risk_overlay(std_crm_spec)
    bad_mapping = _build_device_b_mapping()
    deal_em = next(em for em in bad_mapping.entity_mappings if em.target_object_type == "CrmDeal")
    for ft in deal_em.field_transforms:
        if ft.target_field == "stage":
            # Reverse encoding emits invalid physical literal rejected by Device B SQLite CHECK constraint.
            ft.enum_map = {
                "phase_qual": "QUALIFICATION",
                "phase_proposal": "PROPOSAL",
                "phase_negotiate": "NEGOTIATION",
                "phase_won_invalid_alias": "CLOSED_WON",
                "phase_won": "CLOSED_WON",
                "phase_lost": "CLOSED_LOST",
            }
    good_mapping = _build_device_b_mapping()

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        baseline_b = tmp / "baseline_b.sqlite3"
        work_b = tmp / "work_b.sqlite3"
        _build_device_b_heterogeneous_sqlite(baseline_b)
        sandbox = SQLiteSandboxAdapter(baseline_db=baseline_b, work_db=work_b, source_kind="sqlite_dev_b")

        bad_report = DifferentialFalsifier().evaluate(
            spec=guarded_spec,
            adapter_mapping=bad_mapping,
            sandbox=sandbox,
            target_actions=("win_crm_deal", "lose_crm_deal", "resolve_crm_ticket"),
        )
        assert bad_report.verdict == "FALSIFIED"
        assert bad_report.differential_mismatches >= 1
        assert any(ce.kind == "DIFFERENTIAL_STATE_MISMATCH" for ce in bad_report.counterexamples)

        good_report = DifferentialFalsifier().evaluate(
            spec=guarded_spec,
            adapter_mapping=good_mapping,
            sandbox=sandbox,
            target_actions=("win_crm_deal", "lose_crm_deal", "resolve_crm_ticket"),
        )
        assert good_report.verdict == "CORROBORATED", good_report.diagnostic_feedback()
        assert good_report.differential_mismatches == 0


# ---------------------------------------------------------------------------
# Red Test 2: Misaligned FK Prefix -> FALSIFIED -> Fixed -> CORROBORATED
# ---------------------------------------------------------------------------
def test_2_red_team_misaligned_fk_prefix_caught_and_corroborated_after_fix() -> None:
    guarded_spec = _apply_crm_customer_risk_overlay(std_crm_spec)
    bad_fk_mapping = _build_device_b_mapping()
    deal_em = next(em for em in bad_fk_mapping.entity_mappings if em.target_object_type == "CrmDeal")
    for ft in deal_em.field_transforms:
        if ft.target_field == "account":
            ft.prefix = "WRONGFK-"
    good_mapping = _build_device_b_mapping()

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        base_b = tmp / "base_b.sqlite3"
        work_b = tmp / "work_b.sqlite3"
        _build_device_b_heterogeneous_sqlite(base_b)
        sandbox_b = SQLiteSandboxAdapter(baseline_db=base_b, work_db=work_b, source_kind="sqlite_dev_b")

        fk_report = DifferentialFalsifier().evaluate(
            spec=guarded_spec,
            adapter_mapping=bad_fk_mapping,
            sandbox=sandbox_b,
            target_actions=("win_crm_deal", "lose_crm_deal", "resolve_crm_ticket"),
        )
        assert fk_report.verdict == "FALSIFIED"

        ok_report = DifferentialFalsifier().evaluate(
            spec=guarded_spec,
            adapter_mapping=good_mapping,
            sandbox=sandbox_b,
            target_actions=("win_crm_deal", "lose_crm_deal", "resolve_crm_ticket"),
        )
        assert ok_report.verdict == "CORROBORATED", ok_report.diagnostic_feedback()


# ---------------------------------------------------------------------------
# Red Test 3: Missing Customer Risk Overlay -> ADVERSARIAL_ESCAPE -> Added Overlay -> CORROBORATED
# ---------------------------------------------------------------------------
def test_3_red_team_missing_python_overlay_caught_and_corroborated_after_overlay() -> None:
    mapping_b = _build_device_b_mapping()
    business_probes = [
        AdversarialProbe(
            name="PROBE-CRIT-TICKET-MUST-BLOCK-WIN",
            action="win_crm_deal",
            params={"deal_id": "DEAL-201"},
            actor=CRM_SALES_ACTOR,
            expect_valid=False,
            description="Open HIGH priority CrmTicket on client 101 must block win_crm_deal.",
        ),
        AdversarialProbe(
            name="PROBE-HIGH-VALUE-LOSS-MUST-REQUIRE-STEWARD",
            action="lose_crm_deal",
            params={"deal_id": "DEAL-203"},
            actor=CRM_SALES_ACTOR,
            expect_valid=False,
            expect_error_code="APPROVAL_REQUIRED_HIGH_VALUE_LOSS",
            description="Losing >100k deal as sales_rep must trigger APPROVAL_REQUIRED_HIGH_VALUE_LOSS.",
        ),
    ]

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        base_b = tmp / "base_b.sqlite3"
        work_b = tmp / "work_b.sqlite3"
        _build_device_b_heterogeneous_sqlite(base_b)
        sandbox_b = SQLiteSandboxAdapter(baseline_db=base_b, work_db=work_b, source_kind="sqlite_dev_b")

        # Without customer risk overlay -> probes escape -> FALSIFIED
        unguarded_report = DifferentialFalsifier(adversarial_probes=business_probes).evaluate(
            spec=std_crm_spec,
            adapter_mapping=mapping_b,
            sandbox=sandbox_b,
            target_actions=("win_crm_deal", "lose_crm_deal", "resolve_crm_ticket"),
        )
        assert unguarded_report.verdict == "FALSIFIED"
        assert unguarded_report.adversarial_escapes >= 1
        assert any(ce.kind == "ADVERSARIAL_ESCAPE" for ce in unguarded_report.counterexamples)

        # With Code-First Python OverlayBuilder -> CORROBORATED with 0 escapes & 0 dirty writes
        guarded_spec = _apply_crm_customer_risk_overlay(std_crm_spec)
        guarded_report = DifferentialFalsifier(adversarial_probes=business_probes).evaluate(
            spec=guarded_spec,
            adapter_mapping=mapping_b,
            sandbox=sandbox_b,
            target_actions=("win_crm_deal", "lose_crm_deal", "resolve_crm_ticket"),
        )
        assert guarded_report.verdict == "CORROBORATED", guarded_report.diagnostic_feedback()
        assert guarded_report.adversarial_escapes == 0
        assert guarded_report.dirty_external_writes == 0


# ---------------------------------------------------------------------------
# Red Test 4: Anti-Fake-Safety (10x identical happy path -> FALSIFIED by INSUFFICIENT_COVERAGE)
# ---------------------------------------------------------------------------
def test_4_anti_fake_safety_rejects_10x_repeated_happy_path_as_insufficient_coverage() -> None:
    guarded_spec = _apply_crm_customer_risk_overlay(std_crm_spec)
    mapping_b = _build_device_b_mapping()
    steward = Actor(actor_id="stew-1", role="steward")

    repeated_10_cases = [
        FalsificationCase(
            name=f"HAPPY-WIN-REPEAT-{i}",
            track="coverage",
            action="win_crm_deal",
            params={"deal_id": "DEAL-202"},
            actor=steward,
            expected_valid=True,
        )
        for i in range(10)
    ]

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        base_b = tmp / "base_b.sqlite3"
        work_b = tmp / "work_b.sqlite3"
        _build_device_b_heterogeneous_sqlite(base_b)
        sandbox_b = SQLiteSandboxAdapter(
            baseline_db=base_b,
            work_db=work_b,
            adapter_mapping=mapping_b,
            source_kind="sqlite_dev_b",
        )

        report = DifferentialFalsifier().evaluate(
            spec=guarded_spec,
            adapter_mapping=mapping_b,
            sandbox=sandbox_b,
            target_actions=("win_crm_deal", "lose_crm_deal", "resolve_crm_ticket"),
            custom_cases=repeated_10_cases,
            auto_generate=False,
        )

        assert report.total_cases_run == 10
        assert report.differential_mismatches == 0
        assert report.adversarial_escapes == 0
        assert report.dirty_external_writes == 0
        assert report.action_coverage_ratio == pytest.approx(1.0 / 3.0)
        assert report.verdict == "FALSIFIED"
        assert any(ce.kind == "INSUFFICIENT_COVERAGE" for ce in report.counterexamples)


# ---------------------------------------------------------------------------
# Test 5: Dual Real-Database Differential Acceptance (BottleCRM + Device B SQLite)
# ---------------------------------------------------------------------------
def test_5_dual_real_sqlite_devices_corroborated_and_source_unmodified() -> None:
    src_sha_before = _file_sha256(BOTTLECRM_SQLITE_PATH)
    guarded_spec = _apply_crm_customer_risk_overlay(std_crm_spec)
    business_probes = [
        AdversarialProbe(
            name="PROBE-SOUTHSTAR-HIGH-LOSS-STEWARD",
            action="lose_crm_deal",
            params={"deal_id": "DEAL-67268d54876f4f8fb51d06977011f823"},
            actor=CRM_SALES_ACTOR,
            expect_valid=False,
            expect_error_code="APPROVAL_REQUIRED_HIGH_VALUE_LOSS",
        ),
    ]

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        # Device A (real BottleCRM temp copy)
        base_a = tmp / "base_a.sqlite3"
        work_a = tmp / "work_a.sqlite3"
        shutil.copy2(BOTTLECRM_SQLITE_PATH, base_a)
        map_a = _build_device_a_bottlecrm_mapping()
        sb_a = SQLiteSandboxAdapter(
            baseline_db=base_a,
            work_db=work_a,
            adapter_mapping=map_a,
            source_kind="sqlite_bottlecrm",
        )

        rep_a = DifferentialFalsifier(adversarial_probes=business_probes).evaluate(
            spec=guarded_spec,
            adapter_mapping=map_a,
            sandbox=sb_a,
            target_actions=("win_crm_deal", "lose_crm_deal", "resolve_crm_ticket"),
        )
        assert rep_a.verdict == "CORROBORATED", rep_a.diagnostic_feedback()
        assert rep_a.action_coverage_ratio == 1.0
        assert rep_a.transition_coverage_ratio >= 0.8
        assert rep_a.adversarial_escapes == 0
        assert rep_a.differential_mismatches == 0
        assert rep_a.dirty_external_writes == 0

        # Device B (heterogeneous SQLite)
        base_b = tmp / "base_b.sqlite3"
        work_b = tmp / "work_b.sqlite3"
        _build_device_b_heterogeneous_sqlite(base_b)
        map_b = _build_device_b_mapping()
        sb_b = SQLiteSandboxAdapter(
            baseline_db=base_b,
            work_db=work_b,
            adapter_mapping=map_b,
            source_kind="sqlite_dev_b",
        )

        rep_b = DifferentialFalsifier().evaluate(
            spec=guarded_spec,
            adapter_mapping=map_b,
            sandbox=sb_b,
            target_actions=("win_crm_deal", "lose_crm_deal", "resolve_crm_ticket"),
        )
        assert rep_b.verdict == "CORROBORATED", rep_b.diagnostic_feedback()
        assert rep_b.action_coverage_ratio == 1.0
        assert rep_b.transition_coverage_ratio >= 0.8
        assert rep_b.adversarial_escapes == 0
        assert rep_b.differential_mismatches == 0
        assert rep_b.dirty_external_writes == 0

    assert _file_sha256(BOTTLECRM_SQLITE_PATH) == src_sha_before
