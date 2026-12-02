from __future__ import annotations

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def test_global_adversarial_eval_skill_is_100_percent_domain_agnostic() -> None:
    skill_path = Path("/Users/guci/.gemini/config/skills/adversarial-eval-loop/SKILL.md")
    assert skill_path.is_file()
    txt = skill_path.read_text(encoding="utf-8")
    for forbidden in (
        "OpenOntology",
        "open_ontology",
        "WorkItem",
        "OverlayBuilder",
        "RoleInbox",
        "builder_apply_batch",
        "RepairRequest",
    ):
        assert forbidden not in txt, f"Global skill must stay domain-agnostic, found {forbidden!r}"


def test_repo_builder_qa_charter_isolated_from_sut_skills_and_free_of_code_terms() -> None:
    charter_path = REPO_ROOT / "scripts" / "eval_skills" / "builder_qa.md"
    assert charter_path.is_file()
    assert charter_path.parent.name != "skills"
    assert not (REPO_ROOT / "skills" / "builder_qa.md").exists()
    txt = charter_path.read_text(encoding="utf-8")
    assert "纯人工冷启动业务闭环" in txt
    assert "挂载数字员工" in txt
    assert "人员账号" in txt
    assert "按岗位规程自动处理待办" in txt
    for code_term in (
        "WorkItem",
        "RoleInbox",
        "OverlayBuilder",
        "builder_apply_batch",
        "SQLiteSession",
        "ActorAdapter",
        "COPILOT",
        "AUTO",
    ):
        assert code_term not in txt, f"QA charter leaked internal term {code_term!r}"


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
