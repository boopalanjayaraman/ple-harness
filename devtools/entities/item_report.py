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

"""ItemReport: one item of one scored task, from the grader's output and the deliverable."""

from dataclasses import dataclass, field
from typing import Any

from .check_result import CheckResult


@dataclass
class ItemReport:
  task: str
  item: str                       # the item's id (e.g. "C01")
  graded: bool                    # listed in the grader's items, so it counts towards the score
  score: float | None = None      # the grader's per-item score
  p: float | None = None          # the text score (p)
  objective_raw: float | None = None   # the grader's O_raw
  objective: float | None = None       # the grader's O, as given (the calibrated objective is run-level only)
  checks: list[CheckResult] = field(default_factory=list)
  register_missing: int = 0       # register rows the grader found missing for this item
  in_deliverable: bool | None = None   # the item's id is in an item-id column of the deliverable's workbook
  other: dict[str, Any] = field(default_factory=dict)   # the grader's other per-item fields, unnamed by it (P, G, A, ...)
  causes: dict[str, int] = field(default_factory=dict)  # failed checks by cause
  fallback: str = ""              # what the memory comparison found, when the grader gave no message
