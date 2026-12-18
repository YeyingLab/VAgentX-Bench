---
name: judge-style-class
description: SF v2 card - per shot, recognise the rendering style class from a closed list. DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# Style class recognition (DRAFT 0.1)

Parts = every shot of the film (one part per shot, time order). For each shot: (1) `observed` = one literal sentence about the rendering look; (2) `class` = the single most similar class of the closed list in `skills/uvah-sf2-agent/SKILL.md`, or `unclear` if the shot is unreadable; (3) `evidence` = frame ids of that shot you looked at.

Decision aids: photographic detail, skin and material texture and natural lens effects point to `live-action`; visible line art and cel shading to `anime`; smooth CG-rendered stylised characters to `3d-animation`; impossible or non-literal imagery to `abstract-surreal`; strong neon glow on dark scenes with graphic stylisation to `neon-stylized`; absence of colour with hard contrast to `bw-noir`. These are aids for the choice, not extra classes.

Part format (exact): `{"label": "shot N", "shots": [N], "observed": "...", "class": "live-action|anime|3d-animation|abstract-surreal|neon-stylized|bw-noir|unclear", "reason": "<unclear only>", "evidence": ["F01_00"]}`.
