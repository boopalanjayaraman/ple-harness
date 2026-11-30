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

"""The `look` tool: a picture of an image file, a document page, or a zoomed region (not built in this work order:
it answers that it is not available)."""

from __future__ import annotations

import json
from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec

SPEC = ToolSpec(name="look", description="Look at a picture: an image file, a document page, or a zoomed region "
                "(not available yet).", fields={"path": ("string", "the file"), "page": ("string", ""),
                                                "region": ("string", "x0,y0,x1,y1 as fractions")}, required=["path"])


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  del ctx, args
  return ToolOutput(text="look is not available yet; read the page's text instead")
