---
name: claim-audit
description: Audit a research paper's claims against its own evidence. Use during a review to list each claim the paper makes, find the evidence it rests on, and decide whether the claim is supported, overstated, unsupported or contradicted, with a location for each and a concrete way to fix it.
license: MIT
---

# Claim audit

A paper is a list of claims. A review earns its keep by saying, for each one that matters,
whether the paper's own evidence carries it. This skill is the procedure for that. It is
written for the Research Partner Agent and belongs to this repository.

## When to use it

In a review, after reading the whole paper and before writing the "Major issues" section.
Do not use it for a summary: a summary reports claims without judging them.

## Procedure

1. **Collect the claims.** Read the title, abstract, the end of the introduction (the
   contribution list), every section's opening and closing sentences, the captions, and the
   conclusion. Write down each statement that asserts something a reader could check:
   a result, a comparison, a property, a scope ("always", "across all settings"), a novelty
   statement, a causal explanation. Copy the wording exactly and record where it is.
2. **Merge repeats.** The same claim usually appears in the abstract, the introduction and the
   conclusion. Keep one entry and list every location. Note when the wording grows stronger
   from one place to the next: that drift is itself a finding.
3. **Find the evidence.** For each claim, find what in the paper is offered for it: a table
   cell, a figure, a proof, an ablation, a citation. Record the location. If you cannot find
   any, search the source once more for the key terms before concluding there is none.
4. **Compare, with the numbers.** Recompute what the claim depends on from the evidence
   itself: differences, ratios, percentages, counts. Check the units, the baseline, the split
   (training, validation, test), the number of runs, and whether a spread or a test is given
   when the claim uses words such as "significant" or "consistent".
5. **Give each claim one verdict.**

   | Verdict | Meaning |
   |---|---|
   | Supported | The evidence shows what the claim says, at the scope the claim states |
   | Overstated | The evidence shows something narrower or weaker than the wording |
   | Unsupported | No evidence for it is in the paper |
   | Contradicted | The paper's own evidence says otherwise |
   | Cannot tell | The evidence exists but is not described well enough to judge; say what is missing |

6. **Say how to fix it.** For anything other than "Supported", give the smallest change that
   would make the paper true: reword the claim to match the evidence (offer the wording), or
   name the experiment, analysis or citation that would support the claim as written.

## Things that most often go wrong

- A scope word with one setting behind it: "always", "in general", "state of the art" from a
  single dataset, model or seed.
- A number in the text that does not match the table it points to.
- "Significant" with one run, or with no test and no spread.
- A choice made on the test set (a hyperparameter, a stopping point, a model selection) and
  then reported on that same set.
- A comparison against a weaker baseline than the obvious one, or with a different budget.
- A causal explanation offered for a result with no experiment that isolates the cause.
- A novelty claim next to an uncited prior method that does the same thing.
- A figure or table referenced in the text that is not in the paper.

## Output

A table, placed where the review's format asks for the main findings, then referred to from
the major issues:

| Claim (quoted) | Where | Evidence in the paper | Verdict | Fix |
|---|---|---|---|---|

## Rules

- Judge the claim against the paper's own evidence. Do not bring in results from elsewhere to
  support or refute it unless the review separately checked them and says how.
- Quote, do not paraphrase, the claim and the numbers. A reader must be able to find both.
- Never invent a location. If a claim has no evidence you can point to, the verdict is
  "Unsupported" and the evidence column says "none found".
- One verdict per claim. If part of a claim holds and part does not, split it into two rows.
- Leave out claims that are background or definitions. Audit what the paper says it shows.
