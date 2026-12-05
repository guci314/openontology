"""Regression & packaging verification tests for self-contained DSH distribution."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import zipfile

import pytest

from open_ontology.builder_mcp import BuilderMCPServer

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_business_pack_matches_examples_business_ontology() -> None:
    """Packaged M1 business_pack must stay parity-aligned with examples.business_ontology."""
    from examples import business_ontology as ex_bus
    from open_ontology_builder import business_pack as pkg_bus

    assert set(pkg_bus.spec.object_types) == set(ex_bus.spec.object_types)
    assert set(pkg_bus.spec.invariants) == set(ex_bus.spec.invariants)
    assert set(pkg_bus.spec.transition_invariants) == set(ex_bus.spec.transition_invariants)
    assert pkg_bus.spec.display["objects"] == ex_bus.spec.display["objects"]
    assert pkg_bus._WORK_CARD_TRANSITIONS == ex_bus._WORK_CARD_TRANSITIONS


def test_standalone_builder_console_seeds_templates_and_runs_without_examples(tmp_path: Path) -> None:
    """Standalone Builder console seeds clean starter templates on first launch and runs ValueObjects cleanly."""
    from scripts.build_dsh_plugin_bundle import _stage_template_model
    from open_ontology_builder.server import build_standalone_builder_console

    tpl_dir = tmp_path / "templates"
    _stage_template_model(
        REPO_ROOT / "ontologies" / "customer_repair_settlement",
        tpl_dir / "customer_repair_settlement",
    )
    ont_root = tmp_path / "user_ontologies"
    svc = build_standalone_builder_console(
        ontologies_root=ont_root,
        templates_dir=tpl_dir,
        seed_templates=True,
    )
    srv = BuilderMCPServer(svc)
    try:
        listed = json.loads(srv.call_tool("builder_list_ontologies", {})["content"][0]["text"])
        assert listed["ok"] is True
        ids = {m["model_id"] for m in listed["ontologies"]}
        assert "customer_repair_settlement" in ids

        sw = json.loads(srv.call_tool("builder_switch_ontology", {"model_id": "customer_repair_settlement"})["content"][0]["text"])
        assert sw["ok"] is True

        sc = json.loads(srv.call_tool("builder_static_check", {"force_refresh": True})["content"][0]["text"])
        assert sc["verdict"] == "HEALTHY", sc
        assert (sc.get("advisory_warnings") or []) == [], sc

        res = json.loads(
            srv.call_tool(
                "builder_roleplay",
                {
                    "mode": "execute_action",
                    "actor_id": "svc01",
                    "action_name": "submit_repair_request",
                    "params": {
                        "request_id": "RR-DIST-1",
                        "contact": {"customer_name": "测试用户", "contact_phone": "13800138000"},
                        "service_address": "北京市海淀区中关村 1 号",
                        "product_model": "M-100",
                        "fault_desc": "面板无显示",
                        "urgency": "一般",
                        "report_time": "2026-12-06 09:30",
                    },
                },
            )["content"][0]["text"]
        )
        assert res["accepted"] is True, res
    finally:
        svc.close()
        svc.runtime.close()


def test_build_dsh_plugin_bundle_and_cross_platform_host_helpers(tmp_path: Path) -> None:
    """Build full .tgz bundle and verify cross-platform Node host helpers + skill registration."""
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("node binary not installed")

    from scripts.build_dsh_plugin_bundle import build_bundle

    info = build_bundle(out_dir=tmp_path, pack=True)
    wheel_path = Path(str(info["wheel_path"]))
    tgz_path = Path(str(info["tarball_path"]))
    assert wheel_path.is_file()
    assert tgz_path.is_file()
    assert int(info["tarball_bytes"]) < 5 * 1024 * 1024

    with zipfile.ZipFile(wheel_path, "r") as zf:
        wnames = set(zf.namelist())
        assert "open_ontology/schema.sql" in wnames
        assert "open_ontology/ui_display.json" in wnames
        assert "open_ontology_builder/server.py" in wnames
        assert "open_ontology_builder/business_pack.py" in wnames

    with tarfile.open(tgz_path, "r:gz") as tf:
        tnames = {m.name for m in tf.getmembers()}
        assert "package/lib/index.js" in tnames
        assert "package/lib/client.js" in tnames
        assert "package/cordis.patch.yml" in tnames
        assert "package/skills/ontology-builder/SKILL.md" in tnames
        assert "package/templates/customer_repair_settlement/manifest.json" in tnames
        assert "package/templates/equipment_maintenance_core/manifest.json" in tnames
        assert not any("scratch.db" in n or "__pycache__" in n for n in tnames)

    # Verify Node host plugin exports, Windows CRLF skill parsing, Windows paths, and external health hook
    plugin_index_url = (REPO_ROOT / "dsh_plugin" / "lib" / "index.js").as_uri()
    js_probe = f"""
import assert from "node:assert/strict";
import http from "node:http";
import {{
  name,
  parseSkillMarkdown,
  buildAugmentedPath,
  venvPythonPath,
  resolveBundledPaths,
  checkEngineHealthy,
  apply,
}} from {json.dumps(plugin_index_url)};

assert.equal(name, "openontology-builder");

// Windows CRLF frontmatter parsing
const crlf = "---\\r\\nname: ontology-builder\\r\\ndescription: 中文建模描述\\r\\nwhenToUse: 新建模型\\r\\nuser-invocable: true\\r\\n---\\r\\n# Body\\r\\nHello\\r\\n";
const parsed = parseSkillMarkdown(crlf);
assert.equal(parsed.name, "ontology-builder");
assert.equal(parsed.description, "中文建模描述");
assert.equal(parsed.whenToUse, "新建模型");
assert.equal(parsed.userInvocable, true);
assert.equal(parsed.body, "# Body\\nHello");

// Windows & POSIX path helpers
assert.equal(
  venvPythonPath("C:\\\\Users\\\\alice\\\\.openontology\\\\venv", "win32"),
  "C:\\\\Users\\\\alice\\\\.openontology\\\\venv\\\\Scripts\\\\python.exe"
);
assert.equal(
  venvPythonPath("/home/alice/.openontology/venv", "linux"),
  "/home/alice/.openontology/venv/bin/python"
);
const winPath = buildAugmentedPath({{ Path: "C:\\\\Windows\\\\System32" }}, "win32", "C:\\\\Users\\\\alice");
assert.ok(winPath.includes(";"));
assert.ok(winPath.includes("C:\\\\Users\\\\alice\\\\.local\\\\bin"));
assert.ok(winPath.endsWith("C:\\\\Windows\\\\System32"));

const bundled = resolveBundledPaths({json.dumps(plugin_index_url)});
assert.ok(bundled.skillFile && bundled.skillFile.endsWith("SKILL.md"));
assert.ok(bundled.wheelFile && bundled.wheelFile.endsWith(".whl"));
assert.ok(bundled.templatesDir && bundled.templatesDir.endsWith("templates"));

// Ephemeral healthy server -> apply() reuses engine and registers skill
const srv = http.createServer((req, res) => {{
  res.writeHead(200, {{ "Content-Type": "application/json" }});
  res.end('{{"ok":true}}');
}});
await new Promise((resolve) => srv.listen(0, "127.0.0.1", resolve));
const addr = srv.address();
const port = typeof addr === "object" && addr ? addr.port : 0;
try {{
  assert.equal(await checkEngineHealthy(`http://127.0.0.1:${{port}}/api/builder/blueprint-view`, 1000), true);
  const registered = [];
  const effects = [];
  const mockCtx = {{
    logger: {{ info() {{}}, warn() {{}} }},
    inject(deps, cb) {{
      assert.deepEqual(deps, ["skills"]);
      cb({{
        skills: {{
          register(skill) {{
            registered.push(skill);
            return () => {{}};
          }},
        }},
      }});
    }},
    effect(fn, label) {{
      effects.push(label);
    }},
  }};
  await apply(mockCtx, {{ mode: "external", host: "127.0.0.1", port }});
  assert.equal(registered.length, 1);
  assert.equal(registered[0].name, "ontology-builder");
  assert.equal(registered[0].source, "plugin:dsh-openontology-builder");
  assert.equal(registered[0].invocation.modelInvocable, true);
  assert.equal(registered[0].invocation.userInvocable, true);
}} finally {{
  await new Promise((resolve) => srv.close(resolve));
}}
console.log("HOST_JS_PROBES_OK");
"""
    proc = subprocess.run(
        [node_bin, "--input-type=module", "-e", js_probe],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "HOST_JS_PROBES_OK" in proc.stdout
