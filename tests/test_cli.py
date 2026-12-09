"""CLI-surface tests via subprocess — argument parsing, contract flags, exit
codes on config errors. None of these reach the browser (they exit earlier)."""
import json
import pathlib
import subprocess
import sys

SEARCH = pathlib.Path(__file__).resolve().parents[1] / "search.py"


def run(*args, env=None):
    import os
    e = dict(os.environ)
    e.setdefault("SERPKIT_LANG", "en")  # deterministic strings regardless of the dev's locale
    e.update(env or {})
    return subprocess.run([sys.executable, str(SEARCH), *args],
                          capture_output=True, text=True, encoding="utf-8", env=e)


def test_help_lists_current_flags():
    r = run("--help")
    assert r.returncode == 0
    for f in ("--md", "--as-text", "--server", "--batch-file", "--proxy"):
        assert f in r.stdout, f


def test_removed_flags_rejected():
    for dead in ("--json", "--deep", "--deep-html", "--deep-workers",
                 "--workers", "-n", "--browser"):
        args = [dead, "2"] if dead == "--deep-workers" else ([dead, "x"] if dead == "--browser"
                else ([dead, "1"] if dead == "-n" else [dead]))
        r = run("-q", "x", *args)
        assert r.returncode == 2 and "unrecognized" in (r.stderr + r.stdout), dead


def test_no_args_prints_help_and_exits_1():
    r = run()
    assert r.returncode == 1
    assert "usage" in r.stdout.lower()


def test_unknown_engine_exits_1():
    r = run("-q", "x", "-e", "definitely-not-an-engine")
    assert r.returncode == 1
    assert "Unknown engine" in (r.stdout + r.stderr)


def test_list_engines(tmp_path):
    r = run("--list-engines", env={"ASX_STATE_FILE": str(tmp_path / "s.json")})
    assert r.returncode == 0
    assert "google" in r.stdout and "{query}" in r.stdout


def test_clear_session_no_file(tmp_path):
    state = tmp_path / "s.json"
    r = run("--clear-session", env={"ASX_STATE_FILE": str(state)})
    assert r.returncode == 0 and "No saved session" in r.stdout


def test_clear_session_removes(tmp_path):
    state = tmp_path / "s.json"
    state.write_text("{}", encoding="utf-8")
    r = run("--clear-session", env={"ASX_STATE_FILE": str(state)})
    assert r.returncode == 0 and "Session cleared" in r.stdout
    assert not state.exists()


def test_batch_file_must_be_array(tmp_path):
    bad = tmp_path / "b.json"
    bad.write_text('{"query": "x"}', encoding="utf-8")
    r = run("--batch-file", str(bad))
    assert r.returncode == 1 and "JSON array" in (r.stdout + r.stderr)


def test_batch_all_bad_items_exits_3(tmp_path):
    f = tmp_path / "b.json"
    f.write_text(json.dumps([{"engine": "nope"}, {"query": ""}]), encoding="utf-8")
    r = run("--batch-file", str(f))
    assert r.returncode == 3
    assert "ERROR: bad item" in r.stdout


def test_server_status_no_server(tmp_path):
    r = run("--server", "status", env={"ASX_STATE_FILE": str(tmp_path / "s.json")})
    assert r.returncode == 0 and "no server running" in r.stdout
    r = run("--server", "stop", env={"ASX_STATE_FILE": str(tmp_path / "s.json")})
    assert r.returncode == 0 and "no server running" in r.stdout


def test_server_bad_choice():
    r = run("--server", "bogus", "-q", "x")
    assert r.returncode == 2
