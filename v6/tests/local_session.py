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

"""A stand-in for the platform's session that runs on this machine: commands and files act on local folders.

Only for the offline tests: a synthetic task folder plays the task container.
"""

from __future__ import annotations

import asyncio
import os
from typing import Any


class LocalSession:

  def __init__(self, instruction: str, workdir: str, time_left: float | None = None):
    self.instruction, self.workdir = instruction, workdir
    self.final_message = ""
    self._left = time_left
    self.logs: list[str] = []
    self.usages: list[tuple[str, int, int, int]] = []
    self.mcp_servers: list[dict[str, Any]] = []

  def time_left(self) -> float | None:
    return self._left

  async def exec(self, command: str, timeout_sec: int = 120) -> dict[str, Any]:
    proc = await asyncio.create_subprocess_exec("bash", "-c", command, cwd=self.workdir,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
      out, _ = await asyncio.wait_for(proc.communicate(), timeout_sec)
      return {"exit_code": proc.returncode, "output": out.decode("utf-8", "replace")[-100000:], "timed_out": False}
    except asyncio.TimeoutError:
      proc.kill()
      return {"exit_code": -1, "output": "", "timed_out": True}

  def _path(self, path: str) -> str:
    return path if os.path.isabs(path) else os.path.join(self.workdir, path)

  async def read_file(self, path: str) -> bytes:
    with open(self._path(path), "rb") as f:
      return f.read()

  async def write_file(self, path: str, data: bytes | str, append: bool = False) -> int:
    p = self._path(path)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "ab" if append else "wb") as f:
      f.write(data.encode() if isinstance(data, str) else data)
    return os.path.getsize(p)

  async def log(self, text: str) -> None:
    self.logs.append(text)

  async def usage(self, model: str, input_tokens: int = 0, output_tokens: int = 0, cache_read_tokens: int = 0) -> None:
    self.usages.append((model, input_tokens, output_tokens, cache_read_tokens))
