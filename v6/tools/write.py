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

"""The `write` tool: Write or append a file in the working area or the task's output folder.

Acts in the task's container through the session; refused outside the allowed places.
"""

from __future__ import annotations

from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec

SPEC = ToolSpec(name="write", description="Write or append a file in the working area or the task's output folder.",
                fields={"path": ("string", "the file"), "content": ("string", "the text"), "append": ("boolean", "default false")},
                required=["path", "content"])


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  """The size written, or the refusal."""
  raise NotImplementedError
