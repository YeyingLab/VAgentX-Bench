---
name: judge-id-ensemble-distinct
description: F1.3 card for films with 2+ characters - do characters stay distinguishable from each other (no merging, no swapping), including twins, siblings, crews in matching outfits. DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F1.3 distinctness / multi-person (DRAFT 0.1)

Applies to `kind = ensemble_distinct`: "<A> and <B> look clearly different (<one attribute each>) whenever both are visible." Also "the film shows exactly N main characters" is handled by the presence/count unit, not here.

## Procedure
1. For each named character write the anchor and a 3-item signature that separates it from the others (hair, garment colour, height, accessory, age).
2. Find the shots where >=2 named characters are visible together (`co_shots`). If none exists, check the shots one by one: in each shot, which named character is this? (`assignment`).
3. Per co-shot: `holds` if each visible character can be assigned to exactly one named character by >=2 signature items AND the assignments are consistent with the anchors; `not_holds` if two characters share the same signature in the same shot (merge), or the signatures swap relative to the anchors between shots (swap), or a third look-alike appears; `unclear` if only one character is clearly visible or signatures cannot be read.
4. Look-alike pairs (twins, same-uniform crews, same outfit): the proposition names the separating attribute (cap colour, age); use only it plus position-independent cues; do not assign by screen position.
5. Report `n_co_shots`, `n_assignable`, `n_swaps`, `n_merges`.

## Failure modes
character merge (two people get the same face / outfit), swap (A takes B's attributes after a cut), extra look-alike, a supporting character collapsing into a main one.
