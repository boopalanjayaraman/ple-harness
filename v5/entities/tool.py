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

"""Tool: one thing the model can ask the harness to do."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from .tool_result import ToolResult


@dataclass
class Tool:
  name: str
  description: str          # what the model reads to know when to use it
  params: dict[str, Any]    # the arguments, as JSON-schema properties
  required: list[str]       # the arguments that must be given
  handler: Callable[[Any, dict[str, Any]], Awaitable[ToolResult]]   # (the run's state, the arguments) -> result

  def schema(self) -> dict[str, Any]:
    """The tool's definition, as the model receives it."""
    return {"type": "function", "function": {"name": self.name, "description": self.description, "parameters": {
        "type": "object", "properties": self.params, "required": self.required}}}
