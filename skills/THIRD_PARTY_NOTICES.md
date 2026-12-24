# Third-party notices for the bundled skills

The skills in `skills/default/` are other people's work, bundled here unchanged under the MIT
License so that the agent runs from a fresh clone. Thank you to their authors.

The skills in `skills/own/` were written for this repository and are covered by its own
[LICENSE](../LICENSE). One file in them adapts third-party code:
`skills/own/citation-lookup/scripts/lookup.py` takes its statuses, its two title thresholds and
parts of the way a record is compared with a reference (normalising a title, the first
author's surname, the year within one, reading a Crossref, DataCite, OpenAlex or arXiv record)
from `verify_citations.py` of the `citation-verification` skill in
[KalarisLabs/research-agent-skills](https://github.com/KalarisLabs/research-agent-skills),
© 2026 Kalaris Labs, MIT License (the licence text is below). The file's header says so too.

| Bundled skill | Upstream skill | Source | Copyright |
|---|---|---|---|
| `abstract-and-title` | `abstract-and-title` | [KalarisLabs/research-agent-skills](https://github.com/KalarisLabs/research-agent-skills) | © 2026 Kalaris Labs |
| `bibtex-hygiene` | `bibtex-hygiene` | [KalarisLabs/research-agent-skills](https://github.com/KalarisLabs/research-agent-skills) | © 2026 Kalaris Labs |
| `kalaris-citation-verification` | `citation-verification` (the folder is named differently here) | [KalarisLabs/research-agent-skills](https://github.com/KalarisLabs/research-agent-skills) | © 2026 Kalaris Labs |
| `unslop-academic-writing` | `unslop-academic-writing` | [KalarisLabs/research-agent-skills](https://github.com/KalarisLabs/research-agent-skills) | © 2026 Kalaris Labs |
| `peer-review` | `peer-review` | [KalarisLabs/research-agent-skills](https://github.com/KalarisLabs/research-agent-skills), which adapted it from [K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills) | © 2026 Kalaris Labs; © 2025 K-Dense Inc. |
| `scientific-critical-thinking` | `scientific-critical-thinking` | [KalarisLabs/research-agent-skills](https://github.com/KalarisLabs/research-agent-skills), which adapted it from [K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills) | © 2026 Kalaris Labs; © 2025 K-Dense Inc. |

The copies were taken from an installed set of Research Agent Skills on 2026-12-24 and are
pinned by content hash in `defaults.lock.json`. The provenance of the two adapted skills is
as stated in the upstream repository's own `THIRD_PARTY_NOTICES.md`. If you maintain one of
these projects and something here is wrong or missing, please open an issue.

## Research Agent Skills (Kalaris Labs)

```text
MIT License

Copyright (c) 2026 Kalaris Labs

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

Portions of the skills in skills/ are adapted from third-party MIT-licensed
projects; see THIRD_PARTY_NOTICES.md and LICENSES/ for their notices.
```

## Scientific Agent Skills (K-Dense Inc.)

```text
MIT License

Copyright (c) 2025 K-Dense Inc.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

Portions of the skills in skills/ are adapted from third-party MIT-licensed
projects; see THIRD_PARTY_NOTICES.md and LICENSES/ for their notices.
```
