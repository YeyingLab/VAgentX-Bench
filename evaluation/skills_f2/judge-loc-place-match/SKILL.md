---
name: judge-loc-place-match
description: F2.1 card - does a briefed place appear in the film, does it look like the place the brief describes, and do the briefed places occur in the briefed order. DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F2.1 place match and order (DRAFT 0.1)

Units: `place_match` ("The film shows <place> (<brief description>)"; parts = shots; checks = setting_kind, fixed_features), `place_order` ("<place A> is shown before <place B>"; parts = visits; check = in_order).

## Procedure
1. From the unit text write the place's kind (room / street / dunes / rooftop ...) and the fixed features the brief names (green velvet armchair in a living-room corner, neon alley, glass greenhouse).
2. Per shot: write what place the frames show (kind + visible fixed features), then compare.
   - `setting_kind`: `holds` if the kind of place matches (indoor / outdoor, room type, urban / natural); `not_holds` if it is clearly another kind of place (cafe interior vs open street); `unclear` for close-ups with no fixed features.
   - `fixed_features`: `holds` if >= 1 fixed feature named by the brief is visible; `not_holds` if the place is the right kind but the features the brief names are clearly absent or contradicted (a brief's "green velvet armchair" corner shows a leather sofa); `unclear` if the shot shows no fixed features.
3. The place name alone is never evidence. People in front of a plain wall are `unclear`.
4. `place_order`: list the visits in time order with the place each shows; `in_order` is `holds` for a visit pair that follows the briefed order, `not_holds` when the later briefed place appears first, `unclear` when either place is not readable. A briefed place that never appears makes its visit parts `absent` -> `unclear` (presence is scored through `place_match`).

## Failure modes
a briefed place never shown, a different kind of place substituted (indoor for outdoor), generic background replacing the described features, places shown in the wrong order.
