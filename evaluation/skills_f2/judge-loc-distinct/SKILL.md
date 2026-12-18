---
name: judge-loc-distinct
description: F2.1 card - two briefed places must look clearly different (a film must not reuse one background for two places). DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F2.1 place distinctness (DRAFT 0.1)

Unit: `distinct` ("<place A> and <place B> look clearly different"); parts = pairs of shots (one shot assigned to A, one to B) - use up to 3 pairs, the clearest views; checks = layout, landmarks, colour_mood.

## Procedure
1. Assign shots to A and B by the fixed features the brief gives for each (not by story time). If a place cannot be found, the pair is `absent`.
2. For each pair, describe both places literally (layout, landmarks / fixed furniture, colour and light mood), then compare per check:
   - `holds`: the two differ clearly on that dimension.
   - `not_holds`: they are the same or near-identical on that dimension (same walls, same furniture, same palette) although the brief makes them different places.
   - `unclear`: close-ups without fixed features, or one place not readable.
3. Different lighting of ONE place (morning vs night) is not distinctness; compare layout and landmarks first.
4. Report in `note` which shots were assigned to A and B.

## Failure modes
one reused background for two briefed places, the second place only differing by a colour filter.
