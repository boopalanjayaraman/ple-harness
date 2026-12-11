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

"""Table lookup (PRD-10): a value from a table in the documents, by an explicit rule; never interpolated unless the
rule says so.

Rules: exact (the row whose key equals it), next_higher (the smallest key at or above it), next_lower (the largest
key at or below it), interpolate (linear between the two rows around it; the exact row when one matches). A key
outside the table, or no row matching, raises LookupError saying why.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from .entities import LookupResult

RULES = ("exact", "next_higher", "next_lower", "interpolate")


def lookup(table: Any, key_column: str, key: float, value_column: str, rule: str = "exact") -> LookupResult:
  """The value in value_column for key in key_column, by rule. table: a DataFrame, or a list of row mappings."""
  if rule not in RULES:
    raise ValueError(f"rule must be one of {', '.join(RULES)}")
  # 1. The table, sorted by its key.
  frame = table if isinstance(table, pd.DataFrame) else pd.DataFrame(list(table))
  frame = frame.sort_values(key_column).reset_index(drop=True)
  keys = frame[key_column].astype(float)

  # 2. An exact match serves every rule.
  exact = frame.index[keys == float(key)]
  if len(exact):
    return LookupResult(value=frame.loc[exact[0], value_column], row=int(exact[0]), rule=rule)
  if rule == "exact":
    raise LookupError(f"no row with {key_column} = {key}")

  # 3. The rows around the key.
  above, below = frame.index[keys > key], frame.index[keys < key]
  if rule == "next_higher":
    if not len(above):
      raise LookupError(f"{key} is above the table's largest {key_column}")
    return LookupResult(value=frame.loc[above[0], value_column], row=int(above[0]), rule=rule)
  if rule == "next_lower":
    if not len(below):
      raise LookupError(f"{key} is below the table's smallest {key_column}")
    return LookupResult(value=frame.loc[below[-1], value_column], row=int(below[-1]), rule=rule)
  if not len(above) or not len(below):
    raise LookupError(f"{key} is outside the table's {key_column} range: no interpolation outside it")
  low, high = int(below[-1]), int(above[0])
  x0, x1 = keys[low], keys[high]
  y0, y1 = float(frame.loc[low, value_column]), float(frame.loc[high, value_column])
  return LookupResult(value=y0 + (y1 - y0) * (float(key) - x0) / (x1 - x0), row=low, rule=rule)
