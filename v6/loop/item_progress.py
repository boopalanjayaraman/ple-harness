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

"""Did an item change what it writes? (V6_PLAN2: run18 fix 4, and the stuck-item backstop.)

An item is done only when, since it started, it changed a file it writes or added records it writes. On Dec 11 the
seven circuit items were marked done without writing anything, because the parts were already on placeholders.

Decisions:
  - What an item writes is read from its writes (plan2_parts): the files they name (a zip, a workbook, a report),
    and records when a write starts with "records". A file counts as changed when its bytes differ from the start;
    records count when a current record of a kind the write names was added (any kind, when it names none).
  - A file is found by its name anywhere under the task's output folder, so a member beside its zip counts.
  - Digests are taken in the task's container with its Python (every task container has one), never by copying files.
  - The backstop's progress mark is cheaper: the newest record and one digest of the output folder's file list
    (names, sizes, times).
"""

from __future__ import annotations

import json
import posixpath
import shlex
from typing import Any

from ..memory.entities import PlanItem
from ..memory.memory import Memory
from .entities import ItemStart
from .plan2_parts import is_file, segments

RECORD_KINDS = ("requirement", "fact", "finding", "decision", "calculation")
PRINTS = r'''python3 -c "
import hashlib, json, os, sys
root, names = sys.argv[1], set(json.loads(sys.argv[2]))
out = {n: \"\" for n in names}
for folder, _, files in os.walk(root):
    for f in sorted(files):
        if f.lower() in names:
            out[f.lower()] += hashlib.sha256(open(os.path.join(folder, f), \"rb\").read()).hexdigest()[:16]
print(json.dumps(out))
" '''
LISTING = r'''python3 -c "
import hashlib, os, sys
rows = []
for folder, _, files in os.walk(sys.argv[1]):
    for f in files:
        p = os.path.join(folder, f)
        s = os.stat(p)
        rows.append(f\"{p} {s.st_size} {s.st_mtime_ns}\")
print(hashlib.sha256(chr(10).join(sorted(rows)).encode()).hexdigest()[:16])
" '''


def written_files(item: PlanItem) -> list[str]:
  """The file names the item's writes name, in lower case."""
  return sorted({s for write in item.outputs for s in segments(str(write)) if is_file(s)})


def written_kinds(item: PlanItem) -> list[str] | None:
  """The record kinds the item's writes name ("records: requirements, facts"); [] for records of any kind; None when
  it writes no records."""
  kinds: list[str] | None = None
  for write in map(str, item.outputs):
    if write.strip().lower().startswith("records"):
      kinds = (kinds or []) + [k for k in RECORD_KINDS if k in write.lower()]
  return kinds


async def file_prints(session: Any, root: str, names: list[str]) -> dict[str, str]:
  """A digest of each named file under root ("" when there is none)."""
  if not names:
    return {}
  reply = await session.exec(PRINTS + " ".join(shlex.quote(a) for a in (root, json.dumps(names))), timeout_sec=120)
  try:
    return json.loads((reply.get("output") or "").strip().splitlines()[-1])
  except (ValueError, IndexError):
    return {n: "" for n in names}


async def item_start(memory: Memory, session: Any, root: str, item: PlanItem) -> ItemStart:
  """Where the item starts: the newest record, and the digests of the files it writes."""
  row = memory.conn.execute("SELECT COALESCE(MAX(row), 0) FROM records").fetchone()[0]
  return ItemStart(record_row=row, prints=await file_prints(session, root, written_files(item)))


async def what_changed(memory: Memory, session: Any, root: str, item: PlanItem, start: ItemStart) -> list[str]:
  """What the item changed since its start, in words: the files whose bytes differ, and the records it added."""
  changed = []
  # 1. The files it writes.
  now = await file_prints(session, root, list(start.prints))
  changed += [name for name, digest in now.items() if digest and digest != start.prints.get(name)]

  # 2. The records it writes.
  kinds = written_kinds(item)
  if kinds is not None:
    wanted = kinds or list(RECORD_KINDS)
    marks = ",".join("?" * len(wanted))
    added = memory.conn.execute(f"SELECT COUNT(*) FROM records WHERE current = 1 AND row > ? AND kind IN ({marks})",
                                (start.record_row, *wanted)).fetchone()[0]
    if added:
      changed.append(f"{added} records")
  return changed


async def progress_mark(memory: Memory, session: Any, root: str) -> tuple[int, str]:
  """The newest record and a digest of the output folder's file list: unchanged means no progress."""
  row = memory.conn.execute("SELECT COALESCE(MAX(row), 0) FROM records").fetchone()[0]
  reply = await session.exec(LISTING + shlex.quote(root), timeout_sec=60)
  return row, (reply.get("output") or "").strip()[-16:]


def target_names(item: PlanItem) -> str:
  """What the item writes, for a message: its files, and records."""
  names = written_files(item) + (["records"] if written_kinds(item) is not None else [])
  return ", ".join(posixpath.basename(n) for n in names) or "nothing named"
