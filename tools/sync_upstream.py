#!/usr/bin/env python3
"""Vendor the parts of AgriciDaniel/claude-seo this server uses.

Copies, from a local checkout of upstream (MIT, (c) 2026 agricidaniel):
  * the Python scripts the tool registry maps to MCP tools, plus every sibling
    script they import (computed, not hand-listed),
  * each mapped skill's SKILL.md and references/*.md (become MCP prompts and
    resources),
  * data/ (read by seo_updates.py) and the upstream LICENSE,
and records the upstream commit in UPSTREAM.json.

Usage:  python tools/sync_upstream.py /path/to/claude-seo
Nothing from the upstream checkout is imported or executed here.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "src" / "claude_seo_mcp"
DEST = PKG / "vendor" / "claude_seo"

# Read the registry as data (no import of the package, so this runs anywhere).
SPEC = json.loads((PKG / "catalog.json").read_text(encoding="utf-8"))

IMPORT_RE = re.compile(r"^\s*(?:from|import)\s+([a-z_][a-z0-9_]*)", re.M)


def closure(scripts_dir: Path, roots: set[str]) -> set[str]:
    have = {p.stem for p in scripts_dir.glob("*.py")}
    out: set[str] = set()
    todo = list(roots)
    while todo:
        name = todo.pop()
        if name in out:
            continue
        out.add(name)
        text = (scripts_dir / f"{name}.py").read_text(encoding="utf-8")
        for dep in IMPORT_RE.findall(text):
            if dep in have and dep not in out:
                todo.append(dep)
    return out


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    src = Path(sys.argv[1]).resolve()
    scripts_dir = src / "scripts"
    if not (scripts_dir / "url_safety.py").is_file():
        print(f"{src} does not look like a claude-seo checkout", file=sys.stderr)
        return 2

    roots = {x.strip().removesuffix(".py") for t in SPEC["tools"] for x in t["script"].split("+")}
    needed = closure(scripts_dir, roots)

    if DEST.exists():
        shutil.rmtree(DEST)
    (DEST / "scripts").mkdir(parents=True)
    for name in sorted(needed):
        shutil.copy2(scripts_dir / f"{name}.py", DEST / "scripts" / f"{name}.py")

    for skill in SPEC["skills"]:
        s = src / "skills" / skill
        d = DEST / "skills" / skill
        d.mkdir(parents=True)
        shutil.copy2(s / "SKILL.md", d / "SKILL.md")
        if (s / "references").is_dir():
            shutil.copytree(s / "references", d / "references",
                            ignore=shutil.ignore_patterns("*.pyc"))

    if (src / "data").is_dir():
        shutil.copytree(src / "data", DEST / "data")
    shutil.copy2(src / "LICENSE", DEST / "LICENSE")

    commit = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"],
                            capture_output=True, text=True).stdout.strip()
    version = re.search(r'^version = "([^"]+)"', (src / "pyproject.toml").read_text(),
                        re.M)
    (DEST / "UPSTREAM.json").write_text(json.dumps({
        "repository": "https://github.com/AgriciDaniel/claude-seo",
        "author": "Daniel Agrici (AgriciDaniel)",
        "license": "MIT",
        "version": version.group(1) if version else None,
        "commit": commit,
        "scripts": sorted(needed),
    }, indent=2) + "\n", encoding="utf-8")
    print(f"vendored {len(needed)} scripts, {len(SPEC['skills'])} skills @ {commit[:7]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
