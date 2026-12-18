---
name: judge-must-forbid
description: STRUCT1 card - listed entities must appear somewhere in the film; listed items must not appear anywhere. DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# Must-appear and forbidden items (DRAFT 0.1)

Units: `must_appear` (checks `shown_1`, `shown_2`, ...; the unit text lists the entities in the same order) and `forbidden` (checks `absent_1`, `absent_2`, ...; the text lists the items in the same order). One part, label `film`. Each check is judged separately.

## Procedure
1. Go through all shots (strips first, then the frames where the item is likely). For each listed entity or item write in `observed` where you saw it (frame id), or that you looked at every shot and did not see it.
2. `shown_i`: `holds` if the entity is clearly visible in at least one frame (cite the frame); `not_holds` only if you examined every shot's strip and clearly see it nowhere; `unclear` if it may be present but is too small or ambiguous to say.
3. `absent_i`: `holds` if after examining every shot you see none of the item; `not_holds` if you see it in any frame (cite it); `unclear` if you cannot examine a shot well enough (dark, blurred) for an item that would be small (a logo, a watermark).
   - on-screen text, subtitles, captions or credits: readable text overlaid on the picture as a caption or title counts as present; signs, labels and screens that are part of the scene do not.
   - logos, brand marks or watermarks: a brand mark added to the picture, or a recognisable brand logo on a product, counts as present.
   - split screen or picture-in-picture, more than one location inside a single shot: look for frames that are divided or show two settings in one shot.
   - camera crew, microphones or lighting rigs in frame, characters addressing the camera directly: look for crew, a boom microphone, a light stand, or a figure looking into the lens and speaking.
4. Judge the film as shown; do not use the brief's story to guess what must be there.

## Failure modes
a required entity missing, a caption or watermark added by the generator, split-screen output, crew in frame.
