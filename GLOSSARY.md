# Paper review agent

A bot that reviews research paper drafts for their authors, reached through a chat platform or the command line.

## Language

**Requester**:
An allowlisted person who asks the bot for a review.
_Avoid_: User, sender, author (the author may be someone else)

**Paper**:
The draft a requester submits: a PDF, a Word document, LaTeX source, or a repository holding the source.
_Avoid_: Document, submission, manuscript

**Review**:
The written assessment of one paper that the bot posts when it has finished reading it.
_Avoid_: Report, feedback

**Re-review**:
A review of a paper the bot has reviewed before, which states what changed since the earlier review.
_Avoid_: Follow-up, second pass

**First reply**:
The bot's single immediate answer to a requester's message, written to read like a person wrote it. After it, the bot says nothing more until the review.
_Avoid_: Ack, first responder, greeting

**Note**:
What a requester writes alongside a paper to set the review's focus or scope.
_Avoid_: Instruction, prompt, comment

**Bot account**:
The code-host account the bot acts as, which requesters invite to a private repository. It may be the owner's own account or a dedicated one.
_Avoid_: Service account, machine user

**Owner**:
The person who runs a copy of the bot and whose login and usage limits it relies on.
_Avoid_: Admin, deployer, host

**Access request**:
A first reply that asks the requester to invite the bot account to a private repository.
_Avoid_: Permission prompt
