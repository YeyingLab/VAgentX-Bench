# Benchmark data

License: [CC BY-NC 4.0](LICENSE).

| Path | Content |
|---|---|
| `briefs/` | 135 development-set tasks: natural and structured briefs, constraints, deliverables, `task_index.csv` |
| `reference_images/` | six reference images for five tasks, with prompts and digests |
| `propositions/<task>/` | scoring units: `propositions_f1`-`f4` (135 tasks), `f5` (73), `f6` (92), `f7` and `s1` (110), `t3` (30) |
| `propositions/propositions_sf2.json` | film style-class units |
| `t3_cases/` | T3 repair cases: defect lists for 30 tasks, three complete samples with videos |

Evaluation-side material: `propositions/` and `t3_cases/` contain scoring units and injected-defect specifications. Keep them out of reach
of any agent under test; agents receive only the files of their task under `briefs/` (and, in T3, the film and defect list).
