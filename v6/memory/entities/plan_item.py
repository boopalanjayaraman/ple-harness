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

"""PlanItem: one step of the plan."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class PlanItem:
  item_id: str                    # e.g. "plan-4"
  text: str                       # the goal (for the plan step's own item: the approach)
  status: str = "pending"         # pending, in progress, done, blocked
  priority: int = 0               # higher first
  depends_on: list[str] = field(default_factory=list)
  work_item: str = ""
  note: str = ""                  # short note on why (feeds summary.md)
  kind: str = "work"              # plan (the approach), work, review, fix
  serves: list[str] = field(default_factory=list)     # the work items and deliverable parts it serves
  steps: list[Any] = field(default_factory=list)      # its steps in order, each naming the tool or script to use
  inputs: list[str] = field(default_factory=list)     # what it needs: records, files, outputs of earlier items
  outputs: list[str] = field(default_factory=list)    # what it produces: records, files, sheets
  criteria: list[str] = field(default_factory=list)   # its acceptance criteria
  round: int = 0                  # 0 for the first pass; the fix round that added it otherwise
  step: int = 0                   # the last model call that worked on it
  carried: int = 0                # how many times it was carried into a new round after being blocked
  pass_name: str = ""             # the pass it runs in: "draft" (pass 1), "round N", or "" when only proposed
                                  # (added in a review or an improvement round: ranked as a gap, PRD-13)
  cap: int = 0                    # its calls at most (0: the loop's item cap); set by the plan or by code
  calls_used: int = 0             # the calls its stretches have made
  gap: str = ""                   # the gap it closes, "kind: why" (improvement rounds; a review's fix item)
