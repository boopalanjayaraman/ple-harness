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

"""SandboxJob: one script to run in the sandbox, with its inputs and limits."""

from dataclasses import dataclass
from typing import Any


@dataclass
class SandboxJob:
  script: str                             # the script's text
  inputs: dict[str, Any]                  # each input id -> {"value": ..., "unit": ...} (or {"text": ...})
  files: dict[str, str]                   # each copied file's name -> its path in the folder
  folder: str                             # the scratch folder it runs in, and may write in
  cpu_sec: int                            # CPU seconds at most
  wall_sec: int                           # seconds at most, by the clock
  memory_mb: int                          # memory at most
  output_chars: int                       # printed output kept (the end of it)
