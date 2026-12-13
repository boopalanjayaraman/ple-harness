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

"""PlannedItem: one item of a submitted plan (V6_PLAN2), as the plan prompt's output names its fields."""

from dataclasses import dataclass, field

from .planned_step import PlannedStep


@dataclass
class PlannedItem:
  id: str                         # e.g. "I3"
  title: str                      # what the item does
  work_item: str                  # a work item's id, or "shared"
  priority: int                   # 1 requirements and shared inputs, 2 work items, 3 findings, report, final message
  depends_on: list[str] = field(default_factory=list)   # ids of the items whose output it needs
  applies: list[str] = field(default_factory=list)      # the requirements it must meet
  steps: list[PlannedStep] = field(default_factory=list)
  writes: list[str] = field(default_factory=list)       # deliverable parts (file > sheet > rows) or records it makes
  done_when: list[str] = field(default_factory=list)    # checks someone can confirm in the output or the records
