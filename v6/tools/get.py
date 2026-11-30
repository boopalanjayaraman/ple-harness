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

"""The `get` tool: Get one page, table or record in full, with its source and history.

Runs against working memory.
"""

from __future__ import annotations

from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec

SPEC = ToolSpec(name="get", description="Get one page, table or record in full, with its source and history.",
                fields={"id": ("string", "e.g. req-12, page-341")},
                required=["id"])


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  """The item in full."""
  raise NotImplementedError
