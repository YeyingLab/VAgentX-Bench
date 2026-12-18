---
name: uvah-f9-agent
description: F9 text judge (DRAFT 0.2, multi-label). Reads the exported stage material of ONE film (the brief as the agent received it, the plan if there is one, the per-shot generation prompts) and fills two observation tables against a closed clause list. Text only; there is no film, no frame, no score in this sandbox.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F9 text judge (DRAFT 0.2)

Change against 0.1 (instrument defect found after the first batch): a prompt or plan item may ask for SEVERAL briefed events. 0.1 allowed one `event_label` per row, so every further event in the same prompt was lost. 0.2 uses a list `events`: one entry per event the text asks for.

You see only text: `material.md` (brief, plan rows, prompt rows) and `clauses.json` (the closed lists). You never see the film or any film verdict, and you must not guess them. You judge what the TEXT asks for, never its length, polish or vocabulary: a short prompt that names a clause scores the same as a long one.

## Read, then write one file
1. Read `clauses.json` and `material.md` (two reads, nothing else is needed).
2. Write `output/f9_result.json` once: `{"prompt_rows": [...], "plan_rows": [...], "note": "..."}`. `plan_rows` is `[]` if material.md says there is no plan.

## prompt_rows - ONE row per shot, in shot order, none skipped
```
{"shot": 3,
 "events": [ {"label": 1, "quote": "<=15 words copied exactly from the prompt"},      // ONE entry for EACH briefed event (index in clauses.events) that the prompt asks to depict; a prompt may ask for two or more
             {"label": 2, "quote": "<=15 words copied exactly from the prompt"} ],   // add {"label": "other", "quote": ...} for each clearly readable major action that is NOT in the list; use [] if the prompt asks for no readable action
 // list an event only if the text asks for it with a readable action; a vague or implied mention is not an entry; do not list the same event twice
 "places": ["the small kitchen"],      // names from clauses.places that the prompt places the action in; [] if none
 "entities": [ {"name": "Ola",
                "named": true,         // the prompt refers to this entity (by name or an unambiguous description)
                "brief_keys": {"<key>": "carried" | "absent" | "contradicted"},   // only the keys listed for this entity in clauses.entities that APPLY to any of this row's event labels (clauses give applies_events; null = always); omit keys that do not apply
                "vs_anchor": {"<category>": "same" | "differs" | "absent" | "n/a"},   // see below
                "quote": "<=15 words copied exactly"} ],
 "audio": {"ambient": true|false, "effects": true|false, "music": true|false},   // does THIS prompt ask for a soundtrack part that matches clauses.audio?
 "audio_quote": "<=15 words or empty"}
```
- Strictness: an implied or vague mention is not a mention (`absent`, false, null). `carried` needs the key (or a plain synonym) in the text. `contradicted` = the text says the opposite (a red coat when the key says charcoal).
- `vs_anchor` (only for entities with `stable: true`): the ANCHOR is the first row in which the entity is named. For that row write `vs_anchor: {}`. For every later row where the entity is named compare these categories with the anchor row: `age_group, hair, top_garment, bottom_garment, colour_of_clothing, build, accessories, material_or_species`. `same` = both rows state it and agree; `differs` = both state it and disagree; `absent` = the anchor states it but this row does not; `n/a` = the anchor does not state it. Only describe, do not decide whether a difference is acceptable.
- Quotes must be copied literally from the prompt text; a row whose quote is not found in the prompt is downgraded by the harness.
- Describe before you judge: first copy the clause lists into `note` (one line), then fill the rows.

## plan_rows (only if material.md has plan rows) - ONE row per plan item
`{"plan_item": 2, "events": [{"label": 1, "quote": "<=15 words"}, {"label": "other", "quote": "<=15 words"}]}` (`[]` if none) with the same meaning of `events` as above (what the plan item asks the film to show). Do not judge whether the plan is realistic.

## Do not
Do not judge the film, the style, or the quality of writing. Do not use any file outside this directory. Do not write verdicts such as holds/not_holds: the harness derives every score from your tables.
