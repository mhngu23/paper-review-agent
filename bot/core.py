"""Chat-platform-independent part of the bot: who may ask, the review queue, cleanup.

An adapter (discord_bot.py, teams_bot.py, slack_bot.py) downloads the attachment into a
folder from `new_inbox()`, then calls `ReviewQueue.submit()`. The queue runs one
job at a time, whatever its task (a review, a summary, ...: backend/tasks.py), so a burst
of requests doesn't burn through the subscription, and deletes the inbox folder once the
job is done or fails.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import stat
import sys
import tempfile
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Awaitable, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
import tasks  # noqa: E402
from review import ACCEPTED, WORK_ROOT, ReviewResult, run_review, sweep_work_root  # noqa: E402
from sources import (OVERLEAF_HELP, AccessNeeded, SourceError, download_github, fetch_github,  # noqa: E402,F401
                     find_github_link, has_overleaf_link, without_github_link)

# Re-exported so the front ends only import this module.
__all__ = ["ACCEPTED", "OVERLEAF_HELP", "AccessNeeded", "ReviewResult", "SourceError", "download_github",
           "fetch_github", "find_github_link", "has_overleaf_link", "run_review", "sweep_work_root",
           "tasks", "without_github_link"]

MAX_FILE_BYTES = 20 * 1024 * 1024
# What a requester says once the bot account has been invited: the only words that retry a
# repository link that is waiting on an invitation. Every front end uses this one list.
DONE_WORDS = re.compile(r"\b(done|invited|added you|try again)\b", re.IGNORECASE)

ReviewFn = Callable[[Path], Awaitable[ReviewResult]]
ReplyFn = Callable[[ReviewResult], Awaitable[None]]


def id_set(env_name: str) -> set[str]:
    """Comma-separated IDs from an env var; empty set if unset."""
    return {x.strip() for x in os.environ.get(env_name, "").split(",") if x.strip()}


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


@dataclass
class ReviewQueue:
    review_fn: ReviewFn = run_review
    maxsize: int = 5
    _queue: asyncio.Queue = field(init=False)
    _pending: set[str] = field(default_factory=set, init=False)

    def __post_init__(self) -> None:
        self._queue = asyncio.Queue(maxsize=self.maxsize)

    def submit(self, job: Job) -> int:
        """Queue a job; return how many reviews are ahead of it."""
        if job.requester in self._pending:
            _rmtree(job.paper.parent)
            raise AlreadyQueued
        try:
            self._queue.put_nowait(job)
        except asyncio.QueueFull:
            _rmtree(job.paper.parent)
            raise QueueFull from None
        self._pending.add(job.requester)
        return self._queue.qsize() - 1

    async def worker(self) -> None:
        while True:
            job: Job = await self._queue.get()
            try:
                try:
                    result = await self.review_fn(job.paper, task=job.task, note=job.note,
                                                  previous_review=job.previous_review)
                except Exception as e:  # report, keep the worker alive
                    result = ReviewResult(f"The {tasks.get(job.task).noun} failed: {type(e).__name__}: {e}",
                                          None, 0, True, "exception")
                result = replace(result, task=job.task)   # the reply names the task that was asked for
                await job.reply(result)
            except Exception as e:
                print(f"reply failed: {e!r}", file=sys.stderr)
            finally:
                _rmtree(job.paper.parent)   # the paper is never kept
                self._pending.discard(job.requester)
                self._queue.task_done()
