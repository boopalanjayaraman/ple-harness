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

"""The `query` tool: Run a read-only SQL query on the memory database (schema in the instructions).

Runs against working memory, on a read-only connection.
"""

from __future__ import annotations

from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec

SPEC = ToolSpec(name="query", description="Run a read-only SQL query on the memory database (schema in the instructions).",
                fields={"sql": ("string", "a SELECT")},
                required=["sql"])


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  """Rows, capped like every result."""
  raise NotImplementedError
