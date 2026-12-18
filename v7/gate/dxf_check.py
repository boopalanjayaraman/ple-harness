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
"""The DXF boundary check (fix 1): a polyline must be closed only when it is a boundary, not every edited polyline.

Decisions:
  - A polyline is a boundary when its layer's name says so (boundary, polygon, area, outline, footprint, parcel,
    perimeter, lot, zone, region, room, space, envelope), or when the input drawing had it closed (same entity handle,
    or same layer and first vertex). Conduits, pipes and centerlines are open runs and are not checked.
  - Closed means the closed flag (group 70, bit 1) or a last vertex equal to the first.
  - Read with the standard library, like v6's DXF converter (no new library).
"""

from __future__ import annotations

import re
from typing import Any

from v6.intake.converters.dxf import group_pairs

BOUNDARY_LAYER = re.compile(r"boundar|polygon|area|outline|footprint|parcel|perimeter|\blot\b|zone|region|room|space|"
                            r"envelope", re.I)


def polylines(data: bytes) -> list[dict[str, Any]]:
  """Each LWPOLYLINE and POLYLINE: {handle, layer, closed_flag, points}."""
  pairs = group_pairs(data.decode("utf-8", "replace"))
  found, current, section, polyline = [], None, "", None
  for code, value in pairs:
    if code == 0:
      if value == "SECTION":
        section = ""
      if current is not None and current["kind"] == "LWPOLYLINE":
        found.append(current)
      current = None
      if section == "ENTITIES" or section == "BLOCKS":
        if value in ("LWPOLYLINE", "POLYLINE"):
          current = {"kind": value, "handle": "", "layer": "0", "closed_flag": False, "points": [], "x": None}
          if value == "POLYLINE":
            polyline = current
            found.append(current)
        elif value == "VERTEX" and polyline is not None:
          current = {"kind": "VERTEX", "x": None, "points": [], "handle": "", "layer": "", "closed_flag": False}
        elif value == "SEQEND":
          polyline = None
      continue
    if code == 2 and current is None and section == "":
      section = value
      continue
    if current is None:
      continue
    if code == 5 and current["kind"] != "VERTEX":
      current["handle"] = value
    elif code == 8 and current["kind"] != "VERTEX":
      current["layer"] = value
    elif code == 70 and current["kind"] != "VERTEX":
      current["closed_flag"] = bool(int(float(value)) & 1)
    elif code == 10:
      current["x"] = float(value)
    elif code == 20 and current["x"] is not None:
      point = (round(current["x"], 6), round(float(value), 6))
      target = polyline if current["kind"] == "VERTEX" else current
      if not (current["kind"] == "POLYLINE"):
        target["points"].append(point)
      current["x"] = None
  if current is not None and current["kind"] == "LWPOLYLINE":
    found.append(current)
  return found


def open_boundaries(output: bytes, inputs: list[bytes], limit: int = 5) -> list[str]:
  """Boundary polylines in the output drawing that are not closed, as short descriptions."""
  closed_before = set()
  for data in inputs:
    for line in polylines(data):
      if is_closed(line):
        closed_before.add(("h", line["handle"]))
        if line["points"]:
          closed_before.add(("p", line["layer"], line["points"][0]))
  problems = []
  for line in polylines(output):
    boundary = (BOUNDARY_LAYER.search(line["layer"]) or ("h", line["handle"]) in closed_before
                or (line["points"] and ("p", line["layer"], line["points"][0]) in closed_before))
    if boundary and len(line["points"]) >= 3 and not is_closed(line):
      problems.append(f"polyline {line['handle'] or '?'} on layer {line['layer']} is a boundary but is not closed")
      if len(problems) >= limit:
        break
  return problems


def is_closed(line: dict[str, Any]) -> bool:
  points = line["points"]
  return line["closed_flag"] or (len(points) >= 3 and points[0] == points[-1])
