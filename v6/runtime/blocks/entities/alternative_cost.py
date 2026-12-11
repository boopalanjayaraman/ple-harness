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

"""AlternativeCost: one alternative priced: its lines, direct cost, markups, total and life-cycle cost (PRD-15)."""

from dataclasses import dataclass
from typing import Any


@dataclass
class AlternativeCost:
  name: str                               # the alternative's name
  work_item: str                          # the work item it is for
  lines: list[Any]                        # its LineCosts
  direct: Any                             # the sum of the lines' direct costs
  markups: list[Any]                      # its MarkupCosts, in order
  total: Any                              # direct cost plus every markup
  life_cycle: Any                         # present value over the study period (None when not asked)
  permitted: str = ""                     # the decision record that permits it ("" when none does)
