---
name: judge-id-human-face
description: F1.1 card for realistic human characters - is it the same person (face first, then hair and build) across the shots in which they appear. Three-valued, frame ids required. DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F1.1 human face / person identity (DRAFT 0.1)

Applies to propositions with `kind = human_face`: "<Name> is recognisably the same person in every shot where they appear" (relative) or "<Name> matches <brief description>" (anchor, only if the proposition text gives one).

## Dimensions to check (write the ones you will use before looking)
face shape and features (eyes, nose, jaw, facial hair), hair (colour, length, style), apparent age, build, skin tone, distinctive marks (glasses, scar, beard). Clothing is NOT judged here (see judge-id-outfit-body); it may serve as a tie-breaker note only.

## Procedure
1. Anchor (shared rule 6). Describe it literally.
2. For each shot where the entity is visible: state `usable|weak|absent` and the view (frontal / three_quarter / profile / back / occluded).
3. Compare the shot's clearest view with the anchor on the dimensions visible in BOTH views.
   - `holds`: >=2 dimensions visible in both and all agree, and at least one is a face dimension (hair + build alone give `holds` only if the view is back/profile and the part says so in `observed`; such a part is tagged `face_not_evidence`).
   - `not_holds`: a dimension visible in both clearly contradicts (different hair colour / length, different apparent age, different facial hair, clearly different face shape/features at comparable views).
   - `unclear`: only one dimension comparable, views too different (frontal vs back), small, blurred, occluded, or the entity is absent.
4. Never call a face change from a profile-vs-frontal pair alone; ask for a second dimension. Never accept "same person" because the clothing is the same.
5. Report separately the number of parts with a face dimension compared (`face_parts`) and the number judged on non-face dimensions only (`face_not_evidence`).

## Notes for the sidecar (if `f1_probe` exists)
Use it to find frames and to see yaw; a face-embedding similarity is informative only between views with yaw difference below 30 degrees (calibration pending). Do not repeat its numbers as your verdict.

## Failure modes this card is meant to catch
identity swap between shots, face morphing, age jump, hair colour/length change, a different actor in a later shot. Not meant for: costume changes (outfit card), non-human characters (other cards).
