# VAgentX: Unifying Video Agent Capabilities and Evaluation

A process-aware benchmark for video-generation agents: briefs, scoring units, judge cards,
judge and gating code, execution infrastructure, and reusable film-production skills.

**Authors:** Yuxi Chen, Yingrui Wang, Yan Zhang, Yuecong Xu, Yeying Jin
(see [NOTICE](NOTICE) for affiliations).

## Overview

Specialized video agents tell multi-shot stories through structured production workflows,
and general-purpose agent harnesses can now load such workflows as reusable skills.
Benchmarks that score only the final video cannot tell whether these mechanisms survive the
transfer, or what an agent does once generation goes wrong.

**VAgentX** is a process-aware benchmark built on **150 original task specifications** and on
repair cases derived from **30 base films**. It covers video generation, execution under
injected tool failures, and repair of defects the agent must find itself. Every agent uses the
same planning model and generation backend. A vision-language judge scores evidence-bound
propositions; missing evidence is reported as coverage rather than counted as failure, and
plans, prompts, and tool-call ledgers are scored separately from the delivered video.

![VAgentX execution and evaluation pipeline](assets/overview.png)

*Figure 1. How each system is run and evaluated: source agents are rebuilt as harness skills;
execution artifacts (final video, shot clips, plan, call ledger, trace, cost record) are collected
separately; an LLM judge and programmatic audit produce evidence-bound scores and process-aware
diagnosis.*

## Benchmark Construction & Task Settings

![Benchmark construction, task settings, evaluation dimensions, and statistics](assets/benchmark.png)

*Figure 2. (a) Draft–validate–review construction pipeline and the two brief formats. (b) The
three task settings and the scored dimensions. (c) Composition, brief length, capability tags, and
injected defects over the development specifications.*

| Setting | Input | Deliverable | What is scored |
|---|---|---|---|
| **T1 · Video Generation** | Natural or structured brief for an open-ended story | Multi-shot video | Content consistency, narrative coherence, compliance, perceptual quality; exposed plans and prompts |
| **T2 · Constrained Execution** | Capped shots, duration, calls, budget; audio required; injected tool faults with no warning | Compliant film under constraints | Planning within limits, deliverable compliance, recovery after real faults |
| **T3 · Defect Repair** | Existing video with injected defects; locations and types withheld | Repaired video preserving valid content | Defect awareness, localization, targeted fixes, preserved content, regressions |

| Specification set | Count | Use |
|---|---|---|
| General production tasks (U) | 100 | Open-ended production requirements |
| Capability-specific tasks (C) | 50 | On-screen text, dialogue, subject consistency, and other hard-to-trigger requirements |
| Development specifications reported | 135 | 92 general + 43 capability-specific |
| Sealed held-out set (T4) | 15 | Not touched by any reported result |
| Repair base films / injected defects | 30 / 58 | Wrong shot, color shift, missing shot, shot-order swap |

## Key Findings

- **Content quality barely separates multi-shot systems.** Under structured briefs, system
  identity explains at most 3.5% of per-film variance on the content axes among the multi-shot
  systems; these axes mainly set a quality floor rather than ranking agents.
- **No agent checks what it delivers in fault recovery.** In the Fault Recovery setting, a
  silently corrupted clip survives in 38–54% of the harness films we can verify; agents do not
  inspect the deliverable after generation.
- **Outcome-only repair benchmarks carry severe bias.** Previous outcome-based benchmarks focus
  only on defect-fix quality and do not evaluate diagnosis or cost-effectiveness, which the
  repair setting measures explicitly.
- **Skills keep part of the source agent, but do not yet beat a plain harness.** Three
  specialized mechanisms were rebuilt as harness skills and compared with their source agents and
  the skill-free harness; each skill retains part of its source's strengths, with differences
  depending on the mechanism.

Together, these results suggest that a video agent should be judged by **how it reaches its
film**, not only by the film it delivers.

## Layout

| Path | Content |
|---|---|
| [`benchmark/`](benchmark/README.md) | briefs, reference images, scoring units, T3 repair cases |
| [`evaluation/`](evaluation/README.md) | judge package `eval_agent`, judge cards, schemas, tests |
| [`infrastructure/`](infrastructure/README.md) | tool bus with caps, access guard, brief loader, agent shim, Wan 2.6 backend |
| [`skills/`](skills/README.md) | three film-production skills (S1-S3) |

## Quick check (no judge call, no tokens)

Needs Python 3.10+, and `ffmpeg` and `ffprobe` on PATH. `VAX_WORKSPACE` must be an absolute folder
**outside** this repository.

```bash
cd evaluation
pip install -r requirements.txt
export VAX_WORKSPACE="$HOME/vax_workspace"        # PowerShell: $env:VAX_WORKSPACE="$HOME\vax_workspace"
V=../benchmark/t3_cases/samples/U-ECO-12/film_with_injected_defects.mp4
python -m eval_agent.f1_judge prep demo_run $V ../benchmark/propositions/U-ECO-12/propositions_f1.json
```

This builds the judge sandbox (frames, cards, units) under the workspace.

## Status

- Checked: unit tests of the judge core, and the F1 sandbox preparation above.
- Not checked in this repository: preparation for the other axes, any live judge or generation call, and the infrastructure tests.
- Not yet provided: an end-to-end example for plugging in a new agent system, and a script that aggregates film scores into tables.
- F5 units cover 73 tasks.

## Not included

Run records, human labels, judge outputs, held-out tasks, third-party agent systems and their adapters.

## Canary

Evaluation-side files carry canary strings (`UVAH-CANARY-...`). Please keep them, and do not give `benchmark/propositions/` or
`benchmark/t3_cases/` to an agent under test.

## License

- Code, judge cards and prompts, schemas, skills: [Apache License 2.0](LICENSE).
- Benchmark data under `benchmark/`: [CC BY-NC 4.0](benchmark/LICENSE).

See [NOTICE](NOTICE) for generated media and third-party terms.
