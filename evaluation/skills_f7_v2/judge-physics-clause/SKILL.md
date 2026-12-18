---
name: judge-physics-clause
description: F7.3 card - one physical relation named by the brief (falls, pours, rises, rolls, bounces, floats, keeps contact) is checked on groups of consecutive frames. DRAFT 0.2 (v2 trial).
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F7.3 physical relation check (DRAFT 0.2 (v2 trial))

Unit: `physical_relation` (check `relation_holds`). The unit text states ONE physical relation, not a story event (for example "Bubbles rise upward through the liquid"). Judge only this relation; never invent another.

## Procedure
1. Find the shots where the relation can be seen (the object or substance is visible and the action is under way). A shot where the object is absent or too small gives no part.
2. For each such shot take a group of at least three consecutive frames. In `observed`, write what the object or substance does from the first to the last frame of the group and in which direction (up, down, toward, away, left-right), BEFORE reading the verdict rule.
3. `relation_holds`:
   - `holds`: the motion or state in the group matches the stated relation, including its direction (a pouring liquid moves down; bubbles move up; a dropped object moves down and accelerates; an object resting on a surface stays in contact and keeps its shape).
   - `not_holds`: the group clearly shows the opposite or an impossible behaviour: the liquid moves up or sideways, an object floats or hangs with no support, it passes through another object, it changes shape or size without cause, or contact is lost with no motion to explain it.
   - `unclear`: the direction cannot be read from the frames (only one frame, motion too small, blurred), or the relation is not shown. Before choosing `unclear`, go through ALL frames of the shot in time order (the sandbox now gives six evenly spaced frames per shot) and look for the earliest and the latest state of the object or substance; `unclear` is allowed only if the relation still cannot be read after that.
   - Every `unclear` must say in `observed` what is missing, in the form `missing: <what would be needed to decide>` (for example `missing: the drop is not in any of the six frames`, `missing: the object is below 5% of the frame`).
4. A single odd frame is `unclear`, not `not_holds`; `not_holds` needs the behaviour to appear across the group.
5. Real physical variety is not a defect: a gentle breeze, slow motion called for by the brief, stylised animation that sets its own consistent rules are `unclear` or `holds` when the relation as stated is still met.

## Failure modes
liquid running upward or hanging in the air, objects floating without support, interpenetrating objects, items changing shape between frames, motion in the wrong direction.
