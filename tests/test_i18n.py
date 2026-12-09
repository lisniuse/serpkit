"""i18n: language detection priority, dictionary completeness, and live output."""
import subprocess
import sys
import pathlib

import pytest

import search

SEARCH = pathlib.Path(search.__file__)


def test_lang_dicts_parity():
    en, zh = set(search._STRINGS["en"]), set(search._STRINGS["zh"])
    assert en == zh, f"missing zh keys: {en - zh} / extra: {zh - en}"


def test_no_empty_or_unformatted_mismatch():
    for key in search._STRINGS["en"]:
        for lang in ("en", "zh"):
            assert search._STRINGS[lang][key].strip(), f"{lang}/{key} empty"
        # same format placeholders in both languages
        import string
        f_en = {f for _, f, _, _ in string.Formatter().parse(search._STRINGS["en"][key]) if f}
        f_zh = {f for _, f, _, _ in string.Formatter().parse(search._STRINGS["zh"][key]) if f}
        assert f_en == f_zh, key


def test_t_falls_back_to_english_per_key(monkeypatch):
    monkeypatch.setattr(search, "LANG", "fr")   # unknown language entirely
    assert search.t("err_bs4") == search._STRINGS["en"]["err_bs4"]


def test_t_formats_kwargs(monkeypatch):
    monkeypatch.setattr(search, "LANG", "en")
    assert "42" in search.t("info_reuse", pid=42, up=7)
    monkeypatch.setattr(search, "LANG", "zh")
    assert "42" in search.t("info_reuse", pid=42, up=7)


def test_detect_lang_env_priority(monkeypatch):
    monkeypatch.setenv("SERPKIT_LANG", "zh-CN")
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    assert search._detect_lang() == "zh"
    monkeypatch.setenv("SERPKIT_LANG", "fr")     # any non-zh value → en
    assert search._detect_lang() == "en"


def test_detect_lang_from_system_locale(monkeypatch):
    monkeypatch.delenv("SERPKIT_LANG", raising=False)
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("LANG", "zh_CN.UTF-8")
    assert search._detect_lang() == "zh"
    monkeypatch.setenv("LANG", "en_GB.UTF-8")
    assert search._detect_lang() == "en"


def _cli(args, lang):
    import os
    env = dict(os.environ, SERPKIT_LANG=lang, ASX_STATE_FILE=str(pathlib.Path(os.environ.get("TMP", "/tmp")) / "i18n.json"))
    return subprocess.run([sys.executable, str(SEARCH), *args],
                          capture_output=True, text=True, encoding="utf-8", env=env)


@pytest.mark.parametrize("args,lang,needle", [
    (["--list-engines"], "en", "Supported search engines"),
    (["--list-engines"], "zh", "支持的搜索引擎"),
    (["-q", "x", "-e", "nope"], "en", "Unknown engine"),
    (["-q", "x", "-e", "nope"], "zh", "未知引擎"),
    (["--server", "status"], "en", "no server running"),
    (["--server", "status"], "zh", "没有正在运行的服务"),
    (["--clear-session"], "zh", "会话"),
])
def test_cli_language_switch(args, lang, needle):
    r = _cli(args, lang)
    assert needle in (r.stdout + r.stderr), (args, lang, (r.stdout + r.stderr)[:200])


def test_help_translated():
    out_en = _cli(["--help"], "en").stdout
    out_zh = _cli(["--help"], "zh").stdout
    assert "Search query" in out_en
    assert "搜索关键词" in out_zh


def test_conftest_unit_surface_still_english(isolate, monkeypatch):
    # regression: default test language must stay en so other suites' assertions hold
    monkeypatch.setattr(search, "LANG", "en")
    assert "Unknown engine" in search.t("err_unknown_engine", engine="x")
