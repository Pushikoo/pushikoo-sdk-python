"""No I/O: the caller supplies a deterministic downloader returning a UUID or None."""

from typing import ClassVar

from markdown_it.token import Token
from mdformat.plugins import PARSER_EXTENSIONS
from mdformat.renderer import MDRenderer
from mdformat.renderer._context import maybe_add_link_brackets

from .dialect import parser, references, walk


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
    from mdformat.renderer._context import text as standard_text

    from . import escape

    if node.meta.get("literal"):
        return escape(node.content).replace("\r", "&#13;").replace("\n", "&#10;")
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


def text(value):
    return Token("text", "", 0, content=value)


def label(image):
    return "".join(
        t.content
        for t in walk(image.children or [])
        if t.type in ("text", "code_inline")
    )


def rewrite_inline(tokens, download, strict):
    output = []
    depth = 0
    for token in tokens:
        if token.type == "text" and any(char in token.content for char in "\r\n\t"):
            # Numeric entities used by escape() decode before rendering. Keep
            # literal line breaks and their boundary whitespace through
            # format_once.
            token.meta["literal"] = True
        if token.type == "link_open":
            depth += 1
        elif token.type == "link_close":
            depth -= 1
        if token.type == "html_inline":
            output.append(text(token.content))
            continue
        if token.type == "image":
            url = token.attrs["src"]
            if token.children:
                token.children = rewrite_inline(token.children, download, strict)
            if download and not url.startswith("pushikoo://"):
                file_id = download(url)
                if file_id is not None:
                    token.attrs["src"] = f"pushikoo://files/{file_id}"
                elif strict:
                    raise ValueError("Image download failed")
                elif depth:
                    output.append(text(f"[图片：{label(token)}]"))
                    continue
                else:
                    output.extend(
                        [
                            Token("link_open", "a", 1, attrs={"href": url}),
                            text("图片：" + label(token)),
                            Token("link_close", "a", -1),
                        ]
                    )
                    continue
        output.append(token)
    # The same text must have the same token boundaries after reparsing.
    merged = []
    for token in output:
        if merged and merged[-1].type == token.type == "text":
            merged[-1].content += token.content
        else:
            merged.append(token)
    return merged


def rewrite(tokens, download, strict):
    result = []
    for i, token in enumerate(tokens):
        if token.type == "html_block":
            # Do not parse Markdown syntax within the original HTML block.
            inline = Token("inline", "", 0, children=[])
            for line in token.content.rstrip("\n").split("\n"):
                if inline.children:
                    inline.children.append(Token("softbreak", "br", 0))
                inline.children.append(text(line))
            result.extend(
                [
                    Token("paragraph_open", "p", 1, block=True),
                    inline,
                    Token("paragraph_close", "p", -1, block=True),
                ]
            )
            continue
        if token.type == "inline" and token.children:
            # Only the plugin-generated first checkbox of an annotated item
            # belongs to the task renderer. User-supplied HTML is always text.
            task = (
                i >= 2
                and tokens[i - 2].type == "list_item_open"
                and (tokens[i - 2].attrs.get("class") == "task-list-item")
            )
            offset = 1 if task else 0
            token.children[offset:] = rewrite_inline(
                token.children[offset:], download, strict
            )
        result.append(token)
    return result


def serialize(tokens, env=None):
    # Install only mdformat-gfm's renderers, not its extra autolink parser.
    md = parser()
    md.options.update(
        mdformat={},
        codeformatters={},
        parser_extension=[Profile, PARSER_EXTENSIONS["tables"]],
    )
    return MDRenderer().render(tokens, md.options, env or {})


def format_once(source: str, *, download=None, allowed=(), strict=False) -> str:
    """One normalization pass. In policy mode the caller supplies a safe downloader."""
    env = {}
    tokens = parser(inspect=download is not None).parse(source, env)
    if download is not None:
        references(tokens, allowed)
    return serialize(rewrite(tokens, download, strict), env)
