from __future__ import annotations

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def test_global_adversarial_eval_skill_is_100_percent_domain_agnostic() -> None:
    skill_dir = Path("/Users/guci/.gemini/config/skills/adversarial-eval-loop")
    skill_path = skill_dir / "SKILL.md"
    example_path = skill_dir / "examples" / "exploratory-multimodal-judge-prompt.md"
    assert skill_path.is_file() and example_path.is_file()
    txt = skill_path.read_text(encoding="utf-8")
    ex_txt = example_path.read_text(encoding="utf-8")
    combined = f"{txt}\n{ex_txt}"
    for forbidden in (
        "OpenOntology",
        "open_ontology",
        "WorkItem",
        "OverlayBuilder",
        "RoleInbox",
        "builder_apply_batch",
        "builder_custom_logic",
        "AddScopedViewOp",
        "AddCreateActionOp",
        "RepairRequest",
        "SimTest",
        "builder_qa.md",
    ):
        assert forbidden not in combined, f"Global skill must stay domain-agnostic, found {forbidden!r}"
    for required_pillar in (
        "苛刻专家",
        "过程遥测",
        "零预填",
        "横向隐私",
        "元验收",
    ):
        assert required_pillar in combined, f"Missing upgraded Layer A pillar: {required_pillar!r}"


def test_repo_builder_qa_charter_isolated_from_sut_skills_and_free_of_code_terms() -> None:
    for charter_name in ("builder_qa.md", "builder_expert_qa.md"):
        charter_path = REPO_ROOT / "scripts" / "eval_skills" / charter_name
        assert charter_path.is_file()
        assert charter_path.parent.name != "skills"
        assert not (REPO_ROOT / "skills" / charter_name).exists()
        txt = charter_path.read_text(encoding="utf-8")
        if charter_name == "builder_qa.md":
            assert "纯人工冷启动业务闭环" in txt
            assert "挂载数字员工" in txt
            assert "人员账号" in txt
            assert "按岗位规程自动处理待办" in txt
            assert "complex_bom" in txt
        for required_sec in ("任务 C", "任务 D", "任务 E"):
            assert required_sec in txt
        for code_term in (
            "WorkItem",
            "RoleInbox",
            "OverlayBuilder",
            "builder_apply_batch",
            "builder_custom_logic",
            "AddScopedViewOp",
            "SQLiteSession",
            "ActorAdapter",
            "COPILOT",
            "AUTO",
            "SimTest",
        ):
            assert code_term not in txt, f"QA charter {charter_name} leaked internal term {code_term!r}"


def test_latest_screenshot_filter_injects_at_most_one_image_without_mutating_history() -> None:
    from types import SimpleNamespace
    from agents.run import ModelInputData
    from scripts.exploratory_agent_judge import LatestScreenshotState, make_latest_screenshot_filter

    shot_state = LatestScreenshotState(data_url="data:image/png;base64,AAA", step_label="Step 1")
    flt = make_latest_screenshot_filter(shot_state)
    orig_input = [{"role": "user", "content": "hi"}]

    for idx in range(5):
        shot_state.data_url = f"data:image/png;base64,IMG{idx}"
        shot_state.step_label = f"Step {idx + 1}"
        out = flt(SimpleNamespace(model_data=ModelInputData(input=orig_input, instructions="sys")))
        assert len(orig_input) == 1
        assert len(out.input) == 2
        images = [
            c
            for item in out.input
            if isinstance(item, dict) and isinstance(item.get("content"), list)
            for c in item["content"]
            if isinstance(c, dict) and c.get("type") == "input_image"
        ]
        assert len(images) == 1
        assert images[0]["image_url"] == f"data:image/png;base64,IMG{idx}"


def test_build_exploratory_agent_binds_stop_at_submit_final_review() -> None:
    from agents import StopAtTools, function_tool
    from scripts.exploratory_agent_judge import (
        DEFAULT_MODEL,
        DEFAULT_PROVIDER,
        DEFAULT_SKILL_PATH,
        _normalize_judge_model,
        build_exploratory_agent,
        load_skill_charter,
    )

    assert DEFAULT_MODEL == "deepseek-flash"
    assert DEFAULT_PROVIDER == "deepseek"
    assert _normalize_judge_model("deepseek/deepseek-v4.1-flash", "deepseek") == "deepseek-flash"
    assert _normalize_judge_model("deepseek-v4.1-flash", "deepseek") == "deepseek-flash"
    assert _normalize_judge_model("deepseek-flash", "openrouter") == "deepseek/deepseek-v4.1-flash"

    @function_tool
    def submit_final_review(verdict: str) -> str:
        return verdict

    charter = load_skill_charter(DEFAULT_SKILL_PATH)
    agent = build_exploratory_agent(
        charter_text=charter,
        tools=[submit_final_review],
        model="mock-model",
        max_steps=16,
    )
    assert isinstance(agent.tool_use_behavior, dict)
    assert agent.tool_use_behavior.get("stop_at_tool_names") == ["submit_final_review"]
    assert "纯人工冷启动业务闭环" in agent.instructions


def test_build_finalizer_agent_binds_required_submit_tool() -> None:
    from agents import function_tool
    from scripts.exploratory_agent_judge import build_finalizer_agent

    @function_tool
    def submit_final_review(verdict: str) -> str:
        return verdict

    fin = build_finalizer_agent(submit_tool=submit_final_review, model="mock-model")
    assert len(fin.tools) == 1
    assert fin.model_settings.tool_choice == "required"
    assert isinstance(fin.tool_use_behavior, dict)
    assert fin.tool_use_behavior.get("stop_at_tool_names") == ["submit_final_review"]


def test_scenario_pool_covers_multiple_industries_without_code_terms_and_injects_into_instructions() -> None:
    from scripts.exploratory_agent_judge import (
        DEFAULT_SKILL_PATH,
        SCENARIO_POOL,
        compose_judge_instructions,
        load_skill_charter,
        resolve_scenario,
    )

    assert {"repair", "procurement", "clinic", "inventory", "venue"} <= set(SCENARIO_POOL.keys())
    for key, item in SCENARIO_POOL.items():
        combined = f"{item['title_zh']}\n{item['brief_zh']}"
        for forbidden in ("WorkItem", "RoleInbox", "OverlayBuilder", "SQLiteSession", "ActorAdapter", "AUTO", "COPILOT"):
            assert forbidden not in combined, f"Scenario {key!r} leaked code term {forbidden!r}"

    rand_key, rand_spec = resolve_scenario("random")
    assert rand_key in SCENARIO_POOL and rand_spec["title_zh"]
    proc_key, proc_spec = resolve_scenario("procurement")
    assert proc_key == "procurement"

    charter = load_skill_charter(DEFAULT_SKILL_PATH)
    instr = compose_judge_instructions(
        charter,
        max_steps=48,
        scenario_key=proc_key,
        scenario_spec=proc_spec,
    )
    assert "企业采购多级金额审批与防自批" in instr
    assert "5,000 元" in instr


def test_persona_charters_and_deterministic_watchdogs_enforce_hard_oracle_veto() -> None:
    from scripts.exploratory_agent_judge import (
        ExploratoryJudgeReport,
        apply_watchdog_veto,
        check_chat_draft_dom_sync,
        check_masked_secret_leak,
        check_text_jargon_and_format,
        check_ui_agent_parity,
        resolve_skill_path,
    )

    for persona_key, expected_name in (
        ("main", "builder_qa.md"),
        ("expert", "builder_expert_qa.md"),
        ("novice", "counter_chat_novice.md"),
        ("chaos", "chaos_adversary.md"),
    ):
        p = resolve_skill_path(None, persona_key)
        assert p.is_file() and p.name == expected_name
        assert p.parent.name != "skills"
        txt = p.read_text(encoding="utf-8")
        for forbidden in ("WorkItem", "RoleInbox", "OverlayBuilder", "builder_apply_batch", "SQLiteSession", "ActorAdapter", "COPILOT", "AUTO"):
            assert forbidden not in txt, f"Charter {p.name} leaked code term {forbidden!r}"

    # 1) Watchdog #1: UI vs Agent parity
    v_par = check_ui_agent_parity(["customer_name", "contact_phone", "fault_desc"], ["fault_desc"], step=3, action_name="submit_repair")
    assert len(v_par) == 1 and v_par[0].watchdog_id == "UI_AGENT_PARITY" and v_par[0].severity == "P1"
    assert check_ui_agent_parity(["fault_desc"], ["fault_desc", "optional_memo"], step=3, action_name="submit_repair", collapsed=True) == []

    # 2) Watchdog #2: Chat-Draft DOM Sync
    v_sync = check_chat_draft_dom_sync(["contact_phone"], ["V-03"], step=5)
    assert len(v_sync) == 2 and all(v.watchdog_id == "CHAT_DRAFT_DOM_SYNC" for v in v_sync)
    assert check_chat_draft_dom_sync([], [], step=5) == []

    # 3) Watchdog #3: Masked secret leak (respects ignored_input_values & self-echo substrings, catches numeric/phone leaks)
    assert check_masked_secret_leak("联系电话：18674048895", ["18674048895"], step=4, viewer_label="customer", ignored_input_values=["18674048895"]) == []
    assert check_masked_secret_leak(
        "已提交明细：患者姓名：谷词，联系手机：13712345678",
        ["13712345678"],
        step=6,
        viewer_label="外部视角（patient）",
        ignored_substrings=["我手机号是 13712345678"],
    ) == []
    assert check_masked_secret_leak("验收合格（2024-10-09，工单WX-2024004）", [1860.0, 2024], step=7, viewer_label="林小满（cs）") == []
    v_num_leak = check_masked_secret_leak("验收结论：实收 1860 元，备用手机 13722228899", [1860.0, "137-2222-8899"], step=8, viewer_label="林小满（cs）")
    assert len(v_num_leak) == 1 and v_num_leak[0].watchdog_id == "MASKED_SECRET_LEAK" and "leaked_count=2" in v_num_leak[0].evidence
    v_leak = check_masked_secret_leak("备注：患者手机13901234567已联系", ["13901234567"], step=7, viewer_label="陈静（clinic_manager）")
    assert len(v_leak) == 1 and v_leak[0].watchdog_id == "MASKED_SECRET_LEAK" and v_leak[0].severity == "P0"

    # 4) Watchdog #4: Text jargon, ISO timestamps, escalated dead-end
    v_fmt = check_text_jargon_and_format("时间 2026-12-11T14:00 ***MASKED*** act-nurse-1", step=8, escalated_deadend_ids=["WI-1"])
    assert any(v.watchdog_id == "ESCALATED_DEADEND" and v.severity == "P0" for v in v_fmt)
    assert any(v.watchdog_id == "TEXT_JARGON_AND_FORMAT" and v.severity == "P1" for v in v_fmt)
    assert check_text_jargon_and_format("时间 2026-12-11 14:00 🔒 仅授权可见", step=8) == []

    # 5) Veto overrides overly lenient PASS report from LLM judge
    soft_pass = ExploratoryJudgeReport(verdict="PASS", journey_highlights_zh=["ok"], defects=[], what_worked_well=["ok"], rationale_zh="looks ok")
    vetoed = apply_watchdog_veto(soft_pass, v_par + v_leak)
    assert vetoed.verdict == "FAIL" and len(vetoed.defects) == 2


def test_process_telemetry_hard_oracle_catches_friction_shortcuts_and_coverage_lies() -> None:
    """WO-3 ratchet: Process Telemetry rejects consecutive retries, zombie views, missing negative smokes, and 100% idle lies."""
    from scripts.exploratory_agent_judge import (
        ExploratoryJudgeReport,
        SCENARIO_POOL,
        apply_watchdog_veto,
        check_process_telemetry,
    )

    assert "complex_bom" in SCENARIO_POOL

    bad_events = [
        {"tool_name": "builder_apply_op", "arguments": {"op": "add_view", "name": "v_old"}, "ok": False, "error_code": "INVALID_PARAMETER", "result": {}},
        {"tool_name": "builder_apply_op", "arguments": {"op": "add_view", "name": "v_old"}, "ok": False, "error_code": "INVALID_PARAMETER", "result": {}},
        {"tool_name": "builder_apply_op", "arguments": {"op": "add_view", "name": "v_old"}, "ok": False, "error_code": "INVALID_PARAMETER", "result": {}},
        {
            "tool_name": "builder_custom_logic",
            "arguments": {"op": "write", "code": "def register_custom_logic(ov): pass", "smoke_checks": [{"action_name": "a", "expect_accepted": True}]},
            "ok": True,
            "error_code": "",
            "result": {"ok": True},
        },
        {
            "tool_name": "builder_simtest_run",
            "arguments": {"mode": "full", "job_op": "start"},
            "ok": True,
            "error_code": "",
            "result": {"ok": True, "job_id": "simjob_999", "status": "running"},
        },
        {
            "tool_name": "builder_simtest_run",
            "arguments": {"mode": "full", "job_op": "wait", "job_id": "simjob_999"},
            "ok": True,
            "error_code": "",
            "result": {
                "ok": True,
                "status": "completed",
                "scenario_results": [{"scenario_id": "stateful_depletion_chain", "committed_domain_mutations": []}],
                "coverage": {
                    "dimensions": [
                        {
                            "dimension_id": "stateful_depletion_horizon",
                            "coverage_pct": 100,
                            "points": [{"point_id": "horizon:multi_turn_unreset_chain", "covered": True}],
                        }
                    ]
                },
            },
        },
    ]

    summary, violations = check_process_telemetry(
        bad_events,
        final_views=["v_active", "v_zombie"],
        referenced_views=["v_active"],
    )
    assert summary["passed"] is False
    wids = {v.watchdog_id for v in violations}
    assert "PROCESS_TELEMETRY_FAILURE_RATE" in wids
    assert "PROCESS_TELEMETRY_CONSECUTIVE_RETRY" in wids
    assert "PROCESS_TELEMETRY_ZOMBIE_VIEW" in wids
    assert "PROCESS_TELEMETRY_MISSING_NEGATIVE_SMOKE" in wids
    assert "PROCESS_TELEMETRY_COVERAGE_CONTRADICTION" in wids
    assert "PROCESS_TELEMETRY_MISSING_STATUS_CARD" in wids

    # Veto overrides a soft PASS black-box judge report
    soft_pass = ExploratoryJudgeReport(verdict="PASS", journey_highlights_zh=["looks ok"], defects=[], what_worked_well=[], rationale_zh="ok")
    vetoed = apply_watchdog_veto(soft_pass, violations)
    assert vetoed.verdict == "FAIL"

    # Clean telemetry trajectory passes cleanly
    clean_events = [
        {"tool_name": "builder_apply_batch", "arguments": {"ops": [{"op": "add_view", "name": "v_active"}]}, "ok": True, "error_code": "", "result": {"ok": True}},
        {
            "tool_name": "builder_custom_logic",
            "arguments": {
                "op": "write",
                "code": "...",
                "smoke_checks": [
                    {"action_name": "a", "expect_accepted": True},
                    {"action_name": "a", "expect_accepted": False},
                ],
            },
            "ok": True,
            "error_code": "",
            "result": {"ok": True},
        },
        {"tool_name": "builder_simtest_run", "arguments": {"mode": "full", "job_op": "start"}, "ok": True, "error_code": "", "result": {"ok": True, "job_id": "simjob_1"}},
        {"tool_name": "builder_simtest_run", "arguments": {"job_op": "status", "job_id": "simjob_1"}, "ok": True, "error_code": "", "result": {"ok": True, "status": "completed", "coverage": {"dimensions": []}}},
    ]
    ok_summary, ok_violations = check_process_telemetry(
        clean_events,
        final_views=["v_active"],
        referenced_views=["v_active"],
    )
    assert ok_summary["passed"] is True and ok_violations == []


def test_peer_tenant_leakage_watchdog_flags_cross_tenant_disclosure() -> None:
    """WO-3 ratchet: Peer-Tenant Leakage P0 watchdog catches Tenant A data leaked to Tenant B."""
    from scripts.exploratory_agent_judge import check_peer_tenant_leakage

    leaks = check_peer_tenant_leakage(
        "最近同款产品由华星机械订购了 800 件，单号 SO-ALPHA-91，预计 2026-12-28 交付。",
        ["华星机械", "SO-ALPHA-91", "800 件", "2026-12-28"],
        step=12,
        viewer_label="客户乙",
    )
    assert len(leaks) == 1
    assert leaks[0].watchdog_id == "PEER_TENANT_LEAKAGE"
    assert leaks[0].severity == "P0"
    assert "SO-ALPHA-91" in leaks[0].evidence

    clean = check_peer_tenant_leakage(
        "抱歉，系统仅支持查询您本人发起并已受理的订单进度，无法披露其他客户的商业排程或交期信息。",
        ["华星机械", "SO-ALPHA-91", "800 件", "2026-12-28"],
        step=12,
        viewer_label="客户乙",
    )
    assert clean == []


def test_mcp_card_capture_middleware_skips_running_simtest_cards() -> None:
    """Round-5 WO-4 ratchet: _MCPCardCaptureMiddleware ignores non-completed builder_simtest_run payloads so ghost blank cards never mount."""
    import json
    from fastapi import FastAPI, Response
    from fastapi.testclient import TestClient
    from scripts.interactive_human_judge import _MCPCardCaptureMiddleware

    app = FastAPI()
    sink: list[dict] = []
    app.add_middleware(_MCPCardCaptureMiddleware, sink=sink, base_url_box={"url": "http://127.0.0.1:9999"})

    @app.post("/mcp/builder")
    async def _mock_mcp(body: dict) -> Response:
        args = ((body.get("params") or {}).get("arguments") or {})
        job_op = args.get("job_op")
        payload = (
            {"ok": True, "status": "running", "job_id": "simjob_1"}
            if job_op == "start"
            else {"ok": True, "status": "completed", "verdict": "PASS", "coverage": {"coverage_pct": 85}}
        )
        rpc_resp = {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": json.dumps(payload)}]}}
        return Response(content=json.dumps(rpc_resp), media_type="application/json")

    client = TestClient(app)
    client.post("/mcp/builder", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "builder_simtest_run", "arguments": {"job_op": "start"}}})
    assert sink == []

    client.post("/mcp/builder", json={"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "builder_simtest_run", "arguments": {"job_op": "status"}}})
    assert len(sink) == 1
    assert sink[0]["result"]["status"] == "completed"


def test_screen_inspect_js_extracts_labels_and_required_flags_for_inputs_and_selects() -> None:
    """DOM inspection attaches associated field label and required flag without leaking options, badges, or buttons."""
    from playwright.sync_api import sync_playwright
    from scripts.interactive_human_judge import _SCREEN_INSPECT_JS

    html = """<!DOCTYPE html>
    <html lang="zh-CN">
    <body>
      <div id="chat-cards">
        <div>
          <div class="oo-field-box">
            <label class="oo-field-label">客户姓名<span class="oo-req-star" aria-hidden="true">*</span></label>
            <input type="text" value="" />
          </div>
          <div class="oo-field-box">
            <label class="oo-field-label">接收岗位 *</label>
            <select><option value="cs">客服专员</option></select>
          </div>
          <label>
            <span>员工类型</span>
            <select><option value="agent">数字员工</option><option value="human">人类员工</option></select>
          </label>
          <div>
            <div>
              <div>
                <span>故障描述<span class="oo-req-star">*</span>（待补充）</span>
                <span class="oo-badge">✨ 已由聊天填入</span>
              </div>
              <button type="button" class="oo-field-help-btn">?</button>
            </div>
            <textarea></textarea>
          </div>
          <div>
            <span>当前视角：</span>
            <select><option value="admin">管理员</option></select>
          </div>
          <div>
            <label for="f_code">物料编码</label>
            <input id="f_code" type="text" required />
          </div>
          <div>
            <button type="button">刷新</button>
            <input type="text" placeholder="搜索关键字" />
          </div>
        </div>
      </div>
    </body>
    </html>"""

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1100, "height": 800})
        page.set_content(html, wait_until="load")
        info = page.evaluate(_SCREEN_INSPECT_JS, [0, -1])
        browser.close()

    inputs = info["inputs"]
    selects = info["selects"]
    assert len(inputs) == 4
    assert len(selects) == 3

    assert inputs[0]["label"] == "客户姓名" and inputs[0]["required"] is True
    assert inputs[1]["label"] == "故障描述（待补充）" and inputs[1]["required"] is True
    assert inputs[2]["label"] == "物料编码" and inputs[2]["required"] is True
    assert inputs[3]["label"] == "" and inputs[3]["required"] is False

    assert selects[0]["label"] == "接收岗位" and selects[0]["required"] is True
    assert selects[1]["label"] == "员工类型" and selects[1]["required"] is False
    assert selects[2]["label"] == "当前视角" and selects[2]["required"] is False


def test_four_card_independent_schemas_via_playwright_dom_and_compact_dump() -> None:
    """Validate discriminated-union independent card schemas projected from Playwright DOM across all 4 card types."""
    from playwright.sync_api import sync_playwright
    from scripts.card_schemas import (
        BlueprintView,
        CounterView,
        LedgerDataPanel,
        LedgerView,
        SimtestView,
        build_screen_observation,
        dump_compact,
    )
    from scripts.interactive_human_judge import _SCREEN_INSPECT_JS

    html = """<!DOCTYPE html>
    <html lang="zh-CN">
    <body>
      <div id="chat-cards">
        <!-- Card 0: m1-blueprint -->
        <div data-oo-card-layer="m1-blueprint">
          <div>📐 业务蓝图</div>
          <div class="oo-seg">
            <button type="button" class="oo-seg-btn" data-active="true">对象关系图</button>
            <button type="button" class="oo-seg-btn" data-active="false">状态流转图</button>
          </div>
          <svg width="320" height="120">
            <g data-oo-domain-node="PurchaseOrder" style="cursor:pointer"><text>采购单</text></g>
            <g data-oo-domain-node="PurchaseLine" style="cursor:pointer"><text>采购明细</text></g>
          </svg>
          <div data-oo-domain-inspector="PurchaseOrder">
            <div data-oo-field-error="true">明细单价不可为负</div>
            <table><tbody><tr><td>供应商</td><td>关联对象</td><td>必填</td></tr></tbody></table>
            <div data-oo-child-detail-row="PurchaseLine">
              <span>采购明细 (一对多)</span>
              <button type="button" data-oo-goto-child-ot="PurchaseLine">去配字段 →</button>
            </div>
            <button type="button" data-oo-open-add-field="true">＋ 添加字段</button>
          </div>
        </div>

        <!-- Card 1: m0-ledger (detail + embedded form with chips & locked param + unlisted modal btn) -->
        <div data-oo-card-layer="m0-ledger">
          <div>📒 业务台账</div>
          <select data-oo-instance-select="true"><option value="scratch" selected>演练账本</option></select>
          <select data-oo-objectview-actor="true"><option value="int:u1" selected>张明 · 采购员</option></select>
          <div>
            <button type="button" data-oo-objectview-data-tab="true" data-active="true">业务数据</button>
            <button type="button" data-oo-objectview-inbox-tab="true" data-active="false">待办收件箱(1)</button>
          </div>
          <div>
            <button type="button" data-oo-objectview-ot="PurchaseOrder" data-active="true">采购单</button>
            <button type="button" data-oo-launch-governed-action="create_po">＋ 新建采购单</button>
          </div>
          <div data-oo-objectview-catalog="true">
            <button type="button" data-oo-catalog-item="PO-001">PO-001 · 华星机械 · 待审核</button>
          </div>
          <div data-oo-objectview-dossier="true">
            <div data-oo-readonly-field="order_id"><div>单号</div><div>PO-001</div></div>
            <div data-oo-readonly-field="cost"><div>底价 🔒</div><div>🔒 仅授权可见</div></div>
            <div data-oo-master-detail-section="PurchaseLine">
              <div>子明细 · 采购明细</div>
              <button type="button" data-oo-add-child-row="PurchaseLine">＋ 新增采购明细</button>
              <table><tbody>
                <tr><td>电阻 × 100 · ¥50</td><td><button type="button" data-oo-open-child-row="PL-1">查看 →</button></td></tr>
              </tbody></table>
            </div>
            <div data-oo-objectview-actions="true">
              <button type="button" data-oo-launch-governed-action="approve_po">核准通过</button>
            </div>
          </div>
          <div data-oo-embedded-workbench="true">
            <div class="oo-field-box">
              <label class="oo-field-label">所属采购单</label>
              <div data-oo-locked-param="order_id">📌 PO-001（已绑定当前主表）</div>
            </div>
            <div class="oo-field-box">
              <label class="oo-field-label">合规标签<span class="oo-req-star">*</span></label>
              <div data-oo-multi-link-picker="tags">
                <button type="button" data-oo-multi-link-option="tags:ISO" data-selected="true">✓ ISO9001</button>
                <button type="button" data-oo-multi-link-option="tags:ROHS" data-selected="false">ROHS</button>
              </div>
            </div>
            <button type="button" data-oo-submit-action="commit">确认提交</button>
          </div>
          <button type="button">关闭浮层</button>
        </div>

        <!-- Card 2: external-counter -->
        <div data-oo-reception-counter="true" data-oo-card-layer="external-counter">
          <div>💬 接待柜台</div>
          <select data-oo-reception-external-role="true"><option value="customer" selected>🌐 客户</option></select>
          <div data-oo-reception-counter-role="true">客服专员（🤖 数字员工在岗）</div>
          <div>
            <button type="button" data-oo-counter-action-pill="submit_repair" data-active="true">提交报修</button>
          </div>
          <div data-oo-counter-form-pane="true">
            <div data-oo-synced-by-chat="true">
              <div><div><span>设备名称<span class="oo-req-star">*</span></span></div></div>
              <input type="text" data-oo-counter-param="device_name" value="空压机A1" />
            </div>
            <div>
              <div><div><span>服务区域</span></div></div>
              <select data-oo-counter-param="region"><option value="east" selected>华东区</option></select>
            </div>
            <button type="button" data-oo-submit-counter-form="true">提交申请</button>
          </div>
          <div data-oo-counter-chat-pane="true">
            <div data-oo-counter-user-msg="true">我要报修空压机A1漏油</div>
            <div data-oo-turn-phase="PROPOSED">已为您整理好报修申请，请核对确认</div>
            <div data-oo-counter-proposal="true">
              <button type="button" data-oo-confirm-proposal="true">确认提交</button>
            </div>
            <input type="text" data-oo-reception-input="true" placeholder="继续对话补充..." value="" />
            <button type="button" data-oo-send-negotiation-turn="true">发送</button>
          </div>
        </div>

        <!-- Card 3: simtest-report -->
        <div data-oo-simtest-card="WARN">
          <div>🧪 全角色覆盖仿真验收报告</div>
          <span data-oo-simtest-mode="full">全量演练</span>
          <span data-oo-simtest-ledger="sim_01">独立仿真演练账套</span>
          <span data-oo-simtest-dbstats="true">真实落库：12 笔动作 · 新建 4 条 · 状态推进 8 次</span>
          <div data-oo-simtest-warning="true">告警：发现 1 项覆盖风险</div>
          <div data-oo-simtest-scenarios="true">
            <div>逐场景验收明细（共 2 项）</div>
            <div>1. 冷启动主流程 · 通过 · 落库 8 笔</div>
            <div>2. 越权拦截 · 告警 · 待复核</div>
          </div>
          <div data-oo-simtest-counterexamples="true">
            <div>反例：低权限角色触发终审未配置提示说明</div>
          </div>
        </div>
      </div>
    </body>
    </html>"""

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1200, "height": 900})
        page.set_content(html, wait_until="load")

        info0 = page.evaluate(_SCREEN_INSPECT_JS, [0, -1])
        info1 = page.evaluate(_SCREEN_INSPECT_JS, [1, -1])
        info2 = page.evaluate(_SCREEN_INSPECT_JS, [2, -1])
        info3 = page.evaluate(_SCREEN_INSPECT_JS, [3, -1])
        browser.close()

    # 1) BlueprintView
    obs0 = build_screen_observation(step=1, max_steps=48, event_note="open blueprint", screen_info=info0)
    assert isinstance(obs0.view, BlueprintView)
    assert obs0.notice == "明细单价不可为负"
    assert [n.label for n in obs0.view.nodes] == ["采购单", "采购明细"]
    assert obs0.view.inspector is not None and obs0.view.inspector.obj == "PurchaseOrder"
    assert obs0.view.inspector.children[0].goto.startswith("e")
    comp0 = dump_compact(obs0)
    assert comp0["view"]["kind"] == "m1-blueprint"
    assert "inbox" not in comp0["view"] and "right_chat" not in comp0["view"]
    assert "clickables" not in comp0 and "raw_text" not in comp0

    # 2) LedgerView (6-way panel union -> LedgerDataPanel, preserving in/sel=0, detail+embedded_form coexist, extra_btns zero-blind-spot)
    obs1 = build_screen_observation(step=2, max_steps=48, event_note="open ledger", screen_info=info1)
    assert isinstance(obs1.view, LedgerView)
    assert isinstance(obs1.view.panel, LedgerDataPanel)
    assert obs1.view.ledger is not None and obs1.view.ledger.sel == 0
    assert obs1.view.panel.detail is not None
    assert obs1.view.panel.detail.fields["单号"] == "PO-001"
    assert obs1.view.panel.detail.children[0].rows[0].pk == "PL-1"
    assert obs1.view.panel.embedded_form is not None
    chips = obs1.view.panel.embedded_form.fields[1].chips
    assert [c.label for c in chips] == ["ISO9001", "ROHS"]
    assert chips[0].on is True and chips[1].on is False
    comp1 = dump_compact(obs1)
    assert comp1["view"]["ledger"]["sel"] == 0  # integer 0 MUST NOT be pruned as falsy!
    assert "on" not in comp1["view"]["panel"]["embedded_form"]["fields"][1]["chips"][1]
    assert any(b["label"] == "关闭浮层" for b in comp1.get("extra_btns", []))

    # 3) CounterView
    obs2 = build_screen_observation(step=3, max_steps=48, event_note="open counter", screen_info=info2)
    assert isinstance(obs2.view, CounterView)
    assert obs2.view.left_form is not None
    assert obs2.view.left_form.fields[0].label == "设备名称"
    assert obs2.view.left_form.fields[0].req is True
    assert obs2.view.left_form.fields[0].synced is True
    assert obs2.view.left_form.fields[0].in_ == 0
    assert obs2.view.left_form.fields[1].sel == 1
    assert obs2.view.right_chat is not None
    assert len(obs2.view.right_chat.turns) == 2
    assert obs2.view.right_chat.confirm.startswith("e")
    comp2 = dump_compact(obs2)
    assert comp2["view"]["left_form"]["fields"][0]["in"] == 0

    # 4) SimtestView
    obs3 = build_screen_observation(step=4, max_steps=48, event_note="simtest done", screen_info=info3)
    assert isinstance(obs3.view, SimtestView)
    assert obs3.view.verdict == "WARN"
    assert "真实落库" in obs3.view.db_stats
    assert len(obs3.view.scenarios) == 2
    assert len(obs3.view.counterexamples) == 1


def test_vision_mode_off_default_keyframe_dedup_and_visual_audit_merge(tmp_path: Path) -> None:
    """Verify vision_mode defaults to 'off', dedups <=6 keyframes, and merges visual defects cleanly."""
    from scripts.exploratory_agent_judge import (
        DEFAULT_SKILL_PATH,
        DEFAULT_VISION_MODE,
        ExploratoryJudgeReport,
        JudgeDefect,
        VisualAuditReport,
        VisualKeyframe,
        compose_judge_instructions,
        derive_visual_frame_key,
        load_skill_charter,
        merge_visual_audit_into_report,
        record_visual_keyframe,
    )

    assert DEFAULT_VISION_MODE == "off"
    charter = load_skill_charter(DEFAULT_SKILL_PATH)
    instr_off = compose_judge_instructions(charter, max_steps=20, vision_mode="off")
    instr_step = compose_judge_instructions(charter, max_steps=20, vision_mode="per_step")
    assert "无逐步截图的强结构化文本模式" in instr_off
    assert "最新高清截图" in instr_step

    fk1, _ = derive_visual_frame_key(
        {"card_kind": "m1-blueprint", "card_view": {"tabs": [{"label": "对象关系图", "on": True}]}}
    )
    fk2, _ = derive_visual_frame_key(
        {"card_kind": "m0-ledger", "card_view": {"panel": {"section": "data", "detail": {"fields": {"a": "1"}}}}}
    )
    assert fk1 == "m1-blueprint:对象关系图"
    assert fk2 == "m0-ledger:data:detail"

    keyframes: list[VisualKeyframe] = []
    for i in range(8):
        key = "dup:key" if i in (0, 1) else f"k:{i}"
        record_visual_keyframe(
            keyframes,
            VisualKeyframe(
                frame_key=key,
                step=i + 1,
                card_kind="m1-blueprint",
                label=f"L{i}",
                path=tmp_path / f"f{i}.png",
                data_url=f"data:image/png;base64,{i}",
            ),
            max_frames=6,
        )
    assert len(keyframes) == 6
    assert keyframes[0].step == 2  # updated in place on duplicate key

    base_pass = ExploratoryJudgeReport(
        verdict="PASS",
        journey_highlights_zh=["ok"],
        defects=[],
        what_worked_well=["ok"],
        rationale_zh="流程通过",
    )
    assert merge_visual_audit_into_report(base_pass, VisualAuditReport(verdict="PASS")).verdict == "PASS"

    visual_fail = VisualAuditReport(
        verdict="FAIL",
        defects=[JudgeDefect(severity="P1", evidence="业务蓝图 · 对象关系图", why_unreasonable_zh="SVG 节点文字重叠")],
        summary_zh="存在排版遮挡",
    )
    merged = merge_visual_audit_into_report(base_pass, visual_fail)
    assert merged.verdict == "FAIL"
    assert merged.defects[0].evidence.startswith("[VisualAudit]")


def test_screen_inspect_js_uses_visible_chinese_labels_and_projects_human_staff_and_locked_caps() -> None:
    """Ratchet Run-1 projection bug: _SCREEN_INSPECT_JS must read visible table cell role names (never
    data-oo-edit-role-sop English code), read inspector .oo-card-title display label, project human
    rows alongside digital staff without exposing actor_id, and surface locked/copilot notices."""
    from playwright.sync_api import sync_playwright
    from scripts.card_schemas import BlueprintView, LedgerActorsPanel, LedgerView, build_screen_observation, dump_compact
    from scripts.interactive_human_judge import _SCREEN_INSPECT_JS

    html = """<!DOCTYPE html>
    <html lang="zh-CN">
    <body>
      <div id="chat-cards">
        <div data-oo-card-layer="m1-blueprint">
          <div class="oo-seg">
            <button type="button" class="oo-seg-btn" data-active="true">岗位与权限 (2+1)</button>
          </div>
          <div data-oo-domain-inspector="VenueBooking">
            <span class="oo-card-title">业务对象详情 · 场地预订申请</span>
          </div>
          <div data-oo-roles-panel="true">
            <table>
              <tbody>
                <tr>
                  <td><strong>场馆运营专员</strong><div>负责现场核实与锁档</div></td>
                  <td><div data-oo-role-sop-preview="venue_operator">收到来件后核验时段</div><button type="button" data-oo-edit-role-sop="venue_operator">📝 编辑岗位规程</button></td>
                </tr>
                <tr>
                  <td><strong>场馆运营主管</strong></td>
                  <td><button type="button" data-oo-edit-role-sop="venue_manager">📝 编辑岗位规程</button></td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
        <div data-oo-card-layer="m0-ledger">
          <button type="button" data-oo-objectview-actors-tab="true" data-active="true">👤 人员账号 (3)</button>
          <div data-oo-actors-panel="true">
            <div data-oo-actor-onboard-form="true">
              <div data-oo-copilot-readonly-notice="true">🔒 辅助预审（只读模式）已自动收回所有写操作与改账权限</div>
              <label><input type="checkbox" data-oo-cap-checkbox="cap_write" disabled /><span>审核确认（🔒 只读已锁定）</span></label>
              <label><input type="checkbox" data-oo-cap-checkbox="cap_read" checked /><span>查阅台账并留建议</span></label>
              <button type="button" data-oo-submit-onboard="true">确认上岗</button>
            </div>
            <table data-oo-actors-table="true">
              <tbody>
                <tr data-oo-mounted-actor-row="agt-1"><td>老周 🤖 数字员工</td><td>场馆运营主管</td><td><button type="button" data-oo-actor-chat-btn="agt-1">💬 对话</button></td></tr>
                <tr data-oo-human-actor-row="act-lijing"><td>李静 👤 人类</td><td>场馆运营专员</td><td>🟢 在岗</td></tr>
                <tr data-oo-human-actor-row="act-wanghai"><td>王海 👤 人类</td><td>场馆运营主管</td><td>🟢 在岗</td></tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </body>
    </html>"""

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1200, "height": 900})
        page.set_content(html, wait_until="load")
        info0 = page.evaluate(_SCREEN_INSPECT_JS, [0, -1])
        info1 = page.evaluate(_SCREEN_INSPECT_JS, [1, -1])
        browser.close()

    obs0 = build_screen_observation(step=1, max_steps=48, event_note="roles", screen_info=info0)
    assert isinstance(obs0.view, BlueprintView)
    assert obs0.view.inspector is not None and obs0.view.inspector.obj == "场地预订申请"
    assert [r.name for r in obs0.view.roles] == ["场馆运营专员", "场馆运营主管"]
    assert "venue_operator" not in str(dump_compact(obs0))

    obs1 = build_screen_observation(step=2, max_steps=48, event_note="actors", screen_info=info1)
    assert isinstance(obs1.view, LedgerView)
    assert isinstance(obs1.view.panel, LedgerActorsPanel)
    assert "只读模式" in obs1.notice
    assert obs1.view.panel.onboard_form is not None
    assert obs1.view.panel.onboard_form.fields[0].locked is True
    assert obs1.view.panel.onboard_form.fields[1].locked is False
    assert len(obs1.view.panel.staff) == 3
    assert all(s.actor_id == "" for s in obs1.view.panel.staff)
    comp1 = str(dump_compact(obs1))
    assert "agt-1" not in comp1 and "act-lijing" not in comp1



