---
name: judge-id-within-shot
description: F1.4 card for drift of an entity inside ONE shot (start / middle / end of the same continuous clip). DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F1.4 within-shot stability (DRAFT 0.1)

Applies to `kind = within_shot`: "<Entity> keeps the same look from the start to the end of every shot in which it appears." The cross-shot cards compare one frame per shot, so they cannot see a face that slowly changes inside a single clip; this card looks at time order inside a shot.

## Frames
For each shot the sandbox provides the strip (6 frames in time order). Open the first, a middle and the last frame where the entity is usable, plus up to 2 more frames when the strip shows a change. Frames within a shot may differ in pose and distance; compare only dimensions visible in both.

## Procedure
1. Per shot (`part`): `usable` if the entity is visible in >=3 time points. Otherwise `weak` -> `unclear`.
2. Compare start vs middle vs end on the dimensions of the entity kind (human: face, hair, clothing, build; stylised / creature / object: signature items).
3. `holds`: no visible dimension changes across the time points. `not_holds`: a dimension changes gradually or abruptly with no scene reason (hair colour shifting, garment morphing, facial features melting, object part appearing / vanishing, sudden age or build change). `unclear`: fast motion blur, strong lighting change, entity leaves and re-enters the frame (then it is a re-entry, compare as cross-shot).
4. Report `drift_type`: gradual | abrupt | none, and the time of the first visible change (frame id).
5. A static image that barely moves (near-freeze) scores `holds` here by construction; note `near_static` if the strip frames are almost identical, so that stability is not read as quality.

## Failure modes
morphing faces, garments that change colour/pattern during motion, objects whose parts appear mid-shot, characters whose age/build shifts as the clip proceeds.
