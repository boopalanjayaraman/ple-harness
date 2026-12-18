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
"""IntakeResult: what intake hands the loop: the summary text and the telemetry."""

from dataclasses import dataclass, field

from .phase_telemetry import PhaseTelemetry


@dataclass
class IntakeResult:
  summary: str = ""               # intake_summary.md
  telemetry: list[PhaseTelemetry] = field(default_factory=list)
  cost_usd: float = 0.0
  output_folder: str = ""         # the task's output folder in the task container
  task_folder: str = ""
  soffice: str = ""               # LibreOffice's path in the task container, "" when it is not installed
  stopped: str = ""               # why intake stopped early ("" when it ran every phase)
