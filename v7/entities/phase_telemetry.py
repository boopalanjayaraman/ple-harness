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
"""PhaseTelemetry: one intake phase's counts (table intake_telemetry, and an intake_telemetry record in the run log)."""

from dataclasses import dataclass, field


@dataclass
class PhaseTelemetry:
  phase: str                      # python_base | triage | precedence | chunk_scan | vision_pass
  calls: int = 0
  prompt_tokens: int = 0          # all input tokens, cached ones included
  cached_tokens: int = 0
  output_tokens: int = 0          # thinking included (billed as output)
  thinking_tokens: int = 0
  cost_usd: float = 0.0
  wall_sec: float = 0.0
  retries_or_splits: int = 0
  failed_calls: int = 0           # calls with no usable answer
  parts: dict[str, float] = field(default_factory=dict)   # seconds per sub-step (Phase 0)
