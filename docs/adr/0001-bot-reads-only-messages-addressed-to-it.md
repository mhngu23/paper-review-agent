# The bot reads only messages addressed to it

Requesters discuss unpublished papers in the channels the bot sits in, so the bot receives only messages that mention it or are sent to it directly: no Message Content intent on Discord, no `message.channels` event on Slack. We chose this over reading every message in an opted-in channel, decided on 2026-12-24 while designing discussion and the proactive features.

## Consequences

- Each turn of a discussion has to mention the bot (on Discord, a reply to one of its messages counts).
- The bot cannot offer a review of a paper that was posted without a mention. Offers, reminders and digests concern only watched papers, which it was asked about first.
- On Discord, earlier messages that did not mention the bot arrive without their text, so a discussion sees the bot's own messages and those addressed to it.
- Reversing this means a portal toggle and a guide change on Discord, a new event subscription and reinstall on Slack, and a per-channel opt-in that tells members the bot now reads everything there.

## Opt-in

Added on 2026-12-25 with the conversation given to a reply. The decision stands as the default. An owner who wants the bot to follow more of a conversation can switch on `DISCORD_READ_UNADDRESSED` or `SLACK_READ_UNADDRESSED`: when the bot writes a reply, what allowlisted members wrote in the place without addressing it then counts as conversation too. Messages of anyone else never count, the bot still answers only messages addressed to it, and nothing is stored. On Discord a reply that mentions the bot can then also point at a paper posted without a mention, whoever posted it. On Discord this needs the Message Content intent switched on in the Developer Portal, and the bot asks for it only when the setting is on, because Discord refuses the connection otherwise. On Slack it uses the history scopes the app already has, with no new event. An owner who switches it on should tell the members of those channels that the bot now reads along.
