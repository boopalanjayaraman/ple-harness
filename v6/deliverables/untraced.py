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

"""untraced_numbers: the numbers in the deliverable that no record produced (D-70: on Dec 10 every circuit had values,
none of them calculated, and code saw no gap).

What is read: every workbook and CSV the spec names, except the register and the findings list (code writes those from
records). Each numeric cell that holds a value (not a formula) is a number; a cell the template already holds with the
same value is left out (the task gave it).

Decisions:
  - Traced means a current record's value field holds the number: a calculation's result, a fact's value, a
    requirement's value or limits (the numbers in a text like "560 A" included). A calculation produces a number; a
    fact or a requirement carries one from a document; either is a record behind it. Quotes and source text are not
    read: with many requirements, any round number would appear in some quote. (Pending: the PRD names
    calculations and the estimate's records.)
  - Numbers match within 0.5 %, so a value shown rounded still matches its record.
  - Zeros and true/false are left out; they say nothing on their own.
  - A row belongs to the work item whose id is in its first two cells; others are the task's.
  - A zip's workbooks and CSVs are read as they will be handed in (output_files.py), so a deliverable recorded as one
    zip is read too (run18 fix 3: on Dec 11 none of its numbers were).
"""

from __future__ import annotations

import csv
import io
import json
import posixpath
import re
from typing import Any

from ..memory.memory import Memory
from .entities import DeliverableSpec, OutputSpec, UntracedNumber
from .output_files import output_files
from .spec import copy_template

TOLERANCE = 0.005
NUMBER = re.compile(r"-?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE]-?\d+)?")
VALUE_FIELDS = {"calculation": ("result",), "fact": ("value",), "requirement": ("value", "limits")}


async def untraced_numbers(spec: DeliverableSpec, memory: Memory, session: Any, workspace: str) -> list[UntracedNumber]:
  """Every number in the deliverable's workbooks and CSVs that no record holds."""
  known = record_numbers(memory)
  work_items = {r[0] for r in memory.conn.execute(
      "SELECT DISTINCT work_item FROM records WHERE kind = 'work_item' AND current = 1 AND work_item != ''")}
  # The register and findings files are code's, matched by name (they may sit inside a zip).
  skipped = {posixpath.basename(o.register.file) for o in spec.outputs if o.register} | \
      {posixpath.basename(o.findings.file) for o in spec.outputs if o.findings}
  code_sheets_of = {}
  for o in spec.outputs:
    for written in (o.register, o.findings):
      if written is not None:
        code_sheets_of.setdefault(posixpath.basename(written.file), set()).add(written.sheet)
  found: list[UntracedNumber] = []
  for file in await output_files(spec, session):
    # 1. The file (workbooks and CSVs only; a CSV that is the register or findings list is code's).
    output, name = file.spec, posixpath.basename(file.member or file.spec.name)
    if output.format not in ("xlsx", "xlsm", "csv") or (output.format == "csv" and name in skipped) or not file.data:
      continue

    # 2. Its numbers, then those no record holds.
    try:
      if output.format == "csv":
        cells = csv_numbers(file.data, work_items)
      else:
        cells = workbook_numbers(file.data, await template_values(output, session, workspace), work_items,
                                 code_sheets_of.get(name, set()))
    except Exception:  # pylint: disable=broad-except
      continue
    found += [UntracedNumber(output=name, location=where, value=value, work_item=item)
              for where, value, item in cells if not traced(value, known)]
  return found


def record_numbers(memory: Memory) -> list[float]:
  """Every number in the value fields of the current calculations, facts and requirements."""
  numbers = []
  for kind, fields in memory.conn.execute("SELECT kind, fields FROM records WHERE current = 1 AND kind IN "
                                          "('calculation', 'fact', 'requirement')"):
    values = json.loads(fields or "{}")
    for value in scalars([values.get(name) for name in VALUE_FIELDS[kind]]):
      if isinstance(value, (int, float)) and not isinstance(value, bool):
        numbers.append(float(value))
      elif isinstance(value, str):
        numbers += [float(m.replace(",", "")) for m in NUMBER.findall(value)]
  return numbers


def scalars(value: Any) -> list[Any]:
  """Every number and text inside a value, however nested (a requirement's limits are a mapping)."""
  if isinstance(value, dict):
    return [s for v in value.values() for s in scalars(v)]
  if isinstance(value, list):
    return [s for v in value for s in scalars(v)]
  return [value]


def traced(value: float, known: list[float]) -> bool:
  return any(abs(value - k) <= TOLERANCE * max(abs(value), abs(k)) for k in known)


def is_number(value: Any) -> bool:
  return isinstance(value, (int, float)) and not isinstance(value, bool) and value != 0


def row_item(row: list[Any], work_items: set[str]) -> str:
  return next((str(v).strip() for v in row[:2] if str(v).strip() in work_items), "")


def workbook_numbers(data: bytes, given: dict[tuple[str, str], Any], work_items: set[str],
                     code_sheets: set[str]) -> list[tuple[str, float, str]]:
  """Each value cell's number with its place and work item; formulas, the template's own values and code's sheets
  left out."""
  import openpyxl  # pylint: disable=import-outside-toplevel
  book = openpyxl.load_workbook(io.BytesIO(data), data_only=False)
  out = []
  for sheet in book.worksheets:
    if sheet.title in code_sheets:
      continue
    for row in sheet.iter_rows(min_row=2):
      item = row_item([c.value for c in row], work_items)
      for cell in row:
        if is_number(cell.value) and cell.data_type != "f" and given.get((sheet.title, cell.coordinate)) != cell.value:
          out.append((f"{sheet.title}!{cell.coordinate}", float(cell.value), item))
  return out


def csv_numbers(data: bytes, work_items: set[str]) -> list[tuple[str, float, str]]:
  """Each numeric field of a CSV below its header, with its place and work item."""
  rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig", "replace"))))
  header = rows[0] if rows else []
  out = []
  for n, row in enumerate(rows[1:], 2):
    item = row_item(row, work_items)
    for k, text in enumerate(row):
      try:
        value = float(text.replace(",", ""))
      except ValueError:
        continue
      if value != 0:
        out.append((f"row {n}, {header[k] if k < len(header) else k + 1}", value, item))
  return out


async def template_values(output: OutputSpec, session: Any, workspace: str) -> dict[tuple[str, str], Any]:
  """The template's own cell values, by sheet and cell, so the task's given numbers aren't counted."""
  if not output.template:
    return {}
  import openpyxl  # pylint: disable=import-outside-toplevel
  try:
    book = openpyxl.load_workbook(await copy_template(session, output.template, workspace), data_only=False)
  except Exception:  # pylint: disable=broad-except
    return {}
  return {(s.title, c.coordinate): c.value for s in book.worksheets for row in s.iter_rows() for c in row
          if c.value is not None}


async def results_not_in(spec: DeliverableSpec, memory: Memory, session: Any) -> list[str]:
  """The calculations whose number appears nowhere in the deliverable's workbooks and CSVs, one line each (final
  assembly's brief with V6_PLAN2), zip members included. When no workbook or CSV can be read, every calculation is
  listed, with a note that code couldn't compare."""
  # 1. Every number in the readable workbooks and CSVs.
  numbers: list[float] = []
  readable = False
  for file in await output_files(spec, session):
    if file.spec.format not in ("xlsx", "xlsm", "csv") or not file.data:
      continue
    try:
      cells = (csv_numbers(file.data, set()) if file.spec.format == "csv"
               else workbook_numbers(file.data, {}, set(), set()))
    except Exception:  # pylint: disable=broad-except
      continue
    readable = True
    numbers += [value for _, value, _ in cells]

  # 2. Each calculation's result, unless the deliverable holds it.
  lines = []
  for record_id, work_item, wording, fields in memory.conn.execute(
      "SELECT id, work_item, wording, fields FROM records WHERE kind = 'calculation' AND current = 1 ORDER BY row"):
    values = [float(v.replace(",", "")) for v in NUMBER.findall(str(json.loads(fields or "{}").get("result", "")))]
    if readable and values and all(traced(v, numbers) for v in values):
      continue
    lines.append(f"- {record_id} [{work_item or 'task'}] {(wording or '')[:160]}")
  if lines and not readable:
    lines.insert(0, "(code couldn't read the deliverable's numbers; check each of these)")
  return lines
