# What was mapped, and what was left out

Source: [claude-seo](https://github.com/AgriciDaniel/claude-seo) 3.0.0 @ `f599db7` by Daniel Agrici (AgriciDaniel) (MIT).
Generated from `src/claude_seo_mcp/catalog.json` by `tools/gen_mapping.py`; a test fails if upstream
gains a script or skill that is in neither list.

## Tools (24)

| MCP tool | Upstream script | Needs | What it does |
|---|---|---|---|
| `seo_page_audit` | `page_checks.py` | fetches the target URL | 49 deterministic on-page checks (title, meta, headings, canonical, images, links, social, JSON-LD syntax) |
| `seo_parse_page` | `parse_html.py` | fetches the target URL | Extract SEO elements: title, meta, heading outline, links, images, hreflang, JSON-LD |
| `seo_schema_check` | `parse_html.py + schema_ecommerce_validate.py` | fetches the target URL | Extract JSON-LD from a page; validate Product markup against Google merchant rules |
| `seo_schema_generate` | `schema_generate.py` | no network, works on supplied input | Generate JSON-LD: Reservation, OrderAction, DiscussionForumPosting, ProfilePage |
| `seo_fetch_page` | `fetch_page.py` | fetches the target URL | SSRF-safe page fetch with timing, headers, optional render |
| `seo_render_page` | `render_page.py` | headless Chromium | Headless-rendered HTML, extracted text, dates, JSON-LD; SPA-aware |
| `seo_screenshot` | `capture_screenshot.py` | headless Chromium | Viewport screenshots (desktop/laptop/tablet/mobile) returned as images |
| `seo_page_speed` | `pagespeed_check.py` | Google API (server key) | PageSpeed Insights lab data + CrUX field data |
| `seo_lcp_subparts` | `lcp_subparts.py` | Google API (server key) | LCP subparts breakdown from CrUX |
| `seo_ai_readiness` | `agentic_check.py` | fetches the target URL | AI/agent readiness: robots.txt AI crawlers, llms.txt, Markdown delivery, ARD, .well-known, WebMCP |
| `seo_lighthouse_agentic` | `lighthouse_agentic.py` | Google API (server key) | Lighthouse Agentic Browsing score via PageSpeed Insights |
| `seo_agent_ux` | `agent_ux_check.py` | fetches the target URL | Agent-friendliness of a page (forms, labels, structure) |
| `seo_transport_check` | `transport_check.py` | fetches the target URL | TLS certificate, security headers, http→https and www redirects |
| `seo_sitemap_discovery` | `sitemap_discovery.py` | fetches the target URL | Find and analyse sitemaps via robots.txt and common paths |
| `seo_crawl_site` | `crawl_site.py` | fetches the target URL | Bounded robots-aware internal-link crawl: orphans, depth, status codes |
| `seo_preload_check` | `preload_check.py` | fetches the target URL | Speculation Rules, bfcache hints, preload/prerender detection |
| `seo_content_quality` | `content_quality.py` | no network, works on supplied input | QRG-aligned filler / AI-pattern / density / repetition scoring of text |
| `seo_content_verify` | `content_verify.py` | no network, works on supplied input | Extract verifiable claims and flag those lacking citations |
| `seo_metadata_template` | `metadata_template.py` | no network, works on supplied input | Detect templated title/description pairs |
| `seo_parasite_risk` | `parasite_risk.py` | fetches the target URL | Parasite-SEO risk scan for a list of URLs |
| `seo_image_duplicates` | `image_duplicates.py` | fetches the target URL | Exact and near-duplicate images on a page (SHA-256 + dHash) |
| `seo_ucp_check` | `ucp_check.py` | fetches the target URL | Universal Commerce Protocol profile audit |
| `seo_google_updates` | `seo_updates.py` | no network, works on supplied input | Primary-source Google search update history (bundled data) |
| `seo_serp_overlap` | `serp_overlap.py` | no network, works on supplied input | Pairwise overlap matrix from saved SERP results |

Support scripts vendored only because tools import them: `browser_proxy.py`, `google_auth.py`, `profile_paths.py`, `url_safety.py`.

## Prompts (19): skill guides

Each `skills/<name>/SKILL.md` becomes a prompt of the same name (argument: `target`). Script launches
in the text are rewritten to name the equivalent MCP tool; steps whose script has no tool are marked
so the model skips them rather than inventing output. `references/*.md` are served as resources
(`seo://skills/<skill>/references/<file>.md`).

`seo`, `seo-audit`, `seo-page`, `seo-technical`, `seo-content`, `seo-content-brief`, `seo-schema`, `seo-sitemap`, `seo-images`, `seo-geo`, `seo-agentic`, `seo-local`, `seo-plan`, `seo-programmatic`, `seo-competitor-pages`, `seo-hreflang`, `seo-cluster`, `seo-sxo`, `seo-ecommerce`

## Left out, and why

### Skills

| Skill | Reason |
|---|---|
| `seo-google` | Drives Google OAuth APIs (GSC, GA4, Indexing). |
| `seo-backlinks` | Needs backlink API credentials. |
| `seo-dataforseo` | Paid DataForSEO MCP mirror; belongs in DataFlowSEO's MCP. |
| `seo-maps` | Needs DataForSEO / Maps API access. |
| `seo-drift` | Needs persistent baseline storage (see drift scripts). |
| `seo-flow` | FLOW prompt-library sync tooling. |
| `seo-publish` | Writes to Git and opens PRs; not a hosted-server job. |
| `seo-image-gen` | Image generation extension (separate paid API). |
| `seo-bing` | Bing Webmaster / IndexNow credentials. |
| `seo-shopify` | Shopify Crawler Access credentials. |
| `seo-posthog` | PostHog MCP mirror. |

### Scripts

- `agentic_fix.py`, `analyze_visual.py`, `content_humanize.py`, `gbp_deprecation_lint.py`, `iptc_ai_label.py`, `keyword_discover.py`, `product_matrix.py`: Works on local files / prior crawl output, or rewrites content. Candidate for a later release.
- `backlinks_auth.py`, `bing_webmaster.py`, `commoncrawl_graph.py`, `validate_backlink_report.py`, `verify_backlinks.py`: Backlink workflow: needs Bing API credentials or multi-GB Common Crawl graph downloads.
- `claude-seo`, `consistency_check.py`, `portability_check.py`, `release_sign.py`, `runtime.py`, `sync_flow.py`, `validate_audit_data.py`, `verify_release.py`: Upstream plugin tooling (installer, release signing, repo lint), not SEO analysis.
- `crux_history.py`, `ga4_report.py`, `google_properties.py`, `gsc_inspect.py`, `gsc_query.py`, `indexing_notify.py`, `keyword_planner.py`, `nlp_analyze.py`, `youtube_search.py`: Needs a Google OAuth/service-account identity or paid Ads access. A shared hosted server should not hold one user's Google login; add per-user OAuth later if wanted.
- `dataforseo_costs.py`, `dataforseo_merchant.py`, `dataforseo_normalize.py`: Paid DataForSEO API helpers. DataFlowSEO's own MCP is the natural home for these.
- `domain_history.py`: Shells out to the system whois binary; not present in the slim image.
- `drift_baseline.py`, `drift_compare.py`, `drift_history.py`, `drift_report.py`: Stateful: baselines live in a local SQLite file. Needs per-user persistent storage before it can be hosted.
- `google_report.py`: PDF/XLSX report generator (WeasyPrint, matplotlib, openpyxl). Heavy native deps, produces files, not a tool call.
- `indexnow_submit.py`: Writes outward (submits URLs to search engines). Deliberately not exposed on a shared endpoint.
- `matomo_auth.py`, `matomo_report.py`, `shopify_crawl.py`, `shopify_env.py`: Per-site credentials (Matomo token, Shopify Crawler Access signing key).
- `unlighthouse_http_proxy.cjs`, `unlighthouse_run.py`: Needs Node and the Unlighthouse CLI; heavy, minutes-long runs.
