#!/usr/bin/env python3
"""
serpkit - stealth search & crawl CLI on CloakBrowser (source-level stealth Chromium)

Usage:
  python search.py -q "search query"
  python search.py -q "search query" -e baidu
  python search.py -u https://example.com
  python search.py --list-engines

Browser: CloakBrowser ONLY (no Playwright-bundled-Chromium backend anymore).
If the package or license is missing, the CLI prints a step-by-step install
guide and exits 1 — see CLOAK_HELP below.

Output contract: stdout is PURE HTML — cleaned tag structure, all attributes
removed except <a href>; --md renders Markdown instead, -u --as-text plain text.
Engine config carries ONLY the search-URL parameter template (no extraction
selectors: there is no JSON schema to fill anymore; --deep was dropped for the
same reason — nothing reliably extracts result URLs anymore).
Browser keep-alive: by default a detached server process holds CloakBrowser
open between runs (CDP endpoint in user_data/cloak_server.json); later runs
connect to it instead of paying startup. Manage with --server stop|status,
disable with --server off (or SERPKIT_SERVER=off).
Exit codes: 0 ok · 1 args/config/license · 2 Google CAPTCHA (/sorry/) · 3 page had (near) no content
"""

import argparse
import json
import locale
import os
import random
import re
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Optional, List, Dict, Tuple

# ──────────────────────────── i18n ────────────────────────────
# Every CLI-facing string routes through t(). Language priority:
#   SERPKIT_LANG env  >  system locale (zh*/Chinese → 简体中文, anything else → en)
# Machine-readable surfaces (batch `<!-- -->` headers, JSON session files, exit
# codes) are deliberately NOT translated. argparse's own builtin error wording
# ("unrecognized arguments…") stays English — only our help strings translate.
_STRINGS: Dict[str, Dict[str, str]] = {
"en": {
 "err_playwright": "[ERROR] playwright not importable — it ships as a CloakBrowser dependency; run: pip install cloakbrowser",
 "err_bs4": "[ERROR] beautifulsoup4 not installed. Run: pip install beautifulsoup4 lxml",
 "cloak_help": """[ERROR] CloakBrowser is required but unavailable.

How to install (once):
  1. pip install cloakbrowser
     (pulls in playwright and this wrapper; Python >= 3.9)
  2. cloakbrowser login
     (free key by email, 1 concurrent session — or grab one at
      https://cloakbrowser.dev/free ; for CI/headless set the env var
      CLOAKBROWSER_LICENSE_KEY=cb_xxxxxxxx instead)
  3. First serpkit run then auto-downloads the patched Chromium binary
     (~300MB). If the download is slow from your network, give the step
     a proxy, e.g.:
        HTTPS_PROXY=http://127.0.0.1:7890 cloakbrowser doctor
     (or export HTTPS_PROXY before your first serpkit call)

Docs: https://github.com/CloakHQ/cloakbrowser
""",
 "err_cloak_start": "[ERROR] CloakBrowser failed to start: {err}",
 "info_seat_wait": "[INFO] license seat still busy from a recently closed session; retry {n}/3 in 20s ...",
 "warn_server_err": "[WARN] browser server failed to start ({err}); launching directly this run.",
 "warn_server_timeout": "[WARN] CloakBrowser server did not come up within 60s; launching directly.",
 "warn_off_conflict": "[WARN] a persistent server is still running — with the free license (1 concurrent session) a direct launch may be denied. Use --server stop.",
 "warn_md_missing": "[WARN] markdownify not installed (pip install markdownify); --md falls back to plain text.",
 "warn_state_save": "[WARN] failed to save session state: {err}",
 "info_reuse": "[INFO] reusing persistent CloakBrowser server (pid {pid}, up {up}s)",
 "info_server_idle": "[INFO] server idle, exiting.",
 "info_searching": "[INFO] Searching '{query}' on {engine} (CloakBrowser) ...",
 "info_crawling": "[INFO] Crawling: {url}",
 "info_keepopen": "[INFO] Keeping browser open, press Enter to close...",
 "info_empty": "[INFO] 0 content (soft-fail, exit 3)",
 "info_empty_url": "[INFO] page carried (near) no content (soft-fail, exit 3)",
 "info_session_cleared": "[INFO] Session cleared.",
 "info_session_none": "[INFO] No saved session found.",
 "err_unknown_engine": "[ERROR] Unknown engine '{engine}'. Use --list-engines to see options.",
 "err_batch_array": "[ERROR] --batch-file requires a JSON array",
 "captcha_hit": "[CAPTCHA] Google detected unusual traffic and demands a captcha; cannot continue.",
 "captcha_hint": "[CAPTCHA] Suggestions: change network/IP, retry after a while, or use --no-headless to solve the verification manually.",
 "server_stopped": "[INFO] server (pid {pid}) stopped.",
 "server_none": "[INFO] no server running.",
 "server_none_spawn": "[INFO] no server running (it spawns on the next search).",
 "server_status": "[INFO] server pid={pid} headless={headless} proxy={proxy} up {up}s cdp={cdp}",
 "list_header": "\nSupported search engines (engine = name + URL template, nothing else):\n",
 "list_shortcuts": "  Shortcuts: g=google, b=bing, ddg=duckduckgo\n",
 "grp_global": "Global", "grp_china": "China", "grp_eastasia": "East Asia",
 "grp_privacy": "Privacy", "grp_russia": "Russia",
 "ap_desc": "Stealth search & crawl CLI on CloakBrowser (source-level stealth Chromium)",
 "ap_epilog": """
Examples:
  python search.py -q "python asyncio tutorial"
  python search.py -q "weather today" -e bing
  python search.py -q "最新新闻" -e baidu --no-headless
  python search.py -u https://example.com
  python search.py -q "news" --md
  python search.py --list-engines
        """,
 "h_query": "Search query",
 "h_engine": "Search engine to use (default: google; see --list-engines)",
 "h_url": "Crawl a specific URL and return clean HTML body",
 "h_wait": "Wait for this CSS selector before extracting content (URL crawl only)",
 "h_headed": "Run browser in headed (visible) mode",
 "h_proxy": "Proxy URL, e.g. http://127.0.0.1:7890 or socks5://user:pass@host:port (passed straight to the CloakBrowser binary)",
 "h_md": "Render output as Markdown instead of cleaned HTML (needs: pip install markdownify)",
 "h_astext": "URL crawl mode (-u): return plain text; cleaned HTML by default (--md wins)",
 "h_keepopen": "Keep browser open after results are retrieved (press Enter to close)",
 "h_list": "List supported engines and exit",
 "h_clear": "Delete saved session/cookies and exit",
 "h_server": "Persistent CloakBrowser server: auto=reuse/keep a background browser across runs (default; env SERPKIT_SERVER) · off=launch & close per run · stop=kill the server · status=show pid/uptime/params",
 "h_batch": "Batch mode: run a JSON array [{query, engine, tag}] in one browser, sequentially per engine; output one HTML block per query, failures inline",
},
"zh": {
 "err_playwright": "[ERROR] 无法导入 playwright——它随 CloakBrowser 依赖安装：pip install cloakbrowser",
 "err_bs4": "[ERROR] 未安装 beautifulsoup4。请运行：pip install beautifulsoup4 lxml",
 "cloak_help": """[ERROR] CloakBrowser 必需但不可用。

安装步骤（一次性）：
  1. pip install cloakbrowser
     （会一并装好 playwright 驱动与包装器；需 Python >= 3.9）
  2. cloakbrowser login
     （邮箱免费注册，限 1 个并发会话；或直接领取
      https://cloakbrowser.dev/free ；CI/无终端环境请设置环境变量
      CLOAKBROWSER_LICENSE_KEY=cb_xxxxxxxx）
  3. serpkit 首次运行会自动下载定制 Chromium 二进制（约 300MB）。
     若你的网络下载缓慢，先给它挂代理，例如：
        HTTPS_PROXY=http://127.0.0.1:7890 cloakbrowser doctor
     （或在首次调用 serpkit 前 export HTTPS_PROXY）

文档：https://github.com/CloakHQ/cloakbrowser
""",
 "err_cloak_start": "[ERROR] CloakBrowser 启动失败：{err}",
 "info_seat_wait": "[INFO] 上一个会话的授权席位尚未释放；20 秒后重试 {n}/3 …",
 "warn_server_err": "[WARN] 常驻服务启动失败（{err}）；本次改为直接启动。",
 "warn_server_timeout": "[WARN] CloakBrowser 常驻服务 60 秒内未就绪；本次改为直接启动。",
 "warn_off_conflict": "[WARN] 常驻服务仍在运行——免费授权仅允许 1 个并发会话，直接启动可能被拒绝。请先 --server stop。",
 "warn_md_missing": "[WARN] 未安装 markdownify（pip install markdownify）；--md 已降级为纯文本。",
 "warn_state_save": "[WARN] 会话状态保存失败：{err}",
 "info_reuse": "[INFO] 复用常驻 CloakBrowser 服务（pid {pid}，已运行 {up}s）",
 "info_server_idle": "[INFO] 服务空闲超时，退出。",
 "info_searching": "[INFO] 正在 {engine} 搜索“{query}”（CloakBrowser）…",
 "info_crawling": "[INFO] 正在抓取：{url}",
 "info_keepopen": "[INFO] 保持浏览器打开，按 Enter 关闭…",
 "info_empty": "[INFO] 无有效内容（软失败，exit 3）",
 "info_empty_url": "[INFO] 页面几乎无可见内容（软失败，exit 3）",
 "info_session_cleared": "[INFO] 会话已清除。",
 "info_session_none": "[INFO] 没有已保存的会话。",
 "err_unknown_engine": "[ERROR] 未知引擎“{engine}”。用 --list-engines 查看全部。",
 "err_batch_array": "[ERROR] --batch-file 需要 JSON 数组",
 "captcha_hit": "[CAPTCHA] Google 检测到异常流量并要求验证码，无法继续。",
 "captcha_hint": "[CAPTCHA] 建议：更换网络/IP、稍后重试，或用 --no-headless 手动完成验证。",
 "server_stopped": "[INFO] 服务（pid {pid}）已停止。",
 "server_none": "[INFO] 没有正在运行的服务。",
 "server_none_spawn": "[INFO] 没有正在运行的服务（下次搜索时自动启动）。",
 "server_status": "[INFO] 服务 pid={pid} headless={headless} proxy={proxy} 已运行 {up}s cdp={cdp}",
 "list_header": "\n支持的搜索引擎（引擎 = 名称 + URL 模板，仅此而已）：\n",
 "list_shortcuts": "  快捷方式：g=google，b=bing，ddg=duckduckgo\n",
 "grp_global": "全球", "grp_china": "中国", "grp_eastasia": "东亚",
 "grp_privacy": "隐私向", "grp_russia": "俄罗斯",
 "ap_desc": "基于 CloakBrowser（源码级隐身 Chromium）的隐身搜索与抓取 CLI",
 "ap_epilog": """
示例：
  python search.py -q "Python asyncio 教程"
  python search.py -q "今日天气" -e bing
  python search.py -q "最新新闻" -e baidu --no-headless
  python search.py -u https://example.com
  python search.py -q "news" --md
  python search.py --list-engines
        """,
 "h_query": "搜索关键词",
 "h_engine": "搜索引擎（默认 google；完整列表见 --list-engines）",
 "h_url": "爬取指定 URL，返回清洗后的 HTML body",
 "h_wait": "提取内容前等待该 CSS 选择器出现（仅 -u 爬取模式）",
 "h_headed": "以有头（可见窗口）模式运行浏览器",
 "h_proxy": "代理 URL，如 http://127.0.0.1:7890 或 socks5://user:pass@host:port（直接传给 CloakBrowser 二进制）",
 "h_md": "输出 Markdown 而非清洗 HTML（需 pip install markdownify）",
 "h_astext": "-u 爬取模式返回纯文本；默认清洗 HTML（与 --md 同给时 --md 优先）",
 "h_keepopen": "输出后保持浏览器打开（按 Enter 关闭）",
 "h_list": "列出支持的引擎及 URL 模板后退出",
 "h_clear": "删除已保存的会话/Cookie 并退出",
 "h_server": "CloakBrowser 常驻服务：auto=跨命令复用后台浏览器（默认；env SERPKIT_SERVER）· off=每次自启自关 · stop=停止服务 · status=查看 pid/存活时长/参数",
 "h_batch": "批量模式：在一个浏览器里顺序跑 JSON 数组 [{query, engine, tag}]，每个查询输出一个 HTML 块，失败内联",
},
}


def _detect_lang() -> str:
    env = (os.environ.get("SERPKIT_LANG") or "").strip().lower()
    if env:
        return "zh" if env.startswith("zh") else "en"
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):  # an explicit POSIX locale var is authoritative
        v = (os.environ.get(var) or "").strip()
        if v and v not in ("C", "POSIX"):
            v = v.lower()
            return "zh" if (v.startswith("zh") or "chinese" in v) else "en"
    try:
        loc = (locale.getlocale()[0] or "").lower()
        if loc.startswith("zh") or "chinese" in loc:
            return "zh"
    except Exception:
        pass
    return "en"


LANG = _detect_lang()


def t(key: str, **kw) -> str:
    """Translate + format. Unknown language falls back to English per-string."""
    s = _STRINGS.get(LANG, _STRINGS["en"]).get(key) or _STRINGS["en"][key]
    return s.format(**kw) if kw else s

try:
    from playwright.sync_api import sync_playwright, Page, BrowserContext
except ImportError:
    print(t("err_playwright"))
    sys.exit(1)

# Windows console/redirect defaults to GBK; crawled pages often contain unmappable code points,
# raising UnicodeEncodeError and killing the whole output (field-tested 2026-09-30:
# `python search.py --deep ... > out.json` triggers it). Force UTF-8, best effort.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

try:
    from bs4 import BeautifulSoup, Comment
except ImportError:
    print(t("err_bs4"))
    sys.exit(1)

# ─────────────────────────── Paths ────────────────────────────
SCRIPT_DIR = Path(__file__).parent.resolve()
USER_DATA_DIR = SCRIPT_DIR / "user_data"
USER_DATA_DIR.mkdir(exist_ok=True)

# ─────────────────────── Search Engines ───────────────────────
# Engine config = name + search-URL template ONLY (2026-12-09 redesign). All
# extraction selectors were dropped together with the JSON-schema output: the
# SERP itself (cleaned HTML) is the result, so there is nothing to parse.
# {query} is substituted with the URL-encoded query.
ENGINES: Dict[str, Tuple[str, str]] = {
    # ── Global ──
    "google":     ("Google", "https://www.google.com/search?q={query}&hl=en"),
    "bing":       ("Bing", "https://www.bing.com/search?q={query}"),
    "duckduckgo": ("DuckDuckGo", "https://duckduckgo.com/?q={query}&kl=us-en"),
    "yahoo":      ("Yahoo Search", "https://search.yahoo.com/search?p={query}"),
    "yandex":     ("Yandex", "https://yandex.com/search/?text={query}"),
    "ecosia":     ("Ecosia", "https://www.ecosia.org/search?q={query}"),
    "startpage":  ("Startpage", "https://www.startpage.com/search?q={query}"),
    "brave":      ("Brave Search", "https://search.brave.com/search?q={query}"),
    "ask":        ("Ask.com", "https://www.ask.com/web?q={query}"),
    "dogpile":    ("Dogpile", "https://www.dogpile.com/serp?q={query}"),
    "searx":      ("SearXNG (searx.be)", "https://searx.be/search?q={query}&format=html"),
    # ── China ──
    "baidu":      ("Baidu", "https://www.baidu.com/s?wd={query}"),
    "sogou":      ("Sogou", "https://www.sogou.com/web?query={query}"),
    "360":        ("360 Search (so.com)", "https://www.so.com/s?q={query}"),
    "shenma":     ("Shenma (sou.com)", "https://m.sm.cn/s?q={query}"),
    # ── Russia / Eastern Europe ──
    "mail":       ("Mail.ru Search", "https://go.mail.ru/search?q={query}"),
    # ── Korea / Japan ──
    "naver":      ("Naver", "https://search.naver.com/search.naver?query={query}"),
    "yahoo_jp":   ("Yahoo Japan", "https://search.yahoo.co.jp/search?p={query}"),
    # ── Privacy-focused ──
    "metager":    ("MetaGer", "https://metager.org/meta/meta.ger3?eingabe={query}"),
    "swisscows":  ("Swisscows", "https://swisscows.com/en/web?query={query}"),
}

# Aliases
ENGINES["g"] = ENGINES["google"]
ENGINES["b"] = ENGINES["bing"]
ENGINES["ddg"] = ENGINES["duckduckgo"]

# locale, timezone, languages per engine region (goes to the CloakBrowser
# binary as --lang / fingerprint-timezone; NOT an extraction rule)
REGION_I18N: Dict[str, Tuple[str, str, List[str]]] = {
    "baidu": ("zh-CN", "Asia/Shanghai", ["zh-CN", "zh"]),
    "sogou": ("zh-CN", "Asia/Shanghai", ["zh-CN", "zh"]),
    "360": ("zh-CN", "Asia/Shanghai", ["zh-CN", "zh"]),
    "shenma": ("zh-CN", "Asia/Shanghai", ["zh-CN", "zh"]),
    "naver": ("ko-KR", "Asia/Seoul", ["ko-KR", "ko"]),
    "yahoo_jp": ("ja-JP", "Asia/Tokyo", ["ja-JP", "ja"]),
    "yandex": ("ru-RU", "Europe/Moscow", ["ru-RU", "ru"]),
    "mail": ("ru-RU", "Europe/Moscow", ["ru-RU", "ru"]),
}
DEFAULT_I18N: Tuple[str, str, List[str]] = ("en-US", "America/New_York", ["en-US", "en"])

def _cloak():
    """Import cloakbrowser or die with the install tutorial."""
    try:
        import cloakbrowser
        return cloakbrowser
    except ImportError:
        print(t("cloak_help"), file=sys.stderr)
        sys.exit(1)


# ───────────────────────── HTML Cleaning ──────────────────────
# Style/script/metadata tags: removed wholesale. Everything else (structure, form
# elements, media placeholders…) is KEPT — output contract since the 2026-12-09
# redesign is "pure HTML tags": the only other cuts are attributes and comments.
_DROP_TAGS = {
    "script", "noscript", "style", "link", "meta", "template", "slot",
}


def clean_html(html: str) -> str:
    """
    Strip a page down to pure tag structure (no result schema, no JSON):
    - remove style/script/meta tags (incl. all stylesheets & inline CSS subtrees)
    - remove ALL attributes (class/id/style/data-*/event handlers/trackers…),
      EXCEPT <a href> — links must survive for citation tracing
    - remove HTML comments
    - return only the <body> content, compressed
    """
    soup = BeautifulSoup(html, "lxml")

    # 1. Drop style/script noise tags with their subtrees
    for tag_name in _DROP_TAGS:
        for tag in soup.find_all(tag_name):
            tag.decompose()

    # 2. Strip attributes from every element; keep only href on <a>
    for tag in soup.find_all(True):
        if tag.name == "a" and tag.has_attr("href"):
            tag.attrs = {"href": tag["href"]}
        else:
            tag.attrs = {}

    # 3. Remove HTML comments
    for comment in soup.find_all(string=lambda t: isinstance(t, Comment)):
        comment.extract()

    # 4. Return only the body content
    body = soup.find("body")
    raw = str(body) if body else str(soup)

    # 5. Compress HTML: collapse whitespace/newlines, drop gaps between tags
    compressed = re.sub(r'>\s+<', '><', raw)        # whitespace between tags
    compressed = re.sub(r'\s{2,}', ' ', compressed)  # runs of whitespace inside tags
    return compressed.strip()


def _html_to_text(html: str) -> str:
    """Cleaned HTML → plain text: LLM consumers don't need angle brackets, saves ~half the tokens."""
    soup = BeautifulSoup(html, "lxml")
    for junk in soup(["nav", "header", "footer", "aside", "form", "noscript"]):
        junk.decompose()
    text = soup.get_text("\n")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{2,}", "\n", text)
    return text.strip()


MD_MODE = False  # set by --md in main(); renders the final cleaned HTML as Markdown
_md_warned = [False]


def html_to_markdown(html: str) -> str:
    """Cleaned HTML → Markdown. No schema assumptions — markdownify maps the tags it
    knows (h1-6/a/table/ul/…) and degrades anything unknown to bare text ("见招拆招")."""
    try:
        from markdownify import markdownify as _md
    except ImportError:
        if not _md_warned[0]:
            _md_warned[0] = True
            print(t("warn_md_missing"), file=sys.stderr)
        return _html_to_text(html)
    out = _md(html, heading_style="ATX", bullets="-")
    out = re.sub(r"!\[[^\]]*\]\(\s*\)", "", out)  # src-less <img> (attrs stripped) → drop empty image links
    out = re.sub(r"\[\s*\]\([^)]*\)", "", out)     # links left with no visible text after the above
    out = re.sub(r"\n{3,}", "\n\n", out)            # nesting-div noise → tidy paragraph breaks
    return out.strip()


def _fmt(html: str) -> str:
    """Final document renderer at every stdout funnel point."""
    return html_to_markdown(html) if MD_MODE else html


def _content_size(doc: str) -> int:
    """Rough visible-text length of an output document — the extraction-free
    stand-in for the old "N results" check behind exit code 3."""
    txt = re.sub(r"<[^>]+>|[#*\-\[\]()|`]", "", doc)
    return len(re.sub(r"\s+", "", txt))


# ─────────────────────── Persistent Server ────────────────────
# CloakBrowser startup (~2-4s + license handshake) is paid once per MACHINE,
# not once per CLI call: the first run spawns a detached server process that
# keeps the browser alive and publishes its CDP endpoint in cloak_server.json;
# later runs connect_over_cdp to it and only disconnect on exit (the browser
# stays up). --server off = old per-run launch. The server self-exits after
# SERPKIT_IDLE_TTL seconds (default 900) without a client touching it.
# Server state lives next to the session file: ASX_STATE_FILE isolates it for
# concurrent callers (same directory semantics as _storage_state_path()).
_STATE_DIR = Path(os.environ["ASX_STATE_FILE"]).parent if os.environ.get("ASX_STATE_FILE") else USER_DATA_DIR
SERVER_STATE = _STATE_DIR / "cloak_server.json"
SERVER_LOCK = _STATE_DIR / "cloak_server.lock"
SERVER_MODE = os.environ.get("SERPKIT_SERVER", "auto").lower()  # auto|off; flag wins


def _read_server_state() -> Optional[dict]:
    try:
        return json.loads(SERVER_STATE.read_text(encoding="utf-8"))
    except Exception:
        return None


def _write_server_state(st: dict) -> None:
    tmp = SERVER_STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st), encoding="utf-8")
    os.replace(tmp, SERVER_STATE)


def _kill_server(pid: Optional[int]) -> None:
    if not pid:
        return
    try:
        if os.name == "nt":
            import subprocess
            subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            os.kill(pid, 15)  # SIGTERM
    except Exception:
        pass


def _pid_alive(pid: int) -> bool:
    try:
        if os.name == "nt":
            import ctypes
            h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED
            if h:
                ctypes.windll.kernel32.CloseHandle(h)
                return True
            return False
        os.kill(int(pid), 0)
        return True
    except Exception:
        return False


def _free_port() -> int:
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _spawn_server(params: dict) -> None:
    """Start the detached server process; params carry the launch choices it must match."""
    import subprocess
    params["port"] = _free_port()
    _write_server_state(params)
    DETACHED = (0x00000008 | 0x00000200) if os.name == "nt" else 0
    devnull = open(os.devnull, "ab")
    subprocess.Popen([sys.executable, str(SCRIPT_DIR / "search.py"), "--__serve"],
                     stdout=devnull, stderr=devnull, stdin=subprocess.DEVNULL,
                     creationflags=DETACHED, close_fds=True)


def _server_browser(pw, headless: bool, proxy_url: Optional[str]):
    """Browser connected to the persistent server, or None → caller launches directly.
    proxy/headless are baked into the BINARY at launch, so a param mismatch replaces
    the server; a dead ws respawns."""
    params = {"headless": bool(headless), "proxy": proxy_url or None}
    st = _read_server_state()
    if st and st.get("cdp"):
        if (bool(st.get("headless")) == bool(headless)
                and (st.get("proxy") or None) == (proxy_url or None)):
            # Retry before declaring the server dead: ONE connect hiccup must not
            # trigger a takeover that kills a perfectly healthy server (its seat
            # then blocks the respawn for minutes — observed 2026-12-09 live run).
            browser = None
            for attempt in range(3):
                try:
                    browser = pw.chromium.connect_over_cdp(st["cdp"], timeout=5000)
                    break
                except Exception:
                    if attempt < 2:
                        time.sleep(1)
            if browser is not None:
                st["last_seen"] = time.time()
                _write_server_state(st)
                print(t("info_reuse", pid=st.get("pid"),
                        up=int(time.time() - st.get("started", time.time()))), file=sys.stderr)
                return browser
        # Graceful takeover: strip pid/cdp and publish the NEW params — the running
        # server sees the supersession in its 5s poll and closes the browser itself.
        # A clean browser.close() frees the license seat IMMEDIATELY; taskkill would
        # strand it for up to 4 min (free plan), poisoning every later launch.
        old_pid = st.get("pid")
        _write_server_state(dict(params))
        for _ in range(30):
            if not old_pid or not _pid_alive(int(old_pid)):
                break
            time.sleep(0.5)
        else:
            _kill_server(old_pid)   # stubborn server → hard kill as last resort
        SERVER_STATE.unlink(missing_ok=True)
    # spawn (O_EXCL lock keeps racing processes to ONE server; loser waits for the winner)
    got_lock = False
    try:
        fd = os.open(str(SERVER_LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        got_lock = True
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        _spawn_server(params)
    except FileExistsError:
        pass
    deadline = time.time() + 60
    while time.time() < deadline:
        st = _read_server_state()
        if st and st.get("error"):
            if got_lock:
                SERVER_LOCK.unlink(missing_ok=True)
            print(t("warn_server_err", err=st["error"][:160]), file=sys.stderr)
            return None
        if st and st.get("cdp") and bool(st.get("headless")) == bool(headless) \
                and (st.get("proxy") or None) == (proxy_url or None):
            try:
                browser = pw.chromium.connect_over_cdp(st["cdp"], timeout=5000)
                if got_lock:
                    SERVER_LOCK.unlink(missing_ok=True)
                print(t("info_reuse", pid=st.get("pid"),
                        up=int(time.time() - st.get("started", time.time()))), file=sys.stderr)
                return browser
            except Exception:
                pass
        time.sleep(0.5)
    if got_lock:
        SERVER_LOCK.unlink(missing_ok=True)
    print(t("warn_server_timeout"), file=sys.stderr)
    return None


def _serve_main() -> None:
    """Hidden --__serve mode: own the browser, publish its CDP endpoint, exit on idle
    (or when superseded by a server with different launch params)."""
    st = _read_server_state() or {"headless": True, "proxy": None}
    ttl = int(os.environ.get("SERPKIT_IDLE_TTL", "900"))
    with sync_playwright() as pw:
        cb = _cloak()
        port = st.get("port") or _free_port()
        try:
            # --remote-debugging-port coexists with Playwright's own transport
            # (probed 2026-12-09 on the patched binary): it opens a SECOND CDP
            # socket clients connect_over_cdp to, without stealing pipe ownership.
            opts = cb.build_launch_options(headless=bool(st.get("headless")),
                                           proxy=st.get("proxy") or None,
                                           args=[f"--remote-debugging-port={port}"])
            browser = pw.chromium.launch(**opts)
            cb.guard_browser(browser, opts)
        except BaseException as e:
            _write_server_state({**st, "error": f"{type(e).__name__}: {e}"})
            SERVER_LOCK.unlink(missing_ok=True)
            sys.exit(1)
        _write_server_state({**st, "pid": os.getpid(), "cdp": f"http://127.0.0.1:{port}",
                             "started": time.time(), "last_seen": time.time()})
        SERVER_LOCK.unlink(missing_ok=True)
        try:
            while True:
                time.sleep(5)
                cur = _read_server_state() or {}
                if cur.get("pid") != os.getpid():
                    break  # superseded
                if time.time() - float(cur.get("last_seen", cur.get("started", 0))) > ttl:
                    print(t("info_server_idle"), file=sys.stderr)
                    break
        finally:
            try:
                browser.close()
            finally:
                cur = _read_server_state()
                if cur and cur.get("pid") == os.getpid():
                    SERVER_STATE.unlink(missing_ok=True)


# ───────────────────────── Browser Layer ──────────────────────
def create_context(
    playwright_instance,
    headless: bool,
    proxy_url: Optional[str] = None,
    engine_key: Optional[str] = None,
    state_path: Optional[Path] = None,
) -> Tuple[object, BrowserContext, bool]:
    """Returns (browser, context, remote). remote=True means the browser belongs to
    the persistent server: callers must close the CONTEXT but NEVER the BROWSER.
    state_path: explicit session file for isolation (the env var is process-wide)."""
    cb = _cloak()
    locale, tz, langs = REGION_I18N.get((engine_key or "").lower(), DEFAULT_I18N)

    browser = None
    remote = False
    if SERVER_MODE != "off":
        browser = _server_browser(playwright_instance, headless, proxy_url)
        remote = browser is not None
    if browser is None:
        if SERVER_MODE == "off" and (_read_server_state() or {}).get("cdp"):
            print(t("warn_off_conflict"), file=sys.stderr)
        # build_launch_options: the official hook for callers that own the Playwright
        # instance, so no nested sync_playwright driver. Proxy/locale/timezone go to
        # the BINARY (--proxy-server, --lang, fingerprint timezone): a source-level
        # patched Chromium needs no JS stealth, and spoofing on top would contradict
        # its own coherent fingerprint.
        opts, browser = {}, None
        for attempt in range(3):
            try:
                opts = cb.build_launch_options(headless=headless, proxy=proxy_url or None,
                                               locale=locale, timezone=tz)
                browser = playwright_instance.chromium.launch(**opts)
                break
            except Exception as e:
                lic = None
                try:
                    lic = cb.license_error_from(e, opts)
                except Exception:
                    pass
                msg = str(lic or e)
                # A just-closed/killed session keeps its license seat for minutes —
                # wait it out instead of failing the run outright.
                if "session limit" in msg.lower() and attempt < 2:
                    print(t("info_seat_wait", n=attempt + 1), file=sys.stderr)
                    time.sleep(20)
                    continue
                print(t("err_cloak_start", err=msg), file=sys.stderr)
                print(t("cloak_help"), file=sys.stderr)
                sys.exit(1)
        cb.guard_browser(browser, opts)  # session-cap denial → clear error, not bare "Target closed"

    # On a server-owned browser locale/timezone ride the CONTEXT (binary flags were
    # fixed at server spawn); on a direct launch they're on the binary anyway —
    # passing them again is harmless and keeps both paths' behavior aligned.
    context = browser.new_context(locale=locale, timezone_id=tz,
                                  storage_state=_load_storage_state(state_path))
    return browser, context, remote


def _close_context(context: BrowserContext, browser, remote: bool) -> None:
    """Uniform teardown: persist session, drop the per-run context; the shared
    server browser is only disconnected (via pw stop), never closed."""
    try:
        _save_storage_state(context)
    finally:
        try:
            context.close()
        finally:
            if not remote:
                browser.close()


def _storage_state_path() -> Path:
    # ASX_STATE_FILE lets concurrent callers isolate session state (multi-process per engine); original behavior when unset
    override = os.environ.get("ASX_STATE_FILE")
    if override:
        return Path(override)
    return USER_DATA_DIR / "storage_state.json"


def _load_storage_state(path: Optional[Path] = None) -> Optional[dict]:
    p = path or _storage_state_path()
    if p.exists():
        try:
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None
    return None


def _save_storage_state(context: BrowserContext, path: Optional[Path] = None) -> None:
    p = path or _storage_state_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        context.storage_state(path=str(p))
    except Exception as e:
        print(t("warn_state_save", err=e), file=sys.stderr)


def human_delay(min_ms: int = 300, max_ms: int = 1200) -> None:
    """Random pause mimicking reading/interaction pacing."""
    time.sleep(random.randint(min_ms, max_ms) / 1000)


# ───────────────────────── Navigation ─────────────────────────
def _settle(page: Page, engine_key: str) -> None:
    """Post-goto convergence without engine selectors (extraction rules were
    removed with the JSON output): DOM-ready already happened via goto, give the
    page a human beat + a capped network-idle wait, then run the Google CAPTCHA
    sniff (URL-based: /sorry/ pages redirect, no DOM rule needed)."""
    human_delay(1200, 2600)
    try:
        page.wait_for_load_state("networkidle", timeout=8000)
    except Exception:
        pass
    human_delay(400, 900)
    if engine_key in ("google", "g"):
        u = page.url or ""
        title = ""
        try:
            title = (page.title() or "").lower()
        except Exception:
            pass
        if "/sorry/" in u or "sorry/index" in u or "unusual traffic" in title:
            print(t("captcha_hit"), file=sys.stderr)
            print(t("captcha_hint"), file=sys.stderr)
            sys.exit(2)


def do_search(
    query: str,
    engine_key: str = "google",
    headless: bool = True,
    auto_close: bool = True,
    proxy_url: Optional[str] = None,
) -> str:
    """Search = open the engine's SERP and print its cleaned HTML (the whole page is
    the result now — no per-engine schema). Returns the stdout document."""
    eng = ENGINES.get(engine_key.lower())
    if not eng:
        print(t("err_unknown_engine", engine=engine_key))
        sys.exit(1)
    url = eng[1].format(query=urllib.parse.quote_plus(query))

    with sync_playwright() as pw:
        browser, context, remote = create_context(pw, headless, proxy_url=proxy_url, engine_key=engine_key)
        page = context.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            _settle(page, engine_key.lower())
            out = _fmt(clean_html(page.content()))

            if not auto_close:
                print(t("info_keepopen"), file=sys.stderr)
                input()
        finally:
            _close_context(context, browser, remote)
    return out


# ─────────────────────── URL Crawl ────────────────────────────
def do_crawl(
    url: str,
    headless: bool = True,
    wait_for: Optional[str] = None,
    auto_close: bool = True,
    proxy_url: Optional[str] = None,
    as_text: bool = False,
) -> str:
    with sync_playwright() as pw:
        browser, context, remote = create_context(pw, headless, proxy_url=proxy_url)
        page = context.new_page()

        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            human_delay(1000, 2500)

            if wait_for:
                try:
                    page.wait_for_selector(wait_for, timeout=10000)
                except Exception:
                    pass

            # Scroll to trigger lazy-load (bottom-reached when height settles)
            _scroll_until_settled(page)
            human_delay(400, 800)

            html = page.content()

            if not auto_close:
                print(t("info_keepopen"), file=sys.stderr)
                input()

        finally:
            _close_context(context, browser, remote)

    cleaned = clean_html(html)
    if as_text and not MD_MODE:
        return _html_to_text(cleaned)
    return _fmt(cleaned)  # --md wins over --as-text


def _scroll_until_settled(page: Page) -> None:
    """Scroll down step by step until lazy-loading settles: considered loaded when
    height is unchanged two rounds in a row; capped at 12 rounds."""
    last_h = 0
    for _ in range(12):
        try:
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            human_delay(300, 600)
            h = page.evaluate("document.body.scrollHeight")
        except Exception:
            break
        if h == last_h:
            break
        last_h = h
    try:
        page.evaluate("window.scrollTo(0, 0)")
    except Exception:
        pass


# ─────────────────────── Batch Mode ───────────────────────────
def _serp_html(ctx: BrowserContext, search_url: str, query: str, engine_key: str) -> str:
    """One query → cleaned SERP HTML, on an existing context (batch path)."""
    page = ctx.new_page()
    try:
        page.goto(search_url.format(query=urllib.parse.quote_plus(query)),
                  wait_until="domcontentloaded", timeout=30000)
        _settle(page, engine_key)
        return clean_html(page.content())
    finally:
        page.close()


def do_batch_search(
    items: List[Dict],
    headless: bool = True,
    proxy_url: Optional[str] = None,
) -> List[Dict]:
    """Batch queries in ONE browser, engines grouped and run sequentially.

    Single-backend = single-session licensing: no parallel lanes — that model left
    with the playwright backend. A single failure never aborts the batch; output
    keeps input order. items: [{"query", "engine" (default google), "tag" echoed}].
    """
    n = len(items)
    slots: List[Optional[Dict]] = [None] * n

    def mk(idx: int, html: str = "", err: Optional[str] = None) -> None:
        it = items[idx]
        slots[idx] = {"index": idx, "query": it.get("query"),
                      "engine": (it.get("engine") or "google").lower(),
                      "html": _fmt(html), "error": err, "tag": it.get("tag")}

    by_engine: Dict[str, List[int]] = {}
    for idx, item in enumerate(items):
        eng = (item.get("engine") or "google").lower()
        if not item.get("query") or eng not in ENGINES:
            mk(idx, err="bad item")
            continue
        by_engine.setdefault(eng, []).append(idx)

    for eng, idxs in by_engine.items():
        search_url = ENGINES[eng][1]
        try:
            with sync_playwright() as pw:
                browser, ctx, remote = create_context(pw, headless, proxy_url=proxy_url, engine_key=eng)
                try:
                    for k, idx in enumerate(idxs):
                        try:
                            mk(idx, html=_serp_html(ctx, search_url, items[idx]["query"], eng))
                        except (Exception, SystemExit) as e:  # captcha's sys.exit surfaces as SystemExit
                            mk(idx, err=f"{type(e).__name__}: {e}")
                        if k < len(idxs) - 1:
                            human_delay(1500, 3000)
                finally:
                    _close_context(ctx, browser, remote)
        except BaseException as e:  # whole engine died (launch failure etc.)
            for idx in idxs:
                if slots[idx] is None:
                    mk(idx, err=f"engine run died: {type(e).__name__}: {e}")

    return [s for s in slots if s is not None]


# ───────────────────────── CLI ────────────────────────────────
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=t("ap_desc"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=t("ap_epilog"),
    )

    p.add_argument("-q", "--query", help=t("h_query"))
    p.add_argument(
        "-e", "--engine", default="google", metavar="ENGINE",
        help=t("h_engine"),
    )
    p.add_argument("-u", "--url", help=t("h_url"))
    p.add_argument(
        "--wait-for", metavar="CSS_SELECTOR",
        help=t("h_wait"),
    )
    p.add_argument(
        "--no-headless", dest="headless", action="store_false", default=True,
        help=t("h_headed"),
    )
    p.add_argument(
        "--proxy", metavar="URL", default=None,
        help=t("h_proxy"),
    )
    p.add_argument(
        "--md", action="store_true", default=False,
        help=t("h_md"),
    )
    p.add_argument(
        "--as-text", action="store_true", default=False,
        help=t("h_astext"),
    )
    p.add_argument(
        "--no-auto-close", dest="auto_close", action="store_false", default=True,
        help=t("h_keepopen"),
    )
    p.add_argument("--list-engines", action="store_true", help=t("h_list"))
    p.add_argument("--clear-session", action="store_true", help=t("h_clear"))
    p.add_argument(
        "--server", choices=["auto", "off", "stop", "status"], default=None, metavar="MODE",
        help=t("h_server"),
    )
    p.add_argument("--__serve", action="store_true", help=argparse.SUPPRESS)  # internal server mode
    p.add_argument(
        "--batch-file", metavar="JSON", default=None,
        help=t("h_batch"),
    )
    return p


def list_engines() -> None:
    print(t("list_header"))
    groups = {
        t("grp_global"): ["google", "bing", "duckduckgo", "yahoo", "yandex", "ecosia", "startpage", "brave", "ask", "dogpile", "searx"],
        t("grp_china"): ["baidu", "sogou", "360", "shenma"],
        t("grp_eastasia"): ["naver", "yahoo_jp"],
        t("grp_privacy"): ["metager", "swisscows"],
        t("grp_russia"): ["mail"],
    }
    for region, keys in groups.items():
        print(f"  [{region}]")
        for k in keys:
            if k in ENGINES:
                name, tmpl = ENGINES[k]
                print(f"    {k:<12} {name:<22} {tmpl}")
        print()
    print(t("list_shortcuts"))


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    global MD_MODE, SERVER_MODE
    MD_MODE = args.md
    if args.server:
        SERVER_MODE = args.server

    if getattr(args, "__serve", False):  # argparse dest of --__serve is literally "__serve"
        _serve_main()
        return

    if args.server == "stop":
        st = _read_server_state()
        if st and st.get("pid"):
            _kill_server(st["pid"])
            SERVER_STATE.unlink(missing_ok=True)
            print(t("server_stopped", pid=st["pid"]))
        else:
            print(t("server_none"))
        return

    if args.server == "status":
        st = _read_server_state()
        if st and st.get("pid"):
            alive = False
            try:
                alive = st.get("ws") is not None and \
                    (time.time() - float(st.get("last_seen", 0)) < 10_000_000)
            except Exception:
                pass
            print(t("server_status", pid=st.get("pid"), headless=st.get("headless"),
                  proxy=st.get("proxy"), up=int(time.time() - st.get("started", time.time())),
                  cdp=st.get("cdp")))
        else:
            print(t("server_none_spawn"))
        return

    if args.list_engines:
        list_engines()
        return

    if args.clear_session:
        sp = _storage_state_path()
        if sp.exists():
            sp.unlink()
            print(t("info_session_cleared"))
        else:
            print(t("info_session_none"))
        return

    if args.batch_file:
        items = json.loads(Path(args.batch_file).read_text(encoding="utf-8"))
        if not isinstance(items, list):
            print(t("err_batch_array"), file=sys.stderr)
            sys.exit(1)
        out = do_batch_search(items, headless=args.headless, proxy_url=args.proxy)
        total = len(out)
        for o in out:
            tag = f" tag={o['tag']}" if o.get("tag") else ""
            print(f"<!-- [{o['index']+1}/{total}] engine={o['engine']} query={o['query']}{tag} -->")
            body = o.get("html") or (f"<!-- ERROR: {o['error']} -->" if o.get("error") else "")
            print(body)
            print()
        sys.exit(0 if any(o.get("html") for o in out) else 3)

    if args.url:
        print(t("info_crawling", url=args.url), file=sys.stderr)
        doc = do_crawl(args.url, headless=args.headless, wait_for=args.wait_for,
                       auto_close=args.auto_close, proxy_url=args.proxy, as_text=args.as_text)
        print(doc)
        if _content_size(doc) < 40:
            print(t("info_empty_url"), file=sys.stderr)
            sys.exit(3)
        return

    if not args.query:
        parser.print_help()
        sys.exit(1)

    engine_key = args.engine.lower()
    if engine_key not in ENGINES:
        print(t("err_unknown_engine", engine=args.engine))
        sys.exit(1)
    eng_name = ENGINES[engine_key][0]

    print(t("info_searching", query=args.query, engine=eng_name), file=sys.stderr)
    doc = do_search(
        query=args.query,
        engine_key=engine_key,
        headless=args.headless,
        auto_close=args.auto_close,
        proxy_url=args.proxy,
    )
    print(doc)

    # Exit-code contract: 0=content, 1=usage/license, 2=CAPTCHA, 3=page (near) empty
    # (rate-limit soft-fail or genuinely empty). Detection is the extraction-free
    # visible-text heuristic in _content_size(); schedulers rotate engines on 3.
    if _content_size(doc) < 40:
        print(t("info_empty"), file=sys.stderr)
        sys.exit(3)


if __name__ == "__main__":
    main()
