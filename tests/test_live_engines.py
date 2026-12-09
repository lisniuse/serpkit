"""LIVE engine availability — actually launches CloakBrowser and hits each
engine's SERP. Marked `live`, excluded by default (pytest.ini addopts).

Run explicitly:
    pytest tests/test_live_engines.py -m live -v
    pytest tests/test_live_engines.py -m live --engine-timeout=60

Requirements on the machine: cloakbrowser installed + licensed (free key is
enough), network reachable (use PROXY env for international engines, e.g.
PROXY=http://127.0.0.1:7890 pytest ... -m live). Queries deliberately mix
languages so every engine gets something it can serve.

The suite shares ONE browser through serpkit's own persistent-server machinery
(--server auto is the default), engines run strictly SEQUENTIALLY (free
license = 1 concurrent session + anti-bot pacing), and reports the same
signal the CLI does: visible-text size → the exit-3 soft-fail boundary.
"""
import os
import time

import pytest

import search

pytestmark = pytest.mark.live

PROXY = os.environ.get("PROXY") or None
CN = {"baidu", "sogou", "360", "shenma"}          # direct from CN network
MIN_CONTENT = int(os.environ.get("LIVE_MIN_CONTENT", "200"))
# CRITICAL for the free license (1 session seat): ALL engines must use the SAME
# launch params, or the persistent server gets kill+respawned per switch — a
# killed seat takes up to 4 min to free and every later launch then fails with
# "session limit reached". So: one proxy value for the whole run.
RUN_PROXY = PROXY

QUERIES = {
    "google": "openai news", "bing": "python tutorial", "brave": "typescript release",
    "duckduckgo": "rust programming", "yahoo": "weather tokyo", "yandex": "новости наука",
    "ecosia": "climate report", "startpage": "AI regulation", "ask": "best pizza recipe",
    "dogpile": "stock market today", "searx": "open source", "mail": "новости",
    "naver": "인공지능 뉴스", "yahoo_jp": "AI ニュース", "metager": "KI Nachrichten",
    "swisscows": "wetter berlin", "shenma": "今日新闻",
    "baidu": "今日新闻", "sogou": "今日新闻", "360": "今日新闻",
}


def _engines():
    # aliases share entries; iterate canonical engines only
    real = {}
    for k, v in search.ENGINES.items():
        real.setdefault(id(v), k)
    return sorted(real.values())


@pytest.fixture(autouse=True)
def _direct_launch(isolate):
    """Force SERPKIT_SERVER=off semantics: each engine = direct launch + graceful
    close. A clean close frees the license seat immediately; the persistent-server
    respawn dance under a fast sequential suite risks seat races (observed on the
    free plan's single seat) and is already covered by the mock server tests.

    MUST be function-scoped and depend on `isolate`: conftest's autouse isolate
    fixture resets SERVER_MODE to "auto" per test, which a module-scoped fixture
    cannot win against."""
    search.SERVER_MODE = "off"
    yield


@pytest.fixture(scope="module")
def _pace():
    """Gentle pacing between engines to stay under rate limits."""
    yield
    time.sleep(2)


@pytest.mark.parametrize("engine", _engines())
# Budget: goto 30s + settle ~10s + up to 2× seat-retry sleeps of 20s (only if a
# previous session's seat lingers) → worst case ≈ 100s.
@pytest.mark.timeout(int(os.environ.get("LIVE_ENGINE_TIMEOUT", "150")))
def test_engine_live_search(engine, _pace):
    if engine not in CN and not PROXY:
        pytest.skip("set PROXY=http://host:port to live-test international engines")
    proxy = RUN_PROXY   # uniform for every engine → the server is never respawned
    try:
        doc = search.do_search(QUERIES[engine], engine_key=engine, proxy_url=proxy)
    except SystemExit as e:
        if e.code == 2:
            pytest.skip(f"{engine}: CAPTCHA wall (exit 2) — rotate IP/engine")
        raise
    size = search._content_size(doc)
    links = doc.count("<a href=")
    print(f"\n[live] {engine:<12} content={size:<7} links={links:<4} "
          f"{'OK' if size >= MIN_CONTENT else 'EMPTY/soft-fail'}")
    assert "<body>" in doc, f"{engine}: no HTML body returned at all"
    assert size >= MIN_CONTENT, (
        f"{engine}: page (near-)empty — rate-limited/blocked ({size} chars < {MIN_CONTENT}); "
        "see README availability matrix")
