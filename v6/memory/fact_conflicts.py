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

"""Facts that disagree: two facts for the same quantity (same name, unit and work item) with different values,
from different documents (D-71). Code only compares; whether it is a real conflict is the model's call (D-24): it
records a finding, or a decision saying why not, naming both fact ids.

Decisions:
  - Names, units and work items are compared ignoring case and spacing; values as numbers when both read as one
    (the first number in each: "560 A" and "560" agree), else as text.
  - Units must match as written. Converting units waits for the units library (PRD-10); until then "560 A" and
    "0.56 kA" are not compared.
  - A pair is settled once a current finding or decision mentions both fact ids anywhere in its fields.
"""

from __future__ import annotations

import json
import re
import sqlite3

from .entities.fact_conflict import FactConflict

NUMBER = re.compile(r"-?\d+(?:,\d{3})*(?:\.\d+)?")


def same(text: object) -> str:
  return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def as_number(value: object) -> float | None:
  """The first number in a value ("560 A" -> 560.0), or None."""
  match = NUMBER.search(str(value or ""))
  return float(match.group().replace(",", "")) if match else None


def values_differ(first: object, second: object) -> bool:
  a, b = as_number(first), as_number(second)
  if a is not None and b is not None:
    return abs(a - b) > 1e-9 * max(1.0, abs(a), abs(b))
  return same(first) != same(second)


def fact_conflicts(conn: sqlite3.Connection, only_id: str = "") -> list[FactConflict]:
  """Every unsettled pair of disagreeing facts (only those with only_id, when given)."""
  # 1. The current facts, grouped by quantity.
  groups: dict[tuple[str, str, str], list[tuple[str, dict, str]]] = {}
  for record_id, fields, document in conn.execute("SELECT id, fields, source_document FROM records WHERE kind = "
                                                  "'fact' AND current = 1 ORDER BY row"):
    values = json.loads(fields or "{}")
    key = (same(values.get("name")), same(values.get("unit")), same(values.get("work_item")))
    groups.setdefault(key, []).append((record_id, values, document or ""))

  # 2. The texts of the findings and decisions that may settle a pair.
  settling = [fields or "" for (fields,) in conn.execute(
      "SELECT fields FROM records WHERE kind IN ('finding', 'decision') AND current = 1")]

  # 3. Each pair from different documents with different values, not settled yet.
  conflicts = []
  for facts in groups.values():
    for n, (first_id, first, first_doc) in enumerate(facts):
      for second_id, second, second_doc in facts[n + 1:]:
        if only_id and only_id not in (first_id, second_id):
          continue
        if first_doc == second_doc or not values_differ(first.get("value"), second.get("value")):
          continue
        if any(first_id in text and second_id in text for text in settling):
          continue
        conflicts.append(FactConflict(name=str(first.get("name", "")), unit=str(first.get("unit", "")),
                                      work_item=str(first.get("work_item", "")), first_id=first_id,
                                      first_value=str(first.get("value", "")), first_document=first_doc,
                                      second_id=second_id, second_value=str(second.get("value", "")),
                                      second_document=second_doc))
  return conflicts
