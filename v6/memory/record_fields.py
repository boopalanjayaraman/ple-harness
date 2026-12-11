# Copyright 2026 Boopalan Jayaraman
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The fields each record kind takes, as the model is told them in the fixed opening of every call (the v6 design:
in the Dec 2 run, 25 of 44 refusals were records with guessed field names, or an id on a new record).

Decision: written out by hand, one block per kind with a short example, so it reads as guidance; a test keeps it in
step with the entities (every field of every kind is named here).
"""

RECORD_FIELDS = """Record fields (record kind=..., fields={...}). A source is {"document": path as in the file list, "page":
the location as search and read show it ("p12", "sheet Rates"; a number alone is the document's n-th page),
"clause": section, table or row, and in a table optionally "cell": "B7" or "row 7" (a workbook's page is "sheet
Rates"; a table from a PDF page is "p12 table 2", as search and get show it)}. For a requirement, the
quote is your best quote: code finds the matching words on the cited page, or elsewhere in the document, and stores
them as source_text beside your quote (a cited cell or row, or with no quote the clause's own text, is taken instead).
A quote number that isn't in those words is flagged "number differs from page": check it. If nothing in the document
matches, the reply shows the closest passages. For other kinds the quote must be text found at that source. Give
"id" only to update a record that already exists (the id record gave back); a new record never has an id.
- requirement: rule (your own wording), source (with one clause: a section, table or figure number, never a range),
  quote, document (the document as a register names it: number or title with its revision); value and unit (the
  governing number whenever the clause states one); cites (the clauses it cites as its basis, each {"document": ...,
  "clause": ...}; from a document that isn't governing, include the clause that adopts it); limits for a range
  ({"parameter": ..., "min": ..., "max": ..., "unit": ..., "min_included": true, "max_included": true, "condition":
  ...}; each number must appear in the source text); source_text and flag ("number differs from page") are set by
  code; optional work_item or applies_to (the work items it binds, comma-separated, e.g. "W01, W02"; "" = every
  work item), hard (true/false, default true), condition, status (open, applied, met,
  failed, superseded).
  e.g. {"rule": "Minimum cover over ducts under roads", "value": "36", "unit": "in", "work_item": "W01",
  "source": {"document": "criteria/Standard_Rev3.pdf", "page": "p14", "clause": "3.2.1"}, "quote": "not less than
  36 inches"}
- fact: name, value, source, quote; optional unit, work_item.
- finding: conflict (what conflicts, with the values), sources (a list of sources), quotes (a list of texts, one per
  source); optional decision (what was used), reason.
  e.g. {"conflict": "Breaker setting 560 A on the one-line, 640 A in the schedule", "sources": [{"document": "...",
  "page": "p1"}, {"document": "...", "page": "sheet Settings"}], "quotes": ["560A", "640"], "decision": "640 A",
  "reason": "the schedule is the later revision"}
- decision: question, choice, reason; optional options, work_item, requirements (ids of the requirements it
  applies), and source with quote when a document settles it.
- calculation: name, result, script (the script file that computed it); optional function, inputs (ids of the facts
  used), requirements (ids of the requirements it applies), unit, work_item, tag ("estimate" for the estimate's
  records, set by the engine).
- work_item: item_id (as the task names it, e.g. "W01"); optional kind, status (open, in progress, done), note.
- precedence: document, status (governing, current, superseded, unknown), source, quote; rank (1 = highest) for
  governing and current.
- precedence_none: reason; optional documents_checked (a list of paths).
- reference: written by code, not by you: a cited name, the document (file) it resolves to, its status (provided or
  not provided) and the reason; read them with list kind=reference.
- deliverable: name (the exact output path, or "final message"), format, expected with any of template (a path),
  members, sections, columns (lists of names), sheets ([{"name": ..., "header": [...]}]), live_formulas ({sheet:
  [columns]}), rows ({sheet: [[the values of the sheet's first columns, one list per required row], ...]}),
  register ({"sheet": ..., "columns": [...], "file": the workbook or CSV inside a zip, "min_share": the least share
  of requirements the instruction asks for, "counts_against": what the instruction says counts against it}),
  findings ({"sheet": ..., "columns": [...], "file": the workbook or CSV inside a zip}: code writes the findings
  list from the finding records)."""
