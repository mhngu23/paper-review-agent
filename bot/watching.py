"""Watched papers: what the bot says unprompted, and when.

A review or re-review that finishes where the owner turned watching on makes its paper a watched
paper. This module owns everything that follows from that. A front end calls `record_review`
when a review has been posted, `set_deadline` and `stop` when a requester says "deadline <date>"
or "stop watching", and runs a timer that calls `tick(now)`, posts the `Due` messages it
returns (an offer or a reminder in its thread, a digest in its channel) and calls `confirm` for
each one that was posted. A message counts as sent only once it is confirmed: until then a later
tick returns it again, an offer until it is posted, a reminder or a digest while it is less than
a day late. Nothing here posts, and no chat SDK is imported: `tick` returns plain data.

What the front ends share is here too, so both say and do the same: `control_word` finds
"deadline <date>" and "stop watching" in a note and `Watching.control` answers them; the wording
of the announcements (`WATCHED_LINE`, `EXISTS_LINE`, `INTRODUCTION_TEXT`, `HELP_LINES`);
`Watching.introductions` (with `confirm`) and `Watching.once` remember per channel that the
introduction and the "it exists" line were sent; `run_timer` is the loop that ticks at start and every TICK_SECONDS.
Which channels have watching on is the front end's setting, not kept here.

The rules, all checked in `tick`:
- A watched paper with a repository whose latest commit is not the one reviewed gets one offer
  of a re-review. No second offer is made until a review or re-review has been recorded, however
  many commits follow. Nothing is started by an offer.
- A watched paper with a deadline gets a reminder at 09:00 on the days in REMINDER_DAYS before
  it. Setting a deadline again replaces it and starts its reminders over.
- At most one unprompted message per watched paper per day (the day of `now`, in its own zone);
  only a confirmed message counts. A reminder is decided before an offer, so on the same day the reminder goes out and the offer
  follows on a later day.
- On Monday at 09:00 each channel gets one digest, with an entry for each watched paper there
  that had a review, a new commit, a deadline change or a reminder since the previous digest.
  With no such paper there is no digest. The digest is a channel message: nothing holds it back,
  and it counts as that day's unprompted message for each paper it lists, so an offer for a
  listed paper waits a day. A reminder due at the same moment is still returned.
- A reminder or digest found less than a day late is returned; an older one is marked and never
  sent. 09:00 and Monday are those of the zone `now` carries.
- A paper stops being watched WATCH_DAYS after its latest review or re-review.
- A repository that cannot be read (GitHub answers 404, or 403 for anything but a rate limit) on
  UNREADABLE_TICKS ticks in a row is dropped and logged once. Any other failed lookup, a used-up
  rate limit among them, is logged once, the paper stays, and the other watched papers are
  still served.
- A paper sent as a file is watched without lookups or offers.

State is one JSON file (`state_path`), written whole through a temporary file after every
change, so a restart reads back what was there. It holds what `_Paper` lists and nothing else:
`record_review` takes the review's text only to count its major issues. A missing file means no
watched papers; a corrupt one is moved aside, logged once, and the bot starts with none.

Time is always an argument, an aware datetime in the owner's local zone; nothing here reads a
clock. The latest-commit lookup is a function given to `Watching`; `github_latest_commit` is the
real one. It blocks on the network, in `latest_commit`, in `record_review` (once, unless
`commit` is given) and in `tick` (once per repository and branch), so a front end calls both from a worker thread
(`asyncio.to_thread`). The count of commits since a review is a second such function
(`github_commits_since`), asked in `tick` once for each new latest commit; when it cannot tell,
a digest says "new commits" without a number. A `Watching` may be used from several threads; no lookup is made while
its lock is held.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import threading
import urllib.parse
from dataclasses import asdict, dataclass, field, fields
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Awaitable, Callable, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
import sources  # noqa: E402

__all__ = ["DATE_FORMS", "DIGEST", "EXISTS_LINE", "HELP_LINES", "INTRODUCTION", "INTRODUCTION_TEXT", "NOT_WATCHED",
           "OFFER", "OFFER_TEXT", "REMINDER", "REMINDER_DAYS", "STATE_FILE_SETTING", "STOPPED", "TICK_SECONDS", "TOLD",
           "WATCHED_LINE", "WATCHING_OFF", "WATCH_DAYS", "CommitsSinceFn", "Due", "LatestCommitFn", "Unreadable",
           "Watching", "control_word", "count_major_issues", "day_text", "full_day_text", "github_commits_since",
           "github_latest_commit", "opt_in_line", "parse_date", "run_timer", "state_path"]

WATCH_DAYS = 30                          # after the latest review or re-review
TICK_SECONDS = 6 * 60 * 60               # a front end's timer calls `tick` at start and then this often
STATE_FILE_SETTING = "WATCH_STATE_FILE"
REMINDER_DAYS = (7, 2)                   # before the deadline
UNREADABLE_TICKS = 3                     # in a row, before a repository that cannot be read is dropped
DUE_HOUR = 9                             # reminders and the digest, in the zone of `now`
DIGEST_WEEKDAY = 0                       # Monday
LATE = timedelta(days=1)                 # found later than this, a reminder or digest is not sent
OFFER = "offer"                          # Due.kind, posted in the paper's thread
REMINDER = "reminder"                    # Due.kind, posted in the paper's thread
DIGEST = "digest"                        # Due.kind, posted in the channel: Due.thread is ""
INTRODUCTION = "introduction"            # Due.kind, posted in the channel: Due.thread is ""
DATE_FORMS = ("15 Jan", "15 January 2027", "Jan 15", "2027-01-15", "tomorrow", "next Friday", "in 2 weeks")
# The answers to "deadline <words>" when no deadline is set.
WHICH_DATE = "Which date? For example `deadline 15 Jan` or `deadline in 2 weeks`."
UNREADABLE_DATE = ("I couldn't read that as a date. Try `deadline 15 Jan`, `deadline 2027-01-15`, "
                   "`deadline tomorrow`, `deadline next Friday` or `deadline in 2 weeks`.")
NO_SUCH_DATE = "{what}, so I did not set a deadline."                    # what: "February has no 31st"
PAST_DATE = "{day} is in the past, so I did not set a deadline."
# "next Friday" can mean the coming Friday or the one after. The coming one is taken: a reminder
# that is early does no harm, one that is a week late does.
NEXT_WEEKDAY = ' I took "next {weekday}" as the coming {weekday}; send the date if you meant the one after.'
MAX_AHEAD_DAYS = 5 * 366                 # "in N weeks" further off than this is not read as a date
OFFER_TEXT = ('There are new commits to `{name}` since I reviewed it on {date}. Want me to go through it again? '
              'Reply "re-review" to me in this thread and I will.')
# The announcements. Fixed text: none of them is reworded by a model.
WATCHED_LINE = ('I\'ll keep an eye on this paper from here. Reply "stop watching" to me in this thread if you\'d '
                "rather I didn't.")
EXISTS_LINE = ("By the way, I can also keep an eye on a paper after a review: tell you when its repo changes, "
               "remind you before a deadline and post a Monday digest. The owner of this bot can turn that on for "
               "this channel.")
INTRODUCTION_TEXT = (
    "Hi all. From now on I'll keep an eye on the papers I review in this channel.\n\n"
    "If a paper's repo gets new commits after my review, I'll say so in its thread and offer a re-review. I won't "
    'start one on my own: someone has to reply "re-review" to me there.\n\n'
    'Working towards a submission date? Reply "deadline 15 Jan" to me in the paper\'s thread and I\'ll remind you '
    "a week before and again two days before. On Monday mornings I'll post a short digest of the watched papers "
    "that changed during the week.\n\n"
    f"I'll keep it to one message per paper per day, and I let a paper go {WATCH_DAYS} days after its last review. "
    'Reply "stop watching" to me in its thread if you want me to stop sooner.')
HELP_LINES = ("Where this bot's owner has turned watching on, I keep an eye on each paper I review: I offer a "
              're-review in its thread when the repo changes, "deadline <date>" there gets you reminders, and on '
              'Monday I post a digest of the watched papers that changed. "stop watching" ends it.')
# The answers to "deadline <date>" and "stop watching" that `set_deadline` does not give.
WATCHING_OFF = ("Watching isn't on in this channel, so I haven't saved that deadline. The owner of this bot has to "
                "turn it on first, and I never watch direct messages.")
NOT_WATCHED = "I'm not watching a paper in this thread, so there is nothing to stop."
STOPPED = ("Done, I've stopped watching this paper. No more offers, reminders or digest entries for it. A new "
           "review of it here starts things again.")
TOLD = "told"                            # `once`: the "it exists" line was put on a review result of the channel
_INTRODUCED = "introduced"               # the same mark for the introduction

_DEADLINE_WORD = re.compile(r"\W*deadline\b(?:[\s:=]+(?:(?:is|on|by)\s+)?(.*))?", re.IGNORECASE | re.DOTALL)
_STOP_WORDS = re.compile(r"\W*(?:please\s+)?stop\s+watching\b", re.IGNORECASE)

_VERSION = 1
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
                "October", "November", "December")
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTH_NUMBER = {name.lower(): n for names in (_MONTHS, _MONTH_NAMES) for n, name in enumerate(names, 1)} | {"sept": 9}
_ISO_DATE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
_DAY_MONTH = re.compile(r"(\d{1,2})(?:st|nd|rd|th)?(?: of)? ([a-z]+)\.?(?: (\d{4}))?")
_WEEKDAY_NUMBER = {name.lower()[:length]: n for n, name in enumerate(_WEEKDAYS) for length in (3, len(name))} | {
    "tues": 1, "thur": 3, "thurs": 3}
_A_WEEKDAY = "|".join(sorted(_WEEKDAY_NUMBER, key=len, reverse=True))
_WEEKDAY_WORDS = re.compile(rf"(?:(?:this|next|on|by|coming) )?({_A_WEEKDAY})")
_NEXT_WEEKDAY = re.compile(rf"next ({_A_WEEKDAY})")
_NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                 "eight": 8, "nine": 9, "ten": 10}
_A_COUNT = r"(\d{1,4}|" + "|".join(_NUMBER_WORDS) + ")"
_NEXT_UNIT = re.compile(r"next (week|month)")
_IN_A_WHILE = re.compile(rf"in {_A_COUNT} (day|week|month)s?")
_FROM_NOW = re.compile(rf"{_A_COUNT} (day|week|month)s? from (?:now|today)")
_MONTH_DAY = re.compile(r"([a-z]+)\.? (\d{1,2})(?:st|nd|rd|th)?(?: (\d{4}))?")
_MAJOR_HEADING = re.compile(r"^(#{1,6})\s*Major issues\b", re.IGNORECASE)
_HEADING = re.compile(r"^(#{1,6})\s")
_NUMBERED = re.compile(r"^(?:#{1,6}\s+)?(?:\*\*)?\d+[.)]")      # at the start of a line: not a nested list

# (repository as "owner/name", branch or None for the default one) -> the commit it is at.
# Raises Unreadable when the repository cannot be read (the paper is dropped after
# UNREADABLE_TICKS such answers in a row); anything else it raises means "not this time".
LatestCommitFn = Callable[[str, "str | None"], str]
# (repository, the commit reviewed, the latest commit) -> how many commits lie between them.
# Whatever it raises means "cannot tell": the digest then gives no number.
CommitsSinceFn = Callable[[str, str, str], int]
LogFn = Callable[[str], None]


class Unreadable(Exception):
    """The bot account can no longer read the repository (removed, made private, invitation withdrawn)."""


@dataclass(frozen=True)
class Due:
    """One message that is due: where to post it, what kind it is, and its text. `mark` is for
    `Watching.confirm` alone: what to write down once the message has been posted."""
    platform: str
    channel: str
    thread: str
    kind: str
    text: str
    mark: tuple = field(default=(), compare=False, repr=False)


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
    commits_since: int | None = None       # between commit_reviewed and last_commit, when it could be counted
    digest_pending: bool = False           # changed since the last digest that listed it
    unreadable_ticks: int = 0              # ticks in a row on which the repository could not be read

    @property
    def key(self) -> tuple[str, str, str]:
        return self.platform, self.channel, self.thread


def state_path(platform: str | None = None) -> Path:
    """Where the state file is: the WATCH_STATE_FILE setting, else the owner's local
    application-data folder, which is outside the repository. Each front end is its own process
    with its own `Watching`, and a file is written whole, so each names its platform and gets its
    own file beside the others: `watched-papers-slack.json`."""
    setting = (os.environ.get(STATE_FILE_SETTING) or "").strip()
    if setting:
        path = Path(setting).expanduser()
    else:
        if os.name == "nt":
            base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        else:
            base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
        path = Path(base) / "paper-review-agent" / "watched-papers.json"
    return path.with_name(f"{path.stem}-{platform}{path.suffix}") if platform else path


def control_word(note: str | None) -> tuple[str, str] | None:
    """("deadline", the words after it) or ("stop", "") when a requester's note starts with
    "deadline" or "stop watching"; None for anything else. A fixed rule, no model: a note that
    only mentions a deadline further on is not one."""
    note = (note or "").strip()
    if _STOP_WORDS.match(note):
        return "stop", ""
    found = _DEADLINE_WORD.fullmatch(note)
    return ("deadline", (found[1] or "").strip()) if found else None


def opt_in_line(setting: str, channels: Iterable[str]) -> str:
    """What a front end logs at start about its opt-in setting."""
    channels = sorted(channels)
    if not channels:
        return f"watching is off: {setting} names no channel"
    return f"watching is on in {_plural(len(channels), 'channel')} ({setting}): {', '.join(channels)}"


async def run_timer(tick_once: Callable[[], Awaitable[object]], *, sleep=asyncio.sleep,
                    log: Callable[[str], None] = print) -> None:
    """A front end's timer: await tick_once now and then every TICK_SECONDS, until cancelled.
    Whatever one round raises is logged and the next round still comes."""
    while True:
        try:
            await tick_once()
        except Exception as e:
            log(f"a round of the watched papers failed (the next one is in {TICK_SECONDS // 3600} hours): "
                f"{type(e).__name__}: {e}"[:300])
        await sleep(TICK_SECONDS)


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


def full_day_text(day: date) -> str:
    """A date read back in full: "Friday 15 January 2027". English, whatever the machine's locale."""
    return f"{_WEEKDAYS[day.weekday()]} {day.day} {_MONTH_NAMES[day.month - 1]} {day.year}"


class NoSuchDate(ValueError):
    """The words name a day a month does not have. str() says which: "February has no 31st"."""


def _ordinal(n: int) -> str:
    ending = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{ending}"


def _months_on(day: date, months: int) -> date:
    """The same day `months` months later, or that month's last day when it is shorter."""
    total = day.month - 1 + months
    year, month = day.year + total // 12, total % 12 + 1
    for last in range(day.day, 27, -1):
        try:
            return date(year, month, last)
        except ValueError:
            continue
    return date(year, month, day.day)


def _said_date(text: str, today: date) -> date | None:
    """A date said the way people say it: "today", "tomorrow", a weekday ("friday", "this
    friday", "next friday": the first such day after today), "next week", "next month", "in 2
    weeks", "10 days from now". None for anything else."""
    if text in ("today", "tomorrow"):
        return today + timedelta(days=text == "tomorrow")
    if found := _WEEKDAY_WORDS.fullmatch(text):
        ahead = (_WEEKDAY_NUMBER[found[1]] - today.weekday() - 1) % 7 + 1
        return today + timedelta(days=ahead)
    if found := _NEXT_UNIT.fullmatch(text) or _IN_A_WHILE.fullmatch(text) or _FROM_NOW.fullmatch(text):
        count, unit = (1, found[1]) if found.re is _NEXT_UNIT else (found[1], found[2])
        count = _NUMBER_WORDS.get(count) or (int(count) if str(count).isdigit() else 0)
        days = count * {"day": 1, "week": 7, "month": 31}[unit]
        if not 0 < days <= MAX_AHEAD_DAYS:
            return None
        return _months_on(today, count) if unit == "month" else today + timedelta(days=days)
    return None


def parse_date(words: str, today: date) -> date | None:
    """The date a requester wrote: one of the forms with a month (English month names, any case;
    without a year it is the next occurrence, counting today), or said the way people say it
    (`_said_date`). None when it cannot be read. Raises NoSuchDate for a day its month does not
    have ("31 Feb")."""
    text = " ".join((words or "").lower().replace(",", " ").split()).strip(".!")
    said = _said_date(text, today)
    if said is not None:
        return said
    if found := _ISO_DATE.fullmatch(text):
        year, month, day = found[1], int(found[2]), found[3]
    elif found := _DAY_MONTH.fullmatch(text):
        day, month, year = found[1], _MONTH_NUMBER.get(found[2]), found[3]
    elif found := _MONTH_DAY.fullmatch(text):
        month, day, year = _MONTH_NUMBER.get(found[1]), found[2], found[3]
    else:
        return None
    day = int(day)
    if not month or not 1 <= month <= 12 or day < 1 or (year and not 1 <= int(year) <= 9999):
        return None
    name = _MONTH_NAMES[month - 1]
    if year:
        try:
            return date(int(year), month, day)
        except ValueError:
            raise NoSuchDate(f"{name} {int(year)} has no {_ordinal(day)}") from None
    for candidate in range(today.year, today.year + 9):       # 29 Feb may be years away
        try:
            when = date(candidate, month, day)
        except ValueError:
            continue
        if when >= today:
            return when
    raise NoSuchDate(f"{name} has no {_ordinal(day)}")


def github_commits_since(repository: str, base: str, head: str) -> int:
    """How many commits `head` is ahead of `base`, asked of GitHub as the bot account in one
    compare call. Costs no Claude usage."""
    token = sources.github_token()
    if not token:
        raise sources.SourceError("no GitHub credentials, so commits cannot be counted")
    span = f"{urllib.parse.quote(base, safe='')}...{urllib.parse.quote(head, safe='')}"
    status, body = sources._api("GET", f"/repos/{repository}/compare/{span}", token)
    count = body.get("ahead_by") if isinstance(body, dict) else None
    if status != 200 or not isinstance(count, int) or isinstance(count, bool):
        raise sources.SourceError(f"GitHub returned an error ({status}) for the commits since a review")
    return count


def github_latest_commit(repository: str, branch: str | None) -> str:
    """The commit a repository's branch is at, asked of GitHub as the bot account. Costs no Claude usage."""
    token = sources.github_token()
    if not token:
        raise sources.SourceError("no GitHub credentials, so new commits cannot be checked "
                                  "(set GITHUB_TOKEN or run `gh auth login`)")
    ref = urllib.parse.quote(branch or "HEAD", safe="")
    status, body = sources._api("GET", f"/repos/{repository}/commits/{ref}", token)
    if sources.rate_limited(status, body):       # also a 403, and no reason to stop watching
        raise sources.SourceError(f"GitHub's rate limit is used up ({status}), so the latest commit was not checked")
    if status in (403, 404, 451):
        raise Unreadable(f"GitHub answered {status}")
    if status != 200 or not isinstance(body, dict) or not isinstance(body.get("sha"), str) or not body["sha"]:
        raise sources.SourceError(f"GitHub returned an error ({status}) for the latest commit")
    return body["sha"]


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _reminder_due(deadline: date, days: int, now: datetime) -> datetime:
    return datetime.combine(deadline - timedelta(days=days), time(DUE_HOUR), now.tzinfo)


def _aware(now: datetime) -> datetime:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("the time must carry its zone, e.g. datetime.now().astimezone()")
    return now


class Watching:
    """The watched papers of one bot, kept in one file. See the module text for the rules."""

    def __init__(self, path: Path | str | None = None, *, latest_commit: LatestCommitFn = github_latest_commit,
                 commits_since: CommitsSinceFn = github_commits_since, log: LogFn = print):
        self._path = Path(path) if path else state_path()
        self._latest_commit, self._commits_since, self._log = latest_commit, commits_since, log
        self._lock = threading.Lock()
        self._papers: dict[tuple[str, str, str], _Paper] = {}
        # "platform/channel" -> {"digest_done": the Monday of the last digest decided}; other keys kept as found
        self._channels: dict = {}
        self._failing: set[tuple] = set()   # lookups already logged as failing
        self._save_failed = False
        self._load()

    # ---------- what a front end calls ----------

    def record_review(self, *, platform: str, channel: str, thread: str, name: str, review: str, link: str,
                      now: datetime, repository: str | None = None, branch: str | None = None,
                      commit: str | None = None) -> None:
        """A review or re-review of a paper was posted: watch the paper, or refresh it. Clears an
        outstanding offer and restarts the WATCH_DAYS. `review` is read for its major-issue
        count and not kept. `commit` is the commit that was reviewed: the one the fetch named
        (core.fetched_commit) or `latest_commit` asked just before the fetch. Only when the
        caller has neither is the repository's latest commit looked up now, which misses what
        was pushed while the review ran."""
        reviewed_at = _aware(now).isoformat()
        if repository and not commit:
            commit = self._lookup(repository, branch)
            commit = commit if isinstance(commit, str) else None
        with self._lock:
            old = self._papers.get((platform, channel, thread))
            paper = _Paper(platform=platform, channel=channel, thread=thread, name=name,
                           repository=repository or None, branch=branch or None, commit_reviewed=commit,
                           last_commit=commit, reviewed_at=reviewed_at,
                           major_issues=count_major_issues(review), link=link, digest_pending=True)
            if old:                          # the same paper again: these are not the review's to reset
                paper.deadline, paper.reminders_sent = old.deadline, old.reminders_sent
                paper.last_message_day = old.last_message_day
            self._papers[paper.key] = paper
            self._save()

    def latest_commit(self, repository: str, branch: str | None) -> str | None:
        """The commit a repository's branch is at now, or None when it cannot be told. A front
        end asks just before it fetches a repository for a review that will be watched, and
        gives `record_review` the answer unless the fetch itself named its commit: what is
        recorded is then the commit that was reviewed, whatever is pushed while the review runs.
        Blocks on the network; never raises."""
        head = self._lookup(repository, branch)
        return head if isinstance(head, str) else None

    def stop(self, platform: str, channel: str, thread: str) -> bool:
        """Stop watching the paper of this thread. False when none was watched there."""
        with self._lock:
            found = self._papers.pop((platform, channel, thread), None) is not None
            if found:
                self._save()
            return found

    def set_deadline(self, platform: str, channel: str, thread: str, words: str, now: datetime) -> str:
        """Give the watched paper of this thread a deadline. `words` is what the requester wrote
        after "deadline". Returns what to say back: the date read back in full, the accepted
        forms when it cannot be read, or a refusal for a date in the past (the old deadline then
        stays). A new deadline replaces the old one and its reminders start over; a reminder
        whose time has already passed is not sent."""
        now = _aware(now)
        today = now.date()
        with self._lock:
            paper = self._papers.get((platform, channel, thread))
            if paper is None:
                return "I'm not watching a paper in this thread, so there is no deadline to set."
            if not (words or "").strip(" .!?"):
                return WHICH_DATE
            try:
                when = parse_date(words, today)
            except NoSuchDate as e:
                return NO_SUCH_DATE.format(what=e)
            if when is None:
                return UNREADABLE_DATE
            if when < today:
                return PAST_DATE.format(day=full_day_text(when))
            was = paper.deadline
            passed = [days for days in REMINDER_DAYS if now >= _reminder_due(when, days, now)]
            paper.deadline, paper.reminders_sent, paper.digest_pending = when.isoformat(), passed, True
            self._save()
            name = paper.name
        coming = [str(days) for days in REMINDER_DAYS if days not in passed]
        said = f"Deadline for `{name}`: {full_day_text(when)}"
        if was and was != when.isoformat():
            said += f" (it was {day_text(date.fromisoformat(was))})"
        if coming:
            said += f". I'll post a reminder in this thread {' and '.join(coming)} days before."
        else:
            said += f". That is {_plural((when - today).days, 'day')} away, so there will be no reminder."
        asked_next = _NEXT_WEEKDAY.fullmatch(" ".join(words.lower().split()).strip(".!"))
        if asked_next:
            said += NEXT_WEEKDAY.format(weekday=_WEEKDAYS[when.weekday()])
        return said

    def is_watched(self, platform: str, channel: str, thread: str) -> bool:
        with self._lock:
            return (platform, channel, thread) in self._papers

    def control(self, platform: str, channel: str, thread: str, word: tuple[str, str], now: datetime, *,
                on: bool) -> str:
        """Carry out what `control_word` found in a message of this thread and return the fixed
        answer to post. `on`: the owner turned watching on for the channel. A watched paper is
        acted on either way; without one, "deadline" where watching is off is answered with
        WATCHING_OFF. Writes the state file, so call it from a worker thread."""
        kind, words = word
        if kind == "stop":
            return STOPPED if self.stop(platform, channel, thread) else NOT_WATCHED
        if not on and not self.is_watched(platform, channel, thread):
            return WATCHING_OFF
        return self.set_deadline(platform, channel, thread, words, now)

    def once(self, platform: str, channel: str, what: str) -> bool:
        """True the first time it is asked about `what` for this channel, and never again, also
        after a restart. `what` is a mark such as TOLD; nothing else is kept."""
        with self._lock:
            seen = self._channel(platform, channel)
            if seen.get(what):
                return False
            seen[what] = True
            self._save()
            return True

    def introductions(self, platform: str, channels: Iterable[str]) -> list[Due]:
        """The introduction for each of these channels (those the owner turned watching on for)
        that has not had it. Like the messages of `tick`, one counts as sent when it is
        confirmed, and is returned again until then."""
        with self._lock:
            return [Due(platform, channel, "", INTRODUCTION, INTRODUCTION_TEXT)
                    for channel in sorted(channels)
                    if not (self._channels.get(f"{platform}/{channel}") or {}).get(_INTRODUCED)]

    def confirm(self, due: Due, now: datetime) -> None:
        """The front end posted `due` (from `tick` or `introductions`) at `now`: write down that
        it was sent. Only now does it count: as the offer of its review, as that reminder, as the
        week's digest, as the channel's introduction, and as the day's unprompted message of its
        paper. Confirming twice, or after the paper was reviewed again, stopped or given another
        deadline, changes nothing it should not. Writes the state file."""
        today = _aware(now).date().isoformat()
        with self._lock:
            before = self._snapshot()
            paper = self._papers.get((due.platform, due.channel, due.thread))
            if due.kind == INTRODUCTION:
                self._channel(due.platform, due.channel)[_INTRODUCED] = True
            elif due.kind == OFFER and paper and due.mark == (paper.reviewed_at,):
                paper.offer_outstanding, paper.last_message_day = True, today
            elif due.kind == REMINDER and paper and due.mark[:1] == (paper.deadline,):
                if due.mark[1] not in paper.reminders_sent:
                    paper.reminders_sent = paper.reminders_sent + [due.mark[1]]
                paper.last_message_day, paper.digest_pending = today, True
            elif due.kind == DIGEST and due.mark:
                week, listed = due.mark
                self._channel(due.platform, due.channel)["digest_done"] = week
                for thread, reviewed_at in listed:
                    paper = self._papers.get((due.platform, due.channel, thread))
                    if paper:
                        paper.last_message_day = today
                        if paper.reviewed_at == reviewed_at:      # else reviewed again since: next digest
                            paper.digest_pending = False
            if self._snapshot() != before:
                self._save()

    def tick(self, now: datetime) -> list[Due]:
        """The messages that are due at `now`. Call it at start and every few hours, post what
        it returns and `confirm` each one that was posted. One that is not confirmed is returned
        again by a later tick: an offer until it is posted, a reminder or a digest while it is
        less than a day late. Never raises because of a repository or the state file."""
        now = _aware(now)
        with self._lock:
            asked = {p.key: (p.repository, p.branch, p.reviewed_at) for p in self._papers.values()
                     if p.repository and not self._expired(p, now)}
            known = {p.key: (p.commit_reviewed, p.last_commit, p.commits_since) for p in self._papers.values()}
        heads = {target: self._lookup(*target) for target in {(r, b) for r, b, _ in asked.values()}}
        counts: dict[tuple[str, str, str], int | None] = {}
        for key, (repository, branch, _) in asked.items():
            head, (reviewed, last, counted) = heads[repository, branch], known[key]
            if isinstance(head, str) and reviewed and head != reviewed and (head != last or counted is None):
                if (repository, reviewed, head) not in counts:
                    counts[repository, reviewed, head] = self._count(repository, reviewed, head)

        due: list[Due] = []
        today = now.date().isoformat()
        with self._lock:
            before = self._snapshot()
            for paper in list(self._papers.values()):
                if self._expired(paper, now):
                    del self._papers[paper.key]
                    continue
                head = None
                if paper.repository and asked.get(paper.key) == (paper.repository, paper.branch, paper.reviewed_at):
                    head = heads[paper.repository, paper.branch]      # else a file, or reviewed again meanwhile
                if isinstance(head, Unreadable):
                    paper.unreadable_ticks += 1
                    if paper.unreadable_ticks >= UNREADABLE_TICKS:
                        del self._papers[paper.key]
                        self._log(f"stopped watching {paper.repository} on {paper.platform}: the bot account "
                                  f"could not read it on {UNREADABLE_TICKS} checks in a row ({head})")
                        continue
                    head = None
                if head is not None:
                    paper.unreadable_ticks = 0
                    if paper.commit_reviewed is None:
                        paper.commit_reviewed = head          # nothing to compare with yet
                    elif head != paper.last_commit:
                        paper.digest_pending = True
                    counted = (paper.repository, paper.commit_reviewed, head)
                    if head != paper.last_commit or counted in counts:
                        paper.commits_since = counts.get(counted)
                    paper.last_commit = head
                reminder = self._reminder(paper, now)         # before the offer: it wins the day
                if reminder:
                    due.append(reminder)
            due += self._digests(now)
            # The papers that have their message of the day in this very round.
            taken = {(d.platform, d.channel, d.thread) for d in due if d.kind == REMINDER}
            taken |= {(d.platform, d.channel, thread) for d in due if d.kind == DIGEST for thread, _ in d.mark[1]}
            for paper in self._papers.values():
                if (paper.commit_reviewed and paper.last_commit and paper.last_commit != paper.commit_reviewed
                        and not paper.offer_outstanding and paper.last_message_day != today
                        and paper.key not in taken):
                    text = OFFER_TEXT.format(name=paper.name, date=day_text(datetime.fromisoformat(paper.reviewed_at)))
                    due.append(Due(paper.platform, paper.channel, paper.thread, OFFER, text,
                                   mark=(paper.reviewed_at,)))
            if self._snapshot() != before:
                self._save()
        return due

    # ---------- inside ----------

    @staticmethod
    def _expired(paper: _Paper, now: datetime) -> bool:
        return now - datetime.fromisoformat(paper.reviewed_at) >= timedelta(days=WATCH_DAYS)

    def _channel(self, platform: str, channel: str) -> dict:
        """What is kept about a channel, made on first use."""
        seen = self._channels.get(f"{platform}/{channel}")
        if not isinstance(seen, dict):
            seen = self._channels[f"{platform}/{channel}"] = {}
        return seen

    def _reminder(self, paper: _Paper, now: datetime) -> Due | None:
        """The reminder this paper is due at `now`; None when none is. It is marked as sent by
        `confirm`. One found LATE is marked here and not sent; one held back by the day's
        message stays due."""
        if not paper.deadline:
            return None
        deadline, today = date.fromisoformat(paper.deadline), now.date()
        for days in REMINDER_DAYS:
            due_at = _reminder_due(deadline, days, now)
            if days in paper.reminders_sent or now < due_at:
                continue
            if now - due_at >= LATE:
                paper.reminders_sent = paper.reminders_sent + [days]
                continue
            if paper.last_message_day == today.isoformat():
                continue
            reviewed = day_text(datetime.fromisoformat(paper.reviewed_at))
            left = _plural((deadline - today).days, "day")
            said = [f"`{paper.name}` is due in {left}, on {full_day_text(deadline)}."]
            changed = None
            if paper.commit_reviewed and paper.last_commit:
                changed = paper.last_commit != paper.commit_reviewed
            if paper.major_issues is not None:
                found = f"My review of {reviewed} found {_plural(paper.major_issues, 'major issue')}"
                if changed is None:
                    said.append(found + ".")
                elif changed:
                    said.append(found + ", and the repo has changed since then, so some of that may already be fixed.")
                else:
                    said.append(found + ", and the repo has not changed since then.")
            elif changed is not None:
                said.append(f"The repo {'has changed' if changed else 'has not changed'} since my review of {reviewed}.")
            said.append('Reply "re-review" to me in this thread if you want a fresh pass before you submit.')
            return Due(paper.platform, paper.channel, paper.thread, REMINDER, " ".join(said),
                       mark=(paper.deadline, days))
        return None

    def _digests(self, now: datetime) -> list[Due]:
        """The digest of each channel that is due at `now`. The week is marked done for the
        channel here when there is nothing to send (no paper changed, or the digest is LATE), and
        by `confirm` when there is. A paper reviewed after the digest's time waits for the next one."""
        due_at = datetime.combine(now.date() - timedelta(days=(now.weekday() - DIGEST_WEEKDAY) % 7),
                                  time(DUE_HOUR), now.tzinfo)
        if now < due_at:
            due_at -= timedelta(days=7)
        week, today = due_at.date().isoformat(), now.date()
        places: dict[tuple[str, str], list[_Paper]] = {}
        for paper in self._papers.values():
            places.setdefault((paper.platform, paper.channel), []).append(paper)
        due = []
        for (platform, channel), papers in places.items():
            seen = self._channel(platform, channel)
            if seen.get("digest_done") == week:
                continue
            listed = [p for p in papers if p.digest_pending and datetime.fromisoformat(p.reviewed_at) < due_at]
            if now - due_at >= LATE or not listed:
                seen["digest_done"] = week
                continue
            lines = ["Monday digest. Here is where the watched papers in this channel stand:"]
            for paper in listed:
                entry = [f"reviewed {day_text(datetime.fromisoformat(paper.reviewed_at))}"]
                if paper.major_issues is not None:
                    entry[0] += f", {_plural(paper.major_issues, 'major issue')}"
                if paper.commit_reviewed and paper.last_commit:
                    if paper.last_commit == paper.commit_reviewed:
                        entry.append("no commits since")
                    elif paper.commits_since:
                        entry.append(f"{_plural(paper.commits_since, 'commit')} since")
                    else:
                        entry.append("new commits since")
                if paper.deadline and date.fromisoformat(paper.deadline) >= today:
                    entry.append(f"deadline {day_text(date.fromisoformat(paper.deadline))}")
                entry.append(f"review: {paper.link}")
                lines.append(f"- `{paper.name}`: " + "; ".join(entry))
            due.append(Due(platform, channel, "", DIGEST, "\n".join(lines),
                           mark=(week, tuple((p.thread, p.reviewed_at) for p in listed))))
        return due

    def _count(self, repository: str, base: str, head: str) -> int | None:
        """How many commits lie between two commits, or None when it cannot be told. Never raises."""
        try:
            count = self._commits_since(repository, base, head)
            if not isinstance(count, int) or isinstance(count, bool) or count < 1:
                raise ValueError(f"not a count: {count!r}")
        except Exception as e:
            if ("count", repository) not in self._failing:
                self._failing.add(("count", repository))
                self._log(f"could not count the new commits of {repository} (the digest will not give a number): "
                          f"{type(e).__name__}: {e}"[:300])
            return None
        self._failing.discard(("count", repository))
        return count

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
        return json.dumps([[asdict(p) for p in self._papers.values()], self._channels], sort_keys=True)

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
