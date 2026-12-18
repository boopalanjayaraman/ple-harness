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
"""The plan's Deliverables list, read by code (PRD-V7S-01 item 7, override 3).

Decisions:
  - The list is the lines after the last line that names the heading "Deliverables" (a Markdown heading, bold text or
    "Deliverables:"), up to the next blank line or heading. Bullets, numbers and backticks are ignored.
  - A line is `path | format`, or `path | zip | member1, member2` for a zip with explicit members.
  - "none" alone means the task asks for no files (app-only tasks): the gate skips the file checks.
  - No heading means "missing"; a heading with no readable line means "malformed". Neither counts as "none": the gate
    then checks the files the run wrote in the output folder.
"""

from __future__ import annotations

import re

from ..entities import Deliverable, DeliverablesList

HEADING = re.compile(r"^\s*(#+\s*|\*\*|__)?\s*(\d+[.)]\s*)?deliverables\b\s*(\*\*|__)?\s*:?\s*(?P<rest>.*)$", re.I)
BULLET = re.compile(r"^\s*([-*+•]|\d+[.)])\s+")


def read_deliverables(plan: str) -> DeliverablesList:
  lines = (plan or "").splitlines()
  starts = [n for n, line in enumerate(lines) if HEADING.match(line)]
  if not starts:
    return DeliverablesList(state="missing")
  start = starts[-1]
  rest = HEADING.match(lines[start]).group("rest").strip(" *_`.")

  # 1. The block under the heading (or the rest of the heading line itself).
  block = [rest] if rest else []
  for line in lines[start + 1:]:
    if not line.strip():
      if block:
        break
      continue
    if line.lstrip().startswith("#"):
      break
    block.append(line)

  # 2. Each line read.
  items, other = [], []
  for line in block:
    text = BULLET.sub("", line).strip().strip("`*_ ")
    if text.lower().rstrip(".") == "none":
      other.append("none")
      continue
    parts = [p.strip().strip("`*_ \"'") for p in text.split("|")]
    if len(parts) >= 2 and parts[0] and parts[1]:
      members = [m.strip().strip("`\"' ") for m in parts[2].split(",")] if len(parts) > 2 else []
      items.append(Deliverable(path=parts[0], format=parts[1].lower().lstrip("."),
                               members=[m for m in members if m]))
    else:
      other.append(text)
  if items:
    return DeliverablesList(state="listed", items=items)
  if other == ["none"]:
    return DeliverablesList(state="none")
  return DeliverablesList(state="malformed", problem=f"lines not in the form path | format: {block[:3]}")
