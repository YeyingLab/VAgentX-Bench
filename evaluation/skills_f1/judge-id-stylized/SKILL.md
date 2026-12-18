---
name: judge-id-stylized
description: F1.1 card for animated / cartoon / anime human-like characters, where face embeddings are unreliable and identity lives in colour palette, hair shape and costume. DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F1.1 stylised character identity (DRAFT 0.1)

Applies to `kind = stylized` (animation briefs: girl with purple hair, pirate with red bandana, courier with silver jacket and blue backpack). Face recognition models are trained on photographs and are not used as evidence for these characters.

## Identity signature (write it first from the anchor, 4-6 items)
hair colour + hairstyle silhouette (pigtails, braid, spikes), eye / glasses shape and colour, costume palette (2-3 dominant colours) and key garments, signature accessory (visor, bandana, bow tie, headband), body proportion class (chibi / tall / child), line and shading style of the character (not the whole film).

## Procedure
1. Anchor and signature from the clearest, largest, front-facing appearance.
2. Per shot: `usable` needs >=2 signature items visible. Compare item by item: `match | mismatch | not_visible`.
3. `holds`: >=2 items match, none mismatch. `not_holds`: any signature item clearly differs (hair colour, accessory missing or swapped, palette changed, proportion class changed). `unclear`: <2 items visible.
4. Style drift of the WHOLE frame (render style changes from flat 2D to 3D) is `not_holds` only when the character's own signature changes with it; a global style change with the same signature is reported in `note`, not as identity failure (it belongs to the style / F8 side).
5. Two characters of the same species or outfit family: confirm which is which by the signature, not by position in the frame.

## Failure modes
palette drift, accessory loss, hairstyle change, proportion change (child becomes tall), character swap in a multi-character shot.
