"""Which stage a task has reached, told from what its run does.

A run (backend/review.py) shows its tool calls and the text it writes. `Tracker` maps them
to a small set of stages per task: reading the paper, checking references (with the count
when the run itself shows it, or the caller can count the list), writing the result. Checking
references begins with the work itself (a citation script, a web search, the list being
written), not with a skill being loaded. Each stage is reported once per run, the
first time the run reaches it. `describe` gives the words a requester reads for a stage.
Nothing here imports the agent SDK or does any I/O.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

import tasks

READING, REFERENCES, WRITING = "reading", "references", "writing"

# The skills whose use means references are being checked. A task that loads none of them
# has no such stage.
CITATION_SKILLS = ("kalaris-citation-verification", "citation-lookup", "bibtex-hygiene")
_CITATION_SCRIPT = re.compile(r"\.claude/skills/(?:%s)/scripts/" % "|".join(map(re.escape, CITATION_SKILLS)))
BIB_ENTRY = _BIB_ENTRY = re.compile(r"^[ \t]*@(?!comment\b|string\b|preamble\b)\w+\s*[{(]", re.MULTILINE | re.IGNORECASE)
_LOOKS = {"Read": ("file_path",), "Glob": ("path", "pattern"), "Grep": ("path",)}   # where each names its target
_NOT_THE_PAPER = {".claude", "scratch", "previous_review.md"}
_WRITING_WORDS = {"writing": "writing up the findings"}     # not "writing the writing check"


@dataclass(frozen=True)
class Stage:
    name: str                    # READING, REFERENCES or WRITING
    count: int | None = None     # REFERENCES: how many are being checked, when the run shows it


def describe(stage: Stage, task: str = tasks.DEFAULT) -> str:
    """The stage in plain words: "reading the paper", "checking 74 references", "writing the review"."""
    if stage.name == READING:
        return "reading the paper"
    if stage.name == REFERENCES:
        if not stage.count:
            return "checking references"
        return f"checking {stage.count} reference{'' if stage.count == 1 else 's'}"
    return _WRITING_WORDS.get(task) or f"writing the {tasks.get(task).noun}"


def _parts(path: object) -> list[str]:
    return [p for p in str(path or "").replace("\\", "/").split("/") if p not in ("", ".")]


def _bib_in_scratch(path: object) -> str | None:
    """The name of a .bib file under scratch/, or None if path is not one."""
    parts = _parts(path)
    if len(parts) > 1 and parts[-2] == "scratch" and parts[-1].lower().endswith(".bib"):
        return parts[-1]
    return None


class Tracker:
    """Follows one run of a task. Feed it each tool call (`tool`), and the text the run writes
    either whole (`text`) or as raw stream events (`stream`); each returns a Stage the first
    time the run reaches that stage and None otherwise."""

    def __init__(self, task: str = tasks.DEFAULT, entries: Callable[[str], int | None] | None = None) -> None:
        """entries, if given, says how many entries a .bib file has, by the path a command names
        it with (None when it cannot tell): the count of a list the paper came with. The
        tracker itself reads no file."""
        self.task = task
        self._entries = entries
        self._checks_references = bool(set(tasks.get(task).skills) & set(CITATION_SKILLS))
        self._reported: set[str] = set()
        self._written: dict[str, int] = {}     # reference lists the run wrote under scratch/ -> entries
        self._text: str | None = None          # the text block being streamed, None outside one

    def _reach(self, name: str, count: int | None = None) -> Stage | None:
        if name in self._reported:
            return None
        self._reported.add(name)
        return Stage(name, count)

    def tool(self, name: str, tool_input: dict | None) -> Stage | None:
        """One tool call of the run: the tool's name and its input."""
        given = tool_input if isinstance(tool_input, dict) else {}
        if name in _LOOKS:
            target = next((given[k] for k in _LOOKS[name] if isinstance(given.get(k), str) and given[k]), None)
            if target is None or _NOT_THE_PAPER & set(_parts(target)):
                return None
            return self._reach(READING)
        if not self._checks_references:
            return None
        if name == "WebSearch":      # allowed only for looking up cited works (the task's ground rules)
            return self._reach(REFERENCES)
        if name in ("Write", "Edit"):
            bib = _bib_in_scratch(given.get("file_path"))
            if bib is None or (name == "Write" and not isinstance(given.get("content"), str)):
                return None
            # A list the run wrote holds one entry per reference; after an edit the count is unknown.
            count = len(_BIB_ENTRY.findall(given["content"])) if name == "Write" else 0
            self._written[bib] = count
            return self._reach(REFERENCES, count or None)
        if name == "Bash":
            command = str(given.get("command") or "")
            if not _CITATION_SCRIPT.search(command.replace("\\", "/")):
                return None
            bibs = [word for word in command.split() if word.lower().endswith(".bib")]
            count = self._count(bibs[0]) if len(bibs) == 1 else None
            return self._reach(REFERENCES, count or None)
        return None

    def _count(self, path: str) -> int | None:
        """How many references the .bib file a script is run on holds: what the run wrote there
        itself, else what the caller's counter says."""
        written = self._written.get(_bib_in_scratch(path) or "")
        if written or self._entries is None:
            return written
        try:
            return self._entries(path)
        except Exception:                # the count is never worth a stage
            return None

    def text(self, text: str) -> Stage | None:
        """Text the run wrote. A result is Markdown that starts with its heading; anything else
        is the run talking between tool calls."""
        return self._reach(WRITING) if text.lstrip().startswith("#") else None

    def stream(self, event: object) -> Stage | None:
        """One raw stream event of the run (the API's content_block_start / content_block_delta
        / ...). Reports the writing stage as soon as a text block begins with a heading, which
        is minutes before the whole result arrives."""
        if not isinstance(event, dict):
            return None
        kind = event.get("type")
        if kind == "content_block_start":
            block = event.get("content_block")
            self._text = "" if isinstance(block, dict) and block.get("type") == "text" else None
        elif kind == "content_block_stop":
            self._text = None
        elif kind == "content_block_delta" and self._text is not None:
            piece = event.get("delta")
            piece = piece.get("text") if isinstance(piece, dict) and piece.get("type") == "text_delta" else None
            if isinstance(piece, str) and len(self._text) < 200:   # only how the block starts matters
                self._text += piece
                return self.text(self._text)
        return None
