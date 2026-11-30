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

Decision: unresolved errors come first, then failed hard requirements, then plan items. A plan item is ready when it
is pending or in progress and every item it depends on is done; among ready items the highest priority wins, then the
oldest.
"""

from __future__ import annotations

import json
import sqlite3

from .entities import PlanItem

PROBLEM_PRIORITY = 1000   # errors and failed hard requirements rank above any plan item


def item_from_row(row: sqlite3.Row) -> PlanItem:
  return PlanItem(item_id=row["id"], text=row["text"], status=row["status"], priority=row["priority"],
                  depends_on=json.loads(row["depends_on"] or "[]"), work_item=row["work_item"] or "",
                  note=row["note"] or "")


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
  done = {r["id"] for r in rows if r["status"] == "done"}
  for row in rows:
    if row["status"] in ("pending", "in progress") and set(json.loads(row["depends_on"] or "[]")) <= done:
      return item_from_row(row)
  return None
