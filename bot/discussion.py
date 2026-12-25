"""One discussion reply at a time, outside the review queue, and what the front ends share for it.

A discussion reply (backend/discuss.py) is short, so it does not wait behind a review: a
requester gets an answer while another requester's review runs. `Discussions` holds the lock
that keeps it to one reply at a time, so this computer never runs more than one task and one
discussion reply. A second reply waits for the first; nothing is queued, counted or refused.

A front end (bot/slack_logic.py, bot/discord_bot.py) reads the conversation and gives it here as
`Turn`s; `chat_text` turns a table in a reply into plain lines, since no chat app here draws
one; `transcript` makes the text the backend takes, within a size that keeps the latest
result and the most recent messages; `BOT`, `attached` and `result_text` are the wording both use
for a turn. `Discussions.answer` gets the paper into a fresh inbox
through a callable of the front end, has the reply written and deletes the inbox, whether the
reply succeeded or not; a paper that cannot be fetched means a reply from the conversation
alone, never an access request. It returns the text to post, `SORRY` when the reply failed, and
never raises. A reply the backend could not finish comes back in plain words (backend/failures.py);
why goes to the log. `chunks` splits a long reply at the platform's limit. A discussion reply gets no
reaction, no first reply and no progress updates.
"""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path
from typing import Awaitable, Callable, Sequence

import context

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
import core  # noqa: E402
from discuss import MAX_CONVERSATION_CHARS, DiscussionReply, run_discussion  # noqa: E402

__all__ = ["BOT", "conversation_chars", "left_out", "told", "MAX_CONVERSATION_CHARS", "SORRY", "DiscussFn", "DiscussionReply",
           "Discussions", "PaperFn", "Turn", "attached", "chat_text", "chunks", "result_text", "run_discussion",
           "transcript"]

DiscussFn = Callable[..., Awaitable[DiscussionReply]]
# (a fresh inbox folder) -> the paper inside it, or None when the conversation has none. It may
# raise: the reply is then written from the conversation alone.
PaperFn = Callable[[Path], Awaitable[Path | None]]

SORRY = "I couldn't write a reply just now. Ask me again in a moment."
LEFT_OUT = "(earlier messages are left out)"
CUT = " (cut)"


Turn = context.Turn             # one message of a conversation; result: a result the bot posted
BOT = context.BOT               # the speaker of the bot's own turns


def conversation_chars() -> int:
    """How much of a conversation a discussion reply is given, in characters, the text of result
    files included: its share (DISCUSSION_CONTEXT_TOKENS) within the cap and what the main model
    takes, and never more than the backend keeps."""
    return min(context.main_tokens() * context.CHARS_PER_TOKEN, MAX_CONVERSATION_CHARS)


def attached(name: str) -> str:
    """What a file a member attached adds to their turn: its name, never its contents."""
    return f"[attached: {name}]"


def result_text(name: str, data: bytes | None, when: str = "") -> str:
    """What a result file of the bot adds to its turn: the file's text when the front end read
    it (data), else only its name and, when the front end knows it, the day it was posted."""
    if data:
        return "\n" + data.decode("utf-8", errors="replace").strip()
    return f"[result file {name}, posted {when}]" if when else f"[result file {name}]"


def _entry(turn: Turn, room: int) -> str:
    entry = f"{turn.speaker}: {turn.text.strip()}"
    return entry if len(entry) <= room else entry[:max(0, room - len(CUT))].rstrip() + CUT


def _kept(turns: Sequence[Turn], limit: int) -> dict[int, str]:
    """Which turns a transcript of at most limit characters holds, as their entries: all of them
    when they fit; else the message to answer, the latest result and as many of the most recent
    other messages as fit, each cut when it is very long. An older result is then given with its
    file named, not read (`Turn.short`)."""
    if not turns:
        return {}
    if sum(len(_entry(t, limit)) + 2 for t in turns) - 2 <= limit:
        return {i: _entry(t, limit) for i, t in enumerate(turns)}
    last = len(turns) - 1
    kept = {last: _entry(turns[last], limit // 4)}
    latest = next((i for i in range(last - 1, -1, -1) if turns[i].result), None)
    if latest is not None:
        kept[latest] = _entry(turns[latest], limit * 6 // 10)
    room = limit - len(LEFT_OUT) - sum(len(e) + 2 for e in kept.values())
    for i in range(last - 1, -1, -1):
        if i == latest:
            continue
        older = turns[i]
        if older.result and older.short is not None:
            older = Turn(older.speaker, older.short, True)
        entry = _entry(older, limit // 8)
        if len(entry) + 2 > room:
            break
        kept[i], room = entry, room - len(entry) - 2
    return kept


def left_out(turns: Sequence[Turn], limit: int | None = None) -> list[Turn]:
    """The turns a transcript of the conversation does not hold, oldest first: what a summary
    of the earlier conversation is written from."""
    kept = _kept(turns, conversation_chars() if limit is None else limit)
    return [t for i, t in enumerate(turns) if i not in kept]


def transcript(turns: Sequence[Turn], limit: int | None = None, summary: str = "") -> str:
    """The conversation as the backend takes it: who said what, oldest first, the message to
    answer last. One longer than limit (`conversation_chars` when none is given) keeps the message
    to answer, the latest result and as many of the most recent other messages as fit, each cut
    when it is very long; an older result only names its file. What was left out is then replaced by summary, marked as a summary of
    the earlier conversation, or, without one, by a line that says messages are left out."""
    limit = conversation_chars() if limit is None else limit
    kept = _kept(turns, limit)
    entries = [kept[i] for i in sorted(kept)]
    if len(kept) == len(turns):
        return "\n\n".join(entries)[:limit]
    if summary.strip():
        return context.with_summary(summary[:max(0, limit // 10)], "\n\n".join(entries))
    return "\n\n".join([LEFT_OUT, *entries])


async def told(turns: Sequence[Turn], summaries: context.Summaries | None = None, where: str | None = None) -> str:
    """`transcript` for a discussion reply, with the summary of what it leaves out when the
    conversation is longer than the reply may be given: the one kept for the place `where`,
    brought up to date, or none when it is not there in time."""
    older = left_out(turns)
    summary = await summaries.of(where, older) if older and summaries is not None else ""
    return transcript(turns, summary=summary)


_ROW = re.compile(r"^\s*\|.*\|\s*$")
_RULE = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")
_NUMBER = re.compile(r"^[\d.,%+\-\u00b1\u2212 ]+$")


def _cells(row: str) -> list[str]:
    return [cell.strip() for cell in row.strip().strip("|").split("|")]


def chat_text(text: str) -> str:
    """A reply as a chat app can show it. Neither Discord nor Slack draws a Markdown table, so
    each table becomes one plain line per row: "AG News: LoRA 93.9, SparseAdapt 93.7". The
    first column names the row unless it holds numbers. Text inside a code block is left alone."""
    lines, out, i, fenced = text.split("\n"), [], 0, False
    while i < len(lines):
        line = lines[i]
        if line.lstrip().startswith("```"):
            fenced = not fenced
        is_table = (not fenced and _ROW.match(line) and i + 1 < len(lines) and "|" in lines[i + 1]
                    and _RULE.match(lines[i + 1]))
        if not is_table:
            out.append(line)
            i += 1
            continue
        head, rows, i = _cells(line), [], i + 2
        while i < len(lines) and _ROW.match(lines[i]):
            rows.append(_cells(lines[i]))
            i += 1
        named = not head[0] or not any(_NUMBER.match(row[0]) for row in rows if row and row[0])
        for row in rows:
            cells = [" ".join(pair).strip() for pair in zip(head[named:], row[named:]) if pair[1]]
            out.append((f"{row[0]}: " if named and row[0] else "") + ", ".join(cells))
    return "\n".join(out)


def chunks(text: str, limit: int) -> list[str]:
    """A reply as the messages it is posted in: one when it fits in limit characters, else split
    at a line end, at a space when a line is too long, and inside a word only when it must."""
    text, parts = text.strip(), []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit + 1)
        if cut <= 0:
            cut = text.rfind(" ", 0, limit + 1)
        part, text = (text[:cut], text[cut + 1:]) if cut > 0 else (text[:limit], text[limit:])
        if part.strip():
            parts.append(part)
    return parts + [text] if text.strip() else parts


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

    async def answer(self, conversation: str, get_paper: PaperFn | None = None) -> str:
        """The text to post in reply to the last message of the conversation. get_paper puts the
        paper the conversation is about into the inbox it is given; the inbox is deleted when the
        reply is written or has failed. Without get_paper, or when it finds nothing or raises (no
        access to the repository, a failed download), the reply comes from the conversation alone
        and says so. Never raises: a reply that failed is SORRY."""
        inbox = None
        try:
            paper = None
            if get_paper is not None:
                inbox = core.new_inbox()
                try:
                    paper = await get_paper(inbox)
                except Exception as e:
                    core.log(f"no paper for a discussion reply: {type(e).__name__}: {e}")
            reply = await self.reply(conversation, paper)
            if reply.is_error:               # the requester reads plain words; why is for the owner
                core.log(f"discussion reply failed: {reply.detail or reply.subtype}")
            return chat_text(reply.text).strip() or SORRY
        except Exception as e:
            core.log(f"discussion reply failed: {type(e).__name__}: {e}")
            return SORRY
        finally:
            if inbox is not None:
                core.discard(inbox)              # the paper is never kept; never raises
