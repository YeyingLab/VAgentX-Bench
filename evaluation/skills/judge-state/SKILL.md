---
name: judge-state
description: Metric card M7.state_prop v0.2. Judge state propositions (an object or scene attribute that holds, changes, or changes irreversibly) by recording the observed state shot by shot; the harness checks the order. Three-valued, evidence frame ids required.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# M7.state_prop v0.2 - State proposition judge (shot-by-shot observation table)

Applies to propositions with `type = "state"` and modes `hold`, `change` (the state changes, no claim about returning), `irreversible` (never returns to an earlier state) and `roundtrip` (changes, then returns to where it started).
Version 0.1 matched evidence to stages; it could not see a state that goes backwards or a wrong order, so it did not separate films
with injected state errors from clean films. Version 0.2 records what is visible in every shot and lets the harness check the sequence.

## What you may use
Only the proposition text, the frames and strips in `frames/manifest.json`, and `context.json`.
No script, plan, prompt or log. If the relevant object is not visible, record nothing for that shot.

## Step 1 - stages (before looking at any frame)
Split the proposition text into ordered **stages** numbered 0, 1, 2, ... (the states it names, in story order).
Example shape: "intact -> broken" has stages 0 = intact, 1 = broken. Write the stage list in the finding's `note`.
For mode `roundtrip` the return is its own stage (for example on the shelf = 0, at home = 1, back on the shelf = 2): label an observation by its place in the story sequence, never by its look alone.
Set `n_stages` to the number of stages (modes `change` and `irreversible`; use 1 for mode `hold`).

## Step 2 - observation table (look at EVERY shot, not only the hinted ones)
For each shot in which the object or attribute is visible in at least one frame, write ONE part:
- `label`: "shot k"; `shots`: [k]; `evidence`: the frame id(s) that show the object; `observed`: what the object literally looks like.
- If the state is clearly readable and matches stage s: `verdict: "holds"` and `state_label: s`.
- If the object is clearly visible but its state fits NONE of the stages: `verdict: "not_holds"` (no `state_label`).
- If the object is visible but too small, blurred, cropped, or ambiguous to read the state: `verdict: "unclear"` with `unclear_reason`.
- If the state changes inside a shot, write two parts for that shot (earlier frames first), each with its own `state_label`.
- A shot in which the object is not visible gets NO part. Do not write a part from what the story implies.
Be strict about "readable": if you would need to write "probably", "seems", "may be" or "not clearly" in `observed`, the verdict is `unclear`.
A state label needs frames that show the object itself, not people reacting to it.

## Step 3 - mode `hold`
Parts are the same observations; every readable observation must be stage 0 (`holds`). The proposition verdict is derived by the harness.

## Proposition verdict (computed by the harness from the table; do not decide it yourself, but write your own value for consistency)
Modes `change`, `irreversible`, `roundtrip` (parts carry `state_label`):
- `not_holds` if the readable observations, in shot order, ever go backwards (a lower stage after a higher stage; for example "after" seen, then "before" seen),
  or if any part is `not_holds` (visible object in a state that fits no stage);
- else `holds` if every stage 0..n_stages-1 was observed at least once (non-decreasing order);
- else `unclear` (some stage never observed readably).
Mode `hold`: `not_holds` if any part is `not_holds`; `holds` if readable `holds` parts >= `max(2, ceil(0.5 * n_parts))` (all parts when fewer than 2); else `unclear`.
Unclear parts never count as observations. A film in which the object is never readable is `unclear`, never `holds`.

## Completion
`completion` = (number of distinct stages observed readably) / `n_stages`; `completion_valid` is the same over propositions with at least one readable observation.

## Output
One finding per proposition, `"card": "M7.state_prop"`, `n_stages` set, `parts` = the observation table in shot order. `evidence` of the finding = union of part evidence.
For `not_holds` by reversion, list both frames in the finding `evidence` and say in `note` which two shots disagree.

## Prompt text (verbatim, used as the judging instruction)
> You are a strict state reviewer. You see frames from one short film and one statement about how an object or a scene attribute changes or stays the same.
> First list the stages of the statement in order. Then go through the shots in time order and, for every shot where the object is visible, record which stage it is in.
> Record a stage only when the object is clearly visible and its state is clearly readable. If the object is not visible, record nothing. If it is visible but unreadable, record `unclear`.
> Do not decide whether the statement is satisfied; a program checks the order of your observations. Name the frame ids you relied on.
