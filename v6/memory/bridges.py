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

  - Outbox: scripts write facts and calculations as JSON files to /tmp/agent_work/outbox/ in the task container
    (through script_helper.py, installed there as agent_mem.py); after every `run`, collect_outbox reads them in and
    adds them with the same source check as the `record` tool.
  - Export: after records change, write_export writes a read-only copy of the records scripts need (requirements,
    facts, work items) to /tmp/agent_work/memory_export.json in the task container.

Decision: the task-container folder is a parameter (default /tmp/agent_work), so tests can use a temporary one.
"""

from __future__ import annotations

import json
import os
import shlex
from typing import Any

from .entities import Calculation, Fact, RecordResult, Source
from .memory import Memory

ROOT = "/tmp/agent_work"
HELPER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "script_helper.py")


async def install_helper(session: Any, root: str = ROOT) -> str:
  """Copies script_helper.py into the task container as agent_mem.py; gives back its path."""
  with open(HELPER, encoding="utf8") as f:
    text = f.read()
  path = f"{root}/agent_mem.py"
  await session.write_file(path, text)
  return path


async def collect_outbox(memory: Memory, session: Any, root: str = ROOT) -> list[RecordResult]:
  """Adds every outbox file's record to memory and removes the files taken; one result per file."""
  # 1. The files waiting.
  listing = await session.exec(f"ls -1 {shlex.quote(root)}/outbox/ 2>/dev/null | grep '\\.json$' || true")
  names = [n for n in listing.get("output", "").split() if n.endswith(".json")]

  results = []
  for name in names:
    path = f"{root}/outbox/{name}"
    # 2. Each one as a record, with the same checks as the record tool.
    try:
      entry = json.loads((await session.read_file(path)).decode("utf-8", "replace"))
      if getattr(memory, "solve_only", False) and entry.get("kind") == "calculation":
        # V6_PLAN2: solve is the only way to calculate; a script's calculation isn't recorded (its facts still are).
        results.append(RecordResult(accepted=False, reason=f"{name}: calculations are recorded by solve only; run is "
                                    "for files"))
      else:
        results.append(memory.add_record(record_from_outbox(entry)))
    except (ValueError, TypeError, KeyError) as exc:
      results.append(RecordResult(accepted=False, reason=f"{name}: unreadable outbox entry ({exc})"))

    # 3. Taken: removed, so it is not read twice.
    await session.exec(f"rm -f {shlex.quote(path)}")
  return results


def record_from_outbox(entry: dict[str, Any]) -> Fact | Calculation:
  """An outbox entry (from script_helper.py) as a record."""
  fields = dict(entry["fields"])
  if entry["kind"] == "fact":
    fields["source"] = Source(**fields["source"])
    return Fact(**fields)
  if entry["kind"] == "calculation":
    return Calculation(**fields)
  raise ValueError(f"unknown kind {entry['kind']}")


async def write_export(memory: Memory, session: Any, root: str = ROOT) -> None:
  """Writes the fresh export copy into the task container."""
  await session.write_file(f"{root}/memory_export.json", json.dumps(memory.export(), default=str))
