---
name: judge-state-transition
description: F2.4 card - a briefed state sequence (A -> B -> C, or irreversible) is shown, with the endpoints observed and the order never running backwards. Observation table by shot; the harness checks order. DRAFT 0.1 (builds on the v1.3 judge-state observation-table idea).
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F2.4 state transition (DRAFT 0.1)

Units (one per briefed transition): `state_stages`, with parts = every shot in which the object / attribute is readable (basis `stages`) and checks = `start_state_shown`, `end_state_shown`, `order_forward`. Modes in the unit text: `change` (A -> B), `irreversible` (never returns), `roundtrip` (A -> B -> A).

## Step 1 - stages (before looking)
Split the unit text into ordered stages 0, 1, 2 (e.g. mug full = 0, mug empty = 1; rain falling = 0, rain stopped = 1; door faded = 0, freshly painted = 1). Write them in `note`.

## Step 2 - observation table, every shot
For each shot in which the object / attribute is visible write one part: `state_label` = the stage it is in (only when the state is clearly readable), `evidence`, `observed` (what it literally looks like). Not readable -> part with `unclear` and reason `state_unreadable`; not visible -> no part. If the state changes inside a shot, write two parts (earlier frames first). A state needs frames that show the object itself, not people reacting.

## Step 3 - the three checks (give a verdict on each; the harness recomputes them from the table)
- `start_state_shown`: the earliest readable observation is stage 0 -> `holds`; it is a later stage -> `not_holds`; no readable observation -> `unclear`.
- `end_state_shown`: the latest readable observation is the last stage -> `holds`; an earlier stage -> `not_holds`; none -> `unclear`.
- `order_forward`: parts are consecutive pairs of readable observations in shot order; `holds` when the later one is the same or a later stage, `not_holds` when it goes back (full mug after the empty mug), `unclear` when either is unreadable. For `irreversible`, any return to an earlier stage is `not_holds`; for `roundtrip` the return is its own stage.
A visible object whose state fits none of the stages is a `not_holds` part for the check it falls under.

## Failure modes
transition never shown (object not readable), wrong end state, state running backwards, missing intermediate stage (jumps), object changed into another object.
