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

"""ToolCall: one tool call the model made."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolCall:
  call_id: str                    # the model call that asked for it
  tool_call_id: str               # the model's id for the tool call
  tool: str
  outcome: str                    # "ok" or "error"
  result_chars: int               # the full result's size
  returned_chars: int             # what went back to the model
  artifact_path: str              # where the full result was saved ("" if not saved)
  duration_s: float
  # Dev runs only:
  inputs: dict[str, Any] = field(default_factory=dict)
  returned_message_id: str = ""   # the message holding what the model got back
