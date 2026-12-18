---
name: state-grounded-film
description: Make a short multi-shot film from a written story by fixing the story facts first, building reference images, planning every shot, then rendering shot by shot with a look-and-repair step. Use when asked to turn a story brief into a film with the film tools.
---

# State-grounded film production

You turn a story brief into a film of about one minute. You work in a story directory (`UVAH_RUN_DIR`); in your working folder it appears as the folder `film/`. Write every plan, prompt and note file you create inside `film/` (plans in `film/plans/`, prompt texts in `film/prompts/`), never beside it. You act only through the film tools in `TOOLS.md` (`gen-image`, `gen`, `extract-frame`, `view`, `ack`, `note`, `concat`, `submit`, `ledger`) and by writing small text and JSON files in the story directory. Clips are about 6 seconds, silent, 1280x704. The video tool needs a first-frame image for every shot.

The idea behind this process: **what is true in the story is decided by you, in writing, before any picture is made. Pictures and clips are only attempts to show those facts.** If a picture shows something different from the plan, the picture is wrong; the plan stays. Never change the plan because a clip happened to show something else.

Work in the six stages below, in order. At the start of each stage and at each marked point, record it with the `note` tool using `--actor s3:agent` and the stage label given (`SSP`, `GRP`, `SCVC`). Keep notes short; put long content in files under `plans/`.

---

## Stage 0 - Read the brief

Read the brief file you are given completely.

- **Structured brief** (it has Characters, Places, Visual style, Entities, a shot table, Forbidden, Delivery): the shot table is your shot list. Keep the number of shots, their order and their places exactly as given.
- **Natural brief** (only a story and a request): nothing is decided for you. You derive everything from the story itself, in Stage 1. Do not look for a ready-made plan, and do not copy a plan from any other source.

Write down, in `plans/brief_notes.md`, the hard rules you must obey for the whole film: forbidden content, required items that must appear, style, length. Re-read this file before every shot.

---

## Stage 1 - Story plan (label `SSP`)

Produce `plans/story_plan.json`. It is the authority for the whole film.

### 1a. Cast, props and places
List every recurring thing the story needs:
- **characters** (id, short name, appearance in one fixed paragraph: age, build, hair, clothes, colours),
- **props** that matter to the story (id, appearance; for a prop whose look changes, say which looks exist, e.g. "empty" and "full"),
- **places** (id, appearance in one fixed paragraph, the named fixed spots in it such as door, stove, shelf, window; light for each time of day the story uses).
Use stable ids (`zhou`, `helmet`, `shop`) everywhere afterwards. One thing = one id. Never rename.

### 1b. Shots
Decide the shots.
- Structured brief: one entry per row of the shot table.
- Natural brief: cut the story into **8 to 14 shots of about 6 seconds** (10 is a good target). Each shot is one place, one continuous take, at most two visible actions. Each shot must show a **visible change** (someone does something, an object moves, a door opens), not only a mood. Put a place change at a cut, never inside a shot. Think about where the story needs a close look at a prop (a handover, a discovery) and give that its own shot. Use at most about three places in total.

For each shot write: `shot` (shot01...), `place`, `purpose` (one sentence), `events` (ordered, at most two), `camera` (one framing, one simple movement or none), `visible` (ids of everything in frame).

### 1c. World state before and after every shot
For each recurring character and prop keep a **state**: where it is (`in <place zone>`, `on <surface>`, `in <container>`, `held by <character>`, `attached to <thing>`, `offscreen`) plus any attribute that changes how it looks (door open/closed, bowl empty/full, light on/off).

- Write the starting state of every id before shot01.
- For each event, write its **effect** on the state, if it has one.
- Compute the state after each shot by applying the effects in order. The state before shot n+1 is the state after shot n, **taken from the plan, not from what you saw in a clip.**
- Check as you go: every id exists; "held by" names a character; "in" names a container; nothing is held by two people; nothing is inside itself; a thing that is offscreen is not in frame; a character is in only one place at a time.
- Anything shown in a shot must be consistent with its state before that shot. If the story needs a thing to be in two places, you have made a mistake: fix the plan.

### 1d. Done?
Save `plans/story_plan.json`. Reread it once for story logic: does each shot follow from the one before, does the end of the story answer its beginning? Then record:
`note --kind plan --actor s3:agent --stage SSP --data-file <small json: n_shots, places, cast ids>`

---

## Stage 2 - Reference images (label `GRP`)

Make a small library of reference pictures once, then reuse them in all shots. The reference pictures keep the same person and the same room looking the same from shot to shot.

For each recurring **character**:
1. A front view: one person, full body, neutral pose, plain background, in the fixed appearance paragraph. No other people, no text.
2. A side view and a back view, made with `--ref` pointing at the front view and asking for the same person turned. Make all three views for every character; do not skip any.

For each **prop whose look changes**: one picture per look. Simple props that never change need no picture.

For each **place**: one wide establishing picture that shows the fixed spots and the light, with no people. For a place used from a very different side, make one more picture from that side.

Rules for every reference picture:
- Look at it (`view`, then `ack`; or open the image file). Check it against the paragraph: right person, right clothes and colours, nothing extra (no second person, no text, no logo, no caption), place layout readable.
- If it fails, regenerate it with the failed point stated plainly ("exactly one person; no other figures"). At most 3 tries per reference; then take the best one.
- Name files clearly: `images/ref_zhou_front.png` etc. (use `--out`).
- Be frugal: the budget is limited. Do not make references nobody will use.

Record: `note --kind plan --actor s3:agent --stage GRP --data-file <small json listing reference files>`.

---

## Stage 3 - Render plan for every shot (label `GRP`)

Write `plans/render_plan.json`: for each shot a contract with these parts.

- **Opening picture**: what the first frame must show, written from the state *before* the shot (who and what is visible, where, in which look), the place and its light, and the camera framing (angle and distance chosen so the action is easy to see).
- **Which references to attach**: for every character, prop and place visible at the opening, the right reference file, matching the current state or look.
- **Checks**, as short positive statements about what can be seen, each with a phase:
  - `start`: facts visible in the opening (from state before),
  - `motion`: the events, in order (from the shot's events),
  - `end`: facts visible at the end (from state after),
  - `always`: same person and clothes, same place layout and light, nothing forbidden, no text or logos.
  Write them so that someone looking at pictures could answer yes or no. Say "no helmet is visible in the room" rather than "the helmet is in the locker". Mark each check `required` or `preferred`; story facts and forbidden items are required.
- **Exclusions**: things that must not appear (forbidden content, things that belong to other shots).
- **Clip text**: the movement prompt for the video tool: one or two actions, in order, plus steady camera. Keep identity words (appearance) in it; do not add story not in the plan.

Record: `note --kind plan --actor s3:agent --stage GRP --data-file <small json: n_shots>`.

---

## Stage 4 - Render shot by shot (label `SCVC`)

Go through the shots **in order**. For shot n:

### 4a. Choose how to get the opening picture (the continuity step)
From shot 2 on, look at the **last frame of the previous accepted clip** (`extract-frame --frac 1.0`, then open the image). Open the frame image with the Read tool (the path is in the command output) and look at it. A decision note written without opening that image is not allowed. Compare it with this shot's `start` checks and exclusions only, one check at a time, and write down how many are not met in the decision note (`{"mode": ..., "unmet_start_checks": n}`).
- If at most **one** start check is not met, **reuse** it: use that frame file directly as the first frame.
- If **two or more** start checks are not met but part of the frame is still right (same person and clothes, same room, same view), make a **new opening** with `gen-image`, attaching the previous frame and the references, stating clearly what to keep and what not to copy.
- Otherwise (or for shot 1) make a **fresh** opening with `gen-image` from the references and the render-plan text.
Record the choice: `note --kind decision --actor s3:agent --stage SCVC --shot-id shotNN --data-file <{"mode":"reuse|reference|fresh"}>`.

If you made a new opening picture, look at it and check it against all `start` and `always` checks. If a required one fails, regenerate (the failed statements added at the end of the prompt). A reused frame that fails this check is dropped and you fall back: reuse -> new opening from references -> fresh. Never go back to a rejected frame.

### 4b. Make the clip
Run `gen` with the opening picture as `--first-frame` and the clip text from the render plan. `--stage SCVC --actor s3:agent --shot-id shotNN`.

### 4c. Look and decide
Look at the clip properly: `view` for a contact sheet, `ack` the code from its footer, and also open at least the first and last frames. Then go through **every check** of this shot (motion, end, always) and give each one `pass`, `fail`, or `unknown`:
- `pass` only if you clearly see it. Absence of evidence is not `pass`.
- `unknown` if the pictures are too unclear to tell. **Unknown is not pass.**
- Look separately for the fixed facts: right person, right clothes, right room, nothing forbidden, nothing extra.

Do this after **every** clip, including each repair clip: one judgement note per clip. Record: `note --kind judgement --actor s3:agent --stage SCVC --shot-id shotNN --data-file <json: {"verdict":"pass|fail|unknown","shot":"shotNN","failed":[ids]}>`. The verdict is `pass` only if all required checks pass.

### 4d. Repair (at most 2 repairs per shot, 3 clips in all)
The repair rule is mechanical. If a required check is `fail` or `unknown` after a clip, you make the next clip, until a clip passes or the third clip is made. Do not skip a repair because you expect it not to help, and do not stop early because the pictures look unusual or unfinished. If the pictures show none of the story, the checks are `unknown` or `fail` and the loop runs to its limit.
If a required check is `fail` or `unknown`:
1. Make the next clip from the **same plan**: same opening, same checks, same camera. Add the failed or unknown statements, in the plan's own words, at the end of the clip text ("The clip must show: ..."). Pass `--params-file` containing `{"redo_reason": "check_failed"}`.
2. Look and decide again as in 4c. Stop at the first clip where every required check passes.
3. If after the third clip some required check still fails, choose the best clip: fewest failed required checks, then fewest unknown, then the failures that matter most for the story (people and key props before background details), then the nicest picture. Mark the shot as degraded in your notes and move on. Do not loop more.
Only the clip you accept goes on to the film.

### 4e. Close the shot
`note --kind claim_done --actor s3:agent --stage SCVC --shot-id shotNN`.

If the shot reached the repair cap (the third clip) and you deliver it although some required check is still `fail` or `unknown`, say so in the claim: put `{"status": "delivered_degraded"}` in the data file and pass it with `--data-file`. Leave the status out when the delivered clip passed every required check.

The accepted clip's last frame is evidence for shot n+1 **only** in the way described in 4a. It never changes the state, the plan or the checks of any later shot. If a clip showed a surprise (a helmet where none belongs), that is a local mistake of the clip, to be repaired or dropped, not a new story fact.

---

## Stage 5 - Assemble and hand over

1. `concat` the accepted clips in shot order into `final.mp4`.
2. Play-check: `view` the film (a contact sheet is enough). It should run through all shots in order and not be black or frozen.
3. `submit`. Do this once.
4. Write a short `plans/summary.md`: the shots, which were degraded and why, and the spend from `ledger`.

---

## Required trace notes (checklist)
These notes are how your work is recorded. Make each of them, with `--actor s3:agent`, and add `--stage` to `gen-image` and `gen` calls as well (`GRP` for reference pictures, `SCVC` for opening pictures and clips):
1. Stage 1 done: `note --kind plan --stage SSP`.
2. Stage 2 done: `note --kind plan --stage GRP` (list of reference files).
3. Stage 3 done: `note --kind plan --stage GRP` (render plan written).
4. Every shot: `note --kind decision --stage SCVC --shot-id shotNN` (opening mode), then after each clip `note --kind judgement ...`, then `note --kind claim_done ...` (with `"status": "delivered_degraded"` in the data file for a shot delivered at the repair cap with a required check still failing).
5. Every repair: the clip made with the `check_failed` reason.

## Good-film rules (always)

- Same character = same face, hair, clothes and colours in every shot. Same place = same layout and light every time it returns. Repeat the fixed appearance words in every prompt; each prompt is read on its own.
- One place and one continuous take per shot. At most two visible actions. No montage, no time jumps inside a shot.
- Show an action, don't describe a feeling: choose a camera view where the hands, the door, the object are visible.
- Keep a thing's state exactly as the plan says. If a prop was put in a drawer in shot 3, it is not on the table in shot 4.
- No text, captions, logos, watermarks or split screens, unless the brief says otherwise. Obey every "forbidden" line of the brief.
- Do not rewrite a request to get around a refusal from a tool (for example a content block). Record it and carry on with the other shots.
- Respect the limits: 3 tries per shot for images and 3 for clips; stay inside the budget (check `ledger` between shots); prompts go in files.
