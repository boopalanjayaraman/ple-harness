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

"""The `submit_plan` tool: the whole plan in one call, in the plan prompt's structure (V6_PLAN2 on).

Decisions:
  - Code checks the plan's shape (loop/plan2_shape.py); a plan of the wrong shape is refused with every problem, and
    nothing is stored.
  - A plan of the right shape is stored (loop/plan2_store.py); a plan submitted again replaces the one before. The
    plan check runs after the plan step (loop/plan2_check.py), and a plan that fails goes back once.
  - Offered only in the plan step with V6_PLAN2 on (the tool layer refuses it elsewhere).
  - Each deliverable's path is made full under the task's folder, as the record tool does (tools/paths.py): the plan
    names "output/x.zip", and the platform's working folder is the task folder's parent (Dec 13 free run: every
    item's done was refused, because the deliverable was looked for in the wrong folder).
"""

from __future__ import annotations

from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec

from ..loop.plan2_shape import parse_plan
from ..loop.plan2_store import store_plan
from .paths import task_path

SPEC = ToolSpec(name="submit_plan", description="Submit the whole plan in one call, in the structure the "
                "instructions give.",
                fields={"approach": ("string", "the method in 3 to 5 sentences"),
                        "work_items": ("array", "[{id, name}]"),
                        "deliverables": ("array", "[{path, format, parts}]"),
                        "items": ("array", "[{id, title, work_item, priority, depends_on, applies, steps: [{tool, "
                                           "does}], writes, done_when}]"),
                        "open_points": ("array", "what the plan can't settle yet, and which item settles it")},
                required=["approach", "work_items", "deliverables", "items"])


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  # 1. Its shape; refused whole when wrong.
  plan, problems = parse_plan(args)
  if plan is None:
    return ToolOutput(text="", ok=False, error="the plan was not stored; fix its shape and submit it again: "
                      + "; ".join(problems[:20]), error_key="submit_plan")

  # 2. Stored: the work items, deliverables (their paths full, under the task's folder) and items.
  for deliverable in plan.deliverables:
    if deliverable.path and ":" not in deliverable.path and deliverable.path != "final message":
      deliverable.path = task_path(ctx, deliverable.path)
  added = store_plan(ctx.memory, plan)
  return ToolOutput(text=f"plan stored: {len(plan.items)} items, {len(plan.work_items)} work items, "
                         f"{len(plan.deliverables)} deliverables ({', '.join(added[1:])})", error_key="submit_plan")
