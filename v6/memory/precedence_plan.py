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

"""The first plan item of every run: settle document precedence (seeded by the harness at the start)."""

from __future__ import annotations

from .entities import PlanChange, PlanItem
from .memory import Memory

FIRST_PRIORITY = 100   # above every other plan item; only open errors and failed hard requirements come before it
FIRST_CAP = 8          # its calls in pass 1 (the plan may change it): a ruling from a transmittal or an order-of-
                       # precedence clause; on Dec 10 it took a whole 15-call stretch, which pass 1 can't afford
TEXT = ("Settle document precedence first: for each document that governs, is current, or is superseded, record "
        "kind=precedence (status governing/current/superseded, rank 1 = highest, and the source and quote of the "
        "clause that says so). If no document settles it, record kind=precedence_none with the reason.")


def seed_precedence_item(memory: Memory, item_id: str = "", priority: int = FIRST_PRIORITY) -> PlanItem:
  """Adds the precedence item at the top of the plan (once). With V6_PLAN2 it is "I0" at priority 1, the plan
  prompt's highest."""
  row = memory.conn.execute("SELECT id FROM plan_items WHERE text = ?", (TEXT,)).fetchone()
  if row:
    return memory.plan(PlanChange("update", row["id"], {}))
  fields = {
      "text": TEXT, "priority": priority, "kind": "work", "serves": ["document precedence"],
      "pass_name": "draft", "cap": FIRST_CAP,
      "steps": ["search for the clause that sets the order of documents (transmittal, order of precedence, "
                "amendments, superseded)", "read the pages found", "record kind=precedence for each document, or "
                "kind=precedence_none with the reason"],
      "inputs": ["task files"], "outputs": ["precedence"],
      "criteria": ["every governing, current and superseded document is marked with its basis, or "
                   "precedence_none is recorded with the reason"]}
  return memory.add_plan_item(item_id, fields) if item_id else memory.plan(PlanChange("add", fields=fields))
