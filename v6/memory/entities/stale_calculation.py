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

"""StaleCalculation: a calculation whose inputs changed after it was made (PRD-10 requirement 3)."""

from dataclasses import dataclass, field


@dataclass
class StaleCalculation:
  calculation_id: str
  name: str
  work_item: str
  script: str                     # "solve:<hash>" for a solve result (code can re-run it), else the script's file
  changed: list[str] = field(default_factory=list)   # the input ids changed since
  inputs_row: int = 0             # the newest row among its inputs (so a re-run is tried once per change)
