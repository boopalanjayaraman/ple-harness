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

"""DXF converter: a drawing's layers, lines and polylines with their coordinates, and its text with positions.

Decisions:
  - Read as plain DXF (ASCII group-code pairs) with the standard library: no new library in the image. A binary DXF
    is not read (it is listed as such).
  - Kept: LINE, LWPOLYLINE, POLYLINE (with its VERTEX entries), TEXT and MTEXT; each into the geometry table with
    its layer, its points in the drawing's units, and its text where it has one. Other entities (blocks, hatches,
    dimensions, arcs) are counted, not kept, in this first version.
  - Pages, so search finds the drawing's words: a first page with the layers and what each holds, then the text
    entries with their positions, layer by layer, PAGE_LINES lines a page.
  - MTEXT's formatting codes are reduced to plain text (paragraph breaks kept).
"""

from __future__ import annotations

import os
import re

from ...memory.entities import Document, GeometryItem, Page
from ..entities import ExtractedFile

EXTENSIONS = {".dxf"}
PAGE_LINES = 120
KEPT = {"LINE", "LWPOLYLINE", "POLYLINE", "TEXT", "MTEXT"}


def convert(path: str, document: Document) -> ExtractedFile:
  """The drawing's geometry and text, and pages describing it."""
  out = ExtractedFile(document=document)
  with open(path, "rb") as f:
    data = f.read()
  if data.startswith(b"AutoCAD Binary DXF"):
    raise ValueError("a binary DXF, which this converter does not read")

  # 1. The entities, and the layers named in the layer table.
  pairs = group_pairs(data.decode("utf-8", "replace"))
  layers, entities, others = read_drawing(pairs)
  out.geometry = [GeometryItem(document_id=0, kind=e["kind"], layer=e["layer"], coordinates=e["points"],
                               attributes={"text": e["text"]} if e["text"] else {}) for e in entities]

  # 2. The first page: each layer and what it holds.
  names = sorted(set(layers) | {e["layer"] for e in entities})
  summary = [f"DXF drawing {os.path.basename(path)}: {len(entities)} entities kept on {len(names)} layers"
             + (f"; not kept: {', '.join(f'{k} {v}' for k, v in sorted(others.items()))}" if others else "")]
  for layer in names:
    kinds: dict[str, int] = {}
    for e in entities:
      if e["layer"] == layer:
        kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
    summary.append(f"layer {layer}: " + (", ".join(f"{v} {k.lower()}" for k, v in sorted(kinds.items())) or "empty"))
  out.pages.append(Page(document_id=0, location="p1", heading="layers", text="\n".join(summary)))

  # 3. The text with positions, layer by layer, in pages.
  lines = [f"[{e['layer']}] ({e['points'][0][0]:.2f}, {e['points'][0][1]:.2f}) {e['text']}"
           for e in sorted((e for e in entities if e["text"]), key=lambda e: e["layer"])]
  for start in range(0, len(lines), PAGE_LINES):
    chunk = lines[start:start + PAGE_LINES]
    out.pages.append(Page(document_id=0, location=f"p{len(out.pages) + 1}", heading="text with positions",
                          text="\n".join(chunk)))
  return out   # no metadata title: intake uses the task file's name (the copy here is named "file.dxf")


def group_pairs(text: str) -> list[tuple[int, str]]:
  """The file as (group code, value) pairs."""
  lines = text.splitlines()
  pairs = []
  for n in range(0, len(lines) - 1, 2):
    try:
      pairs.append((int(lines[n].strip()), lines[n + 1].strip()))
    except ValueError:
      continue
  return pairs


def read_drawing(pairs: list[tuple[int, str]]) -> tuple[list[str], list[dict], dict[str, int]]:
  """The layer names, the kept entities ({kind, layer, points, text}) and a count of the others by type."""
  layers, entities, others = [], [], {}
  section, current, polyline = "", None, None
  for code, value in pairs:
    # 1. A new section, table entry or entity starts at group code 0.
    if code == 0:
      if current is not None:
        polyline = finish(current, entities, polyline)
      current = None
      if value == "SECTION":
        section = ""
      elif section == "ENTITIES":
        if value in KEPT or value == "VERTEX":
          current = {"kind": value, "layer": "0", "points": [], "text": "", "x": None}
        elif value == "SEQEND":
          polyline = None
        elif value not in ("ENDSEC", "EOF"):
          others[value] = others.get(value, 0) + 1
      elif section == "TABLES" and value == "LAYER":
        current = {"kind": "LAYER", "layer": "", "points": [], "text": "", "x": None}
      continue
    if code == 2 and section == "" and current is None:
      section = value
      continue
    if current is None:
      continue

    # 2. The entity's fields: layer, points, text.
    if current["kind"] == "LAYER":
      if code == 2:
        layers.append(value)
    elif code == 8:
      current["layer"] = value
    elif code in (10, 11):
      current["x"] = float(value)
    elif code in (20, 21) and current["x"] is not None:
      # Text keeps its insertion point only (its 11/21 is an alignment point or a direction).
      if not (current["kind"] in ("TEXT", "MTEXT") and current["points"]):
        current["points"].append([round(current["x"], 4), round(float(value), 4)])
      current["x"] = None
    elif code in (1, 3) and current["kind"] in ("TEXT", "MTEXT"):
      current["text"] += plain_text(value)
  if current is not None:
    finish(current, entities, polyline)
  return layers, entities, others


def finish(entity: dict, entities: list[dict], polyline: dict | None) -> dict | None:
  """Files an ended entity; a POLYLINE collects its VERTEX entries until SEQEND. Gives back the open polyline."""
  if entity["kind"] == "LAYER":
    return polyline
  if entity["kind"] == "VERTEX":
    if polyline is not None:
      polyline["points"] += entity["points"]
    return polyline
  if entity["kind"] == "POLYLINE":
    entity["points"] = []   # its own 10/20 is a dummy point; the vertices follow
    entities.append(entity)
    return entity
  if entity["points"] or entity["text"]:
    entities.append(entity)
  return polyline


def plain_text(value: str) -> str:
  """MTEXT's formatting codes reduced to plain text."""
  value = value.replace("\\P", "\n").replace("\\~", " ")
  value = re.sub(r"\\[A-Za-z][^;]*;", "", value)
  return re.sub(r"[{}]", "", value)
