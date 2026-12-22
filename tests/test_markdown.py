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
        "trailing  \nspace",
        "tab\t\nnext",
    ],
)
def test_escape(raw):
    assert md.to_text(md.escape(raw)) == raw
    assert md.to_text(md.map_text("x", lambda _: raw)) == raw


def test_escape_preserving_lines():
    raw = "first  \n\n\n second\t\nlast"
    escaped = md.escape_preserving_lines(raw)
    assert md.to_text(escaped) == raw
    assert md.to_text(md.format_once(escaped)) == raw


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


def test_plain_text_layout():
    assert md.to_text("first\n\nsecond") == "first\n\nsecond"
    assert md.to_text("first  \nsecond") == "first\nsecond"
    assert md.to_text("first\n\n---\n\nsecond") == "first\n\n---\n\nsecond"
    assert md.split_images("a\n\n![x](https://i)\n\nb") == [
        md.Text("a\n\n"),
        md.Image("https://i", "x"),
        md.Text("\n\nb"),
    ]


def test_template():
    m = Message(
        source_id="1",
        ts="2026-12-21T12:00:00Z",
        title="*Hey*",
        body="Hi",
        author={"name": "Sam"},
        details=["Shanghai", ""],
        urls=["https://example.com"],
    )
    assert md.to_text(md.format_message(m, timezone="Asia/Shanghai")) == (
        "*Hey*\n\nHi\n\nSam · 20:00 · Shanghai\nhttps://example.com"
    )
    assert md.format_message(m, header=lambda m: "", footer=lambda m: "") == "Hi"


def test_template_v1_golden_tail():
    message = Message(
        source_id="Rwx4newQF",
        ts="2026-12-18T10:00:01Z",
        body="正文  \n![图片](https://example.com/image.png)",
        author={"name": "明日方舟朝陇山"},
        details=["上海"],
        urls=["https://weibo.com/6441489862/Rwx4newQF"],
    )
    assert md.split_images(md.format_message(message, timezone="Asia/Shanghai"))[
        -1
    ] == md.Text(
        "\n明日方舟朝陇山 · 18:00 · 上海\nhttps://weibo.com/6441489862/Rwx4newQF"
    )


def test_template_after_trailing_image():
    m = Message(
        source_id="1",
        ts="2026-12-21T12:00:00Z",
        body="text\n\n![alt](https://example.com/image.png)",
        author={"name": "Sam"},
    )
    assert md.split_images(md.format_message(m, timezone="Asia/Shanghai")) == [
        md.Text("text\n\n"),
        md.Image("https://example.com/image.png", "alt"),
        md.Text("\nSam · 20:00"),
    ]


@pytest.mark.parametrize("formatted", [False, True], ids=("raw", "format-once"))
def test_template_trailing_image_ignores_source_formatting_newline(formatted):
    body = "text\n\n![alt](https://example.com/image.png)"
    if formatted:
        body = md.format_once(body)
    message = Message(
        source_id="1",
        ts="2026-12-21T12:00:00Z",
        body=body,
        author={"name": "Sam"},
    )
    assert md.split_images(md.format_message(message, timezone="Asia/Shanghai")) == [
        md.Text("text\n\n"),
        md.Image("https://example.com/image.png", "alt"),
        md.Text("\nSam · 20:00"),
    ]


@pytest.mark.parametrize("newlines", range(4))
def test_template_adds_footer_break_after_literal_trailing_newlines(newlines):
    message = Message(
        source_id="1",
        ts="2026-12-21T12:00:00Z",
        body=md.escape("body" + "\n" * newlines),
        author={"name": "Sam"},
    )
    expected_breaks = max(newlines, 1) + 1
    assert md.to_text(md.format_message(message, timezone="Asia/Shanghai")) == (
        "body" + "\n" * expected_breaks + "Sam · 20:00"
    )


def test_template_custom_callbacks_empty_body_and_image_only():
    empty = Message(source_id="1", ts="2026-12-21T12:00:00Z", body="")
    assert (
        md.to_text(
            md.format_message(empty, header=lambda _: "", footer=lambda _: "done")
        )
        == "\ndone"
    )

    titled = empty.model_copy(update={"title": "Title"})
    assert (
        md.to_text(md.format_message(titled, footer=lambda _: "done"))
        == "Title\n\n\ndone"
    )

    image = empty.model_copy(update={"body": "![alt](https://example.com/image.png)\n"})
    rendered = md.format_message(image, header=lambda _: "", footer=lambda _: "done")
    assert md.split_images(rendered) == [
        md.Image("https://example.com/image.png", "alt"),
        md.Text("\ndone"),
    ]

    plain = empty.model_copy(update={"body": md.format_once("body")})
    assert (
        md.to_text(
            md.format_message(plain, header=lambda _: "head", footer=lambda _: "done")
        )
        == "head\n\nbody\n\ndone"
    )
