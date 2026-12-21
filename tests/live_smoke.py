"""Call every tool once against a real site. Not part of the unit suite (needs network).
   SEO_MCP_TRUSTED_PROXY=host:port lets it run behind a sandbox egress proxy."""
import asyncio, json, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from fastmcp import Client
from claude_seo_mcp.config import Settings
from claude_seo_mcp.server import build_server

URL = os.environ.get("SMOKE_URL", "https://example.com")
CASES = {
 "seo_page_audit": {"url": URL},
 "seo_parse_page": {"url": URL},
 "seo_schema_check": {"url": URL},
 "seo_schema_generate": {"kind": "profile", "fields": {"name": "Ada", "url": "https://example.com/ada", "same-as": ["https://x.com/ada"]}},
 "seo_fetch_page": {"url": URL},
 "seo_render_page": {"url": URL, "mode": "always"},
 "seo_screenshot": {"url": URL},
 "seo_page_speed": {"url": URL, "source": "lab", "strategy": "mobile"},
 "seo_lcp_subparts": {"url": URL},
 "seo_preload_check": {"url": URL},
 "seo_transport_check": {"url": URL},
 "seo_sitemap_discovery": {"url": URL},
 "seo_crawl_site": {"url": URL, "max_pages": 3},
 "seo_ai_readiness": {"url": URL},
 "seo_lighthouse_agentic": {"url": URL},
 "seo_agent_ux": {"url": URL},
 "seo_content_quality": {"text": "In today's fast-paced world, it is important to note that we leverage synergy. " * 5},
 "seo_content_verify": {"text": "According to a Stanford study, 47% of marketers report growth in 2025."},
 "seo_metadata_template": {"title": "Acme Widgets", "description": "Acme Widgets. Try it free now."},
 "seo_parasite_risk": {"urls": [URL]},
 "seo_image_duplicates": {"url": URL},
 "seo_ucp_check": {"site": URL},
 "seo_google_updates": {"since": "2025", "limit": 3},
 "seo_serp_overlap": {"serps": [{"keyword": "a", "urls": [f"https://s{i}.com/" for i in range(8)]},
                                 {"keyword": "b", "urls": [f"https://s{i}.com/" for i in range(2, 10)]}]},
}
only = set(sys.argv[1:])
async def main():
    s = Settings.from_env({"SEO_MCP_AUTH_MODE": "none", "SEO_MCP_HOST": "127.0.0.1"})
    mcp = build_server(s)
    async with Client(mcp) as c:
        for name, args in CASES.items():
            if only and name not in only: continue
            t = time.time()
            try:
                r = await c.call_tool(name, args, raise_on_error=False)
                body = r.structured_content if r.structured_content is not None else [getattr(x, "text", type(x).__name__) for x in r.content]
                txt = json.dumps(body)[:260].replace("\n", " ")
                print(f"{'ERR' if r.is_error else 'ok ':3} {name:24} {time.time()-t:5.1f}s {txt}")
            except Exception as e:
                print(f"EXC {name:24} {e!r:.250}")
asyncio.run(main())
