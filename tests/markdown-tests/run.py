"""Offline acceptance runner; only the seven documented serialization deltas are allowed."""

import json
import re
from pathlib import Path

from pushikoo_sdk.markdown import format_once, parser, references


def read(file):
    return json.loads(Path(__file__).with_name(file).read_text(encoding="utf-8"))


def comparable(group, number, value):
    if group == "commonmark" and number in (218, 239, 240):
        return value.replace("<blockquote></blockquote>", "<blockquote>\n</blockquote>")
    if group == "tables" and number == 199:
        return value.replace('style="text-align:', 'align="')
    if group == "strikethrough" and number == 491:
        return value.replace("<s>", "<del>").replace("</s>", "</del>")
    if group == "task-list-items" and number in (279, 280):
        value = re.sub(
            r' class="(?:contains-task-list|task-list-item(?:-checkbox)?)"', "", value
        )
        return value.replace('disabled="disabled"', 'disabled=""').replace(
            'checked="checked"', 'checked=""'
        )
    return value


def official(group, cases):
    md = parser()
    raw, semantic, unstable = [], [], []
    for case in cases:
        source, number = case["markdown"], case["example"]
        actual = md.render(source)
        if actual != case["html"]:
            raw.append(number)
        if comparable(group, number, actual) != case["html"]:
            semantic.append(number)
        # Syntax-only: official examples include relative URLs, not network inputs.
        normalized = format_once(source)
        if normalized != format_once(normalized):
            unstable.append(number)
    total = len(cases)
    for title, failures in [
        ("exact HTML", raw),
        ("equivalent HTML", semantic),
        ("idempotence", unstable),
    ]:
        passed = total - len(failures)
        print(
            f"{group} {title}: {passed}/{total} ({passed / total:.2%}), failures: {failures}"
        )
    return not semantic and not unstable


def profile():
    suite = read("profile.json")
    allowed = set(suite["allowed"])
    failures = []
    for case in suite["cases"]:
        uploaded = set()

        def download(url, uploaded=uploaded):
            result = suite["downloads"][url]
            if result:
                uploaded.add(result)
            return result

        try:
            result = format_once(
                case["markdown"],
                download=download,
                allowed=allowed,
                strict=case.get("strict", False),
            )
        except ValueError:
            if not case.get("reject"):
                raise
            continue
        refs = references(
            parser(inspect=True).parse(result), allowed | uploaded, normalized=True
        )
        second = format_once(result, download=download, allowed=refs)
        if (
            case.get("reject")
            or parser().render(result) != case["html"]
            or second != result
        ):
            failures.append(case["name"])
            print(case["name"], ascii(result), ascii(parser().render(result)))
    total = len(suite["cases"])
    print(f"profile: {total - len(failures)}/{total}, failures: {failures}")
    return not failures


def main():
    groups = {"commonmark": read("commonmark.json")}
    for case in read("gfm.json"):
        groups.setdefault(case["section"], []).append(case)
    counts = {name: len(cases) for name, cases in groups.items()}
    if counts != {
        "commonmark": 652,
        "tables": 8,
        "task-list-items": 2,
        "strikethrough": 3,
    }:
        raise ValueError(counts)
    results = [official(group, cases) for group, cases in groups.items()]
    results.append(profile())
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
