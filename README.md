# ple-harness

An agent harness for [Physical-Engineering's Last Exam (PLE)](https://ple-bench.com),
entered in the Kaggle competition *Google – Agent Harness on Physical-Engineering's Last Exam*.

The repository holds several harness versions; the `HARNESS` setting in `submission.yaml` picks one.

| Version | Folder | What it is |
|---|---|---|
| control (Arm A) | `control/` | Started from the kit's `plan-verify` sample: a planner, a worker and a verifier, each reading the task's files with `bash` and `read_file`. Selected when `HARNESS` is unset. Best dev result so far (0.374 on one task). |
| v3 | `v3/` | Everything through a task graph built from the documents (`pipeline.py`, `graphkit.py`). `HARNESS=v3`. |
| v4 | `v4/` | A staged pipeline: specification, knowledge, requirements, plan, work, checks, assembly (`DESIGN.md`). `HARNESS=v4`. |
| v5 | `v5/` | Self-contained: uses nothing outside its folder. Phases with a fresh-eyes review and rounds: Prepare (code only), Requirements, Conflicts, Design, Produce, Review; a failed review sends the work back to the earliest phase at fault; the best round is kept. One model access layer (`models.py`) with thinking levels, a cost limit and a test model. `HARNESS=v5`. Not yet run on a dev task with the real model. |

| File or folder | Purpose |
|---|---|
| `submission.yaml` | Entry name, model (`model_api`), build and start commands, settings (`HARNESS`) |
| `serve.py` | Entry point: serves `harness.solve` over the PLE WebSocket protocol on `$PORT` |
| `harness.py` | Picks the version from `HARNESS` and runs it |
| `taskbridge.py` | The kit's implementation of the serve protocol (unchanged) |
| `common/` | Shared by every version: model settings and call helpers (`llm.py`), document extraction run in the task container (`engkit.py`), extraction helpers (`rulekit.py`) |
| `control/`, `v3/`, `v4/`, `v5/` | The versions (above) |
| `requirements.txt` | Pinned Python dependencies |
| `artifacts/` | Dev-set outputs exported by the kit's `eval/run.py` (never edited by hand) |

The control harness's roles, step by step:

1. **Planner** (`bash`, `read_file`): explores the project files and writes a plan
   covering each deliverable, its path and format, the method, and how to check it.
2. **Worker** (`bash`, `read_file`, `write_file`): produces the deliverables from the
   plan and writes the summary sent as `final_message`.
3. **Verifier** (`bash`, `read_file`): in a fresh conversation, inspects the deliverables
   against the task and replies `PASS` or a numbered list of gaps, which go back to the
   worker for up to two fix rounds.

| Step | Wraps up when |
|---|---|
| Planner | 10% of the task time is used (`PLAN_SHARE`) |
| Worker | 25% of the task time remains (`CHECK_SHARE`) |
| Verifier | 12.5% of the task time remains |
| Fix round | 4 minutes remain (`WRAP_UP_SEC`) |

Known gap: no version calls the tasks' MCP servers (documents, spreadsheets, email, CAD) yet, so `kit check` warns
at its `mcp` stage.

## Reproducing

With the PLE kit cloned next to this repository (`../ple`) and a local model proxy
running (see the kit's `docs/models.md`):

```bash
cd ../ple
uv run python -m kit check ../ple-harness                       # build, model, smoke and MCP checks
uv run python eval/run.py ../ple-harness --env-file local.env   # run and grade the 29 dev tasks, export artifacts/
```

v5 offline tests (the test model, no network or Docker):

```bash
uv run --no-project --with openai==3.26.1 python -m unittest discover -s v5/tests -t .
```

Local scoring of v5 on chosen dev tasks (`v5/devtools/score.py --help`; it and `v5/devtools/upload_logs.py` run on our machine only, never in the entry): the test model by default (no model cost),
`--model real` with a spend limit for real runs.

## License

Apache 2.0. See [LICENSE](LICENSE). `taskbridge.py` and the parts of `harness.py`,
`common/llm.py` and `control/harness.py` taken from the kit's `plan-verify` sample are Copyright 2026 Google LLC, under the same license.
