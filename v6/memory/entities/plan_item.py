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
  text: str
  status: str = "pending"         # pending, in progress, done, blocked
  priority: int = 0               # higher first
  depends_on: list[str] = field(default_factory=list)
  work_item: str = ""
  note: str = ""                  # short note on why (feeds summary.md)
