---
name: judge-prop-persist
description: F2.2 card - a briefed prop keeps its look, its count and its position while the scene does not change; carried props follow the briefed hand-over. DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F2.2 prop persistence (DRAFT 0.1)

Applies to props that are NOT the subject of the brief (set dressing, carried items: armchair, side table, satchel, envelope, gift box, laptop, cup). A product that is the subject is a hero object (F1 card judge-id-hero-object); the boundary is decided by the user.
Units: `prop_look` (parts = shots where visible; checks = shape, colour, details), `prop_count` (checks = count), `prop_place` ("stays where it was unless the brief moves it"; checks = position_relative_to_fixed_things), `prop_handover` (briefed carrier changes; parts = visits; check = carrier_as_briefed).

## Procedure
1. Anchor: the clearest large view of the prop; literal description.
2. Per shot where the prop is `usable` (>= 2 dimensions readable): compare with the anchor and the brief wording.
   - `prop_look`: `holds` if shape / colour / details match; `not_holds` if one clearly differs (different colour upholstery, different cup, extra handle).
   - `prop_count`: `holds` if the number is the same (two earbuds, one satchel); `not_holds` if it clearly differs.
   - `prop_place`: compare the position relative to fixed things (armchair in the same corner, mug on the same side of the laptop) in shots of the SAME scene; a briefed move is not a violation (then use judge-state-transition).
   - `prop_handover`: record who carries/holds it in each visit; `holds` where it matches the briefed carrier at that point of the story.
3. A prop not visible in a shot is `absent` (no verdict). Never infer it from the story. Props hidden by a hand or a body are `occluded` -> `unclear`.
4. Small props at the edge of the frame are `unclear` unless >= 2 dimensions can be read.

## Failure modes
prop replaced by a similar one, colour / material drift, prop vanishes or duplicates, prop teleports to another place without a briefed move, carrier mismatch after a hand-over.
