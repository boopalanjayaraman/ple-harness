# ple-harness

An agent harness for [Physical-Engineering's Last Exam (PLE)](https://ple-bench.com),
entered in the Kaggle competition *Google – Agent Harness on Physical-Engineering's Last Exam*.

Started from the `plan-verify` sample in the
[PLE competition kit](https://github.com/google-research/ple). Each task runs three
roles in separate conversations:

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

Known gap in this starting point: it does not yet call the tasks' MCP servers
(documents, spreadsheets, email, CAD), so `kit check` warns at its `mcp` stage.

| File | Purpose |
|---|---|
| `submission.yaml` | Entry name, model (`model_api`), build and start commands |
| `serve.py` | Entry point: serves `harness.solve` over the PLE WebSocket protocol on `$PORT` |
| `harness.py` | The agent: roles, prompts, tools, model calls, retries, and time budgeting |
| `taskbridge.py` | The kit's implementation of the serve protocol (unchanged) |
| `requirements.txt` | Pinned Python dependencies |
| `artifacts/` | Dev-set outputs exported by the kit's `eval/run.py` (never edited by hand) |

## Reproducing

With the PLE kit cloned next to this repository (`../ple`) and a local model proxy
running (see the kit's `docs/models.md`):

```bash
cd ../ple
uv run python -m kit check ../ple-harness                       # build, model, smoke and MCP checks
uv run python eval/run.py ../ple-harness --env-file local.env   # run and grade the 29 dev tasks, export artifacts/
```

## License

Apache 2.0. See [LICENSE](LICENSE). `taskbridge.py` and the parts of `harness.py`
taken from the kit's `plan-verify` sample are Copyright 2026 Google LLC, under the same license.
