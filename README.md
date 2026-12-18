# VAgentX-Bench

A benchmark of agentic video-production harnesses: briefs, scoring units, judge cards, judge and gating code, and skills.

**Authors:** Chen Yuxi, Yingrui Wang, Yan Zhang, Yuecong Xu, Yeying Jin (see [NOTICE](NOTICE) for affiliations).

## Layout
| Path | Content |
|---|---|
| [`benchmark/`](benchmark/README.md) | briefs, reference images, scoring units, T3 repair cases |
| [`evaluation/`](evaluation/README.md) | judge package `eval_agent`, judge cards, schemas, tests |
| [`infrastructure/`](infrastructure/README.md) | tool bus with caps, access guard, brief loader, agent shim, Wan 2.6 backend |
| [`skills/`](skills/README.md) | three film-production skills (S1-S3) |

## Quick check (no judge call, no tokens)
Needs Python 3.10+, and `ffmpeg` and `ffprobe` on PATH. `VAX_WORKSPACE` must be an absolute folder **outside** this repository.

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
