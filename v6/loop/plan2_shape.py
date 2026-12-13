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

"""parse_plan: a submit_plan call's arguments read into a SubmittedPlan, with every problem of shape (V6_PLAN2).

Decisions:
  - Shape only: the keys the plan prompt's output names, with their types. What the plan says (an item for every
    work item, steps naming the worker's tools, depends_on ids that exist) is the plan check's (plan2_check.py).
  - A missing list is an empty list (an item without writes is the plan check's to report); a missing or wrong
    approach, id, title, work_item or priority is a shape problem.
  - Priority is 1, 2 or 3, as the prompt orders them; a number sent as text ("2") is taken.
  - Item ids are unique and never "I0", which is the seeded precedence item.
  - The problems name the item by its place and id, so the model can fix them in one go.
"""

from __future__ import annotations

from typing import Any

from .entities import PlannedDeliverable, PlannedItem, PlannedStep, PlannedWorkItem, SubmittedPlan

SEEDED = "I0"          # the precedence item's id, added by code
PRIORITIES = (1, 2, 3)


def parse_plan(args: dict[str, Any]) -> tuple[SubmittedPlan | None, list[str]]:
  """The plan, or None with the reasons its shape is wrong."""
  problems: list[str] = []
  # 1. The plan's own fields.
  approach = args.get("approach")
  if not isinstance(approach, str) or not approach.strip():
    problems.append("approach: the method in 3 to 5 sentences, as text")
  open_points = strings(args.get("open_points"), "open_points", problems)
  work_items = [PlannedWorkItem(id=str(w.get("id", "")).strip(), name=str(w.get("name", "")))
                for w in objects(args.get("work_items"), "work_items", problems)]
  problems += [f"work_items[{n}]: id is empty" for n, w in enumerate(work_items) if not w.id]
  deliverables = [PlannedDeliverable(path=str(d.get("path", "")).strip(), format=str(d.get("format", "")).strip(),
                                     parts=strings(d.get("parts"), f"deliverables[{n}].parts", problems))
                  for n, d in enumerate(objects(args.get("deliverables"), "deliverables", problems))]
  problems += [f"deliverables[{n}]: path is empty" for n, d in enumerate(deliverables) if not d.path]

  # 2. Its items.
  raw_items = objects(args.get("items"), "items", problems)
  if not raw_items and isinstance(args.get("items"), list):
    problems.append("items: the plan has no items")
  items = [item for n, raw in enumerate(raw_items) if (item := parse_item(raw, n, problems)) is not None]

  # 3. Ids: unique, and not the seeded item's.
  seen: set[str] = set()
  for item in items:
    if item.id == SEEDED:
      problems.append(f"{item.id}: I0 is the precedence item code adds; number your items from I1")
    elif item.id in seen:
      problems.append(f"{item.id}: the id is used twice")
    seen.add(item.id)
  if problems:
    return None, problems
  return SubmittedPlan(approach=approach.strip(), work_items=work_items, deliverables=deliverables, items=items,
                       open_points=open_points), []


def parse_item(raw: dict[str, Any], n: int, problems: list[str]) -> PlannedItem | None:
  """One item, or None (with its problems added) when a required field is missing or of the wrong type."""
  item_id = str(raw.get("id", "")).strip()
  where = f"items[{n}] ({item_id or 'no id'})"
  found = len(problems)
  # 1. Its required single fields.
  if not item_id:
    problems.append(f"{where}: id is empty")
  title = raw.get("title")
  if not isinstance(title, str) or not title.strip():
    problems.append(f"{where}: title is empty")
  work_item = raw.get("work_item")
  if not isinstance(work_item, str) or not work_item.strip():
    problems.append(f"{where}: work_item is empty (a work item's id, or shared)")
  priority = as_priority(raw.get("priority"))
  if priority is None:
    problems.append(f"{where}: priority must be 1, 2 or 3")

  # 2. Its lists, and its steps as tool and what it does.
  lists = {name: strings(raw.get(name), f"{where}.{name}", problems)
           for name in ("depends_on", "applies", "writes", "done_when")}
  steps = []
  for step in objects(raw.get("steps"), f"{where}.steps", problems):
    steps.append(PlannedStep(tool=str(step.get("tool", "")).strip(), does=str(step.get("does", "")).strip()))
  if len(problems) > found:
    return None
  return PlannedItem(id=item_id, title=title.strip(), work_item=work_item.strip(), priority=priority, steps=steps,
                     **lists)


def as_priority(value: Any) -> int | None:
  """1, 2 or 3, from a whole number or its text; None otherwise."""
  try:
    number = int(str(value).strip())
  except (TypeError, ValueError):
    return None
  return number if number in PRIORITIES and float(str(value).strip()) == number else None


def strings(value: Any, where: str, problems: list[str]) -> list[str]:
  """A list of texts; nothing is an empty list."""
  if value is None:
    return []
  if not isinstance(value, list) or not all(isinstance(v, (str, int, float)) for v in value):
    problems.append(f"{where}: a list of texts")
    return []
  return [str(v).strip() for v in value if str(v).strip()]


def objects(value: Any, where: str, problems: list[str]) -> list[dict[str, Any]]:
  """A list of objects; nothing is an empty list."""
  if value is None:
    return []
  if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
    problems.append(f"{where}: a list of objects")
    return []
  return value
