"""The Slack side of bot/chat_logic.py, free of Slack's SDK so it runs in tests.

`decide` and `Handler` are the shared ones, set up with the Slack settings, wording and
mention format. `Front` turns one Slack event (a dict) into a call to `Handler`: it drops
events that are not for the bot, handles a message once even when Slack sends it as both
`app_mention` and `message`, refuses strangers before any download, downloads the one paper,
and posts first replies and the result in a thread on the requester's message. A message that
asks for a task carries one state reaction of the bot (bot/reactions.py): eyes as soon as it is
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
bot/slack_bot.py is the thin adapter that connects to Slack and gives `Front` its
callables: download a file, post a message, upload a file, read a thread, add a reaction,
remove a reaction.
"""

from __future__ import annotations

import asyncio
import html
import re
import urllib.parse
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable, Mapping, Sequence

import chat_logic
import core
import discussion
import reactions
import replies
from chat_logic import CONSENT_NOTE, NO_EARLIER_REVIEW, NOTHING_WAITING, Action

# The shared wording is re-exported so the adapter and the tests only import this module.
__all__ = ["CONSENT_NOTE", "NO_EARLIER_REVIEW", "NOTHING_WAITING", "Action", "Front", "Handler", "decide",
           "is_slack_file_url", "missing_settings", "note_of", "plain", "to_mrkdwn"]

HELP = ("Send me a paper in a direct message, or @mention me with it in a channel I've been added to: attach "
        "a .pdf, .docx, .tex, or a .zip of the LaTeX source, or paste a GitHub repo link "
        "(e.g. https://github.com/user/repo/tree/main/paper). Say what you want done with it: a review "
        "(the default), or \"summarize\", \"check the writing\" or \"check the references\". "
        "Anything else you write goes to the reviewer as a note. To have a new version compared with my last "
        "review, send it with the word \"re-review\"; to have the paper of a thread reviewed again, say "
        f"\"re-review\" in that thread. {CONSENT_NOTE}")
NOT_ALLOWED = "Sorry, you're not on this bot's allowlist. To be added, send its owner your Slack member ID: `{id}`"
REREVIEW_NEEDS_PAPER = ("I couldn't find an earlier paper in this thread to review again. Send the new version (the "
                        "file or the repository link) in the same message as the word \"re-review\", and I'll "
                        "compare it with my last review.")
CANT_DOWNLOAD = "I couldn't download `{name}` from Slack. Please send it again, or send it to me in a direct message."
SETTINGS = ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN")
TEXT_LIMIT = 3500          # characters per message when a review or a discussion reply is posted as text
RESULTS_READ = 3           # the latest results of a thread whose files are read for a discussion
_SLACK_HOSTS = ("slack.com", "slack-files.com", "slack-gov.com")   # where Slack serves url_private
_LINK = re.compile(r"<((?:https?://|mailto:)[^|>\s]+)(?:\|[^>]*)?>")

DownloadFn = Callable[[str], Awaitable[bytes | None]]            # (url) -> the bytes, None if it failed
PostFn = Callable[[str, str, str], Awaitable[object]]            # (channel, thread_ts, text)
UploadFn = Callable[[str, str, str, str, str], Awaitable[object]]   # (channel, thread_ts, filename, content, comment)
# (channel, the thread's root ts) -> the thread's messages as Slack's dicts; raises if Slack refuses.
ThreadFn = Callable[[str, str], Awaitable[Sequence[Mapping]]]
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


def to_mrkdwn(text: str) -> str:
    """Text written with **bold** as Slack shows it (*bold*). A first reply is partly written by
    a model from the requester's words, so it must not notify a whole channel or a group."""
    return re.sub(r"\*\*(.+?)\*\*", r"*\1*", quiet(text))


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
    note_of=note_of)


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


# The same for a complete result of any task, and the file it was uploaded as.
_RESULT_READY = re.compile(r"^<@\w+> (?:%s)\b" % "|".join(
    re.escape(core.tasks.status(name, True)) for name in core.tasks.NAMES))


def _is_result_file(shared: Mapping) -> bool:
    name = shared.get("name") or ""
    return name.endswith(".md") and any(name.startswith(core.tasks.filename(task, "")[:-len(".md")])
                                        for task in core.tasks.NAMES)


class Front:
    """Feeds Slack events to a Handler and sends what it says back to Slack."""

    def __init__(self, handler: chat_logic.Handler, *, download: DownloadFn, post: PostFn,
                 upload: UploadFn, thread: ThreadFn | None = None, react: ReactFn | None = None,
                 unreact: ReactFn | None = None, discussions: discussion.Discussions | None = None) -> None:
        self.handler, self.download, self.post, self.upload = handler, download, post, upload
        self.thread, self.react, self.unreact = thread, react, unreact
        self.discussions = discussions or discussion.Discussions()   # a fake discussion function in tests
        self._react_refused: set[str] = set()        # channels where a refused reaction was already logged
        self._progress_refused: set[str] = set()     # the same for a refused progress update
        self._seen: deque[tuple[str, str]] = deque(maxlen=500)   # (channel, ts) of the messages handled
        # Member IDs of test bots: the only bots answered, and they still have to be on the allowlist.
        self.test_bots = core.id_set("SLACK_TEST_BOT_IDS")

    def _for_me(self, event: Mapping, bot_id: str | None) -> bool:
        """True for a requester's own message that is a direct message or mentions the bot."""
        if event.get("subtype") not in (None, "file_share"):   # edits, deletions, joins, bot_message, ...
            return False
        if not event.get("user") or event["user"] == bot_id:
            return False
        if event.get("bot_id") and event["user"] not in self.test_bots:
            return False
        if not event.get("channel") or not event.get("ts"):
            return False
        return (event.get("type") == "app_mention" or event.get("channel_type") == "im"
                or bool(bot_id and f"<@{bot_id}" in (event.get("text") or "")))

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
            print(f"could not use the Slack thread for a re-review: {type(e).__name__}: {e}"[:300])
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
            print(f"could not read the Slack thread for a discussion: {type(e).__name__}: {e}"[:300])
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
                reply = await self.discussions.answer(discussion.transcript(turns), get_paper)
            except Exception as e:
                print(f"discussion reply failed in Slack channel {channel}: {type(e).__name__}: {e}"[:300])
                reply = discussion.SORRY
            try:
                for part in discussion.chunks(to_mrkdwn(reply), TEXT_LIMIT):
                    await self.post(channel, root, part)
            except Exception as e:
                print(f"could not post a discussion reply in Slack channel {channel}: {type(e).__name__}: {e}"[:300])

        return discuss

    async def _turns(self, messages: Sequence[Mapping], bot_id: str, read: Sequence[Mapping]) -> list[discussion.Turn]:
        """A thread's messages (oldest first) as the turns of a conversation: the bot's own and
        those of allowlisted members, nobody else's. A result of the bot carries the text of its
        file when it is one of `read`; an older one only names the file."""
        turns = []
        for m in messages:
            mine = m.get("user") == bot_id
            if not mine and not self._may_share(m, bot_id):
                continue
            said = [plain(m.get("text")).strip() if mine else note_of(m.get("text"), bot_id) or ""]
            for shared in m.get("files") or []:
                name = shared.get("name") or shared.get("title") or "file"
                if not mine:
                    said.append(f"[attached: {name}]")
                    continue
                if not _is_result_file(shared):
                    continue
                url = shared.get("url_private_download") or shared.get("url_private")
                data = await self.download(url) if url and any(m is r for r in read) else None
                if data and len(data) <= core.MAX_FILE_BYTES:
                    said.append("\n" + data.decode("utf-8", errors="replace").strip())
                else:
                    said.append(f"[result file {name}]")
            body = "\n".join(part for part in said if part)
            if body:
                turns.append(discussion.Turn("bot" if mine else m["user"], body,
                                             result=mine and bool(_RESULT_READY.match(m.get("text") or ""))))
        return turns

    async def _reaction(self, call: ReactFn | None, channel: str, ts: str, name: str) -> None:
        """Add or remove one reaction. A refusal (e.g. missing_scope without reactions:write) is
        logged once per channel and otherwise ignored: it costs the requester only the reaction."""
        if call is None:
            return
        try:
            await call(channel, ts, name)
        except Exception as e:
            if channel not in self._react_refused:
                self._react_refused.add(channel)
                print(f"could not react in Slack channel {channel}: {type(e).__name__}: {e}"[:300])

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
        posting: list[asyncio.Task] = []

        async def post(text: str, after: asyncio.Task | None) -> None:
            if after is not None:
                await after
            try:
                await self.post(channel, thread, quiet(text))
            except Exception as e:
                if channel not in self._progress_refused:
                    self._progress_refused.add(channel)
                    print(f"could not post a progress update in Slack channel {channel}: "
                          f"{type(e).__name__}: {e}"[:300])

        def on_progress(text: str) -> None:
            posting.append(asyncio.ensure_future(post(text, posting[-1] if posting else None)))

        async def posted() -> None:
            if posting:
                await asyncio.wait(posting)

        return on_progress, posted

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
        if not self._for_me(event, bot_id):
            return
        channel, uid = event["channel"], event["user"]
        if (channel, event["ts"]) in self._seen:     # the same message as app_mention and as message
            return
        self._seen.append((channel, event["ts"]))
        thread = event.get("thread_ts") or event["ts"]
        timing = replies.start_timing("slack")

        async def send(text: str) -> None:           # only ever a first reply
            await self.post(channel, thread, to_mrkdwn(text))
            timing.sent()

        on_progress, progress_posted = self._progress(channel, thread)

        async def deliver(label: str, result: core.ReviewResult) -> None:
            await progress_posted()                  # the result is the last message of the task
            await self._send_review(channel, thread, uid, label, result)

        if not self.handler.permits(uid):            # before any download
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
        discuss = None if has_paper or from_thread else await self._discussion(event, bot_id, text)
        await self.handler.handle(uid, text, files or found.files, failed or found.failed, send, deliver,
                                  bot_name=bot_id, previous=found.previous, earlier_link=found.link,
                                  earlier=from_thread, place=channel, on_state=on_state,
                                  on_progress=on_progress, discuss=discuss)

    async def _send_review(self, channel: str, thread: str, uid: str, label: str,
                           result: core.ReviewResult) -> None:
        stem = re.sub(r"[^\w.-]+", "_", Path(label).stem)[:80]
        head = f"{_head(uid, result.task, not result.is_error)} for `{quiet(label)}`."
        if len(result.text) <= 1800 and result.is_error:
            await self.post(channel, thread, f"{head}\n{result.text}")
            return
        try:
            await self.upload(channel, thread, core.tasks.filename(result.task, stem), result.text, head)
        except Exception as e:                       # e.g. no files:write scope: the review is not lost
            print(f"Slack file upload failed ({e!r}); posting the result as text")
            await self.post(channel, thread, f"{head} I couldn't upload it as a file, so here it is as text.")
            for start in range(0, len(result.text), TEXT_LIMIT):
                await self.post(channel, thread, result.text[start:start + TEXT_LIMIT])
