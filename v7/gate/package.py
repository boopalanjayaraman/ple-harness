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
"""The end of a run (normal finish, cutoff or truncation exit): what is on disk is the deliverable; a listed zip is
rebuilt only when needed (decision 7b, PRD-V7S-01 item 8, override 3).

Decisions:
  - A zip with listed members (`path | zip | m1, m2`) is rebuilt from those members when it is missing, lacks a listed
    member, or is older than one of them. Otherwise the worker's zip is left as it is.
  - A zip with no listed members is built only when it is missing, from the other listed deliverables in the output
    folder, or, with none listed, from the files in the output folder (scratch files and other zips left out).
  - No empty zip is ever written: with no member on disk, the zip is left missing and the reason is logged.
"""

from __future__ import annotations

import io
import posixpath
import zipfile
from typing import Any

from ..entities import Deliverable, DeliverablesList, OutputFile
from .files import is_scratch, list_files, read_bytes, write_zip


async def rebuild_zips(gate: Any, deliverables: DeliverablesList) -> list[str]:
  """Rebuilds the listed zips that need it; gives back one line per zip saying what was done."""
  if deliverables.state != "listed":
    return []
  notes = []
  for item in [d for d in deliverables.items if d.format == "zip"]:
    try:
      notes.append(await rebuild_one(gate, item, deliverables))
    except Exception as exc:  # pylint: disable=broad-except
      notes.append(f"{item.path}: not rebuilt ({type(exc).__name__}: {str(exc)[:150]})")
  return notes


async def rebuild_one(gate: Any, item: Deliverable, deliverables: DeliverablesList) -> str:
  existing = await gate.resolve(item.path)
  target = existing.path if existing else default_path(gate, item.path)
  folder = posixpath.dirname(target)

  # 1. The members: listed ones, or the fallback set.
  if item.members:
    members = []
    for name in item.members:
      found = await gate.resolve(name if name.startswith("/") else posixpath.join(folder, name)) or \
          await gate.resolve(name)
      if found:
        members.append((found, name.lstrip("./")))
  else:
    if existing:
      return f"{item.path}: kept (no members listed, the worker's zip exists)"
    members = await fallback_members(gate, item, deliverables)
  if not members:
    return f"{item.path}: not written (no member on disk)"

  # 2. Rebuilt only when missing, lacking a listed member, or older than a member.
  if existing and item.members:
    names = zip_names(await read_bytes(gate.session, existing))
    lacking = [n for _, n in members if not any(z == n or posixpath.basename(z) == posixpath.basename(n)
                                                for z in names)]
    stale = [f.path for f, _ in members if f.mtime > existing.mtime]
    if not lacking and not stale:
      return f"{item.path}: kept (complete and up to date)"
  ok = await write_zip(gate.session, target, [(f.path, n) for f, n in members])
  return f"{item.path}: {'rebuilt' if ok else 'rebuild failed'} from {len(members)} members"


async def fallback_members(gate: Any, item: Deliverable, deliverables: DeliverablesList) -> list[tuple[OutputFile, str]]:
  """The other listed deliverables found in the output folder; else the run's files there (no scratch, no zips)."""
  output = gate.intake.output_folder.rstrip("/")
  members = []
  for other in deliverables.items:
    if other is item or other.format == "zip":
      continue
    found = await gate.resolve(other.path)
    if found and found.path.startswith(output + "/"):
      members.append((found, posixpath.relpath(found.path, output)))
  if members or any(d is not item and d.format != "zip" for d in deliverables.items):
    return members
  return [(f, posixpath.relpath(f.path, output)) for f in await list_files(gate.session, [output])
          if not is_scratch(f.path, output) and not f.path.endswith(".zip")]


def default_path(gate: Any, path: str) -> str:
  if path.startswith("/"):
    return path
  if path.startswith("output/"):
    return posixpath.join(gate.intake.task_folder, path)
  return posixpath.join(gate.intake.output_folder, path)


def zip_names(data: bytes) -> list[str]:
  try:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
      return archive.namelist()
  except zipfile.BadZipFile:
    return []
