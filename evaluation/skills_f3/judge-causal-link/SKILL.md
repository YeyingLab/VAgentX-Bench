---
name: judge-causal-link
description: F3.2 card - for one causal link of the brief ("after <premise>, <result> follows") record where the premise and the result are readable, in shot order; the harness derives premise_shown, result_shown and premise_before_result. DRAFT 0.1 (same table idea as the state cards).
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F3.2 causal link (DRAFT 0.1)

Unit text: `[stages=0:<premise> | 1:<result>]`, e.g. "0: a sandstorm rises on the horizon | 1: the camels kneel and the group wraps their faces".

## Procedure
1. Write the two stage descriptions in `note`.
2. Go through the shots in time order. For every shot in which the premise (stage 0) or the result (stage 1) is clearly readable write a part: `shots`, `state_label` (0 or 1, as an INTEGER), `verdict: "holds"`, `evidence`, `observed`. If the shot shows both (one after the other), write two parts, earlier frames first. A shot in which neither is visible gets no part. A shot that shows something that may be the premise or result but is vague gets a part with `state_label: null`, `verdict: "unclear"` and the reason `story_event_not_visible`.
3. Strictness: a vague hint is not the premise or the result.
4. A result that is the OPPOSITE of the briefed result (the camels stand up while the storm hits) is a part with `state_label: null` and `verdict: "not_holds"`.

## What the harness derives
`premise_shown` (some part has stage 0), `result_shown` (some part has stage 1), `premise_before_result` (the first stage-0 part comes before the first stage-1 part; `not_holds` if a readable result precedes every readable premise, `unclear` if either end is never readable). Absence of the premise counts as `not_holds` only if all shots are readable (certified), otherwise `unclear`.

## Failure modes
result without a premise, result before its premise, premise shown but the briefed result contradicted, link skipped.

## v0.1.1 note
Every part needs `state_label` as an INTEGER (0 or 1, or null), a `verdict` (`holds` for a readable observation, `not_holds` for the opposite of the briefed result, `unclear` otherwise) and frame ids. Do not write `checks` for this unit.
