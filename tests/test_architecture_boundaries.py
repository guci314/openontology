"""架构红线统一门禁测试（Track A · 8 道结构性自动门禁）。

覆盖两类架构反污染、Pure Runtime 依赖收敛与标准域零互耦红线：
1. 门禁 1（技术不污染业务 · 动态发现 + AST 导入白名单 + 禁动态导入）：动态发现仓库内全部
   纯 M1 本体声明模块，禁止直接/间接/动态 import ``OntologyRuntime``、执行传输、IO、OS 或外部系统库；
2. 门禁 2（M1 不污染 M2 · 递归边界 + 禁动态导入 + 运行时子类白名单）：递归扫描 ``open_ontology/**/*.py``，
   严禁静态或动态反向引用 ``examples``、严禁非豁免模块引入传输 I/O、通过 AST 与运行时递归
   ``ObjectType.__subclasses__()`` 校验唯一允许定义实体子类的模块仅为元自举治理与平台元本体；
3. 门禁 3（动态 M1 结构词表反向扫描 + 供应商词禁令）：动态加载仓库内全部 M1 本体注册词表，
   词边界正则反向扫描 ``open_ontology/**`` 代码、非 docstring 字符串与 ``ui_display.json``，并封杀
   任何供应商耦合标识；
4. 门禁 4（M2 跨领域盲测）：使用完全虚构领域（``Starship / WarpCore / Sector``）
   端到端跑通 ``OntologyRuntime`` / ``OntologyMCTSPlanner`` / ``describe_tbox`` / ``export_spec_blueprint`` / ``OverlayBuilder``；
5. 门禁 5（纯同步无挂起 M2 铁笼）：校验 ``open_ontology/schema.sql`` 六表结构及动作账本状态约束仅允许
   ``('COMMITTED', 'REVERTED', 'REJECTED')``，并校验 ``open_ontology/**`` 对退役 M2 挂起/两相审批符号零命中；
6. 门禁 6（Pure Runtime 零例外铁笼）：锁定 ``open_ontology`` 10 模块纯同步闭环，严禁延迟加载/引用 Design-Time、
   Workshop、MCTS/MPC、ModelViews、Overlay 或 Blueprint；
7. 门禁 7（常识细腰零耦合域间隔离）：动态发现全部 ``examples/std_*_ontology.py``，强制非 ``std_core_ontology``
   标准域模块零同级交叉导入、声明式蓝图 ``imports`` 与 ``relations.target_type`` 严格收束于本域对象与常识细腰核心；
8. 门禁 8（Code-First 动力学三分法与 DOAL/Z3/M2.5 退役铁笼）：确认 ``OntologySpec.action`` 与 ``declare_rule_action``
   彻底移除、全仓零 ``.action(`` AST 注册残留、零 ``z3``/``prover``/``contract_gate``/``dsl`` 残留、
   ``blueprint.py <= 550`` 行纯只读投影、``overlay.py <= 350`` 行单调扩展、``runtime.py <= 1,335`` 行，
   所有本体动作实现归属原生 Python ``edit_function``。
"""

from __future__ import annotations

import ast
import importlib
import json
import pkgutil
import re
from pathlib import Path

from pydantic import BaseModel

import open_ontology
from open_ontology import Actor, InvariantError, OntologyRuntime, OntologySpec
from open_ontology.blueprint import DeclarativeBlueprint, export_spec_blueprint
from open_ontology.mcts import OntologyMCTSPlanner
from open_ontology.model_views import describe_tbox
from open_ontology.overlay import OverlayBuilder
from open_ontology.spec import ObjectProperty, ObjectType, OntologyObject

REPO_ROOT = Path(__file__).resolve().parents[1]
PKG_ROOT = REPO_ROOT / "open_ontology"

M1_ONTOLOGY_MODULES: tuple[tuple[str, str], ...] = (
    ("examples.business_ontology", "spec"),
    ("examples.kanban", "spec"),
    ("examples.dev_factory_ontology", "spec"),
    ("examples.cold_chain_ontology", "spec"),
    ("examples.steel_mdm_ontology", "spec"),
    ("examples.saas_unplug_ontology", "build_saas_ontology_spec"),
    ("examples.mcts_world_model_ontology", "spec"),
    ("examples.osv2_governance_ontology", "osv2_spec"),
    ("examples.o2c_ontology", "spec"),
    ("examples.odoo_orders_ontology", "spec"),
    ("examples.crm_unplug_ontology", "spec"),
    ("examples.std_core_ontology", "spec"),
    ("examples.std_crm_ontology", "spec"),
    ("examples.std_o2c_ontology", "spec"),
    ("examples.std_p2p_ontology", "spec"),
    ("examples.std_p2m_ontology", "spec"),
    ("examples.std_r2r_ontology", "spec"),
    ("examples.std_h2r_ontology", "spec"),
    ("examples.steel_mdm_plugin", "spec"),
)

_ALLOWED_M1_STDLIB_AND_SDK = frozenset(
    {
        "__future__",
        "collections",
        "dataclasses",
        "datetime",
        "decimal",
        "enum",
        "math",
        "time",
        "typing",
        "uuid",
        "pydantic",
        "open_ontology.spec",
        "open_ontology.inbox",
        "open_ontology.blueprint",
        "open_ontology.overlay",
        "examples.business_ontology",
        "examples.std_core_ontology",
    }
)

_FORBIDDEN_TECH_ROOTS = frozenset(
    {
        "sqlite3",
        "urllib",
        "http",
        "socket",
        "subprocess",
        "requests",
        "httpx",
        "os",
        "pathlib",
        "sys",
        "shutil",
        "open_ontology.runtime",
        "open_ontology.http_server",
        "open_ontology.workshop",
        "open_ontology.execution",
        "open_ontology.webhooks",
        "open_ontology.ingestion",
    }
)

_TRANSPORT_EXEMPT_FILES = frozenset(
    {
        PKG_ROOT / "http_server.py",
        PKG_ROOT / "mcp_server.py",
        PKG_ROOT / "console_server.py",
        PKG_ROOT / "workshop.py",
        PKG_ROOT / "meta_admin.py",
        PKG_ROOT / "webhooks.py",
    }
)


_VENDOR_WORD_RE = re.compile(
    r"(?<![A-Za-z0-9_])(odoo|bottlecrm|feishu|lark|salesforce|erpnext)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)

_RETIRED_M2_STAGING_SYMBOLS: tuple[str, ...] = (
    "PENDING_APPROVAL",
    "AUDIT_STATUS_PENDING",
    "ApprovalGateAspect",
    "settle_approval",
    "approve_action",
    "reject_action",
    "approval_rule",
    "approver_roles",
    "post_approval",
)


_DYNAMIC_IMPORT_EXEMPT_FILES = frozenset(
    {
        (PKG_ROOT / "design.py").resolve(),
    }
)


def _iter_kernel_py_files() -> list[Path]:
    return sorted(
        p for p in PKG_ROOT.rglob("*.py") if "__pycache__" not in p.parts
    )


def _find_dynamic_imports(tree: ast.AST) -> list[tuple[int, str]]:
    """Detect ``importlib.import_module``, ``import_module``, and ``__import__`` calls."""
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            if isinstance(fn, ast.Name) and fn.id in ("import_module", "__import__"):
                hits.append((node.lineno, f"{fn.id}()"))
            elif isinstance(fn, ast.Attribute) and fn.attr in ("import_module", "__import__"):
                hits.append((node.lineno, f"{ast.unparse(fn)}()"))
            elif (
                isinstance(fn, ast.Name)
                and fn.id == "getattr"
                and len(node.args) >= 2
                and isinstance(node.args[1], ast.Constant)
                and node.args[1].value in ("import_module", "__import__")
            ):
                hits.append((node.lineno, f"getattr(..., {node.args[1].value!r})()"))
    return hits


def _docstring_node_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            if (
                node.body
                and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)
            ):
                ids.add(id(node.body[0].value))
    return ids


# ---------------------------------------------------------------------------
# Gate 1: M1 纯业务声明层 动态发现 + AST 导入白名单 + 禁动态导入
# ---------------------------------------------------------------------------
def test_gate1_m1_ontologies_strict_ast_import_whitelist() -> None:
    """所有纯 M1 本体声明模块自动被纳管，且只能依赖数据类型库与 open_ontology.spec。"""
    discovered_m1 = {
        f"examples.{p.stem}"
        for p in (REPO_ROOT / "examples").glob("*_ontology.py")
    } | {"examples.kanban", "examples.steel_mdm_plugin"}
    registered_m1 = {mod_name for mod_name, _ in M1_ONTOLOGY_MODULES}
    assert discovered_m1 == registered_m1, (
        "M1 本体自动发现清单与 M1_ONTOLOGY_MODULES 不一致："
        f"missing={sorted(discovered_m1 - registered_m1)}, extra={sorted(registered_m1 - discovered_m1)}"
    )

    for mod_name, _ in M1_ONTOLOGY_MODULES:
        rel_path = Path(*mod_name.split(".")).with_suffix(".py")
        path = REPO_ROOT / rel_path
        assert path.is_file(), f"缺少纯 M1 模块 {rel_path}"

        source = path.read_text(encoding="utf-8")
        assert "OntologyRuntime" not in source, (
            f"M1 本体 {rel_path} 不得引用或构造 OntologyRuntime"
        )

        tree = ast.parse(source, filename=str(rel_path))
        dyn_hits = _find_dynamic_imports(tree)
        assert dyn_hits == [], f"M1 本体 {rel_path} 禁止动态导入绕过：{dyn_hits}"

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    assert root in _ALLOWED_M1_STDLIB_AND_SDK, (
                        f"M1 本体 {rel_path} 禁止 import {alias.name!r}"
                    )
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if node.level and mod in ("business_ontology", "std_core_ontology"):
                    continue
                if mod in ("open_ontology",):
                    raise AssertionError(
                        f"M1 本体 {rel_path} 禁止从包顶层 `from open_ontology import ...`，"
                        "必须精确引用 `open_ontology.spec`（或 `open_ontology.induction.seed`）"
                    )
                root = mod.split(".")[0]
                allowed = (
                    mod in _ALLOWED_M1_STDLIB_AND_SDK
                    or root in _ALLOWED_M1_STDLIB_AND_SDK
                )
                assert allowed, f"M1 本体 {rel_path} 存在白名单外导入: {mod!r}"
                assert root not in _FORBIDDEN_TECH_ROOTS and mod not in _FORBIDDEN_TECH_ROOTS, (
                    f"M1 本体 {rel_path} 泄漏技术依赖: {mod!r}"
                )


# ---------------------------------------------------------------------------
# Gate 2: M2 递归目录隔离、禁动态导入与 AST+运行时 ObjectType 子类白名单
# ---------------------------------------------------------------------------
def test_gate2_m2_zero_reverse_example_imports_no_business_objects_clean_io() -> None:
    """M2 内核递归门禁：禁 static/dynamic import examples，禁非法 IO，禁夹带业务 ObjectType。"""
    meta_ontology_paths = {
        (PKG_ROOT / "meta_admin.py").resolve(),
    }
    meta_ontology_modules = frozenset(
        {
            "open_ontology.meta_admin",
        }
    )
    files = _iter_kernel_py_files()
    assert len(files) >= 15

    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        rel = path.relative_to(REPO_ROOT)

        # 2a. 禁止任何层次的静态与动态反向 import（含 import_module / __import__）
        if path.resolve() not in _DYNAMIC_IMPORT_EXEMPT_FILES:
            dyn_hits = _find_dynamic_imports(tree)
            assert dyn_hits == [], f"M2 内核 {rel} 禁止动态导入逃逸：{dyn_hits}"
        else:
            # design.py 仅允许使用 importlib.import_module 解析命令行显式传入路径，仍禁 __import__ 与硬编码 examples 字符串
            for ln, call_desc in _find_dynamic_imports(tree):
                assert "__import__" not in call_desc, f"{rel}:{ln} 禁止 __import__"
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    assert "examples" not in node.value.split("."), (
                        f"{rel} 不得硬编码 examples 引用 {node.value!r}"
                    )

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] != "examples", (
                        f"M2 内核 {rel} 禁止反向导入 {alias.name!r}"
                    )
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert mod.split(".")[0] != "examples", (
                    f"M2 内核 {rel} 禁止反向导入 {mod!r}"
                )

        # 2b. 非显式传输适配器禁止网络 / 子进程 I/O
        if PKG_ROOT / "execution" not in path.parents and path.resolve() not in _TRANSPORT_EXEMPT_FILES:
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    mods = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    mods = [node.module or ""]
                else:
                    continue
                for mod in mods:
                    root = mod.split(".")[0]
                    assert root not in ("urllib", "subprocess", "socket", "requests", "httpx"), (
                        f"纯 M2 模块 {rel} 禁止引入传输库 {mod!r}"
                    )
                    assert not mod.startswith("http."), (
                        f"纯 M2 模块 {rel} 禁止引入 {mod!r}"
                    )

        # 2c (AST). 内核里唯一允许定义直接 ObjectType 子类的是元自举治理本体、平台自举元本体与纯 M2 标准 WorkItem
        inbox_path = (PKG_ROOT / "inbox.py").resolve()
        if path.resolve() not in meta_ontology_paths:
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    for base in node.bases:
                        base_name = (
                            base.id
                            if isinstance(base, ast.Name)
                            else base.attr
                            if isinstance(base, ast.Attribute)
                            else ""
                        )
                        if path.resolve() == inbox_path and node.name == "WorkItem":
                            continue
                        assert base_name not in ("OntologyObject", "ObjectType"), (
                            f"M2 内核 {rel} 禁止夹带具体 OntologyObject/ObjectType 子类 {node.name!r}"
                        )

    # 2c (Runtime). 在全新干净子进程动态导入全部 open_ontology.* 子模块并递归遍历 OntologyObject.__subclasses__()（防同进程先前动态模型污染）
    import subprocess
    import sys

    sub_probe = (
        "import importlib, pkgutil, open_ontology\n"
        "from open_ontology.spec import OntologyObject\n"
        f"meta_mods = set({sorted(meta_ontology_modules)!r})\n"
        "for pkg_info in pkgutil.walk_packages(open_ontology.__path__, open_ontology.__name__ + '.'):\n"
        "    importlib.import_module(pkg_info.name)\n"
        "seen = set()\n"
        "stack = list(OntologyObject.__subclasses__())\n"
        "bad = []\n"
        "while stack:\n"
        "    cls = stack.pop()\n"
        "    if cls in seen:\n"
        "        continue\n"
        "    seen.add(cls)\n"
        "    stack.extend(cls.__subclasses__())\n"
        "    if cls.__module__ == 'open_ontology.inbox' and cls.__qualname__ == 'WorkItem':\n"
        "        continue\n"
        "    if cls.__module__.startswith('open_ontology') and cls.__module__ not in meta_mods:\n"
        "        bad.append((cls.__module__, cls.__qualname__))\n"
        "assert bad == [], f'M2 运行时检测到非法 OntologyObject 间接/直接子类：{sorted(bad)}'\n"
    )
    rt_proc = subprocess.run(
        [sys.executable, "-c", sub_probe],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert rt_proc.returncode == 0, rt_proc.stderr or rt_proc.stdout

    # 2d. 共享 OntologyObject 子类跨 Spec 注册与添加 ObjectProperty 严禁原地篡改 cls.__dict__
    class SharedProbeNode(OntologyObject):
        node_id: str

    s1 = OntologySpec()
    s1.object_type(SharedProbeNode)
    before_keys = set(SharedProbeNode.__dict__.keys())
    before_props = dict(getattr(SharedProbeNode, "__object_properties__", {}) or {})
    s2 = OntologySpec(extends=(s1,))
    s2.add_object_property(
        ObjectProperty(
            name="SharedProbeNode.peer",
            domain="SharedProbeNode",
            range="SharedProbeNode",
            field="peer",
        )
    )
    assert set(SharedProbeNode.__dict__.keys()) == before_keys
    assert dict(getattr(SharedProbeNode, "__object_properties__", {}) or {}) == before_props
    assert "peer" in s2.get_object_type_def("SharedProbeNode").object_properties
    assert "peer" not in s1.get_object_type_def("SharedProbeNode").object_properties


# ---------------------------------------------------------------------------
# Gate 3: 动态收集 M1 结构词表，词边界正则扫描 open_ontology/** + 供应商词守卫
# ---------------------------------------------------------------------------
def test_gate3_dynamic_m1_vocabulary_reverse_scan() -> None:
    """动态加载全部 M1 本体词表，对内核源码、字符串做词边界反向扫描，并拦截供应商硬编码。"""
    structural_tokens: set[str] = {"task_board"}
    ontology_ids: set[str] = {"task_board"}

    for mod_name, attr in M1_ONTOLOGY_MODULES:
        mod = importlib.import_module(mod_name)
        target = getattr(mod, attr)
        spec: OntologySpec = target() if callable(target) else target
        structural_tokens.update(spec.object_types.keys())
        structural_tokens.update(spec.abstract_types.keys())
        structural_tokens.update(spec.object_properties.keys())
        structural_tokens.update(spec.interfaces.keys())
        structural_tokens.update(spec.actions.keys())
        structural_tokens.update(spec.edit_functions.keys())
        structural_tokens.update(spec.functions.keys())
        structural_tokens.update(spec.automations.keys())
        structural_tokens.update(spec.invariants.keys())
        structural_tokens.update(spec.transition_invariants.keys())
        ont_keys = set((spec.display.get("ontologies") or {}).keys())
        structural_tokens.update(ont_keys)
        ontology_ids.update(ont_keys)

    # M2 内置通用协议接口名（WorkItem）不属于 M1 领域专有词
    structural_tokens.discard("WorkItem")

    assert len(structural_tokens) >= 120
    distinctive_tokens = sorted(
        t for t in structural_tokens if "_" in t or any(c.isupper() for c in t)
    )
    assert len(distinctive_tokens) >= 110
    word_boundary_re = re.compile(
        r"(?<![A-Za-z0-9_-])("
        + "|".join(re.escape(tok) for tok in distinctive_tokens)
        + r")(?![A-Za-z0-9_-])"
    )

    # 3a. ui_display.json 不允许保留任何具体 M1 词条、本体名或供应商词
    ui_display = json.loads((PKG_ROOT / "ui_display.json").read_text(encoding="utf-8"))
    ui_blob = json.dumps(ui_display, ensure_ascii=False)
    leaked_ui = sorted(tok for tok in structural_tokens if tok in ui_blob)
    assert leaked_ui == [], f"ui_display.json 残留 M1 业务标识：{leaked_ui}"
    vendor_ui = sorted({m.group(0).lower() for m in _VENDOR_WORD_RE.finditer(ui_blob)})
    assert vendor_ui == [], f"ui_display.json 残留外部供应商标识：{vendor_ui}"

    # 3b. open_ontology/**/*.py AST 标识符、非 docstring 字符串与供应商词守卫
    leaks: list[tuple[str, list[str]]] = []
    vendor_leaks: list[tuple[str, list[str]]] = []
    for path in _iter_kernel_py_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        doc_ids = _docstring_node_ids(tree)
        idents: set[str] = set()
        strings: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                idents.add(node.id)
            elif isinstance(node, ast.Attribute):
                idents.add(node.attr)
            elif isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                idents.add(node.name)
            elif (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in doc_ids
            ):
                strings.append(node.value)

        string_set = set(strings)
        exact_hits = {t for t in structural_tokens if t in idents or t in string_set}
        embedded_hits = {
            m.group(1)
            for s in strings
            for m in word_boundary_re.finditer(s)
        }
        id_sub_hits = {
            oid
            for oid in ontology_ids
            if any(oid in s for s in strings)
        }
        all_hits = sorted(exact_hits | embedded_hits | id_sub_hits)
        if all_hits:
            leaks.append((str(path.relative_to(REPO_ROOT)), all_hits))

        v_hits = sorted(
            {
                m.group(0).lower()
                for text in (*idents, *strings)
                for m in _VENDOR_WORD_RE.finditer(text)
            }
        )
        if v_hits:
            vendor_leaks.append((str(path.relative_to(REPO_ROOT)), v_hits))

    assert leaks == [], f"M1 结构标识反向泄漏进 open_ontology/：{leaks}"
    assert vendor_leaks == [], f"外部供应商标识泄漏进 open_ontology/：{vendor_leaks}"


# ---------------------------------------------------------------------------
# Gate 4: 完全虚构领域的 M2 领域无关契约盲测
# ---------------------------------------------------------------------------
def test_gate4_fictional_domain_blind_m2_contract() -> None:
    """用虚构星舰领域（Starship / WarpCore）盲测 Runtime、MCTS、TBox 与 Crucible。"""

    blind_spec = OntologySpec()

    @blind_spec.object_type(primary_key="core_id", title_field="label")
    class WarpCore(OntologyObject):
        core_id: str
        label: str
        output_gw: int = 100

    @blind_spec.object_type(primary_key="ship_id", title_field="callsign", aggregate_root=True)
    class Starship(OntologyObject):
        ship_id: str
        callsign: str
        sector: str = "alpha"
        fuel_cells: int = 5
        core: ObjectProperty[WarpCore]

    class JumpParams(BaseModel):
        ship_id: str
        target_sector: str
        cost_cells: int = 2

    class ScoreParams(BaseModel):
        label: str = "score"

    @blind_spec.edit_function("jump_sector", JumpParams)
    def jump_sector(ctx, params: JumpParams) -> None:
        ship = ctx.require(Starship, params.ship_id)
        if ship.fuel_cells < params.cost_cells:
            raise ValueError("insufficient fuel cells")
        ctx.modify(
            ship,
            sector=params.target_sector,
            fuel_cells=ship.fuel_cells - params.cost_cells,
        )

    blind_spec.declare_action(
        "jump_sector",
        edit_function="jump_sector",
        allowed_roles=("navigator",),
    )

    @blind_spec.function("fleet_fuel_total", ScoreParams)
    def fleet_fuel_total(ctx, params: ScoreParams) -> dict:
        ships = ctx.query(Starship)
        return {
            "total_value": sum(s.fuel_cells * 10 + (50 if s.sector == "omega" else 0) for s in ships),
        }

    nav = Actor(actor_id="nav-01", role="navigator", clearance_tags={"*"})
    rt = OntologyRuntime(blind_spec)
    try:
        rt.put_object(WarpCore(core_id="WC-1", label="Mark-IV"))
        rt.put_object(Starship(ship_id="SS-01", callsign="Enterprise", core="WC-1"))

        tbox = describe_tbox(blind_spec)
        assert {ot["name"] for ot in tbox["object_types"]} == {"WarpCore", "Starship"}

        with OntologyMCTSPlanner(
            rt,
            nav,
            candidate_table=[[("jump_sector", {"ship_id": "SS-01", "target_sector": "omega", "cost_cells": 2})]],
            value_function="fleet_fuel_total",
            simulations=8,
        ) as planner:
            plan = planner.search()
        assert plan.best_plan
        rt.submit_action("JUMP-1", "jump_sector", {"ship_id": "SS-01", "target_sector": "omega"}, nav)
        assert rt.get_object(Starship, "SS-01", nav).sector == "omega"

        # Read-only blueprint projection + monotonic Code-First OverlayBuilder on blind domain
        blind_bp = export_spec_blueprint(blind_spec, model_id="starship_blind", version="1.0.0")
        assert isinstance(blind_bp, DeclarativeBlueprint)
        assert {ot.name for ot in blind_bp.object_types} == {"WarpCore", "Starship"}
        assert {act.name for act in blind_bp.actions} == {"jump_sector"}

        ov = OverlayBuilder(blind_spec, overlay_id="starship_safety_overlay")
        ov.extend_object("Starship", fields={"x_shield_pct": (int, 100)}, owned_fields=("x_shield_pct",))

        def _guard_max_jump_cost(ctx, params) -> None:
            if int(params.cost_cells) > 50:
                raise InvariantError("jump cost exceeds safety cap", code="INSUFFICIENT_FUEL")

        ov.add_precondition("jump_sector", _guard_max_jump_cost)
        extended_spec = ov.build()
        ext_rt = OntologyRuntime(extended_spec)
        try:
            ExtWarp = extended_spec.get_object_type("WarpCore")
            ExtShip = extended_spec.get_object_type("Starship")
            ext_rt.put_object(ExtWarp(core_id="WC-1", label="Mark-IV"))
            ext_rt.put_object(ExtShip(ship_id="SS-01", callsign="Enterprise", core="WC-1", fuel_cells=5))
            sim_ok = ext_rt.simulate_action("jump_sector", {"ship_id": "SS-01", "target_sector": "omega", "cost_cells": 2}, nav)
            assert sim_ok.valid is True
            sim_bad = ext_rt.simulate_action("jump_sector", {"ship_id": "SS-01", "target_sector": "omega", "cost_cells": 99}, nav)
            assert sim_bad.valid is False
            assert sim_bad.error_code == "INSUFFICIENT_FUEL"
        finally:
            ext_rt.close()
    finally:
        rt.close()


# ---------------------------------------------------------------------------
# Gate 5: 纯同步无挂起 M2 铁笼（schema 约束 + 退役审批符号零命中）
# ---------------------------------------------------------------------------
def test_gate5_pure_synchronous_non_suspending_m2_kernel() -> None:
    """schema.sql 与 schema_pg.sql 仅保留 6 表且无异步挂起状态；open_ontology/** 对退役 M2 挂起符号零命中。"""
    expected_tables = {
        "ontology_write_gate",
        "ontology_registry",
        "ontology_objects",
        "ontology_links",
        "ontology_action_runs",
        "ontology_overlay",
    }
    for schema_name in ("schema.sql", "schema_pg.sql"):
        schema_text = (PKG_ROOT / schema_name).read_text(encoding="utf-8")
        tables = set(
            re.findall(
                r"CREATE TABLE IF NOT EXISTS\s+([a-zA-Z0-9_]+)",
                schema_text,
            )
        )
        assert tables == expected_tables, f"{schema_name} 物理表集合漂移: {tables}"

        check_match = re.search(
            r"CREATE TABLE IF NOT EXISTS ontology_action_runs\b.*?CHECK\s*\(\s*status IN\s*\(([^)]+)\)\s*\)",
            schema_text,
            re.DOTALL,
        )
        assert check_match is not None, f"{schema_name} 缺少 ontology_action_runs.status CHECK 约束"
        statuses = set(re.findall(r"'([^']+)'", check_match.group(1)))
        assert statuses == {"COMMITTED", "REVERTED", "REJECTED"}, (
            f"{schema_name} ontology_action_runs.status 仅允许纯同步状态集，实际：{statuses}"
        )
        for forbidden_state in ("PENDING_APPROVAL", "IN_FLIGHT", "WAITING_CALLBACK"):
            assert forbidden_state not in schema_text, f"{schema_name} 禁止出现 {forbidden_state}"

    retired_re = re.compile(
        r"(?<![A-Za-z0-9_])("
        + "|".join(re.escape(sym) for sym in _RETIRED_M2_STAGING_SYMBOLS)
        + r")(?![A-Za-z0-9_])"
    )
    raw_hits: list[tuple[str, list[str]]] = []
    ast_hits: list[tuple[str, list[str]]] = []

    for path in sorted(PKG_ROOT.rglob("*")):
        if "__pycache__" in path.parts or not path.is_file():
            continue
        if path.suffix not in (".py", ".sql", ".json"):
            continue
        text = path.read_text(encoding="utf-8")
        found_raw = sorted({m.group(1) for m in retired_re.finditer(text)})
        if found_raw:
            raw_hits.append((str(path.relative_to(REPO_ROOT)), found_raw))
        if path.suffix == ".py":
            tree = ast.parse(text, filename=str(path))
            doc_ids = _docstring_node_ids(tree)
            tokens: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Name):
                    tokens.add(node.id)
                elif isinstance(node, ast.Attribute):
                    tokens.add(node.attr)
                elif isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    tokens.add(node.name)
                elif isinstance(node, ast.alias):
                    tokens.add(node.name.split(".")[-1])
                elif (
                    isinstance(node, ast.Constant)
                    and isinstance(node.value, str)
                    and id(node) not in doc_ids
                ):
                    tokens.update(m.group(1) for m in retired_re.finditer(node.value))
            found_ast = sorted(t for t in tokens if retired_re.fullmatch(t))
            if found_ast:
                ast_hits.append((str(path.relative_to(REPO_ROOT)), found_ast))

    assert raw_hits == [], f"open_ontology/** 原文残留退役 M2 挂起符号：{raw_hits}"
    assert ast_hits == [], f"open_ontology/** AST 残留退役 M2 挂起符号：{ast_hits}"


# ---------------------------------------------------------------------------
# Gate 6: Runtime 对 Design-Time 一无所知（AST + 依赖闭包 + 干净子进程 sys.modules）
# ---------------------------------------------------------------------------
_RUNTIME_CORE_FILES: tuple[str, ...] = (
    "spec.py",
    "sandbox.py",
    "store.py",
    "runtime.py",
    "aspects.py",
    "settlement.py",
    "drivers.py",
    "ingestion.py",
    "query.py",
    "osdk.py",
)

_FORBIDDEN_IN_RUNTIME_MODULES: frozenset[str] = frozenset(
    {
        "design",
        "induction",
        "crucible",
        "falsifier",
        "decompiler",
        "agents",
        "backends",
        "dsl",
        "phenomenon",
        "resolution",
        "governance",
        "workshop",
        "workshop_ui",
        "meta_admin",
        "workspaces",
        "model_views",
        "http_server",
        "mcp_server",
        "console_server",
        "console_surfaces",
        "fde_surfaces",
        "webhooks",
        "mcts",
        "mpc",
        "autonomy",
        "reconciliation",
        "mdm_plugin",
        "org_authority",
        "postgres_backend",
        "sql_shell",
        "overlay",
        "blueprint",
        "builder_workspace",
        "builder_mcp",
        "inbox",
        "role_agent",
        "role_agent_chat",
        "fde_copilot",
        "actor_adapters",
        "simulation_test",
        "adapter_prosecutor",
        "psycopg",
        "psycopg2",
    }
)

_RUNTIME_WHITELIST_MODULES: frozenset[str] = frozenset(
    {
        "open_ontology",
        "open_ontology.spec",
        "open_ontology.sandbox",
        "open_ontology.store",
        "open_ontology.runtime",
        "open_ontology.aspects",
        "open_ontology.settlement",
        "open_ontology.drivers",
        "open_ontology.ingestion",
        "open_ontology.query",
        "open_ontology.osdk",
    }
)


def _internal_import_targets(
    mod_path: Path,
    tree: ast.AST,
) -> tuple[list[tuple[int, str]], list[str]]:
    """Return ``(all_imports, open_ontology_targets)`` respecting relative imports."""
    rel_name = mod_path.relative_to(PKG_ROOT).with_suffix("")
    pkg_parts = ("open_ontology",) + rel_name.parts[:-1]
    all_imports: list[tuple[int, str]] = []
    internal_targets: list[str] = []

    def _visit(node: ast.AST) -> None:
        if isinstance(node, ast.Import):
            for alias in node.names:
                all_imports.append((node.lineno, alias.name))
                if alias.name == "open_ontology" or alias.name.startswith("open_ontology."):
                    internal_targets.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if node.level > 0:
                up = node.level - 1
                base_parts = pkg_parts[: len(pkg_parts) - up] if up <= len(pkg_parts) else ()
                full_mod = ".".join((*base_parts, mod)) if mod else ".".join(base_parts)
                all_imports.append((node.lineno, full_mod))
                for alias in node.names:
                    cand = f"{full_mod}.{alias.name}" if full_mod else alias.name
                    if full_mod == "open_ontology":
                        all_imports.append((node.lineno, cand))
                        internal_targets.append(cand)
                    elif full_mod.startswith("open_ontology."):
                        internal_targets.append(full_mod)
            else:
                all_imports.append((node.lineno, mod))
                if mod == "open_ontology":
                    for alias in node.names:
                        cand = f"open_ontology.{alias.name}"
                        all_imports.append((node.lineno, cand))
                        internal_targets.append(cand)
                elif mod.startswith("open_ontology."):
                    internal_targets.append(mod)
        for child in ast.iter_child_nodes(node):
            _visit(child)

    _visit(tree)
    return all_imports, internal_targets


def test_gate6_runtime_oblivious_to_design_time() -> None:
    """零例外铁笼版：核心 Runtime 对 Design-Time/Induction/Workshop/MCTS/MPC/ModelViews 一无所知。"""
    import subprocess
    import sys

    # 6a. 静态 AST 导入封杀 + 禁动态导入（0 例外）
    for fname in _RUNTIME_CORE_FILES:
        path = PKG_ROOT / fname
        assert path.is_file(), f"缺少 Runtime 核心模块 {fname}"
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        dyn_hits = _find_dynamic_imports(tree)
        assert dyn_hits == [], f"Runtime 核心模块 {fname} 禁止动态导入：{dyn_hits}"

        all_imports, _ = _internal_import_targets(path, tree)
        for lineno, target in all_imports:
            parts = target.split(".")
            assert parts[0] != "subprocess", (
                f"Runtime 核心模块 {fname}:{lineno} 禁止引入 subprocess ({target!r})"
            )
            if parts[0] == "open_ontology":
                bad_segs = [p for p in parts[1:] if p in _FORBIDDEN_IN_RUNTIME_MODULES]
                assert bad_segs == [], (
                    f"Runtime 核心模块 {fname}:{lineno} 禁止引用非 Runtime 模块 {target!r}"
                )
            elif parts[0] in _FORBIDDEN_IN_RUNTIME_MODULES - {"agents"}:
                raise AssertionError(
                    f"Runtime 核心模块 {fname}:{lineno} 禁止引入 {target!r}"
                )

    # 6b. 顶层 open_ontology/__init__.py 仅允许静态导入纯 Runtime 核心子模块，严禁 __getattr__ 后门
    init_path = PKG_ROOT / "__init__.py"
    init_tree = ast.parse(init_path.read_text(encoding="utf-8"), filename=str(init_path))
    assert _find_dynamic_imports(init_tree) == [], "open_ontology/__init__.py 禁止动态导入"
    has_getattr = [
        node.lineno
        for node in ast.walk(init_tree)
        if isinstance(node, ast.FunctionDef) and node.name == "__getattr__"
    ]
    assert has_getattr == [], f"open_ontology/__init__.py 禁止 __getattr__ 延迟后门：{has_getattr}"

    _, init_targets = _internal_import_targets(init_path, init_tree)
    for target in init_targets:
        normalized = ".".join(target.split(".")[:2])
        assert normalized in _RUNTIME_WHITELIST_MODULES, (
            f"open_ontology/__init__.py 严禁暴露/加载非 Runtime 模块 {target!r}"
        )

    # 6c. 递归解析顶层入口与 Runtime 核心模块静态依赖闭包（0 例外）
    visited: set[str] = set()
    queue = [
        "open_ontology",
        "open_ontology.runtime",
        "open_ontology.drivers",
        "open_ontology.osdk",
    ]
    while queue:
        mod_name = queue.pop(0)
        if mod_name in visited:
            continue
        visited.add(mod_name)
        mod_file = (
            PKG_ROOT / "__init__.py"
            if mod_name == "open_ontology"
            else REPO_ROOT / Path(*mod_name.split(".")).with_suffix(".py")
        )
        assert mod_file.is_file(), f"缺少闭包模块文件 {mod_file}"
        mtree = ast.parse(mod_file.read_text(encoding="utf-8"), filename=str(mod_file))
        _, internal_deps = _internal_import_targets(mod_file, mtree)
        for dep in internal_deps:
            normalized = ".".join(dep.split(".")[:2])
            assert normalized in _RUNTIME_WHITELIST_MODULES, (
                f"{mod_name} 的依赖链越界引用了 {dep!r}"
            )
            if normalized not in visited:
                queue.append(normalized)

    # 6d. 全新干净子进程 sys.modules 实测：严格落于纯 Runtime 10 模块白名单，零泄漏扩展模块
    allowed_literal = repr(sorted(_RUNTIME_WHITELIST_MODULES))
    banned_segs_literal = repr(
        [
            "design",
            "induction",
            "workshop",
            "workshop_ui",
            "meta_admin",
            "workspaces",
            "model_views",
            "http_server",
            "mcp_server",
            "console_server",
            "console_surfaces",
            "fde_surfaces",
            "webhooks",
            "mcts",
            "mpc",
            "autonomy",
            "reconciliation",
            "mdm_plugin",
            "org_authority",
            "postgres_backend",
            "sql_shell",
            "overlay",
            "blueprint",
            "builder_workspace",
            "builder_mcp",
            "inbox",
            "role_agent",
            "role_agent_chat",
            "fde_copilot",
            "simulation_test",
            "adapter_prosecutor",
        ]
    )
    probe_code = (
        "import sys; "
        "import open_ontology; "
        "from open_ontology import OntologyRuntime, DeviceDriverRegistry, AIPAgentExecutor; "
        f"allowed = set({allowed_literal}); "
        f"banned = {banned_segs_literal}; "
        "loaded = {m for m in sys.modules if m == 'open_ontology' or m.startswith('open_ontology.')}; "
        "extra = sorted(loaded - allowed); "
        "assert not extra, f'unexpected modules loaded by open_ontology: {extra}'; "
        "leaked = [m for m in loaded if any(m == f'open_ontology.{b}' or m.startswith(f'open_ontology.{b}.') for b in banned)]; "
        "assert not leaked, f'banned modules loaded: {leaked}'; "
        "assert 'open_ontology.mdm_plugin' not in loaded and 'open_ontology.induction.resolution' not in loaded, 'mdm plugin leaked on root import'; "
        "assert 'open_ontology.org_authority' not in loaded, 'org_authority leaked on root import'; "
        "assert 'open_ontology.console_server' not in loaded, 'console_server leaked on root import'; "
        "assert 'psycopg' not in sys.modules and 'psycopg2' not in sys.modules, 'import open_ontology must not load psycopg'"
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe_code],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"subprocess sys.modules check failed: {proc.stderr or proc.stdout}"

    # 6e. 直接导入 Runtime 核心子模块在干净进程下也严格落于纯 Runtime 白名单
    drv_probe = (
        "import sys; "
        "from open_ontology.drivers import DeviceDriverRegistry; "
        "import open_ontology.runtime, open_ontology.settlement, open_ontology.osdk; "
        f"allowed = set({allowed_literal}); "
        "loaded = {m for m in sys.modules if m == 'open_ontology' or m.startswith('open_ontology.')}; "
        "extra = sorted(loaded - allowed); "
        "assert not extra, f'runtime loaded extra modules: {extra}'; "
        "assert 'psycopg' not in sys.modules and 'psycopg2' not in sys.modules, 'runtime must not load psycopg'"
    )
    drv_proc = subprocess.run(
        [sys.executable, "-c", drv_probe],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert drv_proc.returncode == 0, (
        f"drivers subprocess sys.modules check failed: {drv_proc.stderr or drv_proc.stdout}"
    )


# ---------------------------------------------------------------------------
# Gate 7: 常识细腰零耦合——标准领域模块间严禁静/动态交叉导入与跨域实体引用
# ---------------------------------------------------------------------------
def _audit_std_domain_module_isolation(
    module_stem: str,
    source: str,
    blueprint: DeclarativeBlueprint,
    *,
    core_object_types: set[str],
    sibling_own_types: dict[str, set[str]],
) -> list[str]:
    """Audit one non-core ``std_*_ontology`` module for zero cross-domain coupling."""
    violations: list[str] = []
    tree = ast.parse(source, filename=f"{module_stem}.py")

    dyn_hits = _find_dynamic_imports(tree)
    for ln, desc in dyn_hits:
        violations.append(
            f"{module_stem}:{ln} 禁止动态导入 {desc} 绕过标准域隔离门禁"
        )

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name
                root = name.split(".")[0]
                if name.startswith("examples."):
                    sub = name.split(".")[1]
                    if sub not in ("std_core_ontology", "business_ontology"):
                        violations.append(
                            f"{module_stem}:{node.lineno} 禁止同级标准域交叉 import {name!r}"
                        )
                elif name.startswith("std_") and name != "std_core_ontology":
                    violations.append(
                        f"{module_stem}:{node.lineno} 禁止同级标准域交叉 import {name!r}"
                    )
                elif root not in _ALLOWED_M1_STDLIB_AND_SDK:
                    violations.append(
                        f"{module_stem}:{node.lineno} 存在标准域白名单外 import {name!r}"
                    )
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if node.level > 0:
                if mod == "":
                    for alias in node.names:
                        if alias.name not in ("std_core_ontology", "business_ontology"):
                            violations.append(
                                f"{module_stem}:{node.lineno} 禁止相对交叉导入 sibling {alias.name!r}"
                            )
                else:
                    seg = mod.split(".")[1] if mod.startswith("examples.") else mod.split(".")[0]
                    if seg not in ("std_core_ontology", "business_ontology"):
                        violations.append(
                            f"{module_stem}:{node.lineno} 禁止相对导入非细腰模块 {mod!r}"
                        )
            else:
                if mod == "examples":
                    for alias in node.names:
                        if alias.name not in ("std_core_ontology", "business_ontology"):
                            violations.append(
                                f"{module_stem}:{node.lineno} 禁止 from examples 导入同级域 {alias.name!r}"
                            )
                elif mod.startswith("examples."):
                    sub = mod.split(".")[1]
                    if sub not in ("std_core_ontology", "business_ontology"):
                        violations.append(
                            f"{module_stem}:{node.lineno} 禁止跨标准域导入 {mod!r}"
                        )
                elif mod.split(".")[0].startswith("std_") and mod != "std_core_ontology":
                    violations.append(
                        f"{module_stem}:{node.lineno} 禁止跨标准域导入 {mod!r}"
                    )
                else:
                    root = mod.split(".")[0]
                    allowed = (
                        mod in _ALLOWED_M1_STDLIB_AND_SDK
                        or root in _ALLOWED_M1_STDLIB_AND_SDK
                    )
                    if not allowed:
                        violations.append(
                            f"{module_stem}:{node.lineno} 存在白名单外导入 {mod!r}"
                        )

    bad_bp_imports = [imp for imp in blueprint.imports if imp != "std_core_ontology"]
    if bad_bp_imports:
        violations.append(
            f"{module_stem} 声明式蓝图 imports 越界包含非核心模块: {bad_bp_imports}"
        )

    own_types = {ot.name for ot in blueprint.object_types} - core_object_types
    allowed_targets = own_types | core_object_types

    for sibling_stem, other_types in sorted(sibling_own_types.items()):
        if sibling_stem == module_stem:
            continue
        overlap = sorted(own_types & other_types)
        if overlap:
            violations.append(
                f"{module_stem} 与同级域 {sibling_stem} 存在对象名重叠: {overlap}"
            )

    for ot in blueprint.object_types:
        for rel in ot.relations:
            if rel.target_type not in allowed_targets:
                violations.append(
                    f"{module_stem} 实体 {ot.name}.{rel.field} 越界引用同级域/未知对象 {rel.target_type!r}"
                )

    return violations


def test_gate7_standard_domain_modules_zero_cross_imports() -> None:
    """Gate 7: 自动发现所有 ``examples/std_*_ontology.py``，强制常识细腰隔离与零域间互耦，并跑负向自测。"""
    std_paths = sorted((REPO_ROOT / "examples").glob("std_*_ontology.py"))
    std_stems = [p.stem for p in std_paths]
    assert {"std_core_ontology", "std_crm_ontology", "std_o2c_ontology"} <= set(std_stems), (
        f"缺少预期标准域模块: discovered={std_stems}"
    )

    core_mod = importlib.import_module("examples.std_core_ontology")
    core_bp: DeclarativeBlueprint = core_mod.build_std_core_blueprint()
    assert core_bp.imports == [], f"std_core_ontology 不得依赖任何同级域: {core_bp.imports}"
    core_object_types = {ot.name for ot in core_bp.object_types}
    assert core_object_types >= {"AccountingEntity", "BusinessParty", "WorkCard"}

    # 先通过反射收集所有非核心标准域模块的蓝图与其专属对象集合
    loaded_domains: dict[str, tuple[str, DeclarativeBlueprint, set[str]]] = {}
    for path in std_paths:
        if path.stem == "std_core_ontology":
            continue
        mod = importlib.import_module(f"examples.{path.stem}")
        expected_builder_name = f"build_{path.stem.removesuffix('_ontology')}_blueprint"
        builder = getattr(mod, expected_builder_name, None)
        assert callable(builder), (
            f"标准域模块 examples/{path.name} 必须暴露 {expected_builder_name}()"
        )
        bp = builder()
        assert isinstance(bp, DeclarativeBlueprint), (
            f"{expected_builder_name}() 必须返回 DeclarativeBlueprint"
        )
        own_types = {ot.name for ot in bp.object_types} - core_object_types
        loaded_domains[path.stem] = (path.read_text(encoding="utf-8"), bp, own_types)

    sibling_own_types = {stem: own for stem, (_, _, own) in loaded_domains.items()}

    all_violations: list[str] = []
    for stem, (source, bp, _) in loaded_domains.items():
        all_violations.extend(
            _audit_std_domain_module_isolation(
                stem,
                source,
                bp,
                core_object_types=core_object_types,
                sibling_own_types=sibling_own_types,
            )
        )
    assert all_violations == [], f"Gate 7 标准域细腰隔离失败: {all_violations}"

    # 负向自测：伪造 std_fake_a 导入 std_crm_ontology 或跨引用 CrmAccount 必须被 Gate 7 准确拦截
    _, o2c_bp, _ = loaded_domains["std_o2c_ontology"]
    fake_source_rel = (
        "from __future__ import annotations\n"
        "from .std_crm_ontology import CrmAccount\n"
    )
    rel_hits = _audit_std_domain_module_isolation(
        "std_fake_a_ontology",
        fake_source_rel,
        o2c_bp,
        core_object_types=core_object_types,
        sibling_own_types=sibling_own_types,
    )
    assert any("std_crm_ontology" in msg for msg in rel_hits), (
        f"Gate 7 负向自测未拦截相对导入 std_crm_ontology: {rel_hits}"
    )

    fake_source_abs = (
        "from __future__ import annotations\n"
        "import examples.std_crm_ontology\n"
    )
    abs_hits = _audit_std_domain_module_isolation(
        "std_fake_a_ontology",
        fake_source_abs,
        o2c_bp,
        core_object_types=core_object_types,
        sibling_own_types=sibling_own_types,
    )
    assert any("examples.std_crm_ontology" in msg for msg in abs_hits), (
        f"Gate 7 负向自测未拦截绝对导入 examples.std_crm_ontology: {abs_hits}"
    )

    fake_bp_payload = o2c_bp.model_dump(mode="python")
    fake_bp_payload["imports"] = ["std_core_ontology", "std_crm_ontology"]
    fake_bp_payload["object_types"][0]["relations"].append(
        {"field": "leaked_crm_account", "target_type": "CrmAccount", "required": False}
    )
    fake_bp = DeclarativeBlueprint.model_validate(fake_bp_payload)
    clean_fake_source = (
        "from __future__ import annotations\n"
        "from .std_core_ontology import BusinessParty\n"
    )
    bp_hits = _audit_std_domain_module_isolation(
        "std_fake_a_ontology",
        clean_fake_source,
        fake_bp,
        core_object_types=core_object_types,
        sibling_own_types=sibling_own_types,
    )
    assert any("imports" in msg and "std_crm_ontology" in msg for msg in bp_hits), (
        f"Gate 7 负向自测未拦截蓝图 imports 越界: {bp_hits}"
    )
    assert any("CrmAccount" in msg for msg in bp_hits), (
        f"Gate 7 负向自测未拦截关系越界指向 CrmAccount: {bp_hits}"
    )


# ---------------------------------------------------------------------------
# Gate 8: 反 xtUML 与 @spec.action 退役铁笼
# ---------------------------------------------------------------------------
def _scan_source_for_action_calls(source: str, filename: str = "<memory>") -> list[tuple[str, int]]:
    tree = ast.parse(source, filename=filename)
    hits: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "action"
        ):
            hits.append((filename, node.lineno))
    return hits


def test_gate8_anti_xtuml_and_spec_action_retired() -> None:
    """Gate 8: 彻底退役 @spec.action / DOAL / Z3 / M2.5，锁定 Code-First 动力学三分法与内核瘦身边界。"""
    import subprocess
    from examples.medauto_export_extension import build_medauto_spec
    from examples.std_enterprise_world_model import build_enterprise_standard_spec
    from open_ontology.meta_admin import build_declarative_spec

    # 8a. OntologySpec.action 与 declare_rule_action 彻底删除，不留向后兼容别名
    assert not hasattr(OntologySpec, "action")
    assert not hasattr(OntologySpec(), "action")
    assert not hasattr(OntologySpec, "declare_rule_action")
    assert not hasattr(OntologySpec(), "declare_rule_action")

    # 8b. 全仓 git 纳管源码零 .action(...) AST 调用残留
    tracked_py = {
        (REPO_ROOT / rel).resolve()
        for rel in subprocess.check_output(
            ["git", "ls-files", "--cached", "--", "open_ontology/*.py", "open_ontology/**/*.py", "examples/*.py", "tests/*.py"],
            cwd=str(REPO_ROOT),
            text=True,
        ).splitlines()
        if rel
    }
    tracked_py.update(p.resolve() for p in _iter_kernel_py_files())

    ast_action_hits: list[tuple[str, int]] = []
    for py_path in sorted(tracked_py):
        if not py_path.is_file():
            continue
        rel_str = str(py_path.relative_to(REPO_ROOT))
        ast_action_hits.extend(_scan_source_for_action_calls(py_path.read_text(encoding="utf-8"), rel_str))
    assert ast_action_hits == [], f"全仓仍残留已退役的 .action(...) 调用：{ast_action_hits}"

    # 负向自测：恶意注入旧装饰器语法必被 Gate 8 AST 扫描准确捕获
    neg_hits = _scan_source_for_action_calls(
        "@spec.action('legacy_op', Params)\ndef _legacy(ctx, params):\n    pass\n",
        "neg_probe.py",
    )
    assert len(neg_hits) == 1

    # 8c. DOAL / Z3 / M2.5 彻底退役：禁止退役文件回流，禁止 open_ontology/ 残留引用，禁止任何源码导入退役模块
    for retired_rel in (
        "open_ontology/induction/dsl.py",
        "open_ontology/induction/prover.py",
        "open_ontology/contract_gate.py",
    ):
        assert not (REPO_ROOT / retired_rel).exists(), f"退役模块禁止存在: {retired_rel}"

    retired_tok_re = re.compile(r"(?<![A-Za-z0-9_])(z3|prover|contract_gate|dsl)(?![A-Za-z0-9_])", re.IGNORECASE)
    kernel_retired_hits: list[tuple[str, list[str]]] = []
    for path in _iter_kernel_py_files():
        text = path.read_text(encoding="utf-8")
        found = sorted({m.group(1).lower() for m in retired_tok_re.finditer(text)})
        if found:
            kernel_retired_hits.append((str(path.relative_to(REPO_ROOT)), found))
    assert kernel_retired_hits == [], f"open_ontology/ 残留已退役 DOAL/Z3/M2.5 引用: {kernel_retired_hits}"

    retired_import_prefixes = (
        "z3",
        "open_ontology.contract_gate",
        "open_ontology.induction.prover",
        "open_ontology.induction.dsl",
    )
    bad_imports: list[tuple[str, str]] = []
    for py_path in sorted(tracked_py):
        if not py_path.is_file():
            continue
        tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
        rel_str = str(py_path.relative_to(REPO_ROOT))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if any(alias.name == p or alias.name.startswith(p + ".") for p in retired_import_prefixes):
                        bad_imports.append((rel_str, alias.name))
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if any(mod == p or mod.startswith(p + ".") for p in retired_import_prefixes):
                    bad_imports.append((rel_str, mod))
    assert bad_imports == [], f"仓库仍存在对已退役模块的导入: {bad_imports}"

    # 8d. 体积与纯只读/单调红线锁：blueprint.py <= 550 行只读、overlay.py <= 350 行、runtime.py <= 1,335 行
    bp_path = PKG_ROOT / "blueprint.py"
    ov_path = PKG_ROOT / "overlay.py"
    rt_path = PKG_ROOT / "runtime.py"
    assert bp_path.is_file(), "缺少只读蓝图投影模块 open_ontology/blueprint.py"
    assert ov_path.is_file(), "缺少单调扩展模块 open_ontology/overlay.py"
    bp_src = bp_path.read_text(encoding="utf-8")
    ov_src = ov_path.read_text(encoding="utf-8")
    rt_src = rt_path.read_text(encoding="utf-8")
    bp_lines = len(bp_src.splitlines())
    ov_lines = len(ov_src.splitlines())
    rt_lines = len(rt_src.splitlines())
    assert bp_lines <= 550, f"open_ontology/blueprint.py 超过 550 行上限: {bp_lines}"
    assert ov_lines <= 350, f"open_ontology/overlay.py 超过 350 行上限: {ov_lines}"
    assert rt_lines <= 1335, f"open_ontology/runtime.py 超过 1,335 行上限: {rt_lines}"

    bp_tree = ast.parse(bp_src, filename=str(bp_path))
    bp_defs = {
        node.name
        for node in ast.walk(bp_tree)
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
    }
    forbidden_bp_symbols = {"compile_blueprint", "ActionMutationSpec", "InvariantRuleSpec", "eval_expr"}
    assert bp_defs.isdisjoint(forbidden_bp_symbols), (
        f"blueprint.py 必须保持纯只读投影，禁止重新引入执行/规则编译符号: {sorted(bp_defs & forbidden_bp_symbols)}"
    )
    for node in ast.walk(bp_tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("eval", "exec"):
            raise AssertionError(f"blueprint.py 禁止调用 {node.func.id}()")
    assert hasattr(importlib.import_module("open_ontology.overlay"), "OverlayBuilder")

    # 8e. 所有标准/内置本体动作必须明确标定 implementation_kind == 'edit_function' 且绑定一致
    specs_to_check: list[tuple[str, OntologySpec]] = []
    for mod_name, attr in M1_ONTOLOGY_MODULES:
        mod = importlib.import_module(mod_name)
        target = getattr(mod, attr)
        specs_to_check.append((mod_name, target() if callable(target) else target))
    specs_to_check.append(("examples.std_enterprise_world_model", build_enterprise_standard_spec()))
    specs_to_check.append(("examples.medauto_export_extension", build_medauto_spec()))
    specs_to_check.append(
        (
            "open_ontology.meta_admin",
            build_declarative_spec(
                object_types_json=json.dumps(
                    [
                        {
                            "name": "ProbeItem",
                            "fields": {
                                "id": "str",
                                "status": "str",
                            },
                        }
                    ]
                ),
                actions_json=json.dumps(
                    [
                        {
                            "name": "close_item",
                            "object_type": "ProbeItem",
                            "set_fields": {"status": "closed"},
                        }
                    ]
                ),
            ),
        )
    )

    for origin_name, loaded_spec in specs_to_check:
        for act_name, act_def in loaded_spec.actions.items():
            assert act_def.implementation_kind == "edit_function", (
                f"{origin_name}.{act_name} has invalid implementation_kind={act_def.implementation_kind!r}"
            )
            assert act_def.edit_function in loaded_spec.edit_functions, (
                f"{origin_name}.{act_name} references unregistered edit_function={act_def.edit_function!r}"
            )
