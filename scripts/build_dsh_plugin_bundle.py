#!/usr/bin/env python3
"""Build the self-contained Windows/macOS/Linux DSH plugin bundle (`dsh-openontology-builder`).

Stages:
1. Build pure-Python wheel into ``dsh_plugin/wheels/``.
2. Verify required M2 assets (`schema.sql`, `ui_display.json`) and standalone launcher inside the wheel.
3. Bundle ``skills/ontology-builder/SKILL.md`` into ``dsh_plugin/skills/ontology-builder/``.
4. Stage clean starter templates into ``dsh_plugin/templates/`` (without ``scratch.db`` or WAL remnants).
5. Run ``node --check`` on plugin JS files and pack ``dist/dsh-openontology-builder-<ver>.tgz``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tarfile
from typing import Sequence
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_DIR = REPO_ROOT / "dsh_plugin"


def _sqlite_clean_copy(src_db: Path, dst_db: Path) -> None:
    dst_db.parent.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect(str(src_db))
    try:
        dst_conn = sqlite3.connect(str(dst_db))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
    finally:
        src_conn.close()


def _stage_template_model(src_dir: Path, dst_dir: Path) -> None:
    if not (src_dir / "manifest.json").is_file():
        raise FileNotFoundError(f"Starter template missing manifest.json: {src_dir}")
    dst_dir.mkdir(parents=True, exist_ok=True)

    manifest = json.loads((src_dir / "manifest.json").read_text(encoding="utf-8"))
    manifest["active_instance_id"] = "main"
    (dst_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    for fname in ("ops_journal.json", "actors.json", "custom_logic.py"):
        cand = src_dir / fname
        if cand.is_file():
            shutil.copy2(cand, dst_dir / fname)

    for py_name in ("generated_ontology.py", "ontology.py"):
        cand = src_dir / py_name
        if cand.is_file():
            txt = cand.read_text(encoding="utf-8").replace(
                "from examples.business_ontology import spec as _archetype_spec",
                "from open_ontology_builder.business_pack import spec as _archetype_spec",
            )
            (dst_dir / py_name).write_text(txt, encoding="utf-8")

    src_main_db = src_dir / "instances" / "main.db"
    if src_main_db.is_file():
        _sqlite_clean_copy(src_main_db, dst_dir / "instances" / "main.db")


def _build_wheel(wheels_dir: Path) -> Path:
    uv_bin = shutil.which("uv")
    try:
        if uv_bin:
            subprocess.run(
                [uv_bin, "build", "--wheel", "--out-dir", str(wheels_dir)],
                cwd=str(REPO_ROOT),
                check=True,
            )
        else:
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pip",
                    "wheel",
                    "--no-deps",
                    "--no-build-isolation",
                    "-w",
                    str(wheels_dir),
                    str(REPO_ROOT),
                ],
                cwd=str(REPO_ROOT),
                check=True,
            )
    finally:
        for leftover in (REPO_ROOT / "build", REPO_ROOT / "open_ontology.egg-info"):
            if leftover.exists():
                shutil.rmtree(leftover, ignore_errors=True)
    wheels = sorted(wheels_dir.glob("open_ontology-*.whl"))
    if not wheels:
        raise RuntimeError(f"No open_ontology-*.whl generated in {wheels_dir}")
    wheel_path = wheels[-1]

    required_members = (
        "open_ontology/schema.sql",
        "open_ontology/ui_display.json",
        "open_ontology_builder/server.py",
        "open_ontology_builder/business_pack.py",
    )
    with zipfile.ZipFile(wheel_path, "r") as zf:
        names = set(zf.namelist())
        for req in required_members:
            if req not in names:
                raise RuntimeError(f"Wheel {wheel_path.name} missing required asset: {req}")
    return wheel_path


def _pack_plugin_tarball(out_dir: Path) -> Path:
    import tempfile

    out_dir.mkdir(parents=True, exist_ok=True)
    pnpm_bin = shutil.which("pnpm")
    npm_bin = shutil.which("npm")
    packer = [pnpm_bin, "pack", "--pack-destination", str(out_dir)] if pnpm_bin else (
        [npm_bin, "pack", "--pack-destination", str(out_dir)] if npm_bin else None
    )
    if packer is None:
        raise RuntimeError("Neither pnpm nor npm found on PATH to pack dsh_plugin/")

    # Pack from a clean temporary staging folder outside repo root so parent `.gitignore`
    # (`*.whl`, `/dsh_plugin/wheels/`) never strips bundled artifacts from the tarball.
    with tempfile.TemporaryDirectory(prefix="oo-dsh-pack-") as td:
        staged_pkg = Path(td) / "package"
        shutil.copytree(
            PLUGIN_DIR,
            staged_pkg,
            ignore=shutil.ignore_patterns(".DS_Store", "*.log", "*.tmp", "__pycache__"),
            symlinks=False,
        )
        subprocess.run(packer, cwd=str(staged_pkg), check=True)

    tarballs = sorted(out_dir.glob("dsh-openontology-builder-*.tgz"))
    if not tarballs:
        raise RuntimeError(f"No dsh-openontology-builder-*.tgz found in {out_dir}")
    tgz_path = tarballs[-1]

    with tarfile.open(tgz_path, "r:gz") as tf:
        members = tf.getmembers()
        names = {m.name for m in members}
        for m in members:
            if m.issym() or m.islnk():
                raise RuntimeError(f"Tarball must not contain symlinks/hardlinks: {m.name}")
            if "__pycache__" in m.name or "scratch.db" in m.name or "backup_" in m.name:
                raise RuntimeError(f"Tarball contains unclean artifact: {m.name}")
        for expected_suffix in (
            "package/lib/index.js",
            "package/lib/client.js",
            "package/cordis.patch.yml",
            "package/skills/ontology-builder/SKILL.md",
        ):
            if expected_suffix not in names:
                raise RuntimeError(f"Tarball missing expected file: {expected_suffix}")
        if not any(n.startswith("package/wheels/open_ontology-") and n.endswith(".whl") for n in names):
            raise RuntimeError("Tarball missing bundled Python wheel under package/wheels/")
    return tgz_path


def build_bundle(
    *,
    out_dir: Path,
    templates: Sequence[str] = ("customer_repair_settlement", "equipment_maintenance_core"),
    pack: bool = True,
) -> dict[str, str | int]:
    wheels_dir = PLUGIN_DIR / "wheels"
    skills_dir = PLUGIN_DIR / "skills" / "ontology-builder"
    templates_dir = PLUGIN_DIR / "templates"

    for d in (wheels_dir, PLUGIN_DIR / "skills", templates_dir):
        if d.exists():
            shutil.rmtree(d)

    wheels_dir.mkdir(parents=True, exist_ok=True)
    skills_dir.mkdir(parents=True, exist_ok=True)
    templates_dir.mkdir(parents=True, exist_ok=True)

    wheel_path = _build_wheel(wheels_dir)
    # `pip`/`uv` writes a `.gitignore` (`*`) into output wheel directories, which
    # causes `pnpm pack`/`npm pack` to skip every file inside `wheels/`.
    (wheels_dir / ".gitignore").unlink(missing_ok=True)

    src_skill = REPO_ROOT / "skills" / "ontology-builder" / "SKILL.md"
    if not src_skill.is_file():
        raise FileNotFoundError(f"Missing skill file: {src_skill}")
    shutil.copy2(src_skill, skills_dir / "SKILL.md")

    for mid in templates:
        clean_mid = mid.strip()
        if not clean_mid:
            continue
        _stage_template_model(REPO_ROOT / "ontologies" / clean_mid, templates_dir / clean_mid)

    node_bin = shutil.which("node")
    if node_bin:
        subprocess.run(
            [node_bin, "--check", str(PLUGIN_DIR / "lib" / "index.js"), str(PLUGIN_DIR / "lib" / "client.js")],
            cwd=str(REPO_ROOT),
            check=True,
        )

    result: dict[str, str | int] = {
        "wheel_path": str(wheel_path),
        "wheel_bytes": wheel_path.stat().st_size,
    }
    if pack:
        tgz_path = _pack_plugin_tarball(out_dir.resolve())
        sha = hashlib.sha256(tgz_path.read_bytes()).hexdigest()
        result.update(
            {
                "tarball_path": str(tgz_path),
                "tarball_bytes": tgz_path.stat().st_size,
                "tarball_sha256": sha,
            }
        )
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build self-contained dsh-openontology-builder tarball")
    parser.add_argument("--out-dir", default="dist", help="Output directory for tarball (default: dist)")
    parser.add_argument("--no-pack", action="store_true", help="Stage plugin directory without creating .tgz")
    parser.add_argument(
        "--templates",
        default="customer_repair_settlement,equipment_maintenance_core",
        help="Comma-separated model IDs from ./ontologies to bundle as clean starter templates",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    tpl_list = [s.strip() for s in str(args.templates).split(",") if s.strip()]
    info = build_bundle(
        out_dir=(REPO_ROOT / args.out_dir if not Path(args.out_dir).is_absolute() else Path(args.out_dir)),
        templates=tpl_list,
        pack=not bool(args.no_pack),
    )
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
