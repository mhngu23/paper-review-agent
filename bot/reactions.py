"""The bot's one state reaction on a requester's message, for the front ends that react
(Slack, Discord).

`state_reaction` gives a state callback (core.StateFn) for one message. A front end's handler
and the review queue call it with the states of the request (core.RECEIVED, ...), and it keeps
one reaction of the bot on that message in step: eyes from the moment the message is seen to
be a task request, the hourglass while its job waits behind another, then a check mark or a
warning. A request that ends without a job (core.DROPPED) loses its reaction, and so does one
whose task its requester stopped (core.STOPPED): nothing came of it, and it did not fail. The front end
supplies its platform's emoji and the two calls that add and remove one.
"""

from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

import core

EYES, HOURGLASS, CHECK, WARNING = "eyes", "hourglass", "check", "warning"
# The reaction shown for each state. A job that starts after waiting gets the eyes back, so
# the hourglass is there only while it waits.
SHOWN = {core.RECEIVED: EYES, core.QUEUED: HOURGLASS, core.STARTED: EYES,
         core.FINISHED: CHECK, core.FAILED: WARNING, core.DROPPED: None, core.STOPPED: None}

ChangeFn = Callable[[str], Awaitable[object]]    # (the platform's emoji) -> adds or removes it; never raises

_changing: set[asyncio.Task] = set()             # changes under way, kept so they are not dropped


def state_reaction(emoji: dict[str, str], add: ChangeFn, remove: ChangeFn) -> core.StateFn:
    """The state callback for one message. emoji maps EYES, HOURGLASS, CHECK and WARNING to the
    platform's emoji; add and remove put one on that message or take it off, and must handle
    a refusal by the platform themselves. The callback returns at once; each change waits for
    the one before it, so the reactions reach the platform in the order of the states."""
    shown: str | None = None                     # the state reaction on the message now
    last: asyncio.Task | None = None

    async def change(wanted: str | None, after: asyncio.Task | None) -> None:
        nonlocal shown
        if after is not None:
            await after
        if wanted == shown:
            return
        if shown:
            await remove(shown)
        if wanted:
            await add(wanted)
        shown = wanted

    def on_state(state: str) -> None:
        nonlocal last
        if state not in SHOWN:
            return
        wanted = SHOWN[state]
        last = asyncio.ensure_future(change(emoji[wanted] if wanted else None, last))
        _changing.add(last)
        last.add_done_callback(_changing.discard)

    return on_state
