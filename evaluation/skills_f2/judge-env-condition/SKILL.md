---
name: judge-env-condition
description: F2.4 card - light, weather and time of day stay coherent inside a place and follow the briefed progression (morning -> midday -> night, rain stops, storm rises). DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F2.4 environment conditions (DRAFT 0.1)

Units: `condition_stable` (inside a time stretch the brief does not change, light / weather stay the same; parts = shots of the stretch; checks = light_direction, light_colour, weather), `condition_progression` (the briefed order of conditions; parts = shots; checks = condition_as_briefed, order_forward).

## Procedure
1. Write the briefed condition list in order (golden light -> sand-filled storm -> clear red dusk; bright morning -> midday sun -> lamp light).
2. Per shot, describe the visible condition from sky / window light / shadows / fixtures (direction and softness of shadows, colour temperature, sky state, rain / sand / fog) and assign the stage it matches.
3. `condition_as_briefed`: `holds` when the shot's condition matches the stage the story expects at that time; `not_holds` when it matches a different briefed stage or none; `unclear` when the shot shows no sky, window, shadow or fixture. `order_forward`: as in judge-state-transition (consecutive readable observations never go back).
4. `condition_stable`: within the stretch, shadows and light colour agree between shots; `not_holds` for an unbriefed flip (day to night within one scene, rain starting and stopping).
5. Colour grading that changes a whole shot without a change in sky / shadows is described in `note`; it is a `not_holds` for `light_colour` only when the grading contradicts the stage.

## Failure modes
time of day jumps backwards, weather inconsistent between shots of one scene, briefed progression flattened to one light.
