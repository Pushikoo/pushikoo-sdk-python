# Sources and changes (2026-12-21)

The SDK is licensed under AGPL-3.0-only. Protocol snapshot:
[Pushikoo/Pushikoo@266437171bcda6c3883efe9b9d15d3e69eeaa799](https://github.com/Pushikoo/Pushikoo/tree/266437171bcda6c3883efe9b9d15d3e69eeaa799/protocol).

- protocol/*.yaml and tests/markdown-tests/profile.json are unmodified snapshots. models.py is generated from both specifications.
- src/pushikoo_sdk/markdown/dialect.py is the shared dialect. formatting.py adapts markdown-tests/prototype.py for package imports, escaped text edits, HTML blocks and token serialization. tests/markdown-tests/run.py adapts the P1 acceptance runner to use the SDK.
- tests/markdown-tests/commonmark.json and gfm.json are copied without changes from the same revision. They retain their separate [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) license: [CommonMark 0.31.2](https://spec.commonmark.org/0.31.2/spec.json) by John MacFarlane and contributors (JSON reformatted in P1), [GFM 0.29-gfm](https://github.github.com/gfm/) by GitHub and CommonMark contributors (table, task list and strikethrough examples extracted in P1).
