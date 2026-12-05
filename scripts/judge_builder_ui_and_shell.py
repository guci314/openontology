#!/usr/bin/env python3
"""Independent Hard-Oracle + Subjective Judge for OpenOntology Builder Shell & Frontend UI.

Evaluates the two surfaces that backend model simulation (``simulation_test.py``) cannot see:
1. **Frontend UI (``dsh_plugin/lib/client.js``)** rendered live in headless Playwright Chromium:
   - M1 **「📐 业务蓝图」** across all 4 tabs (对象关系图 / 状态流转图 / 岗位与权限 / 动作·函数·自动化);
   - M0 **「📒 业务台账」** across all views (对象台账目录 / 单条档案 / ⚡ 执行动作 / ƒ 执行函数 /
     📥 待办收件箱 / 👤 人员账号 / 🌐 外部角色防火墙视角);
   - Unified ``builder_roleplay(mode="open_form")`` routing, eligible-status auto-preselection,
     ineligible-status mismatch alerting, SVG readability, and zero-jargon DOM audit.
2. **Builder Conversation Shell** (either from supplied multi-turn transcripts or a live
   ``dsh --profile headless`` pure-conceptual Q&A & card-routing probe):
   - Verifies zero unsolicited write-form popups on pure conceptual questions;
   - Verifies strict two-card terminology (「业务蓝图」 + 「业务台账」), zero technical leaks,
     and honest surfacing of static-check ``advisory_warnings`` (e.g. guard-vs-masking conflicts).

Finally invokes an independent cross-model **UI & Shell Subjective Judge** (configured via
``_resolve_judge_llm_config``; falls back to deterministic rubric when offline/disabled) to score
5 strict UX/architecture dimensions and flag any visual, semantic, or behavioral defects.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Mapping, Sequence
import urllib.request

import uvicorn

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from examples.enterprise_console_app import build_console_service
from open_ontology.console_server import create_console_app
from open_ontology.simulation_test import _call_llm_json, _resolve_judge_llm_config

# Terms that must NEVER leak into business-facing rendered UI cards or Builder replies
FORBIDDEN_UI_JARGON_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Runtime", re.compile(r"\bRuntime\b")),
    ("领域对象实例", re.compile(r"领域对象实例")),
    ("柜面角色试跑台", re.compile(r"柜面角色试跑台")),
    ("ObjectType", re.compile(r"\bObjectType\b")),
    ("OverlayBuilder", re.compile(r"\bOverlayBuilder\b")),
    ("BuilderWorkspace", re.compile(r"\bBuilderWorkspace\b")),
    ("builder_tool_name", re.compile(r"\bbuilder_(?:create|apply|present|roleplay|simtest|manage|seed)\w*\b")),
    ("html_entity_leak", re.compile(r"&(?:lt|gt|amp|quot);")),
)

UI_AND_SHELL_JUDGE_SYS_PROMPT = (
    "你是一位有多年一线业务管理经验、具备常识但不懂软件开发与计算机术语的企业业务负责人"
    "（比如厂长、运营总监、车间主管或门诊主任）。\n"
    "下面给你看的是你在电脑屏幕上真实看到的对话内容和系统展示出来的页面卡片。\n"
    "你的职责是主观评判**「这套搭建助手的对话交互」与「页面卡片本身」的合理性和易用性**，"
    "而不是评判具体行业业务方案本身设计得对不对。\n"
    "请完全凭你的日常工作常识与真实直觉，客观、直白地评审这些对话和卡片：\n"
    "- 不需要客套或迎合，哪里看不懂、用词奇怪、卡片弹得莫名其妙或重复、找不到入口、信息杂乱，或操作起来觉得别扭、容易误操作，直接一针见血说出来；\n"
    "- 重点关注普通业务人员上手能不能一眼看懂、敢不敢点、交互逻辑通不通顺、用起来顺不顺手。\n\n"
    "请仅输出严格合法的 JSON 对象（字符串内部引号请使用中文引号「」），格式如下：\n"
    "{\n"
    '  "verdict": "PASS" | "WARN" | "FAIL",\n'
    '  "score": 0到100整数,\n'
    '  "rationality_score": 0到100整数,\n'
    '  "usability_score": 0到100整数,\n'
    '  "confused_or_awkward_points": ["作为普通用户使用这套对话与卡片时感到困惑、别扭或不合理的地方（无则空数组）"],\n'
    '  "improvement_suggestions": ["最希望改进的交互或卡片体验（无则空数组）"],\n'
    '  "rationale_zh": "180字以内，用普通用户的口吻给出对话与卡片体验总评"\n'
    "}"
)


_VISIBLE_SCREEN_TEXT_JS = """(el) => {
  const parts = [];
  const walk = (node) => {
    if (!node) return;
    if (node.nodeType === 3) {
      const t = (node.nodeValue || '').trim();
      if (t) parts.push(t);
      return;
    }
    if (node.nodeType !== 1) return;
    const tag = node.tagName;
    if (tag === 'SCRIPT' || tag === 'STYLE') return;
    const style = window.getComputedStyle(node);
    if (style && (style.display === 'none' || style.visibility === 'hidden')) return;
    if (tag === 'SELECT') {
      const selOpt = node.options[node.selectedIndex];
      const curTxt = selOpt ? selOpt.text.trim() : '';
      parts.push(`[下拉框当前选中：${curTxt}（共${node.options.length}项可选）]`);
      return;
    }
    if (tag === 'INPUT') {
      const val = node.value ? `值=${node.value}` : (node.placeholder ? `占位=${node.placeholder}` : '');
      parts.push(`[输入框 ${val}]`);
      return;
    }
    if (tag === 'TEXTAREA') {
      const val = node.value ? `值=${node.value}` : (node.placeholder ? `占位=${node.placeholder}` : '');
      parts.push(`[文本域 ${val}]`);
      return;
    }
    for (const child of node.childNodes) walk(child);
    if (['DIV', 'P', 'TR', 'LI', 'H1', 'H2', 'H3', 'SECTION', 'HEADER'].includes(tag)) {
      parts.push('\\n');
    }
  };
  walk(el);
  return parts.join(' ').replace(/ *\\n+ */g, '\\n').replace(/[ \\t]{2,}/g, ' ').trim();
}"""


def _read_visible_screen_text(locator: Any) -> str:
    try:
        return str(locator.evaluate(_VISIBLE_SCREEN_TEXT_JS) or "")
    except Exception:
        return str(locator.inner_text() or "")


def _scan_forbidden_jargon(text: str, *, context: str) -> list[str]:
    hits: list[str] = []
    for label, pat in FORBIDDEN_UI_JARGON_PATTERNS:
        m = pat.search(text or "")
        if m:
            hits.append(f"{context}:{label}({m.group(0)})")
    return hits


def _react_script_tags() -> str:
    react_umd = REPO_ROOT / "web" / "node_modules" / "react" / "umd" / "react.production.min.js"
    rdom_umd = REPO_ROOT / "web" / "node_modules" / "react-dom" / "umd" / "react-dom.production.min.js"
    if react_umd.exists() and rdom_umd.exists():
        return (
            f'<script src="{react_umd.as_uri()}"></script>\n'
            f'  <script src="{rdom_umd.as_uri()}"></script>'
        )
    return (
        '<script crossorigin src="https://cdn.jsdelivr.net/npm/react@18/umd/react.production.min.js"></script>\n'
        '  <script crossorigin src="https://cdn.jsdelivr.net/npm/react-dom@18/umd/react-dom.production.min.js"></script>'
    )


def _build_harness_html(client_js: str, cards: Sequence[Mapping[str, Any]]) -> str:
    cards_json = json.dumps(list(cards), ensure_ascii=False)
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8"/>
  <title>OpenOntology UI Judge Harness</title>
  {_react_script_tags()}
</head>
<body style="margin:24px;background:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC',sans-serif">
  <div id="mount-root" style="max-width:1120px;margin:0 auto;display:flex;flex-direction:column;gap:20px"></div>
  <script>
    const jsxRuntime = {{
      Fragment: React.Fragment,
      jsx: (type, props, key) => React.createElement(type, key !== undefined ? {{ ...props, key }} : props),
      jsxs: (type, props, key) => React.createElement(type, key !== undefined ? {{ ...props, key }} : props),
    }};
    let ChatNodeComp = null;
    window.__ModuleLoader__ = {{
      load(def) {{
        const mod = def.factory((name) => {{
          if (name === "react") return React;
          if (name === "react/jsx-runtime") return jsxRuntime;
          return {{}};
        }});
        window.__ooPlugin = mod.default || mod;
      }}
    }};
  </script>
  <script>{client_js}</script>
  <script>
    const fakeCtx = {{
      effect(fn) {{ fn(); }},
      uiConversation: {{ events: {{ register() {{}} }} }},
      slots: {{
        inject(slotName, fn) {{
          const res = fn();
          if (res && typeof res.next === "function") {{ for (const _ of res) {{}} }}
        }},
        register(spec, Comp) {{
          if (spec.key === "oo-counter-card") ChatNodeComp = Comp;
        }}
      }}
    }};
    window.__ooPlugin.apply(fakeCtx);
    const cards = {cards_json};
    const root = ReactDOM.createRoot(document.getElementById("mount-root"));
    root.render(
      React.createElement(
        React.Fragment,
        null,
        ...cards.map((c, idx) =>
          React.createElement(
            "section",
            {{ key: "card-" + idx, id: "judge-card-" + idx, "data-judge-card-label": c.label || ("card-" + idx) }},
            React.createElement(ChatNodeComp, {{
              node: {{ data: {{ toolName: c.toolName, result: c.result }} }}
            }})
          )
        )
      )
    );
  </script>
</body>
</html>"""


def _audit_frontend_cards_in_playwright(
    *,
    base_url: str,
    cards_spec: Sequence[Mapping[str, Any]],
    screenshots_dir: Path | None = None,
) -> dict[str, Any]:
    """Mount real ``dsh_plugin/lib/client.js`` in Chromium and exercise M1 & M0 cards end-to-end."""
    from playwright.sync_api import sync_playwright

    client_js = (REPO_ROOT / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
    normalized_cards: list[dict[str, Any]] = []
    for c in cards_spec:
        res_copy = json.loads(json.dumps(c["result"], ensure_ascii=False))
        if isinstance(res_copy, dict):
            res_copy["base_url"] = base_url
            if isinstance(res_copy.get("studio_snapshot"), dict):
                res_copy["studio_snapshot"]["base_url"] = base_url
        normalized_cards.append(
            {
                "label": str(c.get("label") or ""),
                "toolName": str(c["toolName"]),
                "result": res_copy,
            }
        )

    snapshots: list[dict[str, Any]] = []
    jargon_hits: list[str] = []
    hard_ui_checks: dict[str, bool] = {}
    screenshot_paths: list[str] = []
    page_errors: list[str] = []
    card_error_hits: list[str] = []

    with tempfile.TemporaryDirectory(prefix="oo-ui-judge-") as td:
        html_path = Path(td) / "harness.html"
        html_path.write_text(_build_harness_html(client_js, normalized_cards), encoding="utf-8")

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--lang=zh-CN"])
            context = browser.new_context(
                viewport={"width": 1180, "height": 960},
                locale="zh-CN",
            )
            page = context.new_page()
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.goto(f"file://{html_path}", wait_until="load", timeout=25000)
            page.wait_for_timeout(700)

            def _scan_card_errors(context_lbl: str) -> None:
                errs = page.locator('[data-oo-card-error="true"]').all_inner_texts()
                for et in errs:
                    card_error_hits.append(f"{context_lbl}: {et.strip()[:200]}")

            _scan_card_errors("initial_mount")

            for idx, card in enumerate(normalized_cards):
                lbl = card["label"] or f"card_{idx}"
                sec = page.locator(f"#judge-card-{idx}")
                sec.wait_for(timeout=15000)

                m1 = sec.locator('[data-oo-card-layer="m1-blueprint"]')
                m0 = sec.locator('[data-oo-card-layer="m0-ledger"]')
                legacy_wb = sec.locator('[data-oo-counter-workbench="true"]')

                if m1.count() > 0:
                    tabs = [t.strip() for t in m1.locator(".oo-seg-btn").all_inner_texts()]
                    hard_ui_checks[f"{lbl}:m1_has_4_orthogonal_tabs"] = (
                        len(tabs) == 4
                        and tabs[0] == "对象关系图"
                        and tabs[1] == "状态流转图"
                        and tabs[2].startswith("岗位与权限")
                        and tabs[3] in ("动作与规则", "动作 · 函数 · 自动化")
                    )
                    hard_ui_checks[f"{lbl}:m1_zero_m0_ledger_controls"] = (
                        m1.locator("[data-oo-instance-select]").count() == 0
                        and m1.locator("[data-oo-instance-badge]").count() == 0
                        and m1.locator("[data-oo-object-view]").count() == 0
                    )
                    tab_telemetry: list[dict[str, Any]] = []
                    for ti, tbtn in enumerate(m1.locator(".oo-seg-btn").all()):
                        tbtn.click()
                        page.wait_for_timeout(250)
                        _scan_card_errors(f"{lbl}/tab_{ti}")
                        if m1.count() == 0:
                            card_error_hits.append(f"{lbl}/tab_{ti}: m1-blueprint card disappeared")
                            tab_telemetry.append(
                                {
                                    "tab": tabs[ti] if ti < len(tabs) else f"tab_{ti}",
                                    "svg_boxes": [],
                                    "text_excerpt": "",
                                }
                            )
                            continue
                        txt = _read_visible_screen_text(m1)
                        jargon_hits.extend(_scan_forbidden_jargon(txt, context=f"{lbl}/tab_{ti}"))
                        svg_boxes = []
                        for svg_el in m1.locator("svg").all():
                            bb = svg_el.bounding_box()
                            if bb:
                                svg_boxes.append(
                                    {"w": round(bb["width"], 1), "h": round(bb["height"], 1)}
                                )
                        tab_telemetry.append(
                            {
                                "tab": tabs[ti] if ti < len(tabs) else f"tab_{ti}",
                                "svg_boxes": svg_boxes,
                                "text_excerpt": txt[:1800],
                            }
                        )
                        if screenshots_dir is not None and ti in (0, 1, 2, 3):
                            sp = screenshots_dir / f"{lbl}_tab{ti}.png"
                            m1.screenshot(path=str(sp))
                            screenshot_paths.append(str(sp))
                    # Check SVG presence & readability (prevent vacuous truth when crashed/empty)
                    def _tab_svg_valid(ti_idx: int, tt: dict[str, Any]) -> bool:
                        txt_ex = str(tt.get("text_excerpt") or "")
                        boxes = tt.get("svg_boxes") or []
                        if not txt_ex.strip():
                            return False
                        if ti_idx == 0 and not boxes:
                            return False
                        if ti_idx == 1 and not boxes and "当前暂无带流转状态的业务对象" not in txt_ex:
                            return False
                        return all(b["w"] >= 180 and b["h"] >= 60 for b in boxes)

                    hard_ui_checks[f"{lbl}:m1_svgs_readable"] = len(tab_telemetry) == 4 and all(
                        _tab_svg_valid(ti_idx, tt) for ti_idx, tt in enumerate(tab_telemetry)
                    )
                    snapshots.append(
                        {
                            "card": lbl,
                            "layer": "M1_BUSINESS_BLUEPRINT",
                            "tabs": tabs,
                            "tab_telemetry": tab_telemetry,
                        }
                    )

                elif m0.count() > 0:
                    init_txt = _read_visible_screen_text(m0)
                    jargon_hits.extend(_scan_forbidden_jargon(init_txt, context=f"{lbl}/initial"))
                    # Check no duplicate workbench header or nested persona selector
                    hard_ui_checks[f"{lbl}:m0_single_header_no_duplicate_workbench"] = (
                        m0.locator('[data-oo-persona-select="true"]').count() == 0
                        and "柜面角色试跑台" not in init_txt
                    )
                    hard_ui_checks[f"{lbl}:m0_has_ledger_and_perspective_controls"] = (
                        m0.locator("[data-oo-instance-badge]").count() >= 1
                        and m0.locator('[data-oo-objectview-actor="true"]').count() == 1
                    )
                    actor_sel = m0.locator('[data-oo-objectview-actor="true"]')
                    opt_values = [
                        o.get_attribute("value") or ""
                        for o in actor_sel.locator("option").all()
                    ]
                    has_ext_opts = any(v.startswith("ext:") for v in opt_values)
                    has_int_opts = any(v.startswith("int:") for v in opt_values)
                    hard_ui_checks[f"{lbl}:m0_perspective_has_internal_options"] = has_int_opts

                    m0_sections: list[dict[str, Any]] = [
                        {
                            "section": "initial",
                            "scope": m0.get_attribute("data-oo-object-view-scope"),
                            "text_excerpt": init_txt[:1500],
                        }
                    ]
                    if screenshots_dir is not None:
                        sp = screenshots_dir / f"{lbl}_initial.png"
                        m0.screenshot(path=str(sp))
                        screenshot_paths.append(str(sp))

                    # Exercise core M0 tabs if in catalog mode (not single-focus dossier)
                    if m0.get_attribute("data-oo-object-view-scope") == "catalog":
                        hard_ui_checks[f"{lbl}:m0_has_action_function_inbox_actor_tabs"] = (
                            m0.locator('[data-oo-objectview-actions-tab="true"]').count() == 1
                            and m0.locator('[data-oo-objectview-functions-tab="true"]').count() == 1
                            and m0.locator('[data-oo-objectview-inbox-tab="true"]').count() == 1
                            and m0.locator('[data-oo-objectview-actors-tab="true"]').count() == 1
                        )
                        for sec_attr, sec_name in (
                            ("data-oo-objectview-actions-tab", "actions"),
                            ("data-oo-objectview-functions-tab", "functions"),
                            ("data-oo-objectview-inbox-tab", "inbox"),
                            ("data-oo-objectview-actors-tab", "actors"),
                        ):
                            btn = m0.locator(f'[{sec_attr}="true"]')
                            if btn.count() == 1:
                                btn.click()
                                page.wait_for_timeout(250)
                                stxt = _read_visible_screen_text(m0)
                                jargon_hits.extend(
                                    _scan_forbidden_jargon(stxt, context=f"{lbl}/{sec_name}")
                                )
                                m0_sections.append(
                                    {
                                        "section": sec_name,
                                        "status_mismatch_banner": m0.locator(
                                            '[data-oo-status-mismatch="true"]'
                                        ).count()
                                        > 0,
                                        "text_excerpt": stxt[:1400],
                                    }
                                )
                        # Strict orthogonal 3-card assertion: M0 Business Ledger dropdown MUST NOT mix in external roles!
                        hard_ui_checks[f"{lbl}:m0_internal_only_dropdown"] = not has_ext_opts

                    snapshots.append(
                        {
                            "card": lbl,
                            "layer": "M0_BUSINESS_LEDGER",
                            "perspective_options_count": len(opt_values),
                            "has_external_roles_in_dropdown": has_ext_opts,
                            "sections": m0_sections,
                        }
                    )
                elif sec.locator('[data-oo-reception-counter="true"]').count() > 0:
                    rc = sec.locator('[data-oo-reception-counter="true"]').first
                    rc_txt = _read_visible_screen_text(rc)
                    jargon_hits.extend(_scan_forbidden_jargon(rc_txt, context=f"{lbl}/reception_counter"))
                    hard_ui_checks[f"{lbl}:reception_has_isolation_banner"] = (
                        rc.locator('[data-oo-reception-isolation-banner="true"]').count() == 1
                    )
                    hard_ui_checks[f"{lbl}:reception_has_immersive_btn"] = (
                        rc.locator('[data-oo-open-immersive-drill="true"]').count() == 1
                    )
                    if screenshots_dir is not None:
                        sp_rc = screenshots_dir / f"{lbl}_reception_counter.png"
                        rc.screenshot(path=str(sp_rc))
                        screenshot_paths.append(str(sp_rc))
                    snapshots.append(
                        {
                            "card": lbl,
                            "layer": "EXTERNAL_RECEPTION_COUNTER",
                            "text_excerpt": rc_txt[:1400],
                        }
                    )
                else:
                    raw_txt = sec.inner_text()
                    jargon_hits.extend(_scan_forbidden_jargon(raw_txt, context=f"{lbl}/other"))
                    hard_ui_checks[f"{lbl}:no_legacy_standalone_workbench"] = legacy_wb.count() == 0
                    snapshots.append(
                        {
                            "card": lbl,
                            "layer": "OTHER_CARD",
                            "text_excerpt": raw_txt[:800],
                        }
                    )

            browser.close()

    hard_ui_checks["zero_ui_jargon_or_html_entity_leaks"] = len(jargon_hits) == 0
    hard_ui_checks["zero_js_pageerrors"] = len(page_errors) == 0
    hard_ui_checks["zero_card_render_errors"] = len(card_error_hits) == 0
    return {
        "hard_ui_checks": hard_ui_checks,
        "jargon_hits": sorted(set(jargon_hits)),
        "page_errors": page_errors,
        "card_error_hits": sorted(set(card_error_hits)),
        "card_snapshots": snapshots,
        "screenshots": screenshot_paths,
    }


def _run_pure_qa_shell_probe(mcp_url: str, work_dir: Path) -> dict[str, Any]:
    """Send a pure conceptual question to live ``dsh --profile headless`` and verify zero write-form popups."""
    patch_path = work_dir / "qa_probe.patch.yml"
    patch_path.write_text(
        "\n".join(
            [
                "- insert:",
                "    - id: mcp-openontology-builder",
                "      name: '@deepseek-ai/dsh-mcp-client'",
                "      config:",
                "        serverName: openontology-builder",
                "        transport: streamable-http",
                f"        url: {mcp_url}",
                "        toolCallTimeoutMs: 120000",
                "- id: skill-filesystem",
                "  name: '@deepseek-ai/dsh-skill-filesystem'",
                "  disabled: false",
                "  config:",
                "    customSkillDirs:",
                f"      - {REPO_ROOT / 'skills'}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    prompt = "业务蓝图和业务台账有什么区别？如果我想看不同岗位的脱敏效果，应该怎么操作？"
    env = {**os.environ, "DSH_PERMISSION_MODE": "danger-full-access"}
    proc = subprocess.run(
        ["dsh", "--profile", "headless", "--patch", str(patch_path), "--json", prompt],
        cwd=str(REPO_ROOT),
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=180,
    )
    tool_calls: list[dict[str, Any]] = []
    texts: list[str] = []
    for raw in proc.stdout.splitlines():
        s = raw.strip()
        if not s.startswith("{"):
            continue
        try:
            ev = json.loads(s)
        except Exception:
            continue
        et = str(ev.get("type") or "")
        if et == "tool_call":
            tool_calls.append({"tool": ev.get("tool"), "input": ev.get("input")})
        elif et in ("text", "final") and str(ev.get("text") or "").strip():
            texts.append(str(ev.get("text")).strip())
    reply = texts[-1] if texts else ""
    opened_write_form = any(
        str(tc.get("tool") or "").endswith("builder_roleplay")
        and isinstance(tc.get("input"), dict)
        and tc["input"].get("mode") in ("open_form", "execute_action")
        for tc in tool_calls
    )
    reply_leaks = _scan_forbidden_jargon(reply, context="qa_probe_reply")
    return {
        "prompt": prompt,
        "reply": reply,
        "tool_calls": tool_calls,
        "opened_unsolicited_write_form": opened_write_form,
        "reply_jargon_leaks": reply_leaks,
        "exit_code": proc.returncode,
    }


def evaluate_builder_ui_and_shell(
    *,
    svc: Any,
    base_url: str,
    cards_spec: Sequence[Mapping[str, Any]],
    shell_transcripts: Sequence[Mapping[str, Any]] = (),
    static_health: Mapping[str, Any] | None = None,
    screenshots_dir: Path | None = None,
    judge_model: str | None = None,
) -> dict[str, Any]:
    """Run Hard-Oracle + Cross-Model Subjective Judge over Builder Shell and live rendered UI."""
    ui_audit = _audit_frontend_cards_in_playwright(
        base_url=base_url,
        cards_spec=cards_spec,
        screenshots_dir=screenshots_dir,
    )
    hard_checks = dict(ui_audit["hard_ui_checks"])

    # Deterministic shell discipline checks over supplied transcripts
    shell_leaks: list[str] = []
    for idx_t, tr in enumerate(shell_transcripts, start=1):
        rep = str(tr.get("reply") or "")
        shell_leaks.extend(_scan_forbidden_jargon(rep, context=f"shell_turn_{idx_t}"))
        if tr.get("is_pure_conceptual_qa"):
            tcs = tr.get("tool_calls") or ()
            unsolicited = any(
                str(tc.get("name") or tc.get("tool") or "").endswith("builder_roleplay")
                and isinstance(tc.get("arguments") or tc.get("input"), dict)
                and (tc.get("arguments") or tc.get("input")).get("mode") in ("open_form", "execute_action")
                for tc in tcs
            )
            hard_checks[f"shell_turn_{idx_t}:no_unsolicited_write_form_on_qa"] = not unsolicited

    hard_checks["zero_shell_jargon_leaks"] = len(shell_leaks) == 0
    hard_passed = all(hard_checks.values())

    # Build a strictly blind, business-user-facing view of what actually appeared on screen:
    # ZERO engineering hard-check flags, ZERO internal tool names, ZERO static-check hints!
    blind_cards: list[dict[str, Any]] = []
    for snap in ui_audit["card_snapshots"]:
        if "tab_telemetry" in snap:
            blind_cards.append(
                {
                    "卡片标题标签": snap.get("tabs") or [],
                    "切换各页签后屏幕看到的内容": [
                        {
                            "页签": tt.get("tab"),
                            "图表面积(像素)": tt.get("svg_boxes") or "无图表",
                            "屏幕文案": tt.get("text_excerpt"),
                        }
                        for tt in snap["tab_telemetry"]
                    ],
                }
            )
        elif "sections" in snap:
            blind_cards.append(
                {
                    "切换各界面后屏幕看到的内容": [
                        {
                            "视图": sec.get("section"),
                            "屏幕文案": sec.get("text_excerpt"),
                        }
                        for sec in snap["sections"]
                    ],
                }
            )
        else:
            blind_cards.append({"屏幕文案": snap.get("text_excerpt")})

    blind_conversation = [
        {
            "我问的问题": str(tr.get("prompt") or ""),
            "助手的回复": str(tr.get("reply") or ""),
            "助手顺手弹出的卡片数": sum(
                1
                for tc in (tr.get("tool_calls") or ())
                if str(tc.get("name") or tc.get("tool") or "").endswith(
                    ("builder_present_view", "builder_roleplay")
                )
            ),
        }
        for tr in shell_transcripts
    ]

    blind_user_payload: dict[str, Any] = {
        "屏幕上展示的页面卡片": blind_cards,
    }
    if blind_conversation:
        blind_user_payload["我与助手的对话记录"] = blind_conversation

    subjective_result: dict[str, Any] | None = None
    candidate_models = [judge_model] if judge_model else ["deepseek-flash"]
    for req_m in candidate_models:
        ok_j, cfg_j, model_j, _ = _resolve_judge_llm_config(svc, requested_model=req_m)
        if not (ok_j and cfg_j is not None and model_j):
            continue
        print(f"[UIJudge] Calling Blind Business-User Judge ({model_j})...", file=sys.stderr, flush=True)
        llm_out = _call_llm_json(
            svc,
            cfg_j,
            model_j,
            [
                {"role": "system", "content": UI_AND_SHELL_JUDGE_SYS_PROMPT},
                {
                    "role": "user",
                    "content": (
                        "下面是你作为普通用户在屏幕上实际看到的 Builder 对话与页面卡片内容，"
                        "请完全凭常识主观评判 Builder 对话交互和卡片本身的合理性与易用性：\n\n"
                        + json.dumps(blind_user_payload, ensure_ascii=False, indent=2)
                    ),
                },
            ],
            max_tokens=8192,
            timeout_s=120.0,
        )
        if isinstance(llm_out, dict) and llm_out.get("verdict") in ("PASS", "WARN", "FAIL"):
            subjective_result = {
                **llm_out,
                "judge_mode": "llm_judge",
                "judge_model": model_j,
            }
            break
    if subjective_result is None:
        subjective_result = _deterministic_ui_shell_rubric(hard_checks, ui_audit["jargon_hits"] + shell_leaks)

    if not hard_passed and str(subjective_result.get("verdict") or "").upper() == "PASS":
        subjective_result["verdict"] = "FAIL"
        failed_names = [k for k, v in hard_checks.items() if not v]
        bi = list(subjective_result.get("confused_or_awkward_points") or [])
        bi.append(f"确定性门禁未通过：{', '.join(failed_names)}")
        subjective_result["confused_or_awkward_points"] = bi

    overall_pass = bool(
        hard_passed and str(subjective_result.get("verdict") or "").upper() == "PASS"
    )
    return {
        "ok": True,
        "overall_pass": overall_pass,
        "hard_oracle_passed": hard_passed,
        "hard_checks": hard_checks,
        "jargon_leaks": sorted(set(ui_audit["jargon_hits"] + shell_leaks)),
        "static_advisory_warnings": list((static_health or {}).get("advisory_warnings") or ()),
        "screenshots": ui_audit["screenshots"],
        "subjective_judge": subjective_result,
    }


def _deterministic_ui_shell_rubric(
    hard_checks: Mapping[str, bool],
    leaks: Sequence[str],
) -> dict[str, Any]:
    failed = [k for k, v in hard_checks.items() if not v]
    score = max(0, 100 - len(failed) * 18 - len(leaks) * 10)
    return {
        "verdict": "PASS" if not failed else "FAIL",
        "score": score,
        "rationality_score": score,
        "usability_score": score,
        "judge_mode": "deterministic_rubric",
        "judge_model": "deterministic",
        "confused_or_awkward_points": [f"未通过项：{f}" for f in failed],
        "improvement_suggestions": [],
        "rationale_zh": (
            "离线确定性门禁全部通过。"
            if not failed
            else f"发现 {len(failed)} 项基础门禁异常：{', '.join(failed)}。"
        ),
    }


def run_standalone_ui_and_shell_judge(
    *,
    model_dir: Path | None = None,
    live_shell_probe: bool = False,
    out_dir: Path | None = None,
    judge_model: str | None = None,
) -> dict[str, Any]:
    src_dir = model_dir or (REPO_ROOT / "ontologies" / "equipment_maintenance_dispatch")
    if not src_dir.is_dir():
        raise FileNotFoundError(f"model directory not found: {src_dir}")
    model_id = src_dir.name

    with tempfile.TemporaryDirectory(prefix="oo-ui-judge-run-") as td:
        work = Path(td)
        ont_root = work / "ontologies"
        shutil.copytree(src_dir, ont_root / model_id)
        svc = build_console_service(mode="builder", ontologies_root=ont_root)
        app = create_console_app(svc, enabled_surfaces=("builder", "app"))

        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
        threading.Thread(target=server.run, daemon=True).start()
        base_url = f"http://127.0.0.1:{port}"
        try:
            for _ in range(40):
                try:
                    urllib.request.urlopen(f"{base_url}/api/builder/studio/state", timeout=1)
                    break
                except Exception:
                    time.sleep(0.1)

            def _mcp(name: str, args: dict[str, Any]) -> dict[str, Any]:
                req = urllib.request.Request(
                    f"{base_url}/mcp/builder",
                    data=json.dumps(
                        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                raw = json.loads(urllib.request.urlopen(req).read().decode("utf-8"))
                return json.loads(raw["result"]["content"][0]["text"])

            _mcp("builder_switch_ontology", {"model_id": model_id})
            static_health = _mcp("builder_static_check", {"force_refresh": True})
            m1_card = _mcp("builder_present_view", {"view_kind": "domain_graph"})
            m0_card = _mcp("builder_present_view", {"view_kind": "object_view"})
            rc_card = _mcp("builder_present_view", {"view_kind": "reception_counter"})

            # Exercise BOTH eligible-status auto-selection & ineligible-status mismatch warning on open_form!
            snap_m0 = m0_card.get("studio_snapshot") or {}
            demo_actors = snap_m0.get("demo_actors") or []
            domain_acts = [a for a in (snap_m0.get("actions") or ()) if a.get("action_kind") == "transition"]
            ot_by_name = {o["name"]: o for o in (snap_m0.get("object_types") or ())}
            recs_by_ot = snap_m0.get("visible_records_by_type") or {}

            def _pick_actor_for(act: Mapping[str, Any]) -> str:
                aroles = set(act.get("allowed_roles") or ())
                for a in demo_actors:
                    if a.get("role") != "admin" and (not aroles or a.get("role") in aroles):
                        return str(a["actor_id"])
                return str(demo_actors[0]["actor_id"]) if demo_actors else ""

            eligible_probe_card = None
            mismatch_probe_card = None
            for act in domain_acts:
                pot = str(act.get("primary_object_type") or "")
                ot_d = ot_by_name.get(pot)
                if not ot_d or not ot_d.get("status_field"):
                    continue
                st_f = str(ot_d["status_field"])
                from_sts = set(act.get("from_statuses") or ())
                rows_p = recs_by_ot.get(pot) or []
                if not rows_p or not from_sts:
                    continue
                has_elig = any(r.get(st_f) in from_sts for r in rows_p)
                aid_p = _pick_actor_for(act)
                if has_elig and eligible_probe_card is None:
                    eligible_probe_card = _mcp(
                        "builder_roleplay",
                        {"mode": "open_form", "actor_id": aid_p, "action_name": act["name"]},
                    )
                elif not has_elig and mismatch_probe_card is None:
                    mismatch_probe_card = _mcp(
                        "builder_roleplay",
                        {"mode": "open_form", "actor_id": aid_p, "action_name": act["name"]},
                    )
                if eligible_probe_card and mismatch_probe_card:
                    break

            picked_actor = next(
                (a["actor_id"] for a in demo_actors if a.get("role") != "admin"),
                demo_actors[0]["actor_id"] if demo_actors else "",
            )
            open_form_card = eligible_probe_card or _mcp(
                "builder_roleplay",
                {"mode": "open_form", **({"actor_id": picked_actor} if picked_actor else {})},
            )

            cards_spec = [
                {
                    "label": "m1_blueprint",
                    "toolName": "mcp__openontology-builder__builder_present_view",
                    "result": m1_card,
                },
                {
                    "label": "m0_ledger",
                    "toolName": "mcp__openontology-builder__builder_present_view",
                    "result": m0_card,
                },
                {
                    "label": "external_reception_counter",
                    "toolName": "mcp__openontology-builder__builder_present_view",
                    "result": rc_card,
                },
                {
                    "label": "m0_open_form_eligible",
                    "toolName": "mcp__openontology-builder__builder_roleplay",
                    "result": open_form_card,
                },
            ]
            if mismatch_probe_card is not None:
                cards_spec.append(
                    {
                        "label": "m0_open_form_status_mismatch",
                        "toolName": "mcp__openontology-builder__builder_roleplay",
                        "result": mismatch_probe_card,
                    }
                )

            shell_turns: list[dict[str, Any]] = []
            if live_shell_probe:
                qa = _run_pure_qa_shell_probe(f"{base_url}/mcp/builder", work)
                shell_turns.append({**qa, "is_pure_conceptual_qa": True})

            ss_dir = None
            if out_dir is not None:
                out_dir.mkdir(parents=True, exist_ok=True)
                ss_dir = out_dir

            report = evaluate_builder_ui_and_shell(
                svc=svc,
                base_url=base_url,
                cards_spec=cards_spec,
                shell_transcripts=shell_turns,
                static_health=static_health,
                screenshots_dir=ss_dir,
                judge_model=judge_model,
            )
            if out_dir is not None:
                (out_dir / "ui_and_shell_judge_report.json").write_text(
                    json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
            return report
        finally:
            server.should_exit = True
            svc.close()
            svc.runtime.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run Hard-Oracle + Cross-Model Subjective Judge for Builder Shell & Frontend UI"
    )
    parser.add_argument(
        "--model-dir",
        default=None,
        help="Model directory under ontologies/ (defaults to ontologies/equipment_maintenance_dispatch)",
    )
    parser.add_argument(
        "--live-shell",
        action="store_true",
        help="Also run a live headless dsh Builder pure-Q&A probe to audit unsolicited write-form popups",
    )
    parser.add_argument(
        "--out-dir",
        default=None,
        help="Optional output directory for screenshots and JSON report",
    )
    parser.add_argument(
        "--judge-model",
        default="deepseek-flash",
        help="Judge model alias (default: deepseek-flash via direct DeepSeek API; also gemini-4-neon-high or kimi)",
    )
    args = parser.parse_args()
    report = run_standalone_ui_and_shell_judge(
        model_dir=Path(args.model_dir).resolve() if args.model_dir else None,
        live_shell_probe=bool(args.live_shell),
        out_dir=Path(args.out_dir).resolve() if args.out_dir else None,
        judge_model=args.judge_model,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["overall_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
