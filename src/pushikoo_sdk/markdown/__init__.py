"""pushikoo-md-1. No ASGI, host or network dependencies.

parser(inspect=True) is for destination inspection only, never HTML rendering.
"""

import re
import string
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

from ..models import Message
from .dialect import parser, references, walk
from .formatting import format_once, label, rewrite, serialize

__all__ = [
    "Image",
    "Text",
    "escape",
    "format_once",
    "format_message",
    "map_text",
    "parser",
    "references",
    "rewrite",
    "serialize",
    "split_images",
    "to_html",
    "to_text",
    "walk",
    "default_header",
    "default_footer",
]


def escape(value: str) -> str:
    """Quote untrusted text, including punctuation at block boundaries."""
    quoted = re.sub("[" + re.escape(string.punctuation) + "]", r"\\\g<0>", value)
    return re.sub(r"(?m)^[ \t]", lambda m: f"&#{ord(m[0])};", quoted)


def map_text(source: str, transform: Callable[[str], str]) -> str:
    """Visit decoded text (including link labels); never descend into images or code."""
    env = {}
    tokens = rewrite(parser().parse(source, env), None, False)
    for block in tokens:
        if block.type != "inline":
            continue
        for item in block.children or ():
            if item.type == "link_open" and item.info == "auto":
                item.info = ""  # the transformed label may differ from the URL
            if item.type == "text" and item.content:
                replacement = transform(item.content)
                if replacement != item.content:
                    item.content = replacement
                    item.meta["literal"] = True
    return serialize(tokens, env)


def to_html(source: str, *, resolve: Callable[[str], str] | None = None) -> str:
    """Render text safely. Optionally substitute trusted file targets (e.g. cid:)."""
    md = parser()
    tokens = rewrite(md.parse(source), None, False)
    for t in walk(tokens):
        if t.type not in ("image", "link_open"):
            continue
        attr = "src" if t.type == "image" else "href"
        url = t.attrs[attr]
        if resolve and url.startswith("pushikoo://files/"):
            url = resolve(url)
        if urlsplit(url).scheme not in (
            "http",
            "https",
            "pushikoo",
            "cid",
            "mailto",
        ) or not md.validateLink(url):
            raise ValueError("Unsafe rendering destination")
        t.attrs[attr] = url
    return md.renderer.render(tokens, md.options, {})


@dataclass(frozen=True)
class Text:
    text: str


@dataclass(frozen=True)
class Image:
    src: str
    alt: str


def split_images(source: str) -> list[Text | Image]:
    """Plain text and images in document order, retaining repeated images."""
    parts = []
    buffer = []

    def flush():
        if buffer:
            parts.append(Text("".join(buffer)))
            buffer.clear()

    def newline():
        if buffer and not buffer[-1].endswith("\n"):
            buffer.append("\n")

    for block in rewrite(parser().parse(source), None, False):
        if block.type == "inline":
            for item in block.children or ():
                match item.type:
                    case "image":
                        flush()
                        parts.append(Image(item.attrs["src"], label(item)))
                    case "text" | "code_inline":
                        buffer.append(item.content)
                    case "softbreak" | "hardbreak":
                        buffer.append("\n")
                    case "html_inline":
                        buffer.append("[x]" if "checked=" in item.content else "[ ]")
        elif block.type in ("fence", "code_block"):
            buffer.append(block.content)
        elif block.type in ("paragraph_close", "heading_close", "tr_close", "hr"):
            newline()
        elif block.type in ("th_close", "td_close"):
            buffer.append("\t")
    flush()
    if parts and isinstance(parts[-1], Text):
        tail = parts.pop().text.rstrip("\n")
        if tail:
            parts.append(Text(tail))
    return parts


def to_text(source: str) -> str:
    return "".join(
        p.text if isinstance(p, Text) else p.alt for p in split_images(source)
    )


def default_header(message: Message) -> str:
    title = "# " + escape(message.title) + "\n\n" if message.title else ""
    author = message.author.name if message.author else None
    return (
        title
        + (escape(author) + " · " if author else "")
        + message.ts.strftime("%m-%d %H:%M %z")
    )


def default_footer(message: Message) -> str:
    return "\n".join("原文：" + escape(url) for url in message.urls)


def format_message(
    message: Message,
    *,
    header: Callable[[Message], str] = default_header,
    footer: Callable[[Message], str] = default_footer,
) -> str:
    """Return Markdown without changing the input. Callbacks return Markdown too."""
    return "\n\n".join(
        part for part in (header(message), message.body, footer(message)) if part
    )
