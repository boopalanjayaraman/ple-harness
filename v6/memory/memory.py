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

"""Memory: the working memory's contract (PRD-5). Every other component uses only these methods.

Decisions:
  - One SQLite database (memory.db) in the memory folder, with FTS5 full-text search over page text and record
    wording; a plain scan if FTS5 is missing.
  - Every record is checked against its source (source_check.py); otherwise it is rejected with the reason.
  - History, never overwrite: an update is a new version of the same id; the old one stays (current = 0).
  - One writer: this object holds the only writing connection, and every write is one transaction, so a crash
    never leaves a half-written database. The query tool gets its own read-only connection.
  - Nothing is written outside the memory folder (/tmp/agent_mem/ in a run).
  - Precedence is a flag on each document (status, rank, basis), recorded as a `precedence` record (so it has a
    source check and history) and applied to the document. Recording from a superseded document, or a fact or
    requirement already recorded from a better-ranked document (same fact name, or same requirement clause), comes back
    as a warning the model must confirm. Two facts with the same name and different values from different documents
    open a finding and a plan item, resolved by rank when both documents have one.
"""

from __future__ import annotations

import dataclasses
import json
import os
import sqlite3
from typing import Any

from . import schema, views
from .entities import (ActionEntry, AppAction, Calculation, Decision, DeliverableEntry, DocTable, Document,
                       ErrorEntry, Fact, Finding, GeometryItem, ImageEntry, Page, PlanChange, PlanItem, Precedence,
                       PrecedenceNone, QueryResult, RecordResult, RecordView, Reference, Requirement, SearchHit, SearchQuery, Source, ViewFiles,
                       WorkItem)
from .requirement_rules import requirement_problems
from .limits import as_number, limits_problems
from .source_text import NUMBER_DIFFERS, find_source_text
from .fact_conflicts import fact_conflicts
from .limit_tests import test_limits
from .plan import LIST_FIELDS, as_list, item_from_row, next_plan_item, next_ready, plan_order
from .source_check import check_quote, find_document

AnyRecord = Requirement | Fact | Finding | Decision | Calculation | WorkItem | Precedence | PrecedenceNone | Reference
# Record kinds: class, id prefix, and the fields whose words are searched.
KINDS = {"requirement": (Requirement, "req", ("rule", "value", "unit", "condition")),
         "fact": (Fact, "fact", ("name", "value", "unit")),
         "finding": (Finding, "find", ("conflict", "correction", "decision", "reason")),
         "decision": (Decision, "dec", ("question", "choice", "reason")),
         "calculation": (Calculation, "calc", ("name", "result", "unit")),
         "work_item": (WorkItem, "item", ("item_id", "kind", "note")),
         "precedence": (Precedence, "prec", ("document", "status")),
         "precedence_none": (PrecedenceNone, "pnone", ("reason",)),
         "reference": (Reference, "ref", ("name", "document", "status"))}
REFERENCE_STATUSES = ("provided", "not provided")
PRECEDENCE_STATUSES = ("governing", "current", "superseded", "unknown")
KIND_OF = {cls: kind for kind, (cls, _, _) in KINDS.items()}
SNIPPET_CHARS = 160


class Memory:

  def __init__(self, folder: str, conn: sqlite3.Connection, fts: bool):
    self.folder = folder
    self.conn = conn
    self.fts = fts   # whether FTS5 is available; else search scans
    self.compute = False   # the computation runtime is on (PRD-10, V6_COMPUTE): calculations checked and tested
    self.estimate = False  # the estimate engine is on (PRD-15, V6_ESTIMATE): check checks the estimate's records
    self.solve_only = False  # V6_PLAN2: calculations come from solve only (record and the scripts' outbox refuse them),
                             # and only governing documents need a rank (the precedence prompt)

  @classmethod
  def open(cls, folder: str) -> Memory:
    """The memory in `folder`: created if new, reopened if it exists."""
    # 1. The database and its tables.
    os.makedirs(folder, exist_ok=True)
    conn = sqlite3.connect(os.path.join(folder, "memory.db"))
    conn.row_factory = sqlite3.Row
    with conn:
      conn.executescript(schema.TABLES)
      for view, kind in schema.KIND_VIEWS.items():
        conn.execute(schema.view_sql(view, kind))

    # 2. Full-text search, if this SQLite has it.
    try:
      with conn:
        conn.executescript(schema.FTS_TABLES)
      fts = True
    except sqlite3.OperationalError:
      fts = False
    return cls(folder, conn, fts)

  # ------------------------------------------------------------------ extracted content (written by intake)
  def add_document(self, document: Document) -> int:
    with self.conn:
      cursor = self.conn.execute(
          "INSERT INTO documents (path, kind, size, title, revision, date, status, pages, extraction, sha256, details,"
          " intake_flag, rank) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
          (document.path, document.kind, document.size, document.title, document.revision, document.date,
           document.status, document.pages, document.extraction, document.sha256, json.dumps(document.details),
           document.intake_flag, document.rank))
    return cursor.lastrowid

  def add_page(self, page: Page) -> int:
    with self.conn:
      cursor = self.conn.execute("INSERT INTO pages (document_id, location, heading, text, scanned) VALUES (?,?,?,?,?)",
                                 (page.document_id, page.location, page.heading, page.text, int(page.scanned)))
      if self.fts:
        self.conn.execute("INSERT INTO pages_fts (rowid, heading, text) VALUES (?,?,?)",
                          (cursor.lastrowid, page.heading, page.text))
    return cursor.lastrowid

  def add_table(self, table: DocTable) -> int:
    with self.conn:
      cursor = self.conn.execute(
          "INSERT INTO doc_tables (document_id, location, title, rows, formulas) VALUES (?,?,?,?,?)",
          (table.document_id, table.location, table.title, json.dumps(table.rows, default=str),
           json.dumps(table.formulas) if table.formulas is not None else None))
    return cursor.lastrowid

  def add_geometry(self, item: GeometryItem) -> int:
    with self.conn:
      cursor = self.conn.execute(
          "INSERT INTO geometry (document_id, kind, layer, coordinates, attributes) VALUES (?,?,?,?,?)",
          (item.document_id, item.kind, item.layer, json.dumps(item.coordinates), json.dumps(item.attributes)))
    return cursor.lastrowid

  def add_image(self, image: ImageEntry) -> int:
    with self.conn:
      cursor = self.conn.execute("INSERT INTO images (document_id, page, region, path, note) VALUES (?,?,?,?,?)",
                                 (image.document_id, image.page, image.region, image.path, image.note))
    return cursor.lastrowid

  def document_by_path(self, path: str) -> Document | None:
    """The document entry for a path (intake uses it to skip unchanged files)."""
    row = self.conn.execute("SELECT * FROM documents WHERE path = ?", (path,)).fetchone()
    if not row:
      return None
    fields = {k: row[k] for k in row.keys() if k in Document.__dataclass_fields__ and k != "details"}
    return Document(**fields, details=json.loads(row["details"] or "{}"))

  # ------------------------------------------------------------------ records (written through the tools)
  def add_record(self, record: AnyRecord, confirmed: bool = False) -> RecordResult:
    """Adds a record after the source check (and, unless confirmed, the precedence warning); gives back its id, or a
    rejection with the reason or the warning to confirm."""
    # 1. Checked: its sources, then precedence.
    kind = KIND_OF[type(record)]
    reason, source_notes = self._source_check(record)
    if reason:
      return RecordResult(accepted=False, reason=reason)
    warning = "" if confirmed else self._precedence_warning(record)
    if warning:
      return RecordResult(accepted=False, warning=warning,
                          reason=f"{warning}; record it again with confirm = true to keep it")

    # 2. Stored, then what follows from it.
    prefix = KINDS[kind][1]
    count = self.conn.execute("SELECT COUNT(DISTINCT id) FROM records WHERE kind = ?", (kind,)).fetchone()[0]
    record_id = f"{prefix}-{count + 1}"
    self._insert_version(record_id, kind, 1, record)
    return RecordResult(accepted=True, record_id=record_id,
                        notes=source_notes + self._after_record(record_id, record))

  def update_record(self, record_id: str, changes: dict, confirmed: bool = False) -> RecordResult:
    """A new version with the changed fields, source-checked again; the old version is kept as history."""
    # 1. The current version, with the changes applied.
    row = self.conn.execute("SELECT kind, version, fields FROM records WHERE id = ? AND current = 1",
                            (record_id,)).fetchone()
    if not row:
      return RecordResult(accepted=False, reason=f"no record {record_id}")
    try:
      record = record_from_fields(row["kind"], {**json.loads(row["fields"]), **changes})
    except TypeError as exc:
      return RecordResult(accepted=False, reason=f"bad fields for a {row['kind']}: {exc}")

    # 2. Checked, then stored as the next version, then what follows from it.
    reason, source_notes = self._source_check(record)
    if reason:
      return RecordResult(accepted=False, reason=reason)
    warning = "" if confirmed else self._precedence_warning(record)
    if warning:
      return RecordResult(accepted=False, warning=warning,
                          reason=f"{warning}; record it again with confirm = true to keep it")
    self._insert_version(record_id, row["kind"], row["version"] + 1, record)
    return RecordResult(accepted=True, record_id=record_id,
                        notes=source_notes + self._after_record(record_id, record))

  def _source_check(self, record: AnyRecord) -> tuple[str, list[str]]:
    """("", notes for the model) when the record's sources hold; else (the reason, [])."""
    if isinstance(record, Requirement):
      return self._requirement_source(record)
    return self._source_problem(record), []

  def _requirement_source(self, requirement: Requirement) -> tuple[str, list[str]]:
    """One clause, then the original words found at the source and stored by code (PRD-11, D-34), then its limits.
    Decision (D-36): a close match is kept; a number in the quote that isn't in the page's words flags the record
    for the model and the review instead of refusing it."""
    # 1. One clause; then the page's words, or the refusal when nothing in the document matches.
    problem = requirement_problems(requirement)
    if problem:
      return problem, []
    match = find_source_text(self.conn, requirement)
    if match.problem:
      return match.problem, []
    requirement.source_text = match.text

    # 2. Found on another page of the document: the source points at the page the words are on.
    notes = []
    if match.page:
      notes.append(f"the quote is on {match.page}, not on the cited page {requirement.source.page}; the source page "
                   f"is set to {match.page}")
      requirement.source.page = match.page

    # 3. A quote number not in the page's words: kept, flagged, and the model told to check it.
    requirement.flag = NUMBER_DIFFERS if match.numbers else ""
    if match.numbers:
      notes.append(f"{NUMBER_DIFFERS}: the quote's {', '.join(match.numbers)} is not in the page's words "
                   f"\"{match.text}\" (kept as source_text). Check the number against the page, and update the "
                   "record if it is wrong")
    problem = limits_problems(requirement.limits, requirement.source_text)
    if not problem and self.compute and requirement.limits and not known_unit(requirement.limits.get("unit", "")):
      problem = f"limits unit {requirement.limits.get('unit')!r} is not a known unit (e.g. A, kV, ft, degC, USD/h)"
    return problem, notes

  def _source_problem(self, record: AnyRecord) -> str:
    """"" when the record's quotes are at their sources (or it needs none); else the reason."""
    if isinstance(record, Calculation) and self.compute:
      return self._calculation_problem(record)
    if isinstance(record, Fact):
      return check_quote(self.conn, record.source.document, record.source.page, record.quote)
    if isinstance(record, Finding):
      # A finding says what it should be: the findings list's correction column (run18 fix 1, Dec 12).
      if not str(record.correction or "").strip():
        return "a finding needs a correction: what the value or text should be"
      if not record.sources or len(record.sources) != len(record.quotes):
        return "a finding needs one quote per source"
      problems = [check_quote(self.conn, s.document, s.page, q) for s, q in zip(record.sources, record.quotes)]
      return "; ".join(p for p in problems if p)
    if isinstance(record, Decision) and record.source is not None:
      return check_quote(self.conn, record.source.document, record.source.page, record.quote)
    if isinstance(record, Reference):
      if record.status not in REFERENCE_STATUSES:
        return f"status must be one of {', '.join(REFERENCE_STATUSES)}"
      if record.status == "provided":
        return find_document(self.conn, record.document)[1]
      return ""
    if isinstance(record, Precedence):
      if record.status not in PRECEDENCE_STATUSES:
        return f"status must be one of {', '.join(PRECEDENCE_STATUSES)}"
      # With the stage prompts (V6_PLAN2) only governing documents are ranked, as the precedence prompt says.
      ranked = ("governing",) if self.solve_only else ("governing", "current")
      if record.status in ranked and not (isinstance(record.rank, int) and record.rank >= 1):
        return f"a {' or '.join(ranked)} document needs a rank (1 = highest)"
      doc_id, reason = find_document(self.conn, record.document)
      if doc_id is None:
        return reason
      return check_quote(self.conn, record.source.document, record.source.page, record.quote)
    return ""

  def _calculation_problem(self, calculation: Calculation) -> str:
    """The source check for a calculation, which has no quote (PRD-10 revision item 2): its inputs are recorded, its
    script is named, and a number has a known unit."""
    missing = [i for i in calculation.inputs if not self.conn.execute(
        "SELECT 1 FROM records WHERE id = ? AND current = 1", (i,)).fetchone()]
    if missing:
      return f"inputs not recorded: {', '.join(missing)} (record each input as a fact first, then name its id)"
    if not str(calculation.script).strip():
      return "name the script that computed it (its file, or solve)"
    if as_number(calculation.result) is not None and not known_unit(calculation.unit or "dimensionless"):
      return f"unit {calculation.unit!r} is not a known unit (e.g. A, kV, ft, degC, USD, USD/h; or dimensionless)"
    return ""

  # ------------------------------------------------------------------ precedence
  def _document_standing(self, document: str) -> sqlite3.Row | None:
    """A cited document's path, status and rank (None when it is not known)."""
    doc_id, _ = find_document(self.conn, document)
    if doc_id is None:
      return None
    return self.conn.execute("SELECT path, status, rank FROM documents WHERE id = ?", (doc_id,)).fetchone()

  def _precedence_warning(self, record: AnyRecord) -> str:
    """Why recording this needs a confirmation: its source is superseded, or the same fact name (or requirement
    clause) is already recorded from a better-ranked document. "" when none."""
    if not isinstance(record, (Requirement, Fact, Decision)) or getattr(record, "source", None) is None:
      return ""
    standing = self._document_standing(record.source.document)
    if standing is None:
      return ""
    # 1. A superseded source.
    if standing["status"] == "superseded":
      return f"{standing['path']} is marked superseded"
    # 2. The same thing already recorded from a better-ranked document.
    if standing["rank"] is None:
      return ""
    if isinstance(record, Fact):
      same = ("SELECT r.id, d.path, d.rank FROM records r JOIN documents d ON d.path = r.source_document OR "
              "d.path LIKE '%/' || r.source_document WHERE r.kind = 'fact' AND r.current = 1 AND "
              "LOWER(json_extract(r.fields, '$.name')) = LOWER(?) AND d.rank < ?")
      args = (record.name.strip(), standing["rank"])
    elif isinstance(record, Requirement) and record.source.clause:
      same = ("SELECT r.id, d.path, d.rank FROM records r JOIN documents d ON d.path = r.source_document OR "
              "d.path LIKE '%/' || r.source_document WHERE r.kind = 'requirement' AND r.current = 1 AND "
              "r.clause = ? AND d.rank < ?")
      args = (record.source.clause, standing["rank"])
    else:
      return ""
    better = self.conn.execute(same, args).fetchone()
    if better:
      return (f"{better['id']} already records this from {better['path']} (rank {better['rank']}), which ranks above "
              f"{standing['path']} (rank {standing['rank']})")
    return ""

  def _after_record(self, record_id: str, record: AnyRecord) -> list[str]:
    """What follows from a stored record: a precedence applied to its document; a conflicting fact found."""
    if isinstance(record, Precedence):
      doc_id, _ = find_document(self.conn, record.document)
      basis = {"document": record.source.document, "page": record.source.page, "clause": record.source.clause,
               "quote": record.quote}
      with self.conn:
        self.conn.execute("UPDATE documents SET status = ?, rank = ?, basis = ? WHERE id = ?",
                          (record.status, record.rank, json.dumps(basis), doc_id))
      return []
    if isinstance(record, Fact):
      return self._fact_conflicts(record_id, record)
    if isinstance(record, Calculation) and self.compute:
      return test_limits(self, record_id, record)
    return []

  def _fact_conflicts(self, record_id: str, fact: Fact) -> list[str]:
    """A note for each fact this one disagrees with (memory/fact_conflicts.py). Whether it is a real conflict is the
    model's call (D-71, D-24): code no longer records a finding itself; the pair is also ranked as a gap."""
    notes = []
    for c in fact_conflicts(self.conn, only_id=record_id):
      other = c.second_id if c.first_id == record_id else c.first_id
      notes.append(f"possible conflict with {other}: '{c.name}' is {c.first_value} ({c.first_document}) and "
                   f"{c.second_value} ({c.second_document}); record a finding, or a decision saying why they don't "
                   f"conflict, naming {c.first_id} and {c.second_id}")
    return notes

  def precedence_settled(self) -> bool:
    """Whether a document is marked governing, or a precedence_none decision records that none could be determined."""
    governing = self.conn.execute("SELECT 1 FROM documents WHERE status = 'governing' LIMIT 1").fetchone()
    decided = self.conn.execute("SELECT 1 FROM records WHERE kind = 'precedence_none' AND current = 1 "
                                "LIMIT 1").fetchone()
    return bool(governing or decided)

  def snapshot(self, path: str) -> None:
    """A consistent copy of the database at `path` (SQLite's backup), safe while this memory is open."""
    target = sqlite3.connect(path)
    with target:
      self.conn.backup(target)
    target.close()

  def _insert_version(self, record_id: str, kind: str, version: int, record: AnyRecord) -> None:
    """Stores one version and makes it the current one, in one transaction."""
    fields = dataclasses.asdict(record)
    source = getattr(record, "source", None) or (record.sources[0] if isinstance(record, Finding) else None)
    # A precedence record is about its document: that is its "work item" for filtering.
    wording = " ".join(str(fields.get(f, "")) for f in KINDS[kind][2])
    work_item = record.item_id if isinstance(record, WorkItem) else (
        record.document if isinstance(record, Precedence) else getattr(record, "work_item", ""))
    with self.conn:
      self.conn.execute("UPDATE records SET current = 0 WHERE id = ?", (record_id,))
      cursor = self.conn.execute(
          "INSERT INTO records (id, kind, version, current, work_item, status, source_document, source_page, clause,"
          " quote, quote_checked, wording, fields) VALUES (?,?,?,1,?,?,?,?,?,?,?,?,?)",
          (record_id, kind, version, work_item, getattr(record, "status", ""), source.document if source else "",
           source.page if source else "", source.clause if source else "",
           getattr(record, "quote", "") or " | ".join(getattr(record, "quotes", [])), int(source is not None),
           wording, json.dumps(fields)))
      if self.fts:
        self.conn.execute("INSERT INTO records_fts (rowid, wording) VALUES (?,?)", (cursor.lastrowid, wording))

  # ------------------------------------------------------------------ looking things up
  def search(self, query: SearchQuery) -> list[SearchHit]:
    """Pages and records matching the words and filters, short, each with its id and source."""
    hits: list[SearchHit] = []
    if query.kind in ("", "page") and query.words:
      hits += self._search_pages(query)
    if query.kind in ("", "table") and query.words:
      hits += self._search_tables(query)
    if query.kind not in ("page", "table"):
      hits += self._search_records(query)
    return hits[:query.limit]

  def _search_pages(self, query: SearchQuery) -> list[SearchHit]:
    doc_filter, args = ("AND d.path LIKE ?", ["%" + query.document]) if query.document else ("", [])
    if self.fts:
      rows = self.conn.execute(
          "SELECT p.id, p.location, p.heading, d.path, d.status, d.rank, "
          "snippet(pages_fts, 1, '[', ']', ' ... ', 24) AS snip "
          f"FROM pages_fts JOIN pages p ON p.id = pages_fts.rowid JOIN documents d ON d.id = p.document_id "
          f"WHERE pages_fts MATCH ? {doc_filter} ORDER BY {GOVERNING_FIRST}, pages_fts.rank LIMIT ?",
          [fts_terms(query.words), *args, query.limit]).fetchall()
    else:
      rows = self.conn.execute(
          "SELECT p.id, p.location, p.heading, d.path, d.status, d.rank, SUBSTR(p.text, 1, ?) AS snip FROM pages p "
          f"JOIN documents d ON d.id = p.document_id WHERE p.text LIKE ? {doc_filter} ORDER BY {GOVERNING_FIRST} "
          "LIMIT ?", [SNIPPET_CHARS, "%" + query.words + "%", *args, query.limit]).fetchall()
    return [SearchHit(item_id=f"page-{r['id']}", kind="page", title=r["heading"] or r["location"],
                      snippet=r["snip"], source=f"{r['path']} {r['location']}{standing_label(r)}") for r in rows]

  def _search_tables(self, query: SearchQuery) -> list[SearchHit]:
    rows = self.conn.execute(
        "SELECT t.id, t.location, t.title, d.path FROM doc_tables t JOIN documents d ON d.id = t.document_id "
        "WHERE t.title LIKE ? AND d.path LIKE ? LIMIT ?",
        ("%" + query.words + "%", "%" + query.document, query.limit)).fetchall()
    return [SearchHit(item_id=f"table-{r['id']}", kind="table", title=r["title"], snippet="",
                      source=f"{r['path']} {r['location']}") for r in rows]

  def _search_records(self, query: SearchQuery) -> list[SearchHit]:
    # 1. The filters, as SQL.
    where, args = ["r.current = 1"], []
    for column, value in (("r.kind", query.kind), ("r.work_item", query.work_item), ("r.status", query.status),
                          ("r.clause", query.clause)):
      if value:
        where.append(f"{column} = ?")
        args.append(value)
    if query.document:
      where.append("r.source_document LIKE ?")
      args.append("%" + query.document)

    # 2. The words: full-text where available, else a scan.
    joined = ("LEFT JOIN documents d ON d.id = (SELECT id FROM documents WHERE path = r.source_document OR "
              "path LIKE '%/' || r.source_document LIMIT 1)")
    if query.words and self.fts:
      sql = (f"SELECT r.*, d.status, d.rank FROM records_fts JOIN records r ON r.row = records_fts.rowid {joined} "
             f"WHERE records_fts MATCH ? AND {' AND '.join(where)} ORDER BY {GOVERNING_FIRST}, records_fts.rank LIMIT ?")
      args = [fts_terms(query.words), *args]
    else:
      if query.words:
        where.append("r.wording LIKE ?")
        args.append("%" + query.words + "%")
      sql = (f"SELECT r.*, d.status, d.rank FROM records r {joined} WHERE {' AND '.join(where)} "
             f"ORDER BY {GOVERNING_FIRST}, r.row LIMIT ?")
    rows = self.conn.execute(sql, [*args, query.limit]).fetchall()
    return [hit_from_record(r) for r in rows]

  def get(self, item_id: str) -> RecordView:
    """One record, page or table in full, with its source and history."""
    # 1. A page or a table.
    prefix, _, number = item_id.partition("-")
    if prefix in ("page", "table") and number.isdigit():
      table = "pages" if prefix == "page" else "doc_tables"
      row = self.conn.execute(f"SELECT t.*, d.path FROM {table} t JOIN documents d ON d.id = t.document_id "
                              "WHERE t.id = ?", (int(number),)).fetchone()
      if not row:
        raise KeyError(f"no {item_id}")
      fields = {k: row[k] for k in row.keys() if k not in ("path",)}
      return RecordView(item_id=item_id, kind=prefix, fields=fields, source=f"{row['path']} {row['location']}")

    # 2. A record, with its earlier versions.
    rows = self.conn.execute("SELECT * FROM records WHERE id = ? ORDER BY version", (item_id,)).fetchall()
    if not rows:
      raise KeyError(f"no {item_id}")
    current = rows[-1]
    return RecordView(item_id=item_id, kind=current["kind"], fields=json.loads(current["fields"]),
                      source=source_text(current), quote_checked=bool(current["quote_checked"]),
                      history=[{"version": r["version"], **json.loads(r["fields"])} for r in rows[:-1]])

  def list_records(self, query: SearchQuery) -> list[SearchHit]:
    """Every record matching the filters (words optional), as a short table."""
    return self._search_records(query)

  def query(self, sql: str, limit: int) -> QueryResult:
    """Read-only SQL on a read-only connection; at most `limit` rows."""
    path = os.path.join(self.folder, "memory.db")
    reader = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
      cursor = reader.execute(sql)
      rows = cursor.fetchmany(limit + 1)
      columns = [c[0] for c in cursor.description or []]
      return QueryResult(columns=columns, rows=[list(r) for r in rows[:limit]], capped=len(rows) > limit)
    except sqlite3.Error as exc:
      return QueryResult(columns=[], rows=[], error=str(exc))
    finally:
      reader.close()

  def schema_text(self) -> str:
    return schema.SCHEMA_TEXT

  # ------------------------------------------------------------------ the plan (a priority queue)
  def plan(self, change: PlanChange) -> PlanItem:
    """Adds, updates, reorders or blocks a plan item; gives back the item as it now is."""
    fields = dict(change.fields)
    with self.conn:
      # 1. A new item, numbered after the last one.
      if change.action == "add":
        item_id = self._insert_plan_item("", fields)
      # 2. A change to an existing item.
      else:
        item_id = change.item_id
        if not self.conn.execute("SELECT 1 FROM plan_items WHERE id = ?", (item_id,)).fetchone():
          raise KeyError(f"no plan item {item_id}")
        if change.action == "block":
          fields["status"] = "blocked"
        for column in ("text", "status", "priority", "work_item", "note", "kind", "round", "step", "carried",
                       "pass_name", "cap", "calls_used", "gap"):
          if column in fields:
            self.conn.execute(f"UPDATE plan_items SET {column} = ? WHERE id = ?", (fields[column], item_id))
        for column in LIST_FIELDS:
          if column in fields:
            self.conn.execute(f"UPDATE plan_items SET {column} = ? WHERE id = ?",
                              (json.dumps(as_list(fields[column])), item_id))
    return item_from_row(self.conn.execute("SELECT * FROM plan_items WHERE id = ?", (item_id,)).fetchone())

  def add_plan_item(self, item_id: str, fields: dict[str, Any]) -> PlanItem:
    """Adds a plan item under the id given (the plan step with V6_PLAN2: I0, I1, ... as the plan names them)."""
    with self.conn:
      if self.conn.execute("SELECT 1 FROM plan_items WHERE id = ?", (item_id,)).fetchone():
        raise KeyError(f"plan item {item_id} exists already")
      self._insert_plan_item(item_id, dict(fields))
    return item_from_row(self.conn.execute("SELECT * FROM plan_items WHERE id = ?", (item_id,)).fetchone())

  def remove_plan_items(self, item_ids: list[str]) -> None:
    """Removes plan items (a plan submitted again replaces the items of the one before)."""
    with self.conn:
      self.conn.executemany("DELETE FROM plan_items WHERE id = ?", [(i,) for i in item_ids])

  def _insert_plan_item(self, item_id: str, fields: dict[str, Any]) -> str:
    """One new plan row; its id is the one given, or plan-<seq>. Gives back the id."""
    seq = self.conn.execute("SELECT COALESCE(MAX(seq), 0) FROM plan_items").fetchone()[0] + 1
    item_id = item_id or f"plan-{seq}"
    self.conn.execute(
        "INSERT INTO plan_items (id, seq, text, status, priority, work_item, note, kind, round, step, "
        "pass_name, cap, calls_used, gap, depends_on, serves, steps, inputs, outputs, criteria) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (item_id, seq, fields.get("text", ""), fields.get("status", "pending"), int(fields.get("priority", 0)),
         fields.get("work_item", ""), fields.get("note", ""), fields.get("kind", "work"),
         int(fields.get("round", 0)), int(fields.get("step", 0)), fields.get("pass_name", ""),
         int(fields.get("cap") or 0), int(fields.get("calls_used") or 0), fields.get("gap", ""),
         *[json.dumps(as_list(fields.get(name))) for name in LIST_FIELDS]))
    return item_id

  def next_ready(self) -> PlanItem | None:
    """Open errors and failed hard requirements first, then the highest-priority ready plan item."""
    return next_ready(self.conn)

  def plan_update(self, item_id: str, fields: dict) -> PlanItem:
    """A change to one plan item's fields (the loop's own updates: status, step, note)."""
    return self.plan(PlanChange("update", item_id, fields))

  def plan_items(self) -> list[PlanItem]:
    """The whole plan, in the order the queue takes it."""
    return plan_order(self.conn)

  def next_plan_item(self, pass_name: str | None = None, only: set[str] | None = None,
                     lowest_first: bool = False, blocked_holds: bool = False) -> PlanItem | None:
    """The next work or fix item to run (the loop's choice of what to work on): of one pass, and among some ids,
    when given; lowest_first: priority 1 first, and blocked_holds: a blocked dependency holds (the plan of V6_PLAN2)."""
    return next_plan_item(self.conn, pass_name, only, lowest_first, blocked_holds)

  def plan_item(self, item_id: str) -> PlanItem | None:
    row = self.conn.execute("SELECT * FROM plan_items WHERE id = ?", (item_id,)).fetchone()
    return item_from_row(row) if row else None

  # ------------------------------------------------------------------ what happened
  def log_action(self, action: ActionEntry) -> int:
    with self.conn:
      return self.conn.execute(
          "INSERT INTO actions (step, call_id, tool, inputs_short, outcome, artifact_path, duration_s) "
          "VALUES (?,?,?,?,?,?,?)", (action.step, action.call_id, action.tool, action.inputs_short, action.outcome,
                                     action.artifact_path, action.duration_s)).lastrowid

  def log_error(self, error: ErrorEntry) -> int:
    with self.conn:
      return self.conn.execute(
          "INSERT INTO errors (step, tool, key, message, status, resolution) VALUES (?,?,?,?,?,?)",
          (error.step, error.tool, error.key, error.message, error.status, error.resolution)).lastrowid

  def resolve_errors(self, tool: str, key: str, resolution: str) -> int:
    """Closes the open errors of the same tool and key; gives back how many were closed."""
    with self.conn:
      return self.conn.execute("UPDATE errors SET status = 'resolved', resolution = ? WHERE tool = ? AND key = ? "
                               "AND status = 'open'", (resolution, tool, key)).rowcount

  def log_app_action(self, action: AppAction) -> int:
    with self.conn:
      return self.conn.execute(
          "INSERT INTO app_actions (app, action, target, content_short, step, result) VALUES (?,?,?,?,?,?)",
          (action.app, action.action, action.target, action.content_short, action.step, action.result)).lastrowid

  def find_app_action(self, app: str, action: str, target: str, content: str) -> AppAction | None:
    row = self.conn.execute("SELECT * FROM app_actions WHERE app = ? AND action = ? AND target = ? AND "
                            "content_short = ? ORDER BY id LIMIT 1", (app, action, target, content)).fetchone()
    if not row:
      return None
    return AppAction(app=row["app"], action=row["action"], target=row["target"], content_short=row["content_short"],
                     step=row["step"], result=row["result"])

  def set_deliverable(self, deliverable: DeliverableEntry) -> None:
    with self.conn:
      self.conn.execute("INSERT OR REPLACE INTO deliverables (name, format, expected, status, check_result) "
                        "VALUES (?,?,?,?,?)", (deliverable.name, deliverable.format, json.dumps(deliverable.expected),
                                               deliverable.status, deliverable.check_result))

  def deliverables(self) -> list[DeliverableEntry]:
    """Every deliverable entry (deliverable preparation reads them)."""
    return [DeliverableEntry(name=r["name"], format=r["format"], expected=json.loads(r["expected"] or "{}"),
                             status=r["status"], check_result=r["check_result"] or "")
            for r in self.conn.execute("SELECT * FROM deliverables ORDER BY name")]

  # ------------------------------------------------------------------ views and checkpoint
  def write_views(self, budget: dict) -> ViewFiles:
    """Regenerates state.json (at most 1,000 tokens) and summary.md (capped) from the tables."""
    state, summary = views.state_json(self.conn, budget), views.summary_md(self.conn)
    paths = os.path.join(self.folder, "state.json"), os.path.join(self.folder, "summary.md")
    for path, text in zip(paths, (state, summary)):
      write_atomically(path, text)
    return ViewFiles(state_path=paths[0], summary_path=paths[1], state_tokens=len(state) // views.CHARS_PER_TOKEN,
                     summary_tokens=len(summary) // views.CHARS_PER_TOKEN)

  def save_checkpoint(self, loop_state: dict) -> None:
    write_atomically(os.path.join(self.folder, "checkpoint.json"), json.dumps(loop_state))

  def load_checkpoint(self) -> dict | None:
    path = os.path.join(self.folder, "checkpoint.json")
    if not os.path.exists(path):
      return None
    with open(path, encoding="utf8") as f:
      return json.load(f)

  def export(self) -> dict[str, Any]:
    """The records the model's scripts read (requirements, facts, work items), current versions only."""
    out: dict[str, list] = {"requirements": [], "facts": [], "work_items": []}
    for row in self.conn.execute("SELECT id, kind, fields FROM records WHERE current = 1 AND kind IN "
                                 "('requirement', 'fact', 'work_item') ORDER BY row"):
      key = {"requirement": "requirements", "fact": "facts", "work_item": "work_items"}[row["kind"]]
      out[key].append({"id": row["id"], **json.loads(row["fields"])})
    return out


# ---------------------------------------------------------------------------------------------- helpers
def known_unit(text: str) -> bool:
  """Whether the units registry knows the unit; loaded only when used (the runtime is on), so a run with it off
  never imports pint."""
  from ..runtime.blocks.units import known_unit as registry_knows  # pylint: disable=import-outside-toplevel
  return registry_knows(text)


def fts_terms(words: str) -> str:
  """The words as an FTS5 query: each one quoted (so "3-2.11" or "and" are searched as text), all required."""
  return " ".join('"' + w.replace('"', '""') + '"' for w in words.split())


def record_from_fields(kind: str, fields: dict[str, Any]) -> AnyRecord:
  """A record entity from its stored fields (sources rebuilt as Source objects)."""
  fields = dict(fields)
  # applies_to is the register's name for the work items a requirement binds; it wins over a stored work_item, as on
  # an update (an update with applies_to was refused on Dec 9).
  if "applies_to" in fields:
    fields["work_item"] = fields.pop("applies_to")
  # Cites as {document, clause}; a cite given as one string is kept as its text.
  if "cites" in fields:
    fields["cites"] = [c if isinstance(c, dict) else {"text": str(c)} for c in (fields["cites"] or [])]
  if isinstance(fields.get("work_item"), list):
    fields["work_item"] = ", ".join(str(w) for w in fields["work_item"])
  # A clause given beside the source, not inside it (11 requirements were refused for it on Dec 8): moved into it.
  cls = KINDS[kind][0]
  if "clause" in fields and "clause" not in cls.__dataclass_fields__ and isinstance(fields.get("source"), dict):
    clause = fields.pop("clause")
    fields["source"] = {**fields["source"], "clause": fields["source"].get("clause") or clause}
  if isinstance(fields.get("source"), dict):
    fields["source"] = Source(**fields["source"])
  if "sources" in fields:
    fields["sources"] = [Source(**s) if isinstance(s, dict) else s for s in fields["sources"]]
  # Quotes as text: models sometimes send {"quote": "..."} for each (the Dec 2 run crashed on it).
  if "quotes" in fields:
    fields["quotes"] = [str(q.get("quote") or q.get("text") or "") if isinstance(q, dict) else str(q)
                        for q in fields["quotes"]]
  if isinstance(fields.get("quote"), dict):
    fields["quote"] = str(fields["quote"].get("quote") or fields["quote"].get("text") or "")
  if kind == "decision" and fields.get("source") is None:
    fields["source"] = None
  return KINDS[kind][0](**fields)


def source_text(row: sqlite3.Row) -> str:
  parts = [row["source_document"], row["source_page"], row["clause"]]
  return " ".join(p for p in parts if p)


# Search order: governing documents first, then by rank (unranked last), superseded documents at the end.
GOVERNING_FIRST = ("CASE d.status WHEN 'governing' THEN 0 WHEN 'superseded' THEN 2 ELSE 1 END, "
                   "COALESCE(d.rank, 999)")


def standing_label(row: sqlite3.Row) -> str:
  """" [GOVERNING]" or " [SUPERSEDED]" after a hit's source, so the model sees it at a glance; "" otherwise."""
  status = row["status"] if "status" in row.keys() else ""
  return f" [{status.upper()}]" if status in ("governing", "superseded") else ""


def hit_from_record(row: sqlite3.Row) -> SearchHit:
  return SearchHit(item_id=row["id"], kind=row["kind"], title=row["wording"][:SNIPPET_CHARS],
                   snippet=(row["quote"] or "")[:SNIPPET_CHARS], source=source_text(row) + standing_label(row))


def write_atomically(path: str, text: str) -> None:
  """Writes to a temporary file, then swaps it in, so a crash never leaves a half-written file."""
  temporary = path + ".tmp"
  with open(temporary, "w", encoding="utf8") as f:
    f.write(text)
  os.replace(temporary, path)
