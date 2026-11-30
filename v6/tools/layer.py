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

"""ToolLayer: the tool layer's contract (PRD-6).

Decisions:
  - Every result is capped at about 1,500 tokens: over that, the full output is saved to artifacts/ in the memory
    folder and the model gets the first ~20 lines, the full size and the path.
  - A failing tool never crashes the loop: its error comes back as text, an error is opened in working memory, and
    it is closed when the same step later succeeds.
  - Every call is logged as an action in working memory, whatever happens.
  - The tool list is fixed at the start of the run (harness tools first, then app tools by app name) and never
    changes, so it is cached.
  - After every `run`, the scripts' outbox is collected and the memory export refreshed (memory/bridges.py).
  - Writes only in the working area and the task's output locations, never in the task's input files.
"""

from __future__ import annotations

from typing import Any

from ..memory.memory import Memory
from .entities import ToolResult, ToolSpec


class ToolLayer:

  def __init__(self, session: Any, memory: Memory, workspace: str, task_root: str, output_paths: list[str]):
    """workspace: the memory folder (artifacts/ goes there); task_root: the task's folder in its container;
    output_paths: where writes are allowed in the task's container (its output locations and /tmp/agent_mem/)."""
    raise NotImplementedError

  def list_tools(self) -> list[ToolSpec]:
    """Every tool's name, one-line description and input fields, in a fixed order."""
    raise NotImplementedError

  def register_app_tools(self, app_tools: list[dict[str, Any]]) -> list[ToolSpec]:
    """Adds the session's app tools under their app's name (e.g. "mail.send"); called once, before the first call."""
    raise NotImplementedError

  async def call(self, name: str, args: dict[str, Any], step: int, call_id: str) -> ToolResult:
    """Runs one tool: the result capped, the action logged, errors opened or closed."""
    raise NotImplementedError
