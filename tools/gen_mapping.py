#!/usr/bin/env python3
"""Render docs/MAPPING.md from catalog.json (so the doc cannot drift from the code)."""
import json, pathlib
root = pathlib.Path(__file__).resolve().parent.parent
cat = json.loads((root / "src/claude_seo_mcp/catalog.json").read_text())
up = json.loads((root / "src/claude_seo_mcp/vendor/claude_seo/UPSTREAM.json").read_text())
KIND = {"http": "fetches the target URL", "pure": "no network, works on supplied input",
        "browser": "headless Chromium", "google-key": "Google API (server key)"}
L = [f"# What was mapped, and what was left out", "",
     f"Source: [claude-seo]({up['repository']}) {up['version']} @ `{up['commit'][:7]}` by {up['author']} (MIT).",
     "Generated from `src/claude_seo_mcp/catalog.json` by `tools/gen_mapping.py`; a test fails if upstream",
     "gains a script or skill that is in neither list.", "",
     f"## Tools ({len(cat['tools'])})", "",
     "| MCP tool | Upstream script | Needs | What it does |", "|---|---|---|---|"]
for t in cat["tools"]:
    L.append(f"| `seo_{t['name']}` | `{t['script']}` | {KIND[t['kind']]} | {t['summary']} |")
L += ["", f"Support scripts vendored only because tools import them: {', '.join('`'+s+'`' for s in cat['support_scripts'])}.",
      "", f"## Prompts ({len(cat['skills'])}): skill guides", "",
      "Each `skills/<name>/SKILL.md` becomes a prompt of the same name (argument: `target`). Script launches",
      "in the text are rewritten to name the equivalent MCP tool; steps whose script has no tool are marked",
      "so the model skips them rather than inventing output. `references/*.md` are served as resources",
      "(`seo://skills/<skill>/references/<file>.md`).", "",
      ", ".join(f"`{s}`" for s in cat["skills"]), "",
      "## Left out, and why", "", "### Skills", "", "| Skill | Reason |", "|---|---|"]
L += [f"| `{k}` | {v} |" for k, v in cat["excluded_skills"].items()]
by: dict[str, list[str]] = {}
for s, r in cat["excluded_scripts"].items():
    by.setdefault(r, []).append(s)
L += ["", "### Scripts", ""]
for r, ss in sorted(by.items(), key=lambda kv: kv[1][0]):
    L += [f"- {', '.join('`'+x+'`' for x in sorted(ss))}: {r}"]
(root / "docs/MAPPING.md").write_text("\n".join(L) + "\n")
print("wrote docs/MAPPING.md")
