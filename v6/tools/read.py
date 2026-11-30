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

"""The `read` tool: Read part of a file: pages, lines, sheet cells, or an email.

A task file's extracted content comes from working memory; any other file (a script, an artifact, an output) is read through the session.
"""

from __future__ import annotations

from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec

SPEC = ToolSpec(name="read", description="Read part of a file: pages, lines, sheet cells, or an email.",
                fields={"path": ("string", "the file"), "pages": ("string", "e.g. 3-5"), "lines": ("string", "e.g. 100-180"), "cells": ("string", "e.g. Rates!A1:F40")},
                required=["path"])


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  """The chosen part only."""
  raise NotImplementedError
