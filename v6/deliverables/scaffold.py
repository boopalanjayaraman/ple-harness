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

"""scaffold: the first complete deliverable, built by code from the records (the v6 design's plan step, PRD-8's row
keys), so the task's deliverable exists early without spending model calls on it.

What it adds, from the spec, the work items and the templates:
  - workbooks: every sheet with its header row, and a row per required key (the spec's rows, or one per recorded
    work item where the sheet's first column is an item id), the key's values in the first columns;
  - CSV files: the header row;
  - Markdown and text reports: the title and every section heading (with nothing under it, so the check still
    reports a section with no content); Word reports likewise, as headings;
  - zips: rebuilt from their members (which leaves an existing zip alone when a member is missing).

Decisions:
  - It only adds what is missing and never changes a cell, row or section that is there, so it can run again at any
    time without undoing the model's work; a file is written only when something was added.
  - Values are left blank: what is not recorded is not invented.
  - Other formats (PDF, DXF, IFC, apps, the final message) are left to the model, and listed as left.
"""

from __future__ import annotations

import io
import posixpath
import re
import shlex
from typing import Any

from ..memory.memory import Memory
from .entities import DeliverableSpec, OutputSpec, ScaffoldResult, SheetSpec
from .package import package

ITEM_COLUMNS = ("itemid", "item")   # a first column with one of these names takes one row per work item


def same_name(name: object) -> str:
  return re.sub(r"[\s_\-]+", "", str(name or "")).lower()


async def scaffold(spec: DeliverableSpec, session: Any, memory: Memory) -> ScaffoldResult:
  """Adds what is missing to each output; then the zips are rebuilt."""
  result = ScaffoldResult()
  work_items = [r[0] for r in memory.conn.execute(
      "SELECT DISTINCT work_item FROM records WHERE kind = 'work_item' AND current = 1 AND work_item != '' "
      "ORDER BY row")]
  for output in spec.outputs:
    # 1. Each file by its format; zips last, from their members.
    if output.format == "zip":
      continue
    existing = await read_or_none(session, output.name)
    if output.format in ("xlsx", "xlsm"):
      data, added = workbook(output, existing, work_items)
    elif output.format == "csv":
      data, added = csv_file(output, existing)
    elif output.format in ("md", "txt"):
      data, added = report_text(output, existing)
    elif output.format == "docx":
      data, added = report_docx(output, existing)
    else:
      result.left.append(f"{output.name}: {output.format} is not scaffolded")
      continue

    # 2. Written only when something was added.
    if not added:
      result.left.append(f"{output.name}: complete")
      continue
    await session.exec(f"mkdir -p {shlex.quote(posixpath.dirname(output.name))}")
    await session.write_file(output.name, data)
    result.written.append(f"{output.name}: {added}")

  # 3. The zips, rebuilt from their members.
  for packed in await package(spec, session):
    if packed.kept:
      result.left.append(f"{packed.path}: kept as it is; members missing beside it: {', '.join(packed.missing)}")
    else:
      result.written.append(f"{packed.path}: zipped {', '.join(packed.members) or 'no members yet'}")
  return result


async def read_or_none(session: Any, path: str) -> bytes | None:
  try:
    return await session.read_file(path)
  except Exception:  # pylint: disable=broad-except
    return None


def workbook(output: OutputSpec, existing: bytes | None, work_items: list[str]) -> tuple[bytes, str]:
  """The workbook with every sheet, header and required row; what was added, in words ("" for nothing)."""
  import openpyxl  # pylint: disable=import-outside-toplevel
  # 1. The model's workbook if there is one, else a new one (its default sheet removed once real ones exist).
  book = openpyxl.load_workbook(io.BytesIO(existing)) if existing else openpyxl.Workbook()
  default = None if existing else book.active
  added = []
  for sheet_spec in output.sheets:
    # 2. The sheet and its header row.
    if sheet_spec.name not in book.sheetnames:
      book.create_sheet(sheet_spec.name)
      added.append(f"sheet {sheet_spec.name}")
    sheet = book[sheet_spec.name]
    if sheet_spec.header and all(c.value in (None, "") for c in sheet[1]):
      for column, name in enumerate(sheet_spec.header, 1):
        sheet.cell(row=1, column=column, value=name)
      added.append(f"{sheet_spec.name} header")

    # 3. The required rows not there yet, keyed by their first columns.
    keys = required_rows(sheet_spec, work_items)
    present = {tuple(str(v).strip() if v is not None else "" for v in row[:len(k)])
               for k in keys for row in sheet.iter_rows(min_row=2, values_only=True)}
    new = [k for k in keys if tuple(k) not in present]
    for key in new:
      sheet.append(list(key))
    if new:
      added.append(f"{sheet_spec.name} {len(new)} rows")
  if default is not None and output.sheets:
    book.remove(default)

  out = io.BytesIO()
  book.save(out)
  return out.getvalue(), ", ".join(added)


def required_rows(sheet_spec: SheetSpec, work_items: list[str]) -> list[list[str]]:
  """The spec's row keys; else one per work item when the first column is an item id."""
  if sheet_spec.rows:
    return [[str(v).strip() for v in key] for key in sheet_spec.rows]
  if sheet_spec.header and same_name(sheet_spec.header[0]) in ITEM_COLUMNS:
    return [[w] for w in work_items]
  return []


def csv_file(output: OutputSpec, existing: bytes | None) -> tuple[bytes, str]:
  """A CSV with its header row, when there is no file yet."""
  if existing or not output.columns:
    return existing or b"", ""
  return (",".join(output.columns) + "\n").encode("utf-8"), "header"


def report_text(output: OutputSpec, existing: bytes | None) -> tuple[bytes, str]:
  """The report's title and each missing section heading, appended with nothing under them."""
  text = existing.decode("utf-8", "replace") if existing else f"# {posixpath.basename(output.name)}\n"
  headings = {same_name(m.group(1)) for m in re.finditer(r"^#{1,6}\s+(.*?)\s*$", text, re.MULTILINE)}
  missing = [s for s in output.sections if not any(same_name(s) in h for h in headings)]
  if not missing and existing:
    return existing, ""
  text = text.rstrip("\n") + "\n" + "".join(f"\n## {s}\n" for s in missing)
  return text.encode("utf-8"), f"{len(missing)} section headings" if missing else "title"


def report_docx(output: OutputSpec, existing: bytes | None) -> tuple[bytes, str]:
  """A Word report with each section as a heading, when there is no file yet."""
  if existing:
    return existing, ""
  import docx  # pylint: disable=import-outside-toplevel
  document = docx.Document()
  document.add_heading(posixpath.basename(output.name), level=1)
  for section in output.sections:
    document.add_heading(section, level=2)
  out = io.BytesIO()
  document.save(out)
  return out.getvalue(), f"{len(output.sections)} section headings"
