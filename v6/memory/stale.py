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

"""Stale calculations (PRD-10 requirement 3): a calculation is stale when one of its input records has a newer
version than the calculation itself, and no later calculation of the same name and work item replaced it."""

from __future__ import annotations

import json
import sqlite3

from .entities.stale_calculation import StaleCalculation


def stale_calculations(conn: sqlite3.Connection) -> list[StaleCalculation]:
  """Every current calculation whose inputs changed after it, not replaced since."""
  newest = {r[0]: r[1] for r in conn.execute("SELECT id, MAX(row) FROM records GROUP BY id")}
  calculations = conn.execute("SELECT id, row, work_item, fields FROM records WHERE kind = 'calculation' AND "
                              "current = 1 ORDER BY row").fetchall()
  latest_by_name: dict[tuple[str, str], int] = {}
  for _, row, work_item, fields in calculations:
    latest_by_name[(str(json.loads(fields or "{}").get("name", "")).lower(), work_item or "")] = row
  stale = []
  for calculation_id, row, work_item, fields in calculations:
    values = json.loads(fields or "{}")
    changed = [i for i in values.get("inputs") or [] if newest.get(i, 0) > row]
    replaced = latest_by_name.get((str(values.get("name", "")).lower(), work_item or ""), row) > row
    if changed and not replaced:
      stale.append(StaleCalculation(calculation_id=calculation_id, name=str(values.get("name", "")),
                                    work_item=work_item or "", script=str(values.get("script", "")), changed=changed,
                                    inputs_row=max(newest[i] for i in changed)))
  return stale
