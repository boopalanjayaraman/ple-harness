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

"""RunLog: writes one run's log (FORMAT.md, beside this file). One instance per run, made at the start of the run.

Decisions:
  - Content (requests, replies, messages, tool inputs and results) is written only when the content switch file
    exists (`content_switch_path`); git ignores that file, so a submitted entry can never turn it on.
  - Each message and tool list is written once, under an id made from its exact JSON text.
  - A record that cannot be written is skipped: logging never stops the run.
"""

from __future__ import annotations

from typing import Any

from .entities import ContextBuild, Graded, ModelCall, RunEnd, RunStart, ToolCall


class RunLog:

  def __init__(self, session: Any, folder: str, content_switch_path: str):
    """session: writes the file (the harness's own session); folder: where the log goes; content_switch_path: the
    file whose presence allows content."""
    raise NotImplementedError

  @property
  def run_id(self) -> str:
    """The GUID made for this run."""
    raise NotImplementedError

  @property
  def content_allowed(self) -> bool:
    """Whether requests, replies and messages are written (dev runs only)."""
    raise NotImplementedError

  async def start(self, start: RunStart) -> None:
    """Writes the run_start record."""
    raise NotImplementedError

  async def context_build(self, build: ContextBuild) -> None:
    """Writes one context_build record."""
    raise NotImplementedError

  async def model_call(self, call: ModelCall, messages: list[dict[str, Any]] | None = None,
                       tools: list[dict[str, Any]] | None = None) -> None:
    """Writes one model_call record. With content allowed: stores each new message and the tool list once, and fills
    the call's request ids and hash from them; otherwise writes the numbers only."""
    raise NotImplementedError

  async def tool_call(self, call: ToolCall, returned_message: dict[str, Any] | None = None) -> None:
    """Writes one tool_call record; with content allowed, also stores the message the model got back."""
    raise NotImplementedError

  async def end(self, end: RunEnd) -> None:
    """Writes the run_end record, with the totals of the model calls this writer wrote."""
    raise NotImplementedError


def append_graded(log_path: str, graded: Graded) -> None:
  """Appends the graded record to a finished run's log (the local scoring tool, on this machine)."""
  raise NotImplementedError
