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

"""store_plan: a submitted plan (V6_PLAN2) stored in working memory, where the rest of the run reads it.

Decisions:
  - Each item becomes a plan item under its own id (I1, I2, ...): done_when becomes its criteria; writes, priority and
    depends_on are kept (writes as its outputs, and with its work item as what it serves); applies goes to its inputs
    (the requirements it needs to meet); each step is kept as "tool: what it does". No caps.
  - Priority is kept as the plan gives it (1 first, 3 last). The work loop of PRD-13 orders the highest number
    first, so it isn't fit to run after this plan step yet; that waits for the loop PRD (PRD-17).
  - The approach is a plan item of kind plan ("approach"), its open points in its note.
  - The work items become work_item records (once each); the deliverables become deliverable entries, with their
    parts, and the sheets, sections or members their parts name.
  - A plan submitted again replaces the items of the one before; the seeded precedence item (I0) stays.
"""

from __future__ import annotations

import os
from typing import Any

from ..memory.entities import DeliverableEntry, WorkItem
from ..memory.memory import Memory
from .entities import PlannedDeliverable, SubmittedPlan
from .plan2_parts import SPLIT, is_file, segments
from .plan2_shape import SEEDED

APPROACH = "approach"
SHARED = "shared"
SHEET_FORMATS = ("xlsx", "xlsm")
SECTION_FORMATS = ("md", "docx", "txt")


def store_plan(memory: Memory, plan: SubmittedPlan) -> list[str]:
  """Stores the plan; gives back the plan item ids it added."""
  # 1. An earlier submission's items go; the precedence item stays.
  memory.remove_plan_items([i.item_id for i in memory.plan_items() if i.item_id != SEEDED])

  # 2. The work items (once each) and the deliverables.
  known = {r[0] for r in memory.conn.execute("SELECT work_item FROM records WHERE kind = 'work_item' AND current = 1")}
  for work_item in plan.work_items:
    if work_item.id not in known:
      memory.add_record(WorkItem(item_id=work_item.id, note=work_item.name))
      known.add(work_item.id)
  for deliverable in plan.deliverables:
    memory.set_deliverable(DeliverableEntry(name=deliverable.path, format=deliverable.format.lower().lstrip("."),
                                            expected=expected_from_parts(deliverable)))

  # 3. The approach, then each item under its own id.
  added = [memory.add_plan_item(APPROACH, {"text": plan.approach, "kind": "plan", "pass_name": "draft",
                                           "note": "open points: " + " | ".join(plan.open_points)
                                           if plan.open_points else ""}).item_id]
  for item in plan.items:
    own = "" if item.work_item.lower() == SHARED else item.work_item
    added.append(memory.add_plan_item(item.id, {
        "text": item.title, "kind": "work", "work_item": own, "priority": item.priority, "pass_name": "draft",
        "depends_on": item.depends_on, "inputs": item.applies, "outputs": item.writes,
        "serves": item.writes + ([own] if own else []), "criteria": item.done_when,
        "steps": [f"{s.tool}: {s.does}" for s in item.steps]}).item_id)
  return added


def expected_from_parts(deliverable: PlannedDeliverable) -> dict[str, Any]:
  """The deliverable entry's spec from its parts: the parts as given, and the sheets, sections and zip members they
  name (a sheet is the segment after a workbook, a section the segment after a report)."""
  expected: dict[str, Any] = {"parts": list(deliverable.parts)}
  own = os.path.basename(deliverable.path).lower()
  base_format = deliverable.format.lower().lstrip(".")
  sheets, sections, members = [], [], []
  for part in deliverable.parts:
    names = [s for s in segments(part) if s != own]
    files = [s for s in names if is_file(s)]
    # 1. The file the part is in: a member it names, or the deliverable itself.
    container = files[-1] if files else own
    if base_format == "zip" and files and files[-1] not in members:
      members.append(files[-1])
    after = names[names.index(container) + 1] if container in names and names.index(container) + 1 < len(names) \
        else (names[0] if names and not files else "")
    kind = os.path.splitext(container)[1].lstrip(".") or base_format
    # 2. What it names in that file: a sheet or a section.
    if after and kind in SHEET_FORMATS and after not in [s["name"].lower() for s in sheets]:
      sheets.append({"name": original_case(part, after)})
    elif after and kind in SECTION_FORMATS and after not in [s.lower() for s in sections]:
      sections.append(original_case(part, after))
  expected.update({k: v for k, v in (("sheets", sheets), ("sections", sections), ("members", members)) if v})
  return expected


def original_case(part: str, lowered: str) -> str:
  """The segment as the plan wrote it (segments are compared in lower case)."""
  for piece in (" ".join(p.split()) for p in SPLIT.split(part or "")):
    if piece.lower() == lowered:
      return piece
  return lowered
