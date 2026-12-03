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

"""PlanRecord: the plan as it stood at one moment (after the plan step, a send-back, each round, the run's end)."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class PlanRecord:
  event: str                      # "plan step", "send-back", "round 0", "round 1", ..., "run end"
  check_passed: bool              # the plan check's result at this moment
  problem_count: int              # how many problems the check found
  counts: dict[str, int] = field(default_factory=dict)   # items by "kind status" (e.g. "work done": 3)
  # Dev runs only (empty otherwise: plan text is model content):
  problems: list[str] = field(default_factory=list)      # each check problem, in words
  approach: str = ""
  items: list[dict[str, Any]] = field(default_factory=list)   # every plan item with all its fields
