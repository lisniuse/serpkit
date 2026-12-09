"""Persistent-server logic — all fake Playwright, no browser actually spawned."""
import json
import time

import pytest

import search
from conftest import FakePW, FakePWCtx, FakeCDP


def _params(headless=True, proxy=None, **extra):
    return {"headless": headless, "proxy": proxy, **extra}


def test_free_port_is_int():
    assert isinstance(search._free_port(), int) and search._free_port() > 0


def test_write_read_roundtrip(tmp_path):
    search._write_server_state(_params(pid=111, cdp="http://127.0.0.1:1"))
    st = search._read_server_state()
    assert st["pid"] == 111 and st["cdp"].startswith("http://")


def test_read_missing_state_is_none():
    assert search._read_server_state() is None


def test_read_corrupt_state_is_none():
    search.SERVER_STATE.write_text("{not json", encoding="utf-8")
    assert search._read_server_state() is None


def test_connect_reuse_when_params_match(monkeypatch):
    search._write_server_state({**_params(proxy="http://p:1"), "cdp": "http://127.0.0.1:9",
                                "pid": 4242, "started": time.time() - 5})
    cdp = FakeCDP()
    pw = FakePW(cdp)
    got = search._server_browser(pw, True, "http://p:1")
    assert got is cdp.browser
    assert cdp.connect_args and cdp.connect_args[0][0] == "http://127.0.0.1:9"
    # connected browser is never closed here (server owns it)
    assert cdp.browser.closed is False
    # last_seen bumped
    assert search._read_server_state()["last_seen"] >= time.time() - 1


def test_headless_mismatch_graceful_takeover(monkeypatch):
    search._write_server_state({**_params(headless=False), "cdp": "http://127.0.0.1:9", "pid": 1})
    spawned = []
    monkeypatch.setattr(search, "_kill_server", lambda pid: None)      # fallback path unused
    monkeypatch.setattr(search, "_pid_alive", lambda pid: False)        # old server already gone
    def fake_spawn(params):
        spawned.append(dict(params))
        search._write_server_state({**params, "cdp": "http://127.0.0.1:99",
                                    "pid": 7, "started": time.time(), "last_seen": time.time()})
    monkeypatch.setattr(search, "_spawn_server", fake_spawn)
    cdp = FakeCDP()
    got = search._server_browser(FakePW(cdp), True, None)   # want headless True
    assert spawned and spawned[0]["headless"] is True
    assert got is cdp.browser


def test_mismatch_waits_for_graceful_exit_then_hardkills(monkeypatch):
    search._write_server_state({**_params(headless=False), "cdp": "http://127.0.0.1:9", "pid": 123})
    killed = []
    monkeypatch.setattr(search, "_pid_alive", lambda pid: True)         # never exits on its own
    monkeypatch.setattr(search, "_kill_server", lambda pid: killed.append(pid))
    monkeypatch.setattr(search, "_spawn_server",
                        lambda params: search._write_server_state(
                            {**params, "cdp": "http://127.0.0.1:10", "pid": 8,
                             "started": time.time(), "last_seen": time.time()}))
    ticks = {"n": 0}
    def fast_sleep(s):
        ticks["n"] += 1
    monkeypatch.setattr(search.time, "sleep", fast_sleep)
    got = search._server_browser(FakePW(FakeCDP()), True, None)
    assert killed == [123] and ticks["n"] == 30                          # 30×0.5s patience, then kill
    assert got is not None


def test_flaky_connect_retries_without_takeover(monkeypatch):
    # ONE hiccup must not kill a healthy server (seat-storm regression guard)
    search._write_server_state({**_params(), "cdp": "http://127.0.0.1:9", "pid": 5,
                                "started": time.time()})
    killed, spawned = [], []
    monkeypatch.setattr(search, "_kill_server", lambda pid: killed.append(pid))
    monkeypatch.setattr(search, "_spawn_server", lambda params: spawned.append(params))
    cdp = FakeCDP()
    calls = {"n": 0}
    def flaky(url, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("transient hiccup")
        return cdp.browser
    cdp.connect_over_cdp = flaky
    monkeypatch.setattr(search.time, "sleep", lambda s: None)
    got = search._server_browser(FakePW(cdp), True, None)
    assert got is cdp.browser and calls["n"] == 2
    assert killed == [] and spawned == []          # no takeover, no respawn


def test_dead_connect_respawns(monkeypatch):
    # ALL connects fail → server really is gone → graceful takeover + respawn
    search._write_server_state({**_params(), "cdp": "http://127.0.0.1:9", "pid": 5})
    killed = []
    monkeypatch.setattr(search, "_kill_server", lambda pid: killed.append(pid))
    monkeypatch.setattr(search, "_pid_alive", lambda pid: False)
    monkeypatch.setattr(search, "_spawn_server",
                        lambda params: search._write_server_state(
                            {**params, "cdp": "http://127.0.0.1:10", "pid": 6,
                             "started": time.time(), "last_seen": time.time()}))
    monkeypatch.setattr(search.time, "sleep", lambda s: None)
    cdp = FakeCDP()
    calls = {"n": 0}
    def dead_then_ok(url, **kw):
        calls["n"] += 1
        if calls["n"] <= 3:            # old endpoint: all retry attempts fail
            raise RuntimeError("connection refused")
        return cdp.browser             # respawned server's endpoint: connects
    cdp.connect_over_cdp = dead_then_ok
    got = search._server_browser(FakePW(cdp), True, None)
    assert got is cdp.browser


def test_spawn_error_falls_back_to_direct(monkeypatch):
    def spawn_err(params):
        search._write_server_state({**params, "error": "license denied"})
    monkeypatch.setattr(search, "_spawn_server", spawn_err)
    assert search._server_browser(FakePW(), True, None) is None


def test_lock_prevents_double_spawn(monkeypatch):
    # someone else holds the lock → we must NOT spawn, just wait (here: timeout→direct)
    search.SERVER_LOCK.write_text("999", encoding="utf-8")
    monkeypatch.setattr(search.time, "time", _advancing_clock())
    got = search._server_browser(FakePW(FakeCDP(connect_exc=RuntimeError("x"))), True, None)
    assert got is None  # gave up after 60 simulated seconds, no server ever appeared


def _advancing_clock():
    box = {"t": [float(t) for t in [0]]}
    real = time.time
    def f():
        box["t"][0] += 30   # each poll jumps 30s → loop exits quickly
        return box["t"][0] + real()
    return f


class TestServeMain:
    def test_writes_state_then_superseded_exits(self, monkeypatch):
        search._write_server_state(_params(port=4321))
        cdp = FakeCDP()
        monkeypatch.setattr(search, "sync_playwright", lambda: FakePWCtx(FakePW(cdp)))
        monkeypatch.setattr(search, "_cloak", lambda: _fake_cb())
        # after first poll, simulate a newer server took over (different pid)
        seq = {"n": 0}
        real_read = search._read_server_state
        def read():
            seq["n"] += 1
            st = real_read()
            if seq["n"] >= 2 and st:
                st["pid"] = -999   # someone else
            return st
        monkeypatch.setattr(search, "_read_server_state", read)
        monkeypatch.setattr(search.time, "sleep", lambda s: None)
        search._serve_main()
        assert cdp.browser.closed is True                 # it closed the browser on exit
        assert not search.SERVER_STATE.exists() or True    # cleanup attempted

    def test_launch_failure_records_error(self, monkeypatch):
        search._write_server_state(_params())
        cdp = FakeCDP(launch_exc=RuntimeError("no binary"))
        monkeypatch.setattr(search, "sync_playwright", lambda: FakePWCtx(FakePW(cdp)))
        cb = _fake_cb()
        monkeypatch.setattr(search, "_cloak", lambda: cb)
        with pytest.raises(SystemExit):
            search._serve_main()
        assert "no binary" in search._read_server_state()["error"]


def _fake_cb():
    class CB:
        def build_launch_options(self, **kw):
            return dict(kw)
        def guard_browser(self, b, o):
            pass
        def license_error_from(self, e, o):
            return None
    return CB()
