---
name: judge-shot-scale-angle
description: F5 card - label the shot scale (seven classes) and camera angle (three classes) of one frame. DRAFT 0.2 (v2 trial).
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# Shot scale and camera angle labelling (DRAFT 0.2 (v2 trial))

## Scale (subject = the main subject of the shot, usually a person; for a product or landscape the main object)
- `ECU` extreme close-up: a detail (eye, mouth, a small part of an object) fills the frame.
- `CU` close-up: the face or the whole object fills most of the frame.
- `MCU` medium close-up: head and shoulders (to mid-chest) of a person.
- `MS` medium shot: from the waist up (half body); the lower body is out of frame.
- `MLS` medium long shot: a person seen from about the knees up to the FULL BODY (head to feet in frame), large enough in the frame that face, clothing and posture can still be read. A full-body figure that is clearly readable is `MLS`, not `LS`.
- `LS` long shot: the person (or main subject) is small relative to the frame: the surroundings dominate, the figure is roughly a third of the frame height or less, and facial and clothing detail can hardly be read. The environment is the point of the shot.
- `ELS` extreme long shot: the subject is a tiny figure or silhouette in a wide landscape or space.
- `no_subject`: no subject can be named (empty place). `unreadable`: cannot be labelled.
Judge by what the frame shows, not by what is said about it. A person seen from behind is labelled by how much of the body is in the frame. When two classes are equally plausible choose the closer one (the larger scale) and say so in `observed`. For a person in frame, first decide whether the whole body is in frame and how large the figure is (fraction of frame height), write that in `observed`, then apply the MS / MLS / LS definitions above.

## Angle (the camera relative to the subject)
- `eye`: the camera is at the subject's eye level (horizon near the middle of a person, no strong convergence).
- `low`: the camera looks up at the subject (sky or ceiling prominent, subject looms).
- `high`: the camera looks down on the subject (floor or ground prominent, a view from above).
- `unreadable`: the angle cannot be told (flat product on a plain background, extreme close-up).

## Procedure
1. For each listed frame, open the frame; write `subject` and `observed` in one sentence each.
2. Write the `scale` and `angle` labels from the closed lists.
3. Do not look at neighbouring shots to decide a label.

## Failure modes
labelling by the story instead of the picture, calling every shot medium, confusing a high-angle wide with a long shot (these are two separate fields).
