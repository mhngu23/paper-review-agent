"""The Discord side of bot/chat_logic.py: the Discord settings, wording and mention format.

Free of discord.py so it runs in tests. `decide` is the shared one, set up for Discord. Its
`Platform` says `looks_up`: bot/chat_logic.py says what the rules then ask the adapter to look up
in history, and when.

The fixed texts that are Discord's own are here and nowhere else; bot/discord_bot.py reads them.
"""

from __future__ import annotations

import re
from typing import Sequence

import chat_logic
import watching
from chat_logic import Action

__all__ = ["CONSENT_NOTE", "HISTORY_LIMIT", "NOTHING_WAITING", "PLATFORM", "Action", "decide", "note_of"]

HISTORY_LIMIT = 50               # how many earlier messages of a place the adapter reads
CONSENT_NOTE = ("Only send papers you wrote, or that the author agreed to have reviewed. "
                "I delete my copy when I'm done with it; you can delete your message too.")


def _help(unmentioned: str) -> str:
    """The help text; unmentioned says what to do about a paper posted without a mention of the bot."""
    return chat_logic.HELP.format(
        where="in a DM, or with an @mention in a channel I can read",
        again="reply to the paper or to my review and mention me, or say \"re-review\"",
        more="- Questions about a result: mention me in its thread.\n"
             f"- A paper posted without a mention: {unmentioned}\n",
        consent=CONSENT_NOTE)


HELP = _help("I can't see it. Edit the mention in, or send it again.")
HELP_READS_ALL = _help("reply to it and mention me.\n- When I write a reply, I also read what allowlisted members "
                       "wrote here without mentioning me.")
HOW = ("Send me a paper as a file or a GitHub link, in a DM or with an @mention, and I'll review it. "
       "Say \"help\" for the rest.")
FACTS = f"""\
- A requester reaches me in a DM, or with an @mention in a server channel. A reply to one of my messages counts as a mention.
- For a task I open a thread on the request and post the progress updates and the result there, the result as a file.
- A new version: reply to the paper or to my review and mention me, or say "re-review". I look for the paper in the last {HISTORY_LIMIT} messages of the place.
- Discussion: once a result is posted, a message to me in its thread, or a reply to the result, is answered from the paper and that result.
- A reaction on the request shows its state: eyes when seen, an hourglass while it waits, a check mark when done, a warning sign when it failed."""
READS = ("To follow a conversation I read the recent messages addressed to me in the place when I write a reply. "
         "I store none of them, and I do not see what people write without mentioning me. A paper posted in a "
         "channel without a mention of me: I can't see it, also when someone replies to it. Its author can edit the "
         "mention in within a day, or send it again with one.")
READS_ALL = ("The owner has switched on reading along: when I write a reply I also read what allowlisted members "
             "wrote in the place without mentioning me, and nobody else's messages. I store none of them. For a paper "
             "posted without a mention of me, whoever posted it, reply to it and mention me, or ask in the thread on "
             "it. I still answer only messages addressed to me.")
# The opt-in to count what allowlisted members say without addressing the bot (docs/adr/0001). It
# needs the Message Content intent, which the adapter asks Discord for only when this is on.
READS_ALL_SETTING = "DISCORD_READ_UNADDRESSED"
RESULT_GOES = "Its result is posted in the thread on the message that asked for it; in a DM it is a reply there."
NOT_ALLOWED = "You're not on my allowlist, so I can't take requests from you. To be added, send the bot's owner your Discord user ID: `{id}`"
NOTHING_WAITING = ("I don't have a repository link from you that's waiting on an invitation here. "
                   "Send the link again and I'll start the review.")
NO_PAPER_IN_REPLY = ("I couldn't find a paper in the message you replied to. Reply to the "
                     "message with the file or link, or send the paper again.")
UNREADABLE_REPLY = ("Discord doesn't show me what's in the message you replied to, because it doesn't mention me. "
                    "If it has the paper, send the file or link again with an @mention of me. If you mean an earlier "
                    "paper, ask again without replying to that message. The bot's owner can also let me read "
                    "messages that don't mention me.")
NO_PAPER_HERE = (f"I couldn't find a paper from you in the last {HISTORY_LIMIT} messages "
                 "here. Send it again, or reply to the message that has it.")


def note_of(text: str | None, bot_id: str | None = None) -> str | None:
    """The message text without the bot's own mention; None if nothing is left."""
    text = text or ""
    if bot_id:
        text = re.sub(rf"<@!?{re.escape(str(bot_id))}>", "", text)
    return text.strip() or None


# An empty allowlist means nobody. The earlier review is read from history, so a missing one is not announced.
# No `cant_download`: the adapter hands over every attachment as a file and never reports one it could not get.
PLATFORM = chat_logic.Platform(
    allowed_env="DISCORD_ALLOWED_USER_IDS", owners_env="DISCORD_OWNER_USER_IDS", empty_allows_anyone=False,
    help=HELP, not_allowed=NOT_ALLOWED, rereview_needs_paper=NO_PAPER_HERE,
    note_of=note_of, nothing_waiting=NOTHING_WAITING, looks_up=True, waiting_link_first=True,
    reply_needs_paper=NO_PAPER_IN_REPLY, reply_unreadable=UNREADABLE_REPLY,
    says_no_earlier_review=False, consent=f"\n-# {CONSENT_NOTE}",
    how=HOW, facts=FACTS, help_watching=watching.HELP_LINES, reads=READS, reads_all=READS_ALL,
    reads_all_env=READS_ALL_SETTING, help_reads_all=HELP_READS_ALL, result_goes=RESULT_GOES)


def decide(text: str | None, files: Sequence[tuple[str, int]], **known) -> Action:
    """chat_logic.decide for a Discord message."""
    return chat_logic.decide(PLATFORM, text, files, **known)
