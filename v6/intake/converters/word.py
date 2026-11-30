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

"""Word converter: paragraphs grouped into sections at each heading, and tables as tables.

Decision: a section starts at every paragraph whose style is a heading (or the title); its location is
"section N" and its heading is kept, so quotes and search point to it.
"""

from __future__ import annotations

import docx

from ...memory.entities import DocTable, Document, Page
from ..entities import ExtractedFile

EXTENSIONS = {".docx"}


def convert(path: str, document: Document) -> ExtractedFile:
  """One page per section, tables as tables; the title from the core properties or the first heading."""
  book = docx.Document(path)
  out = ExtractedFile(document=document)

  # 1. Sections at each heading.
  sections: list[tuple[str, list[str]]] = [("", [])]
  for paragraph in book.paragraphs:
    style = (paragraph.style.name or "").lower() if paragraph.style is not None else ""
    if (style.startswith("heading") or style == "title") and paragraph.text.strip():
      sections.append((paragraph.text.strip(), []))
    sections[-1][1].append(paragraph.text)
  sections = [s for s in sections if s[0] or any(line.strip() for line in s[1])]
  for number, (heading, lines) in enumerate(sections, 1):
    out.pages.append(Page(document_id=0, location=f"section {number}", heading=heading[:120], text="\n".join(lines)))

  # 2. Tables.
  for number, table in enumerate(book.tables, 1):
    rows = [[cell.text for cell in row.cells] for row in table.rows]
    out.tables.append(DocTable(document_id=0, location=f"table {number}", rows=rows,
                               title=" | ".join(rows[0])[:120] if rows else ""))

  # 3. The title.
  document.title = book.core_properties.title or next((h for h, _ in sections if h), "")
  return out
