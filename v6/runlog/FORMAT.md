# Run log format, version 4 (PRD-9 Run log contract)

The one log format every harness writes and the run log viewer reads. It lives inside the harness (v6/runlog/),
because the competition image keeps only the entry folder: the harness imports the writer (`writer.py`); the viewer,
a dev tool, imports the reader (`reader.py`) from here.

## The file

- One file per run, `<run_id>.runlog.jsonl`; one JSON record per line, appended as the run goes, so a run cut short
  still leaves a readable file (missing only `run_end`).
- Every record has `record` (its type, below), `run_id` (a GUID made at the start) and `format_version`.

## Records

| record | when | fields (entity class) |
|---|---|---|
| `run_start` | first line | `RunStart` |
| `message` | each distinct message, once (dev runs only) | `MessageEntry` |
| `tools` | each distinct tool list, once (dev runs only) | `ToolListEntry` |
| `context_build` | every request built | `ContextBuild` |
| `model_call` | every call to the model | `ModelCall` |
| `tool_call` | every tool call | `ToolCall` |
| `plan` | after the plan step, after a send-back or a re-plan, at the end of pass 1 and of each round's work, at the run's end | `PlanRecord` |
| `solve` | every `solve` call (PRD-10, with V6_COMPUTE on) | `SolveRecord` |
| `budget` | budgets set (run start), pass 1 start and end, each improvement round's start, final assembly, the code fallback | `BudgetRecord` |
| `run_end` | last line written by the harness | `RunEnd` |
| `graded` | appended by the local scoring tool after grading | `Graded` |

The fields of each are in `runlog/entities/`, one class per file, with a comment per field.

## Rules

- **Messages in the chat format the harness sends,** so a logged request can be replayed as is. A request lists the
  ids of the messages it used; `request_sha256` is the SHA-256 of `json.dumps(messages)` (Python defaults) of the
  exact list sent, so the rebuilt request can be checked character for character.
- **Standard names** from the OpenTelemetry conventions for AI model calls where one exists:
  `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`. The others are this format's own.
- **Tool lists** are stored once each (`tools`), like messages, so a logged request can be replayed with the exact
  tools it offered.
- **Purpose labels** in a submission are made by the harness from the role and step number (`loop step 12`), never
  model-written text, which can contain task content. Dev runs may use any label.
- **After a platform cancel** the task bridge refuses file writes, so a `run_end` that can't be written is sent as a
  progress message starting `runlog run_end `; the local scoring tool appends it to the log (D-69).
- **Totals** in `run_end` are the sums of the `model_call` records the writer wrote, so they always agree.
- **Content only in dev runs.** Requests, replies, messages, tool inputs and tool results are written only when the
  content switch is on. In a submission only the numbers are written, and the switch cannot be turned on (it is a
  file that git ignores, so a committed entry never has it).
- **The plan** is written as `plan` records: the check's result and counts always; the approach, the problems and the
  items (every field) only in dev runs, since plan text is model content.
- **Stretches.** Each `model_call` names its stretch: `step_kind` (plan, work, review, fix, resolve, final assembly),
  `plan_item` and `round`; these are ids and numbers, so they are written in submissions too.
- **Budget** (PRD-13). Each `model_call` gives `pass_name` (draft, round N, final assembly), `item_calls_left`,
  `pass1_usd_left`, `usd_left` and `minutes_left`; plan items give `pass_name`, `cap`, `calls_used` and `gap`. A
  `budget` record marks each turning point; for a round it lists the ranked gaps and the items chosen. In a
  submission a budget record keeps numbers, gap kinds and item ids only.
- **Copies next to the log, dev runs only:** `<run_id>.memory.db`, `.state.json`, `.summary.md`, and the scripts'
  folder from the task's container as `<run_id>.work/` (files over 20 MB, or past 200 MB in all, are listed in
  `<run_id>.work/LEFT_OUT.txt` instead).
- **Versions.** Version 1 is the earlier v6 trace (`*.trace.jsonl`, written by v6/call_trace.py); the reader still
  opens it. Version 3 adds the `plan` record and the stretch fields; version 4 the `budget` record and the budget
  fields. A new version only adds fields or records.
