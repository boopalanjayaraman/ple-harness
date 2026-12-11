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

"""Catalog selection (PRD-10): from a table of options (sizes, ratings, equipment), the rows that pass every rule,
and the best of them by a measure; when none pass, which rule removed the last candidates."""

from __future__ import annotations

from typing import Any, Callable

from .entities import CatalogResult


class NoneLeft(Exception):
  """No row passed: rule is the one that removed the last candidates, removed how many it removed."""

  def __init__(self, rule: str, removed: int):
    super().__init__(f"no row passes: rule '{rule}' removed the last {removed} candidates")
    self.rule, self.removed = rule, removed


def select(rows: list[dict[str, Any]], rules: dict[str, Callable[[dict[str, Any]], bool]], measure: str,
           smallest: bool = True) -> CatalogResult:
  """The row passing every rule (applied in order) with the smallest (or largest) value of measure."""
  # 1. Each rule in turn narrows the candidates.
  left = list(rows)
  for name, rule in rules.items():
    passing = [r for r in left if rule(r)]
    if not passing:
      raise NoneLeft(name, len(left))
    left = passing

  # 2. The best by the measure.
  best = min(left, key=lambda r: r[measure]) if smallest else max(left, key=lambda r: r[measure])
  return CatalogResult(row=best, passed=len(left))
