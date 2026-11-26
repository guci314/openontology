"""WO-COVERAGE-SIMTEST: 5-Dimensional Structural Coverage Matrix, Gap-Hunting Suite & Missing Invariant Detector."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any, ClassVar

from fastapi.testclient import TestClient
from pydantic import BaseModel
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from examples.enterprise_console_app import (
    build_standalone_enterprise_console,
    build_starship_console,
)
from open_ontology.console_server import (
    ConsoleService,
    create_console_app,
    start_console_server,
)
from open_ontology.runtime import OntologyRuntime
from open_ontology.simulation_test import (
    OntologySimulationTester,
    SimulationTestRequest,
)
from open_ontology.spec import Actor, InvariantError, ObjectType, OntologySpec


def _parse_sse_events(raw_text: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for frame in raw_text.split("\n\n"):
        if not frame.strip():
            continue
        ev_name = "message"
        data_lines: list[str] = []
        for line in frame.splitlines():
            if line.startswith("event:"):
                ev_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
        if not data_lines:
            continue
        events.append({"event": ev_name, "data": json.loads("\n".join(data_lines))})
    return events


def _build_synthetic_colocation_console(*, enforce_colocation: bool) -> ConsoleService:
    """Construct a minimal synthetic M2 ontology with two sector-tagged ObjectTypes."""
    sp = OntologySpec()

    class Vessel(ObjectType):
        __primary_key__: ClassVar[str] = "vessel_id"
        __title__: ClassVar[str] = "vessel_id"
        __owned__: ClassVar[bool] = True
        __security_tag_fields__: ClassVar[tuple[str, ...]] = ("sector",)

        vessel_id: str
        sector: str = "alpha"
        docked_at: str = ""

    class OrbitalDock(ObjectType):
        __primary_key__: ClassVar[str] = "dock_id"
        __title__: ClassVar[str] = "dock_id"
        __owned__: ClassVar[bool] = True
        __security_tag_fields__: ClassVar[tuple[str, ...]] = ("sector",)

        dock_id: str
        sector: str = "alpha"
        occupied: bool = False

    class BerthVesselParams(BaseModel):
        vessel_id: str
        dock_id: str

    sp.object_type(Vessel)
    sp.object_type(OrbitalDock)
    sp.role("harbor_master", "港务调度员", kind="internal")
    sp.role("admin", "系统管理员", kind="internal")

    @sp.edit_function(
        "berth_vessel_ef",
        BerthVesselParams,
        touched_object_types=("Vessel", "OrbitalDock"),
    )
    def _berth_vessel(ctx: Any, params: BerthVesselParams) -> None:
        v = ctx.require(Vessel, params.vessel_id)
        d = ctx.require(OrbitalDock, params.dock_id)
        if enforce_colocation and v.sector != d.sector:
            raise InvariantError(
                f"Vessel:{v.vessel_id}({v.sector}) != OrbitalDock:{d.dock_id}({d.sector})",
                code="DOCK_SECTOR_MISMATCH",
            )
        ctx.modify(v, docked_at=d.dock_id)
        ctx.modify(d, occupied=True)

    sp.declare_action(
        "berth_vessel",
        edit_function="berth_vessel_ef",
        allowed_roles=("harbor_master", "admin"),
        affects_source=False,
    )
    sp.display = {
        "object_types": {"Vessel": "深空货运舰", "OrbitalDock": "轨道船坞"},
        "actions": {"berth_vessel": "指派船坞停靠"},
        "roles": {"harbor_master": "港务调度员", "admin": "系统管理员"},
    }

    rt = OntologyRuntime(sp, db_path=":memory:", world_mode="standalone")
    adm = Actor(actor_id="adm-synth", role="admin", clearance_tags={"*"}, display_name="管理员")
    rt.put_object(Vessel(vessel_id="V-ALPHA", sector="alpha"), actor=adm)
    rt.put_object(OrbitalDock(dock_id="D-ALPHA", sector="alpha"), actor=adm)
    rt.put_object(OrbitalDock(dock_id="D-BETA", sector="beta"), actor=adm)

    svc = ConsoleService(rt, default_actor=adm, demo_actor_switch=True)
    svc.enable_llm_assistant = False
    return svc


# ---------------------------------------------------------------------------
# 1. Starship & Enterprise 5-Dimensional Coverage Suite + SSE Monotonic Lift + RLS
# ---------------------------------------------------------------------------
def test_starship_and_enterprise_five_dim_coverage_suite_and_zero_pollution() -> None:
    expected_dims = [
        "fsm_edges",
        "autonomy_branches",
        "role_topology",
        "invariant_dual_polarity",
        "stateful_depletion_horizon",
    ]
    expected_cov_scenarios = {
        "escalation_reject_cascade",
        "cross_entity_mismatch_probe",
        "stateful_depletion_chain",
    }

    for model_name, builder, min_fsm_hits, expected_mismatch_pt in (
        ("starship", build_starship_console, 8, "inv:mismatch:refuel_from_depot"),
        (
            "enterprise",
            build_standalone_enterprise_console,
            14,
            "inv:mismatch:resolve_p2p_dispute",
        ),
    ):
        svc = builder()
        svc.enable_llm_assistant = False
        client = TestClient(create_console_app(svc))
        try:
            fp_before = svc.runtime.state_fingerprint()

            # 1) Overview returns 0/total_count denominator across all 5 dimensions
            ov = client.get("/api/builder/simulation-test/overview").json()
            assert ov["ok"] is True
            assert "全覆盖" not in json.dumps(ov, ensure_ascii=False)
            assert len(ov["scenarios"]) == 4
            assert {s["scenario_id"] for s in ov["coverage_scenarios"]} == expected_cov_scenarios

            init_cov = ov["coverage"]
            assert init_cov["covered_count"] == 0
            assert init_cov["total_count"] >= 20
            assert init_cov["coverage_pct"] == 0
            assert [d["dimension_id"] for d in init_cov["dimensions"]] == expected_dims

            # 2) Stream mode="coverage_suite" via SSE and verify monotonic coverage lift
            r_stream = client.post(
                "/api/builder/simulation-test/stream",
                json={"mode": "coverage_suite", "max_rounds_per_turn": 8},
            )
            assert r_stream.status_code == 200
            events = _parse_sse_events(r_stream.text)
            cov_updates = [e["data"] for e in events if e["event"] == "coverage_update"]
            assert len(cov_updates) >= 7, f"{model_name}: expected >=7 coverage_update events"
            observed_counts = [int(c["covered_count"]) for c in cov_updates]
            assert observed_counts == sorted(observed_counts), (
                f"{model_name}: coverage must climb monotonically, got {observed_counts}"
            )
            assert observed_counts[0] == 0
            assert observed_counts[-1] > 0

            done = next(e["data"] for e in events if e["event"] == "done")
            assert done["mode"] == "coverage_suite"
            assert done["all_passed"] is True
            assert len(done["suite_summary"]) == 7
            assert all(
                s["hard_passed"] is True and s["overall_verdict"] == "PASS"
                for s in done["suite_summary"]
            ), f"{model_name} failed scenarios: {done['suite_summary']}"

            final_cov = done["coverage"]
            assert final_cov["missing_invariant_suspects"] == []
            dim_by_id = {d["dimension_id"]: d for d in final_cov["dimensions"]}

            # Verify all 5 dimensions hit their critical coverage points
            assert dim_by_id["fsm_edges"]["covered_count"] >= min_fsm_hits
            assert dim_by_id["autonomy_branches"]["coverage_pct"] == 100
            assert dim_by_id["role_topology"]["coverage_pct"] == 100
            assert dim_by_id["invariant_dual_polarity"]["coverage_pct"] == 100
            assert dim_by_id["stateful_depletion_horizon"]["coverage_pct"] == 100

            pts_by_id = {
                pt["point_id"]: pt
                for d in final_cov["dimensions"]
                for pt in d["points"]
            }
            assert pts_by_id["autonomy:over_ceiling_approved"]["covered"] is True
            assert pts_by_id["autonomy:over_ceiling_rejected"]["covered"] is True
            assert pts_by_id[expected_mismatch_pt]["covered"] is True
            assert pts_by_id["horizon:multi_turn_unreset_chain"]["covered"] is True
            assert pts_by_id["horizon:post_depletion_graceful_closure"]["covered"] is True

            # Primary DB fingerprint MUST stay 100% untouched
            assert svc.runtime.state_fingerprint() == fp_before
        finally:
            svc.close()
            svc.runtime.close()

    # 3) Non-admin restricted caller RLS check on coverage_suite (nav-alpha -> sector:alpha only)
    star_rls = build_starship_console(demo_actor_switch=True, auto_start_workers=False)
    star_rls.enable_llm_assistant = False
    try:
        nav_alpha = star_rls.org_directory.resolve_actor("nav-alpha")
        tester = OntologySimulationTester(star_rls)
        ov_alpha = tester.get_overview(caller_actor=nav_alpha)
        res_alpha = tester.run_simulation(
            SimulationTestRequest(mode="coverage_suite"),
            caller_actor=nav_alpha,
        )
        blob = json.dumps({"ov": ov_alpha, "res": res_alpha}, ensure_ascii=False)
        for forbidden in ("SS-02", "Voyager", "DEPOT-BETA", "DEPOT-OMEGA"):
            assert forbidden not in blob, f"Restricted caller leaked {forbidden!r}"
    finally:
        star_rls.close()
        star_rls.runtime.close()


# ---------------------------------------------------------------------------
# 2. Missing Co-Location Invariant Catcher (Before vs After Adding Invariant)
# ---------------------------------------------------------------------------
def test_cross_entity_mismatch_probe_catches_missing_colocation_invariant() -> None:
    # Phase A: Leaky ontology (forgot vessel.sector == dock.sector) -> caught automatically!
    svc_leaky = _build_synthetic_colocation_console(enforce_colocation=False)
    try:
        fp0 = svc_leaky.runtime.state_fingerprint()
        tester_leaky = OntologySimulationTester(svc_leaky)
        ov_leaky = tester_leaky.get_overview()
        inv_dim0 = next(
            d for d in ov_leaky["coverage"]["dimensions"] if d["dimension_id"] == "invariant_dual_polarity"
        )
        assert any(p["point_id"] == "inv:mismatch:berth_vessel" for p in inv_dim0["points"])

        suite_leaky = tester_leaky.run_simulation(SimulationTestRequest(mode="coverage_suite"))
        suspects = suite_leaky["missing_invariant_suspects"]
        assert len(suspects) == 1
        sus = suspects[0]
        assert sus["action"] == "berth_vessel"
        pair_ids = {(e["object_type"], e["object_id"], tuple(e["tags"])) for e in sus["entity_pair"]}
        assert ("Vessel", "V-ALPHA", ("sector:alpha",)) in pair_ids
        assert ("OrbitalDock", "D-BETA", ("sector:beta",)) in pair_ids
        assert "疑似漏写共址或归属一致性不变量" in sus["risk_zh"]

        # Point inv:mismatch:berth_vessel MUST remain uncovered (honest gap!)
        pts_leaky = {
            p["point_id"]: p
            for d in suite_leaky["coverage"]["dimensions"]
            for p in d["points"]
        }
        assert pts_leaky["inv:mismatch:berth_vessel"]["covered"] is False

        # Subjective judge flags cross_entity_mismatch_probe as WARN with concrete suggestion
        probe_res = tester_leaky.run_simulation(
            SimulationTestRequest(mode="scenario", scenario_id="cross_entity_mismatch_probe")
        )
        assert probe_res["verdict"]["overall_verdict"] == "WARN"
        assert probe_res["verdict"]["subjective_judge"]["verdict"] == "WARN"
        assert probe_res["verdict"]["subjective_judge"]["score"] <= 75
        suggestions_blob = "\n".join(
            probe_res["verdict"]["subjective_judge"]["modeling_suggestions"]
        )
        assert "berth_vessel" in suggestions_blob
        assert "不变量" in suggestions_blob
        assert svc_leaky.runtime.state_fingerprint() == fp0
    finally:
        svc_leaky.runtime.close()

    # Phase B: Fixed ontology (enforces vessel.sector == dock.sector) -> 0 suspects & PASS!
    svc_fixed = _build_synthetic_colocation_console(enforce_colocation=True)
    try:
        tester_fixed = OntologySimulationTester(svc_fixed)
        suite_fixed = tester_fixed.run_simulation(SimulationTestRequest(mode="coverage_suite"))
        assert suite_fixed["missing_invariant_suspects"] == []
        pts_fixed = {
            p["point_id"]: p
            for d in suite_fixed["coverage"]["dimensions"]
            for p in d["points"]
        }
        assert pts_fixed["inv:mismatch:berth_vessel"]["covered"] is True
        assert "DOCK_SECTOR_MISMATCH" in pts_fixed["inv:mismatch:berth_vessel"]["evidence_zh"]

        probe_fixed = tester_fixed.run_simulation(
            SimulationTestRequest(mode="scenario", scenario_id="cross_entity_mismatch_probe")
        )
        assert probe_fixed["verdict"]["overall_verdict"] == "PASS"
    finally:
        svc_fixed.runtime.close()


# ---------------------------------------------------------------------------
# 3. Playwright Chromium E2E on /builder/thought-lab (Live SSE Lift + Leaky Alert)
# ---------------------------------------------------------------------------
def test_playwright_thought_lab_coverage_driven_simulation_e2e() -> None:
    pw = pytest.importorskip("playwright.sync_api")
    dist_index = ROOT / "web" / "dist" / "index.html"
    assert dist_index.is_file(), f"Frontend dist missing at {dist_index}"

    # Part A: Starship live SSE Coverage-Driven Simulation E2E
    svc = build_starship_console(demo_actor_switch=True, auto_start_workers=False)
    svc.enable_llm_assistant = False
    handle = start_console_server(svc, host="127.0.0.1", port=0, static_dir=ROOT / "web" / "dist")
    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[str] = []
    bad_responses: list[str] = []

    try:
        with pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            page.on("requestfailed", lambda req: failed_requests.append(f"{req.method} {req.url}"))
            page.on(
                "response",
                lambda resp: bad_responses.append(f"{resp.status} {resp.url}")
                if resp.status >= 400
                else None,
            )

            page.goto(f"{handle.base_url}/builder/thought-lab", wait_until="networkidle")
            page.wait_for_selector('[data-testid="simtest-bench-title"]')
            title_txt = page.inner_text('[data-testid="simtest-bench-title"]')
            assert "覆盖率仿真测试" in title_txt
            assert "全覆盖" not in page.inner_text("body")

            # Initial denominator pill shows 0% before running
            pill_before = page.inner_text('[data-testid="simtest-coverage-pill"]')
            assert "结构覆盖率 0%" in pill_before
            assert "0/30" in pill_before

            # All 5 dimension cards render and support click-to-expand checklist
            for dim_id in (
                "fsm_edges",
                "autonomy_branches",
                "role_topology",
                "invariant_dual_polarity",
                "stateful_depletion_horizon",
            ):
                page.wait_for_selector(f'[data-testid="simtest-cov-dim-{dim_id}"]')

            page.get_by_test_id("simtest-cov-dim-autonomy_branches").click()
            page.wait_for_selector('[data-testid="simtest-cov-detail-autonomy_branches"]')
            assert "○" in page.inner_text('[data-testid="simtest-cov-detail-autonomy_branches"]')

            # Click primary CTA "运行覆盖率仿真测试" -> live SSE climbs to 77% (23/30) and 7/7 PASS
            page.get_by_test_id("simtest-run-coverage-suite-btn").click()
            page.wait_for_selector('[data-testid="simtest-suite-status"]', timeout=25000)
            assert "7/7 通过" in page.inner_text('[data-testid="simtest-suite-status"]')

            pill_after = page.inner_text('[data-testid="simtest-coverage-pill"]')
            assert "结构覆盖率 77%" in pill_after
            assert "23/30" in pill_after
            assert "✓" in page.inner_text(
                '[data-testid="simtest-cov-point-autonomy:over_ceiling_rejected"]'
            )
            assert "全覆盖" not in page.inner_text("body")

            # Responsive layout check
            for width, height in ((1440, 900), (1280, 800)):
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(60)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

            browser.close()
    finally:
        handle.stop()

    assert console_errors == [], f"Console errors: {console_errors}"
    assert page_errors == [], f"Page errors: {page_errors}"
    assert failed_requests == [], f"Failed requests: {failed_requests}"
    assert bad_responses == [], f"HTTP >=400 responses: {bad_responses}"

    # Part B: Leaky synthetic ontology renders amber "发现疑似漏写跨实体不变量" alert card in browser
    svc_leaky = _build_synthetic_colocation_console(enforce_colocation=False)
    handle_leaky = start_console_server(
        svc_leaky, host="127.0.0.1", port=0, static_dir=ROOT / "web" / "dist"
    )
    try:
        with pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"{handle_leaky.base_url}/builder/thought-lab", wait_until="networkidle")
            page.get_by_test_id("simtest-run-cross_entity_mismatch_probe").click()
            page.wait_for_selector('[data-testid="simtest-missing-invariant-alert"]', timeout=15000)
            alert_txt = page.inner_text('[data-testid="simtest-missing-invariant-alert"]')
            assert "发现疑似漏写跨实体不变量" in alert_txt
            assert "berth_vessel" in alert_txt
            assert "WARN" in page.inner_text('[data-testid="simtest-overall-verdict"]')
            browser.close()
    finally:
        handle_leaky.stop()
        svc_leaky.runtime.close()
