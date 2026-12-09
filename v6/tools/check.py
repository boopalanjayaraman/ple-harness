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

"""The `check` tool: the deliverables against their spec (deliverable preparation), with what is missing or wrong."""

from __future__ import annotations

import json
from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec

from ..deliverables.check import check
from ..deliverables.spec import load_spec

SPEC = ToolSpec(name="check", description="Check the deliverables against their spec and report what is missing "
                "or wrong.", fields={}, required=[])


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  del args
  spec = await load_spec(ctx.memory, ctx.session, ctx.workspace)
  report = await check(spec, ctx.session, ctx.memory)
  # Problems stop finish; coverage notes are shown apart, as things to look at.
  problems = [f"- {p.output}: {p.kind}: {p.detail}" for p in report.problems if p.blocking]
  notes = [f"- {p.kind}: {p.detail}" for p in report.problems if not p.blocking]
  text = (f"{len(problems)} problems\n" + "\n".join(problems)) if problems else \
      f"all checked outputs are right: {', '.join(report.checked) or 'none recorded'}"
  if notes:
    text += "\ncoverage notes (they do not stop finish):\n" + "\n".join(notes)
  return ToolOutput(text=text)
