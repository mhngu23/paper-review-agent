# Contributing

Thanks for looking at this. Small, focused pull requests are the easiest to review.

## Set up

```powershell
python -m venv .venv; .venv\Scripts\Activate.ps1
pip install -r bot/requirements.txt pytest pyflakes
python scripts/sync_skills.py
```

Python 3.12 or newer is required.

## Before you open a pull request

```powershell
python -m pytest -q backend/tests bot/tests
python -m pyflakes backend bot scripts
python scripts/check_docs.py
```

All three must pass. CI runs them on every push and pull request: the tests on Linux and
Windows with Python 3.12 and 3.13, so avoid assumptions that hold on one system only. A pull
request can't be merged until the "all checks passed" check is green and a code owner has
approved it.

## How the code is organized

- Discord, Slack, Teams and Zalo share one shape. The shared rules (`decide` in `bot/chat_logic.py`)
  decide what a message asks for, from plain values. The shared handler (`Handler`, same file)
  carries that out: it fetches the repository, queues the task and writes the first reply. An
  adapter supplies what its platform lets it see of a message and how to post there. Discord can
  read earlier messages, and does so only when the rules ask for it.
- A new rule about what a message means goes in `decide`, not in an adapter. The rules and the
  handler import no chat SDK, so they can be tested without a workspace or a tenant.
  [bot/README.md](bot/README.md) says which file holds what.
- Tests drive a module through the interface its callers use and check what a requester would
  see. They never touch the network, a chat platform or a model: replace `sources._api`,
  `sources._download` and `replies._ask` with fakes, as the existing tests do.
- Use the words in [GLOSSARY.md](GLOSSARY.md) (requester, owner, bot account, first reply, note,
  access request, re-review) in code, tests and docs.

## Rules that are not negotiable

- **Papers are other people's unpublished work.** Never commit one, never log its contents, and
  make sure every code path deletes the bot's copy, including error paths.
- **Secrets stay in `.env`.** Never print or commit a token.
- **The paper is untrusted input.** Anything that widens what the reviewer may do goes through
  `backend/policy.py`, with a test.
- **The default skill set is locked.** `skills/defaults.txt`, `skills/defaults.lock.json` and `skills/own/` change
  only with a code owner's approval ([skills/README.md](skills/README.md)).

## Docs

If you change behaviour, update the guide for each connector it affects in
[docs/guides/](docs/guides/). State what was verified live and what has unit tests only.
