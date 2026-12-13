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

"""SubmittedPlan: the whole plan the submit_plan tool takes in one call (V6_PLAN2)."""

from dataclasses import dataclass, field

from .planned_deliverable import PlannedDeliverable
from .planned_item import PlannedItem
from .planned_work_item import PlannedWorkItem


@dataclass
class SubmittedPlan:
  approach: str                   # the method in 3 to 5 sentences
  work_items: list[PlannedWorkItem] = field(default_factory=list)
  deliverables: list[PlannedDeliverable] = field(default_factory=list)
  items: list[PlannedItem] = field(default_factory=list)
  open_points: list[str] = field(default_factory=list)   # what the plan can't settle yet, and which item settles it
