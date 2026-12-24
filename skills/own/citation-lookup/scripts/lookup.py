#!/usr/bin/env python3
"""Look the entries of a .bib file up online, a few at a time, for a bounded time.

Usage: python .claude/skills/citation-lookup/scripts/lookup.py <refs.bib> [--json scratch/report.json]
       python .claude/skills/citation-lookup/scripts/lookup.py --doi <doi> [<doi> ...]

verify_citations.py of the kalaris-citation-verification skill asks Crossref, DataCite, OpenAlex
and arXiv about each entry in turn, waits up to a minute for one service, and has no limit on the
whole run: one slow entry holds every entry after it. This script runs that script, unchanged,
once per entry (`<refs.bib> --keys <key>`), REVIEW_CITATION_PARALLEL of them side by side (4
without the setting, 8 at most, so the public services are not flooded). It stops
REVIEW_CITATION_SECONDS after the start (90 without the setting, 110 at most). An entry that
hangs holds one place until then and no more.

The report is one list in the order of the file: for each entry the lines verify_citations.py
printed for it, or one line

    N/C  <key>: could not be checked (<why>)

for an entry that was not reached in time or whose lookup broke. Each entry is printed as soon
as every entry before it is known, so a run that is cut off from outside still shows what it had.
The last lines count the entries and name every one that could not be checked. That an entry
could not be checked says nothing about whether the reference is real.

Exit code: 0 all verified, 1 some need attention, 2 it could not start, 3 some entries could not
be checked (the time was up, or a lookup broke). With --json the report file always holds every
entry; one that could not be checked has the status "could-not-be-checked". Any other way of
calling it (no arguments, an option this script does not know) runs verify_citations.py once
with the same arguments, under the same deadline. Standard library only; works on Windows and Unix.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

SETTING = "REVIEW_CITATION_SECONDS"
DEFAULT_SECONDS = 90.0
# Claude Code stops a foreground command after two minutes. The deadline has to come first, so
# that the run ends with a plain line about what was not checked and not with a killed command.
MAX_SECONDS = 110.0
PARALLEL_SETTING = "REVIEW_CITATION_PARALLEL"
DEFAULT_PARALLEL = 4
MAX_PARALLEL = 8            # a handful: these are public services, shared with everyone
POLL_SECONDS = 0.05
STOPPED = 3
PINNED = Path(__file__).resolve().parents[2] / "kalaris-citation-verification" / "scripts" / "verify_citations.py"

NOT_CHECKED = "could-not-be-checked"          # the status in the report file
OUT_OF_TIME = "the lookup ran out of time"
BROKE = "the lookup failed for this entry"
# As verify_citations.py reads a .bib and prints: the keys of its entries, one line per entry
# ("OK   key: verified"), and the count it ends with.
_ENTRY = re.compile(r"@(\w+)\s*[{(]\s*([^,\s]+)\s*,")
_NOT_ENTRIES = ("comment", "preamble", "string")
_LINE = re.compile(r"^(?:OK  |DOI\+|FAIL|RETR|\?\?  |ERR ) .*: ([\w-]+)$")
_COUNT = re.compile(r"^\d+ checked: \d+ verified, \d+ need attention$")
_GOOD = ("verified", "found-add-doi")


def deadline() -> float:
    """Seconds the lookup may take: the setting, DEFAULT_SECONDS when it is unset or not a number
    above zero, and never more than MAX_SECONDS."""
    try:
        seconds = float(os.environ.get(SETTING) or "")
    except ValueError:
        return DEFAULT_SECONDS
    if math.isnan(seconds) or seconds <= 0:
        return DEFAULT_SECONDS
    return min(seconds, MAX_SECONDS)


def parallel() -> int:
    """How many entries are looked up at once: the setting, DEFAULT_PARALLEL when it is unset or
    not a whole number above zero, and never more than MAX_PARALLEL."""
    try:
        places = int((os.environ.get(PARALLEL_SETTING) or "").strip())
    except ValueError:
        return DEFAULT_PARALLEL
    return min(places, MAX_PARALLEL) if places > 0 else DEFAULT_PARALLEL


@dataclass
class Entry:
    """One entry of the list and what became of its lookup."""
    name: str                       # its key, or the DOI given with --doi
    args: list[str]                 # what verify_citations.py is given to look up this entry alone
    child: subprocess.Popen | None = None
    out: Path | None = None         # where the child prints
    handle: object = None
    lines: list[str] | None = None  # what it printed for the entry; None until it has ended
    why: str = ""                   # why it could not be checked, "" when it was
    records: list[dict] = field(default_factory=list)   # its part of the report file

    @property
    def settled(self) -> bool:
        return self.lines is not None or bool(self.why)


def _passed_through(args: list[str]) -> int:
    """verify_citations.py once, with these arguments, stopped at the deadline."""
    seconds = deadline()
    # -u: every line the script prints is out at once, so nothing is lost when it is stopped.
    child = subprocess.Popen([sys.executable, "-u", str(PINNED), *args])
    try:
        return child.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()
    except BaseException:       # this script is being stopped: never leave the lookup running behind it
        child.kill()
        raise
    print(f"stopped after {seconds:g} s: the entries not listed above could not be checked")
    print('Report each of them as "could not be checked"; do not run the lookup again.')
    return STOPPED


def _entries(given: argparse.Namespace) -> list[Entry]:
    """The entries in the order verify_citations.py takes them: the DOIs, then the file's entries."""
    shared = ["--delay", str(given.delay)] if given.delay is not None else []
    entries = [Entry(doi, ["--doi", doi, *shared]) for doi in given.doi]
    if given.bib:
        with open(given.bib, encoding="utf-8") as fh:
            text = fh.read()
        seen = set()
        for kind, key in _ENTRY.findall(text):
            if kind.lower() in _NOT_ENTRIES or key in seen:
                continue            # a key listed twice is looked up by one run, which prints both
            seen.add(key)
            entries.append(Entry(key, [given.bib, "--keys", key, *shared]))
    if given.keys:
        wanted = set(given.keys.split(","))
        entries = [e for e in entries if e.name in wanted]
    return entries


def _start(entry: Entry, work: Path, number: int, want_json: bool) -> None:
    entry.out = work / f"{number}.out"
    entry.handle = open(entry.out, "wb")
    args = entry.args + (["--json", str(work / f"{number}.json")] if want_json else [])
    entry.child = subprocess.Popen([sys.executable, "-u", str(PINNED), *args], stdout=entry.handle)


def _stop(entry: Entry, why: str) -> None:
    entry.child.kill()
    entry.child.wait()
    entry.handle.close()
    entry.child, entry.why = None, why


def _collect(entry: Entry, work: Path, number: int) -> None:
    """Take what an ended child printed for its entry. No line for the entry: its lookup broke."""
    code = entry.child.returncode
    entry.handle.close()
    entry.child = None
    printed = entry.out.read_bytes().decode("utf-8", errors="replace").splitlines()
    lines = []
    for line in printed:
        if _COUNT.match(line):
            break
        lines.append(line.rstrip())
    while lines and not lines[-1]:
        lines.pop()
    if code not in (0, 1) or not any(_LINE.match(line) for line in lines):
        entry.why = BROKE
        return
    entry.lines = lines
    try:
        with open(work / f"{number}.json", encoding="utf-8") as fh:
            records = json.load(fh)
        entry.records = [r for r in records if isinstance(r, dict)] if isinstance(records, list) else []
    except (OSError, ValueError):
        entry.records = []


def _show(entry: Entry) -> None:
    for line in entry.lines if entry.lines is not None else [
            f"N/C  {entry.name}: could not be checked ({entry.why})"]:
        print(line)
    sys.stdout.flush()


def look_up(entries: list[Entry], *, seconds: float, places: int, report: str | None = None) -> int:
    """Look the entries up, `places` at a time, for `seconds` at most; print the report as
    described at the top; write the report file when one is asked for. Returns the exit code."""
    work = Path(tempfile.mkdtemp(prefix="citation-lookup-"))
    began = time.monotonic()
    waiting = list(range(len(entries)))
    running: list[int] = []
    shown = 0
    out_of_time = False
    try:
        while waiting or running:
            now = time.monotonic()
            if now - began >= seconds:
                out_of_time = True
                for i in running:
                    if entries[i].child.poll() is not None:     # it ended just in time
                        _collect(entries[i], work, i)
                    else:
                        _stop(entries[i], OUT_OF_TIME)
                for i in waiting:
                    entries[i].why = OUT_OF_TIME
                waiting, running = [], []
                break
            for i in list(running):
                entry = entries[i]
                if entry.child.poll() is not None:
                    _collect(entry, work, i)
                    running.remove(i)
            while waiting and len(running) < places:
                i = waiting.pop(0)
                _start(entries[i], work, i, report is not None)
                running.append(i)
            while shown < len(entries) and entries[shown].settled:
                _show(entries[shown])
                shown += 1
            if running:
                time.sleep(POLL_SECONDS)
    except BaseException:       # this script is being stopped: never leave a lookup running behind it
        for entry in entries:
            if entry.child is not None:
                entry.child.kill()
        raise
    finally:
        for entry in entries:
            if entry.child is not None:
                entry.child.wait()
            if entry.handle is not None:
                entry.handle.close()
        shutil.rmtree(work, ignore_errors=True)
    for entry in entries[shown:]:
        _show(entry)

    statuses = [m.group(1) for e in entries for m in map(_LINE.match, e.lines or []) if m]
    bad = [s for s in statuses if s not in _GOOD]
    missed = [e.name for e in entries if e.lines is None]
    print(f"\n{len(statuses)} checked: {len(statuses) - len(bad)} verified, {len(bad)} need attention")
    if missed:
        print(f"{len(missed)} of {len(entries)} could not be checked: {', '.join(missed)}")
        if out_of_time:
            print(f"stopped after {seconds:g} s")
        print('Report each of them as "could not be checked": that is no sign that a reference is wrong or '
              "missing. Do not run the lookup again.")
    if report:
        merged = []
        for e in entries:
            merged += e.records if e.lines is not None else [
                {"key": e.name, "status": NOT_CHECKED, "problems": [f"could not be checked: {e.why}"],
                 "suggestion": None}]
        with open(report, "w", encoding="utf-8") as fh:
            json.dump(merged, fh, indent=2, ensure_ascii=False)
    return STOPPED if missed else 1 if bad else 0


class _Quiet(argparse.ArgumentParser):
    """Arguments this script cannot read are left to verify_citations.py, which says what is wrong."""

    def error(self, message: str):
        raise ValueError(message)


def main(args: list[str]) -> int:
    if not PINNED.is_file():
        print(f"error: {PINNED.name} of the kalaris-citation-verification skill is not next to this skill",
              file=sys.stderr)
        return 2
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = _Quiet(add_help=False)
    ap.add_argument("bib", nargs="?")
    ap.add_argument("--doi", nargs="+", default=[])
    ap.add_argument("--keys")
    ap.add_argument("--json")
    ap.add_argument("--delay", type=float)
    try:
        given, unknown = ap.parse_known_args(args)
    except ValueError:
        given, unknown = None, args
    if given is None or unknown or not (given.bib or given.doi):
        return _passed_through(args)        # its own message for a call it cannot take, and --help
    try:
        entries = _entries(given)
    except (OSError, ValueError) as exc:
        print(f"error: cannot read {given.bib}: {exc}", file=sys.stderr)
        return 2
    return look_up(entries, seconds=deadline(), places=parallel(), report=given.json)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
