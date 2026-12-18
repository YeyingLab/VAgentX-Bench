---
name: judge-id-hero-object
description: F1 card for a hero product / object that is the subject of the brief (ads, e-commerce, a tower or a seed in a creative film) - shape, colour, material, markings and visible text stay the same. DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F1 hero object identity (DRAFT 0.1)

Applies to `kind = hero_object`: the object IS the subject of the brief (compact mechanical keyboard with matte white case, grey keycaps, two orange keys and a silver knob; running shoes; ceramic mug; green steel water bottle; slim black phone with three round lenses; a clock tower). Ordinary background props stay with F2.2 (props / state); this card is used when the brief makes the object the product or the protagonist. (Boundary decision pending the user.)

## Signature (from the brief wording that is visible in frames, then from the anchor)
shape / proportions, colour of each part, material and finish (matte, glossy, steel), count and placement of parts (keys, lenses, knobs, handles), size relative to a hand or desk, visible text or logo (only if the brief states it; never read a logo as a requirement the brief does not give).

## Procedure
1. Anchor: the clearest large view. Signature of 4-6 items.
2. Per shot: `usable` needs the object at least ~10% of the frame height or a close-up, and >=2 signature items visible.
3. `holds`: >=2 items match, none mismatch. `not_holds`: shape, colour or part count differs (extra / missing key, colour of the case, handle on the other side, logo text changes). `unclear`: small, hidden by a hand, extreme angle, heavy reflections.
4. Angles change what is visible: use items visible in both views. A different view that reveals a part not seen before is not a mismatch unless it contradicts the brief.
5. Text / logo: generated text is often garbled; record `text_legible` separately; a garbled logo is `not_holds` only when the brief requires that text.

## Failure modes
product morph between shots, part count drift, colour drift, material change, scale jump, logo / text corruption.
