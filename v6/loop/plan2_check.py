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

"""check_plan2: the plan step's check with V6_PLAN2 on, on the plan as stored. A plan that fails goes back once.

The rules (Boopalan's, Dec 12):
  1. an item for every work item and every deliverable part;
  2. every step names one of the worker's tools, as the plan prompt lists them;
  3. every item has writes and done_when;
  4. every depends_on id exists (I0, the precedence item, counts);
  5. no item says "same as" another;
  6. every deliverable's path resolves to a file in the task's output folder (Dec 13).

Decisions:
  - The work items and deliverable parts are the ones the plan names (work_items, and each deliverable's parts).
  - A part is covered when an item's writes name it (plan2_parts.covers: "x.xlsx > Items > C01 rows" covers
    "x.xlsx > Items").
  - The approach is code's, and isn't checked. (Precedence runs before the plan since Dec 13, so the plan has no I0.)
  - A deliverable path is full under the task's folder (submit_plan makes it so); it must sit inside the output
    folder and name one file, not a file and its parts ("out.zip > x.xlsx" names a member, which is a part).
"""

from __future__ import annotations

import posixpath
import re

from ..memory.memory import Memory
from .entities import PlanCheckReport
from .plan2_parts import covers

WORKER_TOOLS = ("search", "read", "record", "solve", "run", "write", "check", "finish")
SAME_AS = re.compile(r"\bsame as\b", re.IGNORECASE)


def check_plan2(memory: Memory, output: str = "") -> PlanCheckReport:
  """The stored plan against the rules above; the reasons it fails, in words for the model. output: the task's output
  folder (rule 6 is checked only when it is given)."""
  items = [i for i in memory.plan_items() if i.kind == "work"]
  work_items = [r[0] for r in memory.conn.execute(
      "SELECT work_item FROM records WHERE kind = 'work_item' AND current = 1 AND work_item != '' ORDER BY row")]
  parts = [p for d in memory.deliverables() for p in d.expected.get("parts") or []]
  report = PlanCheckReport(parts=parts, work_items=work_items)
  if not items:
    report.problems.append("the plan has no items")
    return report

  # 1. Every work item has its item, and every deliverable part an item that writes it.
  for work_item in work_items:
    if not any(i.work_item.lower() == work_item.lower() for i in items):
      report.problems.append(f"work item {work_item} has no item (one item per work item does its whole job)")
  for part in parts:
    if not any(covers(w, part) for i in items for w in i.outputs):
      report.problems.append(f"deliverable part \"{part}\" is in no item's writes")

  # 6. Each deliverable is one file in the task's output folder.
  folder = posixpath.normpath(output) if output else ""
  for entry in memory.deliverables() if folder else []:
    path = posixpath.normpath(entry.name)
    if ">" in entry.name or not path.startswith(folder + "/"):
      report.problems.append(f"deliverable \"{entry.name}\" is not one file in the task's output folder ({folder}): give "
                             "each output's own path, as the task names it, and put a zip's members among its parts")
  ids = {i.item_id for i in items}
  for item in items:
    # 2. Each step names one of the worker's tools.
    for n, step in enumerate(item.steps, 1):
      tool = str(step).split(":", 1)[0].strip().lower()
      if tool not in WORKER_TOOLS:
        report.problems.append(f"{item.item_id} step {n}: \"{tool}\" is not one of the worker's tools "
                               f"({', '.join(WORKER_TOOLS)})")
    # 3. Writes and done_when.
    if not item.outputs:
      report.problems.append(f"{item.item_id}: no writes (the deliverable parts it fills, or the records it makes)")
    if not item.criteria:
      report.problems.append(f"{item.item_id}: no done_when (checks someone can confirm in the output or records)")
    # 4. Its dependencies exist.
    for needed in item.depends_on:
      if needed not in ids:
        report.problems.append(f"{item.item_id}: depends_on {needed}, which is not in the plan")
    # 5. Written out in full.
    texts = [item.text, *map(str, item.steps), *item.outputs, *item.criteria, *item.inputs]
    if any(SAME_AS.search(t) for t in texts):
      report.problems.append(f"{item.item_id}: says \"same as\"; write the item out in full")
  return report
