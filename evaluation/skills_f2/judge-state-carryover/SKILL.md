---
name: judge-state-carryover
description: F2.4 card - at each cut inside one scene the state of objects and attributes carries over (nothing resets, nothing is undone or already done). DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F2.4 state carry-over across cuts (DRAFT 0.1)

Unit: `state_carryover` ("At each cut within <scene> the state of <object / attribute list> continues from the shot before"); parts = cuts at which the objects are visible on both sides (basis `cuts`); checks = one per named object / attribute, plus `no_reset` (a state the story has already changed is not back at its earlier value).

## Procedure
1. Take the last clearly readable frame before the cut and the first clearly readable frame after it (open at least two frames on each side when the first is a transition frame).
2. For each named object / attribute compare the two states. `holds`: same state, or the next stage of a briefed transition (a mug is a bit emptier). `not_holds`: a briefed change is undone (mug full again, door faded again) or skipped without story support, or an unbriefed change occurs (lamp now off, door now open) in a continuous scene. `unclear`: the object is not readable on one side.
3. A cut to another place or another time is not a continuation cut; skip it (do not write a part).
4. Report in `note` which cuts were treated as continuation and which as scene changes.

## Failure modes
state reset at a cut, unbriefed state jump, object duplicated or removed at a cut, lighting state of fixtures flipping.
