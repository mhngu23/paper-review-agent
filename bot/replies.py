"""The bot's immediate "got it" reply, written to sound natural rather than canned.

A small, fast model writes one or two sentences from the facts (what was received,
the queue position, the requester's note, whether it's a re-review). If that call
fails or takes longer than ACK_TIMEOUT_S, a randomly chosen template is used.
Set ACK_STYLE=template in .env to skip the model call entirely.
"""

from __future__ import annotations

import asyncio
import os
import random

from claude_agent_sdk import AssistantMessage, ClaudeAgentOptions, TextBlock, query

ACK_TIMEOUT_S = 12

_SYSTEM = """\
You write the first, immediate reply of a research-paper review bot in a chat app.
Write 1-2 short, friendly sentences, like a helpful colleague; vary your wording.
Facts you must convey: you received the paper (name it as given), and either that you're
starting now or how many reviews are ahead. If it's a re-review, say you'll check what changed
since the last review. If the requester asked for something (a focus, a section), acknowledge it
briefly and don't promise more than a review can do. Mention the review takes a few minutes.
No emoji spam (one at most), no markdown headings, no greetings like "Hello!".
Never comment on the paper's quality: you haven't read it yet. Output only the message."""

_TEMPLATES = [
    "Got `{label}`, {where}. I'll post the review here in a few minutes.",
    "Thanks! `{label}` is in, {where}. Give me a few minutes.",
    "On it: `{label}`, {where}. The review will land here when it's done.",
    "Received `{label}`. {Where}; it usually takes a few minutes.",
]


def _where(ahead: int) -> str:
    return "starting now" if ahead == 0 else f"{ahead} review{'s' if ahead > 1 else ''} ahead of yours"


def template_ack(label: str, ahead: int, *, followup: bool = False, note: str | None = None) -> str:
    where = _where(ahead)
    text = random.choice(_TEMPLATES).format(label=label, where=where, Where=where[0].upper() + where[1:])
    if followup:
        text += " I'll check what changed since the last review."
    if note:
        text += " I'll keep your note in mind."
    return text


async def _model_ack(label: str, ahead: int, followup: bool, note: str | None) -> str:
    facts = (f"Paper received: {label}\nQueue: {_where(ahead)}\nRe-review: {'yes' if followup else 'no'}\n"
             f"Requester's note: {note[:500] if note else '(none)'}")
    options = ClaudeAgentOptions(
        model=os.environ.get("ACK_MODEL") or "haiku",
        system_prompt=_SYSTEM,
        tools=[],
        setting_sources=[],
        max_turns=1,
        extra_args={"no-session-persistence": None},
    )
    text = ""
    async for msg in query(prompt=facts, options=options):
        if isinstance(msg, AssistantMessage):
            text = "".join(b.text for b in msg.content if isinstance(b, TextBlock)) or text
    text = text.strip()
    if not text or len(text) > 600:
        raise ValueError("unusable reply")
    return text


async def ack(label: str, ahead: int, *, followup: bool = False, note: str | None = None) -> str:
    if (os.environ.get("ACK_STYLE") or "model").lower() == "template":
        return template_ack(label, ahead, followup=followup, note=note)
    try:
        return await asyncio.wait_for(_model_ack(label, ahead, followup, note), ACK_TIMEOUT_S)
    except Exception:
        return template_ack(label, ahead, followup=followup, note=note)
