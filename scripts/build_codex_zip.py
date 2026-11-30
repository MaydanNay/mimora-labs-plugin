#!/usr/bin/env python3
"""Validate Codex/ChatGPT plugin metadata and build a clean ZIP.

Output: dist/mimora-labs-codex-<version>.zip
Includes: .codex-plugin/plugin.json, .mcp.json, skills/, assets/
Excludes: .git, .env, __pycache__, node_modules, tests/, docs/, secrets.
"""
from __future__ import annotations

import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGIN_SRC = ROOT / "plugins" / "mimora-labs"
CODEX_MANIFEST = ROOT / ".codex-plugin" / "plugin.json"
ASSETS = ROOT / "assets"
DIST = ROOT / "dist"

SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?$")
NAME_OK = re.compile(r"^[A-Za-z0-9_-]+$")
EXCLUDE_DIR_NAMES = {".git", "__pycache__", "node_modules", "tests", "docs", ".venv", "dist"}
EXCLUDE_FILE_NAMES = {".env", ".DS_Store"}


def fail(msg: str) -> None:
    print(f"VALIDATION ERROR: {msg}", file=sys.stderr)
    raise SystemExit(1)


def require_file(path: Path) -> None:
    if not path.is_file():
        fail(f"missing file: {path.relative_to(ROOT)}")


def validate_limits(meta: dict) -> str:
    name = meta.get("name") or ""
    version = meta.get("version") or ""
    display = meta.get("displayName") or ""
    short = meta.get("shortDescription") or meta.get("description") or ""
    long_desc = meta.get("longDescription") or ""
    prompts = meta.get("starterPrompts") or []
    caps = meta.get("capabilities") or []

    if not isinstance(name, str) or len(name) > 64 or not NAME_OK.match(name):
        fail("name must be ASCII [A-Za-z0-9_-], <= 64 chars")
    if not isinstance(version, str) or len(version) > 64 or not SEMVER.match(version):
        fail("version must be SemVer <= 64 chars")
    if not isinstance(display, str) or "\n" in display or len(display) > 30:
        fail("displayName must be 1 line <= 30 chars")
    if not isinstance(short, str) or "\n" in short or len(short) > 30:
        fail("shortDescription must be 1 line <= 30 chars")
    if not isinstance(long_desc, str) or len(long_desc) > 4000:
        fail("longDescription must be <= 4000 chars")
    if not isinstance(prompts, list) or len(prompts) != 3:
        fail("starterPrompts must contain exactly 3 items")
    seen: set[str] = set()
    for prompt in prompts:
        if not isinstance(prompt, str) or len(prompt) > 128 or "@" in prompt:
            fail(f"starterPrompt invalid (<=128, no @): {prompt!r}")
        if prompt in seen:
            fail(f"duplicate starterPrompt: {prompt!r}")
        seen.add(prompt)
    if not isinstance(caps, list) or not (1 <= len(caps) <= 20):
        fail("capabilities must be 1..20 items")
    for cap in caps:
        if not isinstance(cap, str) or "\n" in cap or len(cap) > 120:
            fail(f"capability must be 1 line <= 120 chars: {cap!r}")

    for key in ("website", "privacyPolicy", "termsOfService", "support"):
        url = meta.get(key)
        if not isinstance(url, str) or not url.startswith("https://"):
            fail(f"{key} must be an https URL")

    for key in ("logo", "icon", "mcpServers", "skills"):
        raw = meta.get(key)
        if not isinstance(raw, str) or not raw.startswith("./"):
            fail(f"{key} must be a relative path starting with ./")

    return version


def forbidden_member(name: str) -> bool:
    parts = Path(name).parts
    if any(part in EXCLUDE_DIR_NAMES for part in parts):
        return True
    base = Path(name).name
    return base in EXCLUDE_FILE_NAMES or base.startswith(".env")


def main() -> int:
    require_file(CODEX_MANIFEST)
    require_file(PLUGIN_SRC / ".mcp.json")
    require_file(ASSETS / "icon.png")
    require_file(ASSETS / "logo.png")
    skills_src = PLUGIN_SRC / "skills"
    if not skills_src.is_dir():
        fail("missing plugins/mimora-labs/skills")

    codex_dir = ROOT / ".codex-plugin"
    extras = [p.name for p in codex_dir.iterdir() if p.name != "plugin.json"]
    if extras:
        fail(f".codex-plugin must contain only plugin.json, found: {extras}")

    meta = json.loads(CODEX_MANIFEST.read_text(encoding="utf-8"))
    # ZIP layout is flat at archive root (skills/ and .mcp.json copied from Claude plugin).
    zip_meta = {
        **meta,
        "logo": "./assets/logo.png",
        "icon": "./assets/icon.png",
        "mcpServers": "./.mcp.json",
        "skills": "./skills",
    }
    version = validate_limits(zip_meta)

    # Repo-side assets referenced by the source manifest must exist.
    for key in ("logo", "icon"):
        raw = meta.get(key) or zip_meta[key]
        path = ROOT / raw[2:]
        require_file(path)

    skill_dirs = sorted(p for p in skills_src.iterdir() if p.is_dir())
    if not skill_dirs:
        fail("skills/ is empty")
    for skill in skill_dirs:
        require_file(skill / "SKILL.md")

    # README / LICENSE checks for Claude package (still required in the same repo).
    readme = PLUGIN_SRC / "README.md"
    require_file(readme)
    if len(readme.read_text(encoding="utf-8").split()) < 40:
        fail("plugins/mimora-labs/README.md must have at least 40 words")
    require_file(ROOT / "LICENSE")

    DIST.mkdir(parents=True, exist_ok=True)
    out = DIST / f"mimora-labs-codex-{version}.zip"
    if out.exists():
        out.unlink()

    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            ".codex-plugin/plugin.json",
            json.dumps(zip_meta, ensure_ascii=False, indent=2) + "\n",
        )
        zf.write(PLUGIN_SRC / ".mcp.json", ".mcp.json")
        zf.write(ASSETS / "icon.png", "assets/icon.png")
        zf.write(ASSETS / "logo.png", "assets/logo.png")
        for skill in skill_dirs:
            for path in sorted(skill.rglob("*")):
                if not path.is_file():
                    continue
                rel = path.relative_to(skill)
                if any(part in EXCLUDE_DIR_NAMES for part in rel.parts):
                    continue
                if path.name in EXCLUDE_FILE_NAMES or path.name.startswith(".env"):
                    continue
                zf.write(path, f"skills/{skill.name}/{rel.as_posix()}")

        for info in zf.infolist():
            if forbidden_member(info.filename):
                fail(f"refusing excluded path in zip: {info.filename}")

    print(f"OK: wrote {out.relative_to(ROOT)} ({out.stat().st_size} bytes)")
    with zipfile.ZipFile(out) as zf:
        names = sorted(zf.namelist())
    print(f"entries: {len(names)}")
    for name in names[:15]:
        print(f"  {name}")
    if len(names) > 15:
        print(f"  … +{len(names) - 15} more")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
