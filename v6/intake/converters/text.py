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

"""Text converter: CSV as a table (and its text as a page); plain text, Markdown and spec sections as pages.

Decisions:
  - Markdown is split at its headings, so each section is a page with its heading; other text is split every
    PAGE_LINES lines, so a page stays a readable size.
  - Bytes are read as UTF-8, with any undecodable byte replaced, so no text file fails on its encoding.
"""

from __future__ import annotations

import csv
import io
import os

from ...memory.entities import DocTable, Document, Page
from ..entities import ExtractedFile

EXTENSIONS = {".csv", ".txt", ".md", ".sec"}
PAGE_LINES = 120


def convert(path: str, document: Document) -> ExtractedFile:
  """CSV: one table and one page. Markdown: one page per heading. Other text: pages of PAGE_LINES lines."""
  with open(path, "rb") as f:
    text = f.read().decode("utf-8", "replace")
  out = ExtractedFile(document=document)
  extension = os.path.splitext(path)[1].lower()

  # 1. CSV: the table, and its text as one page.
  if extension == ".csv":
    rows = list(csv.reader(io.StringIO(text)))
    out.tables.append(DocTable(document_id=0, location="p1", rows=rows, title=", ".join(rows[0])[:120] if rows else ""))
    out.pages.append(Page(document_id=0, location="p1", text=text, heading=os.path.basename(path)))
    return out

  # 2. Markdown: one page per heading.
  lines = text.splitlines()
  if extension == ".md":
    chunks: list[list[str]] = [[]]
    for line in lines:
      if line.startswith("#") and chunks[-1]:
        chunks.append([])
      chunks[-1].append(line)
  else:
    chunks = [lines[i:i + PAGE_LINES] for i in range(0, max(len(lines), 1), PAGE_LINES)]
  for number, chunk in enumerate(chunks, 1):
    heading = next((l.strip("# ").strip() for l in chunk if l.strip()), "")
    out.pages.append(Page(document_id=0, location=f"p{number}", text="\n".join(chunk), heading=heading[:120]))
  document.title = ""   # no metadata title: intake uses the file name (Dec 13; a first line is often noise)
  return out
