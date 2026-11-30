#!/usr/bin/env python3
"""Sync plugins/mimora-labs (0.3.x source of truth) into mimora_labs monorepo copies.

Usage (from mimora-labs-plugin root, or with paths):
  python3 scripts/sync_to_monorepo.py
  python3 scripts/sync_to_monorepo.py --monorepo /path/to/mimora_labs
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "plugins" / "mimora-labs"


def sync(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    cmd = [
        "rsync",
        "-a",
        "--delete",
        "--exclude",
        ".DS_Store",
        "--exclude",
        "__MACOSX",
        f"{src}/",
        f"{dst}/",
    ]
    subprocess.run(cmd, check=True)
    license_src = ROOT / "LICENSE"
    if license_src.exists():
        shutil.copy2(license_src, dst / "LICENSE")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--monorepo",
        type=Path,
        default=ROOT.parent / "mimora_labs",
        help="Path to mimora_labs monorepo (default: ../mimora_labs)",
    )
    args = parser.parse_args()
    mono = args.monorepo.resolve()
    if not SRC.is_dir():
        print(f"missing source plugin: {SRC}", file=sys.stderr)
        return 1
    if not mono.is_dir():
        print(f"monorepo not found: {mono}", file=sys.stderr)
        return 1
    targets = [mono / "plugins" / "mimora-labs", mono / "labs" / "claude_plugin"]
    for dst in targets:
        sync(SRC, dst)
        print(f"synced -> {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
