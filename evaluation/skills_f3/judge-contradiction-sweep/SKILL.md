---
name: judge-contradiction-sweep
description: F3.3 card - for every adjacent pair of shots, is a story fact established in the earlier shot contradicted in the later one (who is present, what has happened, what time it is in the story)? Deduplicated against F1/F2 by the harness. DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F3.3 contradiction sweep (DRAFT 0.1)

Unit text lists the story facts to watch: `[facts=<fact 1> | <fact 2> | ...]`, written from the brief (for example "it has stopped raining at the end", "Mara has the flowers after Jules hands them over", "Ada has read the envelope before she smiles").

## Procedure
1. Parts = every adjacent pair of shots (`label` "shot N|N+1", `shots` [N, N+1]).
2. For each pair write what the earlier shot establishes about the listed facts (only what is clearly visible), then what the later shot shows about them.
3. Verdict per pair, one check `no_contradiction`:
   - `holds`: no listed fact is contradicted (including: nothing relevant visible in either shot is NOT enough for `holds`; then `unclear`);
   - `not_holds`: a listed fact established earlier is clearly contradicted later without a story reason (the rain is falling again; Jules holds the flowers again after the hand-over; the letter is unread again);
   - `unclear`: the facts are not readable on one side.
   Name the fact and both frame ids in `observed`.
4. Facts that are only about a character's appearance (clothes, hair) or a place's look or an object's look are not in the facts list; if you see such a change anyway, add it to `note` as `also_seen` (the harness does not score it here: F1 / F2 own it).

## Failure modes
a resolved event is undone, an effect shown before its cause, a character present who has left, a fact of the story reversed between shots.
