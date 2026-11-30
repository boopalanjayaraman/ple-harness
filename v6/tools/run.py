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

"""The `run` tool: a shell or Python command in the task's container, with a time limit.

Decision: a non-zero exit or a time-out is a failed step (an error is opened); the same command succeeding later
closes it. The output keeps its end when long (the end of a script's output is usually what matters), and the layer
caps it like every result.
"""

from __future__ import annotations

import json
from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec

SPEC = ToolSpec(name="run", description="Run a shell or Python command in the task's container (time-limited); "
                "print short summaries, not whole files.",
                fields={"command": ("string", "the command"), "timeout_sec": ("integer", "time limit, default 120")},
                required=["command"])
DEFAULT_TIMEOUT_SEC = 120
MAX_TIMEOUT_SEC = 600   # the session's own limit per command


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  command = str(args["command"])
  timeout = min(int(args.get("timeout_sec") or DEFAULT_TIMEOUT_SEC), MAX_TIMEOUT_SEC)
  result = await ctx.session.exec(command, timeout_sec=timeout)
  text = f"exit code {result.get('exit_code')}\n{result.get('output', '')}"
  if result.get("timed_out"):
    return ToolOutput(text=text, ok=False, error=f"stopped: ran over its {timeout} s time limit", error_key=command)
  if result.get("exit_code") != 0:
    return ToolOutput(text=text, ok=False, error=f"exit code {result.get('exit_code')}", error_key=command)
  return ToolOutput(text=text, error_key=command)
