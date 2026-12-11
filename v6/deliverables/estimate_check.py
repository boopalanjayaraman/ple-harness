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

"""estimate_problems (PRD-15 requirement 4): the estimate kept in memory (calculation records tagged "estimate",
written by solve from blocks.estimate_records) checked by code, with V6_ESTIMATE on.

  - Roll-ups add up: each alternative's direct cost is the sum of its lines' direct costs; each markup is its rate
    times its base; the total is the direct cost plus the markups.
  - Every rate has a source: each record an estimate value names is recorded; a markup's rate is a requirement or a
    fact.
  - One recommendation per work item that has two or more alternatives.
Live formulas are checked where the spec asks for them (check's "formula not live"), and recalculated by the writer
itself when it writes them (blocks.write_estimate).

Decisions:
  - When the same name was recorded more than once (the estimate priced again), the latest record counts.
  - Amounts compare within 0.01 % of the larger one.
"""

from __future__ import annotations

import json
from typing import Any

from ..memory.memory import Memory
from .entities import CheckProblem

TOLERANCE = 1e-4


def latest_estimate(memory: Memory) -> dict[str, dict[str, Any]]:
  """The latest current estimate record of each name: its id, value, unit, inputs and work item."""
  out = {}
  for record_id, work_item, fields in memory.conn.execute(
      "SELECT id, work_item, fields FROM records WHERE kind = 'calculation' AND current = 1 AND "
      "json_extract(fields, '$.tag') = 'estimate' ORDER BY row"):
    values = json.loads(fields or "{}")
    out[str(values.get("name", ""))] = {"id": record_id, "result": values.get("result"), "unit": values.get("unit", ""),
                                        "inputs": values.get("inputs") or [], "work_item": work_item or ""}
  return out


def number(record: dict[str, Any] | None) -> float | None:
  try:
    return float(record["result"]) if record else None
  except (TypeError, ValueError):
    return None


def close(a: float, b: float) -> bool:
  return abs(a - b) <= TOLERANCE * max(1.0, abs(a), abs(b))


def estimate_problems(memory: Memory) -> list[CheckProblem]:
  """The estimate's roll-ups, rate sources and recommendations, checked from the records."""
  from ..runtime.blocks.units import Q  # pylint: disable=import-outside-toplevel
  records = latest_estimate(memory)
  if not records:
    return []
  problems = []
  alternatives = sorted({n.split("/")[1] for n in records if n.endswith("/total")})
  for alt in alternatives:
    # 1. The direct cost is the sum of the lines'.
    prefix = f"estimate/{alt}/"
    lines = [number(r) for n, r in records.items() if n.startswith(prefix + "line/") and n.endswith("/direct")]
    direct, total = number(records.get(prefix + "direct")), number(records.get(prefix + "total"))
    if direct is not None and lines and not close(direct, sum(v for v in lines if v is not None)):
      problems.append(CheckProblem("estimate", "estimate roll-up", f"{alt}: direct cost {direct:g} is not the sum of "
                                   f"its lines' direct costs ({sum(v for v in lines if v is not None):g})"))

    # 2. Each markup is its rate times its base; its rate is a requirement or a fact.
    markups = [n for n in records if n.startswith(prefix + "markup/") and not n.endswith("/base")]
    for name in markups:
      amount, base = number(records[name]), number(records.get(name + "/base"))
      rate_id = (records[name]["inputs"] or [""])[0]
      kind, rate = rate_record(memory, rate_id)
      if kind not in ("requirement", "fact"):
        problems.append(CheckProblem("estimate", "estimate rate source", f"{name}: its rate names {rate_id or 'nothing'}"
                                     ", which is not a recorded requirement or fact"))
        continue
      fraction = float(Q(rate[0], rate[1] or "dimensionless").to("dimensionless").magnitude)
      if amount is not None and base is not None and not close(amount, fraction * base):
        problems.append(CheckProblem("estimate", "estimate roll-up", f"{name}: {amount:g} is not its rate "
                                     f"({rate[0]} {rate[1]}) times its base {base:g}"))

    # 3. The total is the direct cost plus the markups.
    added = sum(number(records[n]) or 0 for n in markups)
    if direct is not None and total is not None and not close(total, direct + added):
      problems.append(CheckProblem("estimate", "estimate roll-up", f"{alt}: total {total:g} is not the direct cost "
                                   f"plus the markups ({direct + added:g})"))

  # 4. Every record an estimate value names is recorded.
  named = {i for r in records.values() for i in r["inputs"]}
  missing = sorted(i for i in named if not memory.conn.execute(
      "SELECT 1 FROM records WHERE id = ? AND current = 1", (i,)).fetchone())
  if missing:
    problems.append(CheckProblem("estimate", "estimate rate source", f"estimate values name records that aren't "
                                 f"recorded: {', '.join(missing[:10])}"))

  # 5. One recommendation per work item with two or more alternatives.
  by_item: dict[str, list[str]] = {}
  for alt in alternatives:
    by_item.setdefault(records[f"estimate/{alt}/total"]["work_item"], []).append(alt)
  for work_item, alts in by_item.items():
    if len(alts) > 1 and f"estimate/{work_item or 'task'}/recommended" not in records:
      problems.append(CheckProblem("estimate", "estimate recommendation", f"{work_item or 'the task'} has "
                                   f"{len(alts)} alternatives ({', '.join(alts)}) and no recommendation"))
  return problems


def rate_record(memory: Memory, record_id: str) -> tuple[str, tuple[float, str]]:
  """A rate record's kind, and its value (the first number) and unit."""
  row = memory.conn.execute("SELECT kind, fields FROM records WHERE id = ? AND current = 1", (record_id,)).fetchone()
  if not row:
    return "", (0.0, "")
  values = json.loads(row["fields"] or "{}")
  from ..memory.fact_conflicts import as_number  # pylint: disable=import-outside-toplevel
  return row["kind"], (as_number(values.get("value")) or 0.0, str(values.get("unit", "")))
