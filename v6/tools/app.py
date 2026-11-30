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

"""App tools: the task's own app tools (mail, calendar, spreadsheet, document, CAD, database ...), passed through to
the session under their app's name.

Decisions:
  - A call whose tool name says it changes something (send, create, update, delete, upload) is logged in app_actions;
    an identical one already done is refused with when it was done, unless the model passes confirm_repeat.
"""

from __future__ import annotations

from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec


def specs_for(app_tools: list[dict[str, Any]]) -> list[ToolSpec]:
  """One ToolSpec per app tool, named "<app>.<tool>", with the session's description and fields."""
  raise NotImplementedError


async def run(ctx: ToolContext, name: str, args: dict[str, Any]) -> ToolOutput:
  """Calls the app tool through the session, after the repeat check for changing calls."""
  raise NotImplementedError
