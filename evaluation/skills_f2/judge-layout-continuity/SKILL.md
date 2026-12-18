---
name: judge-layout-continuity
description: F2.5 (proposed) card - positions and relative scale of fixed things and of the main figures stay compatible across a cut inside one scene (spatial layout and scale continuity). DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F2.5 layout and scale continuity (DRAFT 0.1; sub-axis not yet agreed)

Unit: `layout_cut` ("Across each cut inside <scene> the arrangement of fixed things and the relative size of figures and props stay compatible"); parts = continuation cuts (basis `cuts`); checks = relative_position (left / right / in front / behind of fixed things), relative_scale (person vs furniture / prop sizes), screen_direction (who or what faces which way across the cut, when briefed).

## Procedure
1. For each continuation cut, name two or three fixed things visible on both sides and say how they are arranged before and after (the window is behind the armchair; the lamp stands right of the table).
2. `relative_position`: `holds` if the arrangement is compatible with a plausible camera move (same relations, seen from a different angle); `not_holds` if a relation is reversed or a fixed thing has jumped (lamp from right to left of the table with no camera crossing); `unclear` if fewer than two shared fixed things are visible.
3. `relative_scale`: compare person-to-furniture or prop-to-person size; `not_holds` for a clear jump not explained by distance or lens.
4. `screen_direction`: only when the unit text states a direction (a chase runs left to right); `not_holds` when it flips without a stated reason.
5. A cut to another place is not a continuation cut.

## Failure modes
mirrored layout, furniture swapping sides, scale jumps (a giant prop), reversed direction of motion.
