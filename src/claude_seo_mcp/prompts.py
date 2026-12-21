"""claude-seo skill guides → MCP prompts, and their reference files → MCP resources.

The upstream SKILL.md files are written for Claude Code (they say "run this script",
"spawn this subagent"). We keep the text, credit the author, and prepend a short
translation note; script invocations are rewritten to name the equivalent MCP tool.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from fastmcp import FastMCP

from .runner import VENDOR

CATALOG = json.loads((Path(__file__).parent / "catalog.json").read_text(encoding="utf-8"))
CREDIT = ("Based on claude-seo by Daniel Agrici (AgriciDaniel), MIT licence — "
          "https://github.com/AgriciDaniel/claude-seo")

_LAUNCH = re.compile(
    r'`?"?\$\{CLAUDE_PLUGIN_ROOT\}/scripts/claude-seo"?\s+run\s+([\w.\-]+\.py)([^`\n]*)`?')
_LAUNCHER_LEFTOVER = re.compile(r'`?"?\$\{CLAUDE_PLUGIN_ROOT\}/scripts/claude-seo"?[^`\n]*`?')
_REF = re.compile(r'\$\{CLAUDE_PLUGIN_ROOT\}/skills/([\w\-]+)/references/([\w.\-]+)')
_FRONT = re.compile(r"\A---\n(.*?)\n---\n", re.S)


def script_to_tool() -> dict[str, str]:
    """Primary script → tool name. For multi-script tools the first script wins,
    except schema_ecommerce_validate.py, which is reachable only via schema_check."""
    m: dict[str, str] = {}
    for t in CATALOG["tools"]:
        for i, sc in enumerate(x.strip() for x in t["script"].split("+")):
            m.setdefault(sc, t["name"])
    return m


def parse_skill(skill: str) -> tuple[dict[str, str], str]:
    raw = (VENDOR / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
    m = _FRONT.match(raw)
    meta: dict[str, str] = {}
    if m:
        # Only top-level scalar / folded fields are needed (name, description, argument-hint).
        key = None
        for line in m.group(1).splitlines():
            if re.match(r"^[A-Za-z_-]+:", line):
                key, _, val = line.partition(":")
                meta[key] = val.strip().strip(">").strip().strip('"')
            elif key and line.startswith(" ") and key in ("description",):
                meta[key] = (meta[key] + " " + line.strip()).strip()
        raw = raw[m.end():]
    return meta, raw


def adapt(body: str, skill: str, prefix: str) -> str:
    tools = script_to_tool()

    def launch(m: re.Match) -> str:
        sc, rest = m.group(1), m.group(2).rstrip()
        cli = f"{sc}{rest}"
        if sc in tools:
            return f"the MCP tool `{prefix}{tools[sc]}` (upstream CLI: `{cli}`)"
        return f"[`{sc}` has no tool on this server: skip this step and say so]"

    body = _LAUNCH.sub(launch, body)
    # setup / doctor / "<script.py>" launcher prose: meaningless here.
    body = _LAUNCHER_LEFTOVER.sub("[the claude-seo launcher is not used on this server]", body)
    body = _REF.sub(lambda m: f"seo://skills/{m.group(1)}/references/{m.group(2)}", body)
    body = body.replace("${CLAUDE_PLUGIN_ROOT}", "<plugin dir (n/a here)>")
    return body


def preamble(skill: str, prefix: str, target: str) -> str:
    return (
        f"> **Running the `{skill}` guide from claude-seo through an MCP server.** {CREDIT}.\n"
        "> This guide was written for Claude Code, so adjust as follows:\n"
        f"> - Where it says to run a script, call the named MCP tool (tools here are prefixed "
        f"`{prefix}`). A step whose script has no tool here: say so in your report and "
        "continue; never invent that step's output.\n"
        "> - Subagents, files written to disk, Git and PR steps do not exist here. Do the "
        "analysis yourself and put the findings in your reply.\n"
        f"> - `references/<file>.md` mentioned below is an MCP resource: "
        f"`seo://skills/{skill}/references/<file>.md` (shared files: `seo://skills/seo/references/…`).\n"
        "> - Google Search Console, GA4, DataForSEO and other credentialed sources are not "
        "connected; do not claim data from them.\n"
        f"> - Fetch results come from this server's network location and show what a "
        "crawler sees, not what a visitor in another region sees.\n\n"
        f"**Target:** {target.strip() or 'none given — ask the user for the URL or topic first.'}\n\n---\n\n"
    )


def register_prompts(mcp: FastMCP, tool_prefix: str = "seo_") -> list[str]:
    registered: list[str] = []
    for skill in CATALOG["skills"]:
        meta, body = parse_skill(skill)
        text = adapt(body, skill, tool_prefix)
        desc = (meta.get("description") or f"claude-seo {skill} guide").strip()
        hint = meta.get("argument-hint", "[url]")

        def make(skill=skill, text=text, hint=hint):
            def prompt(target: str = "") -> str:
                return preamble(skill, tool_prefix, target) + text
            prompt.__doc__ = None
            return prompt

        fn = make()
        mcp.prompt(name=skill, description=f"{desc[:900]} (argument: {hint})")(fn)
        registered.append(skill)
    return registered


def register_resources(mcp: FastMCP) -> list[str]:
    uris: list[str] = []
    for ref in sorted((VENDOR / "skills").glob("*/references/*.md")):
        skill = ref.parent.parent.name
        uri = f"seo://skills/{skill}/references/{ref.name}"

        def make(path=ref):
            def read() -> str:
                return path.read_text(encoding="utf-8")
            return read

        mcp.resource(uri, name=f"{skill}/{ref.name}", mime_type="text/markdown",
                     description=f"claude-seo reference file ({skill}). {CREDIT}")(make())
        uris.append(uri)

    @mcp.resource("seo://about", name="about", mime_type="application/json",
                  description="Attribution, licence and the upstream commit this server vendors.")
    def about() -> str:
        info = json.loads((VENDOR / "UPSTREAM.json").read_text(encoding="utf-8"))
        info["notice"] = CREDIT
        info["licence_text"] = (VENDOR / "LICENSE").read_text(encoding="utf-8")
        return json.dumps(info, indent=2)

    uris.append("seo://about")
    return uris
