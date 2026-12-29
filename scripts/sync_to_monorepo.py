#!/usr/bin/env python3
"""Sync plugins/mimora-labs and plugins/mimora-agency (source of truth) into mimora_labs monorepo copies.

Usage (from mimora-labs-plugin root, or with paths):
  python3 scripts/sync_to_monorepo.py
  python3 scripts/sync_to_monorepo.py --monorepo /path/to/mimora_labs
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "plugins" / "mimora-labs"
AGENCY = ROOT / "plugins" / "mimora-agency"


def sync(src: Path, dst: Path) -> None:
    """Make dst an exact copy of src plus LICENSE: files deleted in src disappear from dst too."""
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns(".DS_Store", "__MACOSX", "__pycache__"))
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
    # marketplace.json ссылается на оба плагина, поэтому второй должен лежать рядом.
    agency_dst = mono / "plugins" / "mimora-agency"
    sync(AGENCY, agency_dst)
    print(f"synced -> {agency_dst}")
    market = Path(".claude-plugin") / "marketplace.json"
    shutil.copy2(ROOT / market, mono / market)
    print(f"synced -> {mono / market}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
