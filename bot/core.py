"""Chat-platform-independent part of the bot: who may ask, the review queue, cleanup.

An adapter (discord_bot.py, teams_bot.py, slack_bot.py) downloads the attachment into a
folder from `new_inbox()`, then calls `ReviewQueue.submit()`. The queue runs one
job at a time, whatever its task (a review, a summary, ...: backend/tasks.py), so a burst
of requests doesn't burn through the subscription, and deletes the inbox folder once the
job is done or fails. A caller that wants to show where a job stands gives `submit()` a
state callback; one that wants progress updates while the task runs gives it a progress
callback, which gets the texts to post, already limited (bot/progress.py). `standing()` says
where a requester's job stands, for a requester who asks: running (since when, and the last
stage it reached) or waiting (behind how many).
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import stat
import sys
import tempfile
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Awaitable, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
import failures  # noqa: E402
import progress  # noqa: E402
import stages  # noqa: E402
import tasks  # noqa: E402
from review import ACCEPTED, WORK_ROOT, ReviewResult, run_review, sweep_work_root  # noqa: E402
from sources import (OVERLEAF_HELP, AccessNeeded, SourceError, download_github, fetch_github,  # noqa: E402,F401
                     fetched_commit, find_github_link, has_overleaf_link, without_github_link)
from stages import Stage  # noqa: E402

# Re-exported so the front ends only import this module.
__all__ = ["ACCEPTED", "OVERLEAF_HELP", "AccessNeeded", "ReviewResult", "SourceError", "Stage", "Standing",
           "download_github", "fetch_github", "fetched_commit", "find_github_link", "has_overleaf_link", "run_review",
           "stages", "sweep_work_root", "tasks", "without_github_link"]

MAX_FILE_BYTES = 20 * 1024 * 1024
# What a requester says once the bot account has been invited: the only words that retry a
# repository link that is waiting on an invitation. Every front end uses this one list.
DONE_WORDS = re.compile(r"\b(done|invited|added you|try again)\b", re.IGNORECASE)

# (paper, task=, note=, previous_review=) and, only for a job with a progress callback, on_stage=:
# a callable the review function gives each stages.Stage the run reaches.
ReviewFn = Callable[..., Awaitable[ReviewResult]]
ReplyFn = Callable[[ReviewResult], Awaitable[None]]

# The states of a request, reported to a state callback in the order they can occur. A front
# end's handler reports the first two: RECEIVED when it sees that a message asks for a task, and
# DROPPED if the request then ends without a job (an access request, a paper that could not be
# fetched, a refusal by the queue). The queue reports the rest for a job it took: QUEUED only if
# another job is ahead, then STARTED, then FINISHED or FAILED.
RECEIVED = "received"      # the message is a task request
DROPPED = "dropped"        # the request ended without a job
QUEUED = "queued"          # the job waits behind another job
STARTED = "started"        # its task is running
FINISHED = "finished"      # its result was posted
FAILED = "failed"          # the task failed or stopped early, or its result could not be posted
# Called from the event loop and never awaited, so it must return at once: a front end that
# has to call its chat platform starts that as its own asyncio task.
StateFn = Callable[[str], None]
# Gets the text of each progress update of a job, under the same rule: never awaited.
ProgressFn = progress.ProgressFn


def report(on_state: StateFn | None, state: str) -> None:
    """Tell a state callback, if there is one. It must never stop a request or a job."""
    if on_state is None:
        return
    try:
        on_state(state)
    except Exception as e:
        print(f"state callback failed at {state!r}: {e!r}", file=sys.stderr)


LOG_CHARS = 300     # of one log line


def log(line: str) -> None:
    """Print one log line that may carry text from outside: what a chat platform or GitHub
    answered, an exception's message, a name. The line is cut to LOG_CHARS, and a character the
    console cannot encode (an arrow, on Windows with the output piped to a file) is written as
    its escape. Never raises: a log line must not cost a requester the reply."""
    try:
        encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
        print(line[:LOG_CHARS].encode(encoding, "backslashreplace").decode(encoding, "replace"))
    except Exception:
        pass


def log_once(logged: set, key: object, line: str) -> None:
    """`log` the line unless one was logged for key before; logged is the caller's set of such
    keys (the channels where a reaction was refused, ...)."""
    if key not in logged:
        logged.add(key)
        log(line)


def id_set(env_name: str) -> set[str]:
    """Comma-separated IDs from an env var; empty set if unset."""
    return {x.strip() for x in os.environ.get(env_name, "").split(",") if x.strip()}


def is_on(env_name: str | None) -> bool:
    """True if the setting is switched on: 1, true, yes or on. Unset, empty or anything else is off."""
    return bool(env_name) and os.environ.get(env_name, "").strip().lower() in ("1", "true", "yes", "on")


def check_file(filename: str, size: int) -> str | None:
    """Return a reason to refuse the file, or None if it is acceptable."""
    if Path(filename).suffix.lower() not in ACCEPTED:
        return f"I can review {', '.join(sorted(ACCEPTED))} files; `{filename}` isn't one."
    if size > MAX_FILE_BYTES:
        return f"`{filename}` is over {MAX_FILE_BYTES // (1024 * 1024)} MB."
    return None


def new_inbox() -> Path:
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="inbox-", dir=WORK_ROOT))


def _rmtree(path: Path) -> None:
    def onexc(func, p, exc):
        os.chmod(p, stat.S_IWRITE)
        func(p)
    if path.exists():
        shutil.rmtree(path, onexc=onexc)


class QueueFull(Exception):
    pass


class AlreadyQueued(Exception):
    pass


@dataclass
class Job:
    requester: str          # platform user ID
    paper: Path             # inside a folder from new_inbox()
    reply: ReplyFn
    note: str | None = None             # e.g. "focus on the method section"
    previous_review: str | None = None  # set for a re-review
    task: str = tasks.DEFAULT           # a name from tasks.NAMES
    on_state: StateFn | None = None     # set by ReviewQueue.submit
    on_progress: ProgressFn | None = None   # set by ReviewQueue.submit
    label: str | None = None            # the paper as the requester knows it: a file name, "owner/repo"


@dataclass(frozen=True)
class Standing:
    """Where a requester's job stands in the review queue (`ReviewQueue.standing`)."""
    task: str                    # a name from tasks.NAMES
    label: str                   # the paper as the requester knows it
    running: bool                # its task is running; False while it waits
    ahead: int = 0               # waiting: the jobs before it, the running one included
    seconds: float = 0.0         # running: since its task started
    stage: Stage | None = None   # running: the last stage reached, where the job has progress updates


@dataclass
class ReviewQueue:
    review_fn: ReviewFn = run_review
    maxsize: int = 5
    clock: progress.ClockFn = time.monotonic      # with `later`, what the limits on progress updates
    later: progress.LaterFn | None = None         # are timed by; None = the event loop's call_later
    _queue: asyncio.Queue = field(init=False)
    _pending: set[str] = field(default_factory=set, init=False)
    _jobs: list[Job] = field(default_factory=list, init=False)     # taken and not yet ended, in order
    _running: Job | None = field(default=None, init=False)
    _started: float = field(default=0.0, init=False)               # when the running job's task began
    _stage: Stage | None = field(default=None, init=False)         # the last stage it reached

    def __post_init__(self) -> None:
        self._queue = asyncio.Queue(maxsize=self.maxsize)

    def submit(self, job: Job, on_state: StateFn | None = None, on_progress: ProgressFn | None = None) -> int:
        """Queue a job; return how many reviews are ahead of it. on_state, if given, is called
        with each state the job reaches (QUEUED if another job is ahead, STARTED, ...); a job that
        is refused here reports nothing. on_progress, if given, is called with the text of each
        progress update while the job's task runs: one per stage the task reaches, within the
        limits of bot/progress.py, and none once the task has ended."""
        if job.requester in self._pending:
            _rmtree(job.paper.parent)
            raise AlreadyQueued
        try:
            self._queue.put_nowait(job)
        except asyncio.QueueFull:
            _rmtree(job.paper.parent)
            raise QueueFull from None
        behind_another = bool(self._pending)    # a job is running or waiting
        self._pending.add(job.requester)
        self._jobs.append(job)
        job.on_state, job.on_progress = on_state, on_progress
        if behind_another:
            report(on_state, QUEUED)
        return self._queue.qsize() - 1          # as before: the running job is not counted

    def standing(self, requester: str) -> Standing | None:
        """Where the job of this requester stands; None when they have none running or waiting.
        A requester has one job at most."""
        for ahead, job in enumerate(self._jobs):
            if job.requester != requester:
                continue
            label = job.label or job.paper.name
            if job is self._running:
                return Standing(job.task, label, running=True, seconds=self.clock() - self._started,
                                stage=self._stage)
            return Standing(job.task, label, running=False, ahead=ahead)
        return None

    def _reached(self, stage: Stage, limiter: progress.Limiter) -> None:
        self._stage = stage         # kept whether or not the limiter makes a progress update of it
        limiter(stage)

    async def worker(self) -> None:
        while True:
            job: Job = await self._queue.get()
            posted_ok = False
            self._running, self._started, self._stage = job, self.clock(), None
            report(job.on_state, STARTED)
            staged, limiter = {}, None
            if job.on_progress is not None:     # only then is the review function asked for stages
                limiter = progress.Limiter(job.on_progress, job.task, clock=self.clock, later=self.later)
                staged = {"on_stage": lambda stage, limiter=limiter: self._reached(stage, limiter)}
            try:
                try:
                    result = await self.review_fn(job.paper, task=job.task, note=job.note,
                                                  previous_review=job.previous_review, **staged)
                except Exception as e:  # report, keep the worker alive
                    result = ReviewResult(failures.told(failures.OTHER, tasks.get(job.task).noun, False),
                                          None, 0, True, "exception", detail=f"{type(e).__name__}: {e}")
                finally:
                    if limiter is not None:
                        limiter.close()         # no progress update after the task has ended
                result = replace(result, task=job.task)   # the reply names the task that was asked for
                if result.is_error:     # the requester reads plain words; why is for the owner
                    log(f"{tasks.get(job.task).noun} of {job.label or job.paper.name} failed: "
                        f"{result.detail or result.subtype}")
                await job.reply(result)
                posted_ok = not result.is_error
            except Exception as e:
                print(f"reply failed: {e!r}", file=sys.stderr)
            finally:
                _rmtree(job.paper.parent)   # the paper is never kept
                self._pending.discard(job.requester)
                self._jobs.remove(job)
                self._running = None
                report(job.on_state, FINISHED if posted_ok else FAILED)
                self._queue.task_done()
