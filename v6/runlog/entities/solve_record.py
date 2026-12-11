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

"""SolveRecord: one `solve` call (PRD-9's solve record, PRD-10). In a submission only numbers, ids, status and
durations: no purpose, script or task values."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class SolveRecord:
  call_id: str                    # the model call it belongs to
  status: str                     # ok, unit error, did not converge, rule failed, script error, timed out
  script_hash: str                # the script's SHA-256 (its first 16 characters)
  step_kind: str = ""             # the stretch: work, fix, final assembly
  plan_item: str = ""
  round: int = 0
  work_item: str = ""
  input_ids: list[str] = field(default_factory=list)
  calculation_ids: list[str] = field(default_factory=list)   # the calculation records it created
  failed_requirement: str = ""    # the requirement whose limits a result failed, if any
  residual: float | None = None   # the leftover error, when equations did not converge
  duration_s: float = 0.0
  memory_kb: int = 0
  # Dev runs only (empty otherwise: task content):
  purpose: str = ""
  inputs: list[dict[str, Any]] = field(default_factory=list)    # each input: id, value, unit
  results: list[dict[str, Any]] = field(default_factory=list)   # each result: name, value, unit, calculation id
  printed: str = ""               # printed output, capped
  script: str = ""
  diagnostics: str = ""           # the failure's reason in full
