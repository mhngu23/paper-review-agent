"""One discussion reply at a time, outside the review queue.

A discussion reply (backend/discuss.py) is short, so it does not wait behind a review: a
requester gets an answer while another requester's review runs. `Discussions` holds the lock
that keeps it to one reply at a time, so this computer never runs more than one task and one
discussion reply. A second reply waits for the first; nothing is queued, counted or refused.

The front end finds the conversation and the paper, calls `reply`, posts the text and deletes
its copy of the paper. A discussion reply gets no reaction, no first reply and no progress
updates.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Awaitable, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from discuss import DiscussionReply, run_discussion  # noqa: E402

__all__ = ["DiscussFn", "DiscussionReply", "Discussions", "run_discussion"]

DiscussFn = Callable[..., Awaitable[DiscussionReply]]


class Discussions:
    """Writes discussion replies one at a time. discuss_fn is a fake in tests."""

    def __init__(self, discuss_fn: DiscussFn = run_discussion) -> None:
        self.discuss_fn = discuss_fn
        self._lock = asyncio.Lock()

    async def reply(self, conversation: str, paper: Path | None = None) -> DiscussionReply:
        """The reply to the last message of the conversation. paper: a folder or file with the
        paper, which stays the caller's to delete; None when it could not be found or fetched.
        Waits while another reply is being written. Whatever discuss_fn raises is raised here."""
        async with self._lock:
            return await self.discuss_fn(conversation, paper)
