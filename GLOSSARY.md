# Research partner agent

A bot that helps authors with their own research paper drafts, starting with reviews, reached through a chat platform or the command line.

## Language

**Requester**:
An allowlisted person who asks the bot for a task on a paper.
_Avoid_: User, sender, author (the author may be someone else)

**Paper**:
The draft a requester submits: a PDF, a Word document, LaTeX source, or a repository holding the source.
_Avoid_: Document, submission, manuscript

**Task**:
One kind of help the agent gives with one paper, such as a review or a summary. A requester picks the task in their message; with none named, the task is a review.
_Avoid_: Mode, command, feature, skill (a skill is a tool a task uses)

**Summary**:
The result of the summarize task: about one page that tells a co-author who has not read the paper what it claims and shows, with no evaluation.
_Avoid_: Abstract, digest, overview

**Writing check**:
The result of the writing task: quoted passages with a location and a rewrite, with no judgement of the science.
_Avoid_: Proofread, edit, polish

**Reference check**:
The result of the references task: for each cited work, whether it exists and matches, and how that was checked.
_Avoid_: Citation audit, bibliography review

**Own skill**:
A skill written for this repo and committed under `skills/own/`, as opposed to a default skill, which is someone else's work and only pinned here.
_Avoid_: Custom skill, built-in skill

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
What a requester writes alongside a paper. It selects the task and sets its focus or scope.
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
