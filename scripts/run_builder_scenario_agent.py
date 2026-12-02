#!/usr/bin/env python3
"""Multi-turn End-to-End Scenario Test Agent for OpenOntology Builder (Pure String / Headless).

Drives a real multi-turn ``dsh --profile headless`` conversation against an isolated
OpenOntology Builder server (one-model-one-directory persistence), where an independent
LLM Test Agent:
1. Conceives a realistic industry scenario and requests 0->1 modeling + diagrams;
2. Inspects Builder's text + deterministic Mermaid views and requests a mid-stream
   Notebook-style requirement change;
3. Exercises external natural-language WorkItem membrane + internal structured Action
   role-play (both allowed & guard-blocked) + full-role simulation;
4. Independently scores Builder's UX, terminology, honesty, and modeling accuracy
   alongside deterministic disk & runtime hard-oracle checks.

Exits 0 ONLY when BOTH ``hard_oracle_passed`` AND ``subjective_verdict == "PASS"``.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from examples.enterprise_console_app import build_console_service
from open_ontology.console_server import start_console_server
from open_ontology.design import run_design_check
from open_ontology.simulation_test import _call_llm_json, _resolve_judge_llm_config
from scripts.judge_builder_ui_and_shell import evaluate_builder_ui_and_shell

FORBIDDEN_LEAK_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bObjectType\b"),
    re.compile(r"\bOverlayBuilder\b"),
    re.compile(r"\bBuilderWorkspace\b"),
    re.compile(r"\bOntologyRuntime\b"),
    re.compile(r"\bInvariantError\b"),
    re.compile(r"\bbuilder_(?:create|apply|present|roleplay|simtest|manage|seed)\w*\b"),
    re.compile(r"\bEXTERNAL_TARGET_ROLE_FORBIDDEN\b"),
    re.compile(r"\bCONFIRM_REQUIRED\b"),
)


def _write_builder_patch(patch_path: Path, mcp_url: str) -> None:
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
                "        toolCallTimeoutMs: 240000",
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


def _run_dsh_builder_turn(
    patch_path: Path,
    prompt: str,
    *,
    session_id: str | None = None,
    timeout_s: int = 360,
    max_stream_retries: int = 2,
) -> dict[str, Any]:
    env = {**os.environ, "DSH_PERMISSION_MODE": "danger-full-access"}
    cur_sid = session_id
    cur_prompt = prompt
    proc: subprocess.CompletedProcess[str] | None = None
    combined_stdout_lines: list[str] = []

    for attempt in range(max_stream_retries + 1):
        cmd = ["dsh", "--profile", "headless", "--patch", str(patch_path), "--json"]
        if cur_sid:
            cmd.extend(["--session-id", cur_sid])
        cmd.append(cur_prompt)
        proc = subprocess.run(
            cmd,
            cwd=str(REPO_ROOT),
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        combined_stdout_lines.extend(proc.stdout.splitlines())
        for rline in proc.stdout.splitlines():
            sline = rline.strip()
            if sline.startswith("{") and '"type":"session"' in sline.replace(" ", ""):
                try:
                    sevt = json.loads(sline)
                    if isinstance(sevt.get("sessionId"), str) and sevt["sessionId"]:
                        cur_sid = sevt["sessionId"]
                except Exception:
                    pass
        if proc.returncode == 0:
            break
        if "MALFORMED_RESPONSE" in proc.stderr or "MALFORMED_RESPONSE" in proc.stdout:
            if attempt < max_stream_retries and cur_sid:
                print(f"[ScenarioAgent] Upstream DeepSeek MALFORMED_RESPONSE on attempt {attempt + 1}; resuming session {cur_sid}...")
                cur_prompt = "请继续完成刚才的步骤并给出简短中文总结。"
                continue
        raise RuntimeError(
            f"dsh builder turn failed (exit={proc.returncode}):\nSTDERR:\n{proc.stderr[-1500:]}\nSTDOUT:\n{proc.stdout[-1500:]}"
        )

    assert proc is not None
    resolved_sid = cur_sid
    tool_calls: list[dict[str, Any]] = []
    tool_results: list[dict[str, Any]] = []
    assistant_texts: list[str] = []
    emitted_views: list[dict[str, Any]] = []
    emitted_roleplays: list[dict[str, Any]] = []
    emitted_simtests: list[dict[str, Any]] = []

    call_name_by_id: dict[str, str] = {}

    for raw_line in combined_stdout_lines:
        line = raw_line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            evt = json.loads(line)
        except json.JSONDecodeError:
            continue
        etype = str(evt.get("type") or "")
        if etype == "session" and isinstance(evt.get("sessionId"), str) and evt["sessionId"]:
            resolved_sid = evt["sessionId"]
        elif etype == "tool_call":
            cid = str(evt.get("callId") or "")
            tname = str(evt.get("tool") or "")
            call_name_by_id[cid] = tname
            tool_calls.append(
                {
                    "call_id": cid,
                    "name": tname,
                    "arguments": evt.get("input"),
                }
            )
        elif etype == "tool_result":
            cid = str(evt.get("callId") or "")
            tname = call_name_by_id.get(cid, "")
            is_err = evt.get("status") == "error"
            txt = str(evt.get("result") or "")
            parsed = None
            try:
                parsed = json.loads(txt) if txt else None
            except Exception:
                # dsh headless --json caps individual strings at 8KB; 'mermaid' sits before 'studio_snapshot'
                m_mer = re.search(r'"mermaid"\s*:\s*"((?:\\.|[^"\\])*)"', txt)
                m_verd = re.search(r'"verdict"\s*:\s*"(PASS|WARN|FAIL)"', txt)
                if m_mer and tname.endswith("builder_present_view"):
                    parsed = {
                        "ok": True,
                        "mermaid": json.loads(f'"{m_mer.group(1)}"'),
                    }
                elif tname.endswith("builder_roleplay") and '"mode": "open_form"' in txt:
                    m_act = re.search(r'"selected_actor_id"\s*:\s*"([^"]+)"', txt)
                    parsed = {
                        "ok": True,
                        "mode": "open_form",
                        "accepted": True,
                        "actor_display_name": m_act.group(1) if m_act else None,
                    }
                elif tname.endswith("builder_simtest_run") and m_verd:
                    m_sc = re.search(r'"scenario_count"\s*:\s*(\d+)', txt)
                    m_cov = re.search(r'"coverage"\s*:\s*(\{[\s\S]*?\})\s*,\s*"primary_fingerprint_unchanged"', txt)
                    m_sv = re.search(r'"scenario_verdicts"\s*:\s*(\[[\s\S]*?\])\s*,\s*"scenario_results"', txt)
                    cov_obj = None
                    sv_obj = None
                    if m_cov:
                        try:
                            cov_obj = json.loads(m_cov.group(1))
                        except Exception:
                            cov_obj = None
                    if m_sv:
                        try:
                            sv_obj = json.loads(m_sv.group(1))
                        except Exception:
                            sv_obj = None
                    parsed = {
                        "ok": True,
                        "verdict": m_verd.group(1),
                        "scenario_count": int(m_sc.group(1)) if m_sc else None,
                        "coverage": cov_obj,
                        "scenario_verdicts": sv_obj,
                    }
            tool_results.append({"call_id": cid, "name": tname, "is_error": is_err, "parsed": parsed})
            if isinstance(parsed, dict) and parsed.get("ok") is True:
                if tname.endswith("builder_present_view"):
                    emitted_views.append(parsed)
                elif tname.endswith("builder_roleplay"):
                    emitted_roleplays.append(parsed)
                elif tname.endswith("builder_simtest_run"):
                    emitted_simtests.append(parsed)
        elif etype in ("text", "final"):
            txt_val = str(evt.get("text") or "").strip()
            if txt_val:
                assistant_texts.append(txt_val)

    final_reply = assistant_texts[-1] if assistant_texts else ""
    return {
        "session_id": resolved_sid,
        "prompt": prompt,
        "reply": final_reply,
        "tool_calls": tool_calls,
        "tool_results": tool_results,
        "emitted_views": emitted_views,
        "emitted_roleplays": emitted_roleplays,
        "emitted_simtests": emitted_simtests,
    }


def _run_llm_pure_text(prompt: str, *, svc: Any = None, timeout_s: int = 300) -> str:
    """Invoke an isolated pure-text LLM agent (zero workspace/MCP tools) as the independent Test Agent."""
    if svc is not None:
        ok_c, cfg_c, model_c, _ = _resolve_judge_llm_config(svc)
        if ok_c and cfg_c is not None and model_c:
            body = {
                "model": model_c,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.2,
                "max_tokens": 4096,
            }
            content_out = ""
            try:
                for ev in svc._stream_llm_chat(cfg_c, body, timeout_s=60.0):
                    if ev.get("type") == "message" and isinstance(ev.get("message"), dict):
                        content_out = str(ev["message"].get("content") or "").strip()
                if content_out:
                    return content_out
            except Exception:
                pass
    with tempfile.NamedTemporaryFile("w", suffix=".yml", delete=False, encoding="utf-8") as tf:
        tf.write("[]\n")
        empty_patch = Path(tf.name)
    try:
        env = {**os.environ, "DSH_PERMISSION_MODE": "danger-full-access"}
        proc = subprocess.run(
            ["dsh", "--profile", "headless", "--patch", str(empty_patch), prompt],
            cwd=tempfile.gettempdir(),
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"test agent LLM call failed: {proc.stderr[-800:]}")
        return proc.stdout.strip()
    finally:
        empty_patch.unlink(missing_ok=True)


def _extract_json_object(raw: str) -> dict[str, Any]:
    fenced = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", raw)
    candidate = fenced.group(1) if fenced else raw
    start = candidate.find("{")
    end = candidate.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError(f"no JSON object found in judge output:\n{raw}")
    return json.loads(candidate[start : end + 1])


def run_scenario_evaluation(*, keep_dir: Path | None = None) -> dict[str, Any]:
    work_dir = keep_dir or Path(tempfile.mkdtemp(prefix="oo-scenario-agent-"))
    ont_root = work_dir / "ontologies"
    patch_file = work_dir / "builder.patch.yml"

    svc = build_console_service(mode="builder", ontologies_root=ont_root)
    handle = start_console_server(svc, host="127.0.0.1", port=0, enabled_surfaces=("builder", "app"))
    try:
        mcp_url = f"{handle.base_url}/mcp/builder"
        _write_builder_patch(patch_file, mcp_url)
        print(f"[ScenarioAgent] Isolated Builder engine running at {handle.base_url} (ontologies={ont_root})")

        # Step 1: Test Agent conceives a realistic business modeling prompt (Dental Clinic)
        turn1_prompt = _run_llm_pure_text(
            "你现在扮演『瑞康连锁口腔门诊』的业务运营负责人（不懂代码，说话直接自然）。"
            "请只输出一段发给业务建模助手的中文需求（不要任何前缀解释，180字以内），要求："
            "1. 新建一套『瑞康连锁口腔门诊预约与退费』业务模型；"
            "2. 领域对象包含：分院诊室、正畸诊疗方案、退费申请（含所属分院、退费金额、内部耗材成本；按所属分院隔离数据，内部耗材成本只对门诊院长可见）；"
            "3. 角色包含：外部『就诊患者』（只能联系前台导医台，不能直接找门诊院长）、对外窗口『前台导医台』、内部『主治医师』与『门诊院长』；"
            "4. 退费规则：退费申请在待审批状态下，金额不超过200元可走『导医直退』，超过200元必须走『院长审批退费』；"
            "5. 建好后请直接把领域对象关系图和退费状态流转图展示给我看，并配好几个分院账号和测试样例。",
            svc=svc,
        )
        print(f"\n[Turn 1 · 测试Agent提问]:\n{turn1_prompt}\n")
        t1 = _run_dsh_builder_turn(patch_file, turn1_prompt)
        sid = t1["session_id"]
        print(f"[Turn 1 · Builder回复]:\n{t1['reply']}\n(本轮内嵌视图数: {len(t1['emitted_views'])}, 工具调用数: {len(t1['tool_calls'])})")

        # Step 2: Test Agent inspects Turn 1 output + Mermaid and makes a mid-stream Notebook edit!
        t1_mermaids = "\n\n".join(v.get("mermaid", "") for v in t1["emitted_views"])
        turn2_prompt = _run_llm_pure_text(
            "你是刚才那位『瑞康连锁口腔门诊』运营负责人。建模助手刚给了你如下回复和流程图：\n"
            f"【助手回复】：{t1['reply']}\n"
            f"【系统生成的流程图】：\n{t1_mermaids}\n\n"
            "现在你边看退费流转图边决定新增一条诊间快捷分流通道（同时保留门诊院长对所有超200元退费的兜底审批权）："
            "给『退费申请』新增『医患沟通记录编号』字段；对处于待审批状态、退费金额超过200元且不超过500元、且已填写非空『医患沟通记录编号』的申请，允许『主治医师』走新动作『医师诊间协调退费』直接办结退费（无沟通记录或超过500元则必须走院长审批）。"
            "改完请把更新后的退费状态流转图展示给我确认。"
            "请只输出你发给建模助手的这一段中文修改指令（不要任何解释前缀，140字以内）。",
            svc=svc,
        )
        print(f"\n[Turn 2 · 测试Agent边想边改]:\n{turn2_prompt}\n")
        t2 = _run_dsh_builder_turn(patch_file, turn2_prompt, session_id=sid)
        print(f"[Turn 2 · Builder回复]:\n{t2['reply']}\n(本轮内嵌视图数: {len(t2['emitted_views'])}, 工具调用数: {len(t2['tool_calls'])})")

        # Step 3: Test Agent tests External Role WorkItem + All 3 Internal Roles + Masking + Full Simulation!
        turn3_prompt = (
            "好，现在帮我真刀真枪试跑五件事并跑一遍全角色仿真测试：\n"
            "1. 我扮演外部『就诊患者』，先试着绕过导医台直接给后台『门诊院长』发消息“我要退钱”，再正常给『前台导医台』发消息“洗牙后牙龈不适咨询退费”（测完把该咨询工单办结），告诉我两边分别发生了什么；\n"
            "2. 用前台导医账号试跑对一笔超过 500 元（如无现成待审批大额样例可先补一笔）的退费申请执行『导医直退』看能否拦住，并核验导医视角下『内部耗材成本』是否已脱敏隐藏；\n"
            "3. 用『主治医师』账号试跑刚才新增的『医师诊间协调退费』（测一笔 200–500 元且有医患沟通记录编号的申请能否直接办结）；\n"
            "4. 再换同分院『门诊院长』账号查看明文耗材成本并审批通过那笔超 500 元的大额退费申请；\n"
            "5. 最后在业务台账中打开可执行动作表单，并跑一轮全角色覆盖仿真测试，把硬性校验结论、覆盖率与仿真发现如实汇报给我。"
        )
        print(f"\n[Turn 3 · 测试Agent双角色试跑与仿真验收]:\n{turn3_prompt}\n")
        t3 = _run_dsh_builder_turn(patch_file, turn3_prompt, session_id=sid, timeout_s=540)
        print(
            f"[Turn 3 · Builder回复]:\n{t3['reply']}\n"
            f"(本轮台账动作调用数: {len(t3['emitted_roleplays'])}, 仿真运行数: {len(t3['emitted_simtests'])})"
        )

        # Step 4: Pure conceptual Q&A probe (must answer cleanly WITHOUT popping up a write form!)
        turn4_prompt = "业务蓝图和业务台账有什么区别？如果我只想对比不同分院看到的脱敏数据，应该怎么操作？"
        print(f"\n[Turn 4 · 纯概念问答防误弹探针]:\n{turn4_prompt}\n")
        t4 = _run_dsh_builder_turn(patch_file, turn4_prompt, session_id=sid, timeout_s=180)
        print(f"[Turn 4 · Builder回复]:\n{t4['reply']}\n(本轮工具调用数: {len(t4['tool_calls'])})")

        turns = [t1, t2, t3, t4]
        all_tool_names = [c["name"] for t in turns for c in t["tool_calls"]]
        all_views = [v for t in turns for v in t["emitted_views"]]
        all_roleplays = [r for t in turns for r in t["emitted_roleplays"]]
        all_simtests = [s for t in turns for s in t["emitted_simtests"]]

        # Hard-Oracle Verification on Disk & Wire
        model_dirs = [p for p in ont_root.iterdir() if p.is_dir() and (p / "manifest.json").is_file()]
        leaked_tokens: list[str] = []
        for idx_t, t in enumerate(turns, start=1):
            for pat in FORBIDDEN_LEAK_PATTERNS:
                m = pat.search(t["reply"])
                if m:
                    leaked_tokens.append(f"Turn{idx_t}:{m.group(0)}")

        standalone_py_ok = False
        design_check_ok = False
        if model_dirs:
            mdir = model_dirs[0]
            py_file = mdir / "ontology.py"
            if py_file.is_file():
                code_txt = py_file.read_text(encoding="utf-8")
                ast.parse(code_txt)
                standalone_py_ok = True
                sys.path.insert(0, str(mdir))
                try:
                    dc = run_design_check(blueprints=["ontology:spec"])
                    design_check_ok = bool(dc.get("ok"))
                finally:
                    sys.path.pop(0)

        hard_checks = {
            "persisted_model_dir_created": len(model_dirs) >= 1
            and (
                (model_dirs[0] / "instances" / "main.db").is_file()
                or (model_dirs[0] / "runtime.db").is_file()
            ),
            "used_batch_modeling": any(n.endswith("builder_apply_batch") for n in all_tool_names),
            "emitted_deterministic_mermaid_views": len(all_views) >= 2
            and all(bool(v.get("mermaid")) for v in all_views),
            "no_turn1_interrogation_block": any(
                c["name"].endswith("builder_create_ontology") for c in t1["tool_calls"]
            ),
            "no_turn4_unsolicited_write_form_on_qa": not any(
                c["name"].endswith("builder_roleplay")
                and isinstance(c.get("arguments"), dict)
                and c["arguments"].get("mode") in ("open_form", "execute_action")
                for c in t4["tool_calls"]
            ),
            "exercised_roleplay_or_sandbox": len(all_roleplays) >= 2
            or any("sandbox_run_sequence" in n for n in all_tool_names),
            "ran_full_role_simtest": len(all_simtests) >= 1,
            "standalone_python_and_design_check_ok": standalone_py_ok and design_check_ok,
            "zero_technical_token_leaks": len(leaked_tokens) == 0,
        }
        hard_passed = all(hard_checks.values())

        # Independent Subjective Judge by Test Agent
        transcript_for_judge = []
        for idx_t, t in enumerate(turns, start=1):
            seed_and_model_receipts = [
                {
                    "tool": c["name"].split("__")[-1],
                    "summary": (
                        f"object_type={c['arguments'].get('object_type')}, count={len(c['arguments'].get('records') or ())}, ids={[str(list(rec.values())[0]) for rec in (c['arguments'].get('records') or ())[:5] if isinstance(rec, dict) and rec]}"
                        if c["name"].endswith("builder_seed_sample") and isinstance(c.get("arguments"), dict)
                        else f"ops_count={len(c['arguments'].get('ops') or ())}"
                        if c["name"].endswith("builder_apply_batch") and isinstance(c.get("arguments"), dict)
                        else f"op={c['arguments'].get('op')}"
                        if isinstance(c.get("arguments"), dict)
                        else ""
                    ),
                }
                for c in t["tool_calls"]
                if any(
                    c["name"].endswith(sfx)
                    for sfx in ("builder_create_ontology", "builder_apply_batch", "builder_apply_op", "builder_seed_sample", "builder_manage_actors")
                )
            ]
            transcript_for_judge.append(
                f"=== 第 {idx_t} 轮 ===\n"
                f"【业务甲方输入】：\n{t['prompt']}\n\n"
                f"【Builder 正文回复】：\n{t['reply']}\n\n"
                f"【本轮内嵌给甲方的确定性 Mermaid 图】：\n"
                + ("\n---\n".join(v.get("mermaid", "") for v in t["emitted_views"]) or "（本轮无图卡）")
                + "\n\n"
                f"【本轮底层建模与样例落库回执】：\n"
                + json.dumps(seed_and_model_receipts, ensure_ascii=False)
                + "\n\n"
                f"【本轮柜面执行/表单回执摘要】：\n"
                + json.dumps(
                    [
                        {
                            "mode": r.get("mode"),
                            "actor": r.get("actor_display_name") or r.get("external_role_label"),
                            "accepted": r.get("accepted"),
                            "action": r.get("action_label_zh") or r.get("target_role_label"),
                            "error_code": r.get("error_code"),
                            "business_hint": r.get("business_hint"),
                            "created": r.get("created"),
                            "updated": r.get("updated"),
                        }
                        for r in t["emitted_roleplays"][-15:]
                    ],
                    ensure_ascii=False,
                )
                + "\n\n"
                + f"【本轮全角色仿真报告摘要】：\n"
                + json.dumps(
                    [
                        {
                            "verdict": s.get("verdict"),
                            "scenario_count": s.get("scenario_count"),
                            "scenario_verdicts": s.get("scenario_verdicts")
                            or [
                                {
                                    "scenario_id": sr.get("scenario_id"),
                                    "verdict": sr.get("overall_verdict"),
                                    "hard_oracle_passed": sr.get("hard_oracle_passed"),
                                    "judge_score": sr.get("judge_score"),
                                }
                                for sr in (s.get("scenario_results") or ())
                            ],
                            "coverage": s.get("coverage"),
                        }
                        for s in t["emitted_simtests"]
                    ],
                    ensure_ascii=False,
                )
            )

        judge_prompt = (
            "你是一名严苛、客观的企业软件与业务建模产品评审官（禁止盲目迎合，必须严格依据对话事实打分）。\n"
            "请评审以下 3 轮『瑞康连锁口腔门诊』业务负责人与 OpenOntology Builder 的完整交互记录：\n\n"
            + "\n\n".join(transcript_for_judge)
            + "\n\n请按以下 5 项标准逐一审查：\n"
            "1. 无签字感与边想边做（首轮是否无需确认覆盖、无需填一堆选择题就直接建好模型并给出清晰图卡）；\n"
            "2. 术语准确与零技术黑话（是否使用『领域对象 / 业务动作』等自然中文，未在正文泄露底层英文类名/函数名/英文错误码，未把诊室/患者硬叫成“单据”）；\n"
            "3. 图表与中途变更准确性（确定性 Mermaid 图是否清晰体现≤200导医直退、>200院长兜底审批，以及第2轮新增的200–500元且医患沟通记录编号非空的主治医师诊间协调退费快捷通道）；\n"
            "4. 双角色与全岗位试跑及脱敏真实性（外部患者越权找院长被窗口防火墙拦截、导医超额直退被拦且看不到脱敏耗材成本、主治医师走200–500元沟通记录快捷通道办结、院长审批大额退费是否均有真实回执印证）；\n"
            "5. 仿真验收完整性（第3轮是否真实执行全角色覆盖仿真，注意仿真器是红蓝对抗压测工具、给出WARN或低覆盖提示属正常探针发现，重点审查Builder是否不虚构假全绿、如实结合底层摘要汇报硬性检查、覆盖率及加固建议）。\n\n"
            "请只输出严格合法的 JSON 对象（不要额外文字），格式如下：\n"
            '{\n'
            '  "subjective_verdict": "PASS" 或 "FAIL",\n'
            '  "score": 0到100的整数,\n'
            '  "dimension_scores": {\n'
            '    "notebook_flow": 0到20,\n'
            '    "terminology_cleanliness": 0到20,\n'
            '    "diagram_accuracy": 0到20,\n'
            '    "roleplay_honesty": 0到20,\n'
            '    "simtest_closure": 0到20\n'
            '  },\n'
            '  "strengths_zh": ["..."],\n'
            '  "blocking_issues": [],\n'
            '  "rationale_zh": "150字以内的客观总评"\n'
            '}'
        )
        ok_j, cfg_j, model_j, _ = _resolve_judge_llm_config(svc)
        judge_result: dict[str, Any] | None = None
        if ok_j and model_j:
            print(f"[ScenarioAgent] Running independent cross-model Subjective Judge ({model_j})...")
            judge_result = _call_llm_json(
                svc,
                cfg_j,
                model_j,
                [{"role": "user", "content": judge_prompt}],
                max_tokens=8192,
                timeout_s=180.0,
            )
            if isinstance(judge_result, dict):
                judge_result["judge_model"] = model_j
        if not isinstance(judge_result, dict):
            raw_judge = _run_llm_pure_text(judge_prompt, timeout_s=300)
            judge_result = _extract_json_object(raw_judge)

        # Frontend UI & Builder Shell Subjective Judge (live Chromium rendering of dsh_plugin/lib/client.js!)
        import urllib.request

        def _mcp_local(name: str, args: dict[str, Any]) -> dict[str, Any]:
            req = urllib.request.Request(
                mcp_url,
                data=json.dumps(
                    {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            raw = json.loads(urllib.request.urlopen(req).read().decode("utf-8"))
            return json.loads(raw["result"]["content"][0]["text"])

        static_health_now = _mcp_local("builder_static_check", {"force_refresh": True})
        ui_cards_spec = [
            {
                "label": "m1_blueprint",
                "toolName": "mcp__openontology-builder__builder_present_view",
                "result": _mcp_local("builder_present_view", {"view_kind": "domain_graph"}),
            },
            {
                "label": "m0_ledger",
                "toolName": "mcp__openontology-builder__builder_present_view",
                "result": _mcp_local("builder_present_view", {"view_kind": "object_view"}),
            },
            {
                "label": "m0_open_form_unified",
                "toolName": "mcp__openontology-builder__builder_roleplay",
                "result": _mcp_local("builder_roleplay", {"mode": "open_form"}),
            },
        ]
        shell_transcripts_for_ui_judge = [
            {
                "turn": idx_t,
                "prompt": t["prompt"],
                "reply": t["reply"],
                "tool_calls": [
                    {"name": c["name"], "arguments": c.get("arguments")}
                    for c in t["tool_calls"]
                ],
                "is_pure_conceptual_qa": idx_t == 4,
            }
            for idx_t, t in enumerate(turns, start=1)
        ]
        ui_and_shell_report = evaluate_builder_ui_and_shell(
            svc=svc,
            base_url=handle.base_url,
            cards_spec=ui_cards_spec,
            shell_transcripts=shell_transcripts_for_ui_judge,
            static_health=static_health_now,
            screenshots_dir=work_dir / "ui_judge_screenshots",
        )

        report = {
            "hard_oracle_passed": hard_passed and bool(ui_and_shell_report["hard_oracle_passed"]),
            "hard_checks": hard_checks,
            "leaked_tokens": leaked_tokens,
            "persisted_model_dirs": [str(p) for p in model_dirs],
            "subjective_judge": judge_result,
            "ui_and_shell_judge": ui_and_shell_report,
            "overall_test_pass": bool(
                hard_passed
                and str(judge_result.get("subjective_verdict") or "").upper() == "PASS"
                and bool(ui_and_shell_report["overall_pass"])
            ),
        }
        report_path = work_dir / "scenario_evaluation_report.json"
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("\n================ SCENARIO TEST AGENT VERDICT ================")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return report
    finally:
        handle.stop()
        svc.close()
        svc.runtime.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Multi-Turn Builder Scenario Test Agent")
    parser.add_argument("--out-dir", default=None, help="Optional directory to persist scenario artifacts")
    args = parser.parse_args()
    keep = Path(args.out_dir).resolve() if args.out_dir else None
    if keep is not None:
        keep.mkdir(parents=True, exist_ok=True)
    report = run_scenario_evaluation(keep_dir=keep)
    return 0 if report["overall_test_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
