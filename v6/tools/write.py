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

"""The `write` tool: write or append a file in the allowed places of the task's container.

Decisions:
  - Allowed only under the output locations, the folders of the deliverables the model recorded (some tasks deliver
    outside output/), and the scripts' working folder; never in the task's input files.
  - A relative path is taken under the task's folder, as deliverable paths are (a command's working folder in the
    task's container is not the task's folder, so a relative path would land elsewhere).
"""

from __future__ import annotations

import posixpath
from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec

SPEC = ToolSpec(name="write", description="Write or append a file: scripts and notes in the working folder, "
                "deliverables in the task's output folder.",
                fields={"path": ("string", "the file"), "content": ("string", "the text"),
                        "append": ("boolean", "default false")},
                required=["path", "content"])


def allowed(ctx: ToolContext, path: str) -> bool:
  """Whether a path is under an output location or the scripts' working folder."""
  path = posixpath.normpath(path)
  recorded = [posixpath.dirname(d.name) for d in ctx.memory.deliverables() if d.name.startswith("/")]
  places = [posixpath.normpath(p) for p in [*ctx.output_paths, ctx.agent_mem_root, *recorded] if p]
  return any(path == p or path.startswith(p + "/") for p in places)


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  path = str(args["path"])
  if not path.startswith("/"):
    path = posixpath.join(ctx.task_root.rstrip("/"), path)
  if not allowed(ctx, path):
    places = ", ".join([*ctx.output_paths, ctx.agent_mem_root])
    return ToolOutput(text="", ok=False, error=f"writing is allowed only under: {places}", error_key=f"write {path}")
  size = await ctx.session.write_file(path, str(args["content"]), append=bool(args.get("append")))
  return ToolOutput(text=f"wrote {path} ({size} bytes)", files_written=[path], error_key=f"write {path}")
