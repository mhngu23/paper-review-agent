---
name: paper-summary
description: Write a faithful, claim-first summary of a research paper for a reader who has not read it, such as a co-author joining late. Use when asked to summarize a paper, give a tl;dr, or brief someone on a draft. Covers the problem, the approach, the main results with their exact numbers and locations, what the evidence does and does not support, and what is left open. It reports; it does not evaluate or advise.
license: MIT
---

# Paper summary

A summary stands in for the paper for someone who will act on it without reading it. So it must be
faithful before it is short: a reader should be able to open the paper at any location you give and
find what you said, in the paper's own numbers.

## Rules

1. **Claim first.** Open with the paper's main claim in one sentence, as the paper states it. Then the
   problem it answers, then how.
2. **Every statement has a location.** Section, table or figure number, equation, or `file:line` for
   LaTeX source. A statement you cannot locate does not go in.
3. **Numbers are copied, never rounded or recomputed.** Give the value as printed, with its unit, the
   metric, the dataset or condition, the baseline it is compared with, and the table or figure it
   comes from. If the abstract and a table disagree, report both with their locations.
4. **Claims and evidence stay apart.** "The paper claims X (Sec. 1)" and "Table 2 shows Y" are
   different sentences. Where a claim has no result behind it, or a result covers less than the
   claim (one dataset, one seed, no baseline, no error bars), say exactly that, with the location.
5. **No evaluation, no advice.** Do not call anything strong, weak, novel, convincing or unclear, and
   do not suggest experiments or edits. "The claim in Sec. 1 covers all tasks; Table 2 reports three"
   is a summary. "The evaluation is too narrow" is a review.
6. **Only what is in the paper.** No background from memory, no related work the paper does not cite,
   no guess at what the authors meant. If a part is missing or unreadable (a placeholder, a figure
   that would not open), list it under "Left open".
7. **The paper's own terms.** Use its names for the method, datasets and metrics; define each on first
   use in the paper's words.

## How to work

1. Read the whole paper once, in order. Note the main claim, each result that supports it and where.
2. List the claims made in the abstract, introduction and conclusion. For each, find the result that
   backs it: a table, a figure, a proof. Record the location of both.
3. Write the summary in the structure below. Keep it to about one page (400-600 words).
4. Check each number against its source location once more before finishing. A wrong digit in a
   summary travels further than one in the paper.

## Structure

```markdown
# Summary: <paper title>

## Problem
What question the paper answers and why the paper says it matters (2-3 sentences, with locations).

## Approach
What was built or done, in the paper's terms (3-5 sentences): method, data, setup, what it is compared with.

## Main results
- <result as stated>: <number, unit, metric, condition> vs <baseline number> (Table N / Fig. N / Sec. N)
- ...

## What the evidence supports, and what it does not
- Claim (location) -> the result behind it (location), and what that result covers.
- Claims with no result behind them, or results narrower than the claim, stated without judgement.

## Left open
What the paper itself lists as limitations or future work (location), and anything you could not read.
```

## Common failures

- Paraphrasing the abstract. The abstract is the authors' pitch; the summary is built from the body.
- "Significantly better" without the number, or a number without what it is measured on.
- Merging a claim and its evidence into one sentence, which hides the gap between them.
- A closing sentence that assesses the paper ("overall a solid contribution"). Delete it.
