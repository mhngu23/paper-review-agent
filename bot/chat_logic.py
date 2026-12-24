"""What a chat front end does with a message, free of any chat SDK so it runs in tests.

Shared by the front ends that can't read chat history (Teams, Slack). `decide` turns plain
values (the text, the files, what is remembered) into an `Action`. `Handler` carries it out:
it fetches repositories, queues reviews, writes the first reply and keeps the per-requester
memory. A `Platform` holds what differs between front ends: the settings that name the
allowlist and the owners, the wording that mentions the chat app, and how the bot's own
mention is taken out of a note. bot/teams_logic.py and bot/slack_logic.py each define one.

Two things are remembered per requester, in memory only and lost on restart:
- the repository link that is waiting on an invitation, retried (as a normal review) when
  the requester says the invitation is done ("done", "invited", "try again": core.DONE_WORDS)
  in the conversation where they sent the link, when the front end names it (Slack does).
  Any other message without a paper is answered as usual and leaves the link waiting;
- the text of the bot's last successful review, which a paper sent with the word
  "re-review" is compared against. Only a review is remembered, never a summary or a check.
  The paper itself is never kept.

A message in a conversation that holds an earlier result of the bot, with no paper and no task
word, is a discussion (GLOSSARY.md): `decide` says so when the front end reports the earlier
result, which it does by giving `Handler.handle` the callable that writes and posts the
discussion reply (Slack). Teams never gives one.

"deadline <date>" and "stop watching" (watching.control_word) are fixed rules for a front end
with watched papers, which says so by giving `Handler.handle` the callable that carries the word
out and returns the fixed answer (Slack). They are checked after every way a message can start a
task and before discussion; the answer is posted as it is, with no model call. Teams gives none.

The requester's note also selects the task (core.tasks.choose): a review unless it asks for a
summary, a writing check or a reference check.

A front end that is able to read earlier messages (Slack, inside a thread) may hand `Handler`
what it found there: an earlier paper to work on again and the earlier review to compare with.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable, Sequence

import core
import replies
import watching

CONSENT_NOTE = ("Only send papers you wrote, or that the author agreed to have reviewed. "
                "I delete my copy when the review is done.")
NOTHING_WAITING = ("I don't have a repository link from you that's waiting on an invitation. "
                   "Send the link again and I'll start the review.")
NO_EARLIER_REVIEW = ("I don't have an earlier review of yours to compare with (I only remember my last one, "
                     "and not across restarts), so this will be a regular review.")
ONE_PAPER = "Please send one paper per message (zip several files together)."
REREVIEW_WORDS = core.tasks.REREVIEW_WORDS      # one rule for every front end
DONE_WORDS = core.DONE_WORDS    # shared with Discord

SendFn = Callable[[str], Awaitable[object]]
DiscussFn = Callable[[], Awaitable[None]]      # writes and posts one discussion reply; never raises
# (what watching.control_word found) -> the fixed answer, after carrying it out
ControlFn = Callable[[tuple[str, str]], Awaitable[str]]
DeliverFn = Callable[[str, core.ReviewResult], Awaitable[None]]


@dataclass(frozen=True)
class Platform:
    """What differs between the front ends that share this module."""
    allowed_env: str               # setting with the allowlisted requester IDs
    owners_env: str                # setting with the owner's IDs
    empty_allows_anyone: bool      # an empty allowlist: everyone who can reach the bot, or nobody
    help: str
    not_allowed: str               # may contain {id}, the ID the owner has to add
    rereview_needs_paper: str
    cant_download: str             # contains {name}
    note_of: Callable[[str | None, str | None], str | None]   # (text, bot name or ID) -> the note
    # The longest a first-reply model call may take when ACK_TIMEOUT_SECONDS is not given.
    first_reply_seconds: float = replies.DEFAULT_ACK_TIMEOUT_SECONDS


@dataclass
class Action:
    """What to do with one message. kind: "review" | "fetch" | "retry" | "say" | "discuss" | "control".
    "discuss" asks for a discussion reply, which the front end's own callable writes; "control"
    is "deadline <date>" or "stop watching", which the front end's own callable carries out."""
    kind: str
    note: str | None = None
    file: int | None = None      # review: index of the paper in the files given
    link: object = None          # fetch: the GitHub link found in the text
    text: str | None = None      # say: the fixed message
    rereview: bool = False       # compare against the remembered review
    no_previous: bool = False    # a re-review was asked for, but nothing is remembered
    task: str = core.tasks.DEFAULT   # review, fetch: what to do with the paper
    word: tuple[str, str] | None = None   # control: ("deadline", the words after it) or ("stop", "")


def decide(platform: Platform, text: str | None, files: Sequence[tuple[str, int]], *,
           attachments: Sequence[str] = (), pending: bool = False, remembered: bool = False,
           bot_name: str | None = None, earlier_link: object = None, earlier_result: bool = False,
           watching: bool = False) -> Action:
    """files: (name, size) of each file. attachments: the names of files the bot could not
    download. pending: a link is waiting on an invitation. remembered: the bot holds an earlier
    review for this requester. earlier_link: the GitHub link of an earlier paper, when the
    front end found one, used for a "re-review" or another task that has no paper of its own.
    earlier_result: the conversation holds an earlier result of the bot. A message there that
    says something and is no task, no "done" for a waiting link and gets no other fixed reply is
    a discussion. A message with no words (a bare mention) gets the help text.
    watching: the front end has watched papers. A message there that starts no task and begins
    with "deadline" or "stop watching" is a control word, whatever else is known."""
    note = platform.note_of(text, bot_name)
    wants_rereview = bool(note and REREVIEW_WORDS.search(note))
    task = core.tasks.choose(core.without_github_link(note))    # a link's own words select nothing
    # Only a review is compared with an earlier review ("re-check the references" is a reference check).
    compares = wants_rereview and task == core.tasks.DEFAULT
    compare = {"rereview": compares and remembered, "no_previous": compares and not remembered, "task": task}
    says_done = bool(note and DONE_WORDS.search(note))    # "done", "invited", ...: the invitation should be done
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
        return Action("say", note, text=platform.cant_download.format(name=attachments[0]))
    if says_done and pending and compares:
        return Action("retry", note)          # "try again" is both: a link that is waiting comes first
    if (wants_rereview or task != core.tasks.DEFAULT) and earlier_link:
        return Action("fetch", note, link=earlier_link, **compare)
    word = _control_word(note) if watching and not wants_rereview and task == core.tasks.DEFAULT else None
    if word:
        return Action("control", note, word=word)
    # A discussion reply costs a model run, so the requester has to have said something.
    discuss = earlier_result and bool(note) and not wants_rereview and task == core.tasks.DEFAULT
    if says_done:
        if pending:
            return Action("retry", note)
        if not discuss:
            return Action("say", note, text=NOTHING_WAITING)
    if wants_rereview:
        return Action("say", note, text=platform.rereview_needs_paper)
    if discuss:
        return Action("discuss", note)
    return Action("say", note, text=platform.help)


_control_word = watching.control_word      # `decide` has a parameter named like the module


def safe_name(filename: str) -> str:
    """The name a paper is saved under. It comes from the chat app as typed: keep only what any
    file system accepts."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", Path(filename).name).strip(" .") or "paper"


class Handler:
    """Carries out `decide` for each message and holds what is remembered per requester."""

    def __init__(self, platform: Platform, queue: core.ReviewQueue, *, fetch=core.fetch_github) -> None:
        self.platform, self.queue, self.fetch = platform, queue, fetch
        self.allowed_users = core.id_set(platform.allowed_env)
        self.owners = core.id_set(platform.owners_env)
        self.greeted: set[str] = set()                # requesters who have seen the consent note
        # requester -> (link, note, place) awaiting an invitation; place is where the link was sent
        self.pending: dict[str, tuple[object, str | None, str | None]] = {}
        self.last_review: dict[str, str] = {}         # requester -> text of the last successful review

    def permits(self, uid: str) -> bool:
        """True if uid may ask for reviews."""
        if not self.allowed_users:
            return self.platform.empty_allows_anyone
        return uid in self.allowed_users

    def refusal(self, uid: str) -> str:
        return self.platform.not_allowed.format(id=uid)

    async def handle(self, uid: str, text: str | None, files: Sequence, attachments: Sequence[str],
                     send: SendFn, deliver: DeliverFn, *, bot_name: str | None = None,
                     previous: str | None = None, earlier_link: object = None, earlier: bool = False,
                     place: str | None = None, on_state: core.StateFn | None = None,
                     on_progress: core.ProgressFn | None = None, discuss: DiscussFn | None = None,
                     control: ControlFn | None = None,
                     on_link: Callable[[object, str | None], None] | None = None,
                     before_fetch: Callable[[object, str], Awaitable[None]] | None = None) -> None:
        """files have .filename and .content (bytes); one that was refused before its download has
        .declared_size instead of its bytes. send posts a first reply now; deliver(label, result)
        posts the review later and must work after this call has returned.

        What the front end found in earlier messages, if it can read them: previous is the text
        of an earlier review for this requester, used for a re-review before the remembered one;
        earlier_link is the link of an earlier paper; earlier says the paper (a file or that
        link) was taken from an earlier message, not sent with this one.

        place names the conversation the message is in (a Slack channel ID). A link that is
        waiting on an invitation is retried only where it was sent, so "done" said in a channel
        never brings the review of a link from a direct message into that channel.

        on_state, if the front end gives one, is called with each state of the request: with
        core.RECEIVED as soon as the message is seen to ask for a task, before a repository is
        fetched and before any model call, then by the review queue for the job (core.QUEUED, ...),
        or with core.DROPPED if the request ends without a job. A front end that can tell earlier
        that a message asks for a task (Slack, before it downloads the file) may report
        core.RECEIVED itself first; a message that then only gets a fixed reply is reported as
        core.DROPPED.

        on_progress, if the front end gives one, is called by the review queue with the text of
        each progress update while the task runs (bot/progress.py); the front end posts it.

        discuss is given when the conversation holds an earlier result of the bot. A message that
        `decide` then takes for a discussion is answered by awaiting it and by nothing else: no
        first reply, no state, no job.

        control is given by a front end with watched papers. A message that `decide` then takes
        for "deadline <date>" or "stop watching" is answered with what it returns, as it is.

        on_link, if given, is called once the paper of a task request is known: with its GitHub
        link and the commit the fetch named (core.fetched_commit; None when it named none), or
        with None and None for a paper sent as a file.

        before_fetch, if given, is awaited with the link and the task just before a repository
        is fetched, so a front end with watched papers can note the commit it is at."""
        if not self.permits(uid):
            await send(self.refusal(uid))             # fixed text: strangers get no model call
            return
        replies.cutoff_without_setting(self.platform.first_reply_seconds)
        sizes = [(f.filename, getattr(f, "declared_size", None) or len(f.content)) for f in files]
        waiting = self.pending.get(uid)
        action = decide(self.platform, text, sizes, attachments=attachments,
                        pending=waiting is not None and waiting[2] == place,
                        remembered=previous is not None or uid in self.last_review, bot_name=bot_name,
                        earlier_link=earlier_link, earlier_result=discuss is not None,
                        watching=control is not None)
        said = action.note
        if action.kind == "control":
            core.report(on_state, core.DROPPED)
            await send(await control(action.word))    # fixed text: no model call
            return
        if action.kind == "discuss":
            await discuss()
            return
        if action.kind == "say":
            core.report(on_state, core.DROPPED)       # the front end may have reported RECEIVED already
            await send(await replies.natural(action.text, said))
            return

        core.report(on_state, core.RECEIVED)
        if on_state is not None:
            await asyncio.sleep(0)    # what the front end started on RECEIVED goes out before anything slow
        job = None
        try:
            job = await self._job(uid, action, waiting, files, send, deliver, previous=previous,
                                  earlier=earlier, place=place, on_state=on_state, on_progress=on_progress,
                                  on_link=on_link, before_fetch=before_fetch)
        finally:
            if job is None:
                core.report(on_state, core.DROPPED)
        if job is None:
            return
        label, ahead, previous, note, task = job
        first = await replies.ack(label, ahead, followup=previous is not None, note=note, task=task)
        if action.no_previous:
            first += f" {NO_EARLIER_REVIEW}"
        if uid not in self.greeted:
            self.greeted.add(uid)
            first += f"\n\n{CONSENT_NOTE}"
        await send(first)

    async def _job(self, uid: str, action: Action, waiting, files: Sequence, send: SendFn, deliver: DeliverFn, *,
                   previous: str | None, earlier: bool, place: str | None, on_state: core.StateFn | None,
                   on_progress: core.ProgressFn | None = None, on_link=None, before_fetch=None):
        """Get the paper of a task request and give the job to the review queue. Returns
        (label, jobs ahead, the review to compare with, note, task), or None when the requester
        was told why there is no job."""
        said = action.note
        note, link, task = action.note, action.link, action.task
        if action.kind == "retry":                    # the link asked about earlier, with the task asked then
            link, note = waiting[0], waiting[1]
            task = core.tasks.choose(note)
        # A paper sent now replaces a link that was waiting. A paper looked up from earlier
        # messages leaves it waiting, unless it is that very link.
        if not earlier or (uid in self.pending and self.pending[uid][0] == link):
            self.pending.pop(uid, None)
        inbox = core.new_inbox()
        if action.kind == "review":
            paper = files[action.file]
            path, label = inbox / safe_name(paper.filename), paper.filename
            try:
                path.write_bytes(paper.content)
            except OSError:
                core._rmtree(inbox)
                raise
        else:
            try:
                if before_fetch is not None:
                    await before_fetch(link, task)
                path = await asyncio.to_thread(self.fetch, link, inbox, requester_is_owner=uid in self.owners)
            except core.SourceError as e:
                core._rmtree(inbox)
                if isinstance(e, core.AccessNeeded):
                    self.pending[uid] = (link, note, place)
                await send(await replies.natural(str(e), said))
                return None
            except Exception:                         # anything unexpected: still keep no copy
                core._rmtree(inbox)
                raise
            label = link.label
        previous = (previous or self.last_review.get(uid)) if action.rereview else None
        if on_link is not None:
            if action.kind == "review":
                on_link(None, None)
            else:
                on_link(link, core.fetched_commit(path))

        async def reply(result: core.ReviewResult) -> None:
            # Only a complete review is remembered: a failed or partial one never replaces a good
            # one, and a summary or a check is never used as a previous review.
            if not result.is_error and task == core.tasks.DEFAULT:
                self.last_review[uid] = result.text
            await deliver(label, result)

        try:
            ahead = self.queue.submit(core.Job(uid, path, reply, note=note, previous_review=previous, task=task),
                                      on_state, on_progress)
        except core.AlreadyQueued:
            await send(await replies.natural("You already have a review in progress. I'll do one paper at a time.",
                                             said))
            return None
        except core.QueueFull:
            await send(await replies.natural("The queue is full right now. Please try again later.", said))
            return None
        return label, ahead, previous, note, task
