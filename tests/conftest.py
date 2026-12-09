"""Shared fixtures & browser fakes.

Every test runs WITHOUT network, WITHOUT CloakBrowser and WITHOUT a license:
the browser boundary (sync_playwright / create_context / connect_over_cdp) is
faked, so the suite is CI-safe. search.py itself hard-fails only on missing
cloakbrowser at launch time — never at import — so importing it here is fine.
"""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import search  # noqa: E402


class FakePage:
    def __init__(self, html="<body><p>hi</p></body>", url="https://engine.test/search?q=x",
                 title_txt="results", goto_exc=None):
        self._html = html
        self.url = url
        self.title_txt = title_txt
        self.goto_calls = []
        self.closed = False
        self.goto_exc = goto_exc

    def goto(self, url, **kw):
        self.goto_calls.append(url)
        if self.goto_exc:
            raise self.goto_exc

    def content(self):
        return self._html

    def title(self):
        return self.title_txt

    def wait_for_load_state(self, *a, **k):
        pass

    def wait_for_selector(self, *a, **k):
        pass

    def evaluate(self, script):
        return 1000

    def close(self):
        self.closed = True


class FakeContext:
    def __init__(self, page=None, browser=None):
        self._page = page or FakePage()
        self.pages = []
        self.closed = False
        self.new_context_kwargs = None
        self.browser = browser

    def new_page(self):
        self.pages.append(self._page)
        return self._page

    def storage_state(self, path=None):
        import json
        if path:
            pathlib.Path(path).write_text(json.dumps({"cookies": [], "origins": []}),
                                          encoding="utf-8")

    def close(self):
        self.closed = True


class FakeBrowser:
    def __init__(self, context=None):
        self.context = context or FakeContext()
        self.closed = False

    def new_context(self, **kw):
        self.context.new_context_kwargs = kw
        return self.context

    def close(self):
        self.closed = True


class FakeCDP:
    """Stand-in for pw.chromium with connect/launch bookkeeping."""
    def __init__(self, connect_exc=None, launch_exc=None):
        self.connect_args = []
        self.launch_kwargs = []
        self.browser = FakeBrowser()
        self.connect_exc = connect_exc
        self.launch_exc = launch_exc

    def connect_over_cdp(self, url, **kw):
        self.connect_args.append((url, kw))
        if self.connect_exc:
            raise self.connect_exc
        return self.browser

    def launch(self, **kw):
        self.launch_kwargs.append(kw)
        if self.launch_exc:
            raise self.launch_exc
        return self.browser


class FakePW:
    def __init__(self, cdp=None):
        self.chromium = cdp or FakeCDP()


class FakePWCtx:
    """Mimics `with sync_playwright() as pw:`; hands out one FakePW."""
    def __init__(self, pw=None):
        self.pw = pw or FakePW()
        self.entered = 0

    def __call__(self):
        return self

    def __enter__(self):
        self.entered += 1
        return self.pw

    def __exit__(self, *exc):
        return False


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    """Keep tests out of real user_data/, make delays free, reset globals."""
    monkeypatch.setattr(search, "USER_DATA_DIR", tmp_path)
    monkeypatch.setattr(search, "SERVER_STATE", tmp_path / "cloak_server.json")
    monkeypatch.setattr(search, "SERVER_LOCK", tmp_path / "cloak_server.lock")
    monkeypatch.setattr(search, "MD_MODE", False)
    monkeypatch.setattr(search, "SERVER_MODE", "auto")
    monkeypatch.setattr(search, "LANG", "en")  # string assertions elsewhere assume English
    monkeypatch.setattr(search, "human_delay", lambda *a, **k: None)
    monkeypatch.delenv("ASX_STATE_FILE", raising=False)
    monkeypatch.delenv("SERPKIT_SERVER", raising=False)
    yield
