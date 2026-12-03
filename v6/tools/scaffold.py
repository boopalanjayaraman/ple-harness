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

"""The `scaffold` tool: build or complete the deliverable's skeleton from the recorded spec, work items and templates
(deliverables/scaffold.py). The loop runs it once the plan passes; the model runs it again after recording new work
items or row keys."""

from __future__ import annotations

from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec

from ..deliverables.scaffold import scaffold
from ..deliverables.spec import load_spec

SPEC = ToolSpec(name="scaffold", description="Build or complete the deliverable's skeleton from the recorded spec, "
                "work items and templates: missing sheets, header rows, required rows, report headings, the zip. "
                "Never changes what is already there.", fields={}, required=[])


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  del args
  result = await scaffold(await load_spec(ctx.memory, ctx.session, ctx.workspace), ctx.session, ctx.memory)
  lines = [f"- {w}" for w in result.written] + [f"- {l}" for l in result.left]
  return ToolOutput(text=("scaffold:\n" + "\n".join(lines)) if lines else "scaffold: no deliverable recorded yet")
