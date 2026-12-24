"""Check the docs against the repo: links, anchors, and setting names. Run: python scripts/check_docs.py

- Every relative link and image in the Markdown docs points at a file that exists.
- Every #anchor points at a heading in the target file.
- Every setting named in the docs (an UPPER_CASE name with a known prefix) is in .env.example.
Exits 1 and lists the problems if there are any. Uses only the standard library.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DOCS = ["README.md", "CONTRIBUTING.md", "SECURITY.md", "GLOSSARY.md", "bot/README.md", "skills/README.md",
        "docs/*.md", "docs/guides/*.md", "infra/*.md"]
SETTING = re.compile(r"\b(?:DISCORD|SLACK|TEAMS|ZALO|REVIEW|DISCUSSION|ACK|WATCH|CONVERSATION|CONTEXT|CITATION)_[A-Z][A-Z_]+\b|\bGITHUB_TOKEN\b|\bANTHROPIC_API_KEY\b")
CODE_NAMES = {"REVIEW_MAX"}   # prefixes that appear in prose such as "REVIEW_MAX_..." are not settings


def slug(heading: str) -> str:
    """GitHub's anchor for a heading: lower case, punctuation dropped, spaces to hyphens."""
    text = re.sub(r"`|\*|\[([^\]]*)\]\([^)]*\)", lambda m: m.group(1) or "", heading.strip().lower())
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def anchors(path: Path) -> set[str]:
    text = re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.DOTALL)
    return {slug(h) for h in re.findall(r"^#{1,6}\s+(.*)$", text, re.MULTILINE)}


def main() -> int:
    known = set(SETTING.findall((REPO / ".env.example").read_text(encoding="utf-8")))
    problems: list[str] = []
    files = sorted({p for pattern in DOCS for p in REPO.glob(pattern)})
    for doc in files:
        rel = doc.relative_to(REPO).as_posix()
        text = doc.read_text(encoding="utf-8")
        prose = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
        targets = re.findall(r"\]\(([^)\s]+)\)", prose) + re.findall(r'(?:src|href)="([^"]+)"', prose)
        for target in targets:
            if re.match(r"[a-z]+:", target):      # http:, https:, mailto:
                continue
            path_part, _, anchor = target.partition("#")
            dest = (doc.parent / path_part).resolve() if path_part else doc
            if not dest.exists():
                problems.append(f"{rel}: link to a missing file: {target}")
            elif anchor and dest.suffix == ".md" and anchor not in anchors(dest):
                problems.append(f"{rel}: no heading for the anchor in: {target}")
        for name in sorted(set(SETTING.findall(text)) - known - CODE_NAMES):
            problems.append(f"{rel}: names a setting that is not in .env.example: {name}")
    for line in problems:
        print(line)
    print(f"checked {len(files)} files: {len(problems)} problem{'s' if len(problems) != 1 else ''}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
