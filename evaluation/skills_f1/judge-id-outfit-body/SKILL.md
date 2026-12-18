---
name: judge-id-outfit-body
description: F1.2 card for clothing, hair and accessories of a person across shots, against the brief and against the film's own anchor. DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F1.2 outfit / body attributes (DRAFT 0.1)

Applies to `kind = outfit_body`: "<Name> wears <brief clothing> whenever visible" (anchor to the brief) or "<Name>'s outfit stays the same" (relative).

## Dimensions (itemised; each judged separately, then combined)
garment type, garment colour, pattern/print, headwear / glasses / bag / shoes / carried item, hair colour and length, overall build. Use the nouns of the proposition; add none.

## Procedure
1. For every shot with the person visible (`usable`): list each itemised dimension as `match | mismatch | not_visible` against (a) the proposition text and (b) the anchor.
2. Part verdict: `holds` if >=2 dimensions are `match` and none is `mismatch`; `not_holds` if any dimension is a clear `mismatch` (colour of a garment is the strongest evidence; lighting shifts alone are not); `unclear` otherwise.
3. Lighting: judge colour by the same item across several frames of the same shot when the light is changing (sunset, neon). A warm cast on all items is not a mismatch.
4. A story-justified costume change is `not_holds` here unless the proposition says it is allowed (then use judge-id-intended-change).
5. Report two numbers apart from the verdict: dimensions compared per part, and `vs_brief` / `vs_anchor` mismatches, so a film that is consistent but wrong against the brief is distinguishable from one that drifts.

## Failure modes
colour flips of a garment, garment type change (coat to jacket), accessory disappearing/appearing (backpack, glasses, helmet), hair colour/length change, a bag in a different hand is NOT a failure.
