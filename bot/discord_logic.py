"""The Discord side of bot/chat_logic.py: the Discord settings, wording and mention format.

Free of discord.py so it runs in tests. `decide` is the shared one, set up for Discord. Discord
is the front end that reads history, and reading costs calls, so its `Platform` says `looks_up`:
`decide` is asked first with what the message itself shows and answers "look up" when the answer
depends on an earlier paper, an earlier result or a link from before a restart. The adapter looks
that up and asks again.

Until bot/discord_bot.py decides through this module it keeps its own copies of these texts;
bot/tests/test_discord_logic.py holds the two sets equal.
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
                "I delete my copy when the review is done; you can delete your message too.")
HELP = ("Send me a paper in a DM, or @mention me with it: attach a .pdf, .docx, .tex, or a .zip "
        "of the LaTeX source, or paste a GitHub repo link "
        "(e.g. https://github.com/user/repo/tree/main/paper). Say what you want done with it: a review "
        "(the default), or \"summarize\", \"check the writing\" or \"check the references\". "
        "To review something again, reply to it "
        f"(or to my review) and mention me, or just say \"re-review\". {watching.HELP_LINES} {CONSENT_NOTE}")
NOT_ALLOWED = "Sorry, you're not on this bot's allowlist. To be added, send its owner your Discord user ID: `{id}`"
NOTHING_WAITING = ("I don't have a repository link from you that's waiting on an invitation here. "
                   "Send the link again and I'll start the review.")
NO_PAPER_IN_REPLY = ("I couldn't find a paper in the message you replied to. Reply to the "
                     "message with the file or link, or send the paper again.")
NO_PAPER_HERE = (f"I couldn't find a paper from you in the last {HISTORY_LIMIT} messages "
                 "here. Send it again, or reply to the message that has it.")
CANT_DOWNLOAD = "I couldn't download `{name}` from Discord. Please send it again."    # never needed so far


def note_of(text: str | None, bot_id: str | None = None) -> str | None:
    """The message text without the bot's own mention; None if nothing is left."""
    text = text or ""
    if bot_id:
        text = re.sub(rf"<@!?{re.escape(str(bot_id))}>", "", text)
    return text.strip() or None


# An empty allowlist means nobody. The earlier review is read from history, so a missing one is not announced.
PLATFORM = chat_logic.Platform(
    allowed_env="DISCORD_ALLOWED_USER_IDS", owners_env="DISCORD_OWNER_USER_IDS", empty_allows_anyone=False,
    help=HELP, not_allowed=NOT_ALLOWED, rereview_needs_paper=NO_PAPER_HERE, cant_download=CANT_DOWNLOAD,
    note_of=note_of, nothing_waiting=NOTHING_WAITING, looks_up=True, reply_needs_paper=NO_PAPER_IN_REPLY,
    task_needs_paper=NO_PAPER_HERE, says_no_earlier_review=False)


def decide(text: str | None, files: Sequence[tuple[str, int]], **known) -> Action:
    """chat_logic.decide for a Discord message."""
    return chat_logic.decide(PLATFORM, text, files, **known)
