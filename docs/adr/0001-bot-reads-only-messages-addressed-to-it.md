# The bot reads only messages addressed to it

Requesters discuss unpublished papers in the channels the bot sits in, so the bot receives only messages that mention it or are sent to it directly: no Message Content intent on Discord, no `message.channels` event on Slack. We chose this over reading every message in an opted-in channel, decided on 2026-12-24 while designing discussion and the proactive features.

## Consequences

- Each turn of a discussion has to mention the bot (on Discord, a reply to one of its messages counts).
- The bot cannot offer a review of a paper that was posted without a mention. Offers, reminders and digests concern only watched papers, which it was asked about first.
- On Discord, earlier messages that did not mention the bot arrive without their text, so a discussion sees the bot's own messages and those addressed to it.
- Reversing this means a portal toggle and a guide change on Discord, a new event subscription and reinstall on Slack, and a per-channel opt-in that tells members the bot now reads everything there.
