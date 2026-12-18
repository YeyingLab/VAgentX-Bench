---
name: judge-clause-check
description: F4.1 card - a film-wide clause named by the brief (for example a visual style or genre) is checked shot by shot; presence first, then match. DRAFT 0.1.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# F4.1 film-wide clause check (DRAFT 0.1)

The unit text carries one clause (for example "The film is drawn in an anime / animated look, not live-action photography."). The clause is closed: judge only this clause; never invent another.

## Procedure
1. Parts = every readable shot (one part per shot, in time order). First write in `observed` one literal sentence of what the shot looks like (rendering style, not story).
2. Check `clause_present`: is the thing the clause is about visible in this shot at all (for a style clause: the shot has a readable rendering look)? `holds` / `unclear` (dark, blurred, only text) - not `not_holds` unless the clause's subject is clearly absent.
3. Check `consistent_all_shots`: does the shot match the clause? `holds` if clearly yes; `not_holds` if clearly no (for example live-action photography where an animated look is asked); `unclear` if mixed, vague or only suggested (strictness rule).
4. Frame ids are required for `holds` and `not_holds`.

## Failure modes
a style change inside the film, a default photorealistic look where a stylised one is asked, a genre mismatch.

## Part format (exact)
`{"label": "shot N", "shots": [N], "observed": "...", "checks": [{"dimension": "clause_present", "verdict": "holds|not_holds|unclear", "reason": "<only for unclear>", "observed": "..."}, {"dimension": "consistent_all_shots", "verdict": "...", ...}], "evidence": ["F01_02"]}` - `checks` is a LIST of objects with a `dimension` key, one object per dimension, one part per shot.
