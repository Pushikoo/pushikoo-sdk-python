"""Offline parser and serializer check; only the seven documented rendering deltas are allowed.

profile.json covers host normalization and is run by the host.
"""

import json
import re
from pathlib import Path

from pushikoo_sdk.markdown import parser, serialize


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
        normalized = serialize(md.parse(source))
        if normalized != serialize(md.parse(normalized)):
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
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
