"""What the Teams bot does with a message, free of the Teams SDK so it runs in tests.

`decide` turns plain values (the text, the files, what is remembered) into an `Action`.
`Handler` carries it out: it fetches repositories, queues reviews, writes the first reply
and keeps the per-requester memory. bot/teams_bot.py is the thin adapter that feeds it
Teams messages and sends what it says.

A Teams bot can't read chat history without permissions an administrator must grant, so
two things are remembered per requester, in memory only and lost on restart:
- the repository link that is waiting on an invitation, retried by the requester's next
  message that has no paper (as a normal review);
- the text of the bot's last successful review, which a paper sent with the word
  "re-review" is compared against. The paper itself is never kept.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable, Sequence

import core
import replies

CONSENT_NOTE = ("Only send papers you wrote, or that the author agreed to have reviewed. "
                "I delete my copy when the review is done.")
HELP = ("Send me a paper in this 1:1 chat, or @mention me with it: attach a .pdf, .docx, .tex, "
        "or a .zip of the LaTeX source, or paste a GitHub repo link "
        "(e.g. https://github.com/user/repo/tree/main/paper). Anything else you write goes to the reviewer "
        "as a note. To have a new version compared with my last review, send it with the word "
        f"\"re-review\". {CONSENT_NOTE}")
NOT_ALLOWED = "Sorry, you're not on this bot's allowlist. Ask its owner to add you."
NOTHING_WAITING = ("I don't have a repository link from you that's waiting on an invitation. "
                   "Send the link again and I'll start the review.")
REREVIEW_NEEDS_PAPER = ("I can't look up earlier papers in Teams. Send the new version (the file or the "
                        "repository link) in the same message as the word \"re-review\", and I'll compare it "
                        "with my last review.")
NO_EARLIER_REVIEW = ("I don't have an earlier review of yours to compare with (I only remember my last one, "
                     "and not across restarts), so this will be a regular review.")
ONE_PAPER = "Please send one paper per message (zip several files together)."
CANT_DOWNLOAD = "I couldn't download `{name}`. Channel files need extra permissions; please send it to me in a 1:1 chat."
REREVIEW_WORDS = re.compile(r"\b(re-?review|review\s+(it\s+|this\s+)?again)\b", re.IGNORECASE)
DONE_WORDS = re.compile(r"\b(done|invited|added you|try again)\b", re.IGNORECASE)

SendFn = Callable[[str], Awaitable[object]]
DeliverFn = Callable[[str, core.ReviewResult], Awaitable[None]]


@dataclass
class Action:
    """What to do with one message. kind: "review" | "fetch" | "retry" | "say"."""
    kind: str
    note: str | None = None
    file: int | None = None      # review: index of the paper in the files given
    link: object = None          # fetch: the GitHub link found in the text
    text: str | None = None      # say: the fixed message
    rereview: bool = False       # compare against the remembered review
    no_previous: bool = False    # a re-review was asked for, but nothing is remembered


def note_of(text: str | None, bot_name: str | None = None) -> str | None:
    """The message text without the bot's <at>mention</at>; None if nothing is left."""
    def swap(m: re.Match) -> str:
        return "" if bot_name is None or m.group(1).strip() == bot_name else m.group(1)
    text = re.sub(r"<at[^>]*>(.*?)</at>", swap, text or "", flags=re.DOTALL).replace("&nbsp;", " ")
    return " ".join(text.split()) or None


def decide(text: str | None, files: Sequence[tuple[str, int]], *, attachments: Sequence[str] = (),
           pending: bool = False, remembered: bool = False, bot_name: str | None = None) -> Action:
    """files: (name, size) of each downloaded file. attachments: the names Teams listed, which
    may include files the bot could not download. pending: a link is waiting on an invitation.
    remembered: the bot holds an earlier review for this requester."""
    note = note_of(text, bot_name)
    wants_rereview = bool(note and REREVIEW_WORDS.search(note))
    compare = {"rereview": wants_rereview and remembered, "no_previous": wants_rereview and not remembered}
    if files:
        ok = [i for i, (name, size) in enumerate(files) if not core.check_file(name, size)]
        if len(ok) > 1:
            return Action("say", note, text=ONE_PAPER)
        if not ok:
            return Action("say", note, text=core.check_file(*files[0]))
        return Action("review", note, file=ok[0], **compare)
    link = core.find_github_link(text or "")
    if link:
        return Action("fetch", core.without_github_link(note), link=link, **compare)   # the link is the paper
    if core.has_overleaf_link(text or ""):
        return Action("say", note, text=core.OVERLEAF_HELP)
    if attachments:       # e.g. a channel file stored in SharePoint
        return Action("say", note, text=CANT_DOWNLOAD.format(name=attachments[0]))
    if pending:           # the next message without a paper: the invitation should be done
        return Action("retry", note)
    if note and DONE_WORDS.search(note):
        return Action("say", note, text=NOTHING_WAITING)
    if wants_rereview:
        return Action("say", note, text=REREVIEW_NEEDS_PAPER)
    return Action("say", note, text=HELP)


class Handler:
    """Carries out `decide` for each message and holds what is remembered per requester."""

    def __init__(self, queue: core.ReviewQueue, *, fetch=core.fetch_github) -> None:
        self.queue, self.fetch = queue, fetch
        self.allowed_users = core.id_set("TEAMS_ALLOWED_USER_IDS")   # empty = anyone in the tenant
        self.owners = core.id_set("TEAMS_OWNER_USER_IDS")
        self.greeted: set[str] = set()                # requesters who have seen the consent note
        self.pending: dict[str, tuple[object, str | None]] = {}   # requester -> (link, note) awaiting an invitation
        self.last_review: dict[str, str] = {}         # requester -> text of the last successful review

    async def handle(self, uid: str, text: str | None, files: Sequence, attachments: Sequence[str],
                     send: SendFn, deliver: DeliverFn, *, bot_name: str | None = None) -> None:
        """files have .filename and .content (bytes). send posts a first reply now; deliver(label,
        result) posts the review later and must work after this call has returned."""
        if self.allowed_users and uid not in self.allowed_users:
            await send(NOT_ALLOWED)                   # fixed text: strangers get no model call
            return
        action = decide(text, [(f.filename, len(f.content)) for f in files], attachments=attachments,
                        pending=uid in self.pending, remembered=uid in self.last_review, bot_name=bot_name)
        said = action.note
        if action.kind == "say":
            await send(await replies.natural(action.text, said))
            return

        note, link = action.note, action.link
        if action.kind == "retry":                    # a normal review of the link asked about earlier
            link, note = self.pending[uid]
        self.pending.pop(uid, None)
        inbox = core.new_inbox()
        if action.kind == "review":
            paper = files[action.file]
            path, label = inbox / Path(paper.filename).name, paper.filename
            path.write_bytes(paper.content)
        else:
            try:
                path = await asyncio.to_thread(self.fetch, link, inbox, requester_is_owner=uid in self.owners)
            except core.SourceError as e:
                core._rmtree(inbox)
                if isinstance(e, core.AccessNeeded):
                    self.pending[uid] = (link, note)
                await send(await replies.natural(str(e), said))
                return
            label = link.label
        previous = self.last_review.get(uid) if action.rereview else None

        async def reply(result: core.ReviewResult) -> None:
            if not result.is_error:                   # a failed or partial review never replaces a good one
                self.last_review[uid] = result.text
            await deliver(label, result)

        try:
            ahead = self.queue.submit(core.Job(uid, path, reply, note=note, previous_review=previous))
        except core.AlreadyQueued:
            await send(await replies.natural("You already have a review in progress. I'll do one paper at a time.",
                                             said))
            return
        except core.QueueFull:
            await send(await replies.natural("The queue is full right now. Please try again later.", said))
            return
        first = await replies.ack(label, ahead, followup=previous is not None, note=note)
        if action.no_previous:
            first += f" {NO_EARLIER_REVIEW}"
        if uid not in self.greeted:
            self.greeted.add(uid)
            first += f"\n\n{CONSENT_NOTE}"
        await send(first)
