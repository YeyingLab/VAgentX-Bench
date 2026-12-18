---
name: judge-shot-roster
description: STRUCT1 card - per planned shot, is a named character visible, and how many named characters are visible. DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# Shot roster and onstage count (DRAFT 0.1)

Units: `shot_roster` (entity = one named character with its brief description; parts = the shots where the plan puts it on stage; check `visible_in_planned_shot`) and `onstage_count` (entity `all`; parts = every planned shot; check `count_equals_plan`; the unit text lists the planned count per shot).

## Procedure
1. For each part (shot k): write in `observed` every person or character figure you see in the strip and the clearest frame (position, clothing, what they do). Do this before comparing with the planned name.
2. `visible_in_planned_shot`: `holds` if a figure that fits the character description (age group, clothing colour, hair, role) is visible in the shot; `not_holds` if the shot clearly shows no such figure (empty place, only other figures) in frames where a figure would be visible; `unclear` if a figure is too small, turned away, occluded, or the shot is too dark to say. Identity across shots is NOT judged here (F1 does that); only whether the described character is on stage.
3. `onstage_count`: count the distinct NAMED characters of the film that are visible (a figure that fits a described character counts; unnamed passers-by in the background and crowds of extras do not count; a visible hand or body part of a character counts as that character on stage). `holds` if the count equals the planned count for that shot (0 for a shot planned with no one on stage); `not_holds` if the count differs and the difference is clearly visible (an extra prominent figure, a missing figure); `unclear` if the count cannot be read. Write the count you counted in `observed` ("counted 2: ...").
4. Several named characters that look alike: if you cannot tell which is which, count the figures; judge `visible_in_planned_shot` as `unclear` with reason `dimension_not_visible` when the description cannot separate them.

## Failure modes
an extra person added to the shot, the named character replaced by an anonymous figure, the character missing in a shot planned for them, a planned empty shot with a person in it.
