import asyncio, json, os, sys, textwrap
from pathlib import Path

import pytest
from fastmcp import Client, FastMCP

from claude_seo_mcp import runner as runner_mod
from claude_seo_mcp.config import Settings
from claude_seo_mcp.prompts import CATALOG, CREDIT, adapt, parse_skill, register_prompts, register_resources
from claude_seo_mcp.runner import Runner, ScriptError, child_env, shrink
from claude_seo_mcp.server import build_server
from claude_seo_mcp.tools import register_tools

UPSTREAM = Path(os.environ.get("CLAUDE_SEO_UPSTREAM", "/home/user/upstream/claude-seo"))
DEV = {"SEO_MCP_AUTH_MODE": "none", "SEO_MCP_HOST": "127.0.0.1", "SEO_MCP_RATE_PER_SECOND": "1000"}


def call(mcp, name, args, raise_on_error=True):
    async def go():
        async with Client(mcp) as c:
            return await c.call_tool(name, args, raise_on_error=raise_on_error)
    return asyncio.run(go())


@pytest.fixture(scope="module")
def mcp():
    return build_server(Settings.from_env(DEV))


# ---- catalog ↔ code ↔ upstream -------------------------------------------------------
def test_registered_tools_match_catalog(mcp):
    async def names():
        async with Client(mcp) as c:
            return {t.name for t in await c.list_tools()}
    assert asyncio.run(names()) == {"seo_" + t["name"] for t in CATALOG["tools"]}


def test_every_tool_is_read_only_and_described(mcp):
    async def tools():
        async with Client(mcp) as c:
            return await c.list_tools()
    for t in asyncio.run(tools()):
        assert t.annotations.read_only_hint is True and t.annotations.destructive_hint is False, t.name
        assert len(t.description or "") > 40, t.name


def test_every_cataloged_script_is_vendored():
    vend = json.loads((runner_mod.VENDOR / "UPSTREAM.json").read_text())["scripts"]
    for t in CATALOG["tools"]:
        for sc in t["script"].split("+"):
            assert sc.strip().removesuffix(".py") in vend


@pytest.mark.skipif(not (UPSTREAM / "scripts").is_dir(), reason="upstream checkout not present")
def test_every_upstream_script_and_skill_is_classified():
    """If upstream adds a script or skill, this fails until it is mapped or excluded on purpose."""
    known = ({x.strip() for t in CATALOG["tools"] for x in t["script"].split("+")}
             | set(CATALOG["support_scripts"]) | set(CATALOG["excluded_scripts"]))
    scripts = {p.name for p in (UPSTREAM / "scripts").iterdir() if p.is_file()}
    assert scripts - known == set(), f"unclassified upstream scripts: {sorted(scripts - known)}"
    skills = {p.name for p in (UPSTREAM / "skills").iterdir() if p.is_dir()}
    assert skills == set(CATALOG["skills"]) | set(CATALOG["excluded_skills"])


def test_vendored_scripts_are_byte_identical_to_upstream():
    if not (UPSTREAM / "scripts").is_dir():
        pytest.skip("upstream checkout not present")
    for p in (runner_mod.SCRIPTS).glob("*.py"):
        assert p.read_bytes() == (UPSTREAM / "scripts" / p.name).read_bytes(), p.name


# ---- offline tools -------------------------------------------------------------------
def test_content_quality_and_verify(mcp):
    r = call(mcp, "seo_content_quality", {"text": "In today's fast-paced world, it is important to note we leverage synergy."})
    assert 0 <= r.structured_content["overall_quality"] <= 100
    r = call(mcp, "seo_content_verify", {"text": "Revenue grew 47% in 2025, according to nobody."})
    assert r.structured_content["claim_count"] >= 1


def test_schema_generate_ok_and_rejects_unknown_field(mcp):
    r = call(mcp, "seo_schema_generate", {"kind": "discussion", "fields": {
        "headline": "How?", "author": "Sara", "url": "https://f.example/t/1", "date": "2026-05-12T14:00:00Z"}})
    assert r.structured_content["json_ld"]["@type"] == "DiscussionForumPosting"
    r = call(mcp, "seo_schema_generate", {"kind": "order", "fields": {"merchant": "A", "order-url": "https://a.example", "bogus": "1"}},
             raise_on_error=False)
    assert r.is_error and "Unknown field" in r.content[0].text


def test_schema_generate_flag_injection_is_inert(mcp):
    # a value that looks like a flag must be taken as a value (=-form), not parsed as an option
    r = call(mcp, "seo_schema_generate", {"kind": "profile", "fields": {"name": "--indent=99", "url": "https://e.example/a"}})
    assert r.structured_content["json_ld"]["mainEntity"]["name"] == "--indent=99"
    r = call(mcp, "seo_schema_generate", {"kind": "profile", "fields": {"name": "A", "url": "https://e.example", "same-as": ["--indent=9"]}},
             raise_on_error=False)
    assert r.is_error


def test_serp_overlap_and_updates(mcp):
    serps = [{"keyword": "a", "urls": [f"https://s{i}.com/" for i in range(8)]},
             {"keyword": "b", "urls": [f"https://s{i}.com/" for i in range(2, 10)]}]
    assert call(mcp, "seo_serp_overlap", {"serps": serps}).structured_content["serp_matrix"]["scores"][0][1] > 0
    assert call(mcp, "seo_google_updates", {"since": "2025", "kinds": ["core"], "limit": 2}).structured_content["count"] <= 2


# ---- SSRF & input hygiene (upstream's url_safety, checked through our tools) ----------
@pytest.mark.parametrize("target", [
    "http://169.254.169.254/latest/meta-data/", "http://localhost:8000/", "http://127.0.0.1/",
    "http://[::1]/", "http://10.0.0.1/", "http://192.168.1.1/", "http://0.0.0.0/",
    "http://2130706433/", "http://metadata.google.internal/",
])
@pytest.mark.parametrize("tool", ["seo_page_audit", "seo_fetch_page", "seo_transport_check", "seo_sitemap_discovery"])
def test_private_targets_are_refused(mcp, tool, target):
    r = call(mcp, tool, {"url": target}, raise_on_error=False)
    text = json.dumps(r.structured_content) if r.structured_content else r.content[0].text
    assert "status_code\": 200" not in text
    low = text.lower()
    assert any(w in low for w in ("blocked", "refus", "not allowed", "non-public", "private", "error", "invalid", "unsafe")), text[:300]


@pytest.mark.parametrize("bad", ["--help", "-o /etc/passwd", "file:///etc/passwd", "ftp://x.example/", "javascript:alert(1)",
                                  "http://x.example/ --output=/tmp/x", "https://a.example/\nhttps://b.example", ""])
def test_non_http_or_flaglike_urls_rejected_by_schema(mcp, bad):
    r = call(mcp, "seo_page_audit", {"url": bad}, raise_on_error=False)
    assert r.is_error


def test_page_audit_needs_exactly_one_source(mcp):
    assert call(mcp, "seo_page_audit", {}, raise_on_error=False).is_error
    assert call(mcp, "seo_page_audit", {"url": "https://a.example", "html": "<p>"}, raise_on_error=False).is_error
    assert call(mcp, "seo_page_audit", {"html": "<p>"}, raise_on_error=False).is_error


def test_page_audit_from_html_makes_no_request(mcp):
    html = "<!doctype html><html lang=en><head><title>T</title></head><body><h1>Hi</h1></body></html>"
    r = call(mcp, "seo_page_audit", {"html": html, "base_url": "https://staging.example/p"})
    assert r.structured_content["source"] == "file" and r.structured_content["facts"]["title"] == "T"


def test_crawl_cap_enforced():
    s = Settings.from_env({**DEV, "SEO_MCP_MAX_CRAWL_PAGES": "7"})
    seen = {}

    class Spy(Runner):
        async def run(self, script, args=(), **kw):
            seen["args"] = list(args); return {"ok": True}
    m = FastMCP("t"); register_tools(m, Spy(s), s)
    call(m, "seo_crawl_site", {"url": "https://a.example", "max_pages": 500})
    assert "--max-pages=7" in seen["args"]


# ---- runner --------------------------------------------------------------------------
def test_child_env_has_no_server_secrets(monkeypatch):
    for k, v in {"SEO_MCP_BEARER_TOKEN": "s" * 40, "SEO_MCP_OAUTH_CLIENT_SECRET": "x", "SEO_MCP_OAUTH_SIGNING_KEY": "k",
                 "AWS_SECRET_ACCESS_KEY": "a", "DATABASE_URL": "postgres://u:p@h/db", "GH_TOKEN": "g"}.items():
        monkeypatch.setenv(k, v)
    env = child_env(Settings.from_env({**DEV, "GOOGLE_API_KEY": "gk"}), "/tmp/w")
    assert env["GOOGLE_API_KEY"] == "gk" and env["HOME"] == "/tmp/w"
    leaked = [k for k in env if any(w in k for w in ("SEO_MCP", "AWS", "DATABASE", "GH_", "SECRET"))]
    assert leaked == []


def test_timeout_kills_the_process_group(tmp_path, monkeypatch):
    (tmp_path / "sleeper.py").write_text(textwrap.dedent("""
        import subprocess, sys, time
        subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])   # grandchild, like Chromium
        print("started", flush=True); time.sleep(60)"""))
    monkeypatch.setattr(runner_mod, "SCRIPTS", tmp_path)
    r = Runner(Settings.from_env(DEV))
    t0 = asyncio.get_event_loop_policy().new_event_loop()
    with pytest.raises(ScriptError, match="timed out"):
        t0.run_until_complete(r.run("sleeper.py", timeout=1))


def test_non_json_failure_is_a_clean_error(tmp_path, monkeypatch):
    (tmp_path / "boom.py").write_text("import sys; print('Traceback: secret path', file=sys.stderr); sys.exit(3)")
    monkeypatch.setattr(runner_mod, "SCRIPTS", tmp_path)
    with pytest.raises(ScriptError, match="exited 3"):
        asyncio.run(Runner(Settings.from_env(DEV)).run("boom.py"))


def test_json_with_nonzero_exit_is_returned(tmp_path, monkeypatch):
    (tmp_path / "findings.py").write_text("import sys, json; print(json.dumps({'ok': False, 'n': 2})); sys.exit(1)")
    monkeypatch.setattr(runner_mod, "SCRIPTS", tmp_path)
    assert asyncio.run(Runner(Settings.from_env(DEV)).run("findings.py")) == {"ok": False, "n": 2}


def test_shrink_caps_long_strings():
    out = shrink({"a": ["x" * 50], "b": 1}, 10)
    assert out["a"][0].startswith("x" * 10) and "truncated" in out["a"][0] and out["b"] == 1


# ---- prompts, resources, attribution ---------------------------------------------------
def test_prompts_translate_and_credit(mcp):
    async def go():
        async with Client(mcp) as c:
            ps = await c.list_prompts()
            got = await c.get_prompt("seo-page", {"target": "https://example.com"})
            return ps, got.messages[0].content.text
    ps, text = asyncio.run(go())
    assert len(ps) == len(CATALOG["skills"])
    assert "Daniel Agrici" in text and "MIT" in text and "https://example.com" in text
    assert "seo_page_audit" in text and "CLAUDE_PLUGIN_ROOT" not in text


def test_no_prompt_mentions_launcher():
    for s in CATALOG["skills"]:
        assert "CLAUDE_PLUGIN_ROOT" not in adapt(parse_skill(s)[1], s, "seo_"), s


def test_prompts_only_point_at_tools_that_exist():
    import re
    tools = {"seo_" + t["name"] for t in CATALOG["tools"]}
    for s in CATALOG["skills"]:
        for name in re.findall(r"MCP tool `(seo_\w+)`", adapt(parse_skill(s)[1], s, "seo_")):
            assert name in tools, (s, name)


def test_resources_include_licence_and_references(mcp):
    async def go():
        async with Client(mcp) as c:
            about = json.loads((await c.read_resource("seo://about"))[0].text)
            ref = await c.read_resource("seo://skills/seo/references/cwv-thresholds.md")
            return about, ref[0].text
    about, ref = asyncio.run(go())
    assert about["license"] == "MIT" and "agricidaniel" in about["licence_text"].lower() and len(about["commit"]) == 40
    assert "INP" in ref


# ---- fold-in -------------------------------------------------------------------------
def test_tools_can_register_on_a_foreign_server_with_own_prefix():
    s = Settings.from_env(DEV)
    dfs = FastMCP("dataflowseo")

    @dfs.tool
    def keyword_volume(q: str) -> str: return q
    names = register_tools(dfs, Runner(s), s, prefix="seo_audit_")
    assert "seo_audit_page_audit" in names and len(names) == 24

    async def go():
        async with Client(dfs) as c:
            return {t.name for t in await c.list_tools()}
    got = asyncio.run(go())
    assert "keyword_volume" in got and "seo_audit_page_audit" in got


def test_whole_server_can_be_mounted_under_a_namespace():
    parent = FastMCP("dataflowseo")
    parent.mount(build_server(Settings.from_env(DEV)), namespace="claude")

    async def go():
        async with Client(parent) as c:
            return {t.name for t in await c.list_tools()}
    got = asyncio.run(go())
    assert any(n.startswith("claude") and n.endswith("page_audit") for n in got), sorted(got)[:5]
