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

"""The `plan` tool: add, update, reorder or block a plan item; shows the next ready item (working memory).

Decisions:
  - An item carries its kind (plan for the approach, work, fix), the goal, what it serves, its steps with their
    tools, inputs, outputs, dependencies and acceptance criteria (the v6 design's plan step).
  - Code sets an added item's pass: in the plan step and pass 1 it belongs to pass 1 ("draft"); in a review or an
    improvement round it is only proposed (no pass), and is ranked with code's gaps for the next round (PRD-13).
  - In the review, every added item is a fix item, tagged with the next round, naming its gap ("kind: why").
  - Done means in the deliverable (D-57): an item can't be marked done while a part of the deliverable it serves is
    blank; it stays in progress, and the model is told which parts. The final message is left out (final assembly
    writes it). Amended Dec 13 (run18 fix 4): nor unless, since it started, it changed a part it serves (per sheet, or
    per its work item's rows) or added a requirement or finding (loop/item_progress.py).
  - In a work stretch, every change runs the plan check again and its problems come back as a note, not a failure:
    the model is told, and the work goes on.
  - With V6_PLAN2 (stages work2 and replan2): no passes and no caps; an item added without a priority gets 2 (a work
    item's, in the plan prompt's order). Done means changed (run18 fix 4): an item can be marked done only when, since
    it started, it changed a file it writes or added records it writes (loop/item_progress.py); otherwise it stays in
    progress and the model is told why. The old plan check isn't run.
"""

from __future__ import annotations

from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec

from ..deliverables.blank_parts import blank_parts
from ..deliverables.spec import load_spec
from ..loop.item_progress import target_names, what_changed
from ..loop.plan_check import FINAL_MESSAGE, check_plan, deliverable_parts, serves_part
from ..memory.entities import PlanChange

FIX_PRIORITY = 500   # a fix item from the review: above work items (0-100), below open errors and failed hard rules

SPEC = ToolSpec(name="plan", description="Add, update, reorder or block a plan item; shows the next ready item.",
                fields={"action": ("string", "add, update, reorder, block"), "id": ("string", ""),
                        "fields": ("object", "kind (plan, work, fix), text (the goal; the approach for kind plan), "
                                             "serves, steps, inputs, outputs, depends_on, criteria, priority, "
                                             "cap (calls at most, 1 to 15), status, work_item, note, gap (a fix "
                                             "item's \"kind: why\")")},
                required=["action"])


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  # 1. Errors are not plan items: they close when the step that failed succeeds.
  if str(args.get("id") or "").startswith("error-"):
    return ToolOutput(text="", ok=False, error="errors are not plan items: an error closes by itself when the step "
                      "that failed succeeds", error_key="plan")

  # 2. The change: an added item's pass is code's (pass 1's, or only proposed); in the review, a fix item.
  fields = dict(args.get("fields") or {})
  fields.pop("pass_name", None)
  fields.pop("calls_used", None)
  if ctx.mode in ("work2", "replan2"):
    return await run_stage(ctx, args, fields)
  if args["action"] == "add":
    fields["pass_name"] = ctx.pass_name if ctx.pass_name == "draft" and ctx.mode != "review" else ""
  if ctx.mode == "review" and args["action"] == "add":
    fields.update(kind="fix", priority=FIX_PRIORITY, round=ctx.round + 1)

  # 3. Done only when the parts it serves are no longer blank (D-57).
  blank, unchanged = [], ""
  if args["action"] == "update" and fields.get("status") == "done" and ctx.mode != "review":
    blank = await blank_served(ctx, str(args.get("id") or ""))
    if blank:
      fields.update(status="in progress", note=f"not done: still blank: {', '.join(blank)}")
    else:
      unchanged = await not_changed(ctx, str(args.get("id") or ""))
      if unchanged:
        fields.update(status="in progress", note=f"not done: {unchanged}")
  item = ctx.memory.plan(PlanChange(action=str(args["action"]), item_id=str(args.get("id") or ""), fields=fields))
  ready = ctx.memory.next_plan_item()
  text = f"{item.item_id} [{item.kind}, {item.status}, priority {item.priority}] {item.text}"
  if blank:
    text += (f"\nnot marked done: these parts it serves are still blank: {', '.join(blank)}; write its results into "
             "the deliverable, then mark it done")
  if unchanged:
    text += f"\nnot marked done: {unchanged}; write its results into the deliverable, then mark it done"
  text += f"\nnext ready: {ready.item_id}: {ready.text}" if ready else "\nnext ready: none"

  # 4. In a work stretch, the plan check again, as a note.
  if ctx.mode == "work":
    report = check_plan(ctx.memory, await load_spec(ctx.memory, ctx.session, ctx.workspace))
    if not report.ok:
      text += "\nplan check: " + "; ".join(report.problems[:5])
  return ToolOutput(text=text, error_key="plan")   # a good plan call closes an earlier refused one


async def run_stage(ctx: ToolContext, args: dict[str, Any], fields: dict[str, Any]) -> ToolOutput:
  """The plan tool in the stages of V6_PLAN2: no passes or caps; done only when the item changed what it writes."""
  # 1. Added: no pass, no cap, priority 2 unless given.
  fields.pop("cap", None)
  if args["action"] == "add":
    fields.setdefault("priority", 2)
    fields.setdefault("kind", "work")

  # 2. Done only when it changed a file it writes, or added records it writes, since it started.
  item_id = str(args.get("id") or "")
  refused = ""
  if args["action"] == "update" and fields.get("status") == "done":
    item, start = ctx.memory.plan_item(item_id), ctx.item_starts.get(item_id)
    spec = await load_spec(ctx.memory, ctx.session, ctx.workspace)
    changed = await what_changed(ctx.memory, ctx.session, spec, item, start, True) if item and start else []
    if changed is not None and not changed:
      refused = (f"not marked done: since {item_id} started, nothing it writes ({target_names(item, True, start) if item else '-'}) "
                 "has changed. Write its results into the deliverable (or record what it produces), then mark it "
                 "done with the report." if start else f"not marked done: {item_id} hasn't been started")
      fields.update(status="in progress")
      fields.pop("note", None)
  item = ctx.memory.plan(PlanChange(action=str(args["action"]), item_id=item_id, fields=fields))
  text = f"{item.item_id} [{item.kind}, {item.status}, priority {item.priority}] {item.text}"
  return ToolOutput(text=text + (f"\n{refused}" if refused else ""), error_key="plan")


async def not_changed(ctx: ToolContext, item_id: str) -> str:
  """Why the item can't be done yet (D-57 as amended Dec 13, run18 fix 4): since it started it changed no part it
  serves and added no requirement or finding; "" when it did, or when it names nothing code can look at, or when the
  loop didn't start it."""
  item, start = ctx.memory.plan_item(item_id), ctx.item_starts.get(item_id)
  if item is None or start is None:
    return ""
  spec = await load_spec(ctx.memory, ctx.session, ctx.workspace)
  changed = await what_changed(ctx.memory, ctx.session, spec, item, start, False)
  if changed is None or changed:
    return ""
  return (f"since it started, nothing it serves ({target_names(item, False, start)}) has changed, and no requirement or "
          "finding was added")


async def blank_served(ctx: ToolContext, item_id: str) -> list[str]:
  """The deliverable parts the item serves that are still blank (the final message left out)."""
  item = ctx.memory.plan_item(item_id)
  if item is None:
    return []
  spec = await load_spec(ctx.memory, ctx.session, ctx.workspace)
  served = [p for p in deliverable_parts(spec) if p != FINAL_MESSAGE and serves_part(item, p)]
  if not served:
    return []
  blank = set(await blank_parts(spec, ctx.session))
  return [p for p in served if p in blank]
