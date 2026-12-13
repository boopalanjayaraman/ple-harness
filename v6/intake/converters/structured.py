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

"""XML and JSON converter: the file's content as readable text pages, so it can be searched like any other document
(PRD-11, item 12: 34 such files across the dev tasks were listed but not read).

Decisions:
  - JSON: indented, one value per line, so a key and its value sit together on a line.
  - XML: one line per element, indented by depth: its tag, its attributes, and its text.
  - Either way, pages of PAGE_LINES lines, like plain text. A file that will not parse is kept as plain text, so
    nothing is lost.
"""

from __future__ import annotations

import json
import os
import xml.etree.ElementTree as ElementTree

from ...memory.entities import Document, Page
from ..entities import ExtractedFile

EXTENSIONS = {".xml", ".json"}
PAGE_LINES = 120


def convert(path: str, document: Document) -> ExtractedFile:
  """The file's content as lines of text, in pages."""
  with open(path, "rb") as f:
    raw = f.read().decode("utf-8", "replace")
  # 1. Parsed into lines; kept as plain text when it will not parse.
  try:
    lines = json_lines(raw) if path.lower().endswith(".json") else xml_lines(raw)
  except (ValueError, ElementTree.ParseError):
    lines = raw.splitlines()

  # 2. Pages.
  out = ExtractedFile(document=document)
  for start in range(0, max(len(lines), 1), PAGE_LINES):
    out.pages.append(Page(document_id=0, location=f"p{len(out.pages) + 1}", heading=os.path.basename(path),
                          text="\n".join(lines[start:start + PAGE_LINES])))
  # No metadata title: intake uses the task file's name (the copy here is named "file.<ext>").
  return out


def json_lines(raw: str) -> list[str]:
  return json.dumps(json.loads(raw), indent=1, ensure_ascii=False).splitlines()


def xml_lines(raw: str) -> list[str]:
  """One line per element: indent, tag, attributes, text."""
  lines: list[str] = []
  def walk(element: ElementTree.Element, depth: int) -> None:
    tag = element.tag.split("}", 1)[-1]   # without its namespace
    attributes = " ".join(f'{k.split("}", 1)[-1]}="{v}"' for k, v in element.attrib.items())
    text = " ".join((element.text or "").split())
    lines.append("  " * depth + " ".join(p for p in (tag, attributes) if p) + (f": {text}" if text else ""))
    for child in element:
      walk(child, depth + 1)
  walk(ElementTree.fromstring(raw), 0)
  return lines
