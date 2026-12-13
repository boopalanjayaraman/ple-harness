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

"""ReviewGap: one gap a submitted review names (V6_PLAN2), as the review prompt's output gives its fields."""

from dataclasses import dataclass


@dataclass
class ReviewGap:
  id: str                         # e.g. "G1"
  where: str                      # file > sheet > row, or file > section
  kind: str                       # missing part, wrong value, untraced number, requirement not met, register, finding,
                                  # report
  work_item: str                  # a work item's id, or "shared"
  problem: str
  evidence: str                   # record id, page or value
  fix: str                        # what correct looks like
