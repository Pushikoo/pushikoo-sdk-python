# Third-party and shared content

The SDK is licensed under AGPL-3.0-only.

- `protocol/*.yaml` and `tests/markdown-tests/*.json` are unmodified copies from [Pushikoo/Pushikoo](https://github.com/Pushikoo/Pushikoo) at the commit in `protocol/REVISION`. `src/pushikoo_sdk/models.py` is generated from the YAML files.
- `src/pushikoo_sdk/markdown/dialect.py` is shared with the conformance checker in the same repository.
- `tests/markdown-tests/commonmark.json` contains the examples of the [CommonMark 0.31.2 specification](https://spec.commonmark.org/0.31.2/spec.json) by John MacFarlane and contributors, reformatted. `gfm.json` contains the table, task list and strikethrough examples of the [GitHub Flavored Markdown specification 0.29-gfm](https://github.github.com/gfm/) by GitHub and CommonMark contributors. Both are licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
