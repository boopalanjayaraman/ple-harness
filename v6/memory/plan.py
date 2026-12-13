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

"""The next ready item of the plan: a priority queue with dependencies.

Decisions:
  - Unresolved errors come first, then failed hard requirements, then plan items. A plan item is ready when it is
    pending or in progress and every item it depends on is done or blocked; among ready items the highest priority
    wins, then the oldest.
  - A blocked item doesn't hold up the items that wait for it (D-47): they start anyway, with its gaps in their brief
    as assumptions. On Dec 10 one blocked recording item held up every later item, and no design ran.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .entities import PlanItem

PROBLEM_PRIORITY = 1000   # errors and failed hard requirements rank above any plan item


LIST_FIELDS = ("depends_on", "serves", "steps", "inputs", "outputs", "criteria")   # kept as JSON in plan_items


def as_list(value: Any) -> list[Any]:
  """A list field as given: nothing is an empty list, a single value a list of one."""
  if value is None or value == "":
    return []
  return list(value) if isinstance(value, (list, tuple)) else [value]


def item_from_row(row: sqlite3.Row) -> PlanItem:
  lists = {name: json.loads(row[name] or "[]") for name in LIST_FIELDS}
  return PlanItem(item_id=row["id"], text=row["text"], status=row["status"], priority=row["priority"],
                  work_item=row["work_item"] or "", note=row["note"] or "", kind=row["kind"] or "work",
                  round=row["round"] or 0, step=row["step"] or 0, carried=row["carried"] or 0,
                  pass_name=row["pass_name"] or "", cap=row["cap"] or 0, calls_used=row["calls_used"] or 0,
                  gap=row["gap"] or "", **lists)


def plan_order(conn: sqlite3.Connection, lowest_first: bool = False) -> list[PlanItem]:
  """Every plan item in the order the queue takes them: highest priority first, then the oldest; lowest_first (the
  plan of V6_PLAN2, where 1 comes first): lowest priority number first, then the oldest."""
  order = "priority, seq" if lowest_first else "priority DESC, seq"
  return [item_from_row(r) for r in conn.execute(f"SELECT * FROM plan_items ORDER BY {order}")]


def next_plan_item(conn: sqlite3.Connection, pass_name: str | None = None,
                   only: set[str] | None = None, lowest_first: bool = False,
                   blocked_holds: bool = False) -> PlanItem | None:
  """The next ready item of the plan itself (work and fix items; errors and failed requirements left out): the
  highest-priority pending or in-progress item whose dependencies are done or blocked; of one pass, and among some
  ids, when given; lowest_first for the plan of V6_PLAN2. blocked_holds (V6_PLAN2, Dec 14): a blocked dependency
  holds the item, which goes to the re-plan, as its prompt says ("each waits for an item that is blocked or not
  done"); in today's loop D-47 lets it start."""
  items = plan_order(conn, lowest_first)
  settled = {i.item_id for i in items if i.status == "done" or (i.status == "blocked" and not blocked_holds)}
  for item in items:
    if pass_name is not None and item.pass_name != pass_name:
      continue
    if only is not None and item.item_id not in only:
      continue
    if item.kind in ("work", "fix") and item.status in ("pending", "in progress") and set(item.depends_on) <= settled:
      return item
  return None


def next_ready(conn: sqlite3.Connection) -> PlanItem | None:
  # 1. The oldest unresolved error.
  error = conn.execute("SELECT id, tool, message FROM errors WHERE status = 'open' ORDER BY id LIMIT 1").fetchone()
  if error:
    return PlanItem(item_id=f"error-{error['id']}", text=f"Resolve the {error['tool']} error: {error['message'][:200]}",
                    status="pending", priority=PROBLEM_PRIORITY)

  # 2. A failed hard requirement.
  failed = conn.execute("SELECT id, work_item, wording FROM records WHERE kind = 'requirement' AND current = 1 "
                        "AND status = 'failed' AND json_extract(fields, '$.hard') = 1 ORDER BY row LIMIT 1").fetchone()
  if failed:
    return PlanItem(item_id=failed["id"], text=f"Failed hard requirement {failed['id']}: {failed['wording'][:200]}",
                    status="pending", priority=PROBLEM_PRIORITY, work_item=failed["work_item"] or "")

  # 3. The highest-priority plan item whose dependencies are done.
  rows = conn.execute("SELECT * FROM plan_items ORDER BY priority DESC, seq").fetchall()
  settled = {r["id"] for r in rows if r["status"] in ("done", "blocked")}
  for row in rows:
    if row["status"] in ("pending", "in progress") and set(json.loads(row["depends_on"] or "[]")) <= settled:
      return item_from_row(row)
  return None
