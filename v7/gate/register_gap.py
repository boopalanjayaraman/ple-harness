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
"""The register coverage check (D-107 item (a), draft): which governing clauses and answered RFIs the delivered
register does not cite. Code only, no model call.

Decisions (Boopalan, Dec 19):
  - The keys are distinct (document, clause) pairs, not extracted rows: a clause with 15 extracted rows is one key.
    Clause labels are cut to two levels (3.6.2 counts as 3.6). Sources: every document whose standing is
    governing, and every answered RFI of an RFI log (one key per RFI, however intake filed its rows). Withdrawn,
    cancelled or void RFIs are left out.
  - A register row cites a key when it names the document and the clause, or a range or dotted parent clause
    holding it (5.1-5.3 holds 5.2; 4.3 holds 4.3.2; a sub-clause 3.6.2 also counts for 3.6). A row that names the
    document but only a whole Part, Section, Chapter or bare number, or no clause at all, makes the key
    "whole_part_only". Otherwise the key is "uncited". Numbers joined to a letter or hyphen ("Table 3-1",
    "B-2.1") belong to another numbering and are not read as clauses.
  - Documents are matched by the distinctive tokens of their file names (with a digit, or capitals of three
    letters or more; revision, version and year tokens left out), in the register's document cell with spaces and
    punctuation removed. Each document of a multi-document cell ("A; B") is paired with the clause cell's part at
    the same place; when the counts differ, the whole clause cell goes with each.
  - The check runs only when a delivered workbook has a register table: a sheet with a document column and a
    clause column in its first rows. It never blocks: the gap list goes back to the worker once, who may answer
    N/A with a reason, and what is left goes to the verifier as a checklist.
  - Limits: only spreadsheet registers (xlsx, also inside a zip) are read; a register in a report's text is not.
"""

from __future__ import annotations

import io
import json
import os
import re
import sqlite3
import zipfile
from dataclasses import dataclass, field

import openpyxl

DOC_HEADER = re.compile(r"\b(document|source|reference|standard|basis|citation)", re.I)
CLAUSE_HEADER = re.compile(r"\b(clause|section|para(graph)?|article|item|ref\b)", re.I)
NUMBER = r"\d+(?:\.\d+)*"
DOTTED = r"\d+(?:\.\d+)+"
# file-name tokens that do not tell documents apart: revisions, versions, editions and years
GENERIC_TOKEN = re.compile(r"^(rev|r|v|ver|version|ed|edition|chg|change|c)\d+[a-z]?$|^(19|20)\d\d$")
PART = re.compile(r"\b(?:part|section|chapter|division|div\.?)\s+(\d+)\b", re.I)
LEADING = re.compile(rf"^\s*(?:§|section|clause|para(?:graph)?\.?|article|item)?\s*({NUMBER})", re.I)
CLOSED_OUT = re.compile(r"\b(withdrawn|cancel+ed|void)\b", re.I)
RESPONSE_HEADER = re.compile(r"response|answer|reply|resolution", re.I)
STATUS_HEADER = re.compile(r"status", re.I)
SKIP_STANDING = ("superseded", "irrelevant")


@dataclass
class Key:
  doc_id: int
  doc: str                 # the file name
  key: str                 # a clause number (two levels), an RFI id, or a short label
  kind: str                # clause | rfi
  subject: str = ""        # a few words from intake's row (or the RFI's question)
  rows: int = 0            # extracted rows behind it
  state: str = "uncited"   # cited | whole_part_only | uncited


@dataclass
class GapReport:
  register: str = ""                   # "<file> / <sheet>", "" when no register table was found
  register_rows: int = 0
  keys: list[Key] = field(default_factory=list)

  @property
  def gaps(self) -> list[Key]:
    return [k for k in self.keys if k.state != "cited"]

  def counts(self) -> dict[str, int]:
    out = {"keys": len(self.keys), "cited": 0, "whole_part_only": 0, "uncited": 0}
    for k in self.keys:
      out[k.state] += 1
    return out

  def text(self) -> str:
    """The compact gap list: one line per document, each gap with a few words of its subject."""
    lines = []
    for doc in dict.fromkeys(k.doc for k in self.gaps):
      parts = []
      for state, label in (("uncited", "not cited"), ("whole_part_only", "cited only as a whole Part or document")):
        items = [f"{k.key} ({k.subject})" if k.subject else k.key for k in self.gaps if k.doc == doc and k.state == state]
        if items:
          parts.append(f"{label}: " + "; ".join(items))
      lines.append(f"- {doc}: " + " | ".join(parts))
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------- the keys
def clause_key(label: str, page) -> str:
  m = LEADING.match(label or "")
  if m:
    return ".".join(m.group(1).split(".")[:2])
  label = re.sub(r"\s+", " ", (label or "").strip())
  return label[:40].lower() if label else (f"page {page}" if page else "no clause")


def short(text: str, words: int = 8) -> str:
  return " ".join(re.sub(r"\s+", " ", text or "").split()[:words])


def rfi_rows(conn: sqlite3.Connection, doc_id: int) -> list[tuple[str, str]] | None:
  """(RFI id, question) for each answered RFI of a document whose table looks like an RFI log, else None."""
  for (rows_json,) in conn.execute("SELECT rows FROM doc_tables WHERE document_id = ?", (doc_id,)).fetchall():
    try:
      rows = json.loads(rows_json or "[]")
    except ValueError:
      continue
    if len(rows) < 2:
      continue
    header = [str(h or "") for h in rows[0]]
    resp = next((i for i, h in enumerate(header) if RESPONSE_HEADER.search(h)), None)
    if resp is None or not re.search(r"\brfi\b", header[0] + " " + " ".join(header), re.I):
      continue
    status = next((i for i, h in enumerate(header) if STATUS_HEADER.search(h)), None)
    question = next((i for i, h in enumerate(header) if re.search(r"question|query|request", h, re.I)), None)
    out = []
    for row in rows[1:]:
      cells = [str(c or "") for c in row] + [""] * len(header)
      rid, answer = cells[0].strip(), cells[resp].strip()
      closed_out = CLOSED_OUT.search(answer) or (status is not None and CLOSED_OUT.search(cells[status]))
      if rid and answer and not closed_out:
        out.append((rid, short(cells[question]) if question is not None else ""))
    return out
  return None


def rows_of(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
  """Rows by column name, without changing the shared connection's row factory."""
  cur = conn.cursor()
  cur.row_factory = sqlite3.Row
  return cur.execute(sql, args).fetchall()


def keys(conn: sqlite3.Connection) -> list[Key]:
  docs = rows_of(conn, "SELECT id, path, COALESCE(status, 'unknown') AS status FROM documents")
  out: dict[tuple[int, str], Key] = {}
  for doc in docs:
    name = os.path.basename(doc["path"])
    if doc["status"] in SKIP_STANDING:
      continue
    rfis = rfi_rows(conn, doc["id"])
    if rfis is not None:
      for rid, question in rfis:
        out[(doc["id"], rid)] = Key(doc["id"], name, rid, "rfi", question)
      continue
    if doc["status"] != "governing":
      continue
    for table, subject in (("extracted_requirements", "COALESCE(subject, requirement_text)"),
                           ("extracted_criteria", "COALESCE(parameter, verbatim_quote)")):
      for r in rows_of(conn, f"SELECT clause_or_section AS clause, page, {subject} AS subject FROM {table} "
                       "WHERE document_id = ? ORDER BY id", (doc["id"],)):
        k = clause_key(r["clause"], r["page"])
        entry = out.setdefault((doc["id"], k), Key(doc["id"], name, k, "clause", short(r["subject"])))
        entry.rows += 1
  return list(out.values())


# ---------------------------------------------------------------------------------------------- the register
def find_register(book) -> tuple[str, list[tuple[str, str, str]]] | None:
  """(sheet name, [(document cell, clause cell, whole row text)]) of the first register table, or None."""
  sheets = sorted(book.worksheets, key=lambda ws: "regist" not in ws.title.lower())
  for ws in sheets:
    rows = list(ws.iter_rows(values_only=True))
    for h, header in enumerate(rows[:5]):
      names = [str(c or "") for c in header]
      doc = next((i for i, n in enumerate(names) if DOC_HEADER.search(n)), None)
      clause = next((i for i, n in enumerate(names) if CLAUSE_HEADER.search(n) and i != doc), None)
      if doc is None or clause is None:
        continue
      body = [(str(r[doc] or ""), str(r[clause] or ""), " ".join(str(c) for c in r if c is not None))
              for r in rows[h + 1:] if r and any(c not in (None, "") for c in r)]
      return ws.title, body
  return None


def compact(text: str) -> str:
  return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def doc_tokens(name: str) -> list[str]:
  stem = os.path.splitext(name)[0]
  tokens = [t for t in re.split(r"[_\s]+", stem) if t]
  keep = [t for t in tokens if re.search(r"\d", t) or (t.isupper() and len(re.sub(r"[^A-Z]", "", t)) >= 3)
          or re.fullmatch(r"[A-Z]{3,}(-[A-Z]{3,})*", t)]
  return [compact(t) for t in keep if len(compact(t)) >= 3 and not GENERIC_TOKEN.match(compact(t))]


def match_doc(cell: str, candidates: dict[int, list[str]]) -> int | None:
  """The document a register document cell names: the one with the most distinctive characters found in it."""
  text = compact(cell)
  scored = [(sum(len(t) for t in toks if t in text), doc_id) for doc_id, toks in candidates.items()]
  scored = [s for s in scored if s[0] > 0]
  return max(scored)[1] if scored else None


def numbers(field_text: str) -> tuple[set[str], set[str]]:
  """Clause numbers a clause cell names (ranges expanded) and the Part numbers it names.

  Only dotted numbers that stand alone are clause numbers: "4.3", "5.1-5.3". A number joined to a letter or a
  hyphen ("B-2.1", "Table 3-1", "3-11.5") belongs to another numbering and is not one. "Part 3", "Section 3" and
  the like are Part numbers (a broad citation); a bare integer is never a clause number.
  """
  text = PART.sub(" ", field_text or "")
  dotted = rf"(?<![\w.\-–]){DOTTED}(?![\w\-–]|\.\d)"
  nums = set(re.findall(dotted, text))
  for a, b in re.findall(rf"(?<![\w.\-–])({DOTTED})\s*(?:-|–|—|to|through)\s*({DOTTED})(?![\w.])", text, re.I):
    pa, pb = a.split("."), b.split(".")
    if len(pa) == len(pb) and pa[:-1] == pb[:-1] and 0 <= int(pb[-1]) - int(pa[-1]) <= 50:
      nums |= {".".join(pa[:-1] + [str(n)]) for n in range(int(pa[-1]), int(pb[-1]) + 1)}
  return nums, set(PART.findall(field_text or ""))


def citations(body: list[tuple[str, str, str]], candidates: dict[int, list[str]]) -> dict[int, list[tuple[str, str]]]:
  """Per document: (clause cell part, whole row text) of each register row that names it."""
  out: dict[int, list[tuple[str, str]]] = {}
  for doc_cell, clause_cell, row_text in body:
    docs = [d for d in doc_cell.split(";") if d.strip()] or [doc_cell]
    clauses = clause_cell.split(";")
    for i, d in enumerate(docs):
      doc_id = match_doc(d, candidates)
      if doc_id is not None:
        part = clauses[i] if len(clauses) == len(docs) else clause_cell
        out.setdefault(doc_id, []).append((part, row_text))
  return out


def state_of(key: Key, cites: list[tuple[str, str]]) -> str:
  if not cites:
    return "uncited"
  if key.kind == "rfi":
    rid = compact(key.key)
    digits = re.sub(r"\D", "", key.key).lstrip("0")
    for part, row_text in cites:
      cell = compact(part + " " + row_text)
      if rid in cell or (digits and re.search(rf"rfi\W*0*{digits}\b", part + " " + row_text, re.I)):
        return "cited"
    return "whole_part_only"
  if not re.match(r"\d", key.key):
    label = compact(key.key)
    return "cited" if any(label and label in compact(p) for p, _ in cites) else "whole_part_only"
  top = key.key.split(".")[0]
  broad = False
  for part, _ in cites:
    nums, parts = numbers(part)
    if "." not in key.key and key.key in parts:   # a key that is itself a Part, cited as that Part
      return "cited"
    if any(key.key == n or key.key.startswith(n + ".") or n.startswith(key.key + ".") for n in nums):
      return "cited"
    broad = broad or top in parts or (not nums and not parts)   # its own Part, or the document with no clause
  return "whole_part_only" if broad else "uncited"


# ---------------------------------------------------------------------------------------------- the check
def register_gaps(conn: sqlite3.Connection, workbooks: list[tuple[str, bytes]]) -> GapReport:
  """The gap report for the first register table found in the delivered workbooks (in the order given)."""
  report = GapReport()
  found = None
  for name, data in workbooks:
    try:
      book = openpyxl.load_workbook(io.BytesIO(data), read_only=False, data_only=True)
    except Exception:  # pylint: disable=broad-except
      continue
    found = find_register(book)
    if found:
      report.register = f"{os.path.basename(name)} / {found[0]}"
      break
  if not found:
    return report
  _, body = found
  report.register_rows = len(body)
  report.keys = keys(conn)
  candidates = {}
  for k in report.keys:
    candidates.setdefault(k.doc_id, doc_tokens(k.doc))
  cites = citations(body, candidates)
  for k in report.keys:
    k.state = state_of(k, cites.get(k.doc_id, []))
  return report


def workbooks_in(name: str, data: bytes) -> list[tuple[str, bytes]]:
  """A delivered file's workbooks: the file itself, or the workbooks inside a zip."""
  lower = name.lower()
  if lower.endswith((".xlsx", ".xlsm")):
    return [(name, data)]
  if lower.endswith(".zip"):
    try:
      with zipfile.ZipFile(io.BytesIO(data)) as z:
        return [(f"{name}!{m}", z.read(m)) for m in z.namelist() if m.lower().endswith((".xlsx", ".xlsm"))]
    except zipfile.BadZipFile:
      return []
  return []
