"""Send the Slack review bot one message as the test bot and print what it answers.

The test bot is a second Slack app that plays a requester. Its token is SLACK_TEST_BOT_TOKEN
in .env (scopes: chat:write, files:write, channels:history, channels:read). The review bot must
list the test bot's member ID in SLACK_TEST_BOT_IDS and in SLACK_ALLOWED_USER_IDS. Bots can't
DM each other, so this posts in a public channel both apps were invited to.

  python scripts/slack_smoke.py --list
  python scripts/slack_smoke.py --whoami
  python scripts/slack_smoke.py --channel C0123 --text "focus on the method" --file paper.zip
  python scripts/slack_smoke.py --channel C0123 --thread 1700000000.000100 --text "re-review" --file paper.zip

One message per run. It waits for the review bot's replies in the thread, prints them, and
exits. It never prints a token.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

REPO = Path(__file__).resolve().parent.parent


def _sent_ts(client: WebClient, channel: str, me: str, since: float, wait: int = 30,
             thread: str | None = None) -> str | None:
    """The ts of the message this bot just posted with a file (an upload doesn't return it)."""
    deadline = time.time() + wait
    while time.time() < deadline:
        if thread:
            found = client.conversations_replies(channel=channel, ts=thread, oldest=f"{since:.6f}", limit=50)
        else:
            found = client.conversations_history(channel=channel, oldest=f"{since:.6f}", limit=20)
        for m in reversed(found["messages"]):
            if m.get("user") == me and m.get("files") and float(m["ts"]) >= since:
                return m["ts"]
        time.sleep(2)
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true", help="list public channels the test bot is in, then exit")
    parser.add_argument("--whoami", action="store_true", help="print the member IDs of both bots, then exit")
    parser.add_argument("--channel", help="channel ID to post in")
    parser.add_argument("--text", default="", help="message text (the review bot's mention is added for you)")
    parser.add_argument("--file", type=Path, help="file to attach")
    parser.add_argument("--thread", help="post inside this thread (the ts of its first message)")
    parser.add_argument("--replies", type=int, default=2,
                        help="stop after this many replies (default 2: first reply, then the review)")
    parser.add_argument("--wait", type=int, default=900, help="seconds to wait for the replies (default 900)")
    args = parser.parse_args()
    if not (args.list or args.whoami or args.channel):
        parser.error("give --channel ID, or --list / --whoami")
    if args.file and not args.file.is_file():
        parser.error(f"no such file: {args.file}")

    load_dotenv(REPO / ".env")
    test_token, review_token = os.environ.get("SLACK_TEST_BOT_TOKEN"), os.environ.get("SLACK_BOT_TOKEN")
    if not test_token or not review_token:
        print("Set SLACK_TEST_BOT_TOKEN (test bot) and SLACK_BOT_TOKEN (review bot) in .env.", file=sys.stderr)
        return 2
    sys.stdout.reconfigure(encoding="utf-8")
    client = WebClient(token=test_token)
    try:
        me = client.auth_test()["user_id"]
        reviewer = WebClient(token=review_token).auth_test()["user_id"]   # only to learn its member ID
        if args.whoami:
            print(f"test bot: {me}\nreview bot: {reviewer}")
            return 0
        if args.list:
            for ch in client.conversations_list(types="public_channel", limit=200)["channels"]:
                if ch.get("is_member"):
                    print(f"{ch['id']}  #{ch['name']}")
            return 0

        text = f"<@{reviewer}> {args.text}".strip()
        since = time.time() - 2
        if args.file:
            client.files_upload_v2(channel=args.channel, file=str(args.file), filename=args.file.name,
                                   initial_comment=text, thread_ts=args.thread)
            ts = _sent_ts(client, args.channel, me, since, thread=args.thread)
            if ts is None:
                print("uploaded, but the message did not show up in the channel", file=sys.stderr)
                return 1
        else:
            ts = client.chat_postMessage(channel=args.channel, text=text, thread_ts=args.thread)["ts"]
        print(f"sent message {ts}")
        root = args.thread or ts      # replies to a message in a thread land in that thread

        seen: set[str] = set()
        deadline = time.time() + args.wait
        while time.time() < deadline:
            time.sleep(4)
            for m in client.conversations_replies(channel=args.channel, ts=root, limit=200)["messages"]:
                if float(m["ts"]) <= float(ts) or m["ts"] in seen or m.get("user") != reviewer:
                    continue
                seen.add(m["ts"])
                print(f"--- reply {len(seen)} (message {m['ts']}) ---")
                print(m.get("text", ""))
                names = [f.get("name") or f.get("title") or f.get("id", "?") for f in m.get("files") or []]
                for name in names:
                    print(f"[attachment] {name}")
                done = bool(names) or "Review ready" in m.get("text", "") or "Review incomplete" in m.get("text", "")
                if done or len(seen) >= args.replies:
                    return 0
        print(f"timed out after {args.wait}s with {len(seen)} repl{'y' if len(seen) == 1 else 'ies'}")
        return 1
    except SlackApiError as e:
        print(f"Slack refused: {e.response.get('error', 'unknown error')}"
              f"{' (needed: ' + e.response['needed'] + ')' if e.response.get('needed') else ''}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
