"""pushikoo-md-1. No ASGI, host or network dependencies.

parser(inspect=True) is for destination inspection only, never HTML rendering.
"""

import re
import string
from collections.abc import Callable
from dataclasses import dataclass
from datetime import tzinfo
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from ..models import Message
from .dialect import parser, references, walk
from .formatting import format_once, label, rewrite, serialize

__all__ = [
    "Image",
    "Text",
    "escape",
    "escape_preserving_lines",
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
    """Quote untrusted literal text, preserving whitespace and line breaks."""
    quoted = re.sub("[" + re.escape(string.punctuation) + "]", r"\\\g<0>", value)
    quoted = re.sub(r"(?m)^[ \t]", lambda m: f"&#{ord(m[0])};", quoted)
    quoted = re.sub(
        r"(?m)[ \t]+(?=\r?$)",
        lambda m: "".join(f"&#{ord(char)};" for char in m[0]),
        quoted,
    )
    return quoted.replace("\r", "&#13;").replace("\n", "&#10;")


def escape_preserving_lines(value: str) -> str:
    """Compatibility alias for escape(), which preserves every line break."""
    return escape(value)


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
            current = "".join(buffer)
            trailing = len(current) - len(current.rstrip("\n"))
            if trailing < pending_newlines:
                buffer.append("\n" * (pending_newlines - trailing))
        pending_newlines = 0

    def append_text(value: str):
        if value:
            begin_content()
            buffer.append(value)

    for block in rewrite(parser().parse(source), None, False):
        if block.type == "inline":
            for item in block.children or ():
                match item.type:
                    case "image":
                        begin_content()
                        flush()
                        parts.append(Image(item.attrs["src"], label(item)))
                    case "text" | "code_inline":
                        append_text(item.content)
                    case "softbreak" | "hardbreak":
                        append_text("\n")
                    case "html_inline":
                        append_text("[x]" if "checked=" in item.content else "[ ]")
        elif block.type in ("fence", "code_block"):
            append_text(block.content)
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
    return "".join(
        p.text if isinstance(p, Text) else p.alt for p in split_images(source)
    )


def default_header(message: Message) -> str:
    return escape(message.title) if message.title else ""


def default_footer(message: Message, *, timezone: str | tzinfo | None = None) -> str:
    zone = ZoneInfo(timezone) if isinstance(timezone, str) else timezone
    if zone is None:
        zone = message.ts.tzinfo
    author = message.author.name if message.author else None
    metadata = [author, message.ts.astimezone(zone).strftime("%H:%M"), *message.details]
    lines = [" · ".join(escape(value) for value in metadata if value)]
    lines.extend(escape(url) for url in message.urls if url)
    return "  \n".join(lines)


def format_message(
    message: Message,
    *,
    timezone: str | tzinfo | None = None,
    header: Callable[[Message], str] | None = None,
    footer: Callable[[Message], str] | None = None,
) -> str:
    """Render the Template.v1 order without changing the input message."""
    rendered_header = default_header(message) if header is None else header(message)
    rendered_footer = (
        default_footer(message, timezone=timezone)
        if footer is None
        else footer(message)
    )
    # mdformat appends a source-only line ending. It must not change the
    # Template.v1 boundary when the host has normalized the body first.
    body = message.body.rstrip("\r\n")
    body_parts = split_images(message.body)
    result = "\n\n".join(part for part in (rendered_header, body) if part)
    if rendered_footer:
        if not body_parts:
            separator = "\n\n&#10;" if result else "&#10;"
        elif isinstance(body_parts[-1], Image):
            separator = "  \n"
        elif isinstance(body_parts[-1], Text):
            text = body_parts[-1].text
            trailing = len(text) - len(text.rstrip("\n"))
            if trailing:
                # Complete a source hardbreak before adding the Template.v1
                # footer break; escaped literal newlines need only the latter.
                separator = "\n  \n" if body.endswith(("  ", "\\")) else "  \n"
            else:
                separator = "\n\n"
        else:
            separator = "\n\n"
        result = result + separator + rendered_footer
    return result
