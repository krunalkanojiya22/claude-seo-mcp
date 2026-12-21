# Third-party notice

This server is built on **claude-seo** by **Daniel Agrici (AgriciDaniel)**.

- Project: https://github.com/AgriciDaniel/claude-seo
- Licence: MIT, Copyright (c) 2026 agricidaniel
- Vendored version: see `src/claude_seo_mcp/vendor/claude_seo/UPSTREAM.json` (version, commit)

What is vendored, unmodified (byte-for-byte; a test enforces this), under
`src/claude_seo_mcp/vendor/claude_seo/`:

- the Python scripts listed in `UPSTREAM.json` (the analysis logic behind every tool),
- the `SKILL.md` guides and `references/*.md` files of the skills listed in
  `src/claude_seo_mcp/catalog.json` (served as MCP prompts and resources),
- `data/google-updates.json` (read by the `google_updates` tool).

Everything outside `vendor/` is new code written for this server. The upstream licence, which
must accompany copies of the upstream work, follows in full and is also at
`src/claude_seo_mcp/vendor/claude_seo/LICENSE`.

---

MIT License

Copyright (c) 2026 agricidaniel

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
