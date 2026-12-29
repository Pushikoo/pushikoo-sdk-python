import runpy
from pathlib import Path

import pytest

from pushikoo_sdk import markdown as md


def test_protocol():
    runner = runpy.run_path(str(Path(__file__).parent / "markdown-tests" / "run.py"))
    assert runner["main"]() == 0


@pytest.mark.parametrize(
    "raw",
    [
        "# Hello",
        "[x](https://x.com)",
        "![a](file:///foo)",
        "<b>&amp;</b>",
        r"\**",
        "- [x] box",
        "~strike~",
        "1. item",
        "+ item",
        "> quote",
        "---",
        "a_b_c *d*",
        "`code`",
        "back\\",
    ],
)
def test_escape_is_literal(raw):
    assert md.to_text(md.escape(raw)) == raw
    assert md.to_text(md.serialize(md.parser().parse(md.escape(raw)))) == raw


def test_escape_line_breaks():
    escaped = md.escape("  first  \r\nsecond\t\n\n\n\n   third\n")
    assert escaped == "first\\\nsecond\n\nthird"
    assert md.parser().render(escaped) == "<p>first<br />\nsecond</p>\n<p>third</p>\n"
    assert md.to_text(escaped) == "first\nsecond\n\nthird"
    assert md.escape("") == md.escape(" \n\t\n") == ""
    # Only spaces and tabs are indentation; an ideographic space is text.
    assert md.to_text(md.escape("\u3000\u3000段落")) == "\u3000\u3000段落"


def test_serialize_keeps_meaning():
    source = 'a\\\nb\nc\n\n~x~ \\~y\\~\n\n- \\[ ] not a task\n\n![i](https://i "t")'
    tokens = md.parser().parse(source)
    result = md.serialize(tokens)
    assert md.parser().render(result) == md.parser().render(source)
    assert md.serialize(md.parser().parse(result)) == result


def test_split_images():
    assert md.split_images("**hi**![a](https://i)![a](https://i)there") == [
        md.Text("hi"),
        md.Image("https://i", "a"),
        md.Image("https://i", "a"),
        md.Text("there"),
    ]
    assert md.split_images("a\n\n![x](https://i)\n\nb") == [
        md.Text("a\n\n"),
        md.Image("https://i", "x"),
        md.Text("\n\nb"),
    ]


def test_plain_text_layout():
    assert md.to_text("soft\nbreak") == "soft break"
    assert md.to_text("hard\\\nbreak") == "hard\nbreak"
    assert md.to_text("hard  \nbreak") == "hard\nbreak"
    assert md.to_text("first\n\nsecond") == "first\n\nsecond"
    assert md.to_text("first\n\n---\n\nsecond") == "first\n\n---\n\nsecond"
    assert md.to_text("# Title\n\n```\ncode\n```\n\nend") == "Title\n\ncode\n\nend"
    assert md.to_text("- a\n- [x] b") == "a\n[x] b"
    assert md.to_text("<div>\nraw\n</div>") == "<div>\nraw\n</div>"
