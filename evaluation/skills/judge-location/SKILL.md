---
name: judge-location
description: Metric card M5.loc_lar (location adherence, LAR-style). Judge whether shots take place in the stated locations and whether revisited places look like the same place. Three-valued, evidence frame ids required, a pass needs explicit visual evidence.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# M5.loc_lar - Location adherence proposition judge

Applies to propositions with `type = "loc"`, modes `hold` (a place stays the same place / the story stays inside it) and
`change` (the story moves between named places in a stated order).

## What you may use
Only the proposition text, the frames and strips in `frames/manifest.json`, and `context.json`.
No script, plan, prompt or log. A pass needs explicit visual evidence.

## Unit and parts
One proposition = one unit. Parts are one per shot listed in the proposition's `shots` hint (or, when `shots` is null,
one per shot you find that belongs to the proposition). For a `change` proposition, parts follow the **order** of the places named in the proposition.
Before looking, write down for each named place the features the proposition gives (for example: kind of room, fixed furniture or objects, outdoor or indoor).

## Procedure
1. For each part, view the strip and the frames of that shot. Decide what kind of place the frames show (indoor or outdoor, which room or area, which fixed features are visible).
2. Part verdict:
   - `holds`: the visible setting matches the named place AND at least one fixed feature (not a moving person or object) supports it. For a place that appears more than once, a revisit must also look like the SAME place as its earlier visit: cite the earlier frame too (two frame ids), and the main fixed features (layout, furniture, wall or window arrangement) must agree.
   - `not_holds`: the visible setting clearly belongs to a different place than the one named (different kind of room, indoor vs outdoor swap, different fixed features), or a revisit clearly looks like a different place from its earlier visit, or a place the proposition says is "only X" shows clearly extra objects it must not have.
   - `unclear`: close-ups or backgrounds too blurred to tell; the shot cannot be found; only moving objects visible.
3. The place name alone is never evidence. A shot with people in front of a plain wall is `unclear`, not `holds`.
4. If the proposition lists a place sequence (A, B, A, C, A), the part for each visit is judged against its named place, and the harness checks the order through the parts you list. If the places appear in the wrong order or a named place never appears, mark the affected parts `not_holds` (a clear contradiction) or `unclear` (not visible).
5. Brief shot-level changes of camera angle inside one place are normal; do not call them a place change.

## Proposition verdict (computed by the harness)
Mode `hold`: `not_holds` if any part is `not_holds`; else `holds` if the number of `holds` parts is at least
`max(2, ceil(0.5 * n_parts))` (or all parts when fewer than 2); else `unclear`.
Mode `change`: strict. `not_holds` if any part is `not_holds`; `holds` only if every part is `holds`; else `unclear`.
Unclear parts are never counted as holds.

## Output
Same finding layout as the other cards, with `"card": "M5.loc_lar"`. Each `parts[].observed` states the visible setting in one short sentence.

## Prompt text (verbatim, used as the judging instruction)
> You are a strict location reviewer. For each shot, decide whether the visible setting is the place the statement names.
> Use fixed features of the setting (walls, windows, furniture, ground, sky, plants), not the people.
> A verdict of `holds` needs explicit visual evidence. A verdict of `not_holds` needs a clear contradiction.
> When the setting cannot be identified from the frames, the verdict is `unclear`.
> For a place that is visited more than once, compare the revisit with the earlier visit and name both frame ids.
