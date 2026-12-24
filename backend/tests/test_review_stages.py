"""run_review reports the stages of a run to its stage callback. The agent is replaced by a
recorded run: no model, no network, and the repo's .env is not read."""

import asyncio
import sys
from pathlib import Path

import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage, StreamEvent, TextBlock, ToolUseBlock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import review  # noqa: E402
import stages  # noqa: E402


def said(*blocks):
    return AssistantMessage(content=list(blocks), model="m")


def stream(event, parent=None):
    return StreamEvent(uuid="u", session_id="s", event=event, parent_tool_use_id=parent)


RUN = [
    said(TextBlock("I'll read the paper first."), ToolUseBlock("t1", "Read", {"file_path": "paper/p.pdf"})),
    said(ToolUseBlock("t2", "Read", {"file_path": "paper/p.pdf"})),
    said(ToolUseBlock("t3", "Write", {"file_path": "scratch/refs.bib", "content": "@misc{a}\n@misc{b}\n"})),
    stream({"type": "content_block_start", "content_block": {"type": "text"}}, parent="t9"),
    stream({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "# From a subagent"}}, parent="t9"),
    stream({"type": "content_block_start", "content_block": {"type": "text"}}),
    stream({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "# Review: P"}}),
    said(TextBlock("# Review: P\n## Summary")),
    ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=4,
                  session_id="s", total_cost_usd=0.1, result="# Review: P\n## Summary"),
]


@pytest.fixture
def recorded(monkeypatch, tmp_path):
    """run_review with the agent replaced by RUN; returns (the paper, the options each run got)."""
    options_seen = []

    async def fake_query(*, prompt, options):
        options_seen.append(options)
        for message in RUN:
            yield message

    def fake_workspace(paper, workspace, task="review"):
        (workspace / ".claude" / "skills").mkdir(parents=True)
        return f"PDF at ./paper/{paper.name}"

    monkeypatch.setattr(review, "query", fake_query)
    monkeypatch.setattr(review, "prepare_workspace", fake_workspace)
    monkeypatch.setattr(review, "load_dotenv", lambda *a, **kw: None)
    monkeypatch.setattr(review, "WORK_ROOT", tmp_path / "work")
    paper = tmp_path / "p.pdf"
    paper.write_bytes(b"%PDF-1.4 test")
    return paper, options_seen


def test_the_stage_callback_gets_each_stage_once_as_the_run_reaches_it(recorded):
    paper, _ = recorded
    seen = []
    result = asyncio.run(review.run_review(paper, on_stage=seen.append))
    assert [stages.describe(s, "review") for s in seen] == [
        "reading the paper", "checking 2 references", "writing the review"]
    assert result.text == "# Review: P\n## Summary" and not result.is_error


def test_a_stage_callback_that_raises_does_not_stop_the_run(recorded, capsys):
    paper, _ = recorded
    calls = []

    def broken(stage):
        calls.append(stage.name)
        raise RuntimeError("the chat platform is down")

    result = asyncio.run(review.run_review(paper, on_stage=broken))
    assert result.text == "# Review: P\n## Summary" and not result.is_error
    assert calls == [stages.READING, stages.REFERENCES, stages.WRITING]


def test_the_text_is_followed_as_it_is_written_only_when_a_stage_callback_is_given(recorded):
    paper, options_seen = recorded
    result = asyncio.run(review.run_review(paper))
    asyncio.run(review.run_review(paper, on_stage=lambda stage: None))
    assert [o.include_partial_messages for o in options_seen] == [False, True]
    assert result.text == "# Review: P\n## Summary"
