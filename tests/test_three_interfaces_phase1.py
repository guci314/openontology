"""WO-UI-P1: Dual-Mode Three-Interface Phase 1 Verification Suite.

Covers:
1. Static Zero Ontology Leakage Gate across ``web/src/primitives/**`` and
   ``web/src/shells/CustomerShell.tsx`` (0 ontology/dev terms, 0 M1 class/action
   tokens, 0 vendor identifiers, plus negative scanner self-test).
2. Backend physical surface isolation (``enabled_surfaces`` on ``ConsoleService``
   and ``create_console_app``, ``404 SURFACE_DISABLED`` on disabled surface APIs,
   and customer ``/api/meta`` fields).
3. Customer-facing white-box Chinese error sanitization via ``X-Surface: app``
   and ``/api/app/*`` routes (verified red/green on raw exceptions mentioning
   ``P2pPurchaseOrder``, ``WorkCard``, ``ObjectType``, ``InvariantError``).
4. Real headless Chromium Playwright verification across ``/app/inbox``,
   ``/app/workforce``, ``/app/ledger``, ``/app/roi``, ``/builder/model``,
   ``/builder/thought-lab``, ``/fde/devices``, plus ``enabled_surfaces=("app",)``
   pure customer fallback redirections with 0 console/page/network errors.
"""

from __future__ import annotations

import importlib
from pathlib import Path
import re
import sys

from fastapi.testclient import TestClient
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from examples.enterprise_console_app import build_console_service
from open_ontology.console_server import create_console_app, start_console_server
from open_ontology.console_surfaces import (
    SURFACE_DISABLED,
    normalize_enabled_surfaces,
    resolve_default_surface,
    translate_customer_error,
)
from tests.test_architecture_boundaries import M1_ONTOLOGY_MODULES

_FORBIDDEN_ONTOLOGY_TERMS: tuple[str, ...] = (
    "OpenOntology",
    "Ontology",
    "本体",
    "M1",
    "M0",
    "Overlay",
    "不变量",
    "状态机",
    "ObjectType",
    "ActionDef",
    "EditFunction",
    "TBox",
    "ABox",
    "沙盘内核",
    "耦合模式",
    "模型蓝图",
    "state_fingerprint",
    "InvariantError",
)

_ASCII_TECH_TERM_RE = re.compile(
    r"(?<![A-Za-z0-9_])("
    + "|".join(re.escape(t) for t in _FORBIDDEN_ONTOLOGY_TERMS if t.isascii())
    + r")(?![A-Za-z0-9_])"
)
_CJK_TECH_TERM_RE = re.compile(
    "(" + "|".join(re.escape(t) for t in _FORBIDDEN_ONTOLOGY_TERMS if not t.isascii()) + ")"
)
_VENDOR_WORD_RE = re.compile(
    r"(?<![A-Za-z0-9_])(odoo|jsherp|bottlecrm|feishu|lark|wecom|salesforce|erpnext)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)


def _collect_m1_distinctive_tokens() -> list[str]:
    tokens: set[str] = {"task_board"}
    for mod_name, attr in M1_ONTOLOGY_MODULES:
        mod = importlib.import_module(mod_name)
        target = getattr(mod, attr)
        spec = target() if callable(target) else target
        tokens.update(spec.object_types.keys())
        tokens.update(spec.abstract_types.keys())
        tokens.update(spec.object_properties.keys())
        tokens.update(spec.interfaces.keys())
        tokens.update(spec.actions.keys())
        tokens.update(spec.functions.keys())
        tokens.update((spec.display.get("ontologies") or {}).keys())
    return sorted(tok for tok in tokens if "_" in tok or any(c.isupper() for c in tok))


def _scan_text_for_leakage(
    text: str,
    m1_re: re.Pattern[str],
) -> dict[str, list[str]]:
    ascii_hits = sorted(set(_ASCII_TECH_TERM_RE.findall(text)))
    cjk_hits = sorted(set(_CJK_TECH_TERM_RE.findall(text)))
    m1_hits = sorted(set(m1_re.findall(text)))
    vendor_hits = sorted({m.group(0).lower() for m in _VENDOR_WORD_RE.finditer(text)})
    return {
        "tech": sorted(set(ascii_hits + cjk_hits)),
        "m1": m1_hits,
        "vendor": vendor_hits,
    }


def _assert_customer_text_clean(text: str, m1_re: re.Pattern[str], label: str) -> None:
    leaks = _scan_text_for_leakage(text, m1_re)
    assert not leaks["tech"] and not leaks["vendor"], (
        f"{label} leaked forbidden terminology or vendor tokens: {leaks}"
    )


# ---------------------------------------------------------------------------
# 1. Zero Ontology Leakage Static Gate (primitives + CustomerShell)
# ---------------------------------------------------------------------------
def test_zero_ontology_leakage_in_primitives_and_customer_shell() -> None:
    m1_tokens = _collect_m1_distinctive_tokens()
    m1_re = re.compile(
        r"(?<![A-Za-z0-9_])(" + "|".join(re.escape(t) for t in m1_tokens) + r")(?![A-Za-z0-9_])"
    )

    targets: list[Path] = sorted((ROOT / "web" / "src" / "primitives").rglob("*"))
    targets.append(ROOT / "web" / "src" / "shells" / "CustomerShell.tsx")
    customer_sub = ROOT / "web" / "src" / "shells" / "customer"
    if customer_sub.is_dir():
        targets.extend(sorted(customer_sub.rglob("*")))

    scanned_files = [p for p in targets if p.is_file() and p.suffix in (".ts", ".tsx")]
    assert len(scanned_files) >= 4

    for path in scanned_files:
        text = path.read_text(encoding="utf-8")
        leaks = _scan_text_for_leakage(text, m1_re)
        rel = path.relative_to(ROOT)
        assert leaks == {"tech": [], "m1": [], "vendor": []}, (
            f"Zero Ontology Leakage violated in {rel}: {leaks}"
        )

    # Negative self-test: synthetic file containing banned ontology, M1, or vendor tokens MUST be flagged
    bad_sample = (
        "const x = 'OpenOntology 沙盘内核 P2pPurchaseOrder wecom ObjectType "
        "不变量 状态机 WorkCard';"
    )
    bad_leaks = _scan_text_for_leakage(bad_sample, m1_re)
    assert "OpenOntology" in bad_leaks["tech"]
    assert "沙盘内核" in bad_leaks["tech"]
    assert "ObjectType" in bad_leaks["tech"]
    assert "不变量" in bad_leaks["tech"]
    assert "状态机" in bad_leaks["tech"]
    assert "P2pPurchaseOrder" in bad_leaks["m1"]
    assert "WorkCard" in bad_leaks["m1"]
    assert "wecom" in bad_leaks["vendor"]


# ---------------------------------------------------------------------------
# 2. Backend Physical Surface Isolation & Customer Error Translation
# ---------------------------------------------------------------------------
def test_surface_helpers_and_physical_api_gating() -> None:
    assert normalize_enabled_surfaces(None) == ("app", "builder", "fde")
    assert normalize_enabled_surfaces(["FDE", "app", "app"]) == ("fde", "app")
    assert resolve_default_surface(("app",)) == "app"
    assert resolve_default_surface(("builder", "app")) == "builder"

    with pytest.raises(ValueError):
        normalize_enabled_surfaces([])
    with pytest.raises(ValueError):
        normalize_enabled_surfaces(["unknown_surface"])

    # Case A: customer production mode ("app",)
    svc_app = build_console_service(mode="standalone", demo_actor_switch=True)
    try:
        app_only = create_console_app(svc_app, enabled_surfaces=("app",))
        c = TestClient(app_only)

        meta = c.get("/api/meta").json()
        assert meta["ok"] is True
        assert meta["enabled_surfaces"] == ["app"]
        assert meta["default_surface"] == "app"

        assert c.get("/api/app/health").status_code == 200
        for disabled_path, method in (
            ("/api/blueprint", "get"),
            ("/api/blueprint/export", "get"),
            ("/api/blueprint/static-check", "post"),
            ("/api/builder/health", "get"),
            ("/api/fde/health", "get"),
        ):
            resp = getattr(c, method)(disabled_path)
            assert resp.status_code == 404, f"{disabled_path} returned {resp.status_code}"
            body = resp.json()
            assert body["code"] == SURFACE_DISABLED
            assert body["error_code"] == SURFACE_DISABLED
    finally:
        svc_app.close()

    # Case B: MDA standalone mode ("builder", "app")
    svc_mda = build_console_service(mode="standalone", demo_actor_switch=True)
    try:
        mda_app = create_console_app(svc_mda, enabled_surfaces=("builder", "app"))
        c = TestClient(mda_app)

        meta = c.get("/api/meta").json()
        assert meta["enabled_surfaces"] == ["builder", "app"]
        assert c.get("/api/builder/health").status_code == 200
        assert c.get("/api/blueprint/export").status_code == 200
        assert c.post("/api/blueprint/static-check", json={}).status_code == 200
        assert c.get("/api/app/health").status_code == 200

        fde_resp = c.get("/api/fde/health")
        assert fde_resp.status_code == 404
        assert fde_resp.json()["code"] == SURFACE_DISABLED
    finally:
        svc_mda.close()


def test_customer_surface_error_translation_strips_internal_terms() -> None:
    # Unit red/green verification on raw error strings containing internal identifiers
    raw_examples = (
        ("ILLEGAL_DOCUMENT_TRANSITION", "P2pPurchaseOrder:PO-101 cannot move from draft to billed"),
        ("CUSTOM_CONFLICT", "WorkCard:WC-001 违反不变量 ObjectType 状态机约束"),
        ("UNKNOWN_TECH", "InvariantError on TBox/ABox Overlay via SourceBridge"),
    )
    for code, raw in raw_examples:
        cleaned = translate_customer_error(code, raw)
        assert cleaned
        for leaked in (
            "P2pPurchaseOrder",
            "WorkCard",
            "ObjectType",
            "InvariantError",
            "TBox",
            "ABox",
            "Overlay",
            "SourceBridge",
            "PO-101",
            "WC-001",
            "不变量",
            "状态机",
        ):
            assert leaked not in cleaned

    # End-to-end HTTP TestClient verification with X-Surface: app
    svc = build_console_service(mode="standalone", demo_actor_switch=True)
    try:
        client = TestClient(create_console_app(svc))
        app_hdrs = {"X-Surface": "app"}

        # 1) Missing object in WorkCard / P2pPurchaseOrder with X-Surface: app
        r1 = client.get("/api/objects/P2pPurchaseOrder/PO-MISSING-999", headers=app_hdrs)
        assert r1.status_code == 404
        j1 = r1.json()
        assert "P2pPurchaseOrder" not in j1["message"]
        assert "PO-MISSING-999" not in j1["message"]
        assert "ObjectNotFound" not in j1["message"]

        # 2) Invariant violation on P2pPurchaseOrder via /api/actions/submit with X-Surface: app
        r2 = client.post(
            "/api/actions/submit",
            headers={**app_hdrs, "X-Actor-Id": "act-cfo"},
            json={"action": "confirm_p2p_order", "params": {"po_id": "NON_EXISTENT_PO"}},
        )
        j2 = r2.json()
        assert j2["ok"] is False
        for forbidden in ("P2pPurchaseOrder", "WorkCard", "ObjectType", "InvariantError", "NON_EXISTENT_PO"):
            assert forbidden not in j2["message"]
            assert forbidden not in j2["error"]

        # 3) WorkCard permission / SoD / missing card via X-Surface: app
        r3 = client.post(
            "/api/work-queue/WC-JE-BONUS-50K/resolve",
            headers={**app_hdrs, "X-Actor-Id": "act-north-pm"},
            json={"decision": "approve", "note": "test", "item_type": "WorkCard"},
        )
        j3 = r3.json()
        assert j3["ok"] is False
        for forbidden in ("WorkCard", "WC-JE-BONUS-50K", "ObjectType", "WORK_CARD_"):
            assert forbidden not in j3["message"]
    finally:
        svc.close()


# ---------------------------------------------------------------------------
# 3. Headless Chromium Playwright Smoke Across All Three Interfaces
# ---------------------------------------------------------------------------
def test_playwright_three_interfaces_smoke_and_app_only_fallback() -> None:
    pw = pytest.importorskip("playwright.sync_api")

    m1_tokens = _collect_m1_distinctive_tokens()
    m1_re = re.compile(
        r"(?<![A-Za-z0-9_])(" + "|".join(re.escape(t) for t in m1_tokens) + r")(?![A-Za-z0-9_])"
    )

    svc = build_console_service(mode="standalone", demo_actor_switch=True)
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

            # 1) Visit all 4 CustomerShell pages & verify Zero Ontology Leakage in rendered text
            for app_route, marker in (
                ("/app/inbox", "app-inbox-page"),
                ("/app/workforce", "app-workforce-page"),
                ("/app/ledger", "app-ledger-page"),
                ("/app/roi", "app-roi-page"),
            ):
                page.goto(f"{handle.base_url}{app_route}", wait_until="networkidle")
                page.wait_for_selector('[data-testid="customer-shell"]')
                page.wait_for_selector('[data-testid="customer-status-badge"]')
                page.wait_for_selector(f'[data-testid="{marker}"]')
                body_txt = page.inner_text("body")
                _assert_customer_text_clean(body_txt, m1_re, label=f"DOM {app_route}")

            # Verify AutoObjectView renders inside /app/ledger
            page.goto(f"{handle.base_url}/app/ledger", wait_until="networkidle")
            page.wait_for_selector('[data-testid="auto-object-view"]')

            # Verify CustomerShell header has exact 4 business nav links + AutoActionForm/AutoDiffCard + AutoObjectView drawer
            page.goto(f"{handle.base_url}/app/inbox", wait_until="networkidle")
            assert page.locator('[data-testid="customer-shell"] header nav a').count() == 4
            page.click('[data-testid="app-toggle-quick-action"]')
            page.wait_for_selector('[data-testid="auto-action-form"]')
            page.wait_for_selector('[data-testid="auto-diff-card"]')
            # Inspect a record from /app/inbox -> opens AutoObjectView drawer cleanly without ontology terms
            first_row = page.locator('[data-testid^="record-row-"]').first
            if first_row.count() > 0:
                first_row.click()
                page.wait_for_selector('[data-testid="auto-object-view"]')
                _assert_customer_text_clean(
                    page.inner_text('[data-testid="auto-object-view"]'),
                    m1_re,
                    label="DOM AutoObjectView drawer",
                )
                page.click('[data-testid="close-auto-object-drawer"]')

            # 2) Visit BuilderShell (/builder/model + launch into /app/inbox + /builder/thought-lab)
            page.goto(f"{handle.base_url}/builder/model", wait_until="networkidle")
            page.wait_for_selector('[data-testid="builder-shell"]')
            page.wait_for_selector('[data-testid="blueprint-page"]')
            page.wait_for_selector('[data-testid="builder-launch-app-btn"]')

            page.goto(f"{handle.base_url}/builder/thought-lab", wait_until="networkidle")
            page.wait_for_selector('[data-testid="builder-thought-lab-page"]')
            page.wait_for_selector('[data-testid="sandbox-page"]')
            page.wait_for_selector('[data-testid="auto-action-form"]')

            # Click "直接运行为业务软件 ->" CTA from BuilderShell
            page.click('[data-testid="builder-launch-app-btn"]')
            page.wait_for_selector('[data-testid="customer-shell"]')
            assert "/app/inbox" in page.url

            # 3) Visit FdeShell (/fde/devices)
            page.goto(f"{handle.base_url}/fde/devices", wait_until="networkidle")
            page.wait_for_selector('[data-testid="fde-shell"]')
            page.wait_for_selector('[data-testid="admin-page"]')

            # 4) Verify root `/` renders SurfacePortalPage with all 3 surface links and roundtrip navigation, while `/legacy` preserves legacy ShellLayout
            page.goto(f"{handle.base_url}/", wait_until="networkidle")
            page.wait_for_selector('[data-testid="surface-portal-page"]')
            for card_id in ("portal-card-app", "portal-card-builder", "portal-card-fde"):
                assert page.locator(f'[data-testid="{card_id}"]').is_visible()
            for width, height in ((1440, 900), (1280, 800)):
                page.set_viewport_size({"width": width, "height": height})
                overflow = page.evaluate(
                    "() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })"
                )
                assert overflow["sw"] <= overflow["iw"], f"portal@{width}: {overflow}"
            page.set_viewport_size({"width": 1440, "height": 900})

            page.click('[data-testid="portal-enter-app"]')
            page.wait_for_selector('[data-testid="customer-shell"]')
            page.wait_for_load_state("networkidle")
            assert "/app/inbox" in page.url
            assert page.locator('[data-testid="customer-shell"] a[href="/"]').count() == 0

            page.goto(f"{handle.base_url}/", wait_until="networkidle")
            page.wait_for_selector('[data-testid="surface-portal-page"]')
            page.click('[data-testid="portal-enter-builder"]')
            page.wait_for_selector('[data-testid="builder-shell"]')
            page.wait_for_load_state("networkidle")
            assert "/builder/model" in page.url
            page.click('[data-testid="builder-portal-home-link"]')
            page.wait_for_selector('[data-testid="surface-portal-page"]')

            page.click('[data-testid="portal-enter-fde"]')
            page.wait_for_selector('[data-testid="fde-shell"]')
            page.wait_for_load_state("networkidle")
            assert "/fde/org" in page.url
            page.click('[data-testid="fde-portal-home-link"]')
            page.wait_for_selector('[data-testid="surface-portal-page"]')

            page.goto(f"{handle.base_url}/legacy", wait_until="networkidle")
            page.wait_for_selector('[data-testid="enterprise-kpi-bar"]')
            page.wait_for_selector('[data-testid="nav-blueprint"]')
            page.wait_for_load_state("networkidle")

            assert console_errors == []
            assert page_errors == []
            assert failed_requests == []
            assert bad_responses == []
            browser.close()
    finally:
        handle.stop()

    # 5) Pure Customer Mode enabled_surfaces=("app",): `/`, `/legacy`, `/builder/model`, `/fde/devices` MUST fall back to `/app/inbox`
    svc_cust = build_console_service(
        mode="standalone",
        demo_actor_switch=True,
    )
    cust_handle = start_console_server(svc_cust, port=0, enabled_surfaces=("app",))
    try:
        with pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()

            c_errs: list[str] = []
            p_errs: list[str] = []
            page.on("console", lambda m: c_errs.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: p_errs.append(str(e)))

            for route in ("/", "/legacy", "/builder/model", "/fde/devices"):
                page.goto(f"{cust_handle.base_url}{route}", wait_until="networkidle")
                page.wait_for_selector('[data-testid="customer-shell"]')
                page.wait_for_selector('[data-testid="app-inbox-page"]')
                assert page.url.endswith("/app/inbox"), f"{route} landed on {page.url}"

            assert c_errs == []
            assert p_errs == []
            browser.close()
    finally:
        cust_handle.stop()
