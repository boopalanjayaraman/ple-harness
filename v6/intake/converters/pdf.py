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

"""PDF converter: the text of every page with its page number, the tables found on each page, and the title.

Decisions:
  - pymupdf (shipped in the entry) reads text and finds tables.
  - A page with no text layer is kept with empty text and marked scanned; reading it from its picture (OCR) comes
    later, once OCR is verified to work with the network off.
  - Title: the document's metadata title, else the first line of page 1.
"""

from __future__ import annotations

import pymupdf

from ...memory.entities import DocTable, Document, Page
from ..entities import ExtractedFile

EXTENSIONS = {".pdf"}
MAX_TABLE_PAGES = 400   # table finding is slow on very long documents; past this many pages, text only


def convert(path: str, document: Document) -> ExtractedFile:
  """Pages with their numbers, tables with page and title; title and page count in the document entry."""
  out = ExtractedFile(document=document)
  with pymupdf.open(path) as pdf:
    document.pages = pdf.page_count
    for number, page in enumerate(pdf, 1):
      # 1. The page's text (scanned when it has none).
      text = page.get_text()
      out.pages.append(Page(document_id=0, location=f"p{number}", text=text, heading=first_line(text),
                            scanned=not text.strip()))

      # 2. Its tables, as rows.
      if pdf.page_count <= MAX_TABLE_PAGES:
        for n, table in enumerate(page.find_tables().tables, 1):
          rows = [[cell if cell is not None else "" for cell in row] for row in table.extract()]
          if rows:
            out.tables.append(DocTable(document_id=0, location=f"p{number} table {n}", rows=rows,
                                       title=" | ".join(str(c) for c in rows[0])[:120]))

    # 3. The title.
    document.title = (pdf.metadata or {}).get("title", "") or (out.pages[0].heading if out.pages else "")
  if any(p.scanned for p in out.pages):
    document.details["pages_without_text"] = sum(p.scanned for p in out.pages)
  return out


def first_line(text: str) -> str:
  return next((line.strip() for line in text.splitlines() if line.strip()), "")[:120]
