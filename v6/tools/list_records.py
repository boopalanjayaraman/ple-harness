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

"""The `list` tool: List every record matching filters, as a short table.

Runs against working memory.
"""

from __future__ import annotations

from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec

SPEC = ToolSpec(name="list", description="List every record matching filters, as a short table.",
                fields={"kind": ("string", ""), "work_item": ("string", ""), "status": ("string", ""), "limit": ("integer", "default 50")},
                required=[])


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  """A short table."""
  raise NotImplementedError
