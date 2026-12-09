"""Output-contract tests: cleaning rules are THE contract — pure HTML tags,
all attributes stripped except <a href>, style/script/meta cut, body only."""
import search


SERPISH = """<html><head><style>b{color:red}</style><title>T</title></head>
<body class="gl"><div id="main"><nav><a href="/nav">nav</a></nav>
<h3 class="x" data-nosnippet="true" jsaction="fire">Real Title</h3>
<a href="https://target.example/page?x=1&amp;y=2" target="_blank" rel="noopener">
<span style="color:#fff">Anch&ouml;r text</span></a>
<script src="a.js">var tracking=1;</script>
<noscript><style>.n{display:none}</style>no js</noscript>
<link rel="stylesheet" href="s.css">
<meta name="viewport" content="width=device-width">
<img src="p.png" width="10">
<form><input type="text" name="q" value="v"><button data-x="1">Go</button></form>
<table class="t"><tr><td colspan="2">cell</td></tr></table>
<!-- a comment --><template><div data-t="1">tplmarker</div></template>
</div></body></html>"""


def test_body_only_head_dropped():
    out = search.clean_html(SERPISH)
    assert out.startswith("<body>")
    assert "<title>" not in out and "<head>" not in out


def test_style_script_meta_link_template_cut_with_subtrees():
    out = search.clean_html(SERPISH)
    for frag in ("color:red", "tracking", "display:none", "stylesheet",
                 "viewport", "tplmarker", "<noscript>", "<link", "<style", "<script", "<template"):
        assert frag not in out, frag


def test_all_attributes_stripped_except_a_href():
    out = search.clean_html(SERPISH)
    for frag in ("class=", "id=", "data-", "jsaction", "target=", "rel=",
                 "style=", "src=", "width=", "name=", "value=", "type=",
                 "colspan="):
        assert frag not in out, frag
    assert 'href="https://target.example/page?x=1&amp;y=2"' in out


def test_structure_tags_are_kept_not_pruned():
    # redesign contract: NO tag pruning besides the style/script list
    out = search.clean_html(SERPISH)
    # attributes are gone, so match tag-name prefixes ("<input" → <input/>…)
    for tag in ("<nav>", "<h3>", "<img", "<form>", "<input", "<button",
                "<table>", "<a "):
        assert tag in out, tag
    assert "<template" not in out  # the one structural tag in the cut list


def test_comments_removed_and_whitespace_compressed():
    out = search.clean_html(SERPISH)
    assert "a comment" not in out
    assert "> <" not in out          # inter-tag gaps collapsed
    assert "\n" not in out           # single compressed line


def test_entities_and_text_survive():
    out = search.clean_html(SERPISH)
    assert "Real Title" in out and "Anch" in out


def test_html_to_text_flattens():
    txt = search._html_to_text(search.clean_html(SERPISH))
    assert "Real Title" in txt and "<" not in txt
    # nav/header/footer/form are pruned ONLY in text mode (HTML contract keeps them)
    assert "nav" not in txt and "Go" not in txt


def test_content_size_threshold():
    assert search._content_size("<body><p>tiny</p></body>") < 40
    assert search._content_size("<body>" + "word " * 20 + "</body>") >= 40
    assert search._content_size("") == 0


class TestMarkdown:
    def test_structure_mapped(self):
        md = search.html_to_markdown(
            "<h2>Title</h2><p>go <a href=\"https://x.y\">there</a></p>"
            "<ul><li>a</li><li>b</li></ul><table><tr><td>c1</td><td>c2</td></tr></table>")
        assert "## Title" in md
        assert "[there](https://x.y)" in md
        assert "- a" in md and "| c1 |" in md

    def test_unknown_tags_degrade_to_text(self):
        md = search.html_to_markdown("<marquee>weird</marquee><canvas></canvas>")
        assert "weird" in md and "<marquee>" not in md

    def test_empty_image_shells_dropped(self):
        # clean_html leaves <img> without src → markdownify would emit ![]()
        md = search.html_to_markdown(search.clean_html(SERPISH))
        assert "![](" not in md
        assert "[Anch" in md or "Anch" in md

    def test_md_mode_funnel(self, monkeypatch):
        monkeypatch.setattr(search, "MD_MODE", True)
        assert "#" in search._fmt("<h1>H</h1>")
        monkeypatch.setattr(search, "MD_MODE", False)
        assert search._fmt("<h1>H</h1>") == "<h1>H</h1>"

    def test_missing_markdownify_falls_back_to_text(self, monkeypatch):
        import sys
        monkeypatch.setitem(sys.modules, "markdownify", None)  # forces ImportError
        search._md_warned[0] = False
        out = search.html_to_markdown("<h1>H</h1><p>body</p>")
        assert out == "H\nbody" and "<" not in out
