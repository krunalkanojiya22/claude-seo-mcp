"""MCP tools backed by the vendored claude-seo scripts.

`register_tools(mcp, runner, settings, prefix="seo_")` is the only entry point.
It needs nothing from this package's server or auth code, so DataFlowSEO's MCP
can call it on its own FastMCP instance (or `mount()` this whole server under a
namespace). Tool names come from catalog.json; every tool is read-only.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Annotated, Any, Literal

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.utilities.types import Image
from pydantic import Field

from .config import Settings
from .runner import Runner

URL_RE = r"^https?://[^\s]+$"
Url = Annotated[str, Field(pattern=URL_RE, max_length=2048,
                           description="Public http(s) URL. Private, loopback and cloud-metadata "
                                       "addresses are refused.")]
Timeout = Annotated[int, Field(ge=5, le=120, description="Per-request timeout, seconds.")]
Text = Annotated[str, Field(min_length=1, max_length=400_000)]

READ_ONLY = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True}
OPEN_WORLD = {**READ_ONLY, "openWorldHint": True}   # fetches pages from the internet
CLOSED = {**READ_ONLY, "openWorldHint": False}      # pure computation on supplied input


def _flag(name: str, value: Any) -> list[str]:
    """`--name=value` (never `--name value`): a value can't be read as another flag."""
    return [f"--{name}={value}"]


def _list_flag(name: str, values: list[str]) -> list[str]:
    for v in values:
        if v.startswith("-"):
            raise ToolError(f"Values for {name} cannot start with '-'.")
    return [f"--{name}", *values]


def _find_types(node: Any, out: set[str]) -> None:
    if isinstance(node, dict):
        t = node.get("@type")
        for x in (t if isinstance(t, list) else [t]):
            if isinstance(x, str):
                out.add(x)
        for v in node.values():
            _find_types(v, out)
    elif isinstance(node, list):
        for v in node:
            _find_types(v, out)


def _products(node: Any, out: list[dict]) -> None:
    if isinstance(node, dict):
        t = node.get("@type")
        if "Product" in (t if isinstance(t, list) else [t]):
            out.append(node)
        for v in node.values():
            _products(v, out)
    elif isinstance(node, list):
        for v in node:
            _products(v, out)


# kind -> {flag: "s" scalar | "i" int | "l" list}
_SCHEMA_FIELDS: dict[str, dict[str, str]] = {
    "reservation": {"provider": "s", "start": "s", "end": "s", "party-size": "i",
                    "reservation-id": "s", "reservation-for-name": "s",
                    "customer-name": "s", "customer-email": "s", "reservation-kind": "s"},
    "order": {"merchant": "s", "order-url": "s", "name": "s",
              "accepted-payment-method": "l", "delivery-method": "l"},
    "discussion": {"headline": "s", "author": "s", "url": "s", "date": "s", "text": "s",
                   "date-modified": "s", "comment-count": "i", "likes": "i"},
    "profile": {"name": "s", "url": "s", "description": "s", "same-as": "l",
                "knows-about": "l", "works-for": "s", "image": "s", "job-title": "s"},
}


def register_tools(mcp: FastMCP, runner: Runner, settings: Settings,
                   prefix: str | None = None) -> list[str]:
    """Register every tool on `mcp`; returns the registered names."""
    p = settings.tool_prefix if prefix is None else prefix
    names: list[str] = []

    def tool(name: str, annotations: dict, title: str):
        def deco(fn):
            full = f"{p}{name}"
            names.append(full)
            return mcp.tool(name=full, annotations=annotations, title=title)(fn)
        return deco

    def need_google_key(what: str) -> None:
        if not settings.google_api_key:
            raise ToolError(f"{what} needs a Google API key, and this server has none "
                            "configured (set GOOGLE_API_KEY on the server).")

    # ------------------------------------------------------------------ page
    @tool("page_audit", OPEN_WORLD, "On-page SEO audit")
    async def page_audit(
        url: Annotated[Url | None, Field(description="Page to fetch and check.")] = None,
        html: Annotated[str | None, Field(max_length=2_000_000,
                        description="Raw HTML to check instead of fetching (staging or "
                                    "unpublished pages). Requires base_url.")] = None,
        base_url: Annotated[Url | None, Field(description="With `html`: the URL the page "
                                                          "will be published at.")] = None,
        timeout: Timeout = 30,
    ) -> dict:
        """49 deterministic on-page checks (titles, meta, headings, canonical, images, links,
        social tags, JSON-LD syntax, page size). Every finding quotes the HTML as evidence;
        nothing is model-inferred. Use first for any single-page review."""
        if bool(url) == bool(html):
            raise ToolError("Give exactly one of `url` or `html`.")
        if url:
            return await runner.run("page_checks.py", [*_flag("url", url), *_flag("timeout", timeout)],
                                    timeout=timeout + 30)
        if not base_url:
            raise ToolError("`html` needs `base_url`.")
        with tempfile.TemporaryDirectory(prefix="seo-mcp-") as wd:
            f = Path(wd) / "page.html"
            f.write_text(html, encoding="utf-8")
            return await runner.run("page_checks.py",
                                    [*_flag("file", f), *_flag("base-url", base_url)],
                                    workdir=wd)

    @tool("parse_page", OPEN_WORLD, "Extract SEO elements")
    async def parse_page(
        url: Url,
        probe_images: Annotated[bool, Field(description="Also fetch each image to record the "
                                                         "format actually served (slower).")] = False,
    ) -> dict:
        """Parse a page into SEO elements: title, meta, robots, canonical, heading outline,
        images (alt, size, lazy-loading), links, hreflang, Open Graph and JSON-LD."""
        args = [*_flag("url", url), "--json"] + (["--probe-images"] if probe_images else [])
        return await runner.run("parse_html.py", args, timeout=settings.timeout_s + 60)

    @tool("schema_check", OPEN_WORLD, "Structured data check")
    async def schema_check(
        url: Url,
        eu_energy_label: Annotated[bool, Field(description="Also require EU energy-label "
                                                           "markup on Product schema.")] = False,
    ) -> dict:
        """Extract every JSON-LD block on a page, list the schema types found and any
        unparseable blocks, and validate Product markup against Google's merchant-listing
        rules (deprecated types, missing offers/price/availability, etc.)."""
        page = await runner.run("parse_html.py", [*_flag("url", url), "--json"],
                                timeout=settings.timeout_s + 60)
        blocks = page.get("schema") or []
        types: set[str] = set()
        _find_types(blocks, types)
        products: list[dict] = []
        _products(blocks, products)
        validation = None
        if products:
            args = ["-", "--json"] + (["--eu"] if eu_energy_label else [])
            validation = await runner.run("schema_ecommerce_validate.py", args,
                                          stdin=json.dumps(products))
        return {
            "url": url,
            "json_ld_blocks": len(blocks),
            "types_found": sorted(types),
            "invalid_blocks": page.get("schema_invalid"),
            "schema": blocks,
            "product_validation": validation,
            "note": None if blocks else
                    "No JSON-LD in the served HTML. If the site injects it with JavaScript, "
                    f"re-check with {p}render_page.",
        }

    @tool("schema_generate", CLOSED, "Generate JSON-LD")
    async def schema_generate(
        kind: Annotated[Literal["reservation", "order", "discussion", "profile"],
                        Field(description="reservation (FoodEstablishmentReservation etc.), "
                                          "order (OrderAction), discussion "
                                          "(DiscussionForumPosting), profile (ProfilePage).")],
        fields: Annotated[dict[str, str | int | list[str]], Field(description=
            "Flag → value. reservation: provider*, start* (ISO 8601), end, party-size, "
            "reservation-id, reservation-for-name, customer-name, customer-email, "
            "reservation-kind. order: merchant*, order-url*, name, accepted-payment-method[], "
            "delivery-method[]. discussion: headline*, author*, url*, date*, text, "
            "date-modified, comment-count, likes. profile: name*, url*, description, same-as[], "
            "knows-about[], works-for, image, job-title. (* required)")],
        script_tag: Annotated[bool, Field(description="Wrap in <script type=application/ld+json>.")] = False,
    ) -> dict:
        """Generate valid Schema.org JSON-LD for the types the upstream project covers.
        Nothing is fetched; the output is built only from the fields you pass."""
        allowed = _SCHEMA_FIELDS[kind]
        args: list[str] = ["--indent=2"] + (["--script-tag"] if script_tag else []) + [kind]
        for key, val in fields.items():
            key = key.replace("_", "-")
            if key not in allowed:
                raise ToolError(f"Unknown field {key!r} for {kind}. Allowed: {', '.join(allowed)}.")
            if allowed[key] == "l":
                vals = [str(x) for x in (val if isinstance(val, list) else [val])]
                args += _list_flag(key, vals)
            elif isinstance(val, list):
                raise ToolError(f"Field {key!r} takes a single value.")
            else:
                args += _flag(key, val)
        return {"kind": kind, "json_ld": await runner.run("schema_generate.py", args)}

    # --------------------------------------------------------- fetch / render
    @tool("fetch_page", OPEN_WORLD, "Fetch a page")
    async def fetch_page(
        url: Url,
        render: Annotated[Literal["never", "auto", "always"], Field(description=
            "never: raw HTTP. auto: render with Chromium only if the page looks like an empty "
            "SPA shell. always: always render.")] = "never",
        max_chars: Annotated[int, Field(ge=1000, le=200_000,
                             description="Truncate the returned body to this many characters.")] = 20_000,
        timeout: Timeout = 30,
    ) -> dict:
        """Fetch a page through the SSRF-safe fetcher: status, final URL, redirect chain,
        response headers, timing (TTFB / response time from this server's location) and body."""
        args = [url, "--json", f"--render={render}", f"--timeout={timeout}"]
        return await runner.run("fetch_page.py", args, browser=render != "never",
                                field_limit=max_chars, timeout=timeout + 60)

    @tool("render_page", OPEN_WORLD, "Render a page in headless Chromium")
    async def render_page(
        url: Url,
        mode: Annotated[Literal["auto", "always"], Field(description=
            "auto renders only when an SPA shell is detected; always forces a render.")] = "always",
        viewport: Literal["desktop", "laptop", "tablet", "mobile"] = "desktop",
        block: Annotated[list[Literal["image", "media", "font", "stylesheet"]],
                         Field(description="Resource types to skip (faster, less faithful).")] = [],
        accessibility_tree: Annotated[bool, Field(description="Include the accessibility-tree "
                                                              "snapshot.")] = False,
        max_chars: Annotated[int, Field(ge=1000, le=200_000)] = 20_000,
    ) -> dict:
        """Render with JavaScript (Chromium, all traffic forced through upstream's egress guard)
        and return the DOM-derived HTML, main-content text, publication date and JSON-LD. Use
        when raw HTML is an empty shell or markup is injected client-side."""
        args = [url, "--json", f"--mode={mode}", f"--viewport={viewport}",
                f"--max-text={max_chars}"]
        for b in block:
            args.append(f"--block={b}")
        if accessibility_tree:
            args.append("--a11y-tree")
        return await runner.run("render_page.py", args, browser=True, field_limit=max_chars)

    @tool("screenshot", OPEN_WORLD, "Page screenshot")
    async def screenshot(
        url: Url,
        viewport: Literal["desktop", "laptop", "tablet", "mobile"] = "desktop",
        full_page: bool = False,
        hide_overlays: Annotated[bool, Field(description="Hide cookie banners/chat widgets. Off "
                                                         "by default; leave off for visual audits.")] = False,
    ) -> list:
        """Capture a screenshot with headless Chromium and return it as an image."""
        with tempfile.TemporaryDirectory(prefix="seo-mcp-") as wd:
            args = [url, "--output=shots", f"--viewport={viewport}", "--json"]
            if full_page:
                args.append("--full")
            if hide_overlays:
                args.append("--hide-overlays")
            meta = await runner.run("capture_screenshot.py", args, browser=True, workdir=wd)
            shots = sorted(Path(wd, "shots").glob("*.png"))
            if not shots:
                raise ToolError(f"No screenshot was produced: {json.dumps(meta)[:400]}")
            data = shots[0].read_bytes()
            if len(data) > 3_500_000:
                raise ToolError("Screenshot is too large to return; retry without full_page.")
        return [Image(data=data, format="png"), json.dumps(meta)]

    # ------------------------------------------------------------ performance
    @tool("page_speed", OPEN_WORLD, "PageSpeed + Core Web Vitals")
    async def page_speed(
        url: Url,
        strategy: Literal["mobile", "desktop", "both"] = "both",
        source: Annotated[Literal["both", "lab", "field"], Field(description=
            "lab = PageSpeed Insights/Lighthouse run; field = real-user CrUX data (needs a "
            "server Google API key); both = merged.")] = "both",
        form_factor: Annotated[Literal["PHONE", "DESKTOP", "TABLET"] | None,
                               Field(description="CrUX form-factor filter.")] = None,
    ) -> dict:
        """Lighthouse lab scores and real-user Core Web Vitals (LCP, INP, CLS) via the Google
        PageSpeed Insights and CrUX APIs. Slow: PSI takes 20-60 seconds per strategy."""
        if source == "field":
            need_google_key("Field (CrUX) data")
        args = [url, f"--strategy={strategy}", "--json"]
        if source == "field":
            args.append("--crux-only")
        elif source == "lab":
            args.append("--psi-only")
        if form_factor:
            args.append(f"--form-factor={form_factor}")
        return await runner.run("pagespeed_check.py", args, timeout=settings.timeout_s + 90)

    @tool("lcp_subparts", OPEN_WORLD, "LCP subparts from CrUX")
    async def lcp_subparts(
        url: Url,
        form_factor: Literal["PHONE", "DESKTOP", "TABLET", "ALL_FORM_FACTORS"] = "PHONE",
    ) -> dict:
        """Break Largest Contentful Paint into TTFB, resource-load delay, load time and render
        delay using real-user CrUX data, to show which phase to fix."""
        need_google_key("LCP subparts")
        return await runner.run("lcp_subparts.py", [url, f"--form-factor={form_factor}", "--json"])

    @tool("preload_check", OPEN_WORLD, "Speculation rules / bfcache / preload")
    async def preload_check(url: Url) -> dict:
        """Detect Speculation Rules, prerender/prefetch, <link rel=preload> and bfcache blockers
        (Cache-Control: no-store, unload handlers) that affect navigation speed."""
        return await runner.run("preload_check.py", [url, "--json"])

    # --------------------------------------------------- technical / transport
    @tool("transport_check", OPEN_WORLD, "TLS, security headers, redirects")
    async def transport_check(url: Url, timeout: Annotated[int, Field(ge=3, le=60)] = 10) -> dict:
        """Read the TLS certificate (expiry, hostname match, chain), grade security headers,
        and follow http→https and www/non-www redirects. Flags what stops browsers or crawlers."""
        return await runner.run("transport_check.py", [url, f"--timeout={timeout}", "--json"],
                                timeout=timeout * 12 + 30)

    @tool("sitemap_discovery", OPEN_WORLD, "Find and analyse sitemaps")
    async def sitemap_discovery(
        url: Url,
        expand: Annotated[bool, Field(description="Also read every sitemap found (follows an "
                                                  "index one level) and return per-file stats.")] = True,
        max_children: Annotated[int, Field(ge=0, le=500)] = 50,
        sample: Annotated[int, Field(ge=0, le=100)] = 5,
    ) -> dict:
        """Discover sitemaps from robots.txt and common paths; with `expand`, count URLs,
        duplicates, lastmod quality, off-host entries and protocol-limit problems."""
        args = [url, "--json"]
        if expand:
            args += ["--expand", f"--max-children={max_children}", f"--sample={sample}"]
        return await runner.run("sitemap_discovery.py", args, timeout=settings.timeout_s + 60)

    @tool("crawl_site", OPEN_WORLD, "Bounded site crawl")
    async def crawl_site(
        url: Url,
        max_pages: Annotated[int, Field(ge=1, le=500)] = 25,
        max_depth: Annotated[int, Field(ge=1, le=8)] = 3,
        include_sitemap: Annotated[bool, Field(description="Compare against sitemap URLs to find "
                                                          "orphans and uncrawled pages.")] = True,
    ) -> dict:
        """Crawl internal links breadth-first (robots.txt-aware, same-site only, rate-limited)
        and report status codes, depth, titles, duplicate/missing metadata, orphans and broken
        links. The page cap is also limited by the server's SEO_MCP_MAX_CRAWL_PAGES."""
        pages = min(max_pages, settings.max_crawl_pages)
        args = [url, "--json", f"--max-pages={pages}", f"--max-depth={max_depth}"]
        if not include_sitemap:
            args.append("--no-sitemap")
        return await runner.run("crawl_site.py", args, timeout=min(600, 30 + pages * 4))

    # -------------------------------------------------------------- AI search
    @tool("ai_readiness", OPEN_WORLD, "AI search & agent readiness")
    async def ai_readiness(
        url: Url,
        ua_matrix: Annotated[bool, Field(description="Also request the site once per AI "
                                                     "user-agent and compare answers (many requests).")] = False,
    ) -> dict:
        """Check whether AI crawlers and agents can reach and use the site: robots.txt rules per
        AI bot (GPTBot, ClaudeBot, PerplexityBot, Google-Extended…), Content-Signal, llms.txt,
        Markdown delivery, ARD manifest, /.well-known documents, server-rendered content and
        WebMCP hints. Each check has priority, evidence and fix."""
        args = [url, "--json"] + (["--ua-matrix"] if ua_matrix else [])
        return await runner.run("agentic_check.py", args, timeout=settings.timeout_s + 60)

    @tool("lighthouse_agentic", OPEN_WORLD, "Lighthouse Agentic Browsing")
    async def lighthouse_agentic(
        url: Url, strategy: Literal["mobile", "desktop", "both"] = "mobile") -> dict:
        """Read Lighthouse's Agentic Browsing category fractions through PageSpeed Insights."""
        return await runner.run("lighthouse_agentic.py", [url, f"--strategy={strategy}", "--json"],
                                timeout=settings.timeout_s + 90)

    @tool("agent_ux", OPEN_WORLD, "Agent-friendliness of a page")
    async def agent_ux(url: Url) -> dict:
        """Audit how easily an AI agent can operate the page: labelled controls, form structure,
        stable selectors, semantic landmarks."""
        return await runner.run("agent_ux_check.py", [url, "--json"])

    # ------------------------------------------------------ content & quality
    @tool("content_quality", CLOSED, "Content quality scoring")
    async def content_quality(text: Text) -> dict:
        """Score text against Google's Quality Rater Guidelines low-quality triggers: filler,
        AI-typical phrasing, information density, repetition. Advisory signals, not an
        "is this AI" verdict."""
        return await runner.run("content_quality.py", ["-", "--json", "--threshold=0"], stdin=text)

    @tool("content_verify", CLOSED, "Claim & citation-gap finder")
    async def content_verify(text: Text) -> dict:
        """Extract verifiable claims (statistics, quantities, authority, dates, comparatives) and
        flag which have no nearby citation. Does not check whether a claim is true."""
        return await runner.run("content_verify.py", ["-", "--json"], stdin=text)

    @tool("metadata_template", CLOSED, "Templated metadata detector")
    async def metadata_template(
        title: Annotated[str, Field(max_length=1000)],
        description: Annotated[str, Field(max_length=2000)],
        url: Url | None = None,
    ) -> dict:
        """Detect machine-templated title/description pairs (description restates the title and
        ends in a stock call to action)."""
        args = [*_flag("title", title), *_flag("description", description), "--json"]
        if url:
            args += _flag("url", url)
        return await runner.run("metadata_template.py", args)

    @tool("parasite_risk", OPEN_WORLD, "Parasite-SEO risk scan")
    async def parasite_risk(
        urls: Annotated[list[Url], Field(min_length=1, max_length=20)]) -> dict:
        """Scan up to 20 URLs for parasite-SEO signals (third-party hosted content, spam
        patterns, off-topic sections)."""
        return await runner.run("parasite_risk.py", [*urls, "--json"],
                                timeout=settings.timeout_s + 30)

    @tool("image_duplicates", OPEN_WORLD, "Duplicate image finder")
    async def image_duplicates(
        url: Url, limit: Annotated[int, Field(ge=2, le=100)] = 30) -> dict:
        """Group exact (SHA-256) and near-duplicate (dHash) images on a page."""
        return await runner.run("image_duplicates.py", [*_flag("url", url), f"--limit={limit}"],
                                timeout=settings.timeout_s + 60)

    # ------------------------------------------------------------- misc / data
    @tool("ucp_check", OPEN_WORLD, "Universal Commerce Protocol audit")
    async def ucp_check(site: Url, probe_endpoints: bool = False) -> dict:
        """Audit a store's Universal Commerce Protocol profile for agent-driven checkout."""
        args = [site, "--json"] + (["--probe-endpoints"] if probe_endpoints else [])
        return await runner.run("ucp_check.py", args)

    @tool("google_updates", CLOSED, "Google search update history")
    async def google_updates(
        since: Annotated[str | None, Field(pattern=r"^\d{4}(-\d{2}(-\d{2})?)?$",
                          description="yyyy, yyyy-mm or yyyy-mm-dd.")] = None,
        kinds: list[Literal["core", "spam", "core+spam", "policy", "qrg", "product", "schema",
                            "cwv", "discover", "documentation"]] = [],
        limit: Annotated[int, Field(ge=0, le=200, description="0 = every match.")] = 10,
        unverified_only: bool = False,
    ) -> dict:
        """Query the bundled, primary-source-checked list of Google Search updates (core and
        spam updates, policy and guideline changes). Reports how stale the bundle is."""
        args = ["--json", f"--limit={limit}"] + [f"--kind={k}" for k in kinds]
        if since:
            args.append(f"--since={since}")
        if unverified_only:
            args.append("--unverified")
        return await runner.run("seo_updates.py", args)

    @tool("serp_overlap", CLOSED, "SERP overlap matrix")
    async def serp_overlap(
        serps: Annotated[list[dict[str, Any]], Field(min_length=2, max_length=50, description=
            'Saved organic results in rank order: [{"keyword": "...", "urls": ["https://…"]}]. '
            "Ads and SERP features must already be excluded.")]) -> dict:
        """Pairwise top-10 overlap between keywords' SERPs, to decide whether keywords need one
        page or separate pages. No network access; works only on the results you supply."""
        return await runner.run("serp_overlap.py", ["-"], stdin=json.dumps({"serps": serps}))

    return names
