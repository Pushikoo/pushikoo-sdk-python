"""Shared Markdown profile and reference checks. Never render inspection tokens as HTML."""

import re
from urllib.parse import urlsplit
from uuid import UUID

from markdown_it import MarkdownIt
from mdit_py_plugins.tasklists import tasklists_plugin


def parser(*, inspect=False):
    md = MarkdownIt("commonmark", {"strikethrough_single_tilde": True})
    md.enable(["table", "strikethrough"]).use(tasklists_plugin)
    if inspect:
        # The default validator silently parses e.g. file: images as text. Keep
        # destinations visible to the policy pass, including reference images.
        md.validateLink = lambda url: True
    return md


def walk(tokens):
    for token in tokens:
        yield token
        if token.children:
            yield from walk(token.children)


def references(tokens, allowed, *, normalized=False):
    """Check lexical URL policy, not network safety. Return referenced local IDs."""
    found = set()
    for token in walk(tokens):
        image = token.type == "image"
        if not image and token.type != "link_open":
            continue
        url = token.attrs["src" if image else "href"]
        parsed = urlsplit(url)
        if parsed.scheme == "pushikoo":
            match = re.fullmatch(r"pushikoo://files/([0-9a-fA-F-]{36})", url)
            if not match or str(UUID(match[1])) != match[1].lower():
                raise ValueError("Invalid file URI")
            if match[1] not in allowed:
                raise ValueError("File outside input and current call")
            found.add(match[1])
        elif image:
            if (
                normalized
                or parsed.scheme not in ("http", "https")
                or not parsed.hostname
            ):
                raise ValueError("Invalid image destination")
            _ = parsed.port  # also reject a malformed port
    return found
