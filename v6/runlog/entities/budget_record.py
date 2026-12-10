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

"""BudgetRecord: the run's budget at one of its turning points (PRD-9, PRD-13)."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class BudgetRecord:
  event: str                      # budgets set, pass 1 start, pass 1 end, round start, final assembly, fallback
  calls: int                      # model calls so far
  usd_used: float                 # money spent so far
  usd_left: float                 # money left for new work (final assembly's share kept back)
  minutes_used: float             # since the run started
  minutes_left: float             # until new work stops
  pass1_ceiling_usd: float        # pass 1's ceiling (0 without a money limit)
  round: int = 0                  # the improvement round, for a round start
  limits: dict[str, Any] = field(default_factory=dict)   # budgets set: money, time, pass 1's shares, F
  overrun: bool = False           # pass 1 end: it ran past its ceiling to draft undrafted work items
  # A round start: its ranked gaps and the items chosen. In a submission, kinds and ids only (no words).
  gaps: list[dict[str, Any]] = field(default_factory=list)     # each {kind, item_id, work_item, why}
  chosen: list[dict[str, Any]] = field(default_factory=list)   # each {item_id, cap, gap}
  note: str = ""                  # what happened, in a few words (dev runs only)
