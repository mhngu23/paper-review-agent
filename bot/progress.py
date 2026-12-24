"""Progress updates: what the bot says while a task runs, and how often.

A run reports each stage it reaches (backend/stages.py). `message` turns a stage into the
progress update a requester reads. `Limiter` stands between one run and the front end and
holds the limits, which live here and nowhere else: nothing in the first QUIET_SECONDS of a
run, so a short task stays one first reply and one result, then at most MAX_UPDATES per task.
A task that is still at an early stage when the quiet period ends says so then. The review
queue (bot/core.py) puts a Limiter around every job that has a progress callback; the front
end only posts the text it is given, in order, which `serial_poster` does for it.
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path
from typing import Awaitable, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
import stages  # noqa: E402

QUIET_SECONDS = 60     # no progress update this early in a run
MAX_UPDATES = 4        # progress updates per task, at most

# (the progress update's text). Called from the event loop and never awaited, so it must return
# at once: a front end that has to call its chat platform starts that as its own asyncio task.
ProgressFn = Callable[[str], None]
ClockFn = Callable[[], float]                              # seconds, like time.monotonic
# (seconds from now, what to call then) -> something with .cancel(), like loop.call_later
LaterFn = Callable[[float, Callable[[], None]], object]


def serial_poster(send: Callable[[str], Awaitable[object]], refused: Callable[[Exception], None]
                  ) -> tuple[ProgressFn, Callable[[], Awaitable[None]]]:
    """What a front end needs to post progress updates in the order they were given: (the
    progress callback, a call that waits until every update given so far has been posted or
    refused). The callback returns at once and send(text) posts one update; they go out one
    after the other. When send raises, refused gets the exception and the task goes on: a
    progress update is never worth a task."""
    posting: list[asyncio.Task] = []

    async def post(text: str, after: asyncio.Task | None) -> None:
        if after is not None:
            await after
        try:
            await send(text)
        except Exception as e:
            refused(e)

    def on_progress(text: str) -> None:
        posting.append(asyncio.ensure_future(post(text, posting[-1] if posting else None)))

    async def posted() -> None:
        if posting:
            await asyncio.wait(posting)

    return on_progress, posted


def message(stage: stages.Stage, task: str) -> str:
    """The progress update for a stage of a task: "Now checking 74 references."."""
    return f"Now {stages.describe(stage, task)}."


class Limiter:
    """The stage callback of one run. Create it when the run starts, give it to the review
    function, and `close` it when the run ends, before the result is posted: nothing is said
    after that. It never raises, whatever the front end's callback does."""

    def __init__(self, post: ProgressFn, task: str, *, clock: ClockFn = time.monotonic,
                 later: LaterFn | None = None) -> None:
        self._post, self._task, self._clock, self._later = post, task, clock, later
        self._started = clock()
        self._sent = 0
        self._held: stages.Stage | None = None    # the latest stage reached in the quiet period
        self._timer = None                        # set while a held stage waits for the period to end
        self._closed = False

    def __call__(self, stage: stages.Stage) -> None:
        try:
            if self._closed:
                return
            left = QUIET_SECONDS - (self._clock() - self._started)
            if left <= 0:
                self._held = None                 # a newer stage replaces one still waiting
                self._send(stage)
                return
            self._held = stage
            if self._timer is None:
                later = self._later or asyncio.get_running_loop().call_later
                self._timer = later(left, self._quiet_over)
        except Exception as e:
            print(f"progress update failed: {e!r}", file=sys.stderr)

    def _quiet_over(self) -> None:
        stage, self._held, self._timer = self._held, None, None
        if stage is not None and not self._closed:
            self._send(stage)

    def _send(self, stage: stages.Stage) -> None:
        if self._sent >= MAX_UPDATES:
            return
        self._sent += 1
        try:
            self._post(message(stage, self._task))
        except Exception as e:                    # a progress update is never worth a task
            print(f"progress update failed: {e!r}", file=sys.stderr)

    def close(self) -> None:
        self._closed = True
        if self._timer is not None:
            try:
                self._timer.cancel()
            except Exception:
                pass
            self._timer = None
