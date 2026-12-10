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

"""Gap: one thing between the deliverable and a good one, ranked by code for an improvement round (PRD-13 item 2)."""

from dataclasses import dataclass


@dataclass
class Gap:
  kind: str                       # blank part, unfinished item, hard requirement, register, finding, report
  why: str                        # what is missing, in words for the model
  work_item: str = ""             # the work item it concerns, if one
  part: str = ""                  # the deliverable part it concerns ("file/sheet", "file#section"), if one
  item_id: str = ""               # the plan item it is: an unfinished item, or one proposed by a review or a work item
  from_code: bool = False         # found by code (check, the records, the deliverable); else it is a plan item

  @property
  def label(self) -> str:
    """How an item names the gap it closes: "kind: why"."""
    return f"{self.kind}: {self.why}"

  @property
  def key(self) -> str:
    """What identifies it from one ranking to the next: a code gap by its words, a plan item by its id."""
    return self.label if self.from_code else self.item_id
