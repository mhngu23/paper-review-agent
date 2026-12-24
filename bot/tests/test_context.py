"""The conversation as context: the budget, the newest messages kept, the turns kept in memory."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import context  # noqa: E402
from context import Turn  # noqa: E402


@pytest.fixture(autouse=True)
def no_settings(monkeypatch):
    monkeypatch.delenv("CONTEXT_MAX_TOKENS", raising=False)
    monkeypatch.delenv("CONTEXT_SMALL_TOKENS", raising=False)
    return monkeypatch


def test_tokens_are_estimated_as_characters_divided_by_four():
    assert [context.tokens(text) for text in ("", "a", "abcd", "abcde", "x" * 400)] == [0, 1, 1, 2, 100]


@pytest.mark.parametrize("value, cap", [(None, 500_000), ("", 500_000), ("300000", 300_000), ("many", 500_000),
                                        ("0", 500_000), ("-5", 500_000)])
def test_the_cap_is_500000_tokens_unless_the_setting_gives_a_number_above_zero(no_settings, value, cap):
    if value is not None:
        no_settings.setenv("CONTEXT_MAX_TOKENS", value)
    assert context.max_tokens() == cap


def test_the_small_models_slice_is_8000_tokens_unless_set_and_never_above_the_cap(no_settings):
    assert context.small_tokens() == 8000
    no_settings.setenv("CONTEXT_SMALL_TOKENS", "2000")
    assert context.small_tokens() == 2000
    no_settings.setenv("CONTEXT_MAX_TOKENS", "500")
    assert context.small_tokens() == 500


def test_the_main_model_gets_up_to_the_cap_within_what_it_takes(no_settings):
    assert context.main_tokens() == context.MAIN_MODEL_TOKENS == 100_000
    no_settings.setenv("CONTEXT_MAX_TOKENS", "20000")
    assert context.main_tokens() == 20_000


def test_a_conversation_within_the_budget_is_given_whole_oldest_first_with_who_said_it():
    turns = [Turn("alice", "can you review this?"), Turn("bot", "Got `p.pdf`, starting now."), Turn("bob", "and mine?")]
    text, older = context.newest(turns, 100)
    assert text == "alice: can you review this?\n\nbot: Got `p.pdf`, starting now.\n\nbob: and mine?" and older == []


def test_when_the_budget_is_short_the_newest_messages_are_kept_word_for_word():
    turns = [Turn("alice", f"message {i} " + "x" * 30) for i in range(10)]
    text, older = context.newest(turns, 30)                      # 120 characters: two entries of 49 and a break
    assert text == "\n\n".join(context.entry(t) for t in turns[8:])
    assert older == turns[:8]


def test_one_very_long_message_is_cut_and_does_not_push_everything_else_out():
    turns = [Turn("alice", "short question"), Turn("bot", "y" * 4000), Turn("alice", "and now?")]
    text, older = context.newest(turns, 200)                     # 800 characters
    assert text.endswith("alice: and now?") and "y" * 300 in text and context.CUT in text
    assert len(text) <= 800 and older == []


def test_no_budget_or_no_turns_gives_nothing():
    assert context.newest([], 100) == ("", [])
    turn = Turn("alice", "hello there")
    assert context.newest([turn], 1) == ("", [turn])


# ---------- the turns kept in memory (Teams) ----------

def test_memory_keeps_the_turns_of_each_place_apart_and_in_order():
    memory = context.Memory()
    memory.add("chat-1", "alice", "hi")
    memory.add("chat-2", "bob", "hello")
    memory.add("chat-1", "bot", "Send me a paper.", result=False)
    memory.add("chat-1", "alice", "   ")                         # nothing said: not kept
    assert [(t.speaker, t.text) for t in memory.turns("chat-1")] == [("alice", "hi"), ("bot", "Send me a paper.")]
    assert [t.text for t in memory.turns("chat-2")] == ["hello"] and memory.turns("chat-3") == []
    ats = [t.at for t in memory.turns("chat-1")]
    assert ats == sorted(ats) and len(set(ats)) == 2


def test_memory_stays_under_the_cap_by_dropping_the_oldest(no_settings):
    no_settings.setenv("CONTEXT_MAX_TOKENS", "50")               # 200 characters
    memory = context.Memory()
    for i in range(20):
        memory.add("chat", "alice", f"message {i:02d} " + "x" * 30)
    kept = memory.turns("chat")
    assert kept[-1].text.startswith("message 19") and 1 < len(kept) < 6
    assert sum(context.tokens(context.entry(t)) for t in kept) <= 50


def test_memory_keeps_a_bounded_number_of_places(monkeypatch):
    monkeypatch.setattr(context, "PLACES", 3)
    memory = context.Memory()
    for place in "abcd":
        memory.add(place, "alice", "hi")
    assert memory.turns("a") == [] and memory.turns("d") != []
