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

"""blank_parts: the deliverable's parts still blank or on placeholders (PRD-13: the first kind of gap, and D-57: an
item is done only when the parts it serves are not blank). Runs in the harness's container on copies of the outputs.

A part is named as the plan names it: "file/sheet", "file#section", a zip member, or the file.
  - a workbook sheet is blank when it is missing, or no row below the header has a value outside its key columns
    other than a placeholder (the key columns are the ones the scaffold fills: the first columns the spec keys its
    rows by, or a first column of item ids; else none);
  - a report section is blank when it has no heading with content under it (as check reads it);
  - a CSV is blank with no row below its header; a zip member when the zip doesn't hold it; any other file when it
    is missing or empty.

Decisions:
  - Placeholders are words only (TBD, TODO, TBA, placeholder, XXX, ??): a round number may be a placeholder, but code
    can't tell it from a value, so that is left to the review.
  - The final message and app outputs are not parts code can read here; final assembly writes the final message.
  - A zip's members are read as they will be handed in (output_files.py: beside the zip, or inside it), and a
    member's sheets and sections are the zip's, named with the zip's name (run18 fix 3).
"""

from __future__ import annotations

import csv
import io
import posixpath
import re
import zipfile
from typing import Any

from .check import check_docx, check_sections
from .entities import DeliverableSpec, OutputSpec
from .output_files import output_files
from .scaffold import ITEM_COLUMNS, same_name

PLACEHOLDER = re.compile(r"^\s*(tbd|tba|todo|placeholder|x{3,}|\?+)\s*$", re.IGNORECASE)


async def blank_parts(spec: DeliverableSpec, session: Any) -> list[str]:
  """Every part of the deliverable still blank, in the spec's order."""
  own = {posixpath.basename(o.name) for o in spec.outputs}
  blank: list[str] = []
  for file in await output_files(spec, session):
    # 1. An output missing or empty: every part of it is blank. A missing member is the zip's to report.
    if not file.data:
      blank += [] if file.member else parts_of(file.spec, own)
      continue

    # 2. Its parts, by format; a file that won't open is left to check.
    try:
      blank += [p for p in blank_in(file.spec, file.data, own) if p not in blank]
    except Exception:  # pylint: disable=broad-except
      continue
  return blank


def parts_of(output: OutputSpec, own: set[str]) -> list[str]:
  """The output's parts as the plan names them (a zip's members with their own entry are their own parts)."""
  base = posixpath.basename(output.name)
  if output.sheets:
    return [f"{base}/{s.name}" for s in output.sheets]
  if output.sections:
    return [f"{base}#{s}" for s in output.sections]
  if output.members:
    return [m for m in output.members if posixpath.basename(m) not in own]
  return [base]


def blank_in(output: OutputSpec, data: bytes, own: set[str]) -> list[str]:
  """The blank parts of one output, from its bytes."""
  base = posixpath.basename(output.name)
  if output.format in ("xlsx", "xlsm") and output.sheets:
    return blank_sheets(output, data)
  if output.format in ("md", "txt", "docx") and output.sections:
    return [f"{base}#{s}" for s in output.sections if section_blank(output, s, data)]
  if output.format == "csv":
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig", "replace"))))
    return [] if any(any(c.strip() for c in r) for r in rows[1:]) else [base]
  if output.format == "zip":
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
      names = {posixpath.basename(n) for n in archive.namelist()}
    return [m for m in output.members if posixpath.basename(m) not in own and posixpath.basename(m) not in names]
  return []


def section_blank(output: OutputSpec, section: str, data: bytes) -> bool:
  """True when check finds no heading with content under it for this one section."""
  one = OutputSpec(name=output.name, format=output.format, sections=[section])
  if output.format == "docx":
    return bool(check_docx(one, data))
  return bool(check_sections(one, data.decode("utf-8", "replace")))


def blank_sheets(output: OutputSpec, data: bytes) -> list[str]:
  """The sheets with no real value below the header outside their key columns."""
  import openpyxl  # pylint: disable=import-outside-toplevel
  book = openpyxl.load_workbook(io.BytesIO(data), read_only=True)
  base = posixpath.basename(output.name)
  blank = []
  for sheet_spec in output.sheets:
    if sheet_spec.name not in book.sheetnames:
      blank.append(f"{base}/{sheet_spec.name}")
      continue
    first = same_name(sheet_spec.header[0]) if sheet_spec.header else ""
    keys = max((len(k) for k in sheet_spec.rows), default=1 if first in ITEM_COLUMNS else 0)
    values = [v for row in book[sheet_spec.name].iter_rows(min_row=2, values_only=True) for v in row[keys:]
              if v not in (None, "") and not PLACEHOLDER.match(str(v))]
    if not values:
      blank.append(f"{base}/{sheet_spec.name}")
  return blank
