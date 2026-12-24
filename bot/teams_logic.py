"""The Teams side of bot/chat_logic.py: the Teams settings, wording and mention format.

Free of the Teams SDK so it runs in tests. `decide` and `Handler` are the shared ones, set up
for Teams; bot/teams_bot.py is the thin adapter that feeds `Handler` Teams messages and sends
what it says. A Teams bot can't read chat history without permissions an administrator must
grant, which is why chat_logic remembers a waiting link and the last review per requester.

For the same reason `Handler` keeps the conversation itself (bot/context.py): for each Teams
conversation the adapter names, what allowlisted requesters said to the bot there and what the
bot answered, in memory only, under the cap CONTEXT_MAX_TOKENS, lost on restart. A result is
kept as one line that names it (task, paper, day), never its text, and a paper only by its file
name. A conversation reply and a model-written first reply are given the turns before the message.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Callable, Sequence

import chat_logic
import context
import core
from chat_logic import CONSENT_NOTE, NO_EARLIER_REVIEW, NOTHING_WAITING, Action

# The shared wording is re-exported so the adapter and the tests only import this module.
__all__ = ["CONSENT_NOTE", "NO_EARLIER_REVIEW", "NOTHING_WAITING", "Action", "Handler", "decide", "note_of",
           "result_message"]

HELP = chat_logic.HELP.format(
    where="in this 1:1 chat, or with an @mention in a channel or group chat",
    again="send it with the word \"re-review\" and I compare it with my last review",
    more="", consent=CONSENT_NOTE).replace("\n", "\n\n")      # Teams joins single line breaks
HOW = ("Send me a paper as a file or a GitHub link, in this 1:1 chat or with an @mention, and I'll review it. "
       "Say \"help\" for the rest.")
FACTS = """\
- A requester reaches me in a 1:1 chat, or with an @mention in a channel or group chat. A file shared in a channel I can't download: it has to come in a 1:1 chat.
- The result is posted in the same conversation as a message.
- I can't read earlier messages in Teams. A new version has to come in the same message as the word "re-review"; I compare it with my last review of yours, which I remember until I am restarted.
- There is no discussion of a result on Teams, no progress updates and no watching of papers."""
READS = ("To follow a conversation I keep what was said to me in it and what I answered in memory until I am "
         "restarted. Nothing of it is written to disk, and of a result only that it was posted.")
NOT_ALLOWED = "You're not on my allowlist, so I can't take requests from you. Ask the bot's owner to add you."
REREVIEW_NEEDS_PAPER = ("I can't look up earlier papers in Teams. Send the new version (the file or the "
                        "repository link) in the same message as the word \"re-review\", and I'll compare it "
                        "with my last review.")
CANT_DOWNLOAD = ("I couldn't download `{name}`. Channel files need extra permissions; please send it to me in a "
                 "1:1 chat.")


# The cutoff of a first-reply model call when ACK_TIMEOUT_SECONDS is not given: what Teams had
# before the setting existed. Discord and Slack use 5 seconds.
FIRST_REPLY_SECONDS = 12.0


def note_of(text: str | None, bot_name: str | None = None) -> str | None:
    """The message text without the bot's <at>mention</at>; None if nothing is left."""
    def swap(m: re.Match) -> str:
        return "" if bot_name is None or m.group(1).strip() == bot_name else m.group(1)
    text = re.sub(r"<at[^>]*>(.*?)</at>", swap, text or "", flags=re.DOTALL).replace("&nbsp;", " ")
    return " ".join(text.split()) or None


def result_message(mention: str, label: str, result: core.ReviewResult) -> str:
    """The message that carries a result: who asked, "Review ready" or "Review incomplete", the
    paper, then the text. Why a task failed is for the owner's log and is never part of it."""
    return f"{mention} {core.tasks.status(result.task, not result.is_error)} for `{label}`.\n\n{result.text}"


def result_line(label: str, result: core.ReviewResult, when: datetime) -> str:
    """What is kept of a result in the conversation's turns: that it was posted, for which paper
    and on which day. Never its text."""
    return f"[{core.tasks.status(result.task, not result.is_error)} for `{label}`, posted {when:%Y-%m-%d}]"


def is_edit(channel_data: object) -> bool:
    """True if the channel data of a message update says that the message was edited (Teams
    reports a deletion that was undone as an update too)."""
    data = channel_data if isinstance(channel_data, dict) else {}
    return (data.get("eventType") or data.get("event_type")) == "editMessage"


def posted_at(message_id: str | None) -> float | None:
    """When a message was posted, in seconds since the epoch: Teams names a message in a channel
    or a group chat by the millisecond. None for an ID of another form."""
    return int(message_id) / 1000 if re.fullmatch(r"\d{13}", message_id or "") else None


def _message_key(conversation_id: str | None, message_id: str) -> tuple[str, str]:
    """A message, whichever way its conversation is named (with ";messageid=..." or without)."""
    return (conversation_id or "").split(";", 1)[0], message_id


# TEAMS_ALLOWED_USER_IDS / TEAMS_OWNER_USER_IDS hold Entra object IDs; an empty allowlist = anyone in the tenant.
PLATFORM = chat_logic.Platform(
    allowed_env="TEAMS_ALLOWED_USER_IDS", owners_env="TEAMS_OWNER_USER_IDS", empty_allows_anyone=True,
    help=HELP, not_allowed=NOT_ALLOWED, rereview_needs_paper=REREVIEW_NEEDS_PAPER, cant_download=CANT_DOWNLOAD,
    note_of=note_of, first_reply_seconds=FIRST_REPLY_SECONDS, how=HOW, facts=FACTS,
    reads=READS)


def decide(text: str | None, files: Sequence[tuple[str, int]], **known) -> Action:
    """chat_logic.decide for a Teams message."""
    return chat_logic.decide(PLATFORM, text, files, **known)


class Handler(chat_logic.Handler):
    """chat_logic.Handler with the Teams settings and wording, and the turns of each Teams
    conversation kept in memory."""

    def __init__(self, queue: core.ReviewQueue, *, fetch=core.fetch_github,
                 clock: Callable[[], datetime] | None = None) -> None:
        super().__init__(PLATFORM, queue, fetch=fetch)
        self.memory = context.Memory()
        self.edits = chat_logic.Edits()               # which messages were handled, for one that is edited
        self.clock = clock or (lambda: datetime.now().astimezone())

    async def takes_edit(self, message_id: str | None, conversation_id: str | None, *, addressed: bool,
                         personal: bool) -> bool:
        """True if a message that was edited is now to be handled as if it had just been sent
        (chat_logic.Edits). addressed: it mentions the bot now; personal: it is in a 1:1 chat,
        where every message is for the bot, before an edit as well. The bot cannot look for its
        answer in Teams, so a message from before it started is left alone."""
        async def answered() -> bool:
            return True

        return await self.edits.newly_addressed(
            _message_key(conversation_id, message_id or ""), addressed=addressed, before=True if personal else None,
            posted=posted_at(message_id), now=self.clock().timestamp(), answered=answered)

    async def handle(self, uid: str, text: str | None, files: Sequence, attachments: Sequence[str], send, deliver, *,
                     conversation_id: str | None = None, speaker: str | None = None,
                     message_id: str | None = None, **given) -> None:
        """chat_logic.Handler.handle for one Teams message. conversation_id names the Teams
        conversation it is in and speaker the requester as the conversation shows them. With a
        conversation named, the message of an allowlisted requester and everything the bot says
        in answer are kept as its turns, and the reply is given the turns before the message.
        A message named by message_id is handled once."""
        if message_id and not self.edits.claim(_message_key(conversation_id, message_id)):
            return
        if conversation_id is None or not self.permits(uid):
            await super().handle(uid, text, files, attachments, send, deliver, **given)
            return
        before = self.memory.turns(conversation_id)
        said = [note_of(text, given.get("bot_name")) or ""]
        said += [f"[attached: {name}]" for name in [f.filename for f in files] + list(attachments)]
        self.memory.add(conversation_id, speaker or uid, "\n".join(part for part in said if part))

        async def say(reply: str):
            self.memory.add(conversation_id, context.BOT, reply)
            return await send(reply)

        async def post(label: str, result: core.ReviewResult) -> None:
            self.memory.add(conversation_id, context.BOT, result_line(label, result, self.clock()), result=True)
            await deliver(label, result)

        async def conversation() -> list[context.Turn]:
            return before

        await super().handle(uid, text, files, attachments, say, post, conversation=conversation,
                             where=conversation_id, **given)
