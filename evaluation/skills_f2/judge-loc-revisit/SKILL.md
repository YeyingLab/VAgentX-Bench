---
name: judge-loc-revisit
description: F2.3 card - a place seen again (after other places or across a cut) is the same place; every visit compared with the place's anchor view, camera-invariant. DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F2.3 revisit / anchor consistency (DRAFT 0.1)

Units: `place_anchor_consistency` (all shots of place L vs the anchor view; parts = shots), `place_return` ("<place> after <other place> looks like the same place as before"; parts = the single return pair, basis `film`), `place_cut` (adjacent shots in one place; parts = cuts). Checks = layout, landmarks, colour_mood, fixed_furniture.

## Procedure (camera-invariant)
1. Anchor: the widest clear view of the place. Describe it literally per check dimension (where large things stand relative to each other, windows / doors / skyline, dominant colours and light, which furniture or objects are fixed there).
2. For each other visit, first describe that visit's place on the same dimensions from its own frames, THEN compare. Different angle, distance, zoom, partial view and framing are expected: compare only what is visible in both; a dimension not visible in one of the two views is `unclear` (reason `close_up_no_fixed_features` or `dimension_not_visible`).
3. `holds`: >= 2 dimensions visible in both and consistent (same layout relation, same landmarks, same colour mood, same fixed furniture). `not_holds`: a dimension visible in both clearly contradicts (window on the other wall, different furniture, different skyline, different time-of-day palette with no story reason). `unclear` otherwise.
4. Lighting change over story time (morning to night) changes colour_mood only; judge layout and landmarks first and mark colour_mood `unclear` when the brief states the light changes.
5. Foreground people never count.

## Failure modes
a different room on return, furniture rearranged or replaced, skyline / street changed, window or door moved, the place becomes generic after a cut.
