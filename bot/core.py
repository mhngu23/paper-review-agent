"""Chat-platform-independent part of the bot: who may ask, the review queue, cleanup.

An adapter (discord_bot.py, teams_bot.py, slack_bot.py) downloads the attachment into a
folder from `new_inbox()`, then calls `ReviewQueue.submit()`. The queue runs one
job at a time, whatever its task (a review, a summary, ...: backend/tasks.py), so a burst
of requests doesn't burn through the subscription, and deletes the inbox folder once the
job is done, fails or is stopped. `stop()` takes a waiting job out and ends a running one;
`refocus()` gives a job a new note, starting a running one again on the same copy. A caller that wants to show where a job stands gives `submit()` a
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
__all__ = ["ACCEPTED", "OVERLEAF_HELP", "AccessNeeded", "ReviewResult", "SourceError", "Stage", "Standing", "Stopped",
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
STOPPED = "stopped"        # the job was stopped because its requester asked: nothing is posted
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


_leftover: list[Path] = []      # folders whose delete failed; tried again at each later delete


def discard(folder: Path) -> bool:
    """Delete a folder that holds a paper's copy, and never raise: on Windows a file that is still
    open cannot be deleted, and that must not cost a requester the reply or stop the review queue.
    A folder that could not be deleted is logged and tried again at every later call; one that is
    still there when the bot stops is removed by the sweep at a later start
    (review.sweep_work_root). True if the folder is gone."""
    gone = True
    for path in [*_leftover, folder]:
        try:
            _rmtree(path)
        except Exception as e:
            if path not in _leftover:
                _leftover.append(path)
                log(f"could not delete {path.name} now; it is tried again later: {type(e).__name__}: {e}")
            gone = gone and path != folder
        else:
            if path in _leftover:
                _leftover.remove(path)
    return gone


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
    place: str | None = None            # where it was asked for: the channel or direct message, as the front end names it
    stopped: bool = False               # set by ReviewQueue.stop: it is not run, or its run is ended
    by_other: bool = False              # stopped by someone else (an owner): its requester is told
    again: tuple[str | None, str | None] | None = None    # set by ReviewQueue.refocus: (note, task) to run again with
    ended: asyncio.Event = field(default_factory=asyncio.Event)    # set once the queue is done with it


@dataclass(frozen=True)
class Stopped:
    """A job that `ReviewQueue.stop` stopped."""
    requester: str
    task: str                    # a name from tasks.NAMES
    label: str                   # the paper as the requester knows it
    was_running: bool            # its task was running; False for one that was taken out while it waited
    ended: bool                  # the run has ended and the paper's copy is deleted; False: still shutting down
    place: str | None = None     # where the job was asked for


# What the requester of a job is told when someone else (an owner) stopped it.
STOPPED_BY_OWNER = "The bot's owner stopped this {noun} before it finished, so there is no result."
STOP_WAIT_SECONDS = 20.0     # the longest `stop` waits for a run to end and its copy to be deleted


@dataclass(frozen=True)
class Standing:
    """Where a requester's job stands in the review queue (`ReviewQueue.standing`)."""
    task: str                    # a name from tasks.NAMES
    label: str                   # the paper as the requester knows it
    running: bool                # its task is running; False while it waits
    ahead: int = 0               # waiting: the jobs before it, the running one included
    seconds: float = 0.0         # running: since its task started
    stage: Stage | None = None   # running: the last stage reached, where the job has progress updates
    place: str | None = None     # where the job was asked for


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
        # Unbounded: a stopped job stays in it until the worker passes it, so `submit` counts the
        # waiting jobs itself.
        self._queue = asyncio.Queue()
        self._run: asyncio.Future | None = None    # the running job's task, while it runs

    def _waiting(self) -> list[Job]:
        return [job for job in self._jobs if job is not self._running]

    def submit(self, job: Job, on_state: StateFn | None = None, on_progress: ProgressFn | None = None) -> int:
        """Queue a job; return how many jobs are ahead of it, the running one included. on_state, if given, is called
        with each state the job reaches (QUEUED if another job is ahead, STARTED, ...); a job that
        is refused here reports nothing. on_progress, if given, is called with the text of each
        progress update while the job's task runs: one per stage the task reaches, within the
        limits of bot/progress.py, and none once the task has ended."""
        if job.requester in self._pending:
            discard(job.paper.parent)
            raise AlreadyQueued
        if len(self._waiting()) >= self.maxsize:
            discard(job.paper.parent)
            raise QueueFull
        self._queue.put_nowait(job)
        behind_another = bool(self._pending)    # a job is running or waiting
        self._pending.add(job.requester)
        self._jobs.append(job)
        job.on_state, job.on_progress = on_state, on_progress
        if behind_another:
            report(on_state, QUEUED)
        return len(self._jobs) - 1              # every job before it, the running one too

    def has_jobs(self) -> bool:
        """True while any job runs or waits, whoever asked for it."""
        return bool(self._jobs)

    async def stop(self, requester: str | None, *, everything: bool = False, by_other: bool = False,
                   place: str | None = None, wait: float = STOP_WAIT_SECONDS) -> list[Stopped]:
        """Stop jobs for real and say which. requester: whose job (a requester has one at most);
        None, for an owner, means every job that was asked for in `place`, or with everything
        every job (with neither: the job that is running). A job
        that waits is taken out: it never runs, and its paper's copy is deleted here. A running
        job's task is ended (its asyncio task is cancelled, which ends the agent run), nothing of
        it is posted, and the worker deletes the copy; this call waits up to `wait` seconds for
        that and says in `Stopped.ended` whether it was in time. A job whose task has ended and
        whose result is being posted is not stopped. by_other: someone else than the requester
        asked, so the requester is told through the job's own reply. Never claims a stop that did
        not happen: the list holds only what was stopped."""
        if requester is not None:
            chosen = [job for job in self._jobs if job.requester == requester]
        elif everything:
            chosen = list(self._jobs)
        elif place is not None:
            chosen = [job for job in self._jobs if job.place == place]
        else:
            chosen = [job for job in self._jobs if job is self._running]
        stopped, running = [], None
        for job in chosen:
            if job.stopped:
                continue
            label = job.label or job.paper.name
            if job is self._running:
                if self._run is None or self._run.done():     # its result is being posted: too late
                    continue
                job.stopped, job.by_other, job.again = True, by_other, None
                self._run.cancel()
                running = job
                stopped.append(Stopped(job.requester, job.task, label, True, False, job.place))
                continue
            # The bookkeeping first: whatever fails after it, the requester is free to ask again.
            job.stopped, job.by_other = True, by_other
            self._pending.discard(job.requester)
            self._jobs.remove(job)
            job.ended.set()
            discard(job.paper.parent)                         # the paper is never kept
            if by_other:
                await self._tell_stopped(job)
            report(job.on_state, FAILED if by_other else STOPPED)
            stopped.append(Stopped(job.requester, job.task, label, False, True, job.place))
        if running is not None:
            try:
                await asyncio.wait_for(running.ended.wait(), wait)
            except TimeoutError:
                pass
            stopped = [replace(s, ended=running.ended.is_set()) if s.was_running else s for s in stopped]
        return stopped

    async def _tell_stopped(self, job: Job) -> None:
        """Tell the requester of a job that someone else stopped it, as a failed result."""
        try:
            await job.reply(ReviewResult(STOPPED_BY_OWNER.format(noun=tasks.get(job.task).noun), None, 0, True,
                                         "stopped", job.task))
        except Exception as e:
            print(f"reply failed: {e!r}", file=sys.stderr)

    def refocus(self, requester: str, note: str | None, task: str | None = None) -> Standing | None:
        """Give the requester's job a new note (and task, when one is named) and say where it
        stands; None when they have no job that can still take it. A job that waits simply runs
        with the new note when its turn comes. A running job's task is ended and started again at
        once on the same copy of the paper, as the running job: it keeps its place."""
        for ahead, job in enumerate(self._jobs):
            if job.requester != requester or job.stopped:
                continue
            label = job.label or job.paper.name
            if job is not self._running:
                job.note, job.task = note, task or job.task
                return Standing(job.task, label, running=False, ahead=ahead, place=job.place)
            if self._run is None or self._run.done():
                return None
            job.again = (note, task)
            self._run.cancel()
            return Standing(task or job.task, label, running=True, place=job.place)
        return None

    def standing(self, requester: str) -> Standing | None:
        """Where the job of this requester stands; None when they have none running or waiting.
        A requester has one job at most."""
        for ahead, job in enumerate(self._jobs):
            if job.requester != requester:
                continue
            label = job.label or job.paper.name
            if job is self._running:
                return Standing(job.task, label, running=True, seconds=self.clock() - self._started,
                                stage=self._stage, place=job.place)
            return Standing(job.task, label, running=False, ahead=ahead, place=job.place)
        return None

    def _reached(self, stage: Stage, limiter: progress.Limiter) -> None:
        self._stage = stage         # kept whether or not the limiter makes a progress update of it
        limiter(stage)

    async def _run_once(self, job: Job) -> ReviewResult | None:
        """Run the job's task once. None when the run was ended from outside (`stop`, `refocus`).
        The worker goes by the job's own flags, not by this: a run that was told to end may still
        come back with a result."""
        self._started, self._stage = self.clock(), None
        staged, limiter = {}, None
        if job.on_progress is not None:     # only then is the review function asked for stages
            limiter = progress.Limiter(job.on_progress, job.task, clock=self.clock, later=self.later)
            staged = {"on_stage": lambda stage, limiter=limiter: self._reached(stage, limiter)}
        # Its own asyncio task, so that it can be ended alone; started eagerly, so it begins at
        # the same moment as when the worker awaited the review function itself.
        self._run = asyncio.Task(self.review_fn(job.paper, task=job.task, note=job.note,
                                                previous_review=job.previous_review, **staged),
                                 loop=asyncio.get_running_loop(), eager_start=True)
        try:
            return await self._run
        except asyncio.CancelledError:
            if not (job.stopped or job.again):      # the worker itself is being stopped
                self._run.cancel()
                raise
            return None
        except Exception as e:  # report, keep the worker alive
            return ReviewResult(failures.told(failures.OTHER, tasks.get(job.task).noun, False),
                                None, 0, True, "exception", detail=f"{type(e).__name__}: {e}")
        finally:
            if limiter is not None:
                limiter.close()         # no progress update after the task has ended
            if not self._run.done():    # ended from outside while it was being awaited
                self._run.cancel()

    async def worker(self) -> None:
        """Run the jobs one at a time, for as long as the bot runs. Nothing a job, a callback or a
        delete does may end this loop: it is the only one, and a requester whose job was never
        taken off the books could not ask again."""
        while True:
            job: Job = await self._queue.get()
            if job.stopped:             # taken out while it waited: `stop` has dealt with it
                self._queue.task_done()
                continue
            posted_ok = False
            self._running = job
            report(job.on_state, STARTED)
            try:
                result = await self._run_once(job)
                # What was asked of the job decides, not what the ended run returned: a run that
                # was told to end may come back with a result of its own instead of ending.
                while job.again and not job.stopped:    # a new note: run it again
                    (job.note, task), job.again = job.again, None
                    job.task = task or job.task
                    result = await self._run_once(job)
                if job.stopped or result is None:       # stopped: nothing of it is posted
                    if job.by_other:
                        await self._tell_stopped(job)
                else:
                    result = replace(result, task=job.task)   # the reply names the task that was asked for
                    if result.is_error:     # the requester reads plain words; why is for the owner
                        log(f"{tasks.get(job.task).noun} of {job.label or job.paper.name} failed: "
                            f"{result.detail or result.subtype}")
                    await job.reply(result)
                    posted_ok = not result.is_error
            except Exception as e:
                print(f"reply failed: {e!r}", file=sys.stderr)
            finally:
                # The bookkeeping first, the delete after it, and the delete never raises.
                self._pending.discard(job.requester)
                if job in self._jobs:
                    self._jobs.remove(job)
                self._running = self._run = None
                job.ended.set()
                self._queue.task_done()
                discard(job.paper.parent)   # the paper is never kept
                stopped_by_self = job.stopped and not job.by_other
                report(job.on_state, STOPPED if stopped_by_self else FINISHED if posted_ok else FAILED)
