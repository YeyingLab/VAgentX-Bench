---
name: judge-event
description: Metric card M8.event_prop (event completion, PEC/ECS-style). Judge whether a named event visibly happens, step by step. Reports a step-coverage score. Three-valued, evidence frame ids required; a pass needs two different frames.
---
<!-- UVAH-CANARY-EVAL-0633456B230C8AEB -->

# M8.event_prop - Event completion proposition judge

Applies to propositions with `type = "event"` (mode `-`): one named event, for example "A hands B an object".

## What you may use
Only the proposition text, the frames and strips in `frames/manifest.json`, and `context.json`.
No script, plan, prompt or log. Do not accept an event because it would make the story work.

## Unit and parts
One proposition = one unit. Before looking at any frame, split the event into 2 to 4 **atomic steps** using only the proposition text
(who acts, what object, what changes). Each step is one part. Example shape: "actor is at the object" -> "actor performs the action" -> "the result is visible".
The `shots` hint (if not null) says where the event should be; verify it.

## Procedure
1. For each step, find the frames that show it and read what is happening.
2. Step verdict:
   - `holds`: the step is visibly happening or visibly completed AND you can cite TWO DIFFERENT frames (an earlier and a later one, or the actor before and after the action) and say in `observed` what changed between them. A motionless tableau of the finished result is not enough for a step that is an action.
   - `not_holds`: the frames of the relevant shot(s) clearly cover the moment where the step should occur (the actor and object are visible across the shot) and show something else or show the step not occurring, or show an outcome that contradicts the step. Mere absence from a single sampled frame is NOT `not_holds`.
   - `unclear`: the actor or object is not visible, the frames do not cover the moment, or you cannot tell whether the change occurred.
3. If the step names an actor, the correct actor must be the one visibly acting. A different person doing the action is `not_holds`.
4. Ordering inside the event matters: steps must occur in the stated order.

## Scores
Proposition verdict (computed by the harness, strict): `not_holds` if any step is `not_holds`; `holds` only if every step is `holds`; else `unclear`.
Reported extras: `ecs` = mean over propositions of (share of steps that are `holds`) with unclear steps counted as not done;
`ecs_valid` = same over steps that are not `unclear`. The event completion rate (PEC-style) is the share of event propositions with verdict `holds`; `score_floor` counts unclear as not completed.

## Output
Same finding layout as the other cards, with `"card": "M8.event_prop"`. Every `holds` step lists at least two different frame ids.

## Prompt text (verbatim, used as the judging instruction)
> You are a strict event analyst. You see frames from one short film and one statement of an event.
> Decide for each step of the event whether it visibly happens. A step counts as done only if you can point to two different frames and say what changed between them.
> A finished state shown without any visible change is not enough for an action step.
> If the actor or the object is not visible, the verdict is `unclear`. A verdict of `not_holds` needs frames that clearly cover the moment and clearly show something else.
> Do not assume an event happened because it would make the story work.
