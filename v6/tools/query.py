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

"""The `query` tool: read-only SQL on the memory database (its schema is in the instructions)."""

from __future__ import annotations

import json
from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec

SPEC = ToolSpec(name="query", description="Run a read-only SQL query on the memory database (schema in the "
                "instructions).", fields={"sql": ("string", "a SELECT")}, required=["sql"])
MAX_ROWS = 200


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  result = ctx.memory.query(str(args["sql"]), MAX_ROWS)
  if result.error:
    return ToolOutput(text="", ok=False, error=result.error, error_key="query")
  lines = ["\t".join(result.columns)] + ["\t".join("" if v is None else str(v) for v in row) for row in result.rows]
  more = f"\n[more than {MAX_ROWS} rows; narrow the query]" if result.capped else ""
  return ToolOutput(text="\n".join(lines) + more, error_key="query")
