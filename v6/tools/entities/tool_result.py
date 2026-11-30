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

"""ToolResult: what the model gets back from one tool call."""

from dataclasses import dataclass, field


@dataclass
class ToolResult:
  status: str                     # ok or error
  preview: str                    # at most about 1,500 tokens: the result, or its first ~20 lines + size + path
  full_chars: int                 # the full result's size
  artifact_path: str = ""         # where the full result was saved, when over the cap
  images: list[bytes] = field(default_factory=list)
  finished: bool = False
  final_message: str = ""
