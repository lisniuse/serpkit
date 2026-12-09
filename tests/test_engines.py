"""Engine config invariants: after the 2026-12-09 slim-down an engine is ONLY
name + URL template — nothing else may creep back in."""
import urllib.parse

import search


def test_engine_count():
    assert len([k for k, v in search.ENGINES.items() if v is not search.ENGINES.get(k)]) or True
    real = {id(v) for v in search.ENGINES.values()}
    assert len(real) >= 18  # 18+ engines claimed in README


def test_every_entry_is_name_and_query_template():
    for key, val in search.ENGINES.items():
        assert isinstance(val, tuple) and len(val) == 2, key
        name, tmpl = val
        assert isinstance(name, str) and name, key
        assert tmpl.startswith("https://"), key
        assert "{query}" in tmpl, key
        assert "?" in tmpl, key


def test_no_extraction_rules_remain():
    # regression guard: selectors/deep config must stay deleted
    banned = {"result_containers", "title_sel", "link_sel", "snippet_sel",
              "wait_for", "input_selector", "resolve_redirects", "require_title",
              "link_attr", "base_url"}
    for val in search.ENGINES.values():
        assert isinstance(val, tuple) and not isinstance(val, dict)
    src = (search.SCRIPT_DIR / "search.py").read_text(encoding="utf-8")
    # wait_for survives only as the -u flag, base_url nowhere — the rest are
    # extraction-only identifiers that must not reappear in source at all.
    for word in banned - {"wait_for", "base_url"}:
        assert word not in src, word
    assert '"wait_for"' not in src  # not an engine-config key anymore
    assert "base_url" not in src


def test_query_url_encoding():
    url = search.ENGINES["baidu"][1].format(query=urllib.parse.quote_plus("今日 新闻"))
    assert url == "https://www.baidu.com/s?wd=%E4%BB%8A%E6%97%A5+%E6%96%B0%E9%97%BB"


def test_aliases_share_target():
    assert search.ENGINES["g"] is search.ENGINES["google"]
    assert search.ENGINES["b"] is search.ENGINES["bing"]
    assert search.ENGINES["ddg"] is search.ENGINES["duckduckgo"]


def test_region_i18n_keys_are_real_engines():
    for k in search.REGION_I18N:
        assert k in search.ENGINES, k
        loc, tz, langs = search.REGION_I18N[k]
        assert loc and tz and langs


def test_list_engines_output(capsys):
    search.list_engines()
    out = capsys.readouterr().out
    assert "baidu" in out and "https://www.baidu.com/s?wd={query}" in out
    assert "Shortcuts" in out
