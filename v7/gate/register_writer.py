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
"""The register writer (D-110 item (a), draft): the requirements register built by code from intake's rows, in the
task template's columns. No model call.

Decisions (Boopalan, Dec 19, D-110):
  - One row per extracted hard requirement of a governing document (and of current documents, when
    `include_current` is set: see below), plus one row per answered RFI of an RFI log, cited by its RFI id.
    Superseded and irrelevant documents give none; withdrawn, cancelled or void RFIs give none.
  - The columns are those of the task's register template: the first table among the task files with a document
    column and a clause column, a template's or a sheet named like "register" first. Each column is filled by its
    header's meaning (id, document, clause, requirement, value, unit, condition, page, quote); a column with no
    meaning code knows (such as "applies_to") is left empty for the worker.
  - The worker adds rows with the register_row tool; they are kept with the rest.
  - Duplicates are removed by document, clause and value (letters and digits only, case ignored); the first row
    stands. A worker's row that repeats one is not added.
Claude's choices (for review): the document cell is the file name, so the coverage check and a reader can match
it; the clause cell is the clause as intake extracted it (not cut to two levels); an RFI row's requirement is its
answer, and its clause is the RFI id. `include_current` is off by default: on the saved mv-conveyance-study run,
current documents add 1,508 hard rows to the governing documents' 79 (D-42: a row citing a document nothing
adopts counts against the register).
"""

from __future__ import annotations

import io
import json
import os
import re
import sqlite3
from dataclasses import dataclass, field

import openpyxl

from .register_gap import (CLAUSE_HEADER, CLOSED_OUT, DOC_HEADER, RESPONSE_HEADER, SKIP_STANDING, STATUS_HEADER,
                           compact, doc_tokens, match_doc, rows_of)

DEFAULT_COLUMNS = ["req_id", "document", "clause", "requirement", "value", "unit", "condition"]
# a header's meaning, tried in this order (the first match wins; document and clause use the coverage check's own)
MEANINGS = (
    ("id", re.compile(r"(^|_|\b)(id|no\.?|number|#)(\b|_|$)", re.I)),
    ("document", DOC_HEADER),
    ("clause", CLAUSE_HEADER),
    ("quote", re.compile(r"quote|verbatim", re.I)),
    ("requirement", re.compile(r"requirement|description|statement|text|rule", re.I)),
    ("unit", re.compile(r"\bunits?\b", re.I)),
    ("value", re.compile(r"value|limit|criteri|threshold|min|max", re.I)),
    ("condition", re.compile(r"condition|exception", re.I)),
    ("page", re.compile(r"\bpage\b", re.I)),
)
RFI_ID = re.compile(r"\brfi\b", re.I)
QUESTION_HEADER = re.compile(r"question|query|request", re.I)


@dataclass
class RegisterRow:
  doc_id: int | None
  document: str            # the file name
  clause: str
  requirement: str
  value: str = ""
  unit: str = ""
  condition: str = ""
  page: str = ""
  quote: str = ""
  source: str = "intake"   # intake | rfi | worker
  fields: dict = field(default_factory=dict)   # a worker row's other template columns (such as applies_to)

  def key(self) -> tuple:
    return (self.doc_id if self.doc_id is not None else compact(self.document), compact(self.clause),
            compact(self.value))


# ---------------------------------------------------------------------------------------------- the template
def template_columns(conn: sqlite3.Connection) -> list[str]:
  """The register template's header: the first table among the task files with a document and a clause column,
  a template file's or a sheet named like "register" first; DEFAULT_COLUMNS when there is none."""
  tables = rows_of(conn, "SELECT d.path, t.location, t.rows FROM doc_tables t JOIN documents d "
                         "ON d.id = t.document_id ORDER BY t.id")
  def rank(t):
    return ("template" not in t["path"].lower(), "regist" not in str(t["location"]).lower())
  for t in sorted(tables, key=rank):
    try:
      rows = json.loads(t["rows"] or "[]")
    except ValueError:
      continue
    for header in rows[:5]:
      names = [str(c or "").strip() for c in header]
      doc = next((i for i, n in enumerate(names) if DOC_HEADER.search(n)), None)
      clause = next((i for i, n in enumerate(names) if CLAUSE_HEADER.search(n) and i != doc), None)
      if doc is not None and clause is not None:
        return [n for n in names if n] or DEFAULT_COLUMNS
  return list(DEFAULT_COLUMNS)


def meaning(header: str, taken: set[str]) -> str:
  for name, rx in MEANINGS:
    if name not in taken and rx.search(header or ""):
      return name
  return ""


def column_meanings(columns: list[str]) -> list[str]:
  """Each template column's meaning ("" for one code does not fill); each meaning is given to one column only."""
  out, taken = [], set()
  for c in columns:
    m = meaning(c, taken)
    taken.add(m)
    out.append(m)
  return out


# ---------------------------------------------------------------------------------------------- the rows
def rfi_answers(conn: sqlite3.Connection, doc_id: int) -> list[tuple[str, str, str]] | None:
  """(RFI id, question, answer) for each answered RFI of a document whose table looks like an RFI log, else None.
  The same reading as the coverage check's rfi_rows."""
  for (rows_json,) in conn.execute("SELECT rows FROM doc_tables WHERE document_id = ?", (doc_id,)).fetchall():
    try:
      rows = json.loads(rows_json or "[]")
    except ValueError:
      continue
    if len(rows) < 2:
      continue
    header = [str(h or "") for h in rows[0]]
    resp = next((i for i, h in enumerate(header) if RESPONSE_HEADER.search(h)), None)
    if resp is None or not RFI_ID.search(" ".join(header)):
      continue
    status = next((i for i, h in enumerate(header) if STATUS_HEADER.search(h)), None)
    question = next((i for i, h in enumerate(header) if QUESTION_HEADER.search(h)), None)
    out = []
    for row in rows[1:]:
      cells = [str(c or "") for c in row] + [""] * len(header)
      rid, answer = cells[0].strip(), cells[resp].strip()
      closed_out = CLOSED_OUT.search(answer) or (status is not None and CLOSED_OUT.search(cells[status]))
      if rid and answer and not closed_out:
        out.append((rid, cells[question].strip() if question is not None else "", answer))
    return out
  return None


def build_rows(conn: sqlite3.Connection, include_current: bool = False) -> list[RegisterRow]:
  """Intake's register rows, duplicates removed: hard requirements of governing (and current) documents, and the
  answered RFIs of RFI logs."""
  standings = ("governing", "current") if include_current else ("governing",)
  rows: list[RegisterRow] = []
  for doc in rows_of(conn, "SELECT id, path, COALESCE(status, 'unknown') AS status FROM documents ORDER BY id"):
    if doc["status"] in SKIP_STANDING:
      continue
    name = os.path.basename(doc["path"])
    for rid, question, answer in rfi_answers(conn, doc["id"]) or []:
      rows.append(RegisterRow(doc["id"], name, rid, answer, condition=question, source="rfi"))
    if doc["status"] not in standings:
      continue
    for r in rows_of(conn, "SELECT clause_or_section, page, cell_ref, requirement_text, subject, value, unit, "
                           "condition_or_exc, verbatim_quote FROM extracted_requirements WHERE document_id = ? AND "
                           "lower(COALESCE(hard_or_soft, '')) = 'hard' ORDER BY id", (doc["id"],)):
      rows.append(RegisterRow(doc["id"], name, (r["clause_or_section"] or "").strip(),
                              (r["requirement_text"] or r["subject"] or "").strip(), (r["value"] or "").strip(),
                              (r["unit"] or "").strip(), (r["condition_or_exc"] or "").strip(),
                              str(r["page"] or r["cell_ref"] or ""), (r["verbatim_quote"] or "").strip()))
  return dedupe(rows)


def dedupe(rows: list[RegisterRow]) -> list[RegisterRow]:
  seen, out = set(), []
  for r in rows:
    if r.key() not in seen:
      seen.add(r.key())
      out.append(r)
  return out


# ---------------------------------------------------------------------------------------------- the worker's rows
ADDITIONS = """CREATE TABLE IF NOT EXISTS register_additions (id INTEGER PRIMARY KEY, document TEXT, clause TEXT,
  requirement TEXT, value TEXT, unit TEXT, fields_json TEXT)"""


def active_docs(conn: sqlite3.Connection) -> dict[int, list[str]]:
  """The documents a worker's document cell can name: not superseded or irrelevant (an older revision has the same
  distinctive tokens, revision tokens left out, so it would tie)."""
  return {r["id"]: doc_tokens(os.path.basename(r["path"])) for r in rows_of(
      conn, "SELECT id, path FROM documents WHERE COALESCE(status, 'unknown') NOT IN ('superseded', 'irrelevant')")}


def worker_rows(conn: sqlite3.Connection) -> list[RegisterRow]:
  conn.execute(ADDITIONS)
  docs = active_docs(conn)
  out = []
  for r in rows_of(conn, "SELECT document, clause, requirement, value, unit, fields_json FROM register_additions "
                         "ORDER BY id"):
    out.append(RegisterRow(match_doc(r["document"], docs), r["document"], r["clause"], r["requirement"], r["value"],
                           r["unit"], source="worker", fields=json.loads(r["fields_json"] or "{}")))
  return out


def add_row(conn: sqlite3.Connection, args: dict, include_current: bool = False) -> str:
  """The register_row tool: one requirement the worker adds; refused when it repeats a row (document, clause and
  value), the reply says which."""
  document, clause = str(args.get("document") or "").strip(), str(args.get("clause") or "").strip()
  requirement = str(args.get("requirement") or "").strip()
  if not (document and clause and requirement):
    return "error: document, clause and requirement are required"
  row = RegisterRow(match_doc(document, active_docs(conn)), document, clause, requirement, str(args.get("value") or "").strip(),
                    str(args.get("unit") or "").strip(), source="worker")
  for existing in build_rows(conn, include_current) + worker_rows(conn):
    if existing.key() == row.key():
      return f"not added: the register already has {existing.document} {existing.clause} with this value"
  extra = {k: v for k, v in args.items() if k not in ("document", "clause", "requirement", "value", "unit")}
  with conn:
    conn.execute(ADDITIONS)
    conn.execute("INSERT INTO register_additions (document, clause, requirement, value, unit, fields_json) VALUES "
                 "(?,?,?,?,?,?)", (document, clause, requirement, row.value, row.unit, json.dumps(extra)))
  return f"added: {document} {clause}"


# ---------------------------------------------------------------------------------------------- the table
def table(rows: list[RegisterRow], columns: list[str]) -> list[list[str]]:
  """The header and one line per row, in the template's columns."""
  means = column_meanings(columns)
  out = [list(columns)]
  for n, r in enumerate(rows, 1):
    value = " ".join(p for p in (r.value, r.unit) if p) if "unit" not in means else r.value
    filled = {"id": f"R-{n:03d}", "document": r.document, "clause": r.clause, "requirement": r.requirement,
              "value": value, "unit": r.unit, "condition": r.condition, "page": r.page, "quote": r.quote}
    out.append([r.fields.get(c, filled.get(m, "")) if m else str(r.fields.get(c, "")) for c, m in zip(columns, means)])
  return out


def register(conn: sqlite3.Connection, include_current: bool = False) -> list[list[str]]:
  """The whole register: intake's rows and the worker's additions, duplicates removed, in the template's columns."""
  return table(dedupe(build_rows(conn, include_current) + worker_rows(conn)), template_columns(conn))


def workbook(lines: list[list[str]], sheet: str = "Register") -> bytes:
  """The register as a one-sheet workbook (for the offline check, and a file the worker can copy from)."""
  book = openpyxl.Workbook()
  ws = book.active
  ws.title = sheet
  for line in lines:
    ws.append(line)
  data = io.BytesIO()
  book.save(data)
  return data.getvalue()
