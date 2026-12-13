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

"""Tool texts for the stages with V6_PLAN2 on (Boopalan's decision of Dec 13): record lists each kind's fields, one line
per kind; query carries the memory schema; plan's fields drop caps and passes. With V6_PLAN2 off, the tools keep their
own descriptions. Calculations are not among record's kinds here: solve records them."""

RECORD_KINDS = """Fields by kind. A source is {"document": the path as the file list gives it, "page": "p12" or "sheet Rates", "clause": section, table or row, and optionally "cell": "B7" or "row 7"}.
- requirement: rule (in your words), source (one clause, never a range), quote (the clause's words), document (number or title with revision), value, unit, cites [{"document", "clause"}], work_item (one id, or several "C01, C02"; "" for every work item), limits {"parameter", "min", "max", "unit"}, hard (true/false), condition, status (open, applied, met, failed, superseded)
- fact: name, value, unit, source, quote, work_item
- finding: conflict (what is wrong, with the values), correction (what it should be), sources [source, ...], quotes [one per source], decision (what was used), reason
- decision: question, options, choice, reason, requirements [ids it applies], work_item, and source with quote when a document settles it
- precedence: document, status (governing, current, superseded, unknown), rank (governing only, 1 = highest), source, quote
- precedence_none: reason, documents_checked [paths]
- work_item: item_id, kind, status, note
- deliverable: name, format, expected {template, members, sections, columns, sheets, live_formulas, rows, register, findings}
Give "id" only to update a record that exists."""

# The memory schema for query in the stages (Dec 13): today's, without pass_name, cap, calls_used and round.
STAGE_MEMORY_SCHEMA = """Memory database (read-only SQL through the query tool):
- documents(id, path, kind, size, title, revision, date, status (governing, current, superseded, unknown), rank
  (1 = highest), basis JSON, intake_flag, pages, extraction, details JSON)
- pages(id, document_id, location, heading, text, scanned): one row per page, sheet, section or email body
- doc_tables(id, document_id, location, title, rows JSON, formulas JSON)
- requirements, facts, findings, decisions, calculations, work_items, cited_names (references): current records, each
  (id, version, work_item, status, source_document, source_page, clause, quote, quote_checked, fields JSON);
  records(...) holds every version (current = 1 on the latest)
- plan_items(id, kind (plan, work, fix), text (the goal; the approach for kind plan), status, priority (1 first),
  depends_on JSON, work_item, serves JSON, steps JSON, inputs JSON, outputs JSON (its writes), criteria JSON (its
  done_when), step, note (its report), gap (a fix item's gap and evidence))
- errors(id, step, tool, key, message, status, resolution); actions(id, step, call_id, tool, inputs_short, outcome,
  artifact_path, duration_s); app_actions(id, app, action, target, content_short, step, result)
- deliverables(name, format, expected JSON, status, check_result)
JSON fields: use json_extract(fields, '$.value')."""

PLAN_FIELDS = "kind (work, fix), text (the goal), serves, steps, inputs, outputs, depends_on, criteria, priority, status, work_item, note"
