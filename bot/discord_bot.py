"""Discord adapter. Run: python bot/discord_bot.py

Triggers (DM, or a message that @mentions the bot in an allowed channel):
- a paper attached (.pdf, .docx, .tex, .zip) or a GitHub repo link. If the bot account
  can't see the repo, the bot sends an access request naming the account to invite;
- "done" / "invited" / "try again" after that invitation, or a *reply* to the access
  request: the bot fetches the earlier link again and reviews it as a normal review;
- a *reply* to an earlier message: the bot reviews the paper in that message. If the
  message replied to is one of the bot's reviews, it re-reviews the original paper and
  says what changed since that review. (A reply that says something and names no task is a
  discussion once that paper has a result: see below);
- "re-review" / "review it again" with nothing attached: the bot finds your latest paper
  in this chat (and its latest review, if any) and reviews it again.
Any other text in the message ("focus on the method section") is passed to the reviewer.
The text also selects the task (core.tasks.choose): a review unless it asks for a summary, a
writing check or a reference check. "summarize" with nothing attached works like "re-review":
the bot finds your latest paper in this chat. Only a review is compared with an earlier
review, and only files named review-*.md are taken for the bot's earlier reviews.

A message that asks for a task carries one state reaction of the bot (bot/reactions.py): eyes as
soon as it is seen to be a task request, the hourglass while the task waits behind another, then
a check mark or a warning; the eyes come off again if no task starts (an access request, a
paper that could not be fetched). A message that brings its own paper gets the eyes before
anything else is looked up. Needs the Add Reactions permission; without it only the
reaction is lost. From the eyes until the first reply is written the bot shows as typing.
Each first reply is timed (replies.start_timing) and one line is printed for it.

Where a task's messages go: the first reply is always a reply to the requester's message. For a
request in a server channel the bot then opens a thread on that message, named after the paper,
and sends the progress updates and the result there. A request made inside a thread uses that
thread; in a DM the progress updates are plain messages and the result a reply. When Discord
refuses the thread (no Create Public Threads permission), the result is a reply in the channel
as before and there are no progress updates. Needs Create Public Threads and Send Messages in
Threads. Because results now sit in threads, the search for an earlier paper and review also
looks in the threads hanging off the requester's messages and, from inside a thread, at the
message the thread hangs off.

Discussion (bot/discussion.py): a message that says something, with no paper, no task word and
none of the re-review words, gets a discussion reply instead of the help text when it is in a
thread or a DM that holds an earlier complete result of the bot, or is a reply to one of the
bot's results, or is a reply in a server channel to a message whose thread holds one (a question
written as a reply to the paper). A plain message in a server channel never is one: it gets the
help text. The conversation is the thread or the last messages of the DM (for a reply to a
result posted in a server channel, the last messages there; for a reply to a message with a
thread, that message and its thread). The bot hands over who said what there
(allowlisted members and itself, its latest results read from their files), fetches the paper
again as a re-review would and deletes it after the reply; a paper it cannot get means a reply
from the conversation alone, never an access request. The reply is a reply to the message, split
when it is long, with typing shown meanwhile; no reaction, no first reply, no progress updates,
and it does not wait behind a review. A failed one is one fixed apology.

Watched papers (bot/watching.py), for a `Handler` that was given a `Watching`: in a channel named
in DISCORD_WATCH_CHANNEL_IDS (a thread belongs to its parent channel) a complete review or
re-review makes its paper a watched paper of the thread the result is in (of the channel, when
no thread could be opened), and the message with the result ends with the line that says so. In
any other server channel the first review result ends, once, with the line that watching
exists. A DM is never watched. "deadline <date>" and "stop watching" are answered with fixed
text, before discussion, with no model call, no typing and no reaction, for any allowlisted
requester and for the owner (who needs no place on the allowlist for these two): in the paper's thread,
or in the channel as a reply to the request or to the bot's message about it. `Handler.tick`,
which the client's timer calls at start and every 6 hours, sends what is due: an offer or a
reminder in the paper's thread, the digest and the one introduction in the channel, and
confirms each one it posted. A message that cannot be sent is logged, the others still go out,
and a later round sends it again (bot/watching.py says for how long). All of these are the bot's own
messages: they start nothing.

A message edited so that it now mentions the bot is handled once, as if it had just been sent
(chat_logic.Edits has the rule). The client reports every edit, also of a message from before the start.

Other bots are ignored, except the test bots listed in DISCORD_TEST_BOT_IDS, which are
treated like any requester (they still have to be on the allowlist).

Needs no privileged intents: Discord delivers message content and attachments for DMs
and for messages that mention the bot, which covers papers sent to the bot. Earlier
messages that didn't mention the bot can't be read without the Message Content intent.

`Handler` has the shape every front end has (bot/chat_logic.py). It does not decide what a
message asks for: it reports what the message shows to the shared rules (bot/discord_logic.py),
and reads history only for what they ask it to look up. Nor does it carry the answer out: the
shared `chat_logic.Handler.carry_out` fetches the repository, queues the job and writes the first
reply with the consent note, as it does for Slack and Teams. What is left here is Discord's own:
reading messages, history and threads, which message is the access request of a waiting link,
replies, reactions, typing, the thread a result goes in and the line it ends with. It only
touches the few message attributes the tests' fakes provide. `ReviewBot` is the thin discord.py
client around it.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Awaitable, Callable

import discord
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chat_logic  # noqa: E402
import core  # noqa: E402
import discord_logic  # noqa: E402
import discussion  # noqa: E402
import progress  # noqa: E402
import reactions  # noqa: E402
import replies  # noqa: E402
import watching  # noqa: E402
from chat_logic import (ACCESS_REQUEST, EARLIER_RESULT, EARLIER_REVIEW, MESSAGE, REVIEW, UNREADABLE,  # noqa: E402
                        WAITING_LINK)
from discord_logic import HISTORY_LIMIT, PLATFORM, Action  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
THREAD_NAME_LIMIT = 100          # Discord's limit on a thread's name
TEXT_LIMIT = 2000                # Discord's limit on a message's text
RESULTS_READ = 3                 # the latest results of a conversation whose files are read for a discussion
WATCH_SETTING = "DISCORD_WATCH_CHANNEL_IDS"   # the channel IDs where watching is on; empty = nowhere
WATCH_PLATFORM = "discord"                    # how this front end's watched papers are marked
HAS_THREAD = 160004              # Discord's error code: "a thread has already been created for this message"
# Discord's emoji for the state reactions.
STATE_REACTIONS = {reactions.EYES: "\N{EYES}", reactions.HOURGLASS: "\N{HOURGLASS WITH FLOWING SAND}",
                   reactions.CHECK: "\N{WHITE HEAVY CHECK MARK}",
                   reactions.WARNING: "\N{WARNING SIGN}\N{VARIATION SELECTOR-16}"}


class Handler:
    """What the bot does with one message. `me` is the bot's own user, set once logged in."""

    def __init__(self, queue: core.ReviewQueue, *, fetch=core.fetch_github,
                 discussions: discussion.Discussions | None = None, watching: watching.Watching | None = None,
                 clock: Callable[[], datetime] | None = None) -> None:
        # Carries out what the shared rules decided, as it does for Slack and Teams: the fetch, the
        # queue, the first reply, the consent note. It holds the queue, the fetch and the allowlist.
        self.shared = chat_logic.Handler(PLATFORM, queue, fetch=fetch)
        self.me = None
        # Watched papers: none unless the client gives a Watching. The time is the owner's local time.
        self.watching = watching
        self.clock = clock or (lambda: datetime.now().astimezone())
        self.watch_channels = core.id_set(WATCH_SETTING)
        self.discussions = discussions or discussion.Discussions()   # a fake discussion function in tests
        self.allowed_users, self.owners = self.shared.allowed_users, self.shared.owners
        self.allowed_channels = core.id_set("DISCORD_ALLOWED_CHANNEL_IDS")
        self.test_bots = core.id_set("DISCORD_TEST_BOT_IDS")
        # (channel, requester) -> (the access request's message ID, the message with the link).
        # In memory only: after a restart, "done" falls back to the recent history.
        self.pending: dict[tuple[int, int], tuple[int, object]] = {}
        self.edits = chat_logic.Edits()          # which messages were handled, for one that is edited
        self._react_refused: set[int] = set()    # channels where a refused reaction was already logged
        self._thread_refused: set[int] = set()   # the same for a refused thread,
        self._send_refused: set[int] = set()     # for a result that could not be sent in its thread
        self._progress_refused: set[int] = set()  # and for a refused progress update
        self._due_refused: set[tuple[str, str]] = set()   # (kind, channel) of due messages that failed

    # The queue and the fetch are the shared handler's; tests swap them here.
    queue = property(lambda self: self.shared.queue, lambda self, queue: setattr(self.shared, "queue", queue))
    fetch = property(lambda self: self.shared.fetch, lambda self, fetch: setattr(self.shared, "fetch", fetch))

    # ---------- what is this message about? ----------

    def _mine(self, msg) -> bool:
        return msg.author.id == self.me.id

    def _addressed(self, msg) -> bool:
        if msg.guild is None:                      # a DM
            return True
        if not any(u.id == self.me.id for u in msg.mentions):
            return False
        channel_id = str(getattr(msg.channel, "parent_id", None) or msg.channel.id)
        return not self.allowed_channels or channel_id in self.allowed_channels \
            or str(msg.channel.id) in self.allowed_channels

    def _hidden(self, msg) -> bool:
        """True if Discord keeps the content of msg from the bot: without the Message Content
        intent a server message of someone else that does not mention the bot arrives with no text
        and no files (a sticker is still shown)."""
        return not (self._mine(msg) or msg.guild is None or core.is_on(discord_logic.READS_ALL_SETTING)
                    or any(u.id == self.me.id for u in msg.mentions)
                    or msg.content or msg.attachments or getattr(msg, "stickers", None))

    def _note(self, msg) -> str | None:
        return discord_logic.note_of(msg.content, self.me.id)

    def _paper_in(self, msg):
        """The paper an earlier message holds: ("att", attachment) | ("gh", link) | None. A
        requester's message with several papers, or with files of which none can be one, holds none."""
        if msg.attachments:
            ok = [a for a in msg.attachments if not core.check_file(a.filename, a.size)]
            if len(ok) == 1:
                return ("att", ok[0])
            if ok or not self._mine(msg):
                return None
        link = core.find_github_link(msg.content or "")
        return ("gh", link) if link else None

    def _paper_and_note(self, msg):
        """The paper in msg and the note that goes with it. A GitHub link that is the paper
        is not part of the note."""
        found, note = self._paper_in(msg), self._note(msg)
        if found and found[0] == "gh":
            note = core.without_github_link(note)
        return found, note

    def _is_review(self, msg) -> bool:
        return self._mine(msg) and any(a.filename.startswith("review-") and a.filename.endswith(".md")
                                       for a in msg.attachments)

    def _is_review_for(self, msg, requester) -> bool:
        return self._is_review(msg) and any(u.id == requester.id for u in msg.mentions)

    def _is_review_for_a_member(self, msg) -> bool:
        return self._is_review(msg) and any(str(u.id) in self.allowed_users for u in msg.mentions)

    async def _review_text(self, msg) -> str | None:
        for a in msg.attachments:
            if a.filename.startswith("review-") and a.filename.endswith(".md"):
                return (await a.read()).decode("utf-8", errors="replace")
        return None

    async def _referenced(self, msg):
        ref = msg.reference
        if not ref or not ref.message_id:
            return None
        resolved = getattr(ref, "resolved", None)
        if resolved is not None and not isinstance(resolved, discord.DeletedReferencedMessage):
            return resolved
        try:
            return await msg.channel.fetch_message(ref.message_id)
        except discord.HTTPException:
            return None

    async def _thread_of(self, message):
        """The thread hanging off a message, or None. An archived thread is not in the client's
        cache: it is fetched when the message says it has one."""
        thread = getattr(message, "thread", None)
        if thread is None and getattr(getattr(message, "flags", None), "has_thread", False):
            thread = await self._fetch_thread(message)
        return thread

    async def _fetch_thread(self, message):
        try:
            return await message.fetch_thread()
        except Exception:                          # there is none, or it may not be read
            return None

    async def _starter(self, channel):
        """The message a thread hangs off (it is in the thread's parent channel, not in the
        thread's own history), or None when channel is not a thread or the message is gone."""
        if getattr(channel, "parent_id", None) is None:
            return None
        starter = getattr(channel, "starter_message", None)
        if starter is None:
            try:
                starter = await channel.parent.fetch_message(channel.id)   # a thread has its message's ID
            except Exception:
                return None
        return starter

    async def _request_of(self, review):
        """The request a review of the bot answered: the message it replies to or, for a review
        sent in the thread the bot opened, the message that thread hangs off."""
        return await self._referenced(review) or await self._starter(review.channel)

    async def _review_in_thread_of(self, message, requester):
        """The bot's latest review for requester in the thread hanging off message, if any."""
        thread = await self._thread_of(message)
        if thread is not None:
            async for h in thread.history(limit=HISTORY_LIMIT):
                if self._is_review_for(h, requester):
                    return h
        return None

    async def _review_before(self, channel, before, requester):
        """The bot's latest review for requester in channel before a message (None: up to now).
        A review of a request made in a server channel is in the thread on that request, so the
        threads hanging off the requester's own messages count as part of the channel. Inside a
        thread the latest review there counts whichever allowlisted member asked for it, so a
        co-author can ask for a re-review of the thread's paper."""
        shared = getattr(channel, "parent_id", None) is not None
        async for h in channel.history(before=before, limit=HISTORY_LIMIT):
            if self._is_review_for(h, requester) or (shared and self._is_review_for_a_member(h)):
                return h
            if h.author.id == requester.id:
                review = await self._review_in_thread_of(h, requester)
                if review is not None:
                    return review
        return None

    async def _latest_review_for(self, msg, paper_msg=None):
        """The bot's most recent review before msg that was addressed to msg's author: in the
        thread hanging off paper_msg (the message with the paper, when msg points at one), then
        where msg is, then, from inside a thread, in the channel the thread belongs to."""
        review = await self._review_in_thread_of(paper_msg, msg.author) if paper_msg is not None else None
        if review is None:
            review = await self._review_before(msg.channel, msg, msg.author)
        if review is None and getattr(msg.channel, "parent_id", None) is not None:
            parent = getattr(msg.channel, "parent", None)
            if parent is not None:
                try:
                    review = await self._review_before(parent, None, msg.author)
                except discord.HTTPException:
                    review = None
        return review

    async def _paper_for_request(self, req, hops: int = 3):
        """Find the paper a request was about: in the request itself, in what it replied to
        (following reviews back to their request), or the author's latest paper before it.
        Inside a thread with none of these, the search goes on from the message the thread
        hangs off: that is where the paper of a bot-made thread is. From that message the search
        goes into the channel only when the message was itself a request to the bot, which got
        its paper that way. A thread about something else has no paper: the requester's latest
        paper in the channel is not what a message in such a thread is about."""
        in_thread = None                 # the message a thread hangs off, once the search has got there
        while req is not None and hops > 0:
            found = self._paper_in(req)
            if found:
                return req, found
            nxt = await self._referenced(req)
            if nxt is not None and self._is_review(nxt):
                nxt = await self._request_of(nxt)
            if nxt is None:
                if req is not in_thread or self._addressed(req):
                    paper_msg = await self._latest_paper_msg(req)
                    if paper_msg:
                        return paper_msg, self._paper_in(paper_msg)
                nxt = in_thread = await self._starter(req.channel)
                if nxt is None:
                    return None, None
            req, hops = nxt, hops - 1
        return None, None

    async def _latest_paper_msg(self, msg):
        """The latest message with a paper that the author of msg posted before it. Not for a member
        who is not on the allowlist: a paper of theirs is only taken when a requester points at it."""
        if not (self._mine(msg) or self._may_speak(msg)):
            return None
        async for h in msg.channel.history(before=msg, limit=HISTORY_LIMIT):
            if h.author.id == msg.author.id:
                found = self._paper_in(h)
                if found:
                    return h
        return None

    async def _result_in_thread_of(self, message, requester) -> bool:
        """True if the thread hanging off message holds a result of any task for requester."""
        thread = await self._thread_of(message)
        if thread is not None:
            async for h in thread.history(limit=HISTORY_LIMIT):
                if self._is_result_for(h, requester):
                    return True
        return False

    async def _unreviewed_link_msg(self, msg):
        """The author's latest paper before msg, if it is a repo link that has had no result
        since: a link with a result of any task (a summary, a check) is not waiting on an invitation."""
        async for h in msg.channel.history(before=msg, limit=HISTORY_LIMIT):
            if self._is_result_for(h, msg.author):
                return None
            if self._mine(h) and (getattr(h, "content", None) or "") == chat_logic.LINK_FORGOTTEN:
                return None                        # "cancel" was said for it: it waits no longer
            if h.author.id == msg.author.id:
                if await self._result_in_thread_of(h, msg.author):
                    return None                    # it has its result, in the thread on h
                found = self._paper_in(h)
                if found:
                    return h if found[0] == "gh" else None
        starter = await self._starter(msg.channel)     # in a thread: the message it hangs off
        if starter is not None and starter.author.id == msg.author.id:
            found = self._paper_in(starter)
            if found and found[0] == "gh":
                return starter
        return None

    # ---------- discussion ----------

    def _is_result(self, msg) -> bool:
        """True for a message of the bot that carries a complete result of any task as its file."""
        return self._mine(msg) and any(core.tasks.is_result_file(a.filename) for a in msg.attachments)

    def _is_result_for(self, msg, requester) -> bool:
        return self._is_result(msg) and any(u.id == requester.id for u in msg.mentions)

    def _may_speak(self, msg) -> bool:
        """True if msg is from an allowlisted member, so it is part of a conversation handed to a
        discussion. Strangers never count, nor bots other than a listed test bot."""
        if msg.author.bot and str(msg.author.id) not in self.test_bots:
            return False
        return str(msg.author.id) in self.allowed_users

    async def _messages_of(self, place, before=None, *, starter: bool = True) -> list:
        """The last messages of a channel, thread or DM, oldest first, up to `before`. For a
        thread the message it hangs off comes first, unless the caller holds it (starter=False)."""
        found = [h async for h in place.history(before=before, limit=HISTORY_LIMIT)]
        found.reverse()
        if not starter:
            return found
        starter = await self._starter(place)
        return ([starter] if starter is not None else []) + found

    async def _earlier_conversation(self, msg, referenced, read: list | None = None):
        """(the conversation msg belongs to as its earlier messages, oldest first; the message to
        look for its paper from), when msg can be part of a discussion. That is: msg is in a
        thread or a DM that holds a result of the bot, or msg is a reply to one of the bot's
        results (in a server channel that is a result posted there because no thread could be
        opened), or msg is a reply in a server channel to a message whose thread holds a result:
        the paper pointed at has a result already, and the conversation is that thread. None
        otherwise, and when the conversation cannot be read. A plain message in a server channel
        is never one, whatever threads hang there. read, if given, gets the messages that were
        read on the way, whether or not they hold a result, so a reply that wants the
        conversation does not read it twice."""
        in_channel = msg.guild is not None and getattr(msg.channel, "parent_id", None) is None
        if in_channel and referenced is None:
            return None
        try:
            if in_channel and not self._is_result(referenced):
                # A request's result is in the thread on it, which msg is not in.
                thread = await self._thread_of(referenced)
                if thread is None:
                    return None
                talk, anchor = [referenced] + (await self._messages_of(thread, starter=False)), referenced
            else:
                talk, anchor = await self._messages_of(msg.channel, msg), msg
            if read is not None:
                read[:] = [talk]
            return (talk, anchor) if any(self._is_result(m) for m in talk) else None
        except Exception as e:                     # then the message is handled as before discussion
            core.log(f"could not read the Discord conversation for a discussion: {type(e).__name__}: {e}")
            return None

    async def _turns(self, messages, results: int = RESULTS_READ) -> list[discussion.Turn]:
        """Messages (oldest first) as the turns of a conversation: the bot's own and those of
        allowlisted members, nobody else's. One of the bot's latest results carries the text of
        its file; an older one only names the file and the day it was posted, and with results=0
        every one does. A message that did not mention the bot arrives without its text
        (ADR 0001) and is left out."""
        read = [m.id for m in messages if self._is_result(m)][-results:] if results else []
        turns = []
        for m in messages:
            mine = self._mine(m)
            if not mine and not self._may_speak(m):
                continue
            said = [(m.content or "").strip() if mine else self._note(m) or ""]
            named = list(said)                     # the same turn with its result files named, not read
            for a in m.attachments:
                if not mine:
                    said.append(discussion.attached(a.filename))
                elif core.tasks.is_result_file(a.filename):
                    data = None
                    if m.id in read and a.size <= core.MAX_FILE_BYTES:
                        try:
                            data = await a.read()
                        except Exception:          # the file is gone: the conversation goes on without it
                            data = None
                    posted = getattr(m, "created_at", None)
                    day = f"{posted:%Y-%m-%d}" if posted else ""
                    said.append(discussion.result_text(a.filename, data, day))
                    named.append(discussion.result_text(a.filename, None, day))
            body = "\n".join(part for part in said if part)
            short = "\n".join(part for part in named if part)
            if body:
                speaker = discussion.BOT if mine else getattr(m.author, "display_name", None) or str(m.author.id)
                posted = getattr(m, "created_at", None)
                turns.append(discussion.Turn(speaker, body, result=self._is_result(m), at=float(m.id),
                                             when=posted.timestamp() if posted else None,
                                             short=short if short != body else None))
        return turns

    async def _conversation(self, msg, read: list) -> list[discussion.Turn]:
        """The conversation before msg for a reply of the small model: the messages of msg's
        place addressed to the bot and the bot's own, oldest first, results named and not read.
        read: the messages when they were read for this message already; else they are read now,
        with the one history call a discussion uses."""
        messages = read[0] if read else await self._messages_of(msg.channel, msg)
        return await self._turns([m for m in messages if self._said_to_me(m)], results=0)

    def _said_to_me(self, m) -> bool:
        """True for a message that counts as conversation for a reply of the small model: the
        bot's own, one in a DM, and one that mentions the bot (a reply to it does). With
        DISCORD_READ_UNADDRESSED on, also what an allowlisted member wrote without a mention;
        a message of anyone else never counts."""
        if self._mine(m) or m.guild is None or any(u.id == self.me.id for u in m.mentions):
            return True
        return core.is_on(discord_logic.READS_ALL_SETTING) and self._may_speak(m)

    async def _discuss(self, msg, note: str, earlier, anchor) -> None:
        """Write the discussion reply to msg and post it as a reply, in parts when it is long.
        earlier: the conversation before msg; anchor: the message its paper is looked for from.
        The bot shows as typing meanwhile. Never raises."""
        async def get_paper(inbox: Path) -> Path | None:
            _, found = await self._paper_for_request(anchor)
            if not found:
                return None
            kind, item = found
            if kind == "att":
                path = inbox / Path(item.filename).name
                await item.save(path)
                return path
            return await asyncio.to_thread(self.fetch, item, inbox,
                                           requester_is_owner=str(msg.author.id) in self.owners)

        try:
            async with msg.channel.typing():
                turns = await self._turns(earlier)
                name = getattr(msg.author, "display_name", None) or str(msg.author.id)
                turns.append(discussion.Turn(name, note))
                said = await discussion.told(turns, self.shared.summaries, str(msg.channel.id))
                reply = await self.discussions.answer(said, get_paper)
        except Exception as e:
            core.log(f"discussion reply failed in Discord channel {msg.channel.id}: {type(e).__name__}: {e}")
            reply = discussion.SORRY
        try:
            first, *rest = discussion.chunks(reply, TEXT_LIMIT)
            await msg.reply(first)
            for part in rest:
                await msg.channel.send(part)
        except Exception as e:
            core.log(f"could not post a discussion reply in Discord channel {msg.channel.id}: "
                     f"{type(e).__name__}: {e}")

    # ---------- watched papers ----------

    @staticmethod
    def _watch_key(place) -> tuple[str, str]:
        """(channel, thread) a watched paper is kept under for a result posted in place. A thread
        belongs to its parent channel; a result in the channel itself has the channel as both."""
        return str(getattr(place, "parent_id", None) or place.id), str(place.id)

    def _watching_on(self, msg) -> bool:
        """True where the owner turned watching on. Never in a DM, whatever the setting says."""
        return (self.watching is not None and msg.guild is not None
                and self._watch_key(msg.channel)[0] in self.watch_channels)

    async def _closing(self, msg, result: core.ReviewResult) -> tuple[str, bool]:
        """(the line the result's message ends with, whether its paper becomes a watched paper).
        Only a complete review counts, and never in a DM. Where watching is off the line that it
        exists is given once per channel."""
        if (self.watching is None or msg.guild is None or result.is_error
                or result.task != core.tasks.DEFAULT):
            return "", False
        if self._watching_on(msg):
            return watching.WATCHED_LINE, True
        try:
            first = await asyncio.to_thread(self.watching.once, WATCH_PLATFORM, self._watch_key(msg.channel)[0],
                                            watching.TOLD)
        except Exception as e:
            core.log(f"could not use the watched papers for Discord channel {msg.channel.id}: "
                     f"{type(e).__name__}: {e}")
            first = False
        return (watching.EXISTS_LINE if first else ""), False

    async def _record(self, msg, sent, label: str, result: core.ReviewResult, link, commit: str | None) -> None:
        """The review in the message `sent` makes its paper a watched paper of the place it was
        sent in. commit: the commit of the repository that was fetched for it, when known. Never
        raises: the review is posted already."""
        try:
            channel, thread = self._watch_key(sent.channel)
            await asyncio.to_thread(
                self.watching.record_review, platform=WATCH_PLATFORM, channel=channel, thread=thread, name=label,
                review=result.text, link=getattr(sent, "jump_url", "") or "", now=self.clock(),
                repository=f"{link.owner}/{link.repo}" if link is not None else None,
                branch=link.ref if link is not None else None, commit=commit)
        except Exception as e:
            core.log(f"could not record the review in Discord channel {msg.channel.id} as a watched paper: "
                     f"{type(e).__name__}: {e}")

    async def _control(self, msg, referenced, word: tuple[str, str]) -> str:
        """Carry out "deadline <date>" or "stop watching" and return the fixed answer. The
        paper is that of the thread msg is in; for a message in a server channel, that of the
        thread on the message it replies to (or on the request the bot's message there answered),
        else that of the channel."""
        places = [msg.channel]
        if msg.guild is not None and getattr(msg.channel, "parent_id", None) is None and referenced is not None:
            for anchor in (referenced, await self._request_of(referenced) if self._mine(referenced) else None):
                thread = await self._thread_of(anchor) if anchor is not None else None
                if thread is not None:
                    places.insert(0, thread)
                    break
        keys = [self._watch_key(place) for place in places]
        channel, thread = next((key for key in keys if self.watching.is_watched(WATCH_PLATFORM, *key)), keys[0])
        return await asyncio.to_thread(self.watching.control, WATCH_PLATFORM, channel, thread, word,
                                       self.clock(), on=self._watching_on(msg))

    async def tick(self, send: Callable[[int, str], Awaitable[object]]) -> None:
        """Send what is due for the watched papers now: the introduction of each channel that
        has not had it, then what `Watching.tick` returns. Only for Discord channels that have
        watching on; a message for any other place is dropped and counts as sent. send(place ID,
        text) posts in a channel or a thread and raises when it cannot. Each message it posted is
        confirmed to `Watching`; one that fails is logged (once per channel and kind until it
        works), the others still go out, and a later round gets it again."""
        if self.watching is None:
            return
        due = await asyncio.to_thread(self.watching.introductions, WATCH_PLATFORM, self.watch_channels)
        due += await asyncio.to_thread(self.watching.tick, self.clock())
        for message in due:
            failed = (message.kind, message.channel)
            try:
                if message.platform == WATCH_PLATFORM and message.channel in self.watch_channels:
                    await send(int(message.thread or message.channel), message.text)
                await asyncio.to_thread(self.watching.confirm, message, self.clock())
                self._due_refused.discard(failed)
            except Exception as e:
                core.log_once(self._due_refused, failed, f"could not post the {message.kind} in Discord channel "
                                                         f"{message.channel}: {type(e).__name__}: {e}")

    # ---------- handling ----------

    def _state_reaction(self, msg) -> core.StateFn:
        """The state callback for the request in msg: it keeps the bot's one state reaction on
        that message in step with the request. A refusal by Discord (no Add Reactions permission,
        a deleted message) is logged once per channel and otherwise ignored: it costs the
        requester only the reaction."""
        async def change(call) -> None:
            try:
                await call
            except Exception as e:
                self._log_once(self._react_refused, msg.channel.id, "could not react", e)

        async def add(emoji: str) -> None:
            await change(msg.add_reaction(emoji))

        async def remove(emoji: str) -> None:
            await change(msg.remove_reaction(emoji, self.me))

        return reactions.state_reaction(STATE_REACTIONS, add, remove)

    async def _place(self, msg, label: str):
        """Where the progress updates and the result of the request in msg go: the thread the
        bot opens on msg (named after the paper) in a server channel, the thread msg is in, or
        the DM. None when no thread could be opened: then the result is a reply in the channel,
        as it was before threads, and there are no progress updates to fill the channel. Never
        raises; a refusal is logged once per channel."""
        if msg.guild is None or getattr(msg.channel, "parent_id", None) is not None:
            return msg.channel                     # a DM has no threads, and a thread cannot hold one
        try:
            thread = await self._thread_of(msg)    # somebody may have opened one already
            if thread is None:
                try:
                    thread = await msg.create_thread(name=_thread_name(label))
                except Exception as e:
                    if getattr(e, "code", None) != HAS_THREAD:
                        raise
                    thread = await self._fetch_thread(msg)
                    if thread is None:
                        raise
            return thread
        except Exception as e:
            self._log_once(self._thread_refused, msg.channel.id, "could not open a thread", e)
            return None

    @staticmethod
    def _log_once(logged: set[int], channel_id: int, what: str, e: Exception) -> None:
        core.log_once(logged, channel_id, f"{what} in Discord channel {channel_id}: {type(e).__name__}: {e}")

    async def _earlier_paper(self, msg, referenced):
        """What a message without a paper of its own is about: (the message with the paper, the
        paper as `_paper_in` gives it, the text of the earlier review to compare with). The paper
        is found from the message msg replies to (for one of the bot's reviews: from the request
        it answered, and that review is the earlier one), else it is the requester's latest.
        (None, None, None) when there is no paper."""
        previous, request = None, msg
        if referenced is not None:
            request = referenced
            if self._is_review(referenced):
                previous = await self._review_text(referenced)
                request = await self._request_of(referenced)
        source_msg, found = await self._paper_for_request(request)
        if found is None:
            return None, None, None
        if previous is None:
            review_msg = await self._latest_review_for(msg, source_msg if referenced is not None else None)
            previous = await self._review_text(review_msg) if review_msg else None
        return source_msg, found, previous

    def _ignored(self, msg) -> bool:
        """True for the bot's own messages and those of other bots, except a listed test bot."""
        return self._mine(msg) or (msg.author.bot and str(msg.author.id) not in self.test_bots)

    async def handle_edit(self, msg, before) -> None:
        """Handle a message that was edited, if the edit made it one for the bot. msg: as it is
        now; before: as it was, when the client still holds it, else None. Discord also reports a
        link preview or a new thread as an update: those carry no time of an edit."""
        if msg.edited_at is None or self._ignored(msg):
            return

        async def answered() -> bool:
            return await self._answered(await msg.channel.fetch_message(msg.id))

        try:
            # In a DM every message is for the bot, before an edit as well.
            was = True if msg.guild is None else None if before is None else self._addressed(before)
            if not await self.edits.newly_addressed(msg.id, addressed=self._addressed(msg), before=was,
                                                    posted=msg.created_at.timestamp(),
                                                    now=self.clock().timestamp(), answered=answered):
                return
            msg = await msg.channel.fetch_message(msg.id)      # whole: the update may leave parts out
        except discord.HTTPException as e:                     # deleted, or it may not be read
            core.log(f"could not look at an edited message in Discord channel {msg.channel.id}: "
                     f"{type(e).__name__}: {e}")
            return
        await self.handle(msg)

    async def _answered(self, msg) -> bool:
        """True if the bot has reacted to msg or replied to it."""
        if any(r.me for r in msg.reactions):
            return True
        async for h in msg.channel.history(after=msg, limit=HISTORY_LIMIT):
            if self._mine(h) and h.reference is not None and h.reference.message_id == msg.id:
                return True
        return False

    async def handle(self, msg) -> None:
        if self._ignored(msg) or not self._addressed(msg) or not self.edits.claim(msg.id):
            return
        replies.start_timing("discord")
        me, uid = str(self.me.id), str(msg.author.id)
        if not self.shared.permits(uid):
            # The owner may always stop tasks ("stop", "stop all") and say "deadline <date>" and
            # "stop watching", and nothing else.
            stopped = await self.shared.owner_only(uid, msg.content, attached=bool(msg.attachments), bot_name=me,
                                                   place=self._audience(msg))
            if stopped:
                await msg.reply(stopped)                   # fixed text, from what the queue did
                replies.reply_sent()
                return
            word = None
            if self.watching is not None and uid in self.owners:
                word = chat_logic.owner_word(PLATFORM, msg.content, attached=bool(msg.attachments), bot_name=me)
            if word:
                await msg.reply(await self._control(msg, await self._referenced(msg), word))   # fixed text
                replies.reply_sent()
                return
            await msg.reply(self.shared.refusal(uid))      # fixed text: strangers get no model call
            replies.reply_sent()
            print(f"refused user {msg.author} (id {msg.author.id}): not on the allowlist")
            return

        key = (msg.channel.id, msg.author.id)
        waiting = self.pending.get(key)
        # What the message itself shows and what is in memory. History is read only when asked for.
        files = [(a.filename, a.size) for a in msg.attachments]
        known = {"bot_name": me, "pending": waiting is not None, "watching": self.watching is not None,
                 "own_task": self.shared.has_task(uid),     # a task of theirs runs, waits or is being prepared
                 "task_here": self.shared.task_here(uid, self._audience(msg))}  # and was asked for in this place
        looked_up: set[str] = set()

        on_state, begun, handed_over = self._state_reaction(msg), False, False

        async def begin() -> None:
            """msg is a task request: the eyes go on and the bot shows as typing, before the paper
            is fetched and before any model call."""
            nonlocal begun
            if not begun:
                begun = True
                on_state(core.RECEIVED)
                await asyncio.sleep(0)             # the reaction goes out first
                await typing.enter_async_context(msg.channel.typing())

        async with contextlib.AsyncExitStack() as typing:
            try:
                action = discord_logic.decide(msg.content, files, **known)
                if action.kind in ("review", "fetch"):
                    await begin()                          # it brings its own paper: before anything is looked up
                referenced = await self._referenced(msg)
                if referenced is not None:
                    known["reply_to"] = (ACCESS_REQUEST if waiting and referenced.id == waiting[0]
                                         else REVIEW if self._is_review(referenced)
                                         else UNREADABLE if self._hidden(referenced) else MESSAGE)
                    action = discord_logic.decide(msg.content, files, **known)
                # papers: what `files` names, as Discord gives it. An `Action` names its file by its place there.
                papers, source_msg, own, previous, link_msg, talk = list(msg.attachments), msg, True, None, None, None
                read: list = []                            # the messages of the place, once they were read
                while action.kind == "look up":
                    looked_up.add(action.needs)
                    if action.needs == WAITING_LINK:       # "done", but the access request was before a restart
                        link_msg = await self._unreviewed_link_msg(msg)
                        known["pending"] = link_msg is not None
                    elif action.needs == EARLIER_REVIEW:   # a new version with "re-review": the latest review here
                        await begin()                      # it brings its own paper: the eyes go on first
                        review_msg = await self._latest_review_for(msg)
                        previous = await self._review_text(review_msg) if review_msg is not None else None
                        known["remembered"] = previous is not None
                    elif action.needs == EARLIER_RESULT:
                        talk = await self._earlier_conversation(msg, referenced, read)
                        known["earlier_result"] = talk is not None
                    else:                                  # the earlier paper, and the earlier review of it
                        paper_msg, found, previous = await self._earlier_paper(msg, referenced)
                        if found is not None:
                            source_msg, own = paper_msg, False
                            if found[0] == "att":
                                papers, files = [found[1]], [(found[1].filename, found[1].size)]
                                known["earlier_file"] = True
                            else:
                                known["earlier_link"] = found[1]
                            known["remembered"] = previous is not None
                    action = discord_logic.decide(msg.content, files, looked_up=looked_up, **known)

                if action.kind == "retry":                 # the invitation is done: the link that waited
                    source_msg = link_msg or waiting[1]
                    (_, link), note = self._paper_and_note(source_msg)
                    action = chat_logic.retried(link, note)
                elif own and action.rereview and previous is None:     # a new version, sent as a reply to its review
                    previous = await self._review_text(referenced)
                if action.kind == "forget":                # "cancel" for the link that waited here
                    self.pending.pop(key, None)
                if action.kind in ("review", "fetch"):
                    await begin()
                    self.pending.pop(key, None)            # this paper replaces a link that was waiting here
                elif action.kind in ("say", "converse"):
                    await typing.enter_async_context(msg.channel.typing())     # while it is reworded
                handed_over = True
                await self._carry_out(msg, action, papers, source_msg, previous, on_state, typing,
                                      referenced=referenced, talk=talk, read=read)
            finally:
                if begun and not handed_over:
                    on_state(core.DROPPED)

    async def _carry_out(self, msg, action: Action, papers, source_msg, previous: str | None, on_state: core.StateFn,
                         typing: contextlib.AsyncExitStack, *, referenced, talk, read: list) -> None:
        """Hand the decision for msg to the shared handler as it is, with what is Discord's own:
        every first reply is a reply to msg, sent once the typing has ended; the progress updates
        and the result go where `_place` says. papers: the attachments a "review" names its file
        among (action.file); source_msg: the message that holds the paper of a task. referenced
        and talk are what was looked up for a control word and for a discussion; read holds the
        messages of the place when they were read on the way."""
        key, access_needed = (msg.channel.id, msg.author.id), False
        fetched = {"link": None, "commit": None}   # the repository of the task's paper and its commit
        place: asyncio.Task | None = None          # set as soon as the job is accepted

        async def send(text: str) -> None:         # only ever a first reply
            await typing.aclose()
            first, *rest = discussion.chunks(text, TEXT_LIMIT)
            sent = await msg.reply(first)
            replies.reply_sent()
            for part in rest:
                await msg.channel.send(part)
            if access_needed:                      # that was the access request for the link in source_msg
                self.pending[key] = (sent.id, source_msg)

        def on_access_needed() -> None:
            nonlocal access_needed
            access_needed = True

        async def before_fetch(link, task: str) -> None:
            # Asked just before the fetch, so a commit pushed while the review runs is new.
            if task == core.tasks.DEFAULT and self._watching_on(msg):
                fetched["commit"] = await asyncio.to_thread(self.watching.latest_commit,
                                                            f"{link.owner}/{link.repo}", link.ref)

        def on_link(link, commit: str | None) -> None:
            # Only an accepted job gets a thread. It is opened while the first reply is written; the
            # progress updates and the result wait for it.
            nonlocal place
            fetched["link"], fetched["commit"] = link, commit or fetched["commit"]    # the fetch knows best
            label = papers[action.file].filename if link is None else link.label
            place = asyncio.ensure_future(self._place(msg, label))

        async def post(text: str) -> None:
            where = await place
            if where is not None:
                await where.send(text, silent=True)

        on_progress, progress_posted = progress.serial_poster(post, lambda e: self._log_once(
            self._progress_refused, msg.channel.id, "could not post a progress update", e))

        async def deliver(label: str, result: core.ReviewResult) -> None:
            await progress_posted()                # the result is the last message of the task
            closing, watch = await self._closing(msg, result)
            sent = await self._send_review(msg, await place, label, result, closing)
            if watch:
                await self._record(msg, sent, label, result, fetched["link"], fetched["commit"])

        async def discuss() -> None:
            await self._discuss(msg, action.note, *talk)

        async def control(word: tuple[str, str]) -> str:
            return await self._control(msg, referenced, word)

        async def conversation() -> list[discussion.Turn]:
            return await self._conversation(msg, read)

        await self.shared.carry_out(str(msg.author.id), action, papers, send, deliver, said=self._note(msg),
                                    previous=previous, on_state=on_state, on_progress=on_progress,
                                    discuss=discuss, control=control if self.watching is not None else None,
                                    on_link=on_link,
                                    before_fetch=before_fetch, on_access_needed=on_access_needed,
                                    conversation=conversation, where=str(msg.channel.id),
                                    place=self._audience(msg), channel_at=self._posted_in_channel(msg),
                                    speaker=getattr(msg.author, "display_name", None))

    @staticmethod
    def _audience(msg) -> str:
        """The place a message is in, as the shared handler means it: the channel, also for a
        message in one of its threads (whoever reads the thread can read the channel), or the DM."""
        return str(getattr(msg.channel, "parent_id", None) or msg.channel.id)

    @staticmethod
    def _posted_in_channel(msg) -> float | None:
        """When msg was posted, for a message in a server channel outside any thread; None for
        one in a thread or a DM, whose conversation is not cut to the last hour."""
        if msg.guild is None or getattr(msg.channel, "parent_id", None) is not None:
            return None
        posted = getattr(msg, "created_at", None)
        return posted.timestamp() if posted else time.time()

    async def _send_review(self, msg, place, label: str, result: core.ReviewResult, closing: str = ""):
        """Post the result of the request in msg and return the message that holds it. place is
        what _place gave: in the thread the bot opened the result is a message that mentions the
        requester; anywhere else it is a reply to msg. If the thread refuses it (no Send Messages
        in Threads permission), it is a reply in the channel: the result is never lost. closing,
        if any, is the line about watched papers that the message ends with."""
        stem = re.sub(r"[^\w.-]+", "_", Path(label).stem)[:80]
        head = f"{msg.author.mention} {core.tasks.status(result.task, not result.is_error)} for `{label}`."
        if closing:
            head += f"\n-# {closing}"

        async def send(to):
            if len(result.text) <= 1800 and result.is_error:
                return await to(f"{head}\n{result.text}")
            file = discord.File(io.BytesIO(result.text.encode("utf-8")),
                                filename=core.tasks.filename(result.task, stem))
            said = chat_logic.said_on_failure(result)     # a long failed result: what happened, in the message
            return await to(f"{head}\n{said}" if said else head, file=file)

        if place is not None and place.id != msg.channel.id:
            try:
                return await send(place.send)
            except Exception as e:
                self._log_once(self._send_refused, msg.channel.id, "could not post a result in its thread", e)
        return await send(msg.reply)


def _thread_name(label: str) -> str:
    """The name of the thread for a paper: its label, cut to what Discord allows."""
    name = " ".join(label.split()) or "paper"
    return name if len(name) <= THREAD_NAME_LIMIT else name[:THREAD_NAME_LIMIT - 1].rstrip() + "\N{HORIZONTAL ELLIPSIS}"


def intents() -> discord.Intents:
    """What the bot asks Discord for: no privileged intent, so Discord sends the text only of
    messages addressed to the bot (docs/adr/0001). Only with DISCORD_READ_UNADDRESSED on does it
    ask for the Message Content intent, which the owner must first switch on for the application
    in the Developer Portal: asked for without that, Discord refuses the connection."""
    wanted = discord.Intents.default()
    if core.is_on(discord_logic.READS_ALL_SETTING):
        wanted.message_content = True
    return wanted


class ReviewBot(discord.Client):
    def __init__(self) -> None:
        # First replies are partly written by a model from the requester's words: never ping
        # @everyone, @here or a role. The requester's own mention in a review still works.
        super().__init__(intents=intents(),
                         allowed_mentions=discord.AllowedMentions(everyone=False, roles=False))
        self.handler = Handler(core.ReviewQueue(),
                               watching=watching.Watching(watching.state_path(WATCH_PLATFORM), log=core.log))

    async def setup_hook(self) -> None:
        swept = core.sweep_work_root()
        if swept:
            print(f"deleted {swept} paper copies left by an earlier run")
        print(watching.opt_in_line(WATCH_SETTING, self.handler.watch_channels))
        if core.is_on(discord_logic.READS_ALL_SETTING):
            print(f"{discord_logic.READS_ALL_SETTING} is on: for a reply the bot also reads what allowlisted "
                  "members wrote without mentioning it. This needs the Message Content intent in the Developer Portal.")
        self.loop.create_task(self.handler.queue.worker())
        self.loop.create_task(self._watch())

    async def _watch(self) -> None:
        """The timer of the watched papers: at start and then every 6 hours."""
        await self.wait_until_ready()
        await watching.run_timer(lambda: self.handler.tick(self._send_due), log=core.log)

    async def _send_due(self, place_id: int, text: str) -> None:
        """Send an offer, reminder, digest or introduction in a server channel or thread."""
        place = self.get_channel(place_id) or await self.fetch_channel(place_id)   # an archived thread is fetched
        if getattr(place, "guild", None) is None:
            raise RuntimeError(f"{place_id} is not a server channel (a DM is never watched)")
        first, *rest = discussion.chunks(text, TEXT_LIMIT)       # a digest of many papers is longer
        await place.send(first)
        try:
            for part in rest:
                await place.send(part)
        except Exception as e:      # not raised: the whole text would then be posted again at the next round
            core.log(f"could not post all of a message in Discord channel {place_id}: {type(e).__name__}: {e}")

    async def on_ready(self) -> None:
        self.handler.me = self.user
        print(f"logged in as {self.user} (id {self.user.id})")
        if not self.handler.allowed_users:
            print("WARNING: DISCORD_ALLOWED_USER_IDS is empty, so nobody can request reviews.")

    async def on_message(self, msg: discord.Message) -> None:
        self.handler.me = self.user
        await self.handler.handle(msg)

    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent) -> None:
        self.handler.me = self.user
        await self.handler.handle_edit(payload.message, payload.cached_message)


def main() -> int:
    load_dotenv(REPO / ".env")
    token = (os.environ.get("DISCORD_TOKEN") or "").strip()
    if not token or token.endswith("..."):   # empty, or still the placeholder from .env.example
        print("Set DISCORD_TOKEN in .env (see docs/guides/discord.md).", file=sys.stderr)
        return 2
    ReviewBot().run(token)
    return 0


if __name__ == "__main__":
    sys.exit(main())
