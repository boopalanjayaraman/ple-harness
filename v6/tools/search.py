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

"""The `search` tool: Search document pages and records by words, clause or table title, with filters.

Runs against working memory (harness container).
"""

from __future__ import annotations

from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec

SPEC = ToolSpec(name="search", description="Search document pages and records by words, clause or table title, with filters.",
                fields={"words": ("string", ""), "kind": ("string", "page, table, requirement, fact, finding, decision, calculation, work_item"), "work_item": ("string", ""), "document": ("string", ""), "clause": ("string", ""), "status": ("string", ""), "limit": ("integer", "default 20")},
                required=[])


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  """Short hits, each with its id and source."""
  raise NotImplementedError
