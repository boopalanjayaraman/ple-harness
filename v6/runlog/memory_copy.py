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

"""Dev runs only: a copy of working memory (memory.db, state.json, summary.md) next to the run log, at the end of the
run and on any exit, so a run can be studied afterwards.

Decision: it follows the run log's content switch: with the switch off (every submitted entry, since git ignores the
switch file) nothing is copied, because memory holds task content.
"""

from __future__ import annotations

import os
import tempfile
from typing import Any

from .writer import RunLog


async def copy_memory(run_log: RunLog, memory: Any) -> list[str]:
  """Copies the memory files next to the run log (dev runs only); gives back the paths written."""
  if not run_log.content_allowed:
    return []
  folder = os.path.dirname(run_log.path)
  written = []
  # 1. The database, as a consistent copy (it may be open).
  with tempfile.TemporaryDirectory() as scratch:
    copy = os.path.join(scratch, "memory.db")
    memory.snapshot(copy)
    with open(copy, "rb") as f:
      data = f.read()
  targets = [(f"{folder}/{run_log.run_id}.memory.db", data)]

  # 2. The two views, as they last were.
  for name in ("state.json", "summary.md"):
    path = os.path.join(memory.folder, name)
    if os.path.exists(path):
      with open(path, "rb") as f:
        targets.append((f"{folder}/{run_log.run_id}.{name}", f.read()))
  for target, content in targets:
    try:
      await run_log.session.write_file(target, content)
      written.append(target)
    except Exception:  # pylint: disable=broad-except
      pass
  return written
