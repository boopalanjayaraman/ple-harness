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

"""The memory database's tables for the query tool, appended to the plan, work and review instructions."""

MEMORY_SCHEMA = """Memory database (read-only SQL through the query tool):
- documents(id, path, kind, size, title, revision, date, status (governing, current, superseded, unknown), rank
  (1 = highest), basis JSON, intake_flag, pages, extraction, details JSON)
- pages(id, document_id, location, heading, text, scanned): one row per page, sheet, section or email body
- doc_tables(id, document_id, location, title, rows JSON, formulas JSON)
- requirements, facts, findings, decisions, calculations, work_items, cited_names (references): current records, each
  (id, version, work_item, status, source_document, source_page, clause, quote, quote_checked, fields JSON);
  records(...) holds every version (current = 1 on the latest)
- plan_items(id, kind (plan, work, review, fix), text (the goal; the approach for kind plan), status, priority,
  depends_on JSON, work_item, serves JSON, steps JSON, inputs JSON, outputs JSON, criteria JSON, round, step, note,
  pass_name (draft, round N), cap, calls_used, gap)
- errors(id, step, tool, key, message, status, resolution); actions(id, step, call_id, tool, inputs_short, outcome,
  artifact_path, duration_s); app_actions(id, app, action, target, content_short, step, result)
- deliverables(name, format, expected JSON, status, check_result)
JSON fields: use json_extract(fields, '$.value')."""
