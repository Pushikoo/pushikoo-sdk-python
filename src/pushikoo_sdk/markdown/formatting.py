"""Serialize parsed tokens back to pushikoo-md-1 Markdown. No I/O."""

from typing import ClassVar

from mdformat.plugins import PARSER_EXTENSIONS
from mdformat.renderer import MDRenderer
from mdformat.renderer._context import maybe_add_link_brackets
from mdformat.renderer._context import text as standard_text

from .dialect import parser


def image(node, context):
    # The default renderer strips markup from alt, but can leave raw '<...>'.
    alt = "".join(child.render(context) for child in node.children)
    uri = maybe_add_link_brackets(node.attrs["src"])
    title = node.attrs.get("title")
    suffix = "" if title is None else ' "' + title.replace('"', r"\"") + '"'
    return f"![{alt}]({uri}{suffix})"


def protect_task(value, node, context):
    # An escaped literal checkbox in a list must not become a task on reparse.
    if (
        node.parent
        and node.parent.type == "list_item"
        and value.startswith(("[ ] ", "[x] ", "[X] "))
    ):
        return "\\" + value
    return value


def render_text(node, context):
    # pushikoo-md-1 also treats a single tilde as strikethrough.
    return standard_text(node, context).replace("~", r"\~")


class Profile:
    # The GFM plugin assumes only double tildes and also escapes ordinary
    # links such as [x](url) as task markers. Keep the task renderer itself.
    gfm = PARSER_EXTENSIONS["gfm"]
    RENDERERS: ClassVar = {**gfm.RENDERERS, "image": image, "text": render_text}
    POSTPROCESSORS: ClassVar = {
        "inline": gfm.POSTPROCESSORS["inline"],
        "paragraph": protect_task,
    }


def serialize(tokens, env=None) -> str:
    """Render tokens from parser() as canonical Markdown with the same meaning."""
    # Install only mdformat-gfm's renderers, not its extra autolink parser.
    md = parser()
    md.options.update(
        mdformat={},
        codeformatters={},
        parser_extension=[Profile, PARSER_EXTENSIONS["tables"]],
    )
    return MDRenderer().render(tokens, md.options, env or {})
