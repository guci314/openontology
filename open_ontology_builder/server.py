"""Cross-platform standalone Builder Console & MCP server entry point.

Designed for self-contained DSH plugin distribution across Windows, macOS, and
Linux without requiring a checked-out git repository or ``examples/``.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
from typing import Sequence

from open_ontology import OntologyRuntime, OntologySpec
from open_ontology.console_server import (
    ConsoleService,
    DemoActorProfile,
    create_console_app,
)

from .business_pack import spec as _business_archetype_spec


def _load_optional_dotenv() -> None:
    """Populate missing env vars from ``~/.openontology/.env`` and ``$DSH_HOME/.env``."""
    dsh_home = Path(os.environ.get("DSH_HOME") or (Path.home() / ".dsh"))
    candidates = (
        Path.home() / ".openontology" / ".env",
        dsh_home / ".env",
    )
    for env_file in candidates:
        if not env_file.is_file():
            continue
        try:
            lines = env_file.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for raw_line in lines:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            clean_key = key.strip()
            if clean_key.startswith("export "):
                clean_key = clean_key[len("export "):].strip()
            if not clean_key or clean_key in os.environ:
                continue
            clean_val = val.strip()
            if (
                len(clean_val) >= 2
                and ((clean_val[0] == '"' and clean_val[-1] == '"') or (clean_val[0] == "'" and clean_val[-1] == "'"))
            ):
                clean_val = clean_val[1:-1]
            os.environ[clean_key] = clean_val


def _ignore_template_entries(_src_dir: str, names: list[str]) -> set[str]:
    ignored: set[str] = set()
    src_path = Path(_src_dir)
    for name in names:
        if (
            name == "__pycache__"
            or name.endswith(".pyc")
            or name == "runtime.db"
            or name.startswith("scratch.db")
            or name.startswith("backup_")
            or name.startswith("openai_sessions")
            or name == "feedback.jsonl"
        ):
            ignored.add(name)
            continue
        cand = src_path / name
        if cand.is_symlink():
            ignored.add(name)
    return ignored


def _seed_starter_templates(
    ontologies_root: Path,
    templates_dir: Path | None,
) -> list[str]:
    """Copy starter ontology templates once when ``ontologies_root`` has no existing models."""
    if templates_dir is None or not templates_dir.is_dir():
        return []
    existing = [
        d for d in ontologies_root.iterdir()
        if d.is_dir() and (d / "manifest.json").is_file()
    ]
    if existing:
        return []

    seeded: list[str] = []
    for cand in sorted(templates_dir.iterdir()):
        if not cand.is_dir() or not (cand / "manifest.json").is_file():
            continue
        dst = ontologies_root / cand.name
        if dst.exists():
            continue
        shutil.copytree(cand, dst, ignore=_ignore_template_entries, symlinks=False)
        seeded.append(cand.name)
    return seeded


def build_standalone_builder_console(
    *,
    ontologies_root: Path | str | None = None,
    templates_dir: Path | str | None = None,
    seed_templates: bool = True,
    demo_actor_switch: bool = True,
) -> ConsoleService:
    """Create a standalone multi-model persistent Builder ``ConsoleService``."""
    resolved_root = (
        Path(ontologies_root).expanduser().resolve()
        if ontologies_root is not None
        else (Path.home() / ".openontology" / "ontologies").resolve()
    )
    resolved_root.mkdir(parents=True, exist_ok=True)

    resolved_templates: Path | None = None
    if templates_dir is not None:
        resolved_templates = Path(templates_dir).expanduser().resolve()
    elif os.environ.get("OPEN_ONTOLOGY_TEMPLATES_DIR"):
        resolved_templates = Path(os.environ["OPEN_ONTOLOGY_TEMPLATES_DIR"]).expanduser().resolve()

    if seed_templates and resolved_templates is not None:
        _seed_starter_templates(resolved_root, resolved_templates)

    base_spec = OntologySpec()
    base_spec.role("admin", "系统管理员")
    base_spec.update_display(
        {
            "ontologies": {"starter_workspace": "空白建模工作区"},
            "roles": {"admin": "系统管理员"},
        }
    )
    rt = OntologyRuntime(base_spec, db_path=":memory:")
    admin_prof = DemoActorProfile(
        actor_id="act-admin",
        display_name="系统管理员",
        role="admin",
        title="系统管理员",
        clearance_tags=("*",),
    )
    svc = ConsoleService(
        rt,
        default_actor=admin_prof.to_actor(None),
        demo_actors=(admin_prof,),
        demo_actor_switch=demo_actor_switch,
        app_title="空白建模工作区",
        app_subtitle="一模型一目录持久运行时",
        pack_hint="",
        allow_live_builder_edit=True,
        archetype_packs={
            "business": (
                _business_archetype_spec,
                "from open_ontology_builder.business_pack import spec as _archetype_spec",
            )
        },
    )
    svc.builder_workspace.reconfigure_base(
        base_spec,
        runtime=rt,
        mode="greenfield",
        include_work_item_primitives=True,
        model_id="starter_workspace",
        title_zh="空白建模工作区",
    )
    svc.work_queue_binding = svc._infer_work_queue_binding()
    setattr(svc, "ontologies_root", resolved_root)
    if getattr(svc, "actor_adapters", None) is not None:
        try:
            from adapters.openai_actor_adapter import register_openai_actor_adapter

            register_openai_actor_adapter(svc.actor_adapters)
        except Exception:
            pass
    return svc


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Launch OpenOntology Standalone Builder Console & MCP Server")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    parser.add_argument(
        "--ontologies-dir",
        default=str(Path.home() / ".openontology" / "ontologies"),
        help="Root directory for persisted ontologies",
    )
    parser.add_argument(
        "--templates-dir",
        default=None,
        help="Optional starter templates directory copied on first launch when ontologies-dir is empty",
    )
    parser.add_argument(
        "--no-seed-templates",
        action="store_true",
        help="Disable first-launch template seeding",
    )
    parser.add_argument(
        "--log-level",
        default="warning",
        help="Uvicorn log level (default: warning)",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    _load_optional_dotenv()
    import uvicorn

    svc = build_standalone_builder_console(
        ontologies_root=args.ontologies_dir,
        templates_dir=args.templates_dir,
        seed_templates=not bool(args.no_seed_templates),
        demo_actor_switch=True,
    )
    app = create_console_app(svc)
    try:
        uvicorn.run(app, host=args.host, port=int(args.port), log_level=args.log_level)
    finally:
        svc.close()
        try:
            svc.runtime.close()
        except Exception:
            pass
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
