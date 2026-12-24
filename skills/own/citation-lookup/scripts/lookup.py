#!/usr/bin/env python3
"""Look the entries of a .bib file up online, for a bounded time.

Usage: python .claude/skills/citation-lookup/scripts/lookup.py <refs.bib> [--json scratch/report.json]
       python .claude/skills/citation-lookup/scripts/lookup.py --doi <doi> [<doi> ...]

Runs verify_citations.py of the kalaris-citation-verification skill with the same arguments and
shows its output as it comes. That script asks Crossref, DataCite, OpenAlex and arXiv about each
entry in turn and has no limit on the whole run, so one connection that never answers holds it
for good. This one stops it REVIEW_CITATION_SECONDS after the start (90 without the setting, 110
at most) and says so on the last lines. What was printed before that stands; an entry that was
not printed could not be checked.

Exit code: that of verify_citations.py (0 all verified, 1 some need attention, 2 it could not
start), or 3 when it was stopped at the deadline. Standard library only; works on Windows and Unix.
"""

from __future__ import annotations

import math
import os
import subprocess
import sys
from pathlib import Path

SETTING = "REVIEW_CITATION_SECONDS"
DEFAULT_SECONDS = 90.0
# Claude Code stops a foreground command after two minutes. The deadline has to come first, so
# that the run ends with a plain line about what was not checked and not with a killed command.
MAX_SECONDS = 110.0
STOPPED = 3
PINNED = Path(__file__).resolve().parents[2] / "kalaris-citation-verification" / "scripts" / "verify_citations.py"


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


def main(args: list[str]) -> int:
    if not PINNED.is_file():
        print(f"error: {PINNED.name} of the kalaris-citation-verification skill is not next to this skill",
              file=sys.stderr)
        return 2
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
    report = next((a.partition("=")[2] or (args[i + 1] if i + 1 < len(args) else "")
                   for i, a in enumerate(args) if a.partition("=")[0] == "--json"), "")
    if report:
        print(f"{report} was not written: the report is saved only by a lookup that ends.")
    return STOPPED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
