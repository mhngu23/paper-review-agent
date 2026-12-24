"""Watched papers: what the bot says unprompted, and when.

A review or re-review that finishes where the owner turned watching on makes its paper a watched
paper. This module owns everything that follows from that. A front end calls `record_review`
when a review has been posted, `stop` when a requester says "stop watching", and runs a timer
that calls `tick(now)` and posts the `Due` messages it returns, each in its thread. Nothing here
posts, and no chat SDK is imported: `tick` returns plain data.

The rules, all checked in `tick`:
- A watched paper with a repository whose latest commit is not the one reviewed gets one offer
  of a re-review. No second offer is made until a review or re-review has been recorded, however
  many commits follow. Nothing is started by an offer.
- At most one unprompted message per watched paper per day (the day of `now`, in its own zone).
- A paper stops being watched WATCH_DAYS after its latest review or re-review.
- A repository that can no longer be read is dropped and logged once. Any other failed lookup is
  logged once, the paper stays, and the other watched papers are still served.
- A paper sent as a file is watched without lookups or offers.

State is one JSON file (`state_path`), written whole through a temporary file after every
change, so a restart reads back what was there. It holds what `_Paper` lists and nothing else:
`record_review` takes the review's text only to count its major issues. A missing file means no
watched papers; a corrupt one is moved aside, logged once, and the bot starts with none.

Time is always an argument, an aware datetime in the owner's local zone; nothing here reads a
clock. The latest-commit lookup is a function given to `Watching`; `github_latest_commit` is the
real one. It blocks on the network, in `record_review` (once, unless `commit` is given) and in
`tick` (once per repository and branch), so a front end calls both from a worker thread
(`asyncio.to_thread`). A `Watching` may be used from several threads; no lookup is made while
its lock is held.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import urllib.parse
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
import sources  # noqa: E402

__all__ = ["OFFER", "OFFER_TEXT", "STATE_FILE_SETTING", "WATCH_DAYS", "Due", "LatestCommitFn", "Unreadable",
           "Watching", "count_major_issues", "day_text", "github_latest_commit", "state_path"]

WATCH_DAYS = 30                          # after the latest review or re-review
STATE_FILE_SETTING = "WATCH_STATE_FILE"
OFFER = "offer"                          # Due.kind
OFFER_TEXT = ('`{name}` has new commits since my review of {date}. Reply "re-review" to me in this thread '
              "and I'll start one.")

_VERSION = 1
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_MAJOR_HEADING = re.compile(r"^(#{1,6})\s*Major issues\b", re.IGNORECASE)
_HEADING = re.compile(r"^(#{1,6})\s")
_NUMBERED = re.compile(r"^(?:#{1,6}\s+)?(?:\*\*)?\d+[.)]")      # at the start of a line: not a nested list

# (repository as "owner/name", branch or None for the default one) -> the commit it is at.
# Raises Unreadable when the repository can no longer be read; anything else it raises means
# "not this time" and the paper stays watched.
LatestCommitFn = Callable[[str, "str | None"], str]
LogFn = Callable[[str], None]


class Unreadable(Exception):
    """The bot account can no longer read the repository (removed, made private, invitation withdrawn)."""


@dataclass(frozen=True)
class Due:
    """One message that is due: where to post it, what kind it is, and its text."""
    platform: str
    channel: str
    thread: str
    kind: str
    text: str


@dataclass
class _Paper:
    """One watched paper, exactly as it is stored. No text of the paper or of a review."""
    platform: str
    channel: str
    thread: str
    name: str                              # the display name: "owner/repo" or a file name
    repository: str | None                 # "owner/repo"; None for a paper sent as a file
    branch: str | None
    commit_reviewed: str | None            # the commit the latest review saw; None until one is known
    last_commit: str | None                # the latest commit seen
    reviewed_at: str                       # the latest review or re-review, ISO 8601 with its zone
    major_issues: int | None               # None when the review's list could not be counted
    link: str                              # to the review message
    deadline: str | None = None
    reminders_sent: list = field(default_factory=list)
    offer_outstanding: bool = False
    last_message_day: str | None = None    # ISO date of the last unprompted message

    @property
    def key(self) -> tuple[str, str, str]:
        return self.platform, self.channel, self.thread


def state_path() -> Path:
    """Where the state file is: the WATCH_STATE_FILE setting, else the owner's local
    application-data folder, which is outside the repository."""
    setting = (os.environ.get(STATE_FILE_SETTING) or "").strip()
    if setting:
        return Path(setting).expanduser()
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    else:
        base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "paper-review-agent" / "watched-papers.json"


def count_major_issues(review: str) -> int | None:
    """How many numbered items the review lists under its "Major issues" heading; None when
    there is no such heading or no numbered item under it."""
    level, count = 0, 0
    for line in (review or "").splitlines():
        heading = _HEADING.match(line)
        if not level:
            start = _MAJOR_HEADING.match(line)
            level = len(start[1]) if start else 0
            continue
        if heading and len(heading[1]) <= level:
            break
        count += bool(_NUMBERED.match(line))
    return count or None


def day_text(when: datetime) -> str:
    """A date as the bot writes it: "24 Dec 2026"."""
    return f"{when.day} {_MONTHS[when.month - 1]} {when.year}"


def github_latest_commit(repository: str, branch: str | None) -> str:
    """The commit a repository's branch is at, asked of GitHub as the bot account. Costs no Claude usage."""
    token = sources.github_token()
    if not token:
        raise sources.SourceError("no GitHub credentials, so new commits cannot be checked "
                                  "(set GITHUB_TOKEN or run `gh auth login`)")
    ref = urllib.parse.quote(branch or "HEAD", safe="")
    status, body = sources._api("GET", f"/repos/{repository}/commits/{ref}", token)
    if status in (403, 404, 451):
        raise Unreadable(f"GitHub answered {status}")
    if status != 200 or not isinstance(body, dict) or not isinstance(body.get("sha"), str) or not body["sha"]:
        raise sources.SourceError(f"GitHub returned an error ({status}) for the latest commit")
    return body["sha"]


def _aware(now: datetime) -> datetime:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("the time must carry its zone, e.g. datetime.now().astimezone()")
    return now


class Watching:
    """The watched papers of one bot, kept in one file. See the module text for the rules."""

    def __init__(self, path: Path | str | None = None, *, latest_commit: LatestCommitFn = github_latest_commit,
                 log: LogFn = print):
        self._path = Path(path) if path else state_path()
        self._latest_commit, self._log = latest_commit, log
        self._lock = threading.Lock()
        self._papers: dict[tuple[str, str, str], _Paper] = {}
        self._channels: dict = {}           # per channel, for the announcements; kept as found
        self._failing: set[tuple[str, str | None]] = set()     # lookups already logged as failing
        self._save_failed = False
        self._load()

    # ---------- what a front end calls ----------

    def record_review(self, *, platform: str, channel: str, thread: str, name: str, review: str, link: str,
                      now: datetime, repository: str | None = None, branch: str | None = None,
                      commit: str | None = None) -> None:
        """A review or re-review of a paper was posted: watch the paper, or refresh it. Clears an
        outstanding offer and restarts the WATCH_DAYS. `review` is read for its major-issue
        count and not kept. `commit` is the commit that was reviewed, when the caller knows it;
        otherwise the repository's latest commit is looked up now."""
        reviewed_at = _aware(now).isoformat()
        if repository and not commit:
            commit = self._lookup(repository, branch)
            commit = commit if isinstance(commit, str) else None
        with self._lock:
            old = self._papers.get((platform, channel, thread))
            paper = _Paper(platform=platform, channel=channel, thread=thread, name=name,
                           repository=repository or None, branch=branch or None, commit_reviewed=commit,
                           last_commit=commit, reviewed_at=reviewed_at,
                           major_issues=count_major_issues(review), link=link)
            if old:                          # the same paper again: these are not the review's to reset
                paper.deadline, paper.reminders_sent = old.deadline, old.reminders_sent
                paper.last_message_day = old.last_message_day
            self._papers[paper.key] = paper
            self._save()

    def stop(self, platform: str, channel: str, thread: str) -> bool:
        """Stop watching the paper of this thread. False when none was watched there."""
        with self._lock:
            found = self._papers.pop((platform, channel, thread), None) is not None
            if found:
                self._save()
            return found

    def is_watched(self, platform: str, channel: str, thread: str) -> bool:
        with self._lock:
            return (platform, channel, thread) in self._papers

    def tick(self, now: datetime) -> list[Due]:
        """The messages that are due at `now`. Call it at start and every few hours, and post
        what it returns: each message is counted as sent once returned. Never raises because of
        a repository or the state file."""
        now = _aware(now)
        with self._lock:
            asked = {p.key: (p.repository, p.branch, p.reviewed_at) for p in self._papers.values()
                     if p.repository and not self._expired(p, now)}
        heads = {target: self._lookup(*target) for target in {(r, b) for r, b, _ in asked.values()}}

        due: list[Due] = []
        today = now.date().isoformat()
        with self._lock:
            before = self._snapshot()
            for paper in list(self._papers.values()):
                if self._expired(paper, now):
                    del self._papers[paper.key]
                    continue
                if not paper.repository or asked.get(paper.key) != (paper.repository, paper.branch, paper.reviewed_at):
                    continue                 # a file, or reviewed again while the lookups ran
                head = heads[paper.repository, paper.branch]
                if isinstance(head, Unreadable):
                    del self._papers[paper.key]
                    self._log(f"stopped watching {paper.repository} on {paper.platform}: "
                              f"the bot account can no longer read it ({head})")
                    continue
                if head is None:
                    continue
                paper.last_commit = head
                if paper.commit_reviewed is None:
                    paper.commit_reviewed = head          # nothing to compare with yet
                if (head != paper.commit_reviewed and not paper.offer_outstanding
                        and paper.last_message_day != today):
                    paper.offer_outstanding, paper.last_message_day = True, today
                    text = OFFER_TEXT.format(name=paper.name, date=day_text(datetime.fromisoformat(paper.reviewed_at)))
                    due.append(Due(paper.platform, paper.channel, paper.thread, OFFER, text))
            if self._snapshot() != before:
                self._save()
        return due

    # ---------- inside ----------

    @staticmethod
    def _expired(paper: _Paper, now: datetime) -> bool:
        return now - datetime.fromisoformat(paper.reviewed_at) >= timedelta(days=WATCH_DAYS)

    def _lookup(self, repository: str, branch: str | None) -> str | Unreadable | None:
        """The latest commit, an Unreadable, or None when it could not be told this time. Never raises."""
        try:
            head = self._latest_commit(repository, branch)
            if not isinstance(head, str) or not head:
                raise ValueError(f"not a commit: {head!r}")
        except Unreadable as e:
            return e
        except Exception as e:               # one repository must not stop the others
            if (repository, branch) not in self._failing:
                self._failing.add((repository, branch))
                self._log(f"could not check {repository} for new commits (will keep trying): "
                          f"{type(e).__name__}: {e}"[:300])
            return None
        self._failing.discard((repository, branch))
        return head

    def _snapshot(self) -> str:
        return json.dumps([asdict(p) for p in self._papers.values()], sort_keys=True)

    def _load(self) -> None:
        try:
            raw = self._path.read_text(encoding="utf-8")
        except (FileNotFoundError, NotADirectoryError):
            return
        except OSError as e:
            self._log(f"could not read {self._path} ({type(e).__name__}): starting with no watched papers")
            return
        try:
            data = json.loads(raw)
            names = {f.name for f in fields(_Paper)}
            papers = [_Paper(**{k: v for k, v in entry.items() if k in names}) for entry in data["papers"]]
            for paper in papers:
                datetime.fromisoformat(paper.reviewed_at)
                if not all(isinstance(part, str) for part in paper.key) or not isinstance(paper.reminders_sent, list):
                    raise ValueError("a watched paper without its place")
            channels = data.get("channels", {})
            if not isinstance(channels, dict):
                raise ValueError("channels is not a table")
        except Exception as e:               # whatever is wrong with it, the bot starts
            aside = self._path.with_name(self._path.name + ".corrupt")
            try:
                os.replace(self._path, aside)
                kept = f"kept as {aside.name}"
            except OSError:
                kept = "and it could not be moved aside"
            self._log(f"{self._path} could not be read as watched papers ({type(e).__name__}), {kept}: "
                      "starting with no watched papers")
            return
        self._papers = {p.key: p for p in papers}
        self._channels = channels

    def _save(self) -> None:
        """Write the whole state through a temporary file. A failure is logged once and the bot goes on."""
        data = {"version": _VERSION, "papers": [asdict(p) for p in self._papers.values()],
                "channels": self._channels}
        tmp = self._path.with_name(self._path.name + ".tmp")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
            os.replace(tmp, self._path)
            self._save_failed = False
        except OSError as e:
            if not self._save_failed:
                self._save_failed = True
                self._log(f"could not write {self._path} ({type(e).__name__}: {e}): "
                          "watched papers will not survive a restart")
