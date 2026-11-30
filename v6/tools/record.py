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

"""The `record` tool: Add or update a requirement, fact, finding, decision, calculation or work item, with its source and quote.

Runs against working memory; the quote is checked at the cited page.
"""

from __future__ import annotations

from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec

SPEC = ToolSpec(name="record", description="Add or update a requirement, fact, finding, decision, calculation or work item, with its source and quote.",
                fields={"kind": ("string", "requirement, fact, finding, decision, calculation, work_item"), "id": ("string", "to update an existing record"), "fields": ("object", "the record's fields, with source and quote")},
                required=["kind", "fields"])


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  """The record id, or the rejection with its reason."""
  raise NotImplementedError
