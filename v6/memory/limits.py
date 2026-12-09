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

"""A requirement's limits (PRD-10 "Requirement limits", recorded as PRD-11 item 17 asks): the range a value must fall
in, checked when recorded for simple facts only (D-24). Testing results against the limits is PRD-10's runtime, not
built yet.

Checks:
  - at least a min or a max is given, each a number, and a unit;
  - min is not above max;
  - each number given appears in the requirement's source text, as stored by code (compared as numbers: 30 and 30.0,
    1,200 and 1200 are the same).
Whether a row of a table *is* a min and max for a parameter is the model's judgement.
"""

from __future__ import annotations

from typing import Any

from .source_text import tokens


def as_number(value: Any) -> float | None:
  try:
    return float(str(value).replace(",", "").strip())
  except (TypeError, ValueError):
    return None


def limits_problems(limits: dict[str, Any], source_text: str) -> str:
  """"" when the limits are sound; else what to change."""
  if not limits:
    return ""
  # 1. The bounds: numbers, at least one, with a unit, in order.
  low, high = limits.get("min"), limits.get("max")
  bounds = {name: as_number(v) for name, v in (("min", low), ("max", high)) if v not in (None, "")}
  if not bounds:
    return "limits need a min, a max, or both"
  if any(v is None for v in bounds.values()):
    return "limits min and max must be numbers"
  if not str(limits.get("unit", "")).strip():
    return "limits need their unit"
  if "min" in bounds and "max" in bounds and bounds["min"] > bounds["max"]:
    return f"limits: min {low} is above max {high}"

  # 2. Each number in the stored source text.
  numbers = {as_number(t[0]) for t in tokens(source_text) if t[0][0].isdigit()}
  missing = [str(v) for v in (low, high) if v not in (None, "") and as_number(v) not in numbers]
  if missing:
    return f"limits: {', '.join(missing)} not found in the source text: {source_text[:160]!r}"
  return ""
