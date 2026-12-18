---
name: judge-id-intended-change
description: F1.5 card for identity when the brief asks for a change (child to adult, a costume that changes, a helmet and vest added) - the change must happen as briefed while the person stays the same person. DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F1.5 intended change with preserved identity (DRAFT 0.1)

Applies to `kind = intended_change`: "<Name> is <state A> in <time window A> and <state B> in <window B>, and is recognisably the same person" (e.g. a granddaughter as a child and later as an adult; an engineer with rolled-up plans and later a white helmet and high-visibility vest). The ordinary cards would call the briefed change `not_holds`; this card separates the two questions.

## Two parts per proposition (both required)
1. `change_realised`: in the window named for state B, the entity shows the briefed state B (and in window A, state A). Judge only the briefed dimensions. `holds | not_holds | unclear`.
2. `identity_kept`: dimensions that the brief does NOT change (facial structure, hair colour unless briefed, build proportions unless briefed, distinguishing marks) agree between A and B. Use judge-id-human-face rules for views and evidence; the compared dimensions are the unchanged ones only.

## Verdict
`holds` only when both parts hold. `not_holds` if either part is `not_holds`. `unclear` otherwise. Report the two parts' verdicts separately in `note` (a film can realise the change and lose the person, or keep the person and miss the change).

## Windows
Time windows come from the proposition (beginning / middle / end thirds or named events). If a window has no usable view, the part is `unclear` (reason `absent` or `too_small`).

## Failure modes
change not shown, change shown but the character became a different person, change applied to the wrong character, change applied too early / too late (reported through `change_realised`).
