---
name: judge-id-creature-robot
description: F1.1 card for non-human characters (animals, robots, drones, spirits, dragons) - markings, colour, shape and size class stay the same. DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F1.1 creature / robot identity (DRAFT 0.1)

Applies to `kind = creature_robot` (a fox spirit with a white mask and black tail, a small red dragon, a white cat with a black bow tie, a robot with a round yellow eye and dented watering can, a drone with a red eye, a tabby with a white chest, a stray brown dog with a white patch over one eye).

## Signature (write from the anchor)
species / body plan, dominant colours and their placement, markings (patch, stripe, bow tie, tail tip), distinctive parts (eye, horns, dome head, wheels, watering can), size class relative to a person or an object in the same frame, material (fur, metal, rust).

## Procedure
1. Anchor, signature (4-6 items).
2. Per shot: `usable` needs >=2 signature items visible. Mark each `match | mismatch | not_visible`.
3. `holds`: >=2 match, no mismatch. `not_holds`: a signature item clearly changes (marking moves or disappears, colour changes, species/body plan changes, part count changes, scale class changes with no scene reason). `unclear`: <2 visible, motion blur, back view without markings.
4. Non-rigid bodies change shape with pose; compare markings and colours first, silhouette second.
5. For robots / drones: count of eyes, lenses, wheels, appendages is a strong dimension.

## Failure modes
marking drift, colour drift, species morph, extra / missing parts, size-class jump, two similar creatures merged.
