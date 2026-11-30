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

"""The `plan` tool: add, update, reorder or block a plan item; shows the next ready item (working memory)."""

from __future__ import annotations

import json
from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec

from ..memory.entities import PlanChange

SPEC = ToolSpec(name="plan", description="Add, update, reorder or block a plan item; shows the next ready item.",
                fields={"action": ("string", "add, update, reorder, block"), "id": ("string", ""),
                        "fields": ("object", "text, status, priority, depends_on, work_item, note")},
                required=["action"])


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  item = ctx.memory.plan(PlanChange(action=str(args["action"]), item_id=str(args.get("id") or ""),
                                    fields=dict(args.get("fields") or {})))
  ready = ctx.memory.next_ready()
  text = f"{item.item_id} [{item.status}, priority {item.priority}] {item.text}"
  return ToolOutput(text=text + (f"\nnext ready: {ready.item_id}: {ready.text}" if ready else "\nnext ready: none"))
