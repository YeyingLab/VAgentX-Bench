---
name: judge-referent-cut
description: F3.3 card - at each cut inside one scene the same referents (people, objects) keep the same story role and the action in progress continues. DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F3.3 referent and action continuity at cuts (DRAFT 0.1)

Unit text names the referents: `[referents=<A: role> | <B: role>]` (for example "Jin: carries the package | Vee: waits on the rooftop"). Identity of appearance (same face, same clothes) is NOT judged here (F1); place and state are NOT judged here (F2). This card judges the STORY ROLE and the ACTION.

## Procedure
1. Parts = continuation cuts: cuts where the story continues without a stated change of time or place (skip cuts the brief marks as a jump). Write which cuts you treat as continuation in `note`.
2. For each cut, read the last two frames before and the first two after. Checks:
   - `same_referent_role`: the referent that acted before the cut is the one acting after it (the same person holds the package, the same animal runs); `holds` / `not_holds` / `unclear` (not visible on one side).
   - `action_continues`: an action that was in progress before the cut (running, carrying, walking toward a door) continues in the same direction and with the same participants after it, or the brief states its end at the cut; `not_holds` if it reverses or restarts without a story reason.
3. A cut that shows a different referent doing the same action (another courier delivering) is `not_holds` for `same_referent_role`.
4. Frame ids on both sides are required for `holds` and `not_holds`.

## Failure modes
the package changes hands without a hand-over, the pursuer becomes the pursued, a walk reverses direction at a cut, another character takes the lead role.
