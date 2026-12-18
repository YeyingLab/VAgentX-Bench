---
name: judge-shot-labels
description: Metric card M2.shot_labels. Label every shot of a film with who is in the frame, whether each face is readable, and the place. Evidence frame ids required; "unclear" is allowed and is never a guess.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# M2.shot_labels - per-shot labels (characters, faces, place)

Same fields a human annotator fills in. The harness compares them with the planned presence (roster) and, where a human gold exists, with the gold. You are not told the plan.

## What you may use
Only `context.json` (the character descriptions and the label vocabulary), `frames/manifest.json`, the strips in `strips/` and the frames in `frames/`. Nothing else exists for you.

## Labels, per shot
1. `characters`: who is visible in at least one frame of the shot. Names are from `context.json` (`Old_Zhou`, `Liang`); any other person is `other_person`. Nobody visible: empty list.
   A person is a named character only if you can match the description in `context.json` (age, build, clothing or accessory). If a person could be either, or none, write them as `other_person` and say why in `note`.
2. `face_readable` for each person: `yes` = the face is seen frontally or half-profile and is large enough to tell the person from another; `no` = turned away, too small, blurred, covered or cropped.
3. `place`: `inside_shop` (inside the noodle shop, kitchen or dining area), `street_corner` (outdoors on the street), `other`, or `unclear`. Judge from fixed features (walls, windows, ground, sky), not from the people. A shop seen only through a glass door from outside is `street_corner` if the camera is outdoors.
4. Every label carries frame ids that exist in `frames/manifest.json` and belong to that shot (`F<shot>_<k>`).
5. Label what you SEE, not what the story would imply. Do not look at other shots to decide a shot; each shot stands on its own frames.

## Output: `output/shot_labels.json`
```json
{"schema": "uvah.shot_labels/0.1", "shots": [
  {"shot": 1, "place": "inside_shop", "place_evidence": ["F01_02"],
   "people": [{"who": "Old_Zhou", "face_readable": "yes", "evidence": ["F01_02"]}],
   "note": ""}]}
```
One entry for every shot in `manifest.json` (use the shot numbers in the manifest, which may skip numbers). `people` is empty when nobody is visible.

## Prompt text (verbatim, used as the instruction)
> You are a careful annotator. For every shot of one short film, say who is visible, whether each face can be read, and which place it is.
> Use only the frames. Do not assume a character is present because the story would need them. If you cannot tell, say so (`other_person`, `face_readable: no`, or `place: unclear`) and name the frames you used.
