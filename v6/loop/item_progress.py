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

"""Did an item change what it writes? (run18 fix 4, Boopalan's rule of Dec 13; and the stuck-item backstop.)

An item can be marked done only if, since it started, it changed a part of the deliverable it writes, or added the
records it writes. On Dec 11 the seven circuit items were marked done without writing anything: their parts were
already on placeholders, and D-57 only checked that they weren't blank.

Decisions:
  - What an item writes: with V6_PLAN2, its writes ("x.xlsx > Items > C01", "report.md > Summary", "records:
    requirements"); in today's loop, the deliverable parts and work items it serves, as D-57 reads them
    (loop/plan_check.py: "x.xlsx/Items", "report.md#Summary", a zip member, a work item).
  - Changed is judged per sheet, or per the rows the write names when the sheet has a key column (its first column
    is item_id or a name ending in "id"); a report per section; any other file whole. A work item alone (today's
    loop) is its rows in every sheet.
  - Records: the kinds a write names ("records: requirements, findings"), any kind when it names none; in today's
    loop, requirements and findings (the records the register and the findings list are written from).
  - An item that names nothing code can look at is not held by this rule: in today's loop, one that serves no
    deliverable part and no work item (the precedence item, a recording item); with V6_PLAN2, one whose writes name
    no file and no records.
  - The deliverable is read as it will be handed in (deliverables/output_files.py), zip members included.
  - The backstop's progress mark is cheaper: the newest record and one digest of the output folder's file list.
"""

from __future__ import annotations

import hashlib
import io
import posixpath
import re
import shlex
from typing import Any

from ..deliverables.entities import DeliverableSpec, OutputFile
from ..deliverables.output_files import output_files
from ..deliverables.scaffold import ITEM_COLUMNS, same_name
from ..memory.entities import PlanItem
from ..memory.memory import Memory
from .entities import ItemStart, Target
from .plan2_parts import is_file, segments
from .plan_check import deliverable_parts, serves_part

RECORD_KINDS = ("requirement", "fact", "finding", "decision", "calculation")
SERVED_RECORDS = ["requirement", "finding"]   # today's loop: what the register and findings list are written from
SHEETS = ("xlsx", "xlsm")
TEXTS = ("md", "txt")
ROWS = re.compile(r"\s+rows?$")
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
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


def targets(item: PlanItem, plan2: bool, work_items: set[str], parts: list[str] | None = None) -> list[Target]:
  """What the item writes, as targets: its writes (V6_PLAN2), or the deliverable parts (of parts) and work items it
  serves (today's loop)."""
  found: list[Target] = []
  if plan2:
    names = list(map(str, item.outputs))
  else:
    served = {s.strip().upper() for s in map(str, item.serves)} | {item.work_item.upper()}
    names = [p for p in parts or [] if serves_part(item, p)] + sorted(w for w in work_items if w.upper() in served)
  for text in names:
    if text.strip().lower().startswith("records"):
      continue
    parts = segments(text.replace("#", " > ") if not plan2 else text)
    files = [p for p in parts if is_file(p)]
    rest = parts[parts.index(files[-1]) + 1:] if files else parts
    name = files[-1] if files else ""
    # 1. A work item alone (today's loop): its rows in every sheet.
    if not files and len(rest) == 1 and rest[0].upper() in {w.upper() for w in work_items}:
      found.append(Target("rows", key=rest[0]))
    # 2. A report's section, a sheet (with a row key when the write names one), or the file whole.
    elif name.endswith(TEXTS) and rest:
      found.append(Target("section", file=name, section=rest[0]))
    elif rest:
      key = ROWS.sub("", rest[1]) if len(rest) > 1 else ""
      found.append(Target("rows" if key else "sheet", file=name, sheet=rest[0], key=key))
    elif name:
      found.append(Target("file", file=name))
  return list(dict.fromkeys(found))


def record_kinds(item: PlanItem, plan2: bool) -> list[str] | None:
  """The record kinds the item writes; None when it writes none."""
  if not plan2:
    return SERVED_RECORDS
  kinds: list[str] | None = None
  for write in map(str, item.outputs):
    if write.strip().lower().startswith("records"):
      kinds = (kinds or []) + [k for k in RECORD_KINDS if k in write.lower()] or list(RECORD_KINDS)
  return kinds


async def prints(spec: DeliverableSpec, session: Any, wanted: list[Target]) -> dict[Target, str]:
  """A digest of each target's content now ("" when it isn't there)."""
  if not wanted:
    return {}
  files = [f for f in await output_files(spec, session) if f.data and f.spec.format != "zip"]
  return {t: digest(t, files) for t in wanted}


def digest(target: Target, files: list[OutputFile]) -> str:
  """One target's digest across the deliverable's files."""
  pieces = []
  for file in files:
    # A file is matched by its own name, or (a zip's member) by the zip's: parts are named "out.zip/Items" too.
    names = {posixpath.basename(file.member or file.spec.name).lower(), posixpath.basename(file.spec.name).lower()}
    if target.file and target.file not in names:
      continue
    try:
      if target.kind == "file":
        pieces.append(file.data.hex())
      elif target.kind == "section" and file.spec.format in TEXTS:
        pieces.append(section_text(file.data.decode("utf-8", "replace"), target.section))
      elif target.kind in ("sheet", "rows") and file.spec.format in SHEETS:
        pieces += sheet_texts(file.data, target)
    except Exception:  # pylint: disable=broad-except
      continue
  return hashlib.sha256("\x1f".join(pieces).encode()).hexdigest()[:16] if any(pieces) else ""


def sheet_texts(data: bytes, target: Target) -> list[str]:
  """A sheet's cells, or only the rows of its key when it has a key column (formulas as written)."""
  import openpyxl  # pylint: disable=import-outside-toplevel
  book = openpyxl.load_workbook(io.BytesIO(data), read_only=True)
  out = []
  for sheet in book.worksheets:
    if target.sheet and sheet.title.lower() != target.sheet:
      continue
    rows = list(sheet.iter_rows(values_only=True))
    header = [same_name(c) for c in (rows[0] if rows else [])]
    keyed = bool(header) and (header[0] in ITEM_COLUMNS or header[0].endswith("id"))
    if target.key and (keyed or not target.sheet):
      rows = [r for r in rows[1:] if any(str(c or "").strip().lower() == target.key for c in r[:2])]
    out += ["\x1e".join("" if c is None else str(c) for c in r) for r in rows]
  return out


def section_text(text: str, name: str) -> str:
  """A Markdown section's text: from the heading that holds the name to the next heading of its level or higher."""
  lines, level, taken = text.splitlines(), 0, []
  for line in lines:
    heading = HEADING.match(line)
    if heading and level and len(heading.group(1)) <= level:
      break
    if level:
      taken.append(line)
    elif heading and name in heading.group(2).lower():
      level = len(heading.group(1))
  return "\n".join(taken)


async def item_start(memory: Memory, session: Any, spec: DeliverableSpec, item: PlanItem, plan2: bool) -> ItemStart:
  """Where the item starts: the newest record, and the digest of each target it writes."""
  row = memory.conn.execute("SELECT COALESCE(MAX(row), 0) FROM records").fetchone()[0]
  found = targets(item, plan2, work_items(memory), deliverable_parts(spec))
  return ItemStart(record_row=row, prints=await prints(spec, session, found))


async def what_changed(memory: Memory, session: Any, spec: DeliverableSpec, item: PlanItem, start: ItemStart,
                       plan2: bool) -> list[str] | None:
  """What the item changed since it started, in words; None when it names nothing code can look at."""
  kinds = record_kinds(item, plan2)
  if not start.prints and (kinds is None or not plan2):
    return None
  # 1. Its targets whose content differs.
  now = await prints(spec, session, list(start.prints))
  changed = [t.label for t, d in now.items() if d != start.prints.get(t)]
  # 2. The records it adds.
  if kinds:
    marks = ",".join("?" * len(kinds))
    added = memory.conn.execute(f"SELECT COUNT(*) FROM records WHERE current = 1 AND row > ? AND kind IN ({marks})",
                                (start.record_row, *kinds)).fetchone()[0]
    if added:
      changed.append(f"{added} records")
  return changed


def work_items(memory: Memory) -> set[str]:
  return {r[0] for r in memory.conn.execute("SELECT work_item FROM records WHERE kind = 'work_item' AND current = 1 "
                                            "AND work_item != ''")}


def target_names(item: PlanItem, plan2: bool, start: ItemStart | None = None) -> str:
  """What the item writes, for a message (from its start's targets when given)."""
  found = list(start.prints) if start else targets(item, plan2, set())
  names = [t.label for t in found] + (["records"] if record_kinds(item, plan2) else [])
  return ", ".join(names) or "nothing named"


async def progress_mark(memory: Memory, session: Any, root: str) -> tuple[int, str]:
  """The newest record and a digest of the output folder's file list: unchanged means no progress."""
  row = memory.conn.execute("SELECT COALESCE(MAX(row), 0) FROM records").fetchone()[0]
  reply = await session.exec(LISTING + shlex.quote(root), timeout_sec=60)
  return row, (reply.get("output") or "").strip()[-16:]
