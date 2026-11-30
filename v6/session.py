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

"""What the platform gives the harness: one task session (taskbridge.Session). Typed here so v6 depends on
this interface only."""

from __future__ import annotations

from typing import Any, Protocol


class Session(Protocol):
  instruction: str        # the task instruction, as given
  workdir: str            # the task's working folder in the task container
  final_message: str      # set by the harness: the closing message handed back with the deliverables

  def time_left(self) -> float | None:
    """Seconds left before the task deadline, or None."""

  async def exec(self, command: str, timeout_sec: int = 120) -> dict[str, Any]:
    """Runs `bash -c command` in the task container; returns {"exit_code", "output"}."""

  async def read_file(self, path: str) -> bytes:
    """A file's contents from the task container."""

  async def write_file(self, path: str, data: bytes | str, append: bool = False) -> int:
    """Writes a file in the task container; returns the bytes written."""

  async def log(self, text: str) -> None:
    """A progress message to the evaluator (up to 20,000 characters)."""

  async def usage(self, model: str, prompt: int, completion: int, cached: int) -> None:
    """Reports the tokens of one model call."""
