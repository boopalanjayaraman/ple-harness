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

"""The `run` tool: Run a shell or Python command in the task's container (time-limited); print short summaries.

Runs in the task's container through the session. Afterwards the layer collects the scripts' outbox and refreshes the memory export.
"""

from __future__ import annotations

from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec

SPEC = ToolSpec(name="run", description="Run a shell or Python command in the task's container (time-limited); print short summaries.",
                fields={"command": ("string", "the command"), "timeout_sec": ("integer", "time limit, default 120")},
                required=["command"])


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  """Runs the command with its time limit; a command over the limit is stopped and reported."""
  raise NotImplementedError
