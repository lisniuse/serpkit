# AGENTS.md

Guidance for AI coding agents (and humans) working in this repository.

## What this project is

`serpkit` is a **single-file Python CLI** (`search.py`) for stealth web search and
page crawling. The browser backend is **CloakBrowser only** (a Chromium patched at
the C++ source level, `pip install cloakbrowser`) — there is no bundled-Chromium
fallback and no runtime JS stealth injection anymore. Playwright is used purely as
the driver API underneath CloakBrowser's wrapper.

The 2026-12-09 redesign removed the entire structured-extraction layer: **no JSON
export, no per-engine CSS selectors, no deep-crawl**. A "search" opens the engine's
SERP and prints it as cleaned HTML; that IS the result. Do not reintroduce
extraction schemas — the design philosophy is "schema-free, see-what-comes"
(见招拆招): one stable output format that cannot rot when a site redesigns.

## Commands

```bash
pip install -r requirements-dev.txt        # deps (incl. pytest)
pytest                                     # CI-safe unit tests (all browser calls mocked)
pytest tests/test_live_engines.py -m live -v -s          # real availability check, needs CloakBrowser login
PROXY=http://127.0.0.1:7890 pytest tests/test_live_engines.py -m live -v -s   # + international engines
python search.py -q "query" -e bing --md   # typical usage
```

There is no build step, no linter config, no packaging. Edit one file: `search.py`.

## The output contract (do not break)

- **stdout carries ONLY the document** (cleaned HTML, or Markdown with `--md`).
  Every `[INFO]/[WARN]/[CAPTCHA]` message goes to **stderr**. Tests and callers
  rely on this for `> file.html` redirection.
- Cleaning (`clean_html()`): removes `<style>/<link>/<script>/<noscript>/<meta>/
  <template>/<slot>` subtrees, **all attributes except `<a href>`**, comments, and
  `<head>`; emits compressed single-line body HTML. No tag pruning beyond that list.
- Batch mode (`--batch-file`): per-query block `<!-- [i/N] engine=… query=… -->`
  + SERP HTML; failures inline as `<!-- ERROR: … -->`, never abort the batch.
- `--md` funnels through markdownify (ATX headings). Block-delimiter comments must
  be added OUTSIDE the HTML→MD conversion (converter eats comments).
- Exit codes: `0` content ok · `1` args/config/license error · `2` Google `/sorry/`
  CAPTCHA · `3` page had (near-)no visible content (< 40 chars heuristic in
  `_content_size()`) — schedulers treat 3 as soft-fail and rotate engines.
- **All CLI text goes through `t()`** (`_STRINGS` en/zh dicts at the top of
  search.py). Language: `SERPKIT_LANG` env > system locale. New user-facing
  strings MUST be added to BOTH dicts — `test_i18n.py::test_lang_dicts_parity`
  fails otherwise. Batch headers/`<!-- -->` delimiters are machine surfaces:
  never translate them.

## Architecture map (search.py, top-down)

| Region | Notes |
|--------|-------|
| `ENGINES` | ONLY `(name, url-template)` tuples with a `{query}` placeholder; aliases `g/b/ddg`. There is a unit test guarding against extraction keys returning. |
| `REGION_I18N` / `DEFAULT_I18N` | locale/timezone per engine region, passed to the CloakBrowser binary + context. |
| `CLOAK_HELP` / `_cloak()` | when cloakbrowser is missing/denied: print the install tutorial, exit 1 (never silently fall back). |
| `clean_html` / `_html_to_text` / `html_to_markdown` / `_fmt` | rendering funnel — every stdout path ends in `_fmt()`. |
| Persistent server: `SERVER_STATE`, `_server_browser()`, `_serve_main()`, `--server auto/off/stop/status` | first run spawns a DETACHED `python search.py --__serve` process that owns the browser and publishes a CDP endpoint (`http://127.0.0.1:<port>`, opened via an extra `--remote-debugging-port` arg, which coexists with Playwright's transport — verified); later runs `connect_over_cdp`, and **must only disconnect, never `browser.close()`** the shared instance (`_close_context()` enforces this). Headless/proxy params are baked into the binary: a param mismatch kills+respawns the server. Idle self-exit via `last_seen` timestamp (`SERPKIT_IDLE_TTL`, default 900s). |
| `create_context()` | server first, direct launch as fallback path. |
| `_settle()` | post-goto convergence WITHOUT selectors: delay + capped networkidle + Google `/sorry/` sniff. |
| `do_search` / `do_crawl` / `do_batch_search` | the three flows; batch runs engines strictly sequentially (license = 1 concurrent session). |

Runtime state files (all gitignored, under `user_data/` unless `ASX_STATE_FILE`
redirects): `storage_state.json` (session cookies), `cloak_server.json` (server
endpoint/pid), `cloak_server.lock` (spawn race guard). Concurrent callers must
give each process its own `ASX_STATE_FILE` path.

## Testing rules

- Unit tests (`tests/test_*.py` except `test_live_engines.py`) must stay
  **network-free and browser-free** — fake `sync_playwright`/`connect_over_cdp`
  via the fakes in `conftest.py`. Nothing in the default `pytest` run may launch
  CloakBrowser or touch the real `user_data/` (the autouse `isolate` fixture
  redirects it to tmp).
- `test_live_engines.py` is `@pytest.mark.live`, deselected by default
  (`pytest.ini` addopts). It hits real engines SEQUENTIALLY only — the free
  CloakBrowser license allows 1 concurrent session and engines rate-limit
  parallel queries.
- If you change cleaning/markdown behavior, update `test_cleaning.py` AND the
  contract sections of both READMEs (they are duplicated deliberately).

## Environment gotchas

- **Windows**: `search.py` force-reconfigures stdout/stderr to UTF-8 (console
  defaults to GBK and dies on unmapped crawled chars). Do not remove that block.
- **Network (mainland China)**: international engines need `--proxy`; the initial
  CloakBrowser binary download is CDN-throttled and slow — pre-fetch with a proxy.
  A running server makes `--server off` launches hit the license cap (warns).
- CloakBrowser wrapper is **not** a browser: `cloakbrowser.launch()` starts its own
  nested Playwright — always use `build_launch_options()` + `pw.chromium.launch()`
  inside an existing `sync_playwright()` block (as `search.py` does).

## Repo conventions

- Commit messages: plain English/Chinese descriptive, single logical change per
  commit. **Never add Claude/AI attribution lines to commits.**
- Source comments/docstrings: English (translated uniformly in f3b19d3).
- User-facing docs are bilingual: `README.md` (en) + `README.zh-CN.md` (zh) —
  contract changes must land in both, same section names.
- `.gitignore` treats every dotfile as local state (`.*` + `!.gitignore`); do not
  commit tool/editor dot-dirs.
- Compliance: scraping for legal personal study/research only; respect engine ToS.
