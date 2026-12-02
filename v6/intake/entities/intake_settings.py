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

"""IntakeSettings: intake's settings (from the entry's settings file)."""

from dataclasses import dataclass


@dataclass
class IntakeSettings:
  time_limit_sec: float           # intake's share of the task's time; files not reached are listed as failures
  picture_dpi: int = 110          # enough to read labels on drawings
  read_scans: bool = True         # OCR pages with no text layer
  parts_dir: str = "/tmp/agent_work/intake_parts"   # where large files are split, in the task container
