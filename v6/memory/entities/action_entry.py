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

"""ActionEntry: one tool call, as the actions table keeps it."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ActionEntry:
  step: int                       # the model call it belongs to
  call_id: str
  tool: str
  inputs_short: str               # a short form of the inputs
  outcome: str                    # ok, error
  artifact_path: str = ""
  duration_s: float = 0.0
