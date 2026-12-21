import runpy
from pathlib import Path

import pytest

from pushikoo_sdk import Message
from pushikoo_sdk import markdown as md


def test_protocol():
    runner = runpy.run_path(str(Path(__file__).parent / "markdown-tests" / "run.py"))
    assert runner["main"]() == 0


def test_map():
    seen = []

    def replace(text):
        seen.append(text)
        return text.replace("cat", "**dog**")

    src = (
        r"\*cat\* &amp; [cat](https://cat.test) ![cat](https://cat.test/a) CODE"
        + "\n\n    cat\n"
    )
    doc = md.map_text(src.replace("CODE", chr(96) + "cat" + chr(96)), replace)
    html = md.to_html(doc)
    assert seen[0] == "*cat* & "
    assert '<a href="https://cat.test">**dog**</a>' in html
    assert '<img src="https://cat.test/a" alt="cat"' in html
    assert html.count("<code>cat") == 2
    assert not any(s in html for s in ("<em>", "<strong>"))
    assert seen.count("cat") == 1


@pytest.mark.parametrize(
    "raw",
    [
        "# Hello",
        "[x](https://x.com)",
        "![a](file:///foo)",
        "    indented",
        "<b>&amp;</b>",
        r"\**",
        "- [x] box",
        "~strike~",
    ],
)
def test_escape(raw):
    assert md.to_text(md.escape(raw)) == raw
    assert md.to_text(md.map_text("x", lambda _: raw)) == raw


def test_html_files():
    assert (
        md.to_html("<div>**literal**</div>")
        == "<p>&lt;div&gt;**literal**&lt;/div&gt;</p>\n"
    )
    assert 'src="cid:img"' in md.to_html(
        "![file](pushikoo://files/key)", resolve=lambda _: "cid:img"
    )
    with pytest.raises(ValueError):
        md.to_html("[x](pushikoo://files/key)", resolve=lambda _: "javascript:alert(1)")
    assert md.split_images("**hi**![a](https://i)![a](https://i)there") == [
        md.Text("hi"),
        md.Image("https://i", "a"),
        md.Image("https://i", "a"),
        md.Text("there"),
    ]


def test_template():
    m = Message(
        source_id="1",
        ts="2026-12-21T20:00:00+08:00",
        title="*Hey*",
        body="Hi",
        author={"name": "Sam"},
        urls=["https://example.com"],
    )
    assert (
        md.to_text(md.format_message(m))
        == "*Hey*\nSam · 12-21 20:00 +0800\nHi\n原文：https://example.com"
    )
    assert md.format_message(m, header=lambda m: "", footer=lambda m: "") == "Hi"
