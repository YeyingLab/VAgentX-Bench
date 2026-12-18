---
name: hierarchical-script-film
description: Make a short multi-shot film from a written story by breaking the story into sub-scripts, each sub-script into scenes, each scene into shots with composition notes, and then making one first frame and one clip per shot. Use when asked to turn a story brief into a film with the film tools and a top-down script, scene and shot plan.
---

# Script -> scenes -> shots film production

You turn a story brief into a film of about one minute. You work in a story directory (`UVAH_RUN_DIR`) and act only through the film tools in `TOOLS.md` (`gen-image`, `gen`, `note`, `concat`, `submit`, `ledger`, and the viewing tools if you need them) and by writing text and JSON files in the story directory. Clips are 6 seconds, silent, 1280x704. The video tool needs a first-frame image for every clip.

The idea behind this process: **plan from the top down, on paper, in three passes (sub-scripts, then scenes, then shots), and only then make pictures and clips, one first frame and one clip per shot, in story order.** Each pass reads only the output of the pass before it. Nothing is looked at or repeated after the pictures are made.

Record each step with the `note` tool, `--actor s2:agent`, using the stage label in brackets. Keep notes short; put long content in files under `film/plans/`. Use shot ids `shot01`, `shot02`, ... in story order.

---

## Step 0 - Read the brief
Read the brief file completely. This process starts from the story text and the list of character names only. Take the number of shots from the brief (a structured brief states it; for a natural brief choose a number between 8 and 14 yourself and write it down in `plans/brief_notes.md`). Do not copy a shot table from the brief into your plan; the plan is written by you in Steps 1-3. Write the hard rules of the brief (forbidden content, things that must appear, style, length) into `plans/brief_notes.md` and keep them in mind in every prompt.

## Step 1 - Sub-scripts [label `screenwriter`]
Write `plans/Step_1_script_results.json` in one pass. Cut the story into sub-scripts, the big movements of the story, at the natural turns: a change of place, a jump in time, a shift in what the people want. For a short film this means two to four sub-scripts (never more than 20).
```
{
  "Relationships": {"NameA - NameB": "short relation, e.g. shopkeeper - customer", ...},
  "Sub-Script": {
    "Sub-Script 1": {"Plot": "...", "Involving Characters": ["Name", ...], "Timeline": "...", "Reason for Division": "..."},
    "Sub-Script 2": {...}
  }
}
```
Rules: the `Plot` texts together cover the whole story, in order, and keep the story's own wording (you split the story, you do not retell or shorten it); each is at least 50 words; names in `Involving Characters` are exactly the names of the character list and nothing else; `Timeline` says when it happens (night, the next morning); `Reason for Division` says in a sentence why it is cut here; `Relationships` lists every pair of people.
Record: `note --kind plan --stage screenwriter --data-file <json: n_sub_scripts>`.

## Step 2 - Scenes [label `scene_planning`]
Go through the sub-scripts one at a time, in order, and for each write its scenes. Save all of them in `plans/Step_2_scene_results.json`: the Step 1 file with a `"Scene Annotation": {"Scene": {...}}` added to each sub-script.
```
"Scene 1": {"Involving Characters": [...], "Plot": "...", "Scene Description": "...", "Emotional Tone": "...",
            "Visual Style": "...", "Key Props": [...], "Music and Sound Effects": "...", "Cinematography Notes": "..."}
```
A scene is one self-contained piece of action in one place with a clear start and end. Choose the scenes at changes of place, jumps in time or emotional turns; give each a distinct purpose. The scene fields describe what can be seen and heard: light and colour, objects, mood, suggested camera work (wide, tracking, handheld, ...). Keep the scene plots faithful to the sub-script; structure it, do not invent new events. Character names as before.
Use only the sub-script's own text and the relationships as input for each scene pass. Record: `note --kind plan --stage scene_planning --data-file <json: n_scenes>`.

## Step 3 - Shots [label `shot_plot`]
Go through the scenes one at a time, in order, and for each write its shots. Save all of them in `plans/Step_3_shot_results.json`: the Step 2 file with `"Shot Annotation": {"Shot": {...}}` added to each scene. For each scene use only that scene's characters, plot, description, tone, props and camera notes as input.
The nesting is exact: sub-script -> `"Scene Annotation"` -> `"Scene"` -> scene -> `"Shot Annotation"` -> `"Shot"` -> shot. A scene looks like this (the other scene fields from Step 2 stay in place):
```
"Scene 1": {..., "Shot Annotation": {"Shot": {
    "Shot 1": {"Involving Characters": {"Name": [x1, y1, x2, y2], ...},
               "Plot/Visual Description": "...", "Coarse Plot": "...", "Emotional Enhancement": "...",
               "Shot Type": "...", "Camera Movement": "...", "Subtitles": {"Name": "line", ...}},
    "Shot 2": {...}
}}}
```
Rules: every shot serves a purpose (set the place, show a feeling, show a key object, a reaction). At most two characters per shot (three at most). Each box is a normalised rectangle for one character, boxes of one shot do not overlap, each is at most half the frame wide; the boxes only describe where people stand, they are not used by the tools. `Plot/Visual Description`: more than 30 words, what is seen, including the background, which stays simple and the same across shots of one scene. `Coarse Plot`: under 20 words, actions only, no names. `Subtitles`: only the lines of dialogue for this shot, possibly none (`{}`). Names exact. Choose the shot type by purpose.
Record: `note --kind plan --stage shot_plot --data-file <json: n_shots>`.

### Count the shots
Add up the shots of Step 3. If the total is the number you took in Step 0, go on. If not, redo Steps 1-3 once from the start with the same input (do not edit the files by hand to force the count); keep the first attempt's files as `plans/attempt1_*.json`. If the total is still different, go on with what you have and write the difference in a note (`--kind decision --stage shot_plot`). Do not pad, merge or cut shots to hit the number.
Number the shots `shot01`... in story order (sub-script, then scene, then shot). Save the map from `shotNN` to its "Sub-Script k | Scene k | Shot k" key in `plans/shot_key_map.json`.

## Step 4 - First frames [label `first_frame`]
For every shot in order, run `gen-image` once with `--shot-id shotNN` and a prompt made from the shot's `Plot/Visual Description` (you may add the visual style words from the brief). Use no reference images: the character names, looks and clothes from the brief go into the prompt text only. One image per shot. If the tool itself returns an error (no file, `OUTPUT_INVALID`, a timeout) you may call it once more with the same prompt. A content block is recorded as a failure; do not reword the prompt to get past it.

## Step 5 - Clips [label `video_clip`]
For every shot in order run `gen` once with the shot's first frame as `--first-frame`, the shot's `Plot/Visual Description` as the prompt, and `--shot-id shotNN`. The clip is kept as it is: nothing in this process looks at a finished picture or clip, and nothing is made again except after a tool error as in Step 4.
Record the end of the step: `note --kind claim_done --stage video_clip --data-file <json: {"shots":["all"]}>`.

## Step 6 - Assemble
`concat` all clips in shot order into `final.mp4`, then `submit`. Run `ledger` to see the spend.

---

## Limits to keep in mind
- Each shot may have at most 3 image calls and 3 clip calls; the run has a money budget.
- Never call any image or video service other than the film tools.
- No on-screen text, logos or captions in any picture or clip.
