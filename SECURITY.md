# Security

## Reporting a problem

Please report security problems privately, not in a public issue: use
**Security → Report a vulnerability** on this repository's GitHub page.

Include what you did, what happened, and what you expected. A minimal paper or message that
triggers the problem helps, as long as it is not someone's unpublished work.

## What counts

This bot handles unpublished papers and runs a model with tools on the owner's PC, so these are
in scope:

- a paper, file name or message that makes the reviewer read or write outside its temporary
  workspace, run a command other than a bundled skill script, or send the paper anywhere;
- any way for a requester to read a private repository the bot account's owner did not mean to
  expose, beyond the limit documented in the README;
- any way to get a review, or spend the owner's usage, without being on the allowlist;
- a copy of a paper, or a token, left on disk or written to a log;
- one requester receiving another requester's paper, review or pending link.

## Known limits

These are documented, not bugs:

- Any allowlisted requester can get a review of any private repository the bot account can
  read. Use a dedicated bot account for shared deployments ([README](docs/github-links.md)).
- The Teams and Zalo front ends have unit tests only and have not been run against a real
  tenant or a real Zalo bot. On
  Slack, direct messages and private channels have not been run live
  ([Slack guide](docs/guides/slack.md#6-limits-and-what-has-been-tested)).
