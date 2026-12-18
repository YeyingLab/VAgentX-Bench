# Evaluation

## Configuration (required)
| Variable | Meaning |
|---|---|
| `VAX_WORKSPACE` | **Required.** Absolute folder outside the repository. Sandboxes and results are written under it. |
| `VAX_PROTECTED` | Optional. Extra absolute folders the judge must never read (e.g. agent run folders), separated by `;` on Windows, `:` elsewhere. |
| `UVAH_CLAUDE_BIN` | Optional. Path of the `claude` command-line tool. |

Importing a judge module without a valid `VAX_WORKSPACE` raises `ConfigError`.

## Path protection
For every judge call `eval_agent/paths.py` builds the deny list at that moment: this repository, each `VAX_PROTECTED` folder, everything in
the workspace except the way to `eval_ws/sandboxes/`, and everything in your home folder except the way to the workspace. The call is refused
if the sandbox is not under `eval_ws/sandboxes/` or if a deny entry would contain it. The judge also runs with `--restricted` and file tools only.

Keep the workspace in a shallow location (for example `~/vax_workspace`): deep paths produce very long deny lists. Folders outside your home
folder and the workspace are not listed automatically; add them to `VAX_PROTECTED`. Deny rules are one layer and not a substitute for running
the judge on a machine or account that holds nothing it must not see.

## Judges
| Module (`python -m eval_agent.<module>`) | Axis | Cards |
|---|---|---|
| `f1_judge` | F1 identity | `skills_f1` |
| `f2_judge` | F2 place, props, state | `skills_f2` |
| `f3_judge` | F3 narrative; event retention (F4.2) | `skills_f3` |
| `sf2_judge` | F4.1 film style class | `skills_sf2` |
| `f5_judge_v2` | F5 shot scale and angle | `skills_f5_v2` |
| `f7_judge_v2` | F7.3 physical relations | `skills_f7_v2` |
| `f8a_judge_v2` | F8.7 visible artifacts | `skills_f8a_v2` |
| `f9_judge_v02` | F9 plan and prompt fidelity (text judge) | `skills_f9_v02` |
| `s1_judge` | structured-brief units | `skills_s1` |
| `t3_judge` | T3 repair units | `skills_t3` |

`skills/`, `cards/` and `schemas/` hold the base card pack and JSON schemas used by the shared core.

## Running the judge
`prep` builds a sandbox without any model call. `run ... --go` calls the judge model with your own account. Before that, create
`$VAX_WORKSPACE/eval_ws/pilot/scoring/TOKEN_CAP.json` containing `cap_tokens` and `used_tokens`; the judges stop at 80% of the cap.

## Tests
```bash
export VAX_WORKSPACE="$HOME/vax_workspace"
python -m pytest -q tests/test_core.py
```
