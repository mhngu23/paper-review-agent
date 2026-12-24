"""The Teams side of bot/chat_logic.py: the Teams settings, wording and mention format.

Free of the Teams SDK so it runs in tests. `decide` and `Handler` are the shared ones, set up
for Teams; bot/teams_bot.py is the thin adapter that feeds `Handler` Teams messages and sends
what it says. A Teams bot can't read chat history without permissions an administrator must
grant, which is why chat_logic remembers a waiting link and the last review per requester.
"""

from __future__ import annotations

import re
from typing import Sequence

import chat_logic
import core
from chat_logic import CONSENT_NOTE, NO_EARLIER_REVIEW, NOTHING_WAITING, Action

# The shared wording is re-exported so the adapter and the tests only import this module.
__all__ = ["CONSENT_NOTE", "NO_EARLIER_REVIEW", "NOTHING_WAITING", "Action", "Handler", "decide", "note_of",
           "result_message"]

HELP = ("Send me a paper in this 1:1 chat, or @mention me with it: attach a .pdf, .docx, .tex, "
        "or a .zip of the LaTeX source, or paste a GitHub repo link "
        "(e.g. https://github.com/user/repo/tree/main/paper). Say what you want done with it: a review "
        "(the default), or \"summarize\", \"check the writing\" or \"check the references\". "
        "Anything else you write goes to the reviewer as a note. To have a new version compared with my last "
        "review, send it with the word "
        f"\"re-review\". {CONSENT_NOTE}")
NOT_ALLOWED = "Sorry, you're not on this bot's allowlist. Ask its owner to add you."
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


# TEAMS_ALLOWED_USER_IDS / TEAMS_OWNER_USER_IDS hold Entra object IDs; an empty allowlist = anyone in the tenant.
PLATFORM = chat_logic.Platform(
    allowed_env="TEAMS_ALLOWED_USER_IDS", owners_env="TEAMS_OWNER_USER_IDS", empty_allows_anyone=True,
    help=HELP, not_allowed=NOT_ALLOWED, rereview_needs_paper=REREVIEW_NEEDS_PAPER, cant_download=CANT_DOWNLOAD,
    note_of=note_of, first_reply_seconds=FIRST_REPLY_SECONDS)


def decide(text: str | None, files: Sequence[tuple[str, int]], **known) -> Action:
    """chat_logic.decide for a Teams message."""
    return chat_logic.decide(PLATFORM, text, files, **known)


class Handler(chat_logic.Handler):
    """chat_logic.Handler with the Teams settings and wording."""

    def __init__(self, queue: core.ReviewQueue, *, fetch=core.fetch_github) -> None:
        super().__init__(PLATFORM, queue, fetch=fetch)
