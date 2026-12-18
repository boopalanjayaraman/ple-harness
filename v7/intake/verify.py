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
"""Phase 3b: the quote verifier (no model calls): overlap rows removed, then every verbatim_quote checked against the
stored text, with quote_verified and matched_passage set.

Decisions:
  - Matching is on normalized text: Unicode forms, case, whitespace, line-end hyphenation, dashes and symbols
    (≥ ≤ ° ×), thousands separators and percentages ("9.5%", "9.5 percent" and "0.095" are one number; "1,200" and
    "1200" too). Section numbers such as 3.2.1 are left alone.
  - A quote with an ellipsis matches when each part is found, in order.
  - A prose quote is looked for on its page and the next (a quote can cross a page break), then anywhere in the same
    document; found elsewhere, the row's page is corrected to where the words are. A cell quote is looked for in its
    cell, then in the document's other prose cells.
  - A quote not found keeps its row, with quote_verified = 0: flagged, never deleted.
  - An XML file's "pages" are the parts of its tag-free text (xml_text).
  - Rows repeated across a chunk's one-page overlap are kept once (same document, table, quote and subject).
"""

from __future__ import annotations

import json
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from typing import Any

from v6.memory.memory import Memory

from .phase0 import sheet_name

SYMBOLS = {"≥": ">=", "≤": "<=", "°": " deg ", "×": "x", "–": "-", "—": "-", "‐": "-", "‑": "-", "−": "-",
           "’": "'", "‘": "'", "“": '"', "”": '"', "­": "", " ": " ", "…": "..."}
NUMBER = re.compile(r"(?<![\d.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?!\.?\d)(\s*(?:%|percent\b|per cent\b))?")
CELL_REF = re.compile(r"^(?P<sheet>.*)!R(?P<row>\d+)C(?P<col>\d+)$")
MAIN_FIELD = {"extracted_requirements": "subject", "extracted_criteria": "parameter",
              "extracted_project_info": "key_name"}


def normalize(text: str) -> str:
  """Text in the form quotes are compared in."""
  text = unicodedata.normalize("NFKC", str(text or ""))
  for symbol, plain in SYMBOLS.items():
    text = text.replace(symbol, plain)
  text = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", text)   # a word hyphenated across a line end
  text = text.lower()
  text = NUMBER.sub(canonical_number, text)
  text = re.sub(r"\s+", " ", text)
  text = re.sub(r"\s*([-/(),:;])\s*", r"\1", text)      # spacing around punctuation does not matter
  return text.strip()


def canonical_number(match: re.Match) -> str:
  """One number in one form: no thousands separators, percentages as fractions, no trailing zeros."""
  whole, fraction, percent = match.group(1).replace(",", ""), match.group(2) or "", match.group(3)
  try:
    value = Decimal(whole + fraction)
  except InvalidOperation:
    return match.group(0)
  if percent:
    value = value / 100
  text = format(value.normalize(), "f")
  return text


def found(quote: str, source: str) -> int:
  """Where the normalized quote starts in the normalized source (parts of an ellipsis in order), or -1."""
  parts = [p for p in (normalize(q) for q in re.split(r"\.\.\.|…", quote)) if p]
  if not parts:
    return -1
  start = position = source.find(parts[0])
  if start < 0:
    return -1
  position += len(parts[0])
  for part in parts[1:]:
    position = source.find(part, position)
    if position < 0:
      return -1
    position += len(part)
  return start


def doc_parts(memory: Memory, doc_id: int, kind: str) -> list[tuple[int, str, str]]:
  """A prose document's scan parts, numbered from 1: (number, text, source_kind). Pages first; a Word document's
  tables follow its sections, as their table text, because v6 keeps them out of the page text."""
  if kind == "xml":   # an XML file: its text without tags (phase0.add_xml_text)
    return [(n, row["text"] or "", "prose_page") for n, row in enumerate(memory.conn.execute(
        "SELECT text FROM xml_text WHERE document_id = ? ORDER BY part", (doc_id,)), 1)]
  parts = [(n, row["text"] or "", "prose_page") for n, row in enumerate(memory.conn.execute(
      "SELECT text FROM pages WHERE document_id = ? ORDER BY id", (doc_id,)), 1)]
  if kind == "docx":
    for table in memory.conn.execute("SELECT location, rows FROM doc_tables WHERE document_id = ? ORDER BY id",
                                     (doc_id,)):
      rows = json.loads(table["rows"] or "[]")
      text = f"{table['location']}\n" + "\n".join(" | ".join("" if c is None else str(c) for c in r) for r in rows)
      parts.append((len(parts) + 1, text, "doc_table"))
  return parts


def prose_cells(memory: Memory, doc_id: int, targets: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
  """The confirmed prose cells of a spreadsheet: (cell_ref "Sheet!R<row>C<col>", header, text); row and column are
  1-based positions in the stored table, formula cells and numbers left out."""
  details = json.loads(memory.conn.execute("SELECT details FROM documents WHERE id = ?", (doc_id,)).fetchone()[0]
                       or "{}")
  header_rows = {c["sheet"]: c.get("header_row", 0) for c in details.get("prose_candidates", [])}
  wanted = {t["sheet"]: set(t["columns"]) for t in targets}
  cells = []
  for table in memory.conn.execute("SELECT location, rows, formulas FROM doc_tables WHERE document_id = ? "
                                   "ORDER BY id", (doc_id,)):
    sheet = sheet_name(table["location"])
    if sheet not in wanted:
      continue
    rows = json.loads(table["rows"] or "[]")
    formulas = json.loads(table["formulas"] or "null") or []
    first = header_rows.get(sheet, 0)
    header = [str(c or "").strip() for c in (rows[first] if rows else [])]
    columns = [n for n, name in enumerate(header) if name in wanted[sheet]]
    for r, row in enumerate(rows[first + 1:], first + 1):
      for c in columns:
        value = row[c] if c < len(row) else None
        formula = r < len(formulas) and c < len(formulas[r]) and formulas[r][c]
        if isinstance(value, str) and value.strip() and not formula:
          cells.append((f"{sheet}!R{r + 1}C{c + 1}", header[c], value))
  return cells


def dedupe(rows: list[tuple[str, dict[str, Any]]]) -> list[tuple[str, dict[str, Any]]]:
  """Rows of one document kept once when the overlap page produced them twice: same table, quote and subject."""
  seen, kept = set(), []
  for table, row in rows:
    key = (table, normalize(row.get("verbatim_quote") or row.get("doc_a_quote") or row.get("cited_name") or ""),
           normalize(row.get(MAIN_FIELD.get(table, ""), "") or ""))
    if key in seen:
      continue
    seen.add(key)
    kept.append((table, row))
  return kept


def verify_row(table: str, row: dict[str, Any], parts: list[tuple[int, str, str]],
               cells: list[tuple[str, str, str]]) -> None:
  """Sets quote_verified, matched_passage (and a corrected page or cell_ref) on one row, in place."""
  if table == "extracted_conflicts":
    a = locate(row.get("doc_a_quote", ""), row.get("doc_a_page"), row.get("doc_a_cell_ref"), parts, cells)
    b = locate(row.get("doc_b_quote", ""), row.get("doc_b_page"), row.get("doc_b_cell_ref"), parts, cells)
    row["quote_verified"] = int(bool(a and b))
    return
  hit = locate(row.get("verbatim_quote", ""), row.get("page"), row.get("cell_ref"), parts, cells)
  row["quote_verified"] = int(bool(hit))
  if hit:
    where, passage, source_kind = hit
    row["matched_passage"] = passage
    if source_kind == "cell_prose":
      row["cell_ref"] = where
    else:
      row["page"] = where
      row["source_kind"] = source_kind


def locate(quote: str, page: Any, cell_ref: Any, parts: list[tuple[int, str, str]],
           cells: list[tuple[str, str, str]]) -> tuple[Any, str, str] | None:
  """(page number or cell_ref, matched passage, source_kind) where the quote is, or None."""
  if not str(quote or "").strip():
    return None
  # 1. Cells: the named cell first, then every prose cell of the document.
  if cells:
    ordered = sorted(cells, key=lambda c: c[0] != str(cell_ref or ""))
    for ref, _, text in ordered:
      source = normalize(text)
      at = found(quote, source)
      if at >= 0:
        return ref, source[max(0, at - 60):at + len(normalize(quote)) + 60], "cell_prose"
  # 2. Pages: the stated page with the next (a quote can cross a page break), then every page.
  number = int(page) if str(page or "").isdigit() else None
  by_number = {n: (text, kind) for n, text, kind in parts}
  order = ([number] if number in by_number else []) + [n for n, _, _ in parts if n != number]
  for n in order:
    text, kind = by_number[n]
    joined = text + ("\n" + by_number[n + 1][0] if n + 1 in by_number else "")
    source = normalize(joined)
    at = found(quote, source)
    if at >= 0:
      # A quote starting past this page's own text is on the next page.
      own = len(normalize(text))
      where = n if at < own or n + 1 not in by_number else n + 1
      return where, source[max(0, at - 60):at + len(normalize(quote)) + 60], kind
  return None
