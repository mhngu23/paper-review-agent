"""Why a run of the agent failed: plain words for the requester, the cause for the owner.

A run (backend/review.py, backend/discuss.py) can fail in three ways a requester can tell apart:
- the model is not answering: a rate limit, the account's usage limit, a sign-in that expired,
  an outage. In the SDK's stream that is an assistant message with `error` set (its text is the
  API's own, "You've hit your limit ..." or "API Error: ..."), a rate limit event with status
  "rejected", and a result with `is_error` whose subtype is still "success", often with the HTTP
  status of the failed call;
- a cap was reached: the result's subtype is "error_max_turns" or "error_max_budget_usd";
- anything else.

`Watch` follows one run's messages and gives a `Failure`: `kind`, and `detail` for the log. The
detail holds the subtype, the SDK's error text and which setting to look at. It is never shown
in chat. It never holds what the agent itself wrote, which may quote the paper: only the text
of a message the SDK marked as an API error. `told` gives the fixed sentences a requester reads.
Nothing here does any I/O.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from claude_agent_sdk import AssistantMessage, RateLimitEvent, TextBlock

MODEL, CAP, OTHER = "model", "cap", "other"
CAPS = {"error_max_turns": "the turn cap", "error_max_budget_usd": "the usage cap"}
ERROR_CHARS = 200           # of the API's error text kept for the log
# An "invalid_request" is the bot's own doing (a prompt the API refuses), not the model being away.
_NOT_THE_MODEL = {"invalid_request"}

# What the requester reads. {noun}: "review", "summary", "reply", ...
TOLD = {
    MODEL: ("The {noun} did not finish because the model I work with stopped answering. That is on my side, "
            "not a problem with your paper. Try again in a while, and tell the bot's owner if it keeps happening."),
    CAP: ("The {noun} did not finish: it reached the limit set for one {noun}. Asking again will most likely "
          "stop at the same point, so tell the bot's owner if you need all of it."),
    OTHER: ("The {noun} did not finish because something went wrong on my side. Try again in a few minutes, "
            "and tell the bot's owner if it happens again."),
}
NOTHING_WRITTEN = "It had not written anything yet."
PARTIAL = "What it had written before it stopped follows."
# What the owner reads in the log after the cause. {caps}: the settings that cap this kind of run.
ADVICE = {
    MODEL: "check the Claude login on this machine (or ANTHROPIC_API_KEY) and the account's usage limits",
    CAP: "raise {caps} in .env for longer runs",
    OTHER: "",
}


@dataclass(frozen=True)
class Failure:
    kind: str           # MODEL, CAP or OTHER
    detail: str         # for the owner's log, never for chat
    subtype: str = "error"      # the run's own word for how it ended


def told(kind: str, noun: str, partial: bool | None = None) -> str:
    """The fixed sentences for a requester. partial: the run had written part of its result,
    which the caller puts after this text; None for a run that has no such thing (a reply)."""
    text = TOLD[kind].format(noun=noun)
    if partial is None:
        return text
    return f"{text} {PARTIAL if partial else NOTHING_WRITTEN}"


def _one_line(text: object) -> str:
    return " ".join(str(text or "").split())[:ERROR_CHARS]


class Watch:
    """Follows the messages of one run for signs that the model is not answering."""

    def __init__(self) -> None:
        self._seen: list[str] = []
        self._model = False

    def see(self, message: object) -> None:
        """One message of the run, of any type."""
        if isinstance(message, AssistantMessage) and message.error:
            said = " ".join(b.text for b in message.content if isinstance(b, TextBlock))
            self._seen.append(f"model error {message.error}: {_one_line(said)}")
            self._model = self._model or message.error not in _NOT_THE_MODEL
        elif isinstance(message, RateLimitEvent) and message.rate_limit_info.status == "rejected":
            info = message.rate_limit_info
            resets = ""
            if info.resets_at:
                resets = f", resets at {datetime.fromtimestamp(info.resets_at, timezone.utc):%Y-%m-%d %H:%M} UTC"
            self._seen.append(f"rate limit {info.rate_limit_type or 'unknown'} rejected{resets}")
            self._model = True

    def failure(self, subtype: str | None, *, caps: str = "", result: object = None, errors: object = None,
                api_error_status: int | None = None, terminal_reason: str | None = None,
                raised: BaseException | None = None) -> Failure:
        """Why the run failed. subtype, result (its text), errors, api_error_status and
        terminal_reason are those of the result message or of the ResultError; raised is any
        other exception that ended the run. caps names the settings that cap this kind of run."""
        api_error = api_error_status is not None or terminal_reason == "api_error"
        if subtype in CAPS:
            kind = CAP
        elif self._model or api_error or subtype == "success":   # "success" with is_error: the last call failed
            kind = MODEL
        else:
            kind = OTHER
        parts = [f"subtype {subtype or 'none'}"]
        if subtype in CAPS:
            parts.append(f"it reached {CAPS[subtype]}")
        if terminal_reason:
            parts.append(f"terminal reason {terminal_reason}")
        if api_error_status is not None:
            parts.append(f"API status {api_error_status}")
        parts += self._seen
        if isinstance(errors, (list, tuple)) and errors:
            parts.append("errors: " + _one_line("; ".join(map(str, errors))))
        # The result text of a failed model call is the API's error. Of any other run it is what
        # the agent said last, which may quote the paper, so it is left out.
        if kind == MODEL and result and not self._seen:
            parts.append(f"result: {_one_line(result)}")
        if raised is not None:
            parts.append(f"{type(raised).__name__}: {_one_line(raised)}")
        advice = ADVICE[kind].format(caps=caps)
        return Failure(kind, "; ".join(parts) + (f". To fix: {advice}." if advice else ""), subtype or "error")
