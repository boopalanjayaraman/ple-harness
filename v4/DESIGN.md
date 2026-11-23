# Harness v4: design

v4 is a fixed sequence of stages. Each stage is one class in `stages/`. Stages talk to each other only through the
records in `records.py`. A stage's inside can be corrected or replaced without touching the others, as long as it
takes the same records in and gives the same record out.

## 1. The pipeline

```
 task container ──extract──▶ documents, text, sheet rows, drawing objects
                                   │
 1 SpecStage        model + check  ▼  TaskSpec          what must be delivered
 2 KnowledgeStage   code + model + check ─▶ KnowledgeBase   what the documents say
 3 LedgerStage      code           ─▶ RequirementLedger (open)   which rules bind which item
 4 PlanStage        model + check  ─▶ Plan              who does what
 3 LedgerStage      code           ─▶ ledger entries assigned to packages
 5 WorkStage        model          ─▶ DesignStore (+ ledger answers)   the design itself
 6 CheckStage       code           ─▶ CheckReport       what is still wrong, and whose
 5 WorkStage        model          ─▶ fixes, each to the package that owns the failure (≤ 2 rounds)
 7 AssemblyStage    code           ─▶ the deliverable files (built from DesignStore + ledger)
```

Infrastructure used by all stages:
- `model.py` (`ModelClient`): every model call, with retries, stall resend, usage, and a context memory that keeps
  each call under the token cap, calibrated to real prompt tokens. Each stored text keeps one id, and results the
  model fetched back are stubbed only after everything else (stubbing them again only makes it fetch them again).
- `workspace.py` (`Workspace`): the task container. It runs extraction and the model's code, which reaches data only
  through the `kb` module, never the task's folders.
- `stages/base.py` (`Context`, `Stage`): the log (written as it goes in dev runs), saved records, time shares, and
  the guidelines.

- `retrieval.py` (`Retriever`): **the retrieval layer.** Every lookup of context for a model call goes through it:
  - the planner's project overview and rule families;
  - a work package's rule index and data index;
  - the work package's `find` and `get` tools.

  `KeywordRetriever` ranks by shared words. Another implementation, for example a `GraphRetriever` that follows links
  rule → thing → item, only needs the same six methods (`overview`, `families`, `rules_for`, `data_for`, `find`,
  `get`). It's selected with `V4_RETRIEVER`, and no stage changes.
- `compare.py`: compares retrievers on the same saved records, with no model calls:
  `python -m v4.compare <records folder> keyword <other>`. For every work package it shows each retriever's indexes
  side by side, their overlap, and how many of the package's own requirements each index contains.

The guidelines the model follows are plain text in `guidelines/` (`spec.md`, `rules.md`, `planner.md`,
`reviewer.md`, `worker.md`). Change them without touching code.

## 2. The records

There are three different things here, and they look different:
- the **knowledge base** says what the *documents* say. It's input; nobody changes it after stage 2.
- the **ledger** links a rule to the *items* it binds, and records how it was *answered*. It becomes the register.
- the **design store** is what *we design*: the rows and text of the deliverables. The files are built from it.

**TaskSpec** (stage 1): what must be delivered.
```json
{"title": "Conveyance study", "output_dir": "/filesystem/.../output",
 "items": [{"id": "C01", "description": "SS-1 to MB-1 switchgear A"}],
 "deliverables": [
  {"name": "conveyance_study.xlsx", "kind": "xlsx", "path": ".../output/conveyance_study.xlsx",
   "parts": [{"name": "Segments", "kind": "table", "per_item": true,
              "columns": [{"name": "item_id", "per_item": true},
                          {"name": "route", "fmt": "polyline x1,y1; x2,y2; ..."},
                          {"name": "reinforced", "allowed": ["Y", "N"]}]},
             {"name": "Register", "harness_written": true, "columns": [...]}]},
  {"name": "submission.zip", "kind": "zip", "contains": ["conveyance_study.xlsx", "conveyance_study_report.md"]}]}
```

**KnowledgeBase** (stage 2): what the documents say. Each rule's quote was checked against the document.
```json
{"documents": {"D016": {"path": ".../PCSFA-IEDS_..._Rev3.pdf", "kind": "project standard", "status": "current"}},
 "rules": {"R0042": {"doc_id": "D016", "clause": "4.4", "level": "governing", "kind": "limit",
                     "quote": "Bus A and Bus B feeders shall not share a ductbank ...",
                     "statement": "The two redundant feeders must be in separate duct banks, at least 20 ft apart",
                     "applies_to": ["feeder", "duct bank"], "quantity": {"value": "20", "unit": "ft", "comparator": ">="}}},
 "tables":   {"T012": {"doc_id": "D044", "name": "Labor_Unit_Database.xlsx / LaborUnits", "columns": ["Code", "MH per unit"],
                       "rows": [{"Code": "DUCT-CE", "MH per unit": 0.04}]}},
 "drawings": {"G01": {"doc_id": "D026", "units": "feet", "layers": {"BLDG": [{"type": "TEXT", "x": 180, "y": 590, "text": "SS-1"}]}}},
 "citations": [{"ref": "UFC 3-550-01", "sections": ["3-11.4.1", "b"], "whole": true, "cited_by": ["D016"], "documents": ["D010"]}]}
```

**RequirementLedger** (stage 3, answered in stage 5): which rule binds which item, and its answer.
```json
{"REQ-017": {"rule_id": "R0042", "items": ["C01", "C02"], "owner": "P3",
             "answer": {"outcome": "applied", "statement": "C01 and C02 routed in separate duct banks, 24 ft apart",
                        "value": "24 ft (>= 20 ft)", "sources": ["C-101 Site Utility Plan Rev 4"],
                        "check": {"part": "Segments", "column": "separation_ft", "op": ">=", "value": "20"}, "by": "P3"}}}
```

**DesignStore** (stage 5): the design, by the specification's parts and items.
```json
{"rows": {"Segments": {"C01": [{"item_id": "C01", "seg_no": 1, "method": "CEDB", "route": "180,590; 420,590; 420,730",
                                "cover_in": 30, "reinforced": "N"}]},
          "Markups":  {"*":   [{"parameter": "jooh_pct", "value": 9.5}]}},
 "texts": {"conveyance_study_report.md::Recommendations": "C01: CEDB, 2 sets of 500 kcmil ..."},
 "history": [{"by": "P3", "part": "Segments", "item": "C01", "rows": 4, "mode": "replace"}]}
```

**Plan** (stage 4): packages with the items and parts each fills, and a weight that sets its share of time and calls.

**CheckReport** (stage 6): failures in plain words, each with the package that owns it.
```json
{"failures": [{"check": "completeness", "part": "Pulls", "item": "C04", "message": "Pulls has no rows for item C04", "owner": "P5"},
              {"check": "limit", "part": "Segments", "item": "C01", "message": "REQ-031: Segments.cover_in = 18 but the requirement needs >= 24", "owner": "P3"}]}
```

## 3. Stage contracts: what each stage takes and gives, and who decides

| Stage | Takes | Gives | Model decides | Code decides |
|---|---|---|---|---|
| 1 Spec | instruction, template headers | TaskSpec | first reasons about what the task asks; then the parts, columns, allowed codes, items, judging rules | names must appear in the instruction or template; output folder |
| 2 Knowledge | extracted documents, the task instruction word for word, the TaskSpec | KnowledgeBase | which passages are rules (after first reasoning about what the task must decide), their statement, what they apply to, their limit, and why each matters for the task | document type and status; the citation list; which passages the model sees; quote must be found; the rule's level |
| 3 Ledger | KnowledgeBase, TaskSpec, Plan | RequirementLedger | (nothing) | which rules bind which items; which package answers each |
| 4 Plan | TaskSpec, KnowledgeBase | Plan | the packages | coverage of every part and item; the reviewer's checklist mapped; dependencies |
| 5 Work | everything above, DesignStore | DesignStore rows/text, ledger answers | the engineering: routes, sizes, costs, findings, report text | each write checked against the TaskSpec (names, codes); finish refused while requirements are open |
| 6 Check | TaskSpec, Plan, ledger, DesignStore | CheckReport | (nothing) | completeness, register completeness, the limits the answers declared |
| 7 Assembly | TaskSpec, DesignStore, ledger | files | (nothing) | exact files, sheets, headers; the register from the applied answers; zips |

## 4. Stage 2 in layers

The knowledge stage is a stack of layers. Each is code except layer 5, and each can be replaced on its own.

| # | Layer | What it does | Who decides |
|---|---|---|---|
| 1 | Extraction | engkit, in the task container: text per page, sheet rows, drawing objects | code |
| 2 | Document type and status | rulekit.classify on the path and title (common top folder removed): project standard, addendum, RFI response, submittal, scope, correspondence, data, cost data, drawing, code, other, template, superseded | code |
| 3 | Citation list | every code, standard or reference the **project's own documents** cite, with the sections cited, which documents cite it, and which reference files in the task it names. Saved as `citations` in the knowledge record | code (patterns) |
| 4 | Passage selection | the project's own documents: **every paragraph** (sheets: every row; drawings: every text). Codes and other references: **only the sections on the citation list**, with their subsections; a reference cited with no section is read whole only up to ~40k tokens. Superseded documents and templates: none. **No wording filter** | code |
| 5 | Rule extraction | one call per document chunk (~12k tokens); the model gets the task instruction word for word, the full TaskSpec, and the passages; it reasons first, then lists the rules (`guidelines/rules.md`) | model |
| 6 | Quote check and level | a rule is kept only if its quote is found word for word; its level (governing, adopted code, cited code, project data, other) is set from the document's type and whether its clause is cited | code |

Why it is built this way (mini task M1, `ple-research/experiments/v4-mini-m1.md`):
- a "shall" filter before the model hid requirements written as plain facts (a separation in feet, a load factor
  in percent); removed;
- a wrapped citation ("(UFC" at a line end) was taken for a section heading and cut a clause in half; fixed in the
  section splitter;
- a short model-written task summary made the model's relevance judgment vary between runs (the same document gave
  58, 27, 30 rules); the full instruction and TaskSpec made it steadier;
- word similarity between passages and the task's asks cannot filter safely (the deciding clauses share few words
  with the asks); not used.

Stage 5 in two parts: each work package's prompt holds its own requirements in full (statement, limit, condition,
the checked quote), so it does not fetch them; its calls have their own cap (`V4_WORK_CAP_TOKENS`, 60k) so the
context memory does not stub results the model then fetches again.

## 5. Layering: what can change without changing the structure

Each stage can be improved inside without touching the others:
- **1 Spec:** add few-shot examples to `spec.md`; add more validation.
- **2 Knowledge:** any layer of section 4: a better citation parser; a different passage selection; the chunk size;
  type documents from content instead of file names.
- **3 Ledger:** better item matching, e.g. let the model map rules to items.
- **4 Plan:** a different planner or reviewer prompt; different coverage tests.
- **5 Work:** better tools (geometry helpers); better guidelines.
- **6 Check:** more engineering checks, e.g. route separation from the drawing's coordinates.
- **7 Assembly:** docx formatting; formulas.

What must stay the same is the record each stage takes and gives. If a record needs a new field, add it with a
default value, so older stages keep working.

## 6. Settings (environment)

| Setting | Meaning |
|---|---|
| `HARNESS=v4` | selects this pipeline |
| `CALL_CAP_TOKENS` | the per-call token cap (default 30000) |
| `V4_WORK_CAP_TOKENS` | the per-call token cap inside work packages (default 60000): each package's requirements are in its prompt in full, and it needs room for its working results |
| `STALL_SEC` | resend a call with no answer after this long (default 600) |
| `V4_MAX_PACKAGES` | at most this many work packages (default 8) |
| `V4_CALLS_PER_WEIGHT` | calls per unit of package weight (default 40) |
| `V4_FIX_ROUNDS` | fix rounds after the checks (default 2) |
| `V4_RETRIEVER` | the retrieval implementation (default `keyword`) |
| `V4_DIAG_DIR` | dev runs only: write the log, every record, each knowledge call's prompt and reply (`K-*.md`) and each call's tokens and finish reason (`D-calls.json`) here. Remove before submitting; it stores task content. |
| `V4_STOP_AFTER` | dev only: `spec`, `knowledge`, `plan`, or a package id (stage tests). The run still assembles and is graded on what exists. `python -m v4.minirun ... --stop-after knowledge` sets it |
| `V4_MAX_CALLS_PER_PACKAGE` | at most this many calls per work package (default 60) |
| `TASK_TIME_SEC` | the time limit assumed when the session sends none (default 21600) |
