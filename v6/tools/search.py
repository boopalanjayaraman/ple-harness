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

"""The `search` tool: document pages and records by words, clause or table title, with filters (working memory)."""

from __future__ import annotations

import json
from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec

from ..memory.entities import SearchQuery

SPEC = ToolSpec(name="search", description="Search document pages and records by words, clause number or table "
                "title, with filters; gives ids to read or get.",
                fields={"words": ("string", ""), "kind": ("string", "page, table, requirement, fact, finding, "
                                                         "decision, calculation, work_item"),
                        "work_item": ("string", ""), "document": ("string", ""), "clause": ("string", ""),
                        "status": ("string", ""), "limit": ("integer", "default 20")},
                required=[])


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  fields = {k: v for k, v in args.items() if k in SearchQuery.__dataclass_fields__}
  # The limit as a whole number: models send it as text ("20") too (it crashed two searches on Dec 9).
  if "limit" in fields:
    try:
      fields["limit"] = max(1, int(float(fields["limit"])))
    except (TypeError, ValueError):
      fields.pop("limit")
  query = SearchQuery(**fields)
  hits = ctx.memory.search(query)
  lines = [f"{h.item_id} [{h.kind}] {h.source} :: {h.title} :: {h.snippet}" for h in hits]
  return ToolOutput(text=f"{len(hits)} results\n" + "\n".join(lines))
