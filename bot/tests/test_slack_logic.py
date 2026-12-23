"""What the Slack front end does with an event, without Bolt, a workspace, the network or a model.

`Front` is driven with event dicts shaped like Slack's; the file download, the message post and
the file upload are callables that record what they were asked to do.
"""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import core  # noqa: E402
import replies  # noqa: E402
import slack_logic  # noqa: E402

BOT = "UBOT"
LINK = "https://github.com/alice/paper"


def pdf(name="p.pdf", size=1000, **more):
    return {"name": name, "size": size, "url_private_download": f"https://files.slack.com/dl/{name}", **more}


def dm(user="U1", text="", files=(), ts="100.1", **more):
    """A direct message to the bot, as Slack's `message` event."""
    event = {"type": "message", "channel_type": "im", "channel": "D1", "user": user, "text": text, "ts": ts, **more}
    if files:
        event.update(files=list(files), subtype="file_share")
    return event


def mention(user="U1", text=f"<@{BOT}>", files=(), ts="200.1", **more):
    """A message in a channel that mentions the bot, as Slack's `app_mention` event."""
    event = {"type": "app_mention", "channel": "C1", "user": user, "text": text, "ts": ts, **more}
    if files:
        event["files"] = list(files)
    return event


class GitHub:
    """Stands in for core.fetch_github: repositories are invisible until listed in `visible`."""

    def __init__(self):
        self.visible, self.calls = set(), []

    def __call__(self, link, dest, *, requester_is_owner=False):
        self.calls.append((link.label, requester_is_owner))
        if f"{link.owner}/{link.repo}" not in self.visible:
            raise core.AccessNeeded(link, "review-bot")
        path = Path(dest) / "repo.zip"
        path.write_bytes(b"PK")
        return path


class World:
    """A front wired to a fake GitHub, reviewer and Slack. `posts` are (channel, thread, text),
    `uploads` are (channel, thread, filename, content, comment), `downloads` the URLs fetched."""

    def __init__(self):
        self.github, self.reviews, self.posts, self.uploads, self.downloads = GitHub(), [], [], [], []
        self.content = b"%PDF-1.4 test"     # what a download returns; None = it fails
        self.fail_next = self.upload_fails = False
        self.handler = slack_logic.Handler(core.ReviewQueue(review_fn=self._review), fetch=self.github)
        self.front = slack_logic.Front(self.handler, download=self._download, post=self._post, upload=self._upload)

    async def _review(self, paper, *, note=None, previous_review=None):
        self.reviews.append({"paper": paper.name, "note": note, "previous": previous_review,
                             "bytes": paper.read_bytes()})
        if self.fail_next:
            self.fail_next = False
            return core.ReviewResult("Stopped at the usage cap.", 0.1, 3, True, "error_max_turns")
        return core.ReviewResult(f"# Review {len(self.reviews)}", 0.1, 3, False, "success")

    async def _download(self, url):
        self.downloads.append(url)
        return self.content

    async def _post(self, channel, thread, text):
        self.posts.append((channel, thread, text))

    async def _upload(self, channel, thread, filename, content, comment):
        if self.upload_fails:
            raise RuntimeError("missing_scope")
        self.uploads.append((channel, thread, filename, content, comment))

    async def get(self, event):
        """Deliver an event, let any review it started finish; return the texts posted meanwhile."""
        before = len(self.posts)
        await self.front.on_event(event, BOT)
        worker = asyncio.create_task(self.handler.queue.worker())
        await self.handler.queue._queue.join()
        worker.cancel()
        return [text for _, _, text in self.posts[before:]]


@pytest.fixture
def env(monkeypatch):
    """U1 and U2 are allowlisted, UOWN is the owner; first replies are fixed text."""
    monkeypatch.setenv("SLACK_ALLOWED_USER_IDS", "U1, U2, UOWN")
    monkeypatch.setenv("SLACK_OWNER_USER_IDS", "UOWN")
    monkeypatch.setenv("ACK_STYLE", "template")
    return monkeypatch


@pytest.fixture
def model(env):
    """Switch model-written replies on, with the model replaced; model.calls lists the prompts."""
    class Model:
        answer = ""

    m = Model()
    m.calls = []

    async def fake_ask(system, prompt):
        m.calls.append(prompt)
        return m.answer

    env.setattr(replies, "_ask", fake_ask)
    env.delenv("ACK_STYLE")
    return m


def play(scene):
    """Run scene(world) in a fresh event loop."""
    async def go():
        return await scene(World())
    return asyncio.run(go())


# ---------- a paper in, a review out ----------

def test_a_paper_sent_in_a_direct_message_is_reviewed_and_the_review_is_uploaded_in_a_thread(env):
    async def scene(world):
        said = await world.get(dm(text="focus on the method section", files=[pdf()]))
        assert world.downloads == ["https://files.slack.com/dl/p.pdf"]
        assert world.reviews == [{"paper": "p.pdf", "note": "focus on the method section", "previous": None,
                                  "bytes": b"%PDF-1.4 test"}]
        assert len(said) == 1 and "`p.pdf`" in said[0] and slack_logic.CONSENT_NOTE in said[0]
        assert world.posts[0][:2] == ("D1", "100.1")
        assert world.uploads == [("D1", "100.1", "review-p.md", "# Review 1", "<@U1> Review ready for `p.pdf`.")]
    play(scene)


def test_a_mention_in_a_channel_is_answered_in_a_thread_on_that_message(env):
    async def scene(world):
        await world.get(mention(text=f"<@{BOT}> please check the proofs", files=[pdf("draft v2.pdf")]))
        assert world.reviews[0]["note"] == "please check the proofs"
        assert world.posts[0][:2] == ("C1", "200.1")
        assert world.uploads[0][:3] == ("C1", "200.1", "review-draft_v2.md")
    play(scene)


def test_a_message_inside_a_thread_is_answered_in_that_thread(env):
    async def scene(world):
        await world.get(mention(files=[pdf()], ts="300.5", thread_ts="300.1"))
        assert world.posts[0][:2] == ("C1", "300.1") and world.uploads[0][:2] == ("C1", "300.1")
    play(scene)


def test_only_the_bot_mention_is_removed_from_the_note(env):
    async def scene(world):
        await world.get(mention(text=f"<@{BOT}> compare with what <@U2> said &amp; be strict", files=[pdf()]))
        assert world.reviews[0]["note"] == "compare with what <@U2> said & be strict"
    play(scene)


def test_a_message_that_is_only_a_mention_has_no_note(env):
    async def scene(world):
        await world.get(mention(text=f"<@{BOT}> ", files=[pdf()]))
        assert world.reviews[0]["note"] is None
    play(scene)


# ---------- links, as Slack wraps them ----------

@pytest.mark.parametrize("wrapped", [f"<{LINK}>", f"<{LINK}|github.com/alice/paper>", LINK])
def test_a_github_link_wrapped_by_slack_is_fetched_and_is_not_part_of_the_note(env, wrapped):
    async def scene(world):
        world.github.visible.add("alice/paper")
        await world.get(mention(text=f"<@{BOT}> {wrapped} check the proofs"))
        assert world.github.calls == [("alice/paper", False)]
        assert world.reviews[0]["note"] == "check the proofs"
        assert world.uploads[0][2] == "review-paper.md"
    play(scene)


def test_a_wrapped_link_to_a_folder_keeps_its_branch_and_folder():
    action = slack_logic.decide(f"<{LINK}/tree/main/paper|the draft>", [])
    assert action.kind == "fetch" and (action.link.ref, action.link.subdir) == ("main", "paper")
    assert action.note is None


def test_a_wrapped_overleaf_link_gets_the_overleaf_instructions_in_slack_formatting(env):
    async def scene(world):
        said = await world.get(dm(text="<https://www.overleaf.com/project/abc123|my paper>"))
        assert said == [slack_logic.to_mrkdwn(core.OVERLEAF_HELP)]
        assert "**" not in said[0] and "*Menu" in said[0]
    play(scene)


def test_plain_text_gets_the_slack_help(env):
    async def scene(world):
        assert await world.get(dm(text="hi, what can you do?")) == [slack_logic.HELP]
    play(scene)


# ---------- which events are for the bot ----------

def test_a_test_bot_is_answered_and_every_other_bot_is_ignored(env):
    env.setenv("SLACK_TEST_BOT_IDS", "UTEST")
    env.setenv("SLACK_ALLOWED_USER_IDS", "U1, UTEST")

    async def scene(world):
        assert await world.get(mention(user="UOTHER", bot_id="B9", text=f"<@{BOT}> hello", ts="300.1")) == []
        assert await world.get(mention(user="UTEST", bot_id="B1", text=f"<@{BOT}> hello", ts="300.2")) \
            == [slack_logic.HELP]
        assert await world.get(mention(user=BOT, bot_id="B0", text=f"<@{BOT}> hello", ts="300.3")) == []
    play(scene)


def test_a_test_bot_still_has_to_be_on_the_allowlist(env):
    env.setenv("SLACK_TEST_BOT_IDS", "UTEST")

    async def scene(world):
        replies_ = await world.get(mention(user="UTEST", bot_id="B1", text=f"<@{BOT}> hello", ts="300.4"))
        assert len(replies_) == 1 and "UTEST" in replies_[0] and replies_[0] != slack_logic.HELP
    play(scene)


def test_a_message_that_arrives_as_both_app_mention_and_message_is_handled_once(env):
    async def scene(world):
        text = f"<@{BOT}> hello"
        await world.get(mention(text=text, ts="400.1"))
        await world.get({"type": "message", "channel_type": "channel", "channel": "C1", "user": "U1",
                         "text": text, "ts": "400.1"})
        assert len(world.posts) == 1
        await world.get(mention(text=text, ts="400.2"))      # a later message is a new one
        assert len(world.posts) == 2
    play(scene)


def test_a_channel_message_event_that_mentions_the_bot_is_handled_without_an_app_mention(env):
    async def scene(world):
        await world.get({"type": "message", "subtype": "file_share", "channel_type": "channel", "channel": "C1",
                         "user": "U1", "text": f"<@{BOT}>", "ts": "500.1", "files": [pdf()]})
        assert len(world.reviews) == 1
    play(scene)


@pytest.mark.parametrize("event", [
    dm(user=BOT, text="Got `p.pdf`"),                                   # the bot's own message
    dm(text="beep", bot_id="B999"),                                     # another bot
    dm(text="", subtype="bot_message", user=None),
    dm(text="edited", subtype="message_changed"),
    dm(text="", subtype="message_deleted"),
    {"type": "message", "channel_type": "channel", "channel": "C1", "user": "U1", "text": "no mention",
     "ts": "1.1"},
    {"type": "message", "channel_type": "channel", "channel": "C1", "user": "U1", "text": "ask <@U2>", "ts": "1.2"},
])
def test_events_that_are_not_a_request_to_the_bot_are_ignored(env, event):
    async def scene(world):
        await world.get(event)
        assert world.posts == [] and world.downloads == [] and world.reviews == []
    play(scene)


# ---------- who may ask ----------

def test_an_empty_allowlist_means_nobody(env):
    env.setenv("SLACK_ALLOWED_USER_IDS", "")

    async def scene(world):
        await world.get(dm(user="U1", files=[pdf()]))
        assert world.reviews == [] and "allowlist" in world.posts[0][2]
    play(scene)


def test_allowlist_refusal_is_fixed_text_with_the_member_id_and_no_download_or_model_call(model):
    async def scene(world):
        said = await world.get(dm(user="U9", text=f"hi {LINK}", files=[pdf()]))
        assert said == ["Sorry, you're not on this bot's allowlist. To be added, send its owner your Slack "
                        "member ID: `U9`"]
        assert world.posts[0][:2] == ("D1", "100.1")
        assert model.calls == [] and world.downloads == [] and world.github.calls == [] and world.reviews == []
    play(scene)


def test_owner_flag_is_passed_only_for_the_owner(env):
    async def scene(world):
        world.github.visible.add("alice/paper")
        await world.get(dm(user="U1", text=LINK, ts="1.1"))
        await world.get(dm(user="UOWN", text=LINK, ts="1.2"))
        assert world.github.calls == [("alice/paper", False), ("alice/paper", True)]
    play(scene)


# ---------- files ----------

def test_a_file_that_is_too_big_is_refused_by_name_without_downloading_it(env):
    async def scene(world):
        said = await world.get(dm(files=[pdf("big.pdf", core.MAX_FILE_BYTES + 1)]))
        assert world.downloads == [] and world.reviews == []
        assert "`big.pdf`" in said[0] and "MB" in said[0]
    play(scene)


def test_a_file_that_turns_out_bigger_than_slack_said_is_refused(env):
    async def scene(world):
        world.content = b"x" * (core.MAX_FILE_BYTES + 1)
        said = await world.get(dm(files=[pdf("big.pdf", 0)]))
        assert world.reviews == [] and "`big.pdf`" in said[0] and "MB" in said[0]
    play(scene)


def test_an_unsupported_file_is_refused_by_name_without_downloading_it(env):
    async def scene(world):
        said = await world.get(dm(text="my slides", files=[pdf("talk.pptx")]))
        assert world.downloads == [] and "`talk.pptx`" in said[0]
    play(scene)


def test_more_than_one_paper_is_refused_without_downloading_any(env):
    async def scene(world):
        said = await world.get(dm(files=[pdf("a.pdf"), pdf("b.pdf")]))
        assert world.downloads == [] and world.reviews == [] and "one paper per message" in said[0]
    play(scene)


def test_the_one_paper_among_other_files_is_the_only_download(env):
    async def scene(world):
        await world.get(dm(files=[pdf("logo.png"), pdf("p.pdf")]))
        assert world.downloads == ["https://files.slack.com/dl/p.pdf"] and world.reviews[0]["paper"] == "p.pdf"
    play(scene)


@pytest.mark.parametrize("shared", [pdf(), {"name": "p.pdf", "size": 1000}])   # a failed download; no URL given
def test_a_paper_that_cannot_be_downloaded_is_reported_by_name(env, shared):
    async def scene(world):
        world.content = None
        said = await world.get(dm(files=[shared]))
        assert world.reviews == [] and said == [slack_logic.CANT_DOWNLOAD.format(name="p.pdf")]
    play(scene)


# ---------- the review ----------

def test_a_short_failed_review_is_posted_as_text_with_a_mention(env):
    async def scene(world):
        world.fail_next = True
        await world.get(dm(files=[pdf()]))
        assert world.uploads == []
        assert world.posts[-1] == ("D1", "100.1", "<@U1> Review incomplete for `p.pdf`.\nStopped at the usage cap.")
    play(scene)


def test_a_review_that_cannot_be_uploaded_is_posted_as_text(env):
    async def scene(world):
        world.upload_fails = True
        said = await world.get(dm(files=[pdf()]))
        assert said[-2].startswith("<@U1> Review ready for `p.pdf`.") and said[-1] == "# Review 1"
    play(scene)


# ---------- what is remembered (shared with Teams) ----------

def test_private_repository_gets_an_access_request_and_done_retries_it(env):
    async def scene(world):
        said = await world.get(dm(text=f"<{LINK}> focus on section 3", ts="1.1"))
        assert "review-bot" in said[0] and world.reviews == []
        world.github.visible.add("alice/paper")
        await world.get(dm(text="done", ts="1.2"))
        assert world.reviews == [{"paper": "repo.zip", "note": "focus on section 3", "previous": None, "bytes": b"PK"}]
        assert world.uploads[0][:2] == ("D1", "1.2")
    play(scene)


def test_re_review_passes_the_last_review_of_that_requester_only(env):
    async def scene(world):
        await world.get(dm(user="U1", files=[pdf()], ts="1.1"))
        await world.get(dm(user="U2", text="re-review", files=[pdf()], ts="1.2"))
        await world.get(dm(user="U1", text="re-review please", files=[pdf()], ts="1.3"))
        assert [r["previous"] for r in world.reviews] == [None, None, "# Review 1"]
    play(scene)


def test_re_review_with_no_paper_asks_for_the_new_version(env):
    async def scene(world):
        assert await world.get(dm(text="re-review")) == [slack_logic.REREVIEW_NEEDS_PAPER]
    play(scene)


def test_first_replies_are_reworded_as_an_answer_to_what_the_requester_wrote(model):
    async def scene(world):
        model.answer = "I review papers. Example: https://github.com/user/repo/tree/main/paper"
        said = await world.get(mention(text=f"<@{BOT}> what can you do?"))
        assert said == [model.answer]
        assert "what can you do?" in model.calls[0] and BOT not in model.calls[0]
    play(scene)


# ---------- starting ----------

def test_missing_settings_are_named():
    assert slack_logic.missing_settings({}) == ["SLACK_BOT_TOKEN", "SLACK_APP_TOKEN"]
    assert slack_logic.missing_settings({"SLACK_BOT_TOKEN": "x", "SLACK_APP_TOKEN": " "}) == ["SLACK_APP_TOKEN"]
    assert slack_logic.missing_settings({"SLACK_BOT_TOKEN": "x", "SLACK_APP_TOKEN": "y"}) == []


def test_placeholders_copied_from_the_example_file_count_as_missing():
    env = {"SLACK_BOT_TOKEN": "xoxb-...", "SLACK_APP_TOKEN": "xapp-real-token"}
    assert slack_logic.missing_settings(env) == ["SLACK_BOT_TOKEN"]


def test_the_adapter_imports_without_tokens_and_exits_with_2_naming_what_is_missing(monkeypatch, capsys):
    import slack_bot
    monkeypatch.setattr(slack_bot, "load_dotenv", lambda *a, **k: False)    # never read the real .env
    monkeypatch.delenv("SLACK_BOT_TOKEN", raising=False)
    monkeypatch.setenv("SLACK_APP_TOKEN", "")
    monkeypatch.setattr(slack_bot, "run", lambda *a: pytest.fail("must not connect"))
    assert slack_bot.main() == 2
    err = capsys.readouterr().err
    assert "SLACK_BOT_TOKEN" in err and "SLACK_APP_TOKEN" in err
    assert not any(name.startswith(("slack_bolt", "slack_sdk")) for name in sys.modules)


# ---------- nothing the bot posts can notify a whole channel ----------

def test_a_first_reply_cannot_notify_the_channel(model):
    async def scene(world):
        model.answer = "Sure <!channel> and <!subteam^S123|@team>: " + slack_logic.HELP
        said = await world.get(dm(text="tell &lt;!channel&gt; what you do"))
        assert "<!" not in said[0] and "@channel" in said[0]
    play(scene)


def test_a_file_name_cannot_notify_the_channel(env):
    async def scene(world):
        await world.get(dm(files=[pdf("<!channel>.pdf")]))
        assert all("<!" not in text for _, _, text in world.posts)
        assert all("<!" not in comment for *_, comment in world.uploads) and world.uploads
    play(scene)
