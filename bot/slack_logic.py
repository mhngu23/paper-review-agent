"""The Slack side of bot/chat_logic.py, free of Slack's SDK so it runs in tests.

`decide` and `Handler` are the shared ones, set up with the Slack settings, wording and
mention format. `Front` turns one Slack event (a dict) into a call to `Handler`: it drops
events that are not for the bot, handles a message once even when Slack sends it as both
`app_mention` and `message`, refuses strangers before any download, downloads the one paper,
and posts first replies and the result in a thread on the requester's message. A message edited so
that it now mentions the bot is handled once as if it had just been sent (chat_logic.Edits), when
Slack reports the edit: as an `app_mention`, or as `message_changed` where the app has the event
`message.channels`. A message that asks for a task carries one state reaction of the bot (bot/reactions.py): eyes as soon as it is
seen to be a task request (for a message that brings one acceptable file or a GitHub link that
is before the file is downloaded), the hourglass while the task waits behind another, then a
check mark or a warning; the eyes come off again if no task starts. While the task runs, its
progress updates (bot/progress.py, which holds their limits) are posted in the same thread, before
the result; one that Slack refuses is ignored. Each first reply is timed
(replies.start_timing) and one line is printed for it. When
"re-review" is said inside a thread, it reads that thread for the most recent paper an
allowlisted member sent there and the bot's most recent complete review in it, so co-authors
in a thread can ask about each other's paper. Another task named in a thread without a paper
("summarize this") uses the thread's paper the same way.

Any other message that says something inside a thread which holds an earlier result of the bot
starts a discussion (bot/discussion.py): `Front` reads the thread, hands over who said what
there (allowlisted members and the bot only, with the text of its latest results read from
their files), fetches the thread's paper again as a re-review would, and posts the reply in the
thread, split when it is long. The paper is deleted after the reply. When it cannot be fetched
the reply comes from the thread alone, never an access request. A discussion reply gets no
reaction, no first reply and no progress updates, does not wait behind a review, and never
raises: a failed one is one fixed apology.

Watched papers (bot/watching.py), for a `Front` that was given a `Watching`: in a channel named
in SLACK_WATCH_CHANNEL_IDS a complete review or re-review makes its paper a watched paper of the
thread it was posted in, and the message with the result ends with the line that says so. In
any other channel the first review result ends, once, with the line that watching exists. A
direct message is never watched. "deadline <date>" and "stop watching" in a thread are answered
with fixed text, before discussion, with no model call and no reaction, for any allowlisted
requester and for the owner (who needs no place on the allowlist for these two). `Front.tick`, which the
adapter's timer calls at start and every 6 hours, posts what is due: an offer or a reminder in
the paper's thread, the digest and the one introduction in the channel, and confirms each one
it posted. A post that fails is logged, the others still go out, and a later round posts it
again (bot/watching.py says for how long). All of these are the bot's own messages: they start nothing.
bot/slack_bot.py is the thin adapter that connects to Slack and gives `Front` its
callables: download a file, post a message, upload a file, read a thread, read the recent
messages of a channel, add a reaction, remove a reaction, get the link to a message.

A conversation reply and a model-written first reply are given the conversation before the
message (bot/context.py): the thread, or outside a thread the recent messages of the channel or
direct message, and of those only the ones addressed to the bot and the bot's own. A result there
is named, not read. If Slack refuses the read, the reply is written without it. With
SLACK_READ_UNADDRESSED switched on (off unless set), what allowlisted members wrote there without
mentioning the bot counts too; a message of anyone else never does.
"""

from __future__ import annotations

import asyncio
import html
import re
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Awaitable, Callable, Mapping, Sequence

import chat_logic
import core
import discussion
import progress
import reactions
import replies
import watching
from chat_logic import CONSENT_NOTE, NO_EARLIER_REVIEW, NOTHING_WAITING, Action

# The shared wording is re-exported so the adapter and the tests only import this module.
__all__ = ["CONSENT_NOTE", "NO_EARLIER_REVIEW", "NOTHING_WAITING", "Action", "Front", "Handler", "decide",
           "is_slack_file_url", "missing_settings", "note_of", "plain", "to_mrkdwn"]


def _help(reading: str = "") -> str:
    """The help text; reading says what the bot reads besides the messages addressed to it."""
    return chat_logic.HELP.format(
        where="in a direct message, or with an @mention in a channel I've been added to",
        again="send it with the word \"re-review\", or say \"re-review\" in the paper's thread",
        more="- Questions about a result: mention me in its thread.\n"
             "- A paper posted without a mention: mention me in its thread and say \"re-review\" or name a task.\n"
             f"{reading}", consent=CONSENT_NOTE)


HELP = _help()
HELP_READS_ALL = _help("- When I write a reply, I also read what allowlisted members wrote here without "
                       "mentioning me.\n")
HOW = ("Send me a paper as a file or a GitHub link, in a direct message or with an @mention, and I'll review it. "
       "Say \"help\" for the rest.")
FACTS = """\
- A requester reaches me in a direct message, or with an @mention in a channel I've been added to.
- I answer in a thread on the request and post the progress updates and the result there, the result as a file.
- A new version: send it with the word "re-review", or say "re-review" in the paper's thread and I take the latest paper sent there.
- Discussion: once a result is posted, a message to me in its thread is answered from the paper and that result.
- A reaction on the request shows its state: eyes when seen, an hourglass while it waits, a check mark when done, a warning sign when it failed."""
READS = ("To follow a conversation I read the messages addressed to me in the thread, or the recent ones in the "
         "channel or direct message, when I write a reply. Asked in a thread for a task or about a result, I also look "
         "at what allowlisted members posted in that thread without mentioning me: the paper and, for a discussion, "
         "what they said. I store none of them, and other messages do not count.")
READS_ALL = ("The owner has switched on reading along: when I write a reply I also read what allowlisted members "
             "wrote in the thread or channel without mentioning me, and nobody else's messages. I store none "
             "of them. I still answer only messages addressed to me.")
# The opt-in to count what allowlisted members say without addressing the bot (docs/adr/0001).
READS_ALL_SETTING = "SLACK_READ_UNADDRESSED"
RESULT_GOES = "Its result is posted in the thread on the message that asked for it; in a direct message it is posted there."
NOT_ALLOWED = "You're not on my allowlist, so I can't take requests from you. To be added, send the bot's owner your Slack member ID: `{id}`"
REREVIEW_NEEDS_PAPER = ("I couldn't find an earlier paper here to work on again. Send the new version (the "
                        "file or the repository link) in the same message as the word \"re-review\", and I'll "
                        "compare it with my last review.")
CANT_DOWNLOAD = "I couldn't download `{name}` from Slack. Please send it again, or send it to me in a direct message."
SETTINGS = ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN")
WATCH_SETTING = "SLACK_WATCH_CHANNEL_IDS"   # the channel IDs (C...) where watching is on; empty = nowhere
WATCH_PLATFORM = "slack"                    # how this front end's watched papers are marked
TEXT_LIMIT = 3500          # characters per message when a review or a discussion reply is posted as text
RESULTS_READ = 3           # the latest results of a thread whose files are read for a discussion
_SLACK_HOSTS = ("slack.com", "slack-files.com", "slack-gov.com")   # where Slack serves url_private
_LINK = re.compile(r"<((?:https?://|mailto:)[^|>\s]+)(?:\|[^>]*)?>")

DownloadFn = Callable[[str], Awaitable[bytes | None]]            # (url) -> the bytes, None if it failed
# (channel, thread_ts, text); thread_ts "" posts in the channel itself
PostFn = Callable[[str, str, str], Awaitable[object]]
# (channel, ts) -> the link to that message; raises if Slack refuses
PermalinkFn = Callable[[str, str], Awaitable[str]]
UploadFn = Callable[[str, str, str, str, str], Awaitable[object]]   # (channel, thread_ts, filename, content, comment)
# (channel, the thread's root ts) -> the thread's messages as Slack's dicts; raises if Slack refuses.
ThreadFn = Callable[[str, str], Awaitable[Sequence[Mapping]]]
# (channel) -> the recent messages of a channel or direct message as Slack's dicts, in any order;
# raises if Slack refuses (the app lacks the history scope for that kind of channel).
HistoryFn = Callable[[str], Awaitable[Sequence[Mapping]]]
# (channel, the message's ts, emoji name) -> adds or removes the bot's reaction; raises if Slack refuses.
ReactFn = Callable[[str, str, str], Awaitable[object]]

# Slack's names for the state reactions.
STATE_REACTIONS = {reactions.EYES: "eyes", reactions.HOURGLASS: "hourglass_flowing_sand",
                   reactions.CHECK: "white_check_mark", reactions.WARNING: "warning"}


def plain(text: str | None) -> str:
    """Slack message text with its <https://link|label> wrappers and &amp; escapes undone."""
    return html.unescape(_LINK.sub(lambda m: m.group(1).removeprefix("mailto:"), text or ""))


def note_of(text: str | None, bot_id: str | None = None) -> str | None:
    """The message text without the bot's own <@mention>; None if nothing is left."""
    text = plain(text)
    if bot_id:
        text = re.sub(rf"<@{re.escape(bot_id)}(?:\|[^>]*)?>", " ", text)
    return " ".join(text.split()) or None


def quiet(text: str) -> str:
    """text with <!channel>, <!here>, <!everyone> and <!subteam^...> turned into plain words."""
    return re.sub(r"<!(\w+)[^>]*>", r"@\1", text)


_CODE = re.compile(r"(```.*?```|`[^`\n]+`)", re.DOTALL)


def _marked(text: str) -> str:
    """Markdown outside code as Slack's own markup."""
    text = re.sub(r"^[ \t]*#{1,6}[ \t]+(.+?)[ \t#]*$", lambda m: f"*{m.group(1).replace('**', '')}*", text,
                  flags=re.MULTILINE)                                         # a heading: a bold line
    text = re.sub(r"\*\*(.+?)\*\*", r"*\1*", text)
    text = re.sub(r"~~(.+?)~~", r"~\1~", text)
    text = re.sub(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)", r"<\2|\1>", text)
    return re.sub(r"^([ \t]*)\*[ \t]+", "\\1\u2022 ", text, flags=re.MULTILINE)   # "* item" would start bold


def to_mrkdwn(text: str) -> str:
    """Text written in Markdown as Slack shows it: **bold** as *bold*, a heading as a bold line,
    ~~struck~~ as ~struck~, [a link](url) as <url|a link>, a "* " bullet as a dot. Code is left as
    it is. A first reply and a discussion reply are partly written by a model from the
    requester's words, so they must not notify a whole channel or a group."""
    parts = _CODE.split(quiet(text))
    return "".join(part if i % 2 else _marked(part) for i, part in enumerate(parts))


def is_slack_file_url(url: str | None) -> bool:
    """True if url is an https address on Slack's own hosts. The bot token is sent only to
    these: a file kept elsewhere (Google Drive, a remote file added by another app) has a
    url_private on that other host, which must never receive the token."""
    try:
        parts = urllib.parse.urlsplit(url or "")
        host = (parts.hostname or "").lower()
    except ValueError:
        return False
    return parts.scheme == "https" and any(host == d or host.endswith("." + d) for d in _SLACK_HOSTS)


def missing_settings(env: Mapping[str, str]) -> list[str]:
    """The settings python bot/slack_bot.py can't start without and that env doesn't have."""
    def unset(value: str) -> bool:   # empty, or still the "xoxb-..." placeholder from .env.example
        return not value or value.endswith("...")
    return [name for name in SETTINGS if unset((env.get(name) or "").strip())]


# SLACK_ALLOWED_USER_IDS / SLACK_OWNER_USER_IDS hold Slack member IDs (U...); an empty allowlist = nobody.
PLATFORM = chat_logic.Platform(
    allowed_env="SLACK_ALLOWED_USER_IDS", owners_env="SLACK_OWNER_USER_IDS", empty_allows_anyone=False,
    help=HELP, not_allowed=NOT_ALLOWED, rereview_needs_paper=REREVIEW_NEEDS_PAPER, cant_download=CANT_DOWNLOAD,
    note_of=note_of, how=HOW, facts=FACTS, help_watching=watching.HELP_LINES, reads=READS, reads_all=READS_ALL,
    reads_all_env=READS_ALL_SETTING, help_reads_all=HELP_READS_ALL, result_goes=RESULT_GOES)


def decide(text: str | None, files: Sequence[tuple[str, int]], **known) -> Action:
    """chat_logic.decide for a Slack message."""
    return chat_logic.decide(PLATFORM, plain(text), files, **known)


class Handler(chat_logic.Handler):
    """chat_logic.Handler with the Slack settings and wording."""

    def __init__(self, queue: core.ReviewQueue, *, fetch=core.fetch_github) -> None:
        super().__init__(PLATFORM, queue, fetch=fetch)


@dataclass
class File:
    """A file shared in a message. content is empty when the file was not downloaded."""
    filename: str
    content: bytes
    declared_size: int


@dataclass
class Earlier:
    """What a thread holds for a requester who asks about its paper. Empty if nothing was found."""
    files: list[File] = field(default_factory=list)     # the files of the latest message with a paper
    failed: list[str] = field(default_factory=list)     # the paper's name, if its download failed
    link: object = None                                 # or the GitHub link of that message
    previous: str | None = None                         # the bot's latest complete review in the thread


def _head(uid: str, task: str, ok: bool = True) -> str:
    """How the message that carries a result starts: "<@U1> Summary ready"."""
    return f"<@{uid}> {core.tasks.status(task, ok)}"


# How the bot's message with a complete review starts, whoever it was addressed to. A summary,
# a check or an incomplete review starts differently and is never taken for an earlier review.
_REVIEW_READY = re.compile(r"^<@\w+> Review ready\b")


def _is_review_file(shared: Mapping) -> bool:
    name = shared.get("name") or ""
    return name.startswith("review-") and name.endswith(".md")


# The same for a complete result of any task.
_RESULT_READY = re.compile(r"^<@\w+> (?:%s)\b" % "|".join(
    re.escape(core.tasks.status(name, True)) for name in core.tasks.NAMES))


class Front:
    """Feeds Slack events to a Handler and sends what it says back to Slack."""

    def __init__(self, handler: chat_logic.Handler, *, download: DownloadFn, post: PostFn,
                 upload: UploadFn, thread: ThreadFn | None = None, react: ReactFn | None = None,
                 unreact: ReactFn | None = None, discussions: discussion.Discussions | None = None,
                 watching: watching.Watching | None = None, clock: Callable[[], datetime] | None = None,
                 permalink: PermalinkFn | None = None, history: HistoryFn | None = None) -> None:
        self.handler, self.download, self.post, self.upload = handler, download, post, upload
        self.thread, self.react, self.unreact, self.history = thread, react, unreact, history
        self._history_refused: set[str] = set()      # channels whose recent messages could not be read
        self.discussions = discussions or discussion.Discussions()   # a fake discussion function in tests
        # Watched papers: none unless the adapter gives a Watching. The time is the owner's local time.
        self.watching, self.permalink = watching, permalink
        self.clock = clock or (lambda: datetime.now().astimezone())
        self.watch_channels = core.id_set(WATCH_SETTING)
        self._react_refused: set[str] = set()        # channels where a refused reaction was already logged
        self._progress_refused: set[str] = set()     # the same for a refused progress update
        self._due_refused: set[tuple[str, str]] = set()   # (kind, channel) of due messages that failed
        self.edits = chat_logic.Edits()              # which messages, as (channel, ts), were handled
        # Member IDs of test bots: the only bots answered, and they still have to be on the allowlist.
        self.test_bots = core.id_set("SLACK_TEST_BOT_IDS")

    def _for_me(self, event: Mapping, bot_id: str | None) -> bool:
        """True for a requester's own message that is a direct message or mentions the bot."""
        if event.get("subtype") not in (None, "file_share"):   # deletions, joins, bot_message, ...
            return False
        if not event.get("user") or event["user"] == bot_id:
            return False
        if event.get("bot_id") and event["user"] not in self.test_bots:
            return False
        if not event.get("channel") or not event.get("ts"):
            return False
        return (event.get("type") == "app_mention" or event.get("channel_type") == "im"
                or bool(bot_id and f"<@{bot_id}" in (event.get("text") or "")))

    async def _edited(self, event: Mapping, bot_id: str | None) -> Mapping | None:
        """event as the message to handle. For a message as it was sent that is event itself; for
        an edit it is the message as it is now when the edit made it one for the bot, else None.
        Slack also reports a link preview as a change: that one carries no edit."""
        before = None
        if event.get("subtype") == "message_changed":
            old = event.get("previous_message")
            # In a direct message every message is for the bot, before an edit as well.
            before = event.get("channel_type") == "im" or (
                None if old is None else bool(bot_id and f"<@{bot_id}" in (old.get("text") or "")))
            event = {**(event.get("message") or {}), "type": "message", "channel": event.get("channel"),
                     "channel_type": event.get("channel_type")}
            if not event.get("edited"):
                return None
        elif not event.get("edited"):
            return event

        async def answered() -> bool:
            return await self._answered(event, bot_id)

        addressed = self._for_me(event, bot_id)
        taken = addressed and await self.edits.newly_addressed(
            (event["channel"], event["ts"]), addressed=addressed, before=before, posted=float(event["ts"]),
            now=self.clock().timestamp(), answered=answered)
        # A co-author may have asked about the paper in the thread on it since the bot started.
        if taken and float(event["ts"]) >= self.edits.since and event.get("thread_ts") in (None, event["ts"]):
            taken = not await answered()
        return event if taken else None

    async def _answered(self, event: Mapping, bot_id: str | None) -> bool:
        """True if the bot has reacted to the message of event or answered it: it posted in the
        thread on that message, or, when the message is itself in a thread, the next message for
        or from the bot there is its own. When Slack does not let the bot look, a message from
        before the start counts as answered (rather left alone than answered twice); for a later
        one the bot goes by what it remembers."""
        root, ts = event.get("thread_ts") or event["ts"], event["ts"]
        unknown = float(ts) < self.edits.since
        if not self.thread or not bot_id:
            return unknown
        try:
            messages = sorted(await self.thread(event["channel"], root), key=lambda m: float(m["ts"]))
        except Exception as e:
            core.log(f"could not look at an edited message in Slack channel {event['channel']}: "
                     f"{type(e).__name__}: {e}")
            return unknown
        if any(bot_id in (r.get("users") or []) for m in messages if m["ts"] == ts for r in m.get("reactions") or []):
            return True
        for m in messages:
            if float(m["ts"]) <= float(ts):
                continue
            if m.get("user") == bot_id:
                return True
            if root != ts and f"<@{bot_id}" in (m.get("text") or ""):
                return False                         # what the bot says after this may answer this one
        return False

    async def _files(self, shared: Sequence[Mapping]) -> tuple[list[File], list[str]]:
        """The files of a message and the names of those that could not be downloaded. Only a
        single acceptable paper is downloaded; anything else is refused by name and size."""
        files = [File(f.get("name") or f.get("title") or "file", b"", int(f.get("size") or 0)) for f in shared]
        ok = [i for i, f in enumerate(files) if not core.check_file(f.filename, f.declared_size)]
        if len(ok) != 1:
            return files, []
        paper, url = files[ok[0]], shared[ok[0]].get("url_private_download") or shared[ok[0]].get("url_private")
        content = await self.download(url) if url else None
        if not content:
            return [], [paper.filename]
        paper.content, paper.declared_size = content, len(content)   # the real size is what counts
        return files, []

    def _may_share(self, message: Mapping, bot_id: str) -> bool:
        """True if a thread message is from an allowlisted member, so its paper may be used for
        whoever asks in that thread. Strangers never count, nor bots other than a listed test bot."""
        user = message.get("user")
        if not user or user == bot_id or message.get("subtype") not in (None, "file_share"):
            return False
        if message.get("bot_id") and user not in self.test_bots:
            return False
        return self.handler.permits(user)

    async def _earlier(self, event: Mapping, bot_id: str | None, text: str, has_paper: bool) -> Earlier:
        """What the thread of event holds for a requester who asks about its paper: read only when
        event is a reply inside a thread that says "re-review", or that names another task and
        brings no paper. The paper is the most recent one an allowlisted member sent in the
        thread (co-authors can ask about each other's paper; a stranger's paper is never used).
        For a re-review, the previous review is the bot's most recent complete review there.
        has_paper: the message brings its own paper, so only the earlier review is looked for.
        Empty when there is no thread, it can't be read (e.g. missing_scope) or it has nothing."""
        root, note = event.get("thread_ts"), note_of(text, bot_id)
        if not self.thread or not bot_id or not root or root == event["ts"]:
            return Earlier()             # without its own ID the bot can't tell which review is its own
        rereview = bool(note and chat_logic.REREVIEW_WORDS.search(note))
        other_task = core.tasks.choose(core.without_github_link(note)) != core.tasks.DEFAULT
        if not rereview and (has_paper or not other_task):
            return Earlier()
        found = Earlier()
        try:
            now = float(event["ts"])
            messages = await self.thread(event["channel"], root)
            before = sorted((m for m in messages if float(m["ts"]) < now), key=lambda m: float(m["ts"]),
                            reverse=True)                        # latest first
            for m in before if rereview else ():
                if m.get("user") != bot_id or not _REVIEW_READY.match(m.get("text") or ""):
                    continue
                review = next((f for f in m.get("files") or [] if _is_review_file(f)), None)
                if review is None:
                    continue
                url = review.get("url_private_download") or review.get("url_private")
                data = await self.download(url) if url else None
                if data and len(data) <= core.MAX_FILE_BYTES:
                    found.previous = data.decode("utf-8", errors="replace")
                break
            if not has_paper:
                await self._thread_paper(before, bot_id, found)
        except Exception as e:                       # the request is then handled without the thread
            core.log(f"could not use the Slack thread for a re-review: {type(e).__name__}: {e}")
            return Earlier(previous=found.previous)
        return found

    async def _thread_paper(self, before: Sequence[Mapping], bot_id: str, found: Earlier) -> None:
        """Put into found the most recent paper an allowlisted member sent among a thread's
        messages (latest first): its downloaded file, or its GitHub link."""
        for m in before:
            if not self._may_share(m, bot_id):
                continue
            shared = m.get("files") or []
            names = [(f.get("name") or f.get("title") or "file", int(f.get("size") or 0)) for f in shared]
            if sum(not core.check_file(*n) for n in names) == 1:
                found.files, found.failed = await self._files(shared)
                return
            found.link = core.find_github_link(plain(m.get("text")))
            if found.link:
                return

    async def _discussion(self, event: Mapping, bot_id: str | None, text: str) -> chat_logic.DiscussFn | None:
        """The callable that writes and posts a discussion reply to event, when event can start a
        discussion: it says something that is no task inside a thread which holds an earlier
        complete result of the bot. None otherwise, and when the thread cannot be read. Whether
        the message is a discussion is still `decide`'s call (it may be a "done" for a waiting link)."""
        root, note = event.get("thread_ts"), note_of(text, bot_id)
        if not self.thread or not bot_id or not root or root == event["ts"] or not note:
            return None
        if chat_logic.REREVIEW_WORDS.search(note) or core.tasks.choose(note) != core.tasks.DEFAULT:
            return None
        channel, uid = event["channel"], event["user"]
        try:
            now = float(event["ts"])
            before = sorted((m for m in await self.thread(channel, root) if float(m["ts"]) < now),
                            key=lambda m: float(m["ts"]))            # oldest first
        except Exception as e:
            core.log(f"could not read the Slack thread for a discussion: {type(e).__name__}: {e}")
            return None
        results = [m for m in before if m.get("user") == bot_id and _RESULT_READY.match(m.get("text") or "")]
        if not results:
            return None

        async def get_paper(inbox: Path) -> Path | None:
            found = Earlier()
            await self._thread_paper(before[::-1], bot_id, found)
            paper = next((f for f in found.files if f.content), None)
            if paper is not None and not core.check_file(paper.filename, len(paper.content)):
                path = inbox / chat_logic.safe_name(paper.filename)
                path.write_bytes(paper.content)
                return path
            if found.link:
                return await asyncio.to_thread(self.handler.fetch, found.link, inbox,
                                               requester_is_owner=uid in self.handler.owners)
            return None

        async def discuss() -> None:
            try:
                turns = await self._turns(before, bot_id, results[-RESULTS_READ:])
                turns.append(discussion.Turn(uid, note))
                said = await discussion.told(turns, self.handler.summaries, f"{channel}:{root}")
                reply = await self.discussions.answer(said, get_paper)
            except Exception as e:
                core.log(f"discussion reply failed in Slack channel {channel}: {type(e).__name__}: {e}")
                reply = discussion.SORRY
            try:
                for part in discussion.chunks(to_mrkdwn(reply), TEXT_LIMIT):
                    await self.post(channel, root, part)
            except Exception as e:
                core.log(f"could not post a discussion reply in Slack channel {channel}: {type(e).__name__}: {e}")

        return discuss

    async def _conversation(self, event: Mapping, bot_id: str | None) -> list[discussion.Turn]:
        """The conversation before event for a reply of the small model: the messages addressed
        to the bot and the bot's own, oldest first, results named and not read. Inside a thread
        that is the thread; outside one, the recent messages of the channel or direct message,
        when the adapter can read them. Nothing when Slack refuses (a missing history scope):
        that is logged once per channel and is no error for the requester."""
        channel, root, now = event["channel"], event.get("thread_ts"), float(event["ts"])
        if not bot_id:
            return []
        try:
            if root and root != event["ts"]:
                messages = await self.thread(channel, root) if self.thread else []
            else:
                messages = await self.history(channel) if self.history else []
        except Exception as e:
            core.log_once(self._history_refused, channel, "could not read the conversation in Slack channel "
                          f"{channel} for a reply: {type(e).__name__}: {e}")
            return []
        before = sorted((m for m in messages if float(m["ts"]) < now), key=lambda m: float(m["ts"]))
        if event.get("channel_type") == "im" or core.is_on(READS_ALL_SETTING):
            return await self._turns(before, bot_id, ())     # every allowlisted member's messages, no one else's
        return await self._turns(before, bot_id, (), only=lambda m: f"<@{bot_id}" in (m.get("text") or ""))

    async def _turns(self, messages: Sequence[Mapping], bot_id: str, read: Sequence[Mapping],
                     only: Callable[[Mapping], bool] | None = None) -> list[discussion.Turn]:
        """A thread's messages (oldest first) as the turns of a conversation: the bot's own and
        those of allowlisted members, nobody else's. A result of the bot carries the text of its
        file when it is one of `read`; an older one only names the file and the day it was
        posted. only, if given, says which messages of members count (those addressed to the bot)."""
        turns = []
        for m in messages:
            mine = m.get("user") == bot_id
            if not mine and not (self._may_share(m, bot_id) and (only is None or only(m))):
                continue
            said = [plain(m.get("text")).strip() if mine else note_of(m.get("text"), bot_id) or ""]
            named = list(said)                     # the same turn with its result files named, not read
            for shared in m.get("files") or []:
                name = shared.get("name") or shared.get("title") or "file"
                if not mine:
                    said.append(discussion.attached(name))
                    continue
                if not core.tasks.is_result_file(shared.get("name") or ""):
                    continue
                url = shared.get("url_private_download") or shared.get("url_private")
                data = await self.download(url) if url and any(m is r for r in read) else None
                day = f"{datetime.fromtimestamp(float(m['ts']), timezone.utc):%Y-%m-%d}"
                said.append(discussion.result_text(name, data if data and len(data) <= core.MAX_FILE_BYTES else None, day))
                named.append(discussion.result_text(name, None, day))
            body = "\n".join(part for part in said if part)
            short = "\n".join(part for part in named if part)
            if body:
                turns.append(discussion.Turn(discussion.BOT if mine else m["user"], body,
                                             result=mine and bool(_RESULT_READY.match(m.get("text") or "")),
                                             at=float(m["ts"]), when=float(m["ts"]),
                                             short=short if short != body else None))
        return turns

    async def _reaction(self, call: ReactFn | None, channel: str, ts: str, name: str) -> None:
        """Add or remove one reaction. A refusal (e.g. missing_scope without reactions:write) is
        logged once per channel and otherwise ignored: it costs the requester only the reaction."""
        if call is None:
            return
        try:
            await call(channel, ts, name)
        except Exception as e:
            core.log_once(self._react_refused, channel,
                          f"could not react in Slack channel {channel}: {type(e).__name__}: {e}")

    def _state_reaction(self, channel: str, ts: str) -> core.StateFn | None:
        """The state callback for the request in the message at (channel, ts): it keeps the bot's
        one state reaction on that message in step with the request. None if the front can't react."""
        if self.react is None:
            return None

        async def add(name: str) -> None:
            await self._reaction(self.react, channel, ts, name)

        async def remove(name: str) -> None:
            await self._reaction(self.unreact, channel, ts, name)

        return reactions.state_reaction(STATE_REACTIONS, add, remove)

    def _progress(self, channel: str, thread: str) -> tuple[core.ProgressFn, Callable[[], Awaitable[None]]]:
        """The progress callback for a request answered in thread, and a call that waits until
        the progress updates given to it so far have reached Slack. The callback returns at once;
        the updates are posted one after the other. A post that fails is logged once per channel
        and otherwise ignored: it never stops the task."""
        async def post(text: str) -> None:
            await self.post(channel, thread, quiet(text))

        return progress.serial_poster(post, lambda e: core.log_once(
            self._progress_refused, channel,
            f"could not post a progress update in Slack channel {channel}: {type(e).__name__}: {e}"))

    @staticmethod
    def _brings_a_paper(shared: Sequence[Mapping], text: str) -> bool:
        """True if a message is a task request by what it carries alone, before any download:
        exactly one acceptable file by name and declared size, or no file and a GitHub link."""
        if shared:
            names = [(f.get("name") or f.get("title") or "file", int(f.get("size") or 0)) for f in shared]
            return sum(not core.check_file(*n) for n in names) == 1
        return bool(core.find_github_link(text))

    async def on_event(self, event: Mapping, bot_id: str | None) -> None:
        """Handle one `message` or `app_mention` event. bot_id is the bot's own member ID."""
        event = await self._edited(event, bot_id)
        if event is None or not self._for_me(event, bot_id):
            return
        channel, uid = event["channel"], event["user"]
        if not self.edits.claim((channel, event["ts"])):     # the same message as app_mention and as message
            return
        thread = event.get("thread_ts") or event["ts"]
        timing = replies.start_timing("slack")

        async def send(text: str) -> None:           # only ever a first reply
            await self.post(channel, thread, to_mrkdwn(text))
            timing.sent()

        on_progress, progress_posted = self._progress(channel, thread)
        private = event.get("channel_type") in ("im", "mpim")    # never watched
        paper = {"link": None, "commit": None}       # the GitHub link of the task's paper and its commit

        async def before_fetch(link, task: str) -> None:
            # Asked just before the fetch, so a commit pushed while the review runs is new.
            if task == core.tasks.DEFAULT and self._watching_on(channel, private):
                paper["commit"] = await asyncio.to_thread(self.watching.latest_commit,
                                                          f"{link.owner}/{link.repo}", link.ref)

        def on_link(link, commit: str | None) -> None:
            paper["link"], paper["commit"] = link, commit or paper["commit"]    # the fetch knows best

        async def deliver(label: str, result: core.ReviewResult) -> None:
            await progress_posted()                  # the result is the last message of the task
            await self._send_review(channel, thread, uid, label, result, private=private,
                                    link=paper["link"], commit=paper["commit"])

        async def control(word: tuple[str, str]) -> str:
            return await asyncio.to_thread(self.watching.control, WATCH_PLATFORM, channel, thread, word,
                                           self.clock(), on=self._watching_on(channel, private))

        async def conversation() -> list[discussion.Turn]:
            return await self._conversation(event, bot_id)

        if not self.handler.permits(uid):            # before any download
            # The owner may always stop tasks ("stop", "stop all") and say "deadline <date>" and
            # "stop watching", and nothing else.
            stopped = await self.handler.owner_only(uid, plain(event.get("text")), attached=bool(event.get("files")),
                                                    bot_name=bot_id, place=channel)
            if stopped:
                await send(stopped)                           # fixed text, from what the queue did
                return
            if self.watching is not None and uid in self.handler.owners:
                word = chat_logic.owner_word(PLATFORM, plain(event.get("text")), attached=bool(event.get("files")),
                                             bot_name=bot_id)
                if word:
                    await send(await control(word))           # fixed text: no model call
                    return
            await send(self.handler.refusal(uid))
            print(f"refused Slack user {uid}: not on the allowlist")
            return
        text = plain(event.get("text"))
        on_state = self._state_reaction(channel, event["ts"])
        if on_state and self._brings_a_paper(event.get("files") or [], text):
            on_state(core.RECEIVED)                  # the eyes go on before the download
            await asyncio.sleep(0)
        try:
            files, failed = await self._files(event.get("files") or [])
            has_paper = bool(files or failed or core.find_github_link(text) or core.has_overleaf_link(text))
            found = await self._earlier(event, bot_id, text, has_paper)
        except BaseException:
            core.report(on_state, core.DROPPED)
            raise
        from_thread = bool(found.files or found.failed or found.link)
        word = watching.control_word(note_of(text, bot_id)) if self.watching is not None else None
        discuss = None if has_paper or from_thread or word else await self._discussion(event, bot_id, text)
        await self.handler.handle(uid, text, files or found.files, failed or found.failed, send, deliver,
                                  bot_name=bot_id, previous=found.previous, earlier_link=found.link,
                                  earlier=from_thread, place=channel, on_state=on_state,
                                  on_progress=on_progress, discuss=discuss,
                                  control=control if self.watching is not None else None,
                                  on_link=on_link, before_fetch=before_fetch, conversation=conversation,
                                  where=f"{channel}:{event.get('thread_ts') or ''}",
                                  channel_at=float(event["ts"]) if event.get("channel_type") != "im"
                                  and event.get("thread_ts") in (None, event["ts"]) else None)

    def _watching_on(self, channel: str, private: bool = False) -> bool:
        """True where the owner turned watching on. Never in a direct message, whatever the setting says."""
        return (self.watching is not None and channel in self.watch_channels and not private
                and not channel.startswith("D"))

    async def _send_review(self, channel: str, thread: str, uid: str, label: str,
                           result: core.ReviewResult, *, private: bool = False, link: object = None,
                           commit: str | None = None) -> None:
        """Post a result in its thread. A complete review where watching is on ends with the
        line that says the paper is now watched, and is recorded once it is posted; elsewhere
        the first one of a channel ends with the line that watching exists."""
        stem = re.sub(r"[^\w.-]+", "_", Path(label).stem)[:80]
        head = f"{_head(uid, result.task, not result.is_error)} for `{quiet(label)}`."
        if len(result.text) <= 1800 and result.is_error:
            await self.post(channel, thread, f"{head}\n{quiet(result.text)}")
            return
        watch, closing = False, ""
        if self.watching is not None and not result.is_error and result.task == core.tasks.DEFAULT and not private:
            watch = self._watching_on(channel)
            closing = watching.WATCHED_LINE if watch else await self._exists_line(channel)
        end = f"\n{closing}" if closing else ""
        if result.is_error:                          # a long failed result: what happened, in the message
            end = f"\n{quiet(chat_logic.said_on_failure(result))}"
        try:
            await self.upload(channel, thread, core.tasks.filename(result.task, stem), result.text, head + end)
        except Exception as e:                       # e.g. no files:write scope: the review is not lost
            print(f"Slack file upload failed ({e!r}); posting the result as text")
            await self.post(channel, thread, f"{head} I couldn't upload it as a file, so here it is as text.{end}")
            for part in discussion.chunks(quiet(result.text), TEXT_LIMIT):    # it may quote the paper
                await self.post(channel, thread, part)
        if watch:
            await self._record(channel, thread, label, result, link, commit)

    async def _exists_line(self, channel: str) -> str:
        """The line that watching exists, the first time it is asked for a channel; "" after that."""
        try:
            first = await asyncio.to_thread(self.watching.once, WATCH_PLATFORM, channel, watching.TOLD)
        except Exception as e:
            core.log(f"could not use the watched papers for Slack channel {channel}: {type(e).__name__}: {e}")
            return ""
        return watching.EXISTS_LINE if first else ""

    async def _record(self, channel: str, thread: str, label: str, result: core.ReviewResult, link: object,
                      commit: str | None) -> None:
        """The review posted in thread makes its paper a watched paper. commit: the commit of
        the repository that was fetched for it, when known. Never raises: the review is posted
        already."""
        try:
            try:
                url = await self.permalink(channel, thread) if self.permalink else ""
            except Exception as e:
                core.log(f"could not get the link to a review in Slack channel {channel}: {type(e).__name__}: {e}")
                url = ""
            url = url or f"https://slack.com/archives/{channel}/p{thread.replace('.', '')}"
            await asyncio.to_thread(
                self.watching.record_review, platform=WATCH_PLATFORM, channel=channel, thread=thread,
                name=quiet(label), review=result.text, link=url, now=self.clock(),
                repository=f"{link.owner}/{link.repo}" if link is not None else None,
                branch=link.ref if link is not None else None, commit=commit)
        except Exception as e:
            core.log(f"could not record the review in Slack channel {channel} as a watched paper: "
                     f"{type(e).__name__}: {e}")

    async def tick(self) -> None:
        """Post what is due for the watched papers now: the introduction of each channel that
        has not had it, then what `Watching.tick` returns. Only for Slack channels that have
        watching on; a message for any other place is dropped and counts as sent. Each message
        that was posted is confirmed to `Watching`; a post that fails is logged (once per channel
        and kind until it works), the others still go out, and a later round gets it again."""
        if self.watching is None:
            return
        channels = {c for c in self.watch_channels if self._watching_on(c)}
        due = await asyncio.to_thread(self.watching.introductions, WATCH_PLATFORM, channels)
        due += await asyncio.to_thread(self.watching.tick, self.clock())
        for message in due:
            failed = (message.kind, message.channel)
            try:
                if message.platform == WATCH_PLATFORM and message.channel in channels:
                    await self.post(message.channel, message.thread, quiet(message.text))
                await asyncio.to_thread(self.watching.confirm, message, self.clock())
                self._due_refused.discard(failed)
            except Exception as e:
                core.log_once(self._due_refused, failed, f"could not post the {message.kind} in Slack channel "
                                                         f"{message.channel}: {type(e).__name__}: {e}")
