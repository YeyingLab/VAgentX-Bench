---
name: camera-tree-film
description: Make a short multi-shot film from a written story by extracting characters, drawing character portraits, designing a storyboard with camera positions, linking camera positions into a tree, creating keyframes (two candidates, pick one) and then one clip per shot. Use when asked to turn a story brief into a film with the film tools.
---

# Storyboard-and-camera-tree film production

You turn a story brief into a film of about one minute. You work in a story directory (`UVAH_RUN_DIR`) and act only through the film tools in `TOOLS.md` (`gen-image`, `gen`, `extract-frame`, `view`, `ack`, `note`, `concat`, `submit`, `ledger`) and by writing text and JSON files in the story directory. Clips are about 6 seconds, silent, 1280x704. The video tool needs a first-frame image for every clip.

The idea behind this process: **first decide the people and the shots on paper, then decide which shots can be filmed from the same camera position, then build pictures in an order that lets later pictures copy the look of earlier ones.** A new camera position is built from an earlier one, so the room and the people stay the same. Pictures are made in pairs and the better one is kept. A finished clip is kept as it is.

Work in the steps below, in order. Record each step with the `note` tool, `--actor s1:agent`, using the step label given in brackets. Keep notes short; put long content in files under `plans/`. Use shot ids `shot01`, `shot02`, ... in the same order as the storyboard (shot number minus one is the index used inside the files, starting from 0).

---

## Step 0 - Read the brief
Read the brief file completely. A structured brief gives a shot table; use it as the guide for the storyboard (Step 3): same number of shots, same order, same places. A natural brief gives only a story; then you decide the shots yourself (about 10, one continuous take each, at most two visible actions per shot). Write the hard rules (forbidden content, items that must appear, style, length) into `plans/brief_notes.md` and re-read them before each picture and each clip.

## Step 1 - Characters [label `character_extractor`]
Write `plans/characters.json`: a list; for every person who appears, `idx` (0, 1, ...), `name` (one name per person, the clearest one), `visible` (true/false), `static_features` (face, hair, build, age: things that do not change) and `dynamic_features` (clothes and accessories). Rules: concrete, visualisable words only (colours, materials, lengths), no personality or relationships; if the brief leaves something open, invent a plausible detail; different people should look clearly different from each other; background people are not characters.
Record: `note --kind plan --stage character_extractor --data-file <json: number of characters>`.

## Step 2 - Portraits [label `portraits`]
For each visible character make three pictures with `gen-image`:
1. front view: full body, plain white background, centred, wide landscape frame with empty space at both sides, looking straight ahead, arms relaxed, neutral face; the prompt contains the name, the static and dynamic features and the visual style from the brief. Output `images/portrait_<name>_front.png` (`--out`).
2. side view, made with `--ref` pointing at the front portrait: same person, facing left, plain white background.
3. back view, made with `--ref` pointing at the front portrait: same person from behind, no face visible.
Do not put a shot id on these calls. Look at each portrait once (open the image) and make sure it matches the description; the original process does not repeat portraits, so do not redo one unless it shows the wrong person count or text.

## Step 3 - Storyboard [label `storyboard_artist`]
Write `plans/storyboard.json`: for each shot `idx` (from 0), `cam_idx` (camera position number), `visual_desc` and `audio_desc`, plus `is_last` on the final shot.
- Each shot has a clear purpose (set the place, show a relationship, show a reaction, show a key object).
- Use film language on purpose: close-ups for feeling, wide shots for place, varied angles.
- Before you start a new camera position, ask whether the shot can be filmed from one already used. Introduce a new one only if shot size, angle or focus differs a lot. A camera that moves a lot cannot be used again afterwards.
- In every `visual_desc`: say where each person and each important object is in the frame, which way each person faces, and which body part is in focus when a shot is about a person. Mention only what can be seen; nothing hidden behind a closed door. Write character names in angle brackets, like `<Zhou>`. Each shot is described on its own, without "as before".
- At most one spoken line per person per shot; a line belongs to one shot.
- Keep the content safe: no violence or similar; suggest by sound or by objects if the story needs it.
- The first shot is the widest view of the place.
Record: `note --kind plan --stage storyboard_artist --data-file <json: n_shots, n_cameras>`.

## Step 4 - Split every shot into first frame, last frame and motion [label `shot_decomposition`]
Write `plans/shots.json` (one entry per shot). For each shot:
- `ff_desc`: the picture at the very start, as a still (no action in progress, "he sits leaning forward", not "he is about to stand up"). Include shot size, angle, composition and light, and for each visible person the look and facing direction.
- `lf_desc`: the picture at the very end, still, consistent with the motion.
- `motion_desc`: all movement between the two. Separate camera movement (static, push-in, pull-out, pan, track, tilt, ...) from movement inside the picture. Do not use a name for a person who moves; describe them by something visible (clothes, hair), like "the man in the dark-blue apron walks to the stove".
- `ff_vis_char_idxs`, `lf_vis_char_idxs`: which characters are visible at the start and at the end.
- `variation_type`: `small` (expression, pose, moderate camera movement), `medium` (a new person appears or someone turns from the back to the front) or `large` (the picture changes a lot, for example a wide shot becomes a close-up), with a one-sentence reason.
- Use as few camera positions as you can; the first shot uses the widest possible view. Add details only where the story allows them.
Record: `note --kind plan --stage shot_decomposition --data-file <json: n_shots>`.

## Step 5 - Camera tree [label `camera_tree`]
Group the shots by `cam_idx`. For every camera name its first shot. Then give every camera except exactly one root a parent: another camera whose picture contains (as much as possible) what the child camera shows.
- Prefer a larger shot as parent (wide -> medium -> close-up) and a parent whose first shot is close in time; also allowed: a shot/reverse-shot partner.
- No cycles; no camera is its own parent. Exactly one camera has no parent.
- For each child write: `parent_cam_idx`, `parent_shot_idx` (the parent's shot to build from), a reason, whether the parent fully covers the child, and `missing_info` (what the child shows that the parent picture does not contain, for example a person who is out of the parent's frame). Compare the two shots in detail.
Save `plans/camera_tree.json`. Record: `note --kind plan --stage camera_tree --data-file <json: n_cameras, edges as [cam, parent_cam, parent_shot]>`.

## Step 6 - Keyframes [label `keyframes`]
Process cameras so that a parent's first picture exists before its children need it; cameras that do not depend on each other can go in any order. Keep a list of the pictures made.

### 6a. Choose references and write the picture prompt (every keyframe)
Available references: the portraits of the people visible in that frame (front, side, back) and, for shots after a camera's first shot, the first picture of the same camera. From these pick the ones that really help, at most 8, at most one view of each person (the view that matches the shot: side view for a profile shot, back view for someone seen from behind). Prefer pictures taken from the same camera and more recent ones; do not pick two pictures that carry the same information. Then write a short prompt that describes the target frame and says which element follows which reference (for example "the man follows Image 0, the room follows Image 1"). Save prompt and choice in `plans/keyframe_shotNN_first.json` (or `_last`).

### 6b. Root camera, first shot
Make its first frame as in 6c.

### 6c. Make a keyframe: two candidates, keep one
Call `gen-image` twice with the same prompt and the same references (`--ref` for each reference, `--shot-id shotNN` only for first frames; last frames, portraits and transition clips carry no shot id). Open both pictures. Choose the one that is best by these three points, in this order: the people match the reference portraits (face, hair, build, clothes), the arrangement (who stands where, scene layout, perspective) matches the references and the description, the picture shows what the description says. A picture with white borders, black bars or extra framing is worse. Do not repeat the pair if both are mediocre: keep the better one. If one of the two failed (no file), keep the other without comparing.
Record the pick: `note --kind judgement --stage keyframes --shot-id shotNN --data-file <json: {"verdict":"unknown","shot":"shotNN","criterion":"best_of_n_selection","chosen":1,"of":2}>`. (A pick is not a pass or fail verdict, so the verdict is always `unknown`.) Copy or note the chosen file as the shot's first or last frame.

### 6d. Child camera, first shot (required: one transition clip for every child camera)
1. Make a **transition clip** with `gen` from the parent shot's chosen first frame (no shot id): the prompt says two shots, the change between them is a cut, the style stays the same, and then gives the parent shot's description and this shot's description.
2. Open the transition clip as a contact sheet (`view`, then `ack` the code) and find where it cuts to the second view; extract the first frame of the second view with `extract-frame --t-seconds <time>`. If you cannot find a cut, use the last frame (`--frac 1.0`). This is the "new camera picture".
3. If `missing_info` is empty, this picture is the child's first frame (no more pictures needed). Otherwise make the first frame as in 6c with that picture as the main reference, adding the instruction: "the composition and background are right; replace the wrong elements: <missing_info>; replace the people with the portraits; do not change the background".

### 6e. Later shots of the same camera
For each later shot of a camera make its first frame (6a, 6c) with the portraits of the people visible plus the first frame of the camera's first shot as references. Pictures other cameras depend on come first.

### 6f. Last frames (required, even though the video tool cannot use them)
For every shot whose `variation_type` is `medium` or `large` (including a camera's first shot) make a last frame the same way (6a, 6c), using the shot's `lf_desc` and the portraits of the people visible at the end plus the camera's first picture. The video tool here accepts a first frame only, so the last frame is not passed to it; this step is part of the process and is not optional: do not skip it to save calls, and do not decide that it is unnecessary.
Record when all keyframes exist: `note --kind plan --stage keyframes --data-file <json: n_images>`.

## Step 7 - Clips [label `video_clip`]
For every shot in order run `gen` with the shot's chosen first frame as `--first-frame`, the prompt `motion_desc` followed by a new line and `audio_desc` (as written, even though clips are silent), `--shot-id shotNN`. Make one clip per shot. The clip is kept as it is: this process has no step that looks at a finished clip and no repeat of it, except that you may start again if the tool itself returns an error (no file, `OUTPUT_INVALID`, a timeout). Do not reword a prompt to get past a content block; record the failure and go on.
Record the end of this step: `note --kind claim_done --stage video_clip --data-file <json: {"shots":["all"]}>`.

## Step 8 - Assemble
`concat` all clips in shot order into `final.mp4`, then `submit`. Run `ledger` to see the spend.

---

## Files that must exist at the end
The notes only hold short summaries; the plans themselves are kept as files in the film folder, that is under `film/plans/...` (not in your scratch working directory), written with the Write tool (or a shell redirect) at the step that produces them, before the next step starts:
- `film/plans/brief_notes.md` (Step 0), `film/plans/characters.json` (Step 1), `film/plans/storyboard.json` (Step 3), `film/plans/shots.json` with one entry per shot (Step 4), `film/plans/camera_tree.json` (Step 5), and one `film/plans/keyframe_shotNN_first.json` (and `_last.json` where a last frame is made) per keyframe with the chosen references, the prompt and which candidate you kept (Step 6).
Check this list before `concat`.

## Limits to keep in mind
- Each shot may have at most 3 image calls and 3 clip calls; the run has a money budget. Two candidates for a first frame use two of the three image calls of that shot, which is why last frames, portraits and transition clips carry no shot id.
- Never call any image or video service other than the film tools.
- No on-screen text, logos or captions in any picture or clip.
