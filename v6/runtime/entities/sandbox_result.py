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

"""SandboxResult: what a sandboxed script gave back."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class SandboxResult:
  status: str                             # ok, unit error, did not converge, script error, timed out
  results: dict[str, Any] = field(default_factory=dict) # each RESULT name -> {"value": number, "unit": ...} or {"text": ...}
  error: str = ""                         # the reason, for a failure: the unit mismatch, the leftover error, or the script's last error lines
  printed: str = ""                       # the printed output (its end, capped)
  duration_s: float = 0.0                 # seconds it took
  memory_kb: int = 0                      # the most memory it used
  residual: float | None = None           # the leftover error, when equations did not converge
