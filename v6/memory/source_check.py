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

"""The source check on every record: the quoted text must appear at the cited document and page.

Decisions:
  - Spacing and line breaks are ignored (all whitespace removed on both sides), and so is letter case: text
    extraction breaks lines and spaces differently from what a reader copies.
  - A document is found by its exact path, or by the end of its path when that is unique ("spec.pdf" for
    "docs/spec.pdf"); a page by its location, where a bare number means that page ("12" = "p12"), or, when the
    document has no page of that name (a workbook's pages are its sheets, "sheet Rates"), its n-th page in order.
"""

from __future__ import annotations

import re
import sqlite3


def squash(text: str) -> str:
  """Text without whitespace, in lower case, for comparing quotes."""
  return re.sub(r"\s+", "", text or "").lower()


def find_document(conn: sqlite3.Connection, document: str) -> tuple[int | None, str]:
  """The document's id, or None and the reason."""
  # 1. Exact path first.
  row = conn.execute("SELECT id FROM documents WHERE path = ?", (document,)).fetchone()
  if row:
    return row[0], ""

  # 2. Else a unique path ending with it.
  rows = conn.execute("SELECT id, path FROM documents WHERE path LIKE ?", ("%/" + document,)).fetchall()
  if len(rows) == 1:
    return rows[0][0], ""
  if not rows:
    return None, f"document not found: {document}"
  return None, f"document name is ambiguous: {document} matches {', '.join(r[1] for r in rows[:4])}"


def check_quote(conn: sqlite3.Connection, document: str, page: str, quote: str) -> str:
  """"" when the quote is at the document and page; else the reason it is not."""
  # 1. The document and page.
  if not quote.strip():
    return "no quote given"
  doc_id, reason = find_document(conn, document)
  if doc_id is None:
    return reason
  location = f"p{page}" if page.isdigit() else page
  rows = conn.execute("SELECT text FROM pages WHERE document_id = ? AND location = ?", (doc_id, location)).fetchall()
  # A page number with no page of that name (a workbook's sheets are "sheet Rates"): the document's n-th page.
  if not rows and page.isdigit():
    nth = conn.execute("SELECT location, text FROM pages WHERE document_id = ? ORDER BY id LIMIT 1 OFFSET ?",
                       (doc_id, max(int(page) - 1, 0))).fetchall()
    rows, location = [(r[1],) for r in nth], (nth[0][0] if nth else location)
  if not rows:
    return f"page {page} not found in {document}"

  # 2. The quote, ignoring spacing, line breaks and case.
  if any(squash(quote) in squash(r[0]) for r in rows):
    return ""
  return f"quote not found at {document} {location}"
