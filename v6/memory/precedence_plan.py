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
TEXT = ("Settle document precedence first: for each document that governs, is current, or is superseded, record "
        "kind=precedence (status governing/current/superseded, rank 1 = highest, and the source and quote of the "
        "clause that says so). If no document settles it, record a decision whose question names precedence.")


def seed_precedence_item(memory: Memory) -> PlanItem:
  """Adds the precedence item at the top of the plan (once)."""
  row = memory.conn.execute("SELECT id FROM plan_items WHERE text = ?", (TEXT,)).fetchone()
  if row:
    return memory.plan(PlanChange("update", row["id"], {}))
  return memory.plan(PlanChange("add", fields={"text": TEXT, "priority": FIRST_PRIORITY}))
