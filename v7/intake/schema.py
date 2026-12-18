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
"""The intake tables v7 adds next to v6's (PRD-V7S-03 §3), and the description the query tool gives the model.

Decisions:
  - Added to the v6 memory database, so the v6 tables (documents, pages, doc_tables, geometry, images, pages_fts) and
    these sit in one file and one read-only query connection reads both.
  - triage_cards gets one column the PRD's schema lacks, vision_needed, set by the router: which documents' pictures
    go to Phase 4. The pictures themselves are rows of v6's images table (note = their kind). Rev v1.2 adds
    est_tokens, route_lane and has_outline to triage_cards, and scan_scope to extracted_refs.
  - unparsed_files is a view over documents, so it can never disagree with them.
  - xml_text holds an XML file's text with the tags taken out (all of it, the text after nested elements too), in
    parts of about 4,000 characters: what the chunk scan reads and the quote check matches. v6's XML pages keep
    tags and attributes and leave out that trailing text.
"""

from __future__ import annotations

import sqlite3

EXTRACTED_TABLES = ("extracted_requirements", "extracted_criteria", "extracted_project_info", "extracted_conflicts",
                    "extracted_refs")

TABLES = """
CREATE TABLE IF NOT EXISTS triage_cards (document_id INTEGER PRIMARY KEY REFERENCES documents(id), doc_type TEXT,
  summary TEXT, revision_info TEXT, relevance TEXT, referenced_docs TEXT, visual_pages TEXT, prose_targets_json TEXT,
  scan_needed INTEGER DEFAULT 0, vision_needed INTEGER DEFAULT 0, routing_reason TEXT, est_tokens INTEGER DEFAULT 0,
  route_lane TEXT, has_outline INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS extracted_requirements (id INTEGER PRIMARY KEY AUTOINCREMENT,
  document_id INTEGER REFERENCES documents(id), page INTEGER, cell_ref TEXT, source_kind TEXT DEFAULT 'prose_page',
  clause_or_section TEXT, category TEXT, subject TEXT, requirement_text TEXT, value TEXT, unit TEXT,
  condition_or_exc TEXT, hard_or_soft TEXT, verbatim_quote TEXT, quote_verified INTEGER DEFAULT 0,
  matched_passage TEXT, doc_status TEXT);
CREATE TABLE IF NOT EXISTS extracted_criteria (id INTEGER PRIMARY KEY AUTOINCREMENT,
  document_id INTEGER REFERENCES documents(id), page INTEGER, cell_ref TEXT, source_kind TEXT DEFAULT 'prose_page',
  clause_or_section TEXT, parameter TEXT, min_val TEXT, max_val TEXT, value TEXT, unit TEXT, condition_or_exc TEXT,
  verbatim_quote TEXT, quote_verified INTEGER DEFAULT 0, matched_passage TEXT);
CREATE TABLE IF NOT EXISTS extracted_project_info (id INTEGER PRIMARY KEY AUTOINCREMENT,
  document_id INTEGER REFERENCES documents(id), page INTEGER, cell_ref TEXT, source_kind TEXT DEFAULT 'prose_page',
  topic TEXT, key_name TEXT, value TEXT, unit TEXT, condition_or_exc TEXT, verbatim_quote TEXT,
  quote_verified INTEGER DEFAULT 0, matched_passage TEXT);
CREATE TABLE IF NOT EXISTS extracted_conflicts (id INTEGER PRIMARY KEY AUTOINCREMENT,
  doc_a_id INTEGER REFERENCES documents(id), doc_a_page INTEGER, doc_a_cell_ref TEXT, doc_a_quote TEXT,
  doc_b_id INTEGER REFERENCES documents(id), doc_b_page INTEGER, doc_b_cell_ref TEXT, doc_b_quote TEXT, topic TEXT,
  summary TEXT, quote_verified INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS extracted_refs (id INTEGER PRIMARY KEY AUTOINCREMENT,
  source_doc_id INTEGER REFERENCES documents(id), source_page INTEGER, cited_name TEXT, cited_clause TEXT,
  resolved_doc_id INTEGER REFERENCES documents(id), promoted_for_scan INTEGER DEFAULT 0, scan_scope TEXT);
CREATE TABLE IF NOT EXISTS vision_notes (id INTEGER PRIMARY KEY AUTOINCREMENT, image_id INTEGER REFERENCES images(id),
  document_id INTEGER REFERENCES documents(id), page INTEGER, kind TEXT, png_path TEXT, title TEXT, legend_json TEXT,
  callouts_json TEXT, tables_json TEXT, summary TEXT, source TEXT DEFAULT 'vision');
CREATE TABLE IF NOT EXISTS intake_telemetry (id INTEGER PRIMARY KEY AUTOINCREMENT, phase TEXT, calls INTEGER,
  prompt_tokens INTEGER, cached_tokens INTEGER, output_tokens INTEGER, thinking_tokens INTEGER, cost_usd REAL,
  wall_sec REAL, retries_or_splits INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS xml_text (document_id INTEGER REFERENCES documents(id), part INTEGER, text TEXT);
CREATE VIEW IF NOT EXISTS unparsed_files AS SELECT id, path, kind, extraction FROM documents
  WHERE extraction LIKE 'unsupported%' OR extraction LIKE 'failed%' OR extraction LIKE 'not read%';
"""

FTS = """
CREATE VIRTUAL TABLE IF NOT EXISTS extracted_fts USING fts5(table_name UNINDEXED, row_id UNINDEXED,
  document_id UNINDEXED, clause_or_section, text);
"""


# rev v1.2 columns, added to a database made before them (a dev run resumed from an earlier run).
NEW_COLUMNS = (("triage_cards", "est_tokens INTEGER DEFAULT 0"), ("triage_cards", "route_lane TEXT"),
               ("triage_cards", "has_outline INTEGER DEFAULT 0"), ("extracted_refs", "scan_scope TEXT"))


def add_tables(conn: sqlite3.Connection) -> None:
  """Creates v7's tables in the v6 memory database (FTS only where SQLite has it, like v6)."""
  with conn:
    conn.executescript(TABLES)
  for table, column in NEW_COLUMNS:
    if column.split()[0] not in [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]:
      with conn:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
  try:
    with conn:
      conn.executescript(FTS)
  except sqlite3.OperationalError:
    pass


def describe(conn: sqlite3.Connection) -> str:
  """Each table and view the model may query, with its columns, for the query tool's description."""
  names = ["documents", "pages", "doc_tables", "geometry", "images", "triage_cards", *EXTRACTED_TABLES,
           "vision_notes", "intake_telemetry", "unparsed_files"]
  lines = []
  for name in names:
    columns = [row[1] for row in conn.execute(f"PRAGMA table_info({name})")]
    if columns:
      lines.append(f"{name}({', '.join(columns)})")
  lines.append("extracted_fts(table_name, row_id, document_id, clause_or_section, text): full-text index "
               "(MATCH) over the extracted_* rows")
  lines.append("pages_fts(heading, text): full-text index (MATCH) over pages; rowid = pages.id")
  return "\n".join(lines)
