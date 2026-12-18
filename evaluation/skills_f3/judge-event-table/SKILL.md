---
name: judge-event-table
description: F3 card - one shot-by-shot table that says which of the brief's events each shot depicts and whether anything extra (a central figure or a major event not in the brief) appears; coverage, order and extras are derived from it by the harness. DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F3 event table (DRAFT 0.2: adds `phase`)

The unit text carries the brief's ordered event list `[events=0:... | 1:... | ...]` and the cast list `[cast=...]`. One unit, one table.

## Step 1 - before looking
Copy the event list with its indices and the cast list (description, not names) into `note`.

## Step 2 - one part per shot, in time order (EVERY shot, none skipped)
For each shot write a part: `label` "shot N", `shots` [N],
- `observed`: one literal sentence of what the frames show (who does what, where);
- `event_label`: the index of the ONE event from the list that the shot mainly depicts; `"other"` if the shot shows a clearly readable major action that is not on the list; `null` if the shot is not readable (too dark, blurred, only a close-up without action);
- `extra_figure`: `true` if a large, central, person-like figure appears (in >= 2 frames of the shot) that fits none of the cast descriptions; `false` if every visible figure fits; `null` if figures cannot be read;
- `phase` (only when the unit text carries `[cues=0:... | 1:... | ...]`, and only when `event_label` is an integer): how far the event has gone in THIS shot, judged against the cue of that event (the visible end state): `completed` if the cue is clearly visible in this shot; `begins` if the event is just starting; `in_progress` if it is under way but the cue is not (yet) visible; `null` if you cannot tell. A cue that is only suggested or blurred is NOT `completed` (strictness rule).
- `evidence`: the frame ids you used (>= 1 for every non-null label).
If a shot shows two events one after the other, write two parts for that shot (earlier frames first). A shot that shows an event only partly or vaguely is `null` (strictness rule), not the event.

## What the harness derives (do not decide it yourself)
- `event_covered` for event k: holds if some shot has label k; not_holds if no shot has label k AND every shot has a non-null label (absence certified); otherwise unclear;
- `order_forward`: consecutive labelled parts (ignoring `other` and `null`) never go back to a smaller index;
- `no_extra_event`: per shot, holds if the label is an event index, not_holds if `other`, unclear if `null`;
- `no_extra_cast`: per shot, holds if `extra_figure` is false, not_holds if true, unclear if null.

## Failure modes
a briefed event never shown, events in the wrong order, a shot spent on an event the brief does not contain, an extra character, long stretches that depict nothing from the list.

## v0.1.1 note
`event_label` must be an INTEGER index from the list, the string "other", or null; `extra_figure` must be true, false or null (not a word). Every non-null label needs frame ids in `evidence`.


## v0.2 note
`phase` must be one of the strings "begins", "in_progress", "completed" or null. The harness derives F4.2 `shown` (= coverage) and `completed` (some part of event k has phase `completed`) from the table; write no verdicts for them.
