"""Browser-boundary logic (mocked Playwright): context creation, teardown,
captcha sniff, search/crawl/batch flows."""
import urllib.parse

import pytest

import search
from conftest import FakePage, FakeContext, FakeBrowser, FakePW, FakePWCtx, FakeCDP


class FakeCB:
    def __init__(self, launch_exc=None, lic_msg=None):
        self.launch_exc = launch_exc
        self.lic_msg = lic_msg
        self.opts_calls = []
        self.guarded = []

    def build_launch_options(self, **kw):
        self.opts_calls.append(kw)
        return dict(kw)

    def guard_browser(self, b, o):
        self.guarded.append(b)

    def license_error_from(self, e, o):
        return self.lic_msg


# ─────────── create_context / _close_context ───────────
def test_create_context_prefers_server(monkeypatch):
    b = FakeBrowser()
    monkeypatch.setattr(search, "_cloak", lambda: FakeCB())
    monkeypatch.setattr(search, "_server_browser", lambda pw, h, p: b)
    browser, ctx, remote = search.create_context(FakePW(), True, "http://p:1", engine_key="baidu")
    assert browser is b and remote is True and ctx is b.context
    # engine region i18n rides the context on a server-owned browser
    kw = b.context.new_context_kwargs
    assert kw["locale"] == "zh-CN" and kw["timezone_id"] == "Asia/Shanghai"
    assert "storage_state" in kw


def test_create_context_direct_launch_defaults(monkeypatch):
    cb = FakeCB()
    monkeypatch.setattr(search, "_cloak", lambda: cb)
    monkeypatch.setattr(search, "_server_browser", lambda pw, h, p: None)
    pw = FakePW()
    browser, ctx, remote = search.create_context(pw, False, proxy_url="socks5://a:b@h:1")
    assert remote is False and browser is pw.chromium.browser
    opts = pw.chromium.launch_kwargs[0]
    assert opts["headless"] is False and opts["proxy"] == "socks5://a:b@h:1"
    assert cb.guarded == [browser]


def test_create_context_default_i18n_for_global_engine(monkeypatch):
    monkeypatch.setattr(search, "_cloak", lambda: FakeCB())
    monkeypatch.setattr(search, "_server_browser", lambda pw, h, p: FakePW().chromium.browser)
    _, ctx, _ = search.create_context(FakePW(), True, None, engine_key="brave")
    assert ctx.new_context_kwargs["locale"] == search.DEFAULT_I18N[0]


def test_create_context_license_denial_exits_1(monkeypatch, capsys):
    cb = FakeCB(lic_msg="plan over seats")
    monkeypatch.setattr(search, "_cloak", lambda: cb)
    monkeypatch.setattr(search, "_server_browser", lambda pw, h, p: None)
    pw = FakePW(FakeCDP(launch_exc=RuntimeError("denied")))
    with pytest.raises(SystemExit) as ei:
        search.create_context(pw, True, None)
    assert ei.value.code == 1
    err = capsys.readouterr().err
    assert "plan over seats" in err and "cloakbrowser login" in err  # CLOAK_HELP


def test_close_context_remote_never_closes_browser():
    b, c = FakeBrowser(), FakeContext()
    search._close_context(c, b, True)
    assert c.closed and not b.closed


def test_close_context_local_closes_both():
    b, c = FakeBrowser(), FakeContext()
    search._close_context(c, b, False)
    assert c.closed and b.closed


# ─────────── _settle / captcha ───────────
def test_settle_google_sorry_exits_2():
    p = FakePage(url="https://www.google.com/sorry/index?continue=x")
    with pytest.raises(SystemExit) as ei:
        search._settle(p, "google")
    assert ei.value.code == 2


def test_settle_google_unusual_traffic_title_exits_2():
    p = FakePage(title_txt="unusual traffic detected")
    with pytest.raises(SystemExit) as ei:
        search._settle(p, "g")
    assert ei.value.code == 2


def test_settle_other_engines_never_google_check():
    p = FakePage(url="https://www.google.com/sorry/index", title_txt="UNUSUAL TRAFFIC")
    search._settle(p, "bing")   # same page under bing must not exit


def test_settle_survives_networkidle_timeout():
    class Boom(FakePage):
        def wait_for_load_state(self, *a, **k):
            raise RuntimeError("timeout")
    search._settle(Boom(), "baidu")   # swallowed by design


# ─────────── do_search / do_crawl ───────────
def test_do_search_full_flow(monkeypatch):
    page = FakePage(html='<body><a class="c" href="/a">x</a>ok</body>')
    ctx = FakeContext(page=page)
    br = FakeBrowser(context=ctx)
    monkeypatch.setattr(search, "sync_playwright", lambda: FakePWCtx(FakePW()))
    monkeypatch.setattr(search, "create_context",
                        lambda pw, h, proxy_url=None, engine_key=None: (br, ctx, True))
    out = search.do_search("hello world", "google", proxy_url="http://p:1")
    q = urllib.parse.quote_plus("hello world")
    assert page.goto_calls[0] == f"https://www.google.com/search?q={q}&hl=en"
    assert out == '<body><a href="/a">x</a>ok</body>'    # class stripped
    assert ctx.closed and not br.closed                  # server-owned teardown


def test_do_search_unknown_engine_exits_1():
    with pytest.raises(SystemExit) as ei:
        search.do_search("x", "nonexistent-engine")
    assert ei.value.code == 1


def test_do_search_captcha_propagates_exit_2(monkeypatch):
    page = FakePage(url="https://www.google.com/sorry/", html="<body>x</body>")
    ctx = FakeContext(page=page)
    monkeypatch.setattr(search, "sync_playwright", lambda: FakePWCtx(FakePW()))
    monkeypatch.setattr(search, "create_context",
                        lambda pw, h, proxy_url=None, engine_key=None:
                        (FakeBrowser(context=ctx), ctx, True))
    with pytest.raises(SystemExit) as ei:
        search.do_search("x", "google")
    assert ei.value.code == 2
    assert ctx.closed          # finally-block cleanup still ran


def test_do_crawl_wait_for_and_scroll(monkeypatch):
    page = FakePage(html="<body><p>content</p></body>")
    ctx = FakeContext(page=page)
    monkeypatch.setattr(search, "sync_playwright", lambda: FakePWCtx(FakePW()))
    monkeypatch.setattr(search, "create_context",
                        lambda pw, h, proxy_url=None, engine_key=None: (FakeBrowser(ctx), ctx, True))
    out = search.do_crawl("https://example.com", wait_for=".x")
    assert "<p>content</p>" in out
    assert ctx.closed


def test_do_crawl_as_text_and_md_priority(monkeypatch):
    page = FakePage(html="<body><h1>H</h1><p>plain body</p></body>")
    ctx = FakeContext(page=page)
    monkeypatch.setattr(search, "sync_playwright", lambda: FakePWCtx(FakePW()))
    monkeypatch.setattr(search, "create_context",
                        lambda pw, h, proxy_url=None, engine_key=None: (FakeBrowser(ctx), ctx, True))
    assert search.do_crawl("https://e.com", as_text=True) == "H\nplain body"
    search.MD_MODE = True
    try:
        assert "# H" in search.do_crawl("https://e.com", as_text=True)  # --md wins
    finally:
        search.MD_MODE = False


# ─────────── batch ───────────
def test_batch_order_and_isolation(monkeypatch):
    calls = []
    def fake_serp(ctx, url_tmpl, query, eng):
        calls.append((eng, query))
        if query == "boom":
            raise RuntimeError("nav failed")
        if query == "cap":
            raise SystemExit(2)
        return f"<body>{query}</body>"
    monkeypatch.setattr(search, "_serp_html", fake_serp)
    ctx, br = FakeContext(), FakeBrowser()
    monkeypatch.setattr(search, "sync_playwright", lambda: FakePWCtx(FakePW()))
    monkeypatch.setattr(search, "create_context",
                        lambda pw, h, proxy_url=None, engine_key=None: (br, ctx, True))
    items = [{"query": "b2", "engine": "bing"}, {"query": "boom", "engine": "bing"},
             {"query": "cap", "engine": "google"}, {"query": "", "engine": "baidu"},
             {"query": "x", "engine": "nope"}]
    out = search.do_batch_search(items)
    assert [o["index"] for o in out] == [0, 1, 2, 3, 4]           # input order kept
    assert out[0]["html"] == "<body>b2</body>"
    assert "nav failed" in out[1]["error"]
    assert "SystemExit" in out[2]["error"]                        # captcha contained per-item
    assert out[3]["error"] == "bad item" and out[4]["error"] == "bad item"
    assert len(calls) == 3                                        # bad items skipped


def test_batch_dies_whole_engine(monkeypatch):
    def boom(*a, **k):
        raise BaseException("browser exploded")
    monkeypatch.setattr(search, "sync_playwright", boom)
    out = search.do_batch_search([{"query": "x", "engine": "bing"}])
    assert "engine run died" in out[0]["error"]


# ─────────── storage state ───────────
def test_storage_roundtrip(tmp_path):
    p = tmp_path / "state.json"
    ctx = FakeContext()
    search._save_storage_state(ctx, p)
    assert p.exists()
    assert search._load_storage_state(p) == {"cookies": [], "origins": []}


def test_storage_path_respects_env(monkeypatch, tmp_path):
    monkeypatch.setenv("ASX_STATE_FILE", str(tmp_path / "custom.json"))
    assert search._storage_state_path() == tmp_path / "custom.json"


def test_storage_load_corrupt_returns_none(tmp_path):
    p = tmp_path / "bad.json"
    p.write_text("{broken", encoding="utf-8")
    assert search._load_storage_state(p) is None


def test_storage_save_failure_only_warns(tmp_path, capsys):
    class Exploding(FakeContext):
        def storage_state(self, path=None):
            raise RuntimeError("context detached")
    search._save_storage_state(Exploding(), tmp_path / "s.json")
    assert "[WARN]" in capsys.readouterr().err
