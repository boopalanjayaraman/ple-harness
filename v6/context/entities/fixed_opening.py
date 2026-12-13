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

"""FixedOpening: the part of every request that never changes during a run."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class FixedOpening:
  instructions: str               # the harness's instructions to the model
  task_instruction: str           # the task's instruction, word for word
  file_overview: str              # from intake
  memory_schema: str              # the memory database's tables, for the query tool
  tools: list[dict[str, Any]] = field(default_factory=list)   # the tool list, in the model API's format
  task_packages: str = ""         # the Python packages installed in the task's container
  with_state: bool = True         # state.json and summary.md last; off for the plan step with V6_PLAN2 (its brief
                                  # carries the budget, and the state describes PRD-13's passes)
