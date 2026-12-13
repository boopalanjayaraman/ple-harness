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

"""output_files: the deliverable's files as they will be handed in, zip members included (run18 fix 3, Dec 12: the
deliverable was recorded as one zip, and the blank-part and untraced-number checks read none of its files).

Decisions:
  - An output recorded on its own is read as itself.
  - A zip's members are read beside the zip when every member is there (packing rebuilds the zip from them at hand-in,
    deliverables/package.py), else from inside the zip, as it stands.
  - A member with its own recorded output is checked against that spec; otherwise against the zip's: its sheets for
    a workbook, its sections for a report, its columns for a CSV. Its parts keep the zip's name ("out.zip/Items"),
    as the plan names them.
"""

from __future__ import annotations

import dataclasses
import io
import posixpath
import zipfile
from typing import Any

from .entities import DeliverableSpec, OutputFile, OutputSpec

SHEET_FORMATS = ("xlsx", "xlsm")
SECTION_FORMATS = ("md", "txt", "docx")


async def output_files(spec: DeliverableSpec, session: Any) -> list[OutputFile]:
  """Every file of the deliverable, each with the spec it is checked against (apps and the final message left out)."""
  own = {posixpath.basename(o.name): o for o in spec.outputs}
  files = []
  for output in spec.outputs:
    if output.format in ("app", "final message"):
      continue
    data = await read(session, output.name)
    files.append(OutputFile(spec=output, member="", data=data))
    if output.format == "zip" and output.members:
      files += await members(output, data, own, session)
  return files


async def members(output: OutputSpec, data: bytes, own: dict[str, OutputSpec], session: Any) -> list[OutputFile]:
  """A zip's members, read beside the zip when all are there, else from inside it; recorded members left out (they
  are read as outputs of their own)."""
  names = [posixpath.normpath(m.lstrip("/")) for m in output.members if posixpath.basename(m) not in own]
  folder = posixpath.dirname(output.name)
  # 1. Beside the zip, when every member is there.
  beside = {n: await read(session, posixpath.join(folder, n)) for n in names}
  if names and all(beside.values()):
    return [OutputFile(spec=member_spec(output, n), member=n, data=beside[n], beside=True) for n in names]
  # 2. Else from inside the zip.
  try:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
      inside = set(archive.namelist())
      return [OutputFile(spec=member_spec(output, n), member=n, data=archive.read(n) if n in inside else b"")
              for n in names]
  except (zipfile.BadZipFile, ValueError):
    return [OutputFile(spec=member_spec(output, n), member=n, data=b"") for n in names]


def member_spec(output: OutputSpec, member: str) -> OutputSpec:
  """What a member is checked against: the zip's sheets (a workbook), sections (a report) or columns (a CSV), under
  the zip's name, so its parts are named as the plan names them."""
  form = posixpath.splitext(member)[1].lstrip(".").lower()
  return dataclasses.replace(output, format=form, members=[], register=None, findings=None,
                             sheets=list(output.sheets) if form in SHEET_FORMATS else [],
                             sections=list(output.sections) if form in SECTION_FORMATS else [],
                             columns=list(output.columns) if form == "csv" else [])


async def read(session: Any, path: str) -> bytes:
  """A file's bytes, or b"" when it can't be read."""
  try:
    return await session.read_file(path) or b""
  except Exception:  # pylint: disable=broad-except
    return b""
