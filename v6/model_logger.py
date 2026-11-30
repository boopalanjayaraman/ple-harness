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

"""ModelLogger: the model layer's logging (PRD-1, "Logging").

1. Every answered call: one usage report to the competition (its tokens), through the session.
2. Every call: one line of counts in the local log (models.jsonl), when a log folder is set (dev runs only).
3. Failures and retries: a short line in the competition's run log.

Nothing logged here holds task content: only counts, the step's label, and the kind of failure. Logging never
stops the run: a log that cannot be written is skipped.
"""

from __future__ import annotations

import dataclasses
import json
import time
from typing import Any

from .entities import CallRecord


class ModelLogger:

  def __init__(self, session: Any, model: str, log_dir: str):
    self.session = session
    self.model = model
    self.log_dir = log_dir   # "" in a submission: no local log

  async def call_done(self, record: CallRecord) -> None:
    """Records one finished call (answered or not)."""
    # The competition counts the cost of answered calls from these usage reports.
    if record.outcome == "ok":
      await self.session.usage(self.model, record.input_tokens, record.output_tokens, record.cached_tokens)
    else:
      await self.note(f"{record.label}: no answer ({record.outcome})")

    # The local log: one JSON line of counts per call, for cost per phase in dev runs.
    if self.log_dir:
      line = {"time": time.strftime("%H:%M:%S"), **dataclasses.asdict(record)}
      try:
        await self.session.write_file(f"{self.log_dir}/models.jsonl", json.dumps(line) + "\n", append=True)
      except Exception:  # pylint: disable=broad-except
        pass

  async def retrying(self, label: str, error: Exception, wait: float) -> None:
    # Only the error's type: its message can quote the request, which holds task content.
    await self.note(f"{label}: model call failed ({type(error).__name__}); trying again in {wait:.0f} s")

  async def note(self, text: str) -> None:
    try:
      await self.session.log(text)
    except Exception:  # pylint: disable=broad-except
      pass
