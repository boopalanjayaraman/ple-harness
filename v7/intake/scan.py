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
"""Phase 3: the chunk scan (3a), the batch quote check (3b, verify.py) and the 1-hop reference promotion (3c).

Decisions:
  - 3a: prose documents with scan_needed = 1 in chunks of chunk_pages with a one-page overlap; spreadsheets only
    through their confirmed prose cells, as "[Sheet!R<row>C<col> | header]: text" blocks chunked by characters.
    Every call is stateless (no chat history), at most chunk_concurrency at once.
  - Bisect-on-truncation: a chunk whose reply is cut off at the output limit or is not valid JSON is split in half and
    each half is tried once; each split is counted in intake_telemetry.retries_or_splits. A half that fails again
    is given up and counted as a failed chunk.
  - 3b runs per document over all its chunks' rows together, so overlap duplicates are seen and dropped.
  - 3c (Wave 2, strictly one hop): cited names are matched to the task's files. A cited, unscanned, small prose file
    that is neither superseded nor irrelevant is scanned whole once (scan_scope "all_pages"). A file deferred as a
    large reference is never scanned whole: the reference is logged as deferred (scan_scope "deferred:fts_only");
    scanning only the cited section (the section slicer) is Phase B, not built. Names cited by promoted files are
    matched but never promoted.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from typing import Any

from v6.memory.memory import Memory

from .. import prompts
from ..entities import ScanJob, ScanResult, V7Settings
from .calls import IntakeCaller, read_json
from .schema import EXTRACTED_TABLES
from .router import promotable, route_document
from .verify import dedupe, doc_parts, prose_cells, verify_row

ANSWER_KEYS = {"requirements": "extracted_requirements", "criteria": "extracted_criteria",
               "project_info": "extracted_project_info", "conflicts": "extracted_conflicts",
               "refs": "extracted_refs"}
COLUMNS = {
    "extracted_requirements": ("page", "cell_ref", "source_kind", "clause_or_section", "category", "subject",
                               "requirement_text", "value", "unit", "condition_or_exc", "hard_or_soft",
                               "verbatim_quote", "quote_verified", "matched_passage", "doc_status"),
    "extracted_criteria": ("page", "cell_ref", "source_kind", "clause_or_section", "parameter", "min_val", "max_val",
                           "value", "unit", "condition_or_exc", "verbatim_quote", "quote_verified", "matched_passage"),
    "extracted_project_info": ("page", "cell_ref", "source_kind", "topic", "key_name", "value", "unit",
                               "condition_or_exc", "verbatim_quote", "quote_verified", "matched_passage"),
}
FTS_TEXT = {"extracted_requirements": ("subject", "requirement_text", "value", "unit", "condition_or_exc",
                                       "verbatim_quote"),
            "extracted_criteria": ("parameter", "min_val", "max_val", "value", "unit", "condition_or_exc",
                                   "verbatim_quote"),
            "extracted_project_info": ("topic", "key_name", "value", "unit", "condition_or_exc", "verbatim_quote"),
            "extracted_conflicts": ("topic", "summary", "doc_a_quote", "doc_b_quote")}


class Scanner:

  def __init__(self, memory: Memory, caller: IntakeCaller, settings: V7Settings, phase: str = "chunk_scan"):
    self.memory, self.caller, self.settings, self.phase = memory, caller, settings, phase
    self.splits = 0
    self.failed_chunks = 0

  async def run(self) -> None:
    """3a and 3b over every document routed to the scan, then 3c once."""
    first = [r["document_id"] for r in self.memory.conn.execute(
        "SELECT document_id FROM triage_cards WHERE scan_needed = 1 ORDER BY document_id")]
    await self.scan_documents(first)
    promoted = self.promote_refs(set(first))
    if promoted:
      await self.scan_documents(promoted)
      self.promote_refs(set(first) | set(promoted), match_only=True)

  async def scan_documents(self, doc_ids: list[int]) -> None:
    """Each document's chunks scanned in parallel, then its rows checked and stored."""
    results = await asyncio.gather(*(self.scan_document(d) for d in doc_ids))
    for doc_id, rows in zip(doc_ids, results):
      self.store(doc_id, rows)

  # ------------------------------------------------------------------------------------------ 3a
  def jobs_for(self, doc_id: int) -> list[ScanJob]:
    """A document's chunks: page chunks with overlap, or prose-cell chunks by characters."""
    doc = self.memory.conn.execute("SELECT d.*, t.prose_targets_json FROM documents d JOIN triage_cards t "
                                   "ON t.document_id = d.id WHERE d.id = ?", (doc_id,)).fetchone()
    targets = json.loads(doc["prose_targets_json"] or "[]")
    status = doc["status"] or "unknown"
    # 1. Spreadsheet prose cells, chunked by characters.
    if targets:
      jobs, part, size = [], [], 0
      for ref, header, text in prose_cells(self.memory, doc_id, targets):
        block = f"[{ref} | {header}]: {text}"
        if part and size + len(block) > self.settings.chunk_cell_chars:
          jobs.append(ScanJob(doc_id, doc["path"], "cell_prose", part, doc_status=status))
          part, size = [], 0
        part.append((ref, block))
        size += len(block)
      if part:
        jobs.append(ScanJob(doc_id, doc["path"], "cell_prose", part, doc_status=status))
      return jobs
    # 2. Pages, chunk_pages at a time, overlapping by chunk_overlap_pages.
    parts = [(n, text) for n, text, _ in doc_parts(self.memory, doc_id, (doc["kind"] or "").lower())]
    size = max(1, self.settings.chunk_pages)
    step = max(1, size - self.settings.chunk_overlap_pages)
    jobs = []
    for start in range(0, len(parts), step):
      jobs.append(ScanJob(doc_id, doc["path"], "prose_page", parts[start:start + size], doc_status=status))
      if start + size >= len(parts):
        break
    return jobs

  async def scan_document(self, doc_id: int) -> list[tuple[str, dict[str, Any]]]:
    """All rows from a document's chunks, each chunk bisected once if it comes back cut off or unreadable."""
    rows: list[tuple[str, dict[str, Any]]] = []
    for result in await asyncio.gather(*(self.scan_job(job) for job in self.jobs_for(doc_id))):
      rows += result
    return rows

  async def scan_job(self, job: ScanJob) -> list[tuple[str, dict[str, Any]]]:
    result = await self.scan_once(job)
    if result.ok:
      return flatten(result, job)
    # Bisect-on-truncation: split in half and try each half once.
    if result.cut_or_invalid and job.split == 0 and len(job.parts) > 1:
      self.splits += 1
      half = len(job.parts) // 2
      halves = [ScanJob(job.document_id, job.path, job.source_kind, job.parts[:half], 1, job.doc_status),
                ScanJob(job.document_id, job.path, job.source_kind, job.parts[half:], 1, job.doc_status)]
      rows = []
      for one in await asyncio.gather(*(self.scan_once(h) for h in halves)):
        if one.ok:
          rows += flatten(one, job)
        else:
          self.failed_chunks += 1
      return rows
    self.failed_chunks += 1
    return []

  async def scan_once(self, job: ScanJob) -> ScanResult:
    """One stateless call over one chunk."""
    if job.source_kind == "cell_prose":
      body = "\n".join(block for _, block in job.parts)
    else:
      body = "\n\n".join(f"=== page {n} ===\n{text}" for n, text in job.parts)
    content = f"## Document\n{job.path} (standing: {job.doc_status})\n\n## Text\n{body}"
    text, finish, ok = await self.caller.call(self.phase, prompts.CHUNK_SCAN, content, tag=f"d{job.document_id}")
    if not ok:
      return ScanResult(ok=False, error="no answer")
    answer = read_json(text)
    if finish == "length" or answer is None:
      return ScanResult(ok=False, cut_or_invalid=True, error="cut off" if finish == "length" else "not JSON")
    return ScanResult(rows={key: [r for r in answer.get(key) or [] if isinstance(r, dict)] for key in ANSWER_KEYS})

  # ------------------------------------------------------------------------------------------ 3b and storing
  def store(self, doc_id: int, rows: list[tuple[str, dict[str, Any]]]) -> None:
    """A document's rows: overlap duplicates dropped, quotes checked, then written with their FTS entries."""
    doc = self.memory.conn.execute("SELECT d.kind, d.status, t.prose_targets_json FROM documents d JOIN triage_cards t "
                                   "ON t.document_id = d.id WHERE d.id = ?", (doc_id,)).fetchone()
    parts = doc_parts(self.memory, doc_id, (doc["kind"] or "").lower())
    cells = prose_cells(self.memory, doc_id, json.loads(doc["prose_targets_json"] or "[]"))
    with self.memory.conn:
      for table, row in dedupe(rows):
        if table != "extracted_refs":
          verify_row(table, row, parts, cells)
        self.insert(doc_id, doc["status"] or "unknown", table, row)

  def insert(self, doc_id: int, status: str, table: str, row: dict[str, Any]) -> None:
    conn = self.memory.conn
    if table == "extracted_refs":
      conn.execute("INSERT INTO extracted_refs (source_doc_id, source_page, cited_name, cited_clause) VALUES (?,?,?,?)",
                   (doc_id, as_int(row.get("page")), text(row.get("cited_name")), text(row.get("cited_clause"))))
      return
    if table == "extracted_conflicts":
      values = (doc_id, as_int(row.get("doc_a_page")), text(row.get("doc_a_cell_ref")), text(row.get("doc_a_quote")),
                doc_id, as_int(row.get("doc_b_page")), text(row.get("doc_b_cell_ref")), text(row.get("doc_b_quote")),
                text(row.get("topic")), text(row.get("summary")), int(row.get("quote_verified") or 0))
      cursor = conn.execute("INSERT INTO extracted_conflicts (doc_a_id, doc_a_page, doc_a_cell_ref, doc_a_quote, "
                            "doc_b_id, doc_b_page, doc_b_cell_ref, doc_b_quote, topic, summary, quote_verified) "
                            "VALUES (?,?,?,?,?,?,?,?,?,?,?)", values)
    else:
      row = {**row, "doc_status": status, "page": as_int(row.get("page")),
             "quote_verified": int(row.get("quote_verified") or 0)}
      columns = COLUMNS[table]
      cursor = conn.execute(f"INSERT INTO {table} (document_id, {', '.join(columns)}) VALUES "
                            f"({', '.join('?' * (len(columns) + 1))})",
                            (doc_id, *[row[c] if c in ("page", "quote_verified") else text(row.get(c))
                                       for c in columns]))
    # The FTS entry, so search finds the row.
    try:
      conn.execute("INSERT INTO extracted_fts (table_name, row_id, document_id, clause_or_section, text) "
                   "VALUES (?,?,?,?,?)", (table, cursor.lastrowid, doc_id, text(row.get("clause_or_section")),
                                          " ".join(text(row.get(f)) for f in FTS_TEXT[table])))
    except Exception:  # pylint: disable=broad-except
      pass   # no FTS5 in this SQLite: query still reads the rows

  # ------------------------------------------------------------------------------------------ 3c
  def promote_refs(self, scanned: set[int], match_only: bool = False) -> list[int]:
    """Wave 2: cited names matched to files; small cited prose files promoted (unless match_only); references to
    deferred large files logged. Gives back the documents promoted."""
    docs = self.memory.conn.execute(
        "SELECT d.id, d.path, d.title, d.kind, d.status, d.extraction, d.details, t.* FROM documents d "
        "LEFT JOIN triage_cards t ON t.document_id = d.id").fetchall()
    promoted: list[int] = []
    with self.memory.conn:
      for ref in self.memory.conn.execute("SELECT id, cited_name, source_doc_id FROM extracted_refs "
                                          "WHERE resolved_doc_id IS NULL").fetchall():
        target = match_document(ref["cited_name"], docs, ref["source_doc_id"])
        if target is None:
          continue
        status = target["status"] or "unknown"
        scope, promote = None, False
        # 1. Already scanned, superseded or irrelevant: matched only.
        if target["id"] in scanned or target["id"] in promoted or status in ("superseded", "irrelevant"):
          pass
        # 2. A deferred large reference: never scanned whole; the reference is logged as deferred.
        elif target["route_lane"] == "FTS_ONLY_DEFER_TO_WAVE2":
          scope = "deferred:fts_only"
        # 3. A small prose file not scanned yet: scanned whole once (not on the second hop).
        elif not match_only and promotable(route_document(self.memory, target, status, self.settings),
                                           (target["kind"] or "").lower(), self.settings):
          scope, promote = "all_pages", True
        self.memory.conn.execute("UPDATE extracted_refs SET resolved_doc_id = ?, promoted_for_scan = ?, "
                                 "scan_scope = ? WHERE id = ?", (target["id"], int(promote), scope, ref["id"]))
        if promote:
          promoted.append(target["id"])
          self.memory.conn.execute("UPDATE triage_cards SET scan_needed = 1, route_lane = 'LLM_SCAN_FULL', "
                                   "routing_reason = 'promoted: cited by a scanned file (1 hop)' "
                                   "WHERE document_id = ?", (target["id"],))
    return promoted

  def count_rows(self) -> dict[str, int]:
    return {t: self.memory.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in EXTRACTED_TABLES}


def stem(name: str) -> str:
  """A name in comparable form: no folder, no extension, lower case, words only."""
  name = os.path.basename(str(name or ""))
  name = re.sub(r"\.[a-z0-9]{2,4}$", "", name, flags=re.I)
  return " ".join(re.findall(r"[a-z0-9]+", name.lower()))


def match_document(cited: str, docs: list[Any], source_id: int) -> Any | None:
  """The task file a cited name refers to: its file name (or title) found in the citation, or the citation in it;
  the longest such name wins. None when no file matches."""
  wanted = stem(cited)
  if len(wanted) < 4:
    return None
  best, best_len = None, 0
  for doc in docs:
    if doc["id"] == source_id:
      continue
    for name in (stem(doc["path"]), stem(doc["title"] or "")):
      if len(name) >= 4 and (f" {name} " in f" {wanted} " or f" {wanted} " in f" {name} ") and len(name) > best_len:
        best, best_len = doc, len(name)
  return best


def flatten(result: ScanResult, job: ScanJob) -> list[tuple[str, dict[str, Any]]]:
  """(table, row) pairs from one chunk's answer; conflicts' keys renamed to the table's."""
  rows = []
  for key, table in ANSWER_KEYS.items():
    for row in result.rows.get(key, []):
      if table == "extracted_conflicts":
        row = {"doc_a_page": row.get("page_a"), "doc_a_cell_ref": row.get("cell_ref_a"),
               "doc_a_quote": row.get("quote_a"), "doc_b_page": row.get("page_b"),
               "doc_b_cell_ref": row.get("cell_ref_b"), "doc_b_quote": row.get("quote_b"),
               "topic": row.get("topic"), "summary": row.get("summary")}
      elif table != "extracted_refs":
        row = {**row, "source_kind": job.source_kind}
      rows.append((table, row))
  return rows


def as_int(value: Any) -> int | None:
  try:
    return int(value)
  except (TypeError, ValueError):
    return None


def text(value: Any) -> str:
  if value is None:
    return ""
  return value if isinstance(value, str) else json.dumps(value) if isinstance(value, (list, dict)) else str(value)
