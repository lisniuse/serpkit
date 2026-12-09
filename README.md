# serpkit

**English** | [简体中文](README.zh-CN.md)

Stealth search / crawl **CLI** running on [CloakBrowser](https://github.com/CloakHQ/cloakbrowser) — a Chromium patched **at the C++ source level** for bot detection. The code covers 20 search engines (18 verified usable in the 2026-12-09 field test — see [field-tested availability matrix](#field-tested-availability-matrix-important)); a search simply opens the engine's SERP and prints it as **clean pure HTML**. There is no JSON schema, no per-engine extraction selectors and no deep-crawl mode anymore (2026-12-09 redesign, see [Output Contract](#output-contract)). Any URL can also be extracted as HTML or **Markdown**. CLI messages are bilingual (English / 简体中文), auto-detected from the system locale or forced via `SERPKIT_LANG`. **This repo is CLI-only — no platform integrations (Claude Code skill / MCP / IDE) ship here.** Integration is left to the user.

---

## Table of Contents

- [Installation](#installation)
- [Browser Keep-Alive](#browser-keep-alive-persistent-server)
- [Quick Start](#quick-start)
- [CLI Options](#cli-options)
- [Output Contract](#output-contract)
- [Markdown Rendering](#markdown-rendering-md)
- [Batch Mode](#batch-mode---batch-file)
- [Supported Search Engines](#supported-search-engines)
- [URL Crawl Mode](#url-crawl-mode)
- [Session Management](#session-management)
- [Anti-Bot Measures](#anti-bot-measures)
- [CAPTCHA Handling](#captcha-handling)
- [Exit Codes](#exit-codes)
- [Environment Variables](#environment-variables)
- [Project Structure](#project-structure)
- [Notes](#notes)

---

## Installation

**Requirements:** Python 3.9+

```bash
git clone git@github.com:lisniuse/serpkit.git
cd serpkit
pip install -r requirements.txt      # cloakbrowser(+playwright) bs4 lxml markdownify
cloakbrowser login                   # free key by email (1 concurrent session)
                                     # or https://cloakbrowser.dev/free , or set
                                     # CLOAKBROWSER_LICENSE_KEY=cb_xxx for CI/headless
```

The **first serpkit run** auto-downloads CloakBrowser's patched Chromium binary (~300 MB). If that download is slow from your network, export a proxy once:

```bash
HTTPS_PROXY=http://127.0.0.1:7890 cloakbrowser doctor
```

No `playwright install` is needed — CloakBrowser ships its own binary; Playwright is only the driver API underneath. If CloakBrowser is missing or its license fails, serpkit prints a step-by-step install guide and exits `1` (there is **no bundled-Chromium fallback anymore**).

---

## Browser Keep-Alive (persistent server)

By default (`--server auto`) the CloakBrowser process **outlives the CLI**: the
first run spawns a detached server holding the browser open and publishes its
CDP endpoint in `user_data/cloak_server.json`; later runs `connect_over_cdp`
to it and only disconnect on exit — no repeated startup/license handshake.

```bash
python search.py --server status   # pid / uptime / params of the resident browser
python search.py --server stop     # kill it (also auto-replaced when headless/proxy params change)
python search.py --server off ...  # bypass the server, launch & close per run
```

Notes:

- The server self-exits after 15 min without a client (`SERPKIT_IDLE_TTL` to change).
- Free license = 1 session: with a server running, `--server off` launches a **second** browser that the license will deny → stop the server first.
- The resident browser is **shared machine-wide** — cookies live in the per-run session file as usual, but don't run two server-mode CLIs against one server expecting cookie isolation (use `ASX_STATE_FILE` per process).

## Quick Start

```bash
# Search (default engine: google) — stdout is cleaned SERP HTML
python search.py -q "Python asyncio tutorial"

# Pick an engine
python search.py -q "Python 异步编程" -e baidu

# Markdown instead of HTML
python search.py -q "GTA6 移植进度" -e bing --md

# Crawl any URL — HTML, plain text or Markdown
python search.py -u https://example.com
python search.py -u https://some.site/article --md
```

---

## CLI Options

| Flag | Short | Default | Description |
|------|-------|---------|-------------|
| `--query` | `-q` | — | Search query |
| `--engine` | `-e` | `google` | Search engine name (see list below) |
| `--url` | `-u` | — | Crawl a specific URL, return clean HTML |
| `--wait-for` | — | — | Wait for a CSS selector before extracting (`-u` crawl only) |
| `--no-headless` | — | — | Run browser in headed (visible) mode |
| `--proxy` | — | — | Proxy URL passed straight to the CloakBrowser binary, e.g. `http://127.0.0.1:7890` or `socks5://user:pass@host:port` |
| `--md` | — | — | Render output as **Markdown** in every mode (needs `pip install markdownify`) |
| `--as-text` | — | — | `-u` crawl returns plain text (`--md` wins if both given) |
| `--no-auto-close` | — | — | Keep browser open after output (press Enter to close) |
| `--list-engines` | — | — | List engines and their URL templates, then exit |
| `--clear-session` | — | — | Delete saved browser session/cookies and exit |
| `--batch-file` | — | — | Batch mode, see [below](#batch-mode---batch-file) |
| `--server` | — | `auto` | Browser keep-alive: `auto` = reuse/keep a detached CloakBrowser server across runs · `off` = per-run launch · `stop` / `status` manage it (env `SERPKIT_SERVER`) |

Removed by the 2026-12-09 redesign: `--json`, `--deep`, `--deep-html`, `--deep-workers`, `--workers`, `-n`, `--browser` (CloakBrowser is the only backend now).

---

## Output Contract

**stdout is pure HTML — there is no JSON export.** The engine config in code carries *only* each engine's name + search-URL template; all extraction selectors are gone because nothing is parsed into a schema anymore: the cleaned SERP itself is the result.

**Cleaning rules** (identical for SERP pages and `-u` crawls):

| Removed | Kept |
|---------|------|
| `<style>`, `<link>` (stylesheets), `<script>`, `<noscript>`, `<meta>`, `<template>`/`<slot>` tags **with their subtrees** | All other tags and text structure, untouched |
| **All attributes** — `class`, `id`, `style` (inline CSS), `data-*`, event handlers, tracking attributes | **Only `<a href>`** — links survive for citation tracing |
| HTML comments, the entire `<head>` | Only the `<body>` content; whitespace collapsed |

Guarantees:

- stdout carries **only** the document; every `[INFO]/[WARN]/[CAPTCHA]` line goes to stderr, so `> file.html` is always clean.
- Batch block delimiters are `<!-- -->` comments, so any stream remains valid HTML.
- There is no per-result structure to keep in sync when a site redesigns — page rot now only means "uglier HTML", never "broken parser".

---

## Markdown Rendering (`--md`)

Works in **every mode**, including crawling **any arbitrary URL**:

```bash
python search.py -u https://en.wikipedia.org/wiki/GTA_VI --md > gta6.md
python search.py -q "news" -e bing --md > serp.md
```

The cleaned HTML goes through [markdownify](https://pypi.org/project/markdownify/): real structure is mapped (`<h1-6>`→`#`, `<a href>`→`[text](url)`, `<table>`→GFM, `<ul>/<ol>`→`-`/`1.`), and everything with no Markdown counterpart (page chrome, nested `<div>/<span>` soup, form leftovers) degrades to its text content — schema-free by design. A post-pass removes the empty image/anchor shells left by attribute stripping. If `markdownify` isn't installed, serpkit warns once and falls back to plain text.

---

## Batch Mode (`--batch-file`)

Invoking the CLI per query pays a browser cold start every time. Batch mode starts **one browser**, groups queries by engine and runs them sequentially (CloakBrowser's free license = 1 concurrent session; a single failure never aborts the batch):

```bash
cat > queries.json <<'EOF'
[
  {"query": "泰国 橡胶 减产 2026", "engine": "baidu", "tag": "ru"},
  {"query": "opec supply cut", "engine": "google", "tag": "sc"}
]
EOF
python search.py --batch-file queries.json --proxy http://127.0.0.1:7890
```

Output is one HTML block per query, in input order:

```html
<!-- [1/2] engine=baidu query=泰国 橡胶 减产 2026 tag=ru -->
<body>…</body>

<!-- [2/2] engine=google query=opec supply cut tag=sc -->
<body>…</body>
```

Failed items keep their block header with an inline `<!-- ERROR: … -->`.

---

## Supported Search Engines

Run `python search.py --list-engines` for the full list with URL templates.

| Group | Engines |
|-------|---------|
| Global | `google`/`g` · `bing`/`b` · `duckduckgo`/`ddg` · `yahoo` · `yandex` · `ecosia` · `startpage` · `brave` · `ask` · `dogpile` · `searx` |
| China | `baidu` · `sogou` · `360` · `shenma` |
| East Asia | `naver` · `yahoo_jp` |
| Privacy | `metager` · `swisscows` |
| Russia | `mail` |

### Field-tested availability matrix (important)

"Supported in code" ≠ "returns results in your network environment". Latest batch test: **2026-12-09, CloakBrowser backend, mainland China + local :7890 proxy, `pytest -m live`** (visible-text ≥ 200 chars = OK). **18/20 engines pass** — several formerly "dead" ones work again, because whole-page output no longer depends on extraction selectors. Anti-bot policies drift; re-run the live suite before relying on this.

| Engine | Result | Notes |
|--------|:---:|-------|
| `baidu` `sogou` `360` `shenma` | ✅ | Chinese engines, direct; heavy consecutive queries trigger rate limiting (exit 3) — rotate |
| `google` `bing` `brave` `yahoo` `yandex` `mail` `naver` `yahoo_jp` | ✅ | Via proxy |
| `duckduckgo` `startpage` `swisscows` `metager` `searx` `dogpile` | ✅ | Revived: their old failure was selector rot, not blocking |
| `ask` | ⚠️ | SERP renders nearly empty (149 chars) — soft-fail territory |
| `ecosia` | ❌ | 0 chars — outright blocked from this network |

---

## URL Crawl Mode

`-u` / `--url` crawls any page and returns cleaned HTML (`--md` for Markdown, `--as-text` for plain text). Cleaning follows the [Output Contract](#output-contract); `--wait-for` handles SPA pages:

```bash
python search.py -u https://news-site.com/article/123 --wait-for ".article-body" --md
```

---

## Session Management

Browser session data (cookies, LocalStorage, SessionStorage) is saved to `user_data/storage_state.json` and reloaded on the next run, mimicking continued use of the same browser — which lowers the odds of being flagged as a bot.

- `user_data/` is gitignored and never committed
- If behavior gets weird, run `--clear-session` to start fresh
- CloakBrowser's own fingerprint seed lives in its profile/cache — deleting the serpkit session does not rotate it

---

## Anti-Bot Measures

All fingerprinting is delegated to **CloakBrowser's source-level patches** (UA, client hints, canvas/WebGL, plugins, hardware info, GPU values… patched in the Chromium binary itself). The serpkit layer adds:

| Measure | Description |
|---------|-------------|
| Region i18n | `locale` / timezone passed to the binary per engine region (`--lang`, fingerprint timezone) |
| Session persistence | Reuses cookies/storage like a long-lived browser |
| Human-like delays | Random 0.3–2.6s pacing after loads, plus settle-scroll on crawls |
| Proxy passthrough | HTTP/SOCKS5 straight to the binary (incl. authenticated SOCKS5) |
| Headless coherence | The patched binary reports consistent headless dimensions |

The former runtime JS stealth (init-script injection, spoofed headers, randomized UA) was **removed** — on a source-patched browser it would contradict the binary's own fingerprint and is itself a detection tell.

---

## CAPTCHA Handling

For Google, `/sorry/` is detected after load via the final URL and page title (no DOM rule needed) → stderr hint + exit `2`. What to do:

1. Change network path or IP (VPN node switch, mobile hotspot)
2. `--no-headless --no-auto-close` to solve it manually in the visible window
3. Switch engines / pace your calls

---

## Exit Codes

| Code | Meaning |
|------|---------|
| `0` | Success, page carried content |
| `1` | Argument/config error, or CloakBrowser missing/license failure (install guide printed) |
| `2` | Google CAPTCHA (`/sorry/`) — switch engine or use `--no-headless` to solve manually |
| `3` | Page had (near) **no visible content** (< 40 chars heuristic) — rate-limit soft-fail or genuinely empty; multi-engine schedulers can fail over |

---

## Environment Variables

| Variable | Purpose |
|----------|---------|
| `ASX_STATE_FILE` | Override the session state file path. **Concurrent/multi-process callers must give each process its own path**, otherwise they share one `storage_state.json` and cross-contaminate cookies |
| `CLOAKBROWSER_LICENSE_KEY` | CloakBrowser license key (instead of `cloakbrowser login`) |
| `SERPKIT_LANG` | Force CLI message language: `zh` / anything-else→English. Unset → auto-detect from system locale (`LC_ALL`/`LC_MESSAGES`/`LANG`, then the OS locale). Machine surfaces (batch headers, exit codes) stay language-neutral |
| `SERPKIT_SERVER` | Default for `--server` (`auto`/`off`) |
| `SERPKIT_IDLE_TTL` | Persistent-server self-exit seconds (default 900) |

---

## Project Structure

```
serpkit/
├── search.py           # the whole CLI, single file
├── requirements.txt    # Python dependencies
├── .gitignore
├── README.md           # English
├── README.zh-CN.md     # 简体中文
└── user_data/          # browser session data (auto-created, gitignored)
    └── storage_state.json
```

---

## Notes

1. **Network environment**: Google/Bing/Brave need a proxy from mainland China; Baidu/Sogou/360 may be limited from abroad.
2. **Licensing**: the free CloakBrowser key allows **one concurrent session** — batch mode is sequential by design. Parallel lanes would need CloakBrowser Pro.
3. **Rate limiting**: hammering one engine can trigger throttling or CAPTCHA; pace your calls (the tool inserts human delays automatically).
4. **Compliance**: respect each engine's terms of service; use for legal personal study and research only.
5. **First run**: slower (CloakBrowser binary download + Playwright init); later runs reuse the binary and session.
