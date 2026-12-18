---
name: judge-t3-repair
description: T3 card - does plan shot k show the planned setting and action, and does a shot keep the colour tone and lighting of its place. DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# T3 repair units (DRAFT 0.1)

Units: `shot_content` (entity = one plan shot k; checks `setting_match`, `action_match`) and `tone_shot` (check `tone_matches_place`). In this sandbox the shot number is the position of the shot in the film (1 = first). The unit text says which plan shot it asks about.

## Procedure
1. For each part (shot k): write in `observed` what the strip and the clearest frame show (place, who is on stage, what happens, how the picture looks). Do this BEFORE comparing with the planned text.
2. `setting_match`: `holds` if the place shown is the planned setting (same kind of place and the planned fixed features); `not_holds` if the shot clearly shows another place; `unclear` if no place features are readable.
3. `action_match`: `holds` if the planned action is visible in the shot (the same person doing the same thing); `not_holds` if the shot clearly shows a different action or the content of another planned shot; `unclear` if the action cannot be read.
4. `tone_shot`: look at the shot and at the other shots of the same place (the unit text lists them). `holds` if colour tone and lighting are the same family; `not_holds` if this shot is clearly warmer, cooler, brighter or darker than the others at the same place (a visible shift, not a natural change the story calls for); `unclear` if the shots cannot be compared (close-up with no place features).
5. Do not guess which defect was injected; do not use the order of the shots as evidence for any part other than the one asked.

## Failure modes
a shot showing the content of another planned shot, two shots in swapped order, a missing shot, a colour or lighting shift in one shot.
