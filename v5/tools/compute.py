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

"""compute: run a calculation in code, and record a result as a fact."""

from __future__ import annotations

import shlex
from typing import Any

from ..entities import Tool, ToolResult
from . import param


async def run_python(state: Any, args: dict[str, Any]) -> ToolResult:
  """Saves the model's program and runs it in the container, from the task's folder."""
  # saved as calc_*.py in its own folder, so the model's programs never shadow a library module
  path = state.path("calc", state.new_id("calc_") + ".py")
  await state.session.write_file(path, args["code"])
  env = f"V5_DESIGN={shlex.quote(state.path('design'))}"
  out = await state.sh(f"{env} python3 {shlex.quote(path)}", min(int(args.get("timeout_sec") or 300), 600))
  return ToolResult(out or "(no output)")


async def record_fact(state: Any, args: dict[str, Any]) -> ToolResult:
  """Records a key result with its basis."""
  state.facts[args["name"]] = f"{args['value']} ({args.get('basis') or 'no basis given'})"
  await state.save()
  return ToolResult(f"recorded {args['name']}")


TOOLS = [
    Tool("run_python", "Run Python code in the task container (no internet), from the task's folder; returns its "
         "output. Do every calculation this way. Save design data as JSON files in the folder named by the "
         "environment variable V5_DESIGN, where the rule checks read it.",
         {"code": param("the program"), "timeout_sec": param("seconds allowed, up to 600", "integer")}, ["code"], run_python),
    Tool("record_fact", "Record a key result, with its unit, and its basis (the calculation or the document).",
         {"name": param("the fact"), "value": param("the value and unit"), "basis": param("where it comes from")},
         ["name", "value"], record_fact),
]
