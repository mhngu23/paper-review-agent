"""The Zalo side of bot/chat_logic.py: the Zalo settings and wording, what an update from Zalo
says, and how a result is posted there. Free of any network call, so it runs in tests;
bot/zalo_bot.py is the thin adapter that polls Zalo and hands each update to `Front.on_update`.

Written from Zalo's documentation (bot.zaloplatforms.com/docs, read on 2026-12-25) and not yet
run against Zalo. What differs from the other chat apps:

- A file arrives as an event of its own, with an address to download it from and, as far as the
  documentation says, without the words that belong to it. So `Front` puts the two together: a
  file is held for NOTE_SECONDS, and what its sender writes in that time is its note; a request
  written shortly before a file is the note of that file, also when it could start on an earlier
  file: it waits as long for a new one. Which words are a note is `_is_note`.
- The bot can't read earlier messages. chat_logic.RememberingHandler keeps the turns in memory,
  and `Front` the address of the paper a requester sent last (never the paper), so that
  "check the references" after a review works without sending the file again, for as long as
  Zalo serves it. "re-review" waits for a new file, or fetches a repository again.
- There are no threads and no reactions. In a private chat the progress updates are messages. In
  a group Zalo gives the bot only messages that mention it or reply to it (docs/adr/0001).
- A message holds 2000 characters. A longer result is sent as a .txt file: Zalo takes no .md.
- Every message sent counts against a monthly quota, so a stranger is refused once an hour.
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable, Mapping, Protocol

import chat_logic
import core
import discussion
import progress
import replies
from chat_logic import CONSENT_NOTE

SETTINGS = ("ZALO_BOT_TOKEN",)
TEXT_LIMIT = 2000               # characters of one message or caption, as Zalo documents it
NOTE_SECONDS = 20.0             # how long a file waits for the words that belong to it
REQUEST_SECONDS = 600.0         # how long a request for a task waits for its paper
REMARK_SECONDS = 120.0          # the same for words that name no task
PAPER_SECONDS = 24 * 3600.0     # how long the address of the paper sent last is remembered
REFUSAL_SECONDS = 3600.0        # a stranger is refused once in this time

HELP = chat_logic.HELP.format(
    where="in this chat. In a group, mention me and use a GitHub link",
    again="say \"re-review\", then send the new file. I compare it with my last review",
    more="- A file and your words are separate messages on Zalo: write what you want right after the file, "
         "or just before it.\n",
    consent=CONSENT_NOTE)
HOW = ("Send me a paper as a file or a GitHub link and I'll review it. Say \"help\" for the rest.")
FACTS = f"""\
- A requester reaches me in a private chat, or in a group by mentioning me or replying to me. A file has to come in a private chat; a GitHub link works in both.
- A file and its note are two messages on Zalo. After a file I wait about {NOTE_SECONDS:.0f} seconds for the note, then start a review; "stop" in that time means the task does not start. A request sent just before the file counts too.
- A request without a paper is for the paper sent last. When that is a file, I say so and wait about {NOTE_SECONDS:.0f} seconds first, in case a new paper comes; "stop" in that time takes the request back.
- A GitHub link sent while a file waits for its note replaces that file.
- The result is posted in the chat where the task was asked for: as a message when it is short, else as a .txt file. In a private chat I also post progress updates while the task runs.
- I can't read earlier messages on Zalo. For another task on the paper sent last I use the download address Zalo gave me, which I remember for a day at most and which may stop working before that. Then the file has to be sent again.
- For a re-review: say "re-review", then send the new file. I compare it with my last review of yours, which I remember until I am restarted.
- There are no threads on Zalo, no reactions that show where a task stands, no discussion of a result and no watching of papers. I can't read pictures or voice messages, and I don't see it when a message is edited."""
READS = ("To follow a conversation I keep what was said to me in it and what I answered in memory until I am "
         "restarted. Nothing of it is written to disk, and of a result only that it was posted.")
NOT_ALLOWED = ("You're not on my allowlist, so I can't take requests from you. Ask the bot's owner to add your "
               "Zalo ID: `{id}`.")
NEEDS_PAPER = "Send me the paper now, as a file or a GitHub link, and I'll do that. For a re-review, send the new version."
CANT_DOWNLOAD = "I couldn't download `{name}` from Zalo. Please send the file again, or a GitHub link."
HELD = ("Got `{name}`. I'll start a full review in about {seconds:.0f} seconds. Want a summary, a writing check or a "
        "reference check instead, or a focus on one part? Tell me now.")
# A request was written without a paper, and a file was sent earlier.
ASKED = ("I'll start a {noun} of `{name}`, the paper you sent last, in about {seconds:.0f} seconds. If you mean a new "
         "paper, send it now. Say \"stop\" if you want neither.")
REPLACED = "OK, I won't start on `{old}`. I'll take `{new}` instead."
# What somebody is told who asks for a request that waits. {What} as in chat_logic.STILL_PREPARING.
WAITS_FOR_NOTE = "{What} hasn't started yet. I'm waiting a moment for your note."
WAITS_FOR_PAPER = "{What} hasn't started yet. I'm waiting a moment in case you send a new paper."
NOT_READ = ("There's nothing I can read in that message. I take text, a GitHub link, or a paper as a .pdf, .docx, "
            ".tex or .zip file. If you did send one of those, Zalo didn't pass it on: try it as a .zip or a GitHub "
            "link.")
RESULT_REFUSED = ("The {noun} of `{label}` has ended, but Zalo refused to post all of the result here (error {code}). "
                  "Ask the bot's owner to look into it.")
RESULT_GOES = "The result will be posted in the chat where the task was asked for."
AI_LABEL = "Written by an AI model."


class ZaloError(Exception):
    """Zalo refused a call, or it could not be made. Never holds the address of the call, which
    contains the token."""

    def __init__(self, code: int | None, description: str = "") -> None:
        super().__init__(f"Zalo error {code}: {description}" if code else description)
        self.code = code


NO_UPDATE, BAD_TOKEN = 408, 401         # Zalo's error codes that the polling loop knows


class Api(Protocol):
    """What `Front` needs of Zalo (bot/zalo_bot.Zalo; a fake in tests). All but download raise
    ZaloError; download gives None for a file that cannot be had, and stops at one byte more
    than core.MAX_FILE_BYTES."""
    async def send_message(self, chat: str, text: str) -> None: ...
    async def send_file(self, chat: str, name: str, data: bytes, caption: str) -> None: ...
    async def typing(self, chat: str) -> None: ...
    async def download(self, url: str) -> bytes | None: ...


def missing_settings(env: Mapping[str, str]) -> list[str]:
    """The settings python bot/zalo_bot.py can't start without and that env doesn't have."""
    def unset(value: str) -> bool:      # empty, or still the "..." placeholder from .env.example
        return not value or value.endswith("...")
    return [name for name in SETTINGS if unset((env.get(name) or "").strip())]


def note_of(text: str | None, bot_name: str | None = None) -> str | None:
    """The message text without the bot's "@name"; None if nothing is left."""
    text = " ".join((text or "").split())
    name = " ".join((bot_name or "").split())
    if name:
        text = re.sub(rf"@{re.escape(name)}(?!\w)", " ", text, flags=re.IGNORECASE)
    return " ".join(text.split()) or None


# ZALO_ALLOWED_USER_IDS / ZALO_OWNER_USER_IDS hold Zalo user IDs (from.id); an empty allowlist = nobody.
PLATFORM = chat_logic.Platform(
    allowed_env="ZALO_ALLOWED_USER_IDS", owners_env="ZALO_OWNER_USER_IDS", empty_allows_anyone=False,
    help=HELP, not_allowed=NOT_ALLOWED, rereview_needs_paper=NEEDS_PAPER, cant_download=CANT_DOWNLOAD,
    note_of=note_of, how=HOW, facts=FACTS, reads=READS, result_goes=RESULT_GOES,
    task_word_asks_for_paper=True)


class Handler(chat_logic.RememberingHandler):
    """chat_logic.RememberingHandler with the Zalo settings and wording."""

    def __init__(self, queue: core.ReviewQueue, *, fetch=core.fetch_github, clock=None) -> None:
        super().__init__(PLATFORM, queue, fetch=fetch, clock=clock)


@dataclass(frozen=True)
class Shared:
    """A file somebody sent: its name, its size as Zalo gave it (0: not given) and its address."""
    name: str
    size: int
    url: str


@dataclass(frozen=True)
class Message:
    """What an update says. readable: False for a message whose content the bot can't use."""
    id: str
    chat: str
    group: bool
    uid: str
    name: str
    text: str
    file: Shared | None = None
    readable: bool = True


def read(update: object) -> Message | None:
    """The message in an update; None for one that needs no answer (a sticker, a bot's message,
    an update without a message or of an unknown shape)."""
    message = update.get("message") if isinstance(update, Mapping) else None
    if not isinstance(message, Mapping):
        return None
    sender, chat = message.get("from"), message.get("chat")
    if not isinstance(sender, Mapping) or not isinstance(chat, Mapping) or sender.get("is_bot"):
        return None
    uid, place = str(sender.get("id") or ""), str(chat.get("id") or "")
    event = str(update.get("event_name") or "")
    if not uid or not place or event == "message.sticker.received":
        return None
    text = str(message.get("text") or message.get("caption") or "")
    link = str(message.get("link_url") or "")
    # The address of a link with a preview, unless its caption holds a repository link already.
    if link and link not in text and not core.find_github_link(text):
        text = f"{link} {text}"
    shared, url = None, str(message.get("file_url") or "")
    if url:
        size = message.get("file_size")
        shared = Shared(str(message.get("file_name") or "paper"), size if isinstance(size, int) else 0, url)
    return Message(id=str(message.get("message_id") or ""), chat=place, group=chat.get("chat_type") == "GROUP",
                   uid=uid, name=str(sender.get("display_name") or uid), text=text.strip(), file=shared,
                   readable=bool(shared) or bool(text.strip()) and not message.get("photo_url"))


class _NoFile(Exception):
    """The file cannot be had: `args[0]` is what its sender is told."""


def _looks_like(name: str, data: bytes) -> bool:
    """False if the first bytes are not those of the file's type. A .tex file can be any text."""
    kind = Path(name).suffix.lower()
    if kind == ".pdf":
        return b"%PDF" in data[:1024]                        # readers allow some bytes before it
    return data.startswith(b"PK") if kind in (".docx", ".zip") else True


class _Paper:
    """A shared file as chat_logic.Handler takes it: it saves itself. The bytes are held in
    memory only, until they are saved to the job's folder or the paper is dropped."""

    def __init__(self, shared: Shared, download: Callable[[str], Awaitable[bytes | None]]) -> None:
        self.filename, self.declared_size = shared.name, shared.size or 1
        self._shared, self._download = shared, download
        self._data: asyncio.Task | None = None

    def start(self) -> None:
        """Begin the download: Zalo does not promise that the address works for long."""
        if self._data is None:
            self._data = asyncio.ensure_future(self._download(self._shared.url))

    def drop(self) -> None:
        if self._data is not None:
            self._data.cancel()
            self._data = None

    async def save(self, path: Path) -> None:
        self.start()
        try:
            data = await self._data
        finally:
            self._data = None
        if not data:
            raise _NoFile(CANT_DOWNLOAD.format(name=self.filename))
        refused = core.check_file(self.filename, len(data))
        if refused:
            raise _NoFile(refused)
        if not _looks_like(self.filename, data):             # e.g. an error page of the file's host
            core.log("Zalo: a download was not used: its first bytes are not those of its file type")
            raise _NoFile(CANT_DOWNLOAD.format(name=self.filename))
        path.write_bytes(data)


@dataclass
class _Held:
    """A file that waits for its note, which `prep` gets (chat_logic.Preparing)."""
    papers: list[_Paper]
    prep: chat_logic.Preparing
    asking: asyncio.Lock = field(default_factory=asyncio.Lock)    # held while the model is asked about words that came


Key = tuple[str, str]           # (chat, requester)


class Front:
    """What the bot does with each update. api is Zalo. bot_name is the bot's name as a mention in
    a group shows it, taken out of a message there."""

    def __init__(self, handler: Handler, api: Api, *, bot_name: str | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.handler, self.api, self.bot_name, self.clock = handler, api, bot_name, clock
        self.held: dict[Key, _Held] = {}
        self.asked: dict[Key, chat_logic.Preparing] = {}     # a request that waits for a new paper before it takes the last
        self.said: dict[Key, tuple[str, float]] = {}         # words that may be the note of the next paper, until when
        self.papers: dict[Key, tuple[object, float]] = {}    # the paper sent last (Shared or a GitHub link), until when
        self.reviewed: dict[str, str] = {}                   # requester -> the paper their last review is of
        self.refused: dict[str, float] = {}                  # stranger -> when they may be refused again
        self._background: set[asyncio.Task] = set()

    async def on_update(self, update: object) -> None:
        """Deal with one update. Never raises: what went wrong is logged, without the message."""
        try:
            message = read(update)
            if message is not None:
                await self._on_message(message)
        except Exception as e:
            core.log(f"Zalo: a message could not be handled: {type(e).__name__}: {e}")

    async def _on_message(self, message: Message) -> None:
        if message.id and not self.handler.edits.claim((message.chat, message.id)):
            return
        if not self.handler.permits(message.uid):
            # An owner who is not on the allowlist may stop tasks, and nothing else.
            stopped = await self.handler.owner_only(message.uid, message.text, bot_name=self.bot_name, place=message.chat,
                                                    attached=bool(message.file) or not message.readable)
            if stopped:
                await self._send(message.chat, stopped)
                return
            if self.refused.get(message.uid, 0.0) <= self.clock():
                self.refused[message.uid] = self.clock() + REFUSAL_SECONDS
                await self._send(message.chat, self.handler.refusal(message.uid))
            return
        if not message.readable:
            await self._send(message.chat, NOT_READ)
        elif message.file:
            await self._on_file(message)
        else:
            await self._on_text(message)

    # ---------- a file and its note ----------

    async def _is_note(self, uid: str, note: str) -> bool:
        """True if words sent next to a file say what to do with it: a request for a task, a
        focus, any remark. Thanks, a request for help, "done" for a link that waits on an
        invitation, and a question that asks for no task are messages of their own. The small
        model is asked about a question whose words name no task ("bạn tóm tắt được không?"). When
        it does not answer, the question counts as the note, so that the first reply says that the
        choice was lost (chat_logic.TASK_UNSURE) and no request is dropped in silence."""
        words = chat_logic.meaning(note)
        if words.asks_for_task:
            return True
        if words.thanks or words.help or (words.done and uid in self.handler.pending):
            return False
        if "?" in note:
            task, lost = await replies.choose_task(note)
            return lost or (task or core.tasks.DEFAULT) != core.tasks.DEFAULT
        return True

    async def _said_before(self, key: Key) -> str | None:
        """The note a requester wrote before the paper that has now come, if they did."""
        words, until = self.said.pop(key, ("", 0.0))
        if not words or self.clock() > until:
            return None
        if not chat_logic.meaning(words).asks_for_task and replies.focus_of(words) is None:
            return None                                      # a greeting
        return words if await self._is_note(key[1], words) else None

    async def _words_before(self, key: Key, own: str | None) -> str | None:
        """The words written before the paper that has now come and that belong to it. own: the
        words that came with it. When they name a task they are the request, and earlier ones are
        dropped; otherwise an earlier request still counts, and an earlier remark only without them."""
        asked, (words, until) = self._take_request(key), self.said.get(key, ("", 0.0))
        if own and chat_logic.meaning(own).asks_for_task:
            self.said.pop(key, None)
            return None
        if self.clock() <= until and chat_logic.meaning(words).asks_for_task:     # said after `asked`
            asked = words
        if asked or own:
            self.said.pop(key, None)
            return asked
        return await self._said_before(key)

    def _take_request(self, key: Key) -> str | None:
        """The request that waits for a new paper, if one does: it no longer starts on the last one."""
        prep = self.asked.pop(key, None)
        if prep is None or prep.stopped:
            return None
        prep.stop()
        return prep.action.note

    def _prepare(self, message: Message, label: str, note: str | None, **more) -> chat_logic.Preparing:
        """Register a request that waits here, so that "stop", the owner's stop and a question about
        it find it as they find any other (chat_logic.Handler.prepare)."""
        action = chat_logic.Action("review", note, task=chat_logic.meaning(note).task)
        return self.handler.prepare(message.uid, chat_logic.Preparing(
            action, label, message.chat, tell=lambda text: self._say(message.chat, text), **more))

    async def _on_file(self, message: Message) -> None:
        """Hold a file until its note is there or NOTE_SECONDS have passed, then hand both to the
        handler. A second file in that time joins the first: the handler asks for one paper."""
        key, shared = (message.chat, message.uid), message.file
        paper = _Paper(shared, self.api.download)
        if core.check_file(shared.name, shared.size):        # refused as it is: no wait, no download
            asked = self._take_request(key)
            if asked:                                        # it was meant for a new paper: for the next one
                self._remember_words(key, asked)
            await self._handle(message, message.text, [paper])
            return
        paper.start()
        held = self.held.get(key)
        if held is not None and not held.prep.stopped:
            held.papers.append(paper)
            return
        self.papers[key] = (shared, self.clock() + PAPER_SECONDS)
        own = note_of(message.text, self.bot_name)
        prep = self._prepare(message, shared.name, own, stands=WAITS_FOR_NOTE)
        held = self.held[key] = _Held([paper], prep)
        try:
            before = await self._words_before(key, own)
            if before and not prep.changed.is_set():
                note = f"{own} {before}" if own else before
                prep.renote(note, chat_logic.meaning(note).task)
            if not prep.action.note and not prep.stopped and self.handler.queue.standing(message.uid) is None:
                self._typing(message.chat)
                await self._try_say(message.chat, HELD.format(name=shared.name, seconds=NOTE_SECONDS))
                try:
                    await asyncio.wait_for(prep.changed.wait(), NOTE_SECONDS)
                except TimeoutError:                         # words that came in time still count
                    async with held.asking:
                        pass
        finally:
            if self.held.get(key) is held:
                del self.held[key]
            self.handler.prepared(message.uid, prep)         # `_handle` registers it anew, with nothing in between
        try:
            if not prep.stopped:
                await self._handle(message, prep.action.note, held.papers)
            elif self.papers.get(key, (None,))[0] is shared:
                del self.papers[key]                         # it was taken back: not the paper sent last
        finally:
            for paper in held.papers:
                paper.drop()

    async def _on_text(self, message: Message) -> None:
        key, note = (message.chat, message.uid), note_of(message.text, self.bot_name)
        if core.find_github_link(message.text):
            await self._on_link(message, key, note)
            return
        word = chat_logic.stop_word(note)
        if word and word[0] != "restart":
            self.said.pop(key, None)                         # a request that was waiting for its paper is taken back
        elif note:
            if key in self.held and await self._for_held(message, key, note):
                return
            if await self._for_request(message, key, note, word):
                return
        files, extra = self._earlier(key, note)
        if note and not extra and not (word and self.handler.has_task(message.uid)):
            self._remember_words(key, note)
        await self._handle(message, message.text, files, **extra)

    async def _on_link(self, message: Message, key: Key, note: str | None) -> None:
        """A repository link is a paper of its own: it takes the place of a file that waits for its
        note, and the words around it are its note."""
        link, own, held = core.find_github_link(message.text), core.without_github_link(note), self.held.get(key)
        prep = self._prepare(message, link.label, own, fetching=False)
        try:
            if held is not None and not held.prep.stopped:
                held.prep.stop()
                await self._try_say(message.chat, REPLACED.format(old=held.papers[0].filename, new=link.label))
            words = await self._words_before(key, own)
        finally:
            self.handler.prepared(message.uid, prep)         # `_handle` registers it anew, with nothing in between
        if prep.stopped:
            return
        if prep.changed.is_set():                            # a new note came meanwhile
            words = prep.action.note
        await self._handle(message, f"{message.text} {words}" if words else message.text, [])

    async def _for_held(self, message: Message, key: Key, note: str) -> bool:
        """Deal with words that came while a file of the same requester waits for its note. False
        if they are a message of their own; the file then goes on waiting."""
        word = chat_logic.stop_word(note)                    # only a new request: the handler has the others
        held = self.held[key]
        async with held.asking:
            if word is None and not await self._is_note(message.uid, note):
                return False
            if held.prep.stopped or self.held.get(key) is not held:    # stopped or started while the model was asked
                return False
            note = word[1] if word else note
            held.prep.renote(note, chat_logic.meaning(note).task)
        return True

    async def _for_request(self, message: Message, key: Key, note: str, word: tuple[str, str] | None) -> bool:
        """Deal with a request for a task that brings no paper. While a paper of the requester is
        being prepared in this chat, it is the new task for that one. Otherwise, when it would
        start on the file sent last, it waits NOTE_SECONDS first: a paper that comes in that time
        is the one that is meant (`_words_before`). False if the request is dealt with elsewhere: a
        task runs or waits, "stop" came with it for one, or there is no such file."""
        words = chat_logic.meaning(note)
        if not words.asks_for_task or words.task == core.tasks.DEFAULT or self.handler.queue.standing(message.uid):
            return False
        if self.handler.has_task(message.uid):
            here = any(prep.place == message.chat for prep in self.handler.being_prepared(message.uid))
            if word is not None or not here:
                return False
            answer = await self.handler.stop(message.uid, ("restart", note), message.chat)
            self.handler.said(message.chat, note, message.name)
            await self._say(message.chat, answer)
            return True
        paper, until = self.papers.get(key, (None, 0.0))
        if not isinstance(paper, Shared) or self.clock() > until:
            return False
        prep = self._prepare(message, paper.name, word[1] if word else note, stands=WAITS_FOR_PAPER, fetching=False)
        self.asked[key] = prep
        try:
            await self._try_say(message.chat, ASKED.format(noun=core.tasks.get(words.task).noun, name=paper.name,
                                                           seconds=NOTE_SECONDS))
            until = asyncio.get_running_loop().time() + NOTE_SECONDS
            try:
                async with asyncio.timeout_at(until):
                    while not prep.stopped:                  # another request only changes what will start
                        prep.changed.clear()
                        await prep.changed.wait()
            except TimeoutError:
                pass
        finally:
            if self.asked.get(key) is prep:
                del self.asked[key]
            self.handler.prepared(message.uid, prep)
        if not prep.stopped:
            files, extra = self._earlier(key, prep.action.note)
            await self._handle(message, prep.action.note, files, **extra)
        return True

    def _remember_words(self, key: Key, note: str) -> None:
        """Keep words that start nothing: they may be the note of a paper that comes next."""
        if chat_logic.meaning(note).asks_for_task:
            self.said[key] = (note, self.clock() + REQUEST_SECONDS)
        elif not self.handler.has_task(key[1]) and chat_logic.stop_word(note) is None:
            self.said[key] = (note, self.clock() + REMARK_SECONDS)

    def _earlier(self, key: Key, note: str | None) -> tuple[list[_Paper], dict]:
        """The paper sent last, for words that name a task and bring no paper, as (files, what
        the handler is told). A re-review needs a new file, so it is given only a repository,
        and only the one the last review is of."""
        paper, until = self.papers.get(key, (None, 0.0))
        if not note or paper is None or self.clock() > until:
            return [], {}
        words = chat_logic.meaning(note)
        if not words.asks_for_task:
            return [], {}
        if words.task == core.tasks.DEFAULT and (isinstance(paper, Shared)
                                                 or self.reviewed.get(key[1]) != paper.label):
            return [], {}
        if isinstance(paper, Shared):
            return [_Paper(paper, self.api.download)], {"earlier": True}
        return [], {"earlier": True, "earlier_link": paper}

    # ---------- handing over and posting ----------

    async def _handle(self, message: Message, text: str | None, files: list[_Paper], **extra) -> None:
        key = (message.chat, message.uid)
        self._typing(message.chat)

        def on_link(link: object, commit: str | None) -> None:
            if link is not None:
                self.papers[key] = (link, self.clock() + PAPER_SECONDS)

        async def update(text: str) -> None:
            await self._send(message.chat, text)

        on_progress, posted = progress.serial_poster(
            update, lambda e: core.log(f"Zalo: a progress update was not posted: {e}"))

        async def deliver(label: str, result: core.ReviewResult) -> None:
            await posted()
            if not result.is_error and result.task == core.tasks.DEFAULT:
                self.reviewed[message.uid] = label
            await self._post_result(message, label, result)

        try:
            await self.handler.handle(
                message.uid, text, files, [], lambda reply: self._send(message.chat, reply), deliver,
                bot_name=self.bot_name, place=message.chat, conversation_id=message.chat, speaker=message.name,
                on_link=on_link, on_progress=None if message.group else on_progress, **extra)
        except _NoFile as e:
            self.papers.pop(key, None)
            note = note_of(text, self.bot_name)
            if note:                                         # the file is asked for again, and this is its note
                self._remember_words(key, note)
            await self._send(message.chat, e.args[0])

    async def _post_result(self, message: Message, label: str, result: core.ReviewResult) -> None:
        """Post a result: as a message when it fits in one, else as a .txt file, else in parts. When
        Zalo takes none of these, say so in the chat and raise, so that the owner's log has it."""
        whose = f"{message.name}: " if message.group else ""  # no thread shows whom it is for, and no mention is documented
        head = f"{whose}{core.tasks.status(result.task, not result.is_error)} for `{label}`."
        label_ai = "" if result.is_error else f" {AI_LABEL}"
        whole = f"{head}{label_ai}\n\n{result.text}"
        try:
            if len(whole) <= TEXT_LIMIT:
                await self._send(message.chat, whole)
                return
            stem = re.sub(r"[^\w.-]+", "_", Path(label).stem)[:80]
            name = str(Path(core.tasks.filename(result.task, stem)).with_suffix(".txt"))
            why = f"\n{chat_logic.said_on_failure(result)}" if result.is_error else ""
            caption = f"{head}{label_ai}{why}".replace("`", "")[:TEXT_LIMIT]    # a caption is plain text
            try:
                # The byte order mark tells a phone or Windows that the text is UTF-8.
                await self.api.send_file(message.chat, name, result.text.encode("utf-8-sig"), caption)
            except ZaloError as e:
                core.log(f"Zalo: a result could not be sent as a file, posting it as text: {e}")
                await self._send(message.chat, whole)
        except ZaloError as e:
            await self._say(message.chat, RESULT_REFUSED.format(noun=core.tasks.get(result.task).noun, label=label,
                                                                 code=e.code or "unknown"))
            raise

    async def _say(self, chat: str, text: str) -> None:
        """Send what the bot says without the handler, and keep it as a turn of the conversation."""
        self.handler.said(chat, text)
        await self._send(chat, text)

    async def _try_say(self, chat: str, text: str) -> None:
        """`_say` for a message that matters less than what follows it: a refusal is only logged."""
        try:
            await self._say(chat, text)
        except ZaloError as e:
            core.log(f"Zalo: a message could not be sent: {e}")

    async def _send(self, chat: str, text: str) -> None:
        for part in discussion.chunks(text, TEXT_LIMIT):
            await self.api.send_message(chat, part)

    def _typing(self, chat: str) -> None:
        """Show the bot as typing, beside everything else: nothing waits for it or fails for it."""
        async def show() -> None:
            try:
                await self.api.typing(chat)
            except ZaloError:
                pass
        task = asyncio.ensure_future(show())
        self._background.add(task)
        task.add_done_callback(self._background.discard)


FIRST_WAIT, LONGEST_WAIT, QUIET_WAIT = 2.0, 60.0, 0.2


async def poll(get_updates: Callable[[], Awaitable[object]], on_update: Callable[[object], Awaitable[None]], *,
               sleep: Callable[[float], Awaitable[object]] = asyncio.sleep) -> None:
    """Ask Zalo for the next update, for ever, and give each to on_update without waiting for it
    to be dealt with. A poll that ended with no update is followed by the next one. After a
    failure the loop waits, longer each time. Raises only when Zalo refuses the token."""
    under_way: set[asyncio.Task] = set()
    wait = FIRST_WAIT
    while True:
        try:
            update = await get_updates()
        except ZaloError as e:
            if e.code == BAD_TOKEN:
                raise
            if e.code == NO_UPDATE:
                wait = FIRST_WAIT
                await sleep(QUIET_WAIT)      # should Zalo ever answer at once, this is no busy loop
                continue
            core.log(f"Zalo: no answer to a poll, trying again in {wait:.0f}s: {e}")
            await sleep(wait)
            wait = min(wait * 2, LONGEST_WAIT)
            continue
        wait = FIRST_WAIT
        for one in update if isinstance(update, list) else [update]:
            if one:
                task = asyncio.ensure_future(on_update(one))
                under_way.add(task)
                task.add_done_callback(under_way.discard)
        if not update:
            await sleep(QUIET_WAIT)
