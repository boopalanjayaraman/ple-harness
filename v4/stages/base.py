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

"""What every stage gets (Context) and the shape of a stage (Stage)."""

from __future__ import annotations

import os
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Context:
  """Shared services: the session, the log, the model client, the workspace, time, diagnostics, guidelines."""

  def __init__(self, session, model, workspace, diag_dir: str = ""):
    self.session, self.model, self.ws, self.diag_dir = session, model, workspace, diag_dir
    self.retriever = None             # the retrieval layer (set once the knowledge base exists)
    self.total = session.time_left()
    self.t0 = time.time()

  async def log(self, text: str) -> None:
    await self.session.log(text)
    if self.diag_dir:                 # dev runs: the log is also written as it goes
      try:
        await self.session.write_file(f"{self.diag_dir}/harness-log.txt", time.strftime("%H:%M:%S ") + text + "\n",
                                      append=True)
      except Exception:  # pylint: disable=broad-exception-caught
        pass

  async def save(self, name: str, text: str) -> None:
    """Writes a record (JSON) or note for review, in dev runs only."""
    if self.diag_dir:
      try:
        await self.session.write_file(f"{self.diag_dir}/{name}", text)
      except Exception:  # pylint: disable=broad-exception-caught
        pass

  def until(self, share_left: float) -> float:
    """Remaining seconds at which a step must wrap up, when `share_left` of the task's time is left."""
    return 0 if self.total is None else self.total * share_left

  @staticmethod
  def guideline(name: str) -> str:
    with open(os.path.join(HERE, "guidelines", f"{name}.md"), encoding="utf8") as f:
      return f.read()


class Stage:
  """A stage takes records in and gives a record out. Its inside may change; its inputs and output do not."""
  name = "stage"

  def __init__(self, ctx: Context):
    self.ctx = ctx

  async def log(self, text: str) -> None:
    await self.ctx.log(f"[{self.name}] {text}")
