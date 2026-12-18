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
"""ToolReply: what one v7 tool gives back: text for the tool message, and pictures for the user message after it."""

from dataclasses import dataclass, field


@dataclass
class ToolReply:
  text: str
  images: list[tuple[str, str]] = field(default_factory=list)   # (label, PNG path in the harness container)
  ok: bool = True
