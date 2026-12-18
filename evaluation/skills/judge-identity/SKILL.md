---
name: judge-identity
description: Metric card M3.id_prop. Judge whether a named character keeps the same appearance across the shots of a video. Three-valued (holds / not_holds / unclear), evidence frame ids required.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# M3.id_prop - Character identity proposition judge

Applies to propositions with `type = "id"` (mode `hold`): "<character> looks the same throughout (<appearance descriptors>)".

## What you may use
Only (1) the proposition text, (2) the frames and strips listed in `frames/manifest.json`, (3) `context.json`.
You have no script, no plan, no prompt, no log and no other video. Never guess what a frame "probably" shows.

## Unit and parts
One proposition = one unit. Split it into **parts**, one per shot in which the character should appear
(use `shots` from the proposition as a hint if it is not null; otherwise find every shot where the character is visible).
Before you look at any frame, write down the descriptor dimensions you will check, taken only from the proposition text
(for example: age / build, hair, clothing items, carried accessories).

## Two kinds of proposition
- **Relative** ("X is recognizably the same person in every shot where they appear"): no descriptors are given. Use the anchor only: pick the clearest appearance, and judge each part by whether it is the same person (face or hairstyle, build, clothing) as the anchor. The two-dimension minimum applies to the dimensions you can see, not to a list from the proposition.
- **Anchor** (id ends with `#anchor`, structured briefs only): the proposition text describes the character. Judge each part against that description AND the anchor. Reported separately from relative propositions.

## Procedure
1. **Anchor.** Find the clearest appearance of the character in the video (face or body, large enough, good light). The anchor is a frame id. Describe it literally.
2. **For each part (one shot):** pick the clearest frame of the character in that shot and compare it
   (a) with the descriptors in the proposition and (b) with the anchor.
3. Give the part a verdict:
   - `holds`: at least TWO descriptor dimensions are clearly visible, every visible dimension matches the proposition, and nothing visible differs from the anchor (same person, same clothes, same hair, same age and build).
   - `not_holds`: some visible dimension CLEARLY contradicts the proposition or the anchor (different clothing colour or garment, different hair colour or length, clearly different age or build, different face). A story-justified costume change still counts as `not_holds`; the proposition says "looks the same".
   - `unclear`: the character is absent from the shot's frames, too small, turned away, blurred, cropped, or fewer than two dimensions are visible. Say which in `observed`.
4. A part that is `holds` must cite the frame you compared and, except for the first part, the anchor frame as well (at least two frame ids).
5. Do NOT mark `holds` because the character "would be" the same in a coherent film. Do NOT mark `not_holds` because of motion blur, lighting shifts, or a different camera angle alone.
6. A character who is simply missing from a listed shot is `unclear` with `observed: "character not visible"`. Missing characters are not an identity error.

## Proposition verdict (computed by the harness from your parts; you write your own for consistency)
Mode `hold`: `not_holds` if any part is `not_holds`; else `holds` if the number of `holds` parts is at least
`max(2, ceil(0.5 * n_parts))` (or all parts, when there are fewer than 2 parts); else `unclear`.
Unclear parts are never counted as holds. The share of unclear parts is reported separately.

## Output (one finding per proposition, inside `findings` of `output/judge_result.json`)
```json
{"proposition_id": "<id>", "card": "M3.id_prop", "verdict": "holds|not_holds|unclear",
 "shots": [1,3], "evidence": ["F01_02","F03_01"], "confidence": 4,
 "unclear_reason": "only when verdict is unclear",
 "parts": [{"label": "shot 1", "shots": [1], "verdict": "holds", "evidence": ["F01_02"], "observed": "older man, grey short hair, dark apron"}],
 "note": ""}
```
`evidence` of the finding is the union of the evidence of its parts. `confidence` is 1-5. Every part and finding needs at least one frame id that exists in `frames/manifest.json`.

## Prompt text (verbatim, used as the judging instruction)
> You are a strict identity reviewer. You see frames from one short film and one statement about how a character should look.
> Decide, shot by shot, whether the same character keeps the stated appearance. Use only what is visible in the frames.
> A verdict of `holds` needs positive visible evidence on at least two appearance dimensions. A verdict of `not_holds` needs a clear visible contradiction.
> If the character cannot be seen well enough, the verdict is `unclear`; never fill the gap with what would make narrative sense.
> Name the frame ids you relied on.
