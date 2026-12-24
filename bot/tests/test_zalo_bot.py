"""The Zalo adapter: how a call is made and what Zalo's answers become. The HTTP session is a
fake; nothing connects anywhere."""

import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import core  # noqa: E402
import zalo_bot  # noqa: E402
from zalo_logic import ZaloError  # noqa: E402

TOKEN = "123:very-secret"


class Response:
    def __init__(self, body=b"", status=200, kind="application/json"):
        self.body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.status, self.headers, self.content = status, {"Content-Type": kind}, self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def read(self):
        return self.body

    async def iter_chunked(self, size):
        for start in range(0, len(self.body), size):
            yield self.body[start:start + size]


class Session:
    """Answers every request with `answer`, or raises it; `calls` lists (address, arguments)."""

    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def _do(self, url, **given):
        self.calls.append((url, given))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    post = get = _do


def zalo(answer):
    session = Session(answer)
    return zalo_bot.Zalo(session, TOKEN), session


def failure(answer, call):
    with pytest.raises(ZaloError) as caught:
        asyncio.run(call(zalo(answer)[0]))
    return caught.value


def test_a_message_is_sent_as_markdown_to_its_chat():
    api, session = zalo(Response({"ok": True, "result": {"message_id": "1"}}))
    asyncio.run(api.send_message("chat1", "**hi**"))
    (url, given), = session.calls
    assert url == f"https://bot-api.zaloplatforms.com/bot{TOKEN}/sendMessage"
    assert given["json"] == {"chat_id": "chat1", "text": "**hi**", "parse_mode": "markdown"}


def test_an_update_is_what_the_answer_holds():
    api, session = zalo(Response({"ok": True, "result": {"event_name": "x"}}))
    assert asyncio.run(api.get_updates()) == {"event_name": "x"}
    assert session.calls[0][1]["json"] == {"timeout": str(zalo_bot.POLL_SECONDS)}      # Zalo wants a string


@pytest.mark.parametrize("answer", [Response(b""), Response(b"<html>504</html>", 504), TimeoutError(),
                                    Response({"ok": False, "error_code": 408, "description": "Request timeout"})])
def test_a_poll_without_news_is_a_quiet_poll(answer):
    assert failure(answer, lambda api: api.get_updates()).code == 408


def test_a_refusal_carries_zalos_code():
    error = failure(Response({"ok": False, "error_code": 429, "description": "Quota exceeded"}),
                    lambda api: api.send_message("c", "t"))
    assert error.code == 429 and "Quota exceeded" in str(error)


def test_a_connection_error_never_shows_the_token():
    import aiohttp
    error = failure(aiohttp.InvalidURL(f"https://x/bot{TOKEN}/sendMessage"), lambda api: api.send_message("c", "t"))
    assert TOKEN not in str(error) and TOKEN not in repr(error) and error.__cause__ is None


def test_a_file_is_uploaded_with_its_name_and_caption():
    api, session = zalo(Response({"ok": True, "result": {}}))
    asyncio.run(api.send_file("c", "review-p.txt", b"text", "Review ready"))
    form = session.calls[0][1]["data"]
    fields = {options["name"]: (options.get("filename"), value) for options, _, value in form._fields}
    assert fields["file"] == ("review-p.txt", b"text")
    assert (fields["chat_id"][1], fields["caption"][1]) == ("c", "Review ready")


def test_a_download_carries_no_token_and_stops_when_the_file_is_too_big(monkeypatch):
    monkeypatch.setattr(core, "MAX_FILE_BYTES", 100_000)
    api, session = zalo(Response(b"x" * 500_000, kind="application/pdf"))
    assert len(asyncio.run(api.download("https://files.example/p.pdf"))) == 100_001
    assert TOKEN not in repr(session.calls)


@pytest.mark.parametrize("url, answer", [
    ("https://files.example/p.pdf", Response(b"gone", 404)),
    ("https://files.example/p.pdf", Response(b"<html>", kind="text/html; charset=utf-8")),
    ("https://files.example/p.pdf", TimeoutError()),
    ("http://files.example/p.pdf", Response(b"%PDF")),
    ("file:///c:/secret.pdf", Response(b"%PDF"))])
def test_a_file_that_cannot_be_had_is_none(url, answer):
    assert asyncio.run(zalo(answer)[0].download(url)) is None


def test_without_a_token_it_says_what_to_set_and_connects_nowhere(monkeypatch, capsys):
    monkeypatch.setattr(zalo_bot, "load_dotenv", lambda *_: None)
    monkeypatch.setenv("ZALO_BOT_TOKEN", "...")
    assert zalo_bot.main([]) == 2
    assert "ZALO_BOT_TOKEN" in capsys.readouterr().err


def test_the_smoke_script_shows_the_shape_of_an_update_and_nothing_of_its_content():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    import zalo_smoke
    update = {"event_name": "message.file.received", "message": {
        "message_id": "m1", "from": {"id": "u1", "display_name": "Lan", "is_bot": False},
        "chat": {"id": "u1", "chat_type": "PRIVATE"}, "file_size": 7,
        "file_url": "https://files.example/secret-address", "file_name": "unpublished-idea.pdf"}}
    shown = str(zalo_smoke.shape(update)) + "\n".join(zalo_smoke.notes(update, None))
    assert "message.file.received" in shown and "u1" in shown and ".pdf" in shown and "files.example" in shown
    assert not any(private in shown for private in ("Lan", "unpublished", "secret-address"))
