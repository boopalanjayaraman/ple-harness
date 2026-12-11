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

"""RunLogContents: everything read from one log file, by record type."""

from dataclasses import dataclass, field
from typing import Any

from .budget_record import BudgetRecord
from .context_build import ContextBuild
from .graded import Graded
from .model_call import ModelCall
from .plan_record import PlanRecord
from .run_end import RunEnd
from .run_start import RunStart
from .solve_record import SolveRecord
from .tool_call import ToolCall


@dataclass
class RunLogContents:
  run_id: str
  format_version: int
  start: RunStart | None = None
  calls: list[ModelCall] = field(default_factory=list)
  tools: list[ToolCall] = field(default_factory=list)
  builds: list[ContextBuild] = field(default_factory=list)
  plans: list[PlanRecord] = field(default_factory=list)
  budgets: list[BudgetRecord] = field(default_factory=list)
  solves: list[SolveRecord] = field(default_factory=list)
  messages: dict[str, dict[str, Any]] = field(default_factory=dict)       # message id -> message
  tool_lists: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
  end: RunEnd | None = None
  graded: Graded | None = None
  unreadable_lines: int = 0
