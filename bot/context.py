"""The conversation a reply is part of, as text within a budget. Free of any chat SDK.

A front end gathers the messages of the place a message is in (a thread, a DM, the recent
messages of a channel): those addressed to the bot and the bot's own, oldest first, each as a
`Turn` with who said it. It reads them when a reply is written and stores none of them. Teams
cannot read earlier messages, so its turns are kept here in memory (`Memory`), lost on restart.
Nothing in this module writes to disk.

The budget is counted in tokens by a plain estimate: four characters are one token. The cap for
any reply is CONTEXT_MAX_TOKENS (500000 unless set). A reply of the small model gets a smaller
slice, CONTEXT_SMALL_TOKENS (8000 unless set), so it stays fast; a reply of the main model gets
up to the cap, and never more than `MAIN_MODEL_TOKENS`, which is what that model takes beside
the paper it reads. When a conversation is longer than its budget the newest messages are kept
(`newest`).
"""

from __future__ import annotations

import os
from collections import OrderedDict
from dataclasses import dataclass
from typing import Sequence

DEFAULT_MAX_TOKENS = 500_000
DEFAULT_SMALL_TOKENS = 8_000
MAIN_MODEL_TOKENS = 100_000     # of a conversation given to the main model, whatever the cap says
CHARS_PER_TOKEN = 4
CUT = " (cut)"
BOT = "bot"                     # the speaker of the bot's own turns
PLACES = 500                    # how many places are kept in memory at once


@dataclass(frozen=True)
class Turn:
    """One message of a conversation. result: it is a result the bot posted. at: where the
    message stands in its place, a number that only grows (a message ID, a timestamp, a count)."""
    speaker: str
    text: str
    result: bool = False
    at: float = 0.0


def tokens(text: str) -> int:
    """About how many tokens text is: its characters divided by four, rounded up."""
    return (len(text) + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN


def _setting(name: str, default: int) -> int:
    try:
        value = int(os.environ.get(name) or "")
    except ValueError:
        return default
    return value if value > 0 else default


def max_tokens() -> int:
    """The most of a conversation any reply is given: CONTEXT_MAX_TOKENS, 500000 unless set."""
    return _setting("CONTEXT_MAX_TOKENS", DEFAULT_MAX_TOKENS)


def small_tokens() -> int:
    """The slice of a conversation a reply of the small model is given (a conversation reply,
    a first reply): CONTEXT_SMALL_TOKENS, 8000 unless set, and never above the cap."""
    return min(_setting("CONTEXT_SMALL_TOKENS", DEFAULT_SMALL_TOKENS), max_tokens())


def main_tokens() -> int:
    """What a reply of the main model is given (a discussion reply): the cap, within what the
    model takes."""
    return min(max_tokens(), MAIN_MODEL_TOKENS)


def entry(turn: Turn, room: int | None = None) -> str:
    """A turn as one entry of the text: who said it, then what. Cut to room characters."""
    text = f"{turn.speaker}: {turn.text.strip()}"
    return text if room is None or len(text) <= room else text[:max(0, room - len(CUT))].rstrip() + CUT


def newest(turns: Sequence[Turn], budget: int) -> tuple[str, list[Turn]]:
    """(the newest turns that fit in budget tokens, oldest first, as text; the older turns that
    were left out). A turn is kept word for word; only one that alone is more than half the
    budget is cut."""
    room, kept, first = budget * CHARS_PER_TOKEN, [], len(turns)
    for i in range(len(turns) - 1, -1, -1):
        text = entry(turns[i], budget * CHARS_PER_TOKEN // 2)
        if len(text) + 2 > room:
            break
        kept.append(text)
        room, first = room - len(text) - 2, i
    return "\n\n".join(reversed(kept)), list(turns[:first])


class Memory:
    """The turns of each place, kept in memory for a front end that cannot read earlier messages
    (Teams): at most the cap per place, the oldest dropped first, and at most `PLACES` places.
    Lost on restart; nothing is written to disk."""

    def __init__(self) -> None:
        self._places: OrderedDict[str, list[Turn]] = OrderedDict()
        self._count = 0

    def add(self, place: str, speaker: str, text: str, *, result: bool = False) -> None:
        """Keep one message of place: who said it and what."""
        if not text.strip():
            return
        self._count += 1
        turns = self._places.setdefault(place, [])
        self._places.move_to_end(place)
        turns.append(Turn(speaker, text.strip(), result, float(self._count)))
        room = max_tokens()
        while len(turns) > 1 and sum(tokens(entry(t)) for t in turns) > room:
            del turns[0]
        while len(self._places) > PLACES:
            self._places.popitem(last=False)

    def turns(self, place: str) -> list[Turn]:
        """The turns kept for place, oldest first."""
        return list(self._places.get(place, ()))
