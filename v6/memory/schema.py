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

"""The memory database's tables, and their description for the model (the fixed opening's memory schema).

Decisions:
  - The six record kinds (requirement, fact, finding, decision, calculation, work item) share one `records` table:
    one row per version, `current` = 1 on the latest, so history is kept by construction. A read-only view per kind
    (requirements, facts, ...) gives the model natural names for SQL.
  - Full-text search (FTS5) over page text and record wording, in two index tables; if FTS5 is missing, search falls
    back to a plain scan (memory.py).
  - Precedence lives on the documents themselves: status (governing, current, superseded, unknown), rank (1 = highest)
    and the basis (the clause and quote that settle it, as JSON). Intake's own hint (a name that says superseded, or
    sibling versions) is kept apart in intake_flag, so it is never mistaken for a decision.
"""

from ..prompts.memory_schema import MEMORY_SCHEMA


TABLES = """
CREATE TABLE IF NOT EXISTS documents (id INTEGER PRIMARY KEY, path TEXT UNIQUE, kind TEXT, size INTEGER,
  title TEXT, revision TEXT, date TEXT, status TEXT, pages INTEGER, extraction TEXT, sha256 TEXT, details TEXT,
  intake_flag TEXT, rank INTEGER, basis TEXT);
CREATE TABLE IF NOT EXISTS pages (id INTEGER PRIMARY KEY, document_id INTEGER, location TEXT, heading TEXT,
  text TEXT, scanned INTEGER);
CREATE TABLE IF NOT EXISTS doc_tables (id INTEGER PRIMARY KEY, document_id INTEGER, location TEXT, title TEXT,
  rows TEXT, formulas TEXT);
CREATE TABLE IF NOT EXISTS geometry (id INTEGER PRIMARY KEY, document_id INTEGER, kind TEXT, layer TEXT,
  coordinates TEXT, attributes TEXT);
CREATE TABLE IF NOT EXISTS images (id INTEGER PRIMARY KEY, document_id INTEGER, page TEXT, region TEXT, path TEXT,
  note TEXT);
CREATE TABLE IF NOT EXISTS records (row INTEGER PRIMARY KEY, id TEXT, kind TEXT, version INTEGER, current INTEGER,
  work_item TEXT, status TEXT, source_document TEXT, source_page TEXT, clause TEXT, quote TEXT, quote_checked INTEGER,
  wording TEXT, fields TEXT);
CREATE INDEX IF NOT EXISTS records_by_id ON records (id, current);
CREATE TABLE IF NOT EXISTS plan_items (id TEXT PRIMARY KEY, seq INTEGER, text TEXT, status TEXT, priority INTEGER,
  depends_on TEXT, work_item TEXT, note TEXT, kind TEXT, serves TEXT, steps TEXT, inputs TEXT, outputs TEXT,
  criteria TEXT, round INTEGER, step INTEGER, carried INTEGER, pass_name TEXT, cap INTEGER, calls_used INTEGER,
  gap TEXT);
CREATE TABLE IF NOT EXISTS errors (id INTEGER PRIMARY KEY, step INTEGER, tool TEXT, key TEXT, message TEXT,
  status TEXT, resolution TEXT);
CREATE TABLE IF NOT EXISTS actions (id INTEGER PRIMARY KEY, step INTEGER, call_id TEXT, tool TEXT, inputs_short TEXT,
  outcome TEXT, artifact_path TEXT, duration_s REAL);
CREATE TABLE IF NOT EXISTS app_actions (id INTEGER PRIMARY KEY, app TEXT, action TEXT, target TEXT,
  content_short TEXT, step INTEGER, result TEXT);
CREATE TABLE IF NOT EXISTS deliverables (name TEXT PRIMARY KEY, format TEXT, expected TEXT, status TEXT,
  check_result TEXT);
"""

KIND_VIEWS = {"requirements": "requirement", "facts": "fact", "findings": "finding", "decisions": "decision",
              "calculations": "calculation", "work_items": "work_item", "cited_names": "reference"}

FTS_TABLES = """
CREATE VIRTUAL TABLE IF NOT EXISTS pages_fts USING fts5(heading, text);
CREATE VIRTUAL TABLE IF NOT EXISTS records_fts USING fts5(wording);
"""


def view_sql(view: str, kind: str) -> str:
  return (f"CREATE VIEW IF NOT EXISTS {view} AS SELECT id, version, work_item, status, source_document, source_page, "
          f"clause, quote, quote_checked, fields FROM records WHERE kind = '{kind}' AND current = 1")


SCHEMA_TEXT = MEMORY_SCHEMA   # the text, in prompts/memory_schema.py
