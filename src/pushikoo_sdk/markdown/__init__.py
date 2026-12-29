"""pushikoo-md-1 helpers. No ASGI, host or network dependencies.

parser(inspect=True) is for destination inspection only, never HTML rendering.
"""

import re
import string
from dataclasses import dataclass

from .dialect import parser, references, walk
from .formatting import serialize

__all__ = [
    "Image",
    "Text",
    "escape",
    "parser",
    "references",
    "serialize",
    "split_images",
    "to_text",
    "walk",
]

_PUNCTUATION = re.compile("[" + re.escape(string.punctuation) + "]")


def escape(value: str) -> str:
    """Turn plain text into Markdown that shows it literally.

    A line break becomes a hard line break and blank lines separate paragraphs.
    Spaces and tabs at the start and end of a line are dropped, consecutive
    blank lines collapse into one.
    """
    paragraphs, lines = [], []
    for line in re.split(r"\r\n|\r|\n", value):
        line = line.strip(" \t")
        if line:
            lines.append(_PUNCTUATION.sub(r"\\\g<0>", line))
        elif lines:
            paragraphs.append("\\\n".join(lines))
            lines = []
    if lines:
        paragraphs.append("\\\n".join(lines))
    return "\n\n".join(paragraphs)


@dataclass(frozen=True)
class Text:
    text: str


@dataclass(frozen=True)
class Image:
    src: str
    alt: str


def _checkbox(token) -> str | None:
    if "task-list-item-checkbox" not in token.content:
        return None
    return "[x]" if "checked=" in token.content else "[ ]"


def _alt(image) -> str:
    return "".join(
        t.content
        for t in walk(image.children or [])
        if t.type in ("text", "code_inline")
    )


def split_images(source: str) -> list[Text | Image]:
    """Plain text and images in document order, retaining repeated images.

    A soft line break is a space, a hard line break a newline, and blocks are
    separated by a blank line (table rows and tight list items by a newline).
    """
    parts = []
    buffer = []
    pending_newlines = 0

    def flush():
        if buffer:
            parts.append(Text("".join(buffer)))
            buffer.clear()

    def boundary(count: int):
        nonlocal pending_newlines
        pending_newlines = max(pending_newlines, count)

    def begin_content():
        nonlocal pending_newlines
        if pending_newlines and (parts or buffer):
            buffer.append("\n" * pending_newlines)
        pending_newlines = 0

    def append_text(value: str):
        if value:
            begin_content()
            buffer.append(value)

    for block in parser().parse(source):
        if block.type == "inline":
            for item in block.children or ():
                match item.type:
                    case "image":
                        begin_content()
                        flush()
                        parts.append(Image(item.attrs["src"], _alt(item)))
                    case "text" | "code_inline":
                        append_text(item.content)
                    case "softbreak":
                        append_text(" ")
                    case "hardbreak":
                        append_text("\n")
                    case "html_inline":
                        append_text(_checkbox(item) or item.content)
        elif block.type in ("fence", "code_block", "html_block"):
            append_text(block.content.rstrip("\n"))
            boundary(2)
        elif block.type == "paragraph_close":
            boundary(1 if block.hidden else 2)
        elif block.type == "heading_close":
            boundary(2)
        elif block.type == "hr":
            append_text("---")
            boundary(2)
        elif block.type == "tr_close":
            boundary(1)
        elif block.type in ("th_close", "td_close"):
            append_text("\t")
    flush()
    return parts


def to_text(source: str) -> str:
    """Plain text of the body; images become their descriptions."""
    text = "".join(
        p.text if isinstance(p, Text) else p.alt for p in split_images(source)
    )
    return text.strip("\n")
