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

"""Results tested against requirement limits (PRD-10 "Requirement limits", D-43; on with the computation runtime):
a calculation that names the requirements it applies is tested against each one's limits, after converting units,
and the requirement is marked met or failed.

Decisions:
  - Every named requirement with limits is tested; which limit applies to which result is the model's, by naming it.
  - A text result (a size "4/0") isn't tested; a unit that won't convert is a unit error, never a pass.
  - A failed requirement is a gap of the "failing hard requirement" kind (PRD-13), ranked near the top, and the model
    is told at once, in the record's notes.
"""

from __future__ import annotations

from typing import Any

from .entities import Calculation
from .limits import as_number


def within(value: float, limits: dict[str, Any]) -> bool:
  """True when the value meets both ends (each included unless the limits say otherwise)."""
  low, high = as_number(limits.get("min")), as_number(limits.get("max"))
  if low is not None and (value < low or (value == low and limits.get("min_included") is False)):
    return False
  return high is None or not (value > high or (value == high and limits.get("max_included") is False))


def test_limits(memory: Any, calculation_id: str, calculation: Calculation) -> list[str]:
  """Each named requirement's limits tested against the result; the requirement marked met or failed. The notes."""
  from ..runtime.blocks.units import Q  # pylint: disable=import-outside-toplevel
  value = as_number(calculation.result)
  if value is None:
    return []
  notes = []
  for requirement_id in calculation.requirements:
    # 1. The requirement's limits, if it has any.
    try:
      limits = memory.get(requirement_id).fields.get("limits") or {}
    except KeyError:
      notes.append(f"{calculation_id} names {requirement_id}, which isn't recorded")
      continue
    if not limits:
      continue

    # 2. The result in the limits' unit, then tested.
    try:
      converted = float(Q(value, calculation.unit or "dimensionless").to(limits.get("unit") or "dimensionless").magnitude)
    except Exception as exc:  # pylint: disable=broad-except
      notes.append(f"unit error: {calculation_id} ({value} {calculation.unit}) can't be tested against "
                   f"{requirement_id}'s limits in {limits.get('unit')}: {exc}")
      continue
    met = within(converted, limits)
    memory.update_record(requirement_id, {"status": "met" if met else "failed"}, confirmed=True)
    if not met:
      notes.append(f"rule failed: {calculation_id} {calculation.name} = {value:g} {calculation.unit} is outside "
                   f"{requirement_id}'s limits (min {limits.get('min')}, max {limits.get('max')} {limits.get('unit')}"
                   f"); fix the design, or record why")
  return notes
