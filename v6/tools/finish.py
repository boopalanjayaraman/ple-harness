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

"""The `finish` tool: hand in, with the final message when the task asks for one.

Decision (the v6 design's hand-in check): in a work stretch, finish is accepted only after a successful build and a
check with no problems; otherwise it is refused with the problems, and the work goes on. In the review it ends the
review. The plan step ends with an answer, not with finish. In final assembly it is always accepted, with the check's
problems named: nothing can be worked on after it (D-56). The caps (calls, cost, time) are the loop's, not this
tool's: at a cap the loop hands in whatever is best.
"""

from __future__ import annotations

from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec

from ..deliverables.check import check
from ..deliverables.spec import load_spec

SPEC = ToolSpec(name="finish", description="End the task, with the final message when the task asks for one.",
                fields={"final_message": ("string", "")}, required=[])


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  message = str(args.get("final_message") or "")
  # 1. The plan step does not finish; the review does.
  if ctx.mode == "plan":
    return ToolOutput(text="", ok=False, error="the plan step ends with a short answer and no tool call",
                      error_key="finish")
  if ctx.mode == "review":
    return ToolOutput(text="review finished", finished=True, final_message=message, error_key="finish")

  # 2. Work: only a built deliverable with a clean check is handed in; final assembly hands in what there is.
  report = await check(await load_spec(ctx.memory, ctx.session, ctx.workspace), ctx.session, ctx.memory)
  if ctx.mode in ("final", "final2"):
    blocking = [p for p in report.problems if p.blocking]
    return ToolOutput(text=f"finish accepted: handed in with {len(blocking)} check problems", finished=True,
                      final_message=message, error_key="finish")
  built = [d.name for d in ctx.memory.deliverables() if d.status in ("built", "checked")]
  if not built:
    return ToolOutput(text="", ok=False, error="finish not accepted: no deliverable is built yet", error_key="finish")
  if not report.ok:
    blocking = [p for p in report.problems if p.blocking]
    problems = "; ".join(f"{p.output}: {p.kind}: {p.detail}" for p in blocking[:8])
    return ToolOutput(text="", ok=False, error=f"finish not accepted: {len(blocking)} check problems: {problems}",
                      error_key="finish")
  return ToolOutput(text="finish accepted: the work goes to review", finished=True, final_message=message,
                    error_key="finish")
