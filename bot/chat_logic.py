"""What a chat front end does with a message, free of any chat SDK so it runs in tests.

Discord, Slack, Teams and Zalo share one shape. `decide` holds the rules: it turns plain values (the
text, the files, what is remembered, what the front end found) into an `Action`. `Handler`
carries the `Action` out: it fetches repositories, queues tasks and writes the first reply. The
adapter supplies the rest: what its platform lets it see of a message, and the callables that
post there. A `Platform` holds what differs in the rules: the settings that name the allowlist
and the owners, the wording that mentions the chat app, and how the bot's own mention is taken
out of a note. Each bot/*_logic.py of a chat app defines one.

`Handler` has two ways in. `handle` decides and carries out in one call, with what it remembers
per requester; Teams, Slack and Zalo use it. `carry_out` is the second half alone and remembers nothing
but who has seen the consent note; Discord uses it. Discord can read history, which costs calls,
so its `Platform` says `looks_up`: `decide` is asked first with what the message itself shows
and answers "look up" with what it needs (a link from before a restart that still waits, an
earlier result, an earlier paper and the review of it). The adapter (`Handler.handle` in
bot/discord_bot.py) looks that up, asks again, and hands the final `Action` to `carry_out`. What
Discord remembers it keeps itself: the waiting link per channel and requester, with the message
that asked for the invitation. The earlier review it reads from history.

`handle` remembers two things per requester, in memory only and lost on restart:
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
discussion reply (Slack). Teams and Zalo never give one. Discord reports it to `decide` itself. A
discussion message that is only thanks (`THANKS_ONLY`: the whole message, no question mark) gets
the fixed line `WELCOME` as its reply: no model run, and the paper is not fetched.

"deadline <date>" and "stop watching" (watching.control_word) are fixed rules for a front end
with watched papers, which says so by giving `Handler.handle` the callable that carries the word
out and returns the fixed answer (Slack). They are checked after every way a message can start a
task and before discussion; the answer is posted as it is, with no model call. Teams and Zalo give none.

"stop" and "cancel" as the whole message (`stop_word`) stop the requester's own task wherever they
are said; "never mind", "forget it" and a stop word followed by other words ("stop the review, I
uploaded the wrong file") do so in the place the task was asked in. `decide` answers "stop" before
a discussion or a conversation reply, and `Handler.stop` carries it out through the review queue
and answers with fixed text written from what the queue did (a waiting task taken out, a running
one ended, one that is still being fetched never started). Only a stop word followed by an explicit
request for the task again ("stop, review only the introduction instead") starts it again, with
that as its note. The bot's owner may stop other people's tasks: "stop" stops the tasks asked for
in the place it is said in, "stop all" every task; an owner who is not on the allowlist can do
that too. A stop word for a link that waits on an invitation forgets the link. No model writes any
of this.

A message that starts no task, is no control word and is not a discussion gets a conversation
reply (GLOSSARY.md): `decide` answers "converse", and `Handler` has the small model write one to
three sentences from what is true (`fact_sheet`, where the requester's task stands in the review
queue, the conversation so far), with one short fixed sentence as the fallback
(replies.conversation). So "are you still there?" is told where the task stands, "can you cancel it?"
how a task is stopped, and "is my paper safe with you?" the privacy rules. The help text is
sent only when it is asked for (`HELP_ASKED`); it is fixed text and never reworded. A bare mention
gets one short line: where the requester's task stands, as fixed text, when one runs or waits;
the fixed line on how to send a paper in a channel or where nothing was said before; a line the
small model writes from the conversation in a thread or a direct message. Only thanks (`THANKS_ONLY`) outside a discussion gets the
fixed `THANKS_REPLY`. "done" when no link is waiting asks about the requester's task when they
have one.

The requester's note also selects the task (core.tasks.choose): a review unless it asks for a
summary, a writing check or a reference check. `decide` goes by keywords and stays pure. When a
note says something and none of its words names a task, `Handler.carry_out` asks the small model
which of the known tasks was meant (replies.choose_task), after the request is marked as seen
and while the paper is fetched; the job is queued once the answer is in or its own cutoff
(TASK_CHOICE_TIMEOUT_SECONDS) has passed. When the answer is lost the task stays a review and the
first reply is fixed text that says so (`TASK_UNSURE`). Only the task can change: a message that starts no task by the
rules never starts one this way.

A front end that is able to read earlier messages (Slack, inside a thread) may hand `Handler`
what it found there: an earlier paper to work on again and the earlier review to compare with.

A message is handled once. One that is edited so that it now addresses the bot is handled as if it
had just been sent: `Edits` holds that rule, and an adapter only reports the edit.

`decide` also takes what only Discord can report, as a plain value whose default leaves the
others as they are: what the message replies to (the access request, one of the bot's reviews,
another message). That the earlier paper is a file Slack reports as well. `owner_word` is the one
rule for an owner who is not on the allowlist.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Awaitable, Callable, Collection, Hashable, Sequence

import context
import core
import replies
import watching

CONSENT_NOTE = ("Only send papers you wrote, or that the author agreed to have reviewed. "
                "I delete my copy when I'm done with it.")
NOTHING_WAITING = "No repository link of yours is waiting on an invitation. Send the link again."
# "cancel" was said for a link that waits on an invitation: it is forgotten, never retried.
LINK_FORGOTTEN = ("Okay, I've dropped the repository link that was waiting on an invitation, and nothing was "
                  "started. Send the link again whenever you want it.")
NO_EARLIER_REVIEW = ("I don't have an earlier review of yours to compare with (I only remember my last one, "
                     "and not across restarts), so this will be a regular review.")
ONE_PAPER = ("Please send one paper per message. If these files are one paper, zip them together; if they are "
             "separate papers, send them one at a time.")
# Contains {what}, the task as `_what` names it ("the review of `x.pdf`", or "your review" in another
# place than the one it was asked in): the requester asks for a task while their earlier one runs or waits.
STILL_BUSY = ("I haven't finished {what} yet, so I can't start another task for you now. "
              "Ask me again once it's posted, or say \"stop\" to end it first.")
QUEUE_FULL = "Too many papers are waiting right now, so I can't take another. Try again in a little while."
# The requester asked where their task stands, and it ended while the message was looked at.
JUST_ENDED = "That one has just finished. The result is where you asked for it."
# The requester asked while their paper is still being fetched or saved. {What} as in STOPPED_FETCHING.
STILL_PREPARING = "{What} hasn't started yet. I'm still getting the paper ready for it."
# The same request was stopped, where nothing was being fetched for it.
NOT_STARTED = "Stopped. {What} will not start."

# Stopping a task. The words are fixed, like a control word (GLOSSARY.md), and every reply below is
# written from what the review queue did: a model never says that a task was stopped.
_POLITE = r"(?:please|pls|ok|okay|hey|hi|oh|sorry|hmm|well|no)"
_HARD = (r"(?:stop|cancel|abort|halt|kill)(?:\s+(?:it|that|this|the|my))?"
         r"(?:\s+(?:task|review|re-?review|summary|writing\s+check|reference\s+check|check|request|job|run|one|paper))?")
_SOFT = r"(?:never\s*mind|forget\s+(?:about\s+)?(?:it|that)|scrap\s+(?:it|that))"
_ALL = r"(?:stop|cancel|abort)\s+(?:all|everything|them\s+all|all\s+of\s+(?:it|them)|all\s+(?:the\s+|my\s+)?tasks|every\s+task)"
# Words that go with a stop and say nothing more: "stop the review now, thanks", "cancel it for today".
_AFTER = (r"(?:[\s,.;:!]+(?:please|pls|now|right\s+now|thanks|thank\s+you|thx|for\s+now|for\s+today|today|asap"
          r"|immediately|sorry))*")
_LEAD = rf"^\W*(?:{_POLITE}\W+)*"
_SEP = r"\s*[,.;:!\u2013\u2014-]+\s*"
_STOP_ONLY = re.compile(rf"{_LEAD}{_HARD}{_AFTER}\W*$", re.IGNORECASE)
_SOFT_ONLY = re.compile(rf"{_LEAD}{_SOFT}{_AFTER}\W*$", re.IGNORECASE)
_STOP_ALL = re.compile(rf"{_LEAD}{_ALL}{_AFTER}\W*$", re.IGNORECASE)
# A new note is an explicit request for the task again: a task ("review ...", "summarize it", "check the
# references") or a focus ("focus on ...", "only the introduction"). Narrow on purpose: any other words
# after a stop word ("just kidding", "do not worry", "I uploaded the wrong file") only stop.
_PART = (r"(?:intro(?:duction)?|abstract|title|methods?|methodology|experiments?|results?|related\s+work|background"
         r"|discussion|conclusions?|references|bibliography|citations?|appendix|appendices|proofs?|theory|theorems?"
         r"|figures?|tables?|equations?|math|statistics|stats|evaluation|analysis|ablations?|claims|writing"
         r"|sections?(?:\s+\w+)?|sec\.?\s*\w+|chapter\s+\w+|first\s+\w+|last\s+\w+|pages?\s+\w+)")
_ONLY = r"(?:(?:just|only|please|pls)\s+)*"
_REQUEST = (rf"(?:{_ONLY}(?:review|re-?review|summari[sz]e|proofread)\b"
            rf"|{_ONLY}check\s+(?:only\s+)?(?:(?:the|my|its)\s+)?(?:writing|grammar|wording|prose|language|refs|{_PART})\b"
            rf"|{_ONLY}(?:focus|concentrate)\s+(?:(?:only|just)\s+)?on\b"
            rf"|{_ONLY}look\s+only\s+at\b|(?:only|just)\s+look\s+at\b"
            rf"|(?:only|just)\s+(?:the\s+)?{_PART}\b"
            rf"|(?:restrict|limit)\s+it\s+to\b|skip\s+(?:the\s+)?{_PART}\b"
            rf"|(?:(?:give|write|send)\s+(?:me\s+)?)?a\s+(?:short\s+|quick\s+)?summary\b)")
_STOP_THEN = re.compile(rf"{_LEAD}(?:{_HARD}|{_SOFT}){_AFTER}(?:{_SEP}|\s+(?=(?:and|then|but)\b))"
                        rf"(?:(?:and|then|instead|please|pls|but)\W+)*(?P<note>{_REQUEST}.*)$",
                        re.IGNORECASE | re.DOTALL)
# Without a stop word the new note has to be unmistakable: "actually focus on ...", "wait, review only ...".
_INSTEAD = re.compile(rf"^\W*(?:actually|instead|wait|on\s+second\s+thought)\W+(?:(?:please|pls)\W+)?"
                      rf"(?P<note>{_REQUEST}.*)$", re.IGNORECASE | re.DOTALL)
# A stop word, a separator, and other words: a stop, said with a reason or a remark.
_STOP_AND_MORE = re.compile(rf"{_LEAD}(?:{_HARD}|{_SOFT}){_AFTER}(?:{_SEP}|\s+(?=(?:and|then|but)\s))(?P<more>\w.*)$",
                            re.IGNORECASE | re.DOTALL)
# Other words that may have been meant as a new note: the stop reply then says how to ask for one.
_MAYBE_A_NOTE = re.compile(r"^\W*(?:and\s+|then\s+|but\s+|please\s+)*(?:only|look|try|start|run|redo|restart|skip"
                           r"|leave|with|this\s+time|again|instead|do\s+(?:it|the|a)\b)", re.IGNORECASE)


def stop_word(note: str | None) -> tuple[str, str] | None:
    """What a note says about stopping the requester's task, or None when it says nothing of the
    kind. A question is never one ("can you stop it?"), nor a sentence that only begins like one
    ("stop watching", "cancel culture is a topic", "never mind the typos").
    - ("stop", ""): "stop" or "cancel" as the whole message, with "please", "the review", "now",
      "thanks" ("cancel that", "stop the review now, thanks"). It works wherever it is said.
    - ("all", ""): "stop all", "cancel everything".
    - ("mine", more): "never mind", "forget it" (more is ""), or a stop word followed by other
      words ("never mind, just kidding", "stop the review, I uploaded the wrong file"; more is
      those words). It stops, and never starts anything again. `decide` takes it only from a
      requester whose task was asked for in the same place: elsewhere these are ordinary words.
    - ("restart", the new note): a stop word followed by an explicit request for the task again
      ("stop, review only the introduction instead", "cancel that and just summarize it"), or
      "actually focus on the experiments". Under the same condition as "mine"."""
    text = (note or "").replace("\u2019", "'").strip()
    if not text or "?" in text:
        return None
    if _STOP_ALL.match(text):
        return ("all", "")
    if _STOP_ONLY.match(text):
        return ("stop", "")
    if _SOFT_ONLY.match(text):
        return ("mine", "")
    found = _STOP_THEN.match(text) or _INSTEAD.match(text)
    if found:
        return ("restart", found["note"].strip())
    found = _STOP_AND_MORE.match(text)
    return ("mine", found["more"].strip()) if found else None


# {what} and {What} are the task as `_what` names it: "the review of `x.pdf`" in the place it was asked
# in, "your review" anywhere else, so a paper's name is never said where the paper was not sent.
STOPPED_RUNNING = "Stopped {what}. No result will be posted, and I'm deleting my copy of the paper."
STOPPING = ("Stopping {what}. No result will be posted, and my copy of the paper is deleted once it has stopped.")
STOPPED_WAITING = "Took {what} out of the queue before it started. I'm deleting my copy of the paper."
STOPPED_FETCHING = ("Stopped. {What} will not start, and the copy I was fetching is deleted as soon "
                    "as the download ends.")
STOPPED_OTHERS = "Stopped {what}, which someone else had asked for. I've told them."
NOTHING_TO_STOP = "Nothing of yours is running or waiting, so there's nothing to stop."
STOPPED_BEFORE = " {What} was stopped a moment ago."
ALREADY_FINISHED = ("{What} had already finished: its result is posted. Nothing else of yours is "
                    "running or waiting.")
NOT_YOURS = "Nothing of yours is running. Only the person who asked for a task, or the bot's owner, can stop it."
# The owner said "stop" where no task was asked for, and tasks of other people run elsewhere.
NOT_HERE = "No task was asked for here, so I stopped nothing. To stop every task, say \"stop all\"."
RESTARTED = ("Stopped {what} and started it again with your new note: \"{note}\". Nothing of the "
             "first run will be posted.")
RENOTED = "{What} hasn't started yet. It will run with your new note: \"{note}\"."
NOTE_SHOWN = 300                 # characters of a new note that are repeated in those two
# Added to a stop whose other words may have been meant as a new note.
HOW_TO_RESTART = (" I only stopped it. For another focus, send the paper again with a note such as \"review only "
                  "the introduction\".")
RECENT_SECONDS = 600        # how long the handler remembers that a requester's task ended or was stopped
# What a requester who asks about stopping is told when the model's own reply cannot be used.
HOW_TO_STOP = "Say \"stop\" on its own and I'll end it."
# Added to the fixed first reply when the small model could not say which task a note asked for.
_OTHER_TASKS = [f"a {core.tasks.get(name).noun}" for name in core.tasks.NAMES if name != core.tasks.DEFAULT]
TASK_UNSURE = (f"I could not tell which task you meant, so this is a {core.tasks.get(core.tasks.DEFAULT).noun}. "
               f"If you wanted {', '.join(_OTHER_TASKS[:-1])} or {_OTHER_TASKS[-1]}, "
               "say \"stop\" and ask for that by name.")
STOP_ASKED = re.compile(r"\b(?:cancel|abort|stop|halt|pause|never\s*mind|nevermind|forget\s+(?:it|that)|kill)\b",
                        re.IGNORECASE)
# Only thanks, outside a discussion: one fixed line, no model call.
THANKS_REPLY = "You're welcome."
# The requester asks for help or for what the bot can do: the only words that get the help text.
HELP_ASKED = re.compile(
    r"^\W*(?:please\s+|pls\s+)?help(?:\s+(?:me|please|pls))?\W*$"
    r"|\b(?:need|want|get)\s+(?:some\s+)?help\b"
    r"|\bwhat\s+(?:else\s+)?(?:can|could|do)\s+(?:you|u)\s+(?:do|offer)\b"
    r"|\bwhat\s+(?:are|r)\s+(?:you|u)\s+(?:for|able\s+to\s+do)\b"
    r"|\bwhat\s+can\s+(?:i|we)\s+(?:ask|do|send)\b"
    r"|\bhow\s+(?:do|can|should)\s+(?:i|we)\s+(?:use|ask|start|work\s+with|talk\s+to)\b"
    r"|\bhow\s+(?:does|do)\s+(?:this|it|you|the\s+bot)\s+work\b"
    r"|\b(?:commands|instructions|usage)\b", re.IGNORECASE)
# A discussion message that is only thanks gets this line and no model run on the paper.
WELCOME = "You're welcome. Good luck with the paper."
# Only thanks: the whole message is a word of thanks, with nothing before it but a short word of
# agreement ("ok", "great", "got it") and nothing after it but what goes with thanks ("a lot", "for
# the review", "that helps", "that's all for today"). Any other word, or a question mark, and the
# message is answered by the discussion: it may be thanks followed by a question or an objection.
_AGREED = (r"(?:ok(?:ay)?|great|perfect|nice|cool|awesome|super|wow|alright|got it|understood|i see|makes sense"
           r"|sounds good)")
_THANKS = r"(?:many\s+)?(?:thanks|thank\s+you|thank\s+u|thx|ty|cheers|much\s+appreciated|appreciate\s+it)"
_WITH_THANKS = (r"(?:a\s+lot|so\s+much|very\s+much|a\s+ton|again"
                r"|for\s+(?:this|that|the\s+(?:help|review|summary|answer|explanation|reply|check|feedback)"
                r"|your\s+(?:help|time|answer))"
                r"|(?:that|this)(?:'s|\s+is|\s+was)?\s+(?:helps|helped|helpful|very\s+helpful|clear|great|perfect"
                r"|all(?:\s+for\s+(?:now|today))?)"
                r"|very\s+helpful|helpful|(?:all\s+)?clear\s+now|bye)")
THANKS_ONLY = re.compile(rf"^\W*(?:{_AGREED}\W+)*{_THANKS}(?:\W+{_WITH_THANKS})*\W*$", re.IGNORECASE)
REREVIEW_WORDS = core.tasks.REREVIEW_WORDS      # the re-review words: one rule for every front end
_SAYS_AGAIN = re.compile(r"\b(?:re-?review|re-?check|again|once\s+more)\b", re.IGNORECASE)
DONE_WORDS = core.DONE_WORDS
# What a message can point at (a reply), as a front end that knows reports it to `decide`.
ACCESS_REQUEST = "access request"     # the access request for the link that is waiting
REVIEW = "review"                     # one of the bot's reviews
MESSAGE = "message"                   # any other earlier message; its paper has to be looked up
UNREADABLE = "unreadable"             # a message whose text and files the chat app keeps from the bot
# What `decide` can ask a front end that reads history to look up before it is asked again.
WAITING_LINK = "waiting link"         # a link from before a restart that still waits on an invitation
EARLIER_RESULT = "earlier result"     # whether the conversation holds an earlier result of the bot
EARLIER_PAPER = "earlier paper"       # the earlier paper the message is about, and the earlier review of it
EARLIER_REVIEW = "earlier review"     # the latest review in the place, for a new version sent with the re-review words

# The help text, shared by the front ends: {where} is how a requester reaches the bot there, {again}
# how a new version is sent, {more} further lines, each ending in a line break.
HELP = ("Send me a paper and I'll review it.\n"
        "- What: a .pdf, .docx or .tex file, a .zip of the LaTeX source, or a GitHub link "
        "(e.g. https://github.com/user/repo/tree/main/paper).\n"
        "- Where: {where}.\n"
        "- Another task: say \"summarize\", \"check the writing\" or \"check the references\". Anything else "
        "you write sets the focus.\n"
        "- A new version: {again}.\n"
        "- Stop a task: say \"stop\" or \"cancel\".\n"
        "{more}"
        "{consent}")
HOW = "Send me a paper as a file or a GitHub link and I'll review it. Say \"help\" for the rest."

# () -> the conversation before the message, oldest first: the messages addressed to the bot in
# that place and the bot's own. Read when a reply is written; it may raise.
ConversationFn = Callable[[], Awaitable[Sequence[context.Turn]]]
TALK_SECONDS = 4.0          # the longest a reply waits for the conversation to be read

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
    help: str                      # the help text: fixed, sent only when asked for
    not_allowed: str               # may contain {id}, the ID the owner has to add
    rereview_needs_paper: str      # a re-review or another task was asked for and there is no paper for it
    note_of: Callable[[str | None, str | None], str | None]   # (text, bot name or ID) -> the note
    # Contains {name}. Only for a front end that reports `attachments`, the files it could not
    # download, to `decide` (Teams, Slack). Discord reports none and has no such text.
    cant_download: str | None = None
    # The longest a first-reply model call may take when ACK_TIMEOUT_SECONDS is not given.
    first_reply_seconds: float = replies.DEFAULT_ACK_TIMEOUT_SECONDS
    nothing_waiting: str = NOTHING_WAITING    # "done" was said and no link is waiting on an invitation
    # The front end reads history when asked (Discord): `decide` answers "look up" where the
    # answer depends on history, and a reply or a task word that no paper is found for gets its own text.
    looks_up: bool = False
    # A rule, not a capability: "done" for a link that is waiting retries it before the message is
    # tried as anything else that brings no paper (a task on an earlier paper, a control word). Where
    # it is False only a note that is also one of the re-review words ("try again") goes first.
    waiting_link_first: bool = False
    reply_needs_paper: str | None = None      # looks_up: no paper was found from the message replied to
    reply_unreadable: str | None = None       # looks_up: the message replied to is one the bot cannot read
    # A task word with no paper asks for the paper (`rereview_needs_paper`) and is no conversation: for
    # a chat app where a file cannot carry words, so that they are sent before it (Zalo).
    task_word_asks_for_paper: bool = False
    # False where the earlier review comes from history: a re-review without one is a plain review.
    says_no_earlier_review: bool = True
    # What the first reply to a requester's first task ends with: the consent note, as the chat app shows it.
    consent: str = f"\n\n{CONSENT_NOTE}"
    # One sentence on how to send a paper here: what a conversation reply falls back to.
    how: str = HOW
    # What is true of the bot on this chat app, for the fact sheet: one fact per line.
    facts: str = ""
    # What the help text ends with where the front end has watched papers.
    help_watching: str = ""
    # The fact about which chat messages the bot reads, and the same once the owner has opted in
    # to counting what allowlisted members say without addressing the bot (the setting named by
    # reads_all_env, off unless set; docs/adr/0001).
    reads: str = ""
    reads_all: str = ""
    reads_all_env: str | None = None
    help_reads_all: str | None = None    # the help text once the owner has opted in; None: the same
    # Where the result of a running or waiting task will be posted, for a conversation reply.
    result_goes: str = ""


@dataclass
class Action:
    """What to do with one message. kind: "review" | "fetch" | "retry" | "say" | "tell" | "help"
    | "discuss" | "control" | "converse" | "stop" | "forget" | "look up". "forget" drops the link
    that waits on an invitation ("cancel" was said for it). "stop" stops the requester's task
    or starts it again with a new note (`stop_word`); its answer is fixed text from what the
    review queue did. "say" is a fixed message that must stay exact,
    reworded as an answer; "tell" is a fixed line sent as it is; "help" is the help text, sent as
    it is. "discuss" asks for a discussion reply, which the front end's own callable writes;
    "control" is "deadline <date>" or "stop watching", which the front end's own callable carries
    out. "converse" asks for a conversation reply. "look up" is no answer yet: the front end looks
    up what `needs` names and asks again."""
    kind: str
    note: str | None = None
    file: int | None = None      # review: index of the paper in the files given
    link: object = None          # fetch: the GitHub link found in the text
    # say: the fixed message. discuss: the fixed line for a message that is only thanks, which
    # is then sent in place of a discussion reply; None for a message the discussion answers.
    text: str | None = None
    rereview: bool = False       # compare against the remembered review
    no_previous: bool = False    # a re-review was asked for, but nothing is remembered
    task: str = core.tasks.DEFAULT   # review, fetch: what to do with the paper
    # control: ("deadline", the words after it) or ("stop", ""). stop: what `stop_word` found.
    word: tuple[str, str] | None = None
    needs: str | None = None     # look up: WAITING_LINK, EARLIER_RESULT or EARLIER_PAPER
    retry: bool = False          # fetch: the link waited on an invitation that the requester says is done
    own_task: bool = False       # converse: the requester had a task running or waiting when it was decided


@dataclass(frozen=True)
class Meaning:
    """What the words of a message say by the fixed rules alone, whatever comes with them."""
    task: str                    # the task the words name, tasks.DEFAULT when they name none
    rereview: bool               # the re-review words
    ability: bool                # names a task only to ask whether the bot can do it
    thanks: bool                 # only thanks
    help: bool                   # asks for help
    done: bool                   # "done", "invited", ...: the invitation should be done

    @property
    def names_task(self) -> bool:
        return self.rereview or self.task != core.tasks.DEFAULT

    @property
    def asks_for_task(self) -> bool:
        return self.names_task and not self.ability


def meaning(note: str | None) -> Meaning:
    """What a note says: the one place that classifies words, for `decide` and for a front end that
    has to pair words with a paper before it can ask `decide` (Zalo). A link's own words count for
    nothing."""
    words = note or ""
    task, rereview = core.tasks.choose(core.without_github_link(note)), bool(REREVIEW_WORDS.search(words))
    return Meaning(task, rereview,
                   ability=not rereview and task != core.tasks.DEFAULT and _asks_about_an_ability(note),
                   thanks="?" not in words and bool(THANKS_ONLY.match(words.replace("\u2019", "'"))),
                   help=bool(HELP_ASKED.search(words)), done=bool(DONE_WORDS.search(words)))


def decide(platform: Platform, text: str | None, files: Sequence[tuple[str, int]], *,
           attachments: Sequence[str] = (), pending: bool = False, remembered: bool = False,
           bot_name: str | None = None, earlier_link: object = None, earlier_result: bool = False,
           watching: bool = False, reply_to: str | None = None, earlier_file: bool = False,
           looked_up: Collection[str] = (), own_task: bool = False, task_here: bool = True) -> Action:
    """files: (name, size) of each file. attachments: the names of files the bot could not
    download. pending: a link is waiting on an invitation. remembered: the bot holds an earlier
    review for this requester. earlier_link: the GitHub link of an earlier paper, when the
    front end found one, used for a "re-review" or another task that has no paper of its own.
    earlier_result: the conversation holds an earlier result of the bot. A message there that
    says something and is no task, no "done" for a waiting link and gets no other fixed reply is
    a discussion. A message with no words (a bare mention) gets the help text. For a reply
    (reply_to) the conversation is that of what it points at, so the paper pointed at has a
    result already: a question written as a reply to a paper is then a discussion, not a task.
    watching: the front end has watched papers. A message there that starts no task and begins
    with "deadline" or "stop watching" is a control word, whatever else is known.
    own_task: the requester has a task running or waiting. "done" when no link is waiting then
    asks about that task ("converse") and does not get "no link is waiting". Everything else is
    decided as if there were no such task; where a discussion is possible it stays one.
    task_here: that task was asked for in the place this message is in. Only there do the soft stop
    words, a stop with more words and a new note count (`stop_word`: "mine", "restart"); "stop" and
    "cancel" as the whole message count everywhere.
    A stop word for a link that waits on an invitation (pending), from a requester with no task
    or as a reply to the access request, forgets the link ("forget") and never retries it.

    A message with no paper, no task word, no re-review words and no control word that is not a
    discussion gets a conversation reply ("converse"), with words or without (a bare mention).
    Before that: words that ask for help (`HELP_ASKED`) get the help text ("help"), also where a
    discussion is possible, and a message that is only thanks gets `THANKS_REPLY` ("tell").

    What a front end that sees replies or reads history reports (reply_to: only Discord):
    reply_to: what the message points at: ACCESS_REQUEST (the access request for the waiting
    link: the link is retried whatever the note says), REVIEW (one of the bot's reviews: a review
    is compared with it, with the re-review words or without), UNREADABLE (the chat app does not
    show the bot what is in it: a reply that would need its paper is told so, and no other paper is
    taken for it) or MESSAGE (anything else). A reply without a
    paper of its own is about the earlier paper found from the message it points at, also with
    no words, unless it is a control word or a discussion. With words that name no task and are
    not the re-review words it is the task only when that paper has no result yet (earlier_result),
    the words being the note.
    earlier_file: the paper in `files` (or, when it could not be downloaded, in `attachments`) is
    the earlier paper the front end found, not sent with this message. Slack reports it too, for a
    file found in the thread: a waiting link is then retried before that file is worked on again.
    looked_up: what the front end has looked up already (WAITING_LINK, EARLIER_RESULT,
    EARLIER_PAPER), so that a fact left at its default means "there is none".

    For a `Platform` that says `looks_up`, the answer is "look up" (`Action.needs`) while it
    depends on something not yet looked up. The front end looks it up and asks again with what it
    found: WAITING_LINK as pending, EARLIER_RESULT as earlier_result, EARLIER_PAPER as
    earlier_link or the file with earlier_file, together with remembered for the earlier review
    of that paper; EARLIER_REVIEW as remembered; each named in looked_up. A message that brings
    its own paper needs only EARLIER_REVIEW, and only when it says the re-review words."""
    note = platform.note_of(text, bot_name)
    words = meaning(note)
    wants_rereview, task, names_task = words.rereview, words.task, words.names_task
    # A question about what the bot can do ("can you check references in a PDF?") names a task and
    # asks for none: with no paper of its own it is answered, and no earlier paper is looked for.
    # A file the front end found in earlier messages is no paper of its own (earlier_file).
    if (words.ability and (not files or earlier_file) and not attachments and reply_to is None
            and not core.find_github_link(text or "")):
        wants_rereview, names_task, task = False, False, core.tasks.DEFAULT
    # Only a review is compared with an earlier review ("re-check the references" is a reference check).
    is_review = task == core.tasks.DEFAULT
    compares = wants_rereview and is_review

    def compare(asked: bool) -> dict:
        """asked: the earlier review was asked for. The review a message points at always is."""
        rereview = is_review and (reply_to == REVIEW or (asked and remembered))
        return {"rereview": rereview, "task": task,
                "no_previous": compares and not rereview and platform.says_no_earlier_review}

    says_done, only_thanks = words.done, words.thanks

    def discussion() -> Action:
        """A discussion: its reply is written from the paper and the conversation, unless the
        message is only thanks, which gets one fixed line."""
        return Action("discuss", note, text=WELCOME if only_thanks else None)

    def on_file(asked: bool) -> Action:
        """The task on the one paper among `files`, or why there is none."""
        ok = [i for i, (name, size) in enumerate(files) if not core.check_file(name, size)]
        if len(ok) > 1:
            return Action("say", note, text=ONE_PAPER)
        if not ok:
            return Action("say", note, text=core.check_file(*files[0]))
        return Action("review", note, file=ok[0], **compare(asked))

    # A new version sent with the re-review words, not as a reply to a review: where history can be
    # read, the latest review of the place is looked up first (reported back as `remembered`).
    # Only for words that say "again": "review this" with a paper is a first review of that paper.
    needs_review = (platform.looks_up and compares and not remembered and reply_to != REVIEW
                    and EARLIER_REVIEW not in looked_up and bool(_SAYS_AGAIN.search(note or "")))
    if files and not earlier_file:
        if needs_review and any(not core.check_file(name, size) for name, size in files):
            return Action("look up", note, needs=EARLIER_REVIEW)
        return on_file(wants_rereview)
    link = core.find_github_link(text or "")
    if link and needs_review:
        return Action("look up", note, needs=EARLIER_REVIEW)
    if link:                                              # the link is the paper
        return Action("fetch", core.without_github_link(note), link=link, **compare(wants_rereview))
    if core.has_overleaf_link(text or ""):
        return Action("say", note, text=core.OVERLEAF_HELP)
    replies_to = reply_to is not None
    # A reply is the retry only when it points at the access request; "done" only when it points at nothing.
    retry = pending and (reply_to == ACCESS_REQUEST if replies_to else says_done)
    # "try again" is both a done word and one of the re-review words: a link that is waiting comes
    # before a paper found in earlier messages, also one that could not be downloaded.
    retry_first = retry and (compares or platform.waiting_link_first)
    stopping = None if (watching and _control_word(note)) else stop_word(note)
    # "cancel" for the link that waits: said as a reply to the access request, or with no task of
    # one's own that it could mean. The link is forgotten; it is never fetched on a stop word.
    if (stopping and pending and stopping[0] in ("stop", "mine") and not attachments
            and (reply_to == ACCESS_REQUEST or (not replies_to and not own_task))):
        return Action("forget", note)
    if attachments and not (earlier_file and retry_first):    # e.g. a channel file stored in SharePoint
        return Action("say", note, text=platform.cant_download.format(name=attachments[0]))
    if retry_first:
        return Action("retry", note)
    # Stopping comes before a task on an earlier paper, a discussion and a conversation reply, and
    # needs nothing looked up. "stop" and "cancel" as the whole message always count. The soft
    # words, a stop with more words and a new note count only for a requester whose task was asked
    # for in this place: anywhere else they are ordinary words of a conversation or a discussion.
    if stopping and (stopping[0] in ("stop", "all") or (own_task and task_here)):
        return Action("stop", note, word=stopping)
    earlier = bool(earlier_link or (earlier_file and files))

    def on_earlier() -> Action:
        """The task on the earlier paper. As a reply it is compared with the earlier review of
        that paper without the re-review words."""
        asked = wants_rereview or replies_to
        if earlier_link:
            return Action("fetch", note, link=earlier_link, **compare(asked))
        return on_file(asked)

    if names_task and earlier:
        return on_earlier()
    word = _control_word(note) if watching and not names_task else None
    if word:
        return Action("control", note, word=word)
    if words.help and not names_task:
        return Action("help", note)                   # asked for: the only way to the whole help text
    # A discussion reply costs a model run, so the requester has to have said something.
    may_discuss = bool(note) and not names_task
    discuss = earlier_result and may_discuss
    if platform.looks_up:
        if may_discuss:
            # "done" is first looked up as the invitation for a link from before a restart.
            if says_done and not replies_to and not pending and WAITING_LINK not in looked_up:
                return Action("look up", note, needs=WAITING_LINK)
            if not earlier_result and EARLIER_RESULT not in looked_up:
                return Action("look up", note, needs=EARLIER_RESULT)
        if discuss:
            return discussion()
        if replies_to or names_task:
            if reply_to == UNREADABLE:
                if only_thanks:                       # it needs nothing of that message
                    return Action("tell", note, text=THANKS_REPLY)
                return Action("say", note, text=platform.reply_unreadable)
            if earlier:
                return on_earlier()
            if EARLIER_PAPER not in looked_up:
                return Action("look up", note, needs=EARLIER_PAPER)
            missing = platform.reply_needs_paper if replies_to else None
            return Action("say", note, text=missing or platform.rereview_needs_paper)
    if says_done:
        if retry:
            return Action("retry", note)
        if not discuss:
            if own_task and not names_task:           # "is it done yet?": about the task, not an invitation
                return Action("converse", note, own_task=True)
            return Action("say", note, text=platform.nothing_waiting)
    if wants_rereview or (names_task and platform.task_word_asks_for_paper and not own_task):
        return Action("say", note, text=platform.rereview_needs_paper)
    if discuss:
        return discussion()
    if only_thanks:
        return Action("tell", note, text=THANKS_REPLY)
    return Action("converse", note, own_task=own_task)


# What is true of the bot on every chat app, for a conversation reply: one fact per line. A
# `Platform` adds its own lines (`Platform.facts`). Nothing here may be untrue or out of date:
# the small model answers from it and is told to add nothing.
FACTS = """\
What I am:
- The research group's research partner bot: software, not a person. A Claude model writes my replies and does the tasks.
- I answer only people on the allowlist that the bot's owner keeps.
What I can do, one task on one paper per request:
- a review (the default): the paper's claims, method, experiments, writing and references, each point with its location.
- a summary (say "summarize"): about one page on what the paper claims and shows, with no evaluation.
- a writing check (say "check the writing"): quoted passages with a location and a rewrite, no judgement of the science.
- a reference check (say "check the references"): for each cited work, whether it exists and matches.
- a re-review (say "re-review"): a review of a new version that says what changed since my earlier review.
- A note sent with the paper sets the focus or the scope, for example "review the introduction".
- A task takes a few minutes, longer for a long paper; a summary about a minute.
- Stop a task: its requester sends "stop" or "cancel" as the whole message, anywhere I can read them. "cancel that", "never mind", "forget it" and a stop with a reason ("stop the review, I uploaded the wrong file") work too, but only in the place the task was asked in. A waiting task is taken out of the queue; a running one is ended, no result is posted and my copy of the paper is deleted. I cannot pause a task.
- Start a running or waiting task again with another focus, in the place it was asked in: "stop, review only the introduction instead" or "actually focus on the experiments". It runs again on the same paper with the new note. Other words after a stop word only stop the task.
- The bot's owner can stop other people's tasks: "stop" as the whole message stops the tasks asked for in the place where the owner says it, and "stop all" stops every task. The requester is told.
What I need:
- The paper as a .pdf, .docx, .tex or .zip file (a .zip of the LaTeX source), up to 20 MB, or a GitHub repository link.
- For a private repository the bot account has to be invited first; I say which account when I can't see it.
- I can't open Overleaf links: download the source there as a .zip and send that.
- One paper per message.
What I cannot do:
- Run two tasks for the same requester at once, or keep a second one waiting. A new request has to wait until the earlier result is posted, or the earlier task is stopped. Tasks of different requesters run one after the other.
- Say when a task will be done. I can only say where it stands now.
- Say anything about a paper outside a task or a discussion: here I have not read it.
- Find related work, search the literature, write or rewrite the paper, run code or experiments, or anything else not listed above.
What happens to a paper:
- Send only papers you wrote, or whose author agreed.
- My copy is deleted when the task ends, also when it fails. I keep no transcript of the paper.
- The paper is read by a Claude model through the owner's account. Apart from that only bibliographic details of the works it cites (titles, authors, DOIs) go out, to look references up; never the paper's text.
- The copy you uploaded to the chat app stays there until you delete your message.
- I don't know what a task costs or how much of the owner's usage it takes: the owner does.
{platform}"""


SET_UP = "How I am set up in this place right now (these are facts, not options):"


def fact_sheet(platform: Platform, watching: bool = False) -> str:
    """What a conversation reply may be written from: what the bot can and cannot do and what
    happens to a paper, with the platform's own facts. watching: the front end has watched papers."""
    lines = platform.facts.strip()
    if watching and platform.help_watching:
        lines += f"\n- {platform.help_watching}"
    sheet = FACTS.format(platform=f"On this chat app:\n{lines}" if lines else "").strip()
    # Which messages are read comes first and says on or off: among the other lines it was taken
    # for an option ("only if the owner has turned it on") when it was already on.
    on = core.is_on(platform.reads_all_env)
    reads = platform.reads_all if on else platform.reads
    if not reads:
        return sheet
    mode = f"Reading along is {'ON' if on else 'OFF'}. " if platform.reads_all_env else ""
    return f"{SET_UP}\n- {mode}{reads}\n{sheet}"


def help_text(platform: Platform, watching: bool = False) -> str:
    """The help text: the platform's own, for what the bot reads as it is set up, with the lines on
    watched papers where the front end has them."""
    text = platform.help_reads_all if platform.help_reads_all and core.is_on(platform.reads_all_env) else platform.help
    return f"{text}\n{platform.help_watching}" if watching and platform.help_watching else text


def _what(task: str, label: str, named: bool = True, theirs: bool = False) -> str:
    """How a task is named in a fixed reply: "the review of `x.pdf`" where the paper may be named,
    which is the place the task was asked in; elsewhere "your review" (or "a review" for a task
    of someone else), so that a file or repository name never shows up where it was not sent."""
    noun = core.tasks.get(task).noun
    return f"the {noun} of `{label}`" if named else f"a {noun}" if theirs else f"your {noun}"


def same_place(asked_in: str | None, here: str | None) -> bool:
    """True if a message in `here` is in the place a task was asked in. A front end that names
    no place has one audience only, so everything is the same place."""
    return asked_in is None or here is None or asked_in == here


def where_it_stands(standing: core.Standing, named: bool = True) -> str:
    """The fixed text that tells a requester where their task stands: what is running, the last
    stage it reached and for how long, or how many tasks it waits behind. named: the paper may
    be named (`_what`)."""
    what = _what(standing.task, standing.label, named)
    if not standing.running:
        if not standing.ahead:
            return f"{what[0].upper()}{what[1:]} is about to start."
        behind = "one other task" if standing.ahead == 1 else f"{standing.ahead} other tasks"
        return f"{what[0].upper()}{what[1:]} hasn't started yet. It's waiting behind {behind}."
    minutes = int(standing.seconds // 60)
    if not minutes:
        return f"I've just started {what}."
    doing = ""
    if standing.stage is not None:
        # The stage as the progress updates name it, except "writing the review" after "the review of".
        writing = standing.stage.name == core.stages.WRITING
        doing = f": {'writing it up' if writing else core.stages.describe(standing.stage, standing.task)} now"
    # "started N minutes ago", never "N minutes in": that was reworded live into "ready in N minutes".
    ago = "a minute" if minutes == 1 else f"{minutes} minutes"
    return f"Still working on {what}{doing}. It started about {ago} ago."


def said_on_failure(result: core.ReviewResult) -> str:
    """What a failed result tells the requester, without any partial result that follows it: its
    first paragraph. A front end that posts a long failed result as a file puts this in the
    message, so the requester does not have to open the file to learn what happened."""
    return result.text.split("\n\n", 1)[0].strip() if result.is_error else ""


_control_word = watching.control_word      # `decide` has a parameter named like the module


def owner_word(platform: Platform, text: str | None, *, attached: bool = False,
               bot_name: str | None = None) -> tuple[str, str] | None:
    """The control word in a message from an owner who is not on the allowlist, or None. Such an
    owner may say "deadline <date>" and "stop watching" and nothing else: with anything attached,
    a link or a task word the message is refused like a stranger's. For a front end with watched
    papers, which carries the word out; nothing is looked up for it. attached: the message has
    a file of any kind."""
    if attached:
        return None
    action = decide(platform, text, [], bot_name=bot_name, watching=True)
    return action.word if action.kind == "control" else None


_ABILITY = re.compile(r"^\W*(?:(?:hi|hey|hello|ok|okay|so|and|also|btw|by\s+the\s+way|quick\s+question)\W+)*"
                      r"(?:(?:can|could|do|does|will|would|are|is)\s+(?:you|u|it|this\s+bot|the\s+bot)\b"
                      r"|is\s+it\s+possible\b|are\s+you\s+able\b)", re.IGNORECASE)
# Words that point at a paper at hand: with one of them the question is a request for it.
_THIS_PAPER = re.compile(r"\b(?:it|this|that|these|those|my|our|his|her|their|again|once\s+more|now"
                         r"|the\s+(?:\w+\s+)?(?:paper|draft|file|pdf|manuscript|attachment|upload|repo|repository"
                         r"|version|above|one))\b", re.IGNORECASE)


def _asks_about_an_ability(note: str | None) -> bool:
    """True for a question about what the bot can do in general ("can you summarize papers?",
    "do you check references in a PDF?"), as against a request put as a question ("can you
    summarize it?", "could you re-review my paper?"): it is a question, begins like one about the
    bot, and points at no paper at hand."""
    text = (note or "").replace("\u2019", "'")
    if "?" not in text or not _ABILITY.match(text):
        return False
    return not _THIS_PAPER.search(re.sub(r"\bis\s+it\s+possible\b|\b(?:does|can|could|will|would|is)\s+it\b", " ", text,
                                         flags=re.IGNORECASE))


def owner_stop(platform: Platform, text: str | None, *, attached: bool = False,
               bot_name: str | None = None) -> tuple[str, str] | None:
    """The stop word in a message from an owner who is not on the allowlist, or None: only "stop"
    or "cancel" as the whole message and "stop all" (`stop_word`: "stop", "all"), with nothing
    attached and no link. Such an owner has no task of their own, so it is about other people's."""
    if attached or core.find_github_link(text or ""):
        return None
    word = stop_word(platform.note_of(text, bot_name))
    return word if word and word[0] in ("stop", "all") else None


def retried(link: object, note: str | None) -> Action:
    """What a "retry" is carried out as: the link that waited on an invitation, as a normal
    review or the other task its own note asked for. note: the note the link was sent with,
    without the link. Whoever remembers the waiting link (`Handler.handle`, or a front end that
    decides itself) hands over both."""
    return Action("fetch", note, link=link, task=core.tasks.choose(note), retry=True)


class Edits:
    """Which messages were handled, so that each is handled once, and whether an edited message is
    now to be handled as if it had just been sent. In memory only, the last `limit` messages.
    since: when the bot started (seconds since the epoch), from when on it remembers."""

    MAX_AGE = 24 * 3600        # seconds; an edit of an older message is left alone

    def __init__(self, since: float | None = None, limit: int = 1000) -> None:
        self.since = time.time() if since is None else since
        self._handled: deque[Hashable] = deque(maxlen=limit)

    def claim(self, message: Hashable) -> bool:
        """True the first time a message is to be handled, False after that."""
        if message in self._handled:
            return False
        self._handled.append(message)
        return True

    async def newly_addressed(self, message: Hashable, *, addressed: bool, before: bool | None,
                              posted: float | None, now: float, answered: Callable[[], Awaitable[bool]]) -> bool:
        """True if an edit made this message one for the bot that it has not dealt with yet: it
        addresses the bot now and did not before, it was not handled, and it is at most a day
        old. A front end reports what its platform shows: addressed and before, whether the
        message addresses the bot after and before the edit (None: the text before is not
        known); posted and now, in seconds since the epoch (None: not known, so left alone).
        answered looks in the chat for a reply or a reaction of the bot. It is awaited only for a
        message from before the start, which the bot would not remember."""
        if not addressed or before or message in self._handled:
            return False
        if posted is None or now - posted > self.MAX_AGE:
            return False
        return posted >= self.since or not await answered()


def safe_name(filename: str) -> str:
    """The name a paper is saved under. It comes from the chat app as typed: keep only what any
    file system accepts."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", Path(filename).name).strip(" .") or "paper"


@dataclass
class Preparing:
    """One task request between "seen" and "queued". Each request has its own, and whoever prepares
    it looks at this object, so a requester's other requests change nothing in it."""
    action: Action               # its note and task may change until the job is queued
    label: str
    place: str | None = None     # where it was asked for
    tell: SendFn | None = None   # says something to its requester: that the owner stopped it
    stands: str = STILL_PREPARING    # what its requester is told who asks for it; may hold {What}
    fetching: bool = True        # a copy of the paper is being fetched for it
    stopped: bool = False
    changed: asyncio.Event = field(default_factory=asyncio.Event)    # it was stopped or got another note

    def stop(self) -> None:
        self.stopped = True
        self.changed.set()

    def renote(self, note: str, task: str | None = None) -> None:
        self.action.note, self.action.task = note, task or self.action.task
        self.changed.set()


class Handler:
    """Carries out `decide` for each message. `handle` also decides, and holds what is remembered
    per requester for that; `carry_out` takes a decision made elsewhere."""

    def __init__(self, platform: Platform, queue: core.ReviewQueue, *, fetch=core.fetch_github) -> None:
        self.platform, self.queue, self.fetch = platform, queue, fetch
        self.allowed_users = core.id_set(platform.allowed_env)
        self.owners = core.id_set(platform.owners_env)
        self.greeted: set[str] = set()                # requesters who have seen the consent note
        # requester -> (link, note, place) awaiting an invitation; place is where the link was sent
        self.pending: dict[str, tuple[object, str | None, str | None]] = {}
        self.last_review: dict[str, str] = {}         # requester -> text of the last successful review
        # requester -> their task requests that are being prepared (the paper is fetched, nothing is
        # queued yet), oldest first, so that each can be stopped or given a new note before it starts
        self.preparing: dict[str, list[Preparing]] = {}
        # requester -> ("finished" | "stopped", task, label, when, place): what their last task came to
        self.recent: dict[str, tuple[str, str, str, float, str | None]] = {}
        # place -> the summary of the older part of its conversation; in memory only
        self.summaries = context.Summaries(lambda system, prompt: replies._ask(system, prompt), core.log)

    def permits(self, uid: str) -> bool:
        """True if uid may ask for reviews."""
        if not self.allowed_users:
            return self.platform.empty_allows_anyone
        return uid in self.allowed_users

    def refusal(self, uid: str) -> str:
        return self.platform.not_allowed.format(id=uid)

    def has_task(self, uid: str) -> bool:
        """True if uid has a task that is running, waiting or still being prepared (its paper is
        fetched and nothing is queued yet), for `decide` (own_task)."""
        return self.queue.standing(uid) is not None or bool(self.being_prepared(uid))

    def being_prepared(self, uid: str) -> list[Preparing]:
        """The requests of uid that are being prepared and were not stopped, oldest first."""
        return [prep for prep in self.preparing.get(uid, ()) if not prep.stopped]

    def prepare(self, uid: str, prep: Preparing) -> Preparing:
        """Register a request that is being prepared. Whoever does so calls `prepared` when it is
        handed on or given up, and does nothing more for it once `prep.stopped` is set."""
        self.preparing.setdefault(uid, []).append(prep)
        return prep

    def prepared(self, uid: str, prep: Preparing) -> None:
        left = [other for other in self.preparing.get(uid, ()) if other is not prep]
        if left:
            self.preparing[uid] = left
        else:
            self.preparing.pop(uid, None)

    def task_here(self, uid: str, place: str | None) -> bool:
        """True if a task of uid (running, waiting or being fetched) was asked for in this place,
        for `decide`; also True when they have none, which `decide` learns from own_task."""
        standing = self.queue.standing(uid)
        tasks = [standing] * (standing is not None) + self.being_prepared(uid)
        return not tasks or any(same_place(task.place, place) for task in tasks)

    async def owner_only(self, uid: str, text: str | None, *, attached: bool = False, bot_name: str | None = None,
                         place: str | None = None) -> str | None:
        """What an owner who is not on the allowlist is answered when the message is a stop word
        (`owner_stop`), after carrying it out; None for anyone else and any other message, which
        is refused like a stranger's. Fixed text: no model call."""
        word = owner_stop(self.platform, text, attached=attached, bot_name=bot_name) if uid in self.owners else None
        return await self.stop(uid, word, place) if word else None

    async def handle(self, uid: str, text: str | None, files: Sequence, attachments: Sequence[str],
                     send: SendFn, deliver: DeliverFn, *, bot_name: str | None = None,
                     previous: str | None = None, earlier_link: object = None, earlier: bool = False,
                     place: str | None = None, on_state: core.StateFn | None = None,
                     on_progress: core.ProgressFn | None = None, discuss: DiscussFn | None = None,
                     control: ControlFn | None = None,
                     on_link: Callable[[object, str | None], None] | None = None,
                     before_fetch: Callable[[object, str], Awaitable[None]] | None = None,
                     conversation: ConversationFn | None = None, where: str | None = None,
                     channel_at: float | None = None, speaker: str | None = None) -> None:
        """Decide what one message asks for, with what is remembered for its requester, and
        carry that out (`carry_out`, which describes send, deliver, on_state, on_progress,
        on_link, before_fetch, conversation, where, channel_at and speaker).

        files have .filename and .content (bytes); one that was refused before its download has
        .declared_size instead of its bytes.

        What the front end found in earlier messages, if it can read them: previous is the text
        of an earlier review for this requester, used for a re-review before the remembered one;
        earlier_link is the link of an earlier paper; earlier says the paper (a file or that
        link) was taken from an earlier message, not sent with this one.

        place names the conversation the message is in (a Slack channel ID). A link that is
        waiting on an invitation is retried only where it was sent, so "done" said in a channel
        never brings the review of a link from a direct message into that channel.

        A front end that can tell before this call that a message asks for a task (Slack, before
        it downloads the file) may report core.RECEIVED to on_state itself first; a message that
        then only gets a fixed reply is reported as core.DROPPED.

        discuss is given when the conversation holds an earlier result of the bot. A message that
        `decide` then takes for a discussion is answered by awaiting it and by nothing else: no
        first reply, no state, no job.

        control is given by a front end with watched papers. A message that `decide` then takes
        for "deadline <date>" or "stop watching" is answered with what it returns, as it is."""
        here = place if place is not None else where
        if not self.permits(uid):
            # An owner off the allowlist may stop tasks, as they may say the control words.
            stopped = await self.owner_only(uid, text, attached=bool(files or attachments), bot_name=bot_name,
                                            place=here)
            await send(stopped or self.refusal(uid))  # fixed text: strangers get no model call
            return
        replies.cutoff_without_setting(self.platform.first_reply_seconds)
        sizes = [(f.filename, getattr(f, "declared_size", None) or len(f.content)) for f in files]
        waiting = self.pending.get(uid)
        if any(prep.action.retry for prep in self.being_prepared(uid)):
            waiting = None                            # that link is being fetched again already
        action = decide(self.platform, text, sizes, attachments=attachments,
                        pending=waiting is not None and waiting[2] == place,
                        remembered=previous is not None or uid in self.last_review, bot_name=bot_name,
                        earlier_link=earlier_link, earlier_result=discuss is not None,
                        watching=control is not None, earlier_file=earlier and earlier_link is None,
                        own_task=self.has_task(uid), task_here=self.task_here(uid, here))
        said = action.note
        if action.kind == "retry":
            action = retried(waiting[0], waiting[1])
        if action.kind == "forget":
            self.pending.pop(uid, None)
        # A link that is retried waits until the review queue has the job (`taken`): a retry that is
        # refused or fails (another task runs, a network error) can then be asked for again.
        if action.kind in ("review", "fetch") and not action.retry:
            # A paper sent now replaces a link that was waiting. A paper looked up from earlier
            # messages leaves it waiting, unless it is that very link.
            if not earlier or (uid in self.pending and self.pending[uid][0] == action.link):
                self.pending.pop(uid, None)

        def taken(link: object, commit: str | None) -> None:
            if action.retry and self.pending.get(uid) is waiting:
                self.pending.pop(uid, None)
            if on_link is not None:
                on_link(link, commit)

        def wait_for_invitation() -> None:
            self.pending[uid] = (action.link, action.note, place)

        async def remember(label: str, result: core.ReviewResult) -> None:
            # Only a complete review is remembered: a failed or partial one never replaces a good
            # one, and a summary or a check is never used as a previous review.
            if not result.is_error and result.task == core.tasks.DEFAULT:   # the task may have changed with a new note
                self.last_review[uid] = result.text
            await deliver(label, result)

        await self.carry_out(uid, action, files, send, remember, said=said,
                             previous=lambda: previous or self.last_review.get(uid),
                             on_state=on_state, on_progress=on_progress, discuss=discuss, control=control,
                             on_link=taken, before_fetch=before_fetch, on_access_needed=wait_for_invitation,
                             conversation=conversation, where=where, channel_at=channel_at, speaker=speaker,
                             place=here)

    async def carry_out(self, uid: str, action: Action, files: Sequence, send: SendFn, deliver: DeliverFn, *,
                        said: str | None, previous: str | Callable[[], str | None] | None = None,
                        on_state: core.StateFn | None = None, on_progress: core.ProgressFn | None = None,
                        discuss: DiscussFn | None = None, control: ControlFn | None = None,
                        on_link: Callable[[object, str | None], None] | None = None,
                        before_fetch: Callable[[object, str], Awaitable[None]] | None = None,
                        on_access_needed: Callable[[], None] | None = None,
                        conversation: ConversationFn | None = None, where: str | None = None,
                        channel_at: float | None = None, speaker: str | None = None,
                        place: str | None = None) -> None:
        """Carry out what a message from uid was decided to ask for. `handle` ends here; a front
        end that decides itself, because it looks things up between two asks of `decide`
        (Discord), starts here. Nothing remembered per requester is read or written, except who
        has seen the consent note: the waiting link and the last review belong to whoever
        decided. So action.kind is never "retry" or "look up": the one who remembers the waiting
        link hands it over as a "fetch".

        files: the file a "review" names (action.file) has .filename and either .content (bytes)
        or, when the front end has not downloaded it, an awaitable .save(path) (a Discord
        attachment). said: what the requester wrote, which a fixed reply is reworded as an answer
        to. previous: the review a task with action.rereview is compared with (or a callable that
        gives it once the paper is there).

        send posts a first reply now; deliver(label, result) posts the result later and must work
        after this call has returned.

        on_state, if the front end gives one, is called with each state of the request: with
        core.RECEIVED as soon as the action is seen to be a task, before a repository is fetched
        and before any model call, then by the review queue for the job (core.QUEUED, ...), or
        with core.DROPPED if the request ends without a job. A front end may have reported
        core.RECEIVED itself already.

        on_progress, if the front end gives one, is called by the review queue with the text of
        each progress update while the task runs (bot/progress.py); the front end posts it.

        A "converse" gets a conversation reply (`_conversation_reply`); "help" and "tell" are
        sent as they are, with no model call.

        discuss writes and posts the reply to a "discuss" and control carries out a "control"
        and returns the fixed answer; the front end that can get such an action gives them.

        before_fetch, if given, is awaited with the link and the task just before a repository
        is fetched, so a front end with watched papers can note the commit it is at.

        on_link, if given, is called once the review queue has taken the job, before the first
        reply is written: with the paper's GitHub link and the commit the fetch named
        (core.fetched_commit; None when it named none), or with None and None for a paper sent
        as a file. It is not called for a request that ends without a job.

        on_access_needed, if given, is called when the bot account cannot see the repository,
        just before the access request is sent (the next thing `send` gets).

        conversation, if the front end gives one, reads the conversation before the message. It
        is awaited only when the small model writes a reply that uses it (a conversation reply,
        the first reply to a task request), never before the request is marked as seen, and for
        at most TALK_SECONDS: a conversation that cannot be read, or not in time, is left out.
        where names the place the conversation is in (a thread, a channel, a chat). When the
        conversation is longer than the reply's budget, the summary of its older part is kept
        under that name (`told`); without a name the newest messages are given alone.
        channel_at: when the message was posted (seconds since the epoch), given for a message
        in a channel outside any thread and for no other. The conversation is then only what was
        said there shortly before (context.recent): a channel holds many unrelated exchanges.
        speaker: how the requester is named in the conversation's turns, when that is not uid.
        place names the audience the message is in: the channel (also for a message in one of its
        threads) or the direct message; `where` when the front end gives none. A task belongs to
        the place it was asked in. Its paper is named only there, a soft stop word or a new note
        counts only there, and an owner's "stop" stops the tasks of the place it is said in."""
        place = place if place is not None else where
        if action.kind == "control":
            core.report(on_state, core.DROPPED)
            await send(await control(action.word))    # fixed text: no model call
            return
        if action.kind == "stop":
            core.report(on_state, core.DROPPED)
            await send(await self.stop(uid, action.word, place))    # fixed text, from what the queue did
            return
        if action.kind == "forget":                   # whoever remembers the waiting link has dropped it
            core.report(on_state, core.DROPPED)
            await send(LINK_FORGOTTEN)                # fixed text: no model call
            return
        if action.kind == "discuss":
            if action.text:                           # only thanks: one fixed line, no model run
                await send(action.text)
            else:
                await discuss()
            return
        if action.kind in ("say", "tell", "help", "converse"):
            core.report(on_state, core.DROPPED)       # the front end may have reported RECEIVED already
            if action.kind == "say":                  # must stay exact: reworded, every fact kept
                await send(await replies.natural(action.text, said))
            elif action.kind == "tell":
                await send(action.text)               # fixed text: no model call
            elif action.kind == "help":
                await send(help_text(self.platform, control is not None))
            else:
                await send(await self._conversation_reply(uid, action, control is not None, conversation, where,
                                                          channel_at=channel_at, speaker=speaker, place=place))
            return

        core.report(on_state, core.RECEIVED)
        if on_state is not None:
            await asyncio.sleep(0)    # what the front end started on RECEIVED goes out before anything slow
        # Read beside the fetch, so the first reply does not wait for it.
        talk = asyncio.ensure_future(self._talk(conversation if replies.model_written() else None, channel_at))
        label = action.link.label if action.kind == "fetch" else files[action.file].filename
        prep = self.prepare(uid, Preparing(action, label, place, tell=send))
        choice = None
        if action.task == core.tasks.DEFAULT:
            # The review may only be a guess: the note's words named no task ("sumarize this pls",
            # another language). The small model is then asked once which task was meant, while the
            # paper is fetched; `_job` waits for the answer before it queues the job.
            choice = asyncio.ensure_future(self._choose(action))
        job = None
        try:
            job = await self._job(uid, prep, files, send, deliver, said=said, previous=previous,
                                  on_state=on_state, on_progress=on_progress, on_link=on_link,
                                  before_fetch=before_fetch, on_access_needed=on_access_needed, place=place,
                                  choice=choice)
        finally:
            if choice is not None and not choice.done():
                choice.cancel()                       # no job came of it: nothing waits for the answer
            self.prepared(uid, prep)
            if job is None:
                talk.cancel()
                core.report(on_state, core.DROPPED)
        if job is None:
            return
        label, ahead, previous = job
        if choice is not None and not choice.cancelled() and choice.result():
            # The model that would write the first reply just failed to answer: fixed text, which
            # names the task that started, and one line on how to get another.
            talk.cancel()
            first = replies.template_ack(label, ahead, followup=previous is not None, task=action.task)
            first += f" {TASK_UNSURE}"
        else:
            said_before = await self.told(where, await talk, context.small_tokens())
            first = await replies.ack(label, ahead, followup=previous is not None, note=action.note,
                                      task=action.task, context=said_before)
        if action.no_previous:
            first += f" {NO_EARLIER_REVIEW}"
        if uid not in self.greeted:
            self.greeted.add(uid)
            first += self.platform.consent
        await send(first)

    async def _choose(self, action: Action) -> bool:
        """Ask the small model which task action's note means and set it on the action. Returns
        whether the choice was lost (replies.choose_task), so that the task is a review only as
        a guess. A note that changed meanwhile is not sorted by the answer for the old one."""
        note = action.note
        meant, lost = await replies.choose_task(note)
        if action.note != note or action.task != core.tasks.DEFAULT:
            return False
        if meant and meant != action.task:
            action.task, action.rereview = meant, False     # only a review is compared with an earlier one
        return lost

    async def _talk(self, conversation: ConversationFn | None,
                    channel_at: float | None = None) -> list[context.Turn]:
        """The conversation before the message, as the front end reads it; nothing when it gives
        none, cannot read it, or takes longer than TALK_SECONDS. A reply never fails for it.
        channel_at: only what was said shortly before that time counts (context.recent)."""
        if conversation is None:
            return []
        try:
            turns = list(await asyncio.wait_for(conversation(), TALK_SECONDS))
            return turns if channel_at is None else context.recent(turns, channel_at)
        except Exception as e:
            core.log(f"the conversation could not be read for a reply: {type(e).__name__}: {e}")
            return []

    async def told(self, where: str | None, turns: Sequence[context.Turn], budget: int) -> str:
        """The conversation as a reply with a budget of that many tokens is given it: all of it
        when it fits; else the newest turns word for word, after the summary of the older ones
        that is kept for the place `where` (context.Summaries), when there is one in time."""
        text, older = context.fitted(turns, budget)
        if not older or not replies.model_written():
            return text
        summary = await self.summaries.of(where, older)
        return context.with_summary(summary[:context.summary_room(budget) * context.CHARS_PER_TOKEN], text)

    async def _conversation_reply(self, uid: str, action: Action, watching: bool,
                                  conversation: ConversationFn | None = None, where: str | None = None, *,
                                  channel_at: float | None = None, speaker: str | None = None,
                                  place: str | None = None) -> str:
        """The conversation reply to a message of uid that starts no task. A bare mention gets
        fixed text where it can: where uid's task stands, or one line on how to send a paper when
        nothing was said in the place before or the place is a channel outside a thread. Anything else is answered by the small model from the fact sheet,
        where uid's task stands in the review queue at this moment, and the newest part of the
        conversation; the fallback is one sentence: where the task stands (after `HOW_TO_STOP`
        when the message asks about stopping it), or how to send a paper. The paper of the task
        is named only in the place it was asked in (place); elsewhere it is "your review"."""
        standing = self.queue.standing(uid)
        preparing = self.being_prepared(uid)
        if standing:
            stands = where_it_stands(standing, same_place(standing.place, place))
        elif preparing:
            prep = preparing[-1]
            what = _what(prep.action.task, prep.label, same_place(prep.place, place))
            stands = prep.stands.format(What=what[0].upper() + what[1:])
        else:                                         # finished, and not a fetch that failed meanwhile
            finished = self.recent.get(uid, ("",))[0] == "finished"
            stands = JUST_ENDED if action.own_task and finished else None
        if not action.note and stands:
            return stands
        turns = await self._talk(conversation, channel_at)
        # A bare mention gets one short line. In a thread or a direct message the conversation may
        # show the next step, so the model writes it; in a channel, where the last hour holds talk
        # the mention is not about, and where nothing was said, it is the fixed line.
        if not action.note and (not turns or channel_at is not None):
            return self.platform.how
        fallback = stands or self.platform.how
        busy = standing is not None or bool(preparing)
        if stands and busy and action.note and STOP_ASKED.search(action.note):
            fallback = f"{HOW_TO_STOP} {stands}"
        said_before = await self.told(where, turns, context.small_tokens())
        if stands and busy and self.platform.result_goes:    # for the model only: the fixed line stays short
            stands = f"{stands} {self.platform.result_goes}"
        return await replies.conversation(action.note, facts=fact_sheet(self.platform, watching),
                                          standing=stands, fallback=fallback, context=said_before,
                                          speaker=speaker or uid)

    async def stop(self, uid: str, word: tuple[str, str], place: str | None = None) -> str:
        """Carry out what `stop_word` found in a message of uid and say what was done, as fixed
        text from what the review queue reports. place: where the message is.

        A requester stops their own task: one that is being prepared never starts, a waiting one
        is taken out, a running one is ended. With a new note the task is started again (or,
        while it waits, just given the note). Other words after a stop word start nothing.

        A soft word and a new note are about what was asked for in this place only.

        The bot's owner, with no task of their own, stops other people's: "stop" or "cancel" as
        the whole message stops every task that was asked for in this place. The owner's "stop all"
        stops every task there is, also beside one of their own. Both reach requests that are
        still being prepared; each requester is told. A soft word never touches someone else's task.

        Nothing is said to be stopped that was not, and a paper is named only in the place its
        task was asked in."""
        kind, new = word
        shown = new if len(new) <= NOTE_SHOWN else new[:NOTE_SHOWN - 1].rstrip() + "\u2026"
        here_only = kind in ("mine", "restart")
        preps = [p for p in self.being_prepared(uid) if not here_only or same_place(p.place, place)]
        mine = self.queue.standing(uid)
        if mine is not None and here_only and not same_place(mine.place, place):
            mine = None

        def text(fixed: str, task: str, label: str, asked_in: str | None, theirs: bool = False, **more) -> str:
            what = _what(task, label, same_place(asked_in, place), theirs)
            return fixed.format(what=what, What=what[0].upper() + what[1:], **more)

        def remember(what: str, task: str, label: str, asked_in: str | None) -> None:
            self.recent[uid] = (what, task, label, time.monotonic(), asked_in)

        if kind == "restart":
            task = None if core.tasks.names_none(new) else core.tasks.choose(new)
            # The queue first: a request beside a job of the same requester will be refused.
            standing = self.queue.refocus(uid, new, task) if mine is not None else None
            if standing is not None:
                return text(RESTARTED if standing.running else RENOTED, standing.task, standing.label,
                            standing.place, note=shown)
            if preps:
                prep = preps[-1]
                prep.renote(new, task)
                return text(RENOTED, prep.action.task, prep.label, prep.place, note=shown)
        else:
            said = []
            for prep in preps:                        # all of them before anything is awaited
                prep.stop()
                if prep.action.retry:                 # the link that waited on an invitation is given up too
                    self.pending.pop(uid, None)
                remember("stopped", prep.action.task, prep.label, prep.place)
                said.append(text(STOPPED_FETCHING if prep.fetching else NOT_STARTED, prep.action.task, prep.label,
                                 prep.place))
            owner = uid in self.owners
            others = [p for who in self.preparing if who != uid for p in self.being_prepared(who)]
            busy = bool(others) or self.queue.has_jobs()      # before anything is stopped
            theirs = []
            if owner and (kind == "all" or (kind == "stop" and not said and mine is None)):
                theirs = [p for p in others if kind == "all" or place is None or p.place == place]
                for prep in theirs:
                    prep.stop()
            if mine is not None:
                for stopped in await self.queue.stop(uid):
                    remember("stopped", stopped.task, stopped.label, stopped.place)
                    fixed = (STOPPED_WAITING if not stopped.was_running else
                             STOPPED_RUNNING if stopped.ended else STOPPING)
                    said.append(text(fixed, stopped.task, stopped.label, stopped.place))
            if said and kind == "mine" and _MAYBE_A_NOTE.match(new):
                said[-1] += HOW_TO_RESTART
            if kind == "all" and owner or (kind in ("stop", "all") and not said and mine is None and busy):
                if not owner:
                    return NOT_YOURS
                for prep in theirs:
                    await self._tell_stopped(prep)
                    said.append(text(STOPPED_OTHERS, prep.action.task, prep.label, prep.place, theirs=True))
                done = await self.queue.stop(None, everything=kind == "all", by_other=True, place=place)
                said += [text(STOPPED_OTHERS, s.task, s.label, s.place, theirs=True) for s in done]
                if not said and kind == "stop" and place is not None:
                    return NOT_HERE
            if said:
                return " ".join(said)
        # Nothing was stopped: say what is true instead.
        what, task, label, when, asked_in = self.recent.get(uid, ("", "", "", 0.0, None))
        if what and time.monotonic() - when <= RECENT_SECONDS:
            if what == "finished":
                return text(ALREADY_FINISHED, task, label, asked_in)
            return NOTHING_TO_STOP + text(STOPPED_BEFORE, task, label, asked_in)
        return NOTHING_TO_STOP

    @staticmethod
    async def _tell_stopped(prep: Preparing) -> None:
        """Tell the requester of a request that was being prepared that the owner stopped it."""
        try:
            if prep.tell is not None:
                await prep.tell(core.STOPPED_BY_OWNER.format(noun=core.tasks.get(prep.action.task).noun))
        except Exception as e:
            core.log(f"could not tell a requester that their request was stopped: {type(e).__name__}: {e}")

    async def _job(self, uid: str, prep: Preparing, files: Sequence, send: SendFn, deliver: DeliverFn, *,
                   said: str | None, previous, on_state: core.StateFn | None,
                   on_progress: core.ProgressFn | None, on_link, before_fetch, on_access_needed,
                   place: str | None = None, choice: Awaitable | None = None):
        """Get the paper of a task and give the job to the review queue. Returns (label, jobs
        ahead, the review to compare with), or None when the requester was told why there is no
        job. prep: the request; once it is stopped nothing more is said or done for it.
        choice: the task choice that is being made meanwhile (`_choose`), which sets the
        action's task; it is awaited once the paper is here, before the job is queued."""
        action = prep.action
        note, link, task = action.note, action.link, action.task
        inbox = core.new_inbox()
        if action.kind == "review":
            paper = files[action.file]
            path, label = inbox / safe_name(paper.filename), paper.filename
            try:
                if hasattr(paper, "save"):            # not downloaded yet: it saves itself
                    await paper.save(path)
                else:
                    path.write_bytes(paper.content)
            except Exception:                         # e.g. the message was deleted: keep no partial copy
                core.discard(inbox)
                if prep.stopped:
                    return None
                raise
        else:
            try:
                if before_fetch is not None:
                    await before_fetch(link, task)
                path = await asyncio.to_thread(self.fetch, link, inbox, requester_is_owner=uid in self.owners)
            except core.SourceError as e:
                core.discard(inbox)
                if prep.stopped:
                    return None
                needs_access = isinstance(e, core.AccessNeeded)
                if needs_access and on_access_needed is not None:
                    on_access_needed()
                # After "done" the access request is not repeated: the link still waits, and the
                # requester is told that it still cannot be seen and what to check.
                await send(await replies.natural(e.still if needs_access and action.retry else str(e), said))
                return None
            except Exception:                         # anything unexpected: still keep no copy
                core.discard(inbox)
                raise
            label = link.label
        if choice is not None:
            await choice
            note, task = action.note, action.task
        if callable(previous):
            previous = previous()
        previous = previous if action.rereview else None
        commit = None if action.kind == "review" else core.fetched_commit(path)

        async def reply(result: core.ReviewResult) -> None:
            if result.subtype != "stopped":           # one an owner stopped is no result of the task
                self.recent[uid] = ("finished", result.task, label, time.monotonic(), place)
            await deliver(label, result)

        if prep.stopped:
            core.discard(inbox)
            return None
        note, task = action.note, action.task         # a new note may have come meanwhile
        busy_with = self.queue.standing(uid)          # the requester's earlier job, which makes this one refused
        try:
            ahead = self.queue.submit(core.Job(uid, path, reply, note=note, previous_review=previous, task=task,
                                               label=label, place=place), on_state, on_progress)
        except core.AlreadyQueued:
            fixed = STILL_BUSY.format(what=_what(busy_with.task, busy_with.label,
                                                 same_place(busy_with.place, place)))
            await send(await replies.natural(fixed, said))
            return None
        except core.QueueFull:
            await send(await replies.natural(QUEUE_FULL, said))
            return None
        if on_link is not None:
            on_link(None if action.kind == "review" else link, commit)
        return label, ahead, previous


def result_line(label: str, result: core.ReviewResult, when: datetime) -> str:
    """What is kept of a result in the conversation's turns: that it was posted, for which paper
    and on which day. Never its text."""
    return f"[{core.tasks.status(result.task, not result.is_error)} for `{label}`, posted {when:%Y-%m-%d}]"


class RememberingHandler(Handler):
    """Handler for a front end that cannot read earlier messages (Teams, Zalo): it keeps the turns
    of each conversation itself (context.Memory), in memory only, and handles a message once."""

    def __init__(self, platform: Platform, queue: core.ReviewQueue, *, fetch=core.fetch_github,
                 clock: Callable[[], datetime] | None = None) -> None:
        super().__init__(platform, queue, fetch=fetch)
        self.memory = context.Memory()
        self.edits = Edits()                          # which messages were handled, for one that is edited
        self.clock = clock or (lambda: datetime.now().astimezone())

    @staticmethod
    def message_key(conversation_id: str | None, message_id: str) -> Hashable:
        """What names a message, for handling it once."""
        return conversation_id, message_id

    async def handle(self, uid: str, text: str | None, files: Sequence, attachments: Sequence[str],
                     send: SendFn, deliver: DeliverFn, *, conversation_id: str | None = None,
                     speaker: str | None = None, message_id: str | None = None, **given) -> None:
        """Handler.handle for one message. conversation_id names the conversation it is in and
        speaker the requester as the conversation shows them. With a conversation named, the
        message of an allowlisted requester and everything the bot says in answer are kept as its
        turns, and the reply is given the turns before the message. A message named by
        message_id is handled once."""
        if message_id and not self.edits.claim(self.message_key(conversation_id, message_id)):
            return
        if conversation_id is None or not self.permits(uid):
            await super().handle(uid, text, files, attachments, send, deliver, **given)
            return
        before = self.memory.turns(conversation_id)
        said = [self.platform.note_of(text, given.get("bot_name")) or ""]
        said += [f"[attached: {name}]" for name in [f.filename for f in files] + list(attachments)]
        self.memory.add(conversation_id, speaker or uid, "\n".join(part for part in said if part))

        async def say(reply: str):
            self.memory.add(conversation_id, context.BOT, reply)
            return await send(reply)

        async def post(label: str, result: core.ReviewResult) -> None:
            await deliver(label, result)              # one that could not be posted is not kept as posted
            self.memory.add(conversation_id, context.BOT, result_line(label, result, self.clock()), result=True)

        async def conversation() -> list[context.Turn]:
            return before

        await super().handle(uid, text, files, attachments, say, post, conversation=conversation,
                             where=conversation_id, speaker=speaker, **given)

    def said(self, conversation_id: str, text: str, speaker: str = context.BOT) -> None:
        """Keep as a turn what was said in a conversation outside `handle`."""
        self.memory.add(conversation_id, speaker, text)
