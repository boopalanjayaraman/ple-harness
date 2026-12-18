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
"""RunEndV7: v6's run_end record with v7's separate costs (intake, loop, total) and how the run ended."""

from dataclasses import dataclass, field
from typing import Any

from v6.runlog.entities import RunEnd


@dataclass
class RunEndV7(RunEnd):
  intake_cost_usd: float = 0.0
  loop_cost_usd: float = 0.0
  total_cost_usd: float = 0.0
  roles: dict[str, Any] = field(default_factory=dict)   # RoleCost per role, as numbers
  gate_failures: int = 0
