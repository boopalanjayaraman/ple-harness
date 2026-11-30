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

"""run_intake: the intake contract (PRD-4).

Decisions:
  - Runs in the harness's own container, with the libraries shipped in the entry: each file is copied out of the
    task's container through the session and extracted here. Nothing is written into the task's folder.
  - Every file is listed, including files inside zip archives and subfolders; a file that cannot be read is
    recorded with the reason and intake carries on.
  - Results go into working memory file by file; a rerun skips files whose bytes are unchanged (by SHA-256).
  - Files that look like versions of the same document are flagged "possibly superseded", never decided.
"""

from __future__ import annotations

from typing import Any

from ..memory.memory import Memory
from .entities import IntakeReport, IntakeSettings


async def run_intake(session: Any, memory: Memory, task_root: str, settings: IntakeSettings) -> IntakeReport:
  """Lists every file under task_root, extracts each with its converter into memory, flags possible versions, and
  reports what was done, what failed and why."""
  raise NotImplementedError
