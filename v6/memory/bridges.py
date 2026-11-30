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

"""The two bridges between memory (harness container) and the model's scripts (task container), PRD-5.

  - Outbox: scripts write facts and calculations as JSON files to /tmp/agent_mem/outbox/ in the task container
    (through script_helper.py); after every `run`, collect_outbox reads them in and adds them with the same source
    check as the `record` tool.
  - Export: after records change, write_export writes a read-only copy of the records scripts need (requirements,
    facts, work items) to /tmp/agent_mem/memory_export.json in the task container.
"""

from __future__ import annotations

from typing import Any

from .entities import RecordResult
from .memory import Memory

OUTBOX = "/tmp/agent_mem/outbox"
EXPORT = "/tmp/agent_mem/memory_export.json"


async def install_helper(session: Any) -> str:
  """Copies script_helper.py into the task container (once); gives back its path for the model's instructions."""
  raise NotImplementedError


async def collect_outbox(memory: Memory, session: Any) -> list[RecordResult]:
  """Adds every outbox file's records to memory and removes the files taken; one result per record."""
  raise NotImplementedError


async def write_export(memory: Memory, session: Any) -> None:
  """Writes the fresh export copy into the task container."""
  raise NotImplementedError
