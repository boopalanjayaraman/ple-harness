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

"""check: the deliverables against the spec (PRD-8). Runs in the harness's own container on copies of the outputs.

Finds: a missing file, a missing sheet (a renamed sheet shows as missing), a missing column, a value where a live
formula is required, a file that will not open, a zip member in a subfolder or missing.

Decisions:
  - Column names are compared ignoring case, spaces, "_" and "-", as graders commonly do.
  - A zip's member is checked against the output spec of the same name, when the model recorded one.
  - App outputs and the final message are not checked in this build (app tools are not built yet).
  - Document precedence must be settled: check fails while no document is marked governing and no decision records
    that precedence could not be determined.
  - Each output's status in memory is set from the result: "checked" when right, "built" with the problems when not,
    "missing" when absent.
"""

from __future__ import annotations

import csv
import io
import json
import posixpath
import re
import zipfile
from typing import Any

from ..memory.entities import DeliverableEntry
from ..memory.memory import Memory
from .entities import CheckProblem, CheckReport, DeliverableSpec, OutputSpec


def same_name(name: str) -> str:
  """A column name for comparing: lower case, without spaces, "_" or "-"."""
  return re.sub(r"[\s_\-]+", "", str(name or "")).lower()


async def check(spec: DeliverableSpec, session: Any, memory: Memory) -> CheckReport:
  """The problems found (empty when all is right); each deliverable's status in memory is updated."""
  report = CheckReport()
  if not memory.precedence_settled():
    report.problems.append(CheckProblem("document precedence", "precedence not set",
                                        "no document is marked governing (record kind=precedence), and no decision "
                                        "records that precedence could not be determined"))
  by_name = {posixpath.basename(o.name): o for o in spec.outputs}
  for output in spec.outputs:
    if output.format in ("app", "final message"):
      continue
    # 1. The file, copied here.
    try:
      data = await session.read_file(output.name)
    except Exception as exc:  # pylint: disable=broad-except
      problems = [CheckProblem(output.name, "missing file", f"not found ({type(exc).__name__})")]
    else:
      # 2. Its content, by format.
      problems = check_bytes(output, data, by_name)
    report.checked.append(output.name)
    report.problems += problems

    # 3. Its status in memory.
    status = "checked" if not problems else ("missing" if problems[0].kind == "missing file" else "built")
    entry = next((e for e in memory.deliverables() if e.name == output.name), None)
    memory.set_deliverable(DeliverableEntry(name=output.name, format=output.format,
                                            expected=entry.expected if entry else {}, status=status,
                                            check_result="ok" if not problems else
                                            "; ".join(f"{p.kind}: {p.detail}" for p in problems)[:1000]))
  return report


def check_bytes(output: OutputSpec, data: bytes, by_name: dict[str, OutputSpec]) -> list[CheckProblem]:
  """One output's problems, from its bytes."""
  try:
    if output.format == "zip":
      return check_zip(output, data, by_name)
    if output.format in ("xlsx", "xlsm"):
      return check_workbook(output, data)
    if output.format == "csv":
      return check_csv(output, data)
    if output.format in ("md", "txt"):
      return check_sections(output, data.decode("utf-8", "replace"))
    if output.format == "json":
      json.loads(data)
    if output.format == "docx":
      return check_docx(output, data)
    if output.format == "pdf":
      import pymupdf  # pylint: disable=import-outside-toplevel
      pymupdf.open(stream=data, filetype="pdf").close()
    if not data:
      return [CheckProblem(output.name, "will not open", "the file is empty")]
    return []
  except Exception as exc:  # pylint: disable=broad-except
    return [CheckProblem(output.name, "will not open", f"{type(exc).__name__}: {str(exc)[:200]}")]


def check_zip(output: OutputSpec, data: bytes, by_name: dict[str, OutputSpec]) -> list[CheckProblem]:
  """Every member at its place (the root, unless the spec gives a folder), each member's own spec checked."""
  problems = []
  with zipfile.ZipFile(io.BytesIO(data)) as archive:
    names = [n for n in archive.namelist() if not n.endswith("/")]
    for member in output.members:
      member = posixpath.normpath(member.lstrip("/"))
      # 1. Where it is: in place, in a subfolder, or not at all.
      if member not in names:
        elsewhere = [n for n in names if n.endswith("/" + posixpath.basename(member))]
        kind = "member in a subfolder" if elsewhere else "member missing"
        problems.append(CheckProblem(output.name, kind, f"{member}" + (f" found at {elsewhere[0]}" if elsewhere else "")))
        continue
      # 2. Its content, against its own spec when there is one.
      member_spec = by_name.get(posixpath.basename(member))
      if member_spec and member_spec is not output:
        inner = OutputSpec(**{**member_spec.__dict__, "name": f"{output.name}!{member}"})
        problems += check_bytes(inner, archive.read(member), by_name)
  return problems


def check_workbook(output: OutputSpec, data: bytes) -> list[CheckProblem]:
  """Each sheet present, its header row's columns present, and live-formula columns holding formulas."""
  import openpyxl  # pylint: disable=import-outside-toplevel
  book = openpyxl.load_workbook(io.BytesIO(data), data_only=False)
  problems = []
  for sheet_spec in output.sheets:
    # 1. The sheet.
    if sheet_spec.name not in book.sheetnames:
      problems.append(CheckProblem(output.name, "missing sheet", f"{sheet_spec.name} (sheets: {', '.join(book.sheetnames)})"))
      continue
    sheet = book[sheet_spec.name]
    header = [c.value for c in next(sheet.iter_rows(min_row=1, max_row=1), [])]
    columns = {same_name(h): n for n, h in enumerate(header) if h is not None}

    # 2. Its columns.
    for column in sheet_spec.header:
      if same_name(column) not in columns:
        problems.append(CheckProblem(output.name, "missing column", f"{sheet_spec.name}.{column}"))

    # 3. Live formulas where required: every data row's cell must be a formula.
    for column in sheet_spec.live_formula_columns:
      index = columns.get(same_name(column))
      if index is None:
        continue
      for row in sheet.iter_rows(min_row=2):
        cell = row[index] if index < len(row) else None
        if cell is None or cell.value in (None, ""):
          continue
        if not (cell.data_type == "f" or str(cell.value).startswith("=")):
          problems.append(CheckProblem(output.name, "formula not live",
                                       f"{sheet_spec.name}!{cell.coordinate} ({column}) holds a value, not a formula"))
          break
  return problems


def check_csv(output: OutputSpec, data: bytes) -> list[CheckProblem]:
  header = next(csv.reader(io.StringIO(data.decode("utf-8-sig", "replace"))), [])
  present = {same_name(h) for h in header}
  return [CheckProblem(output.name, "missing column", c) for c in output.columns if same_name(c) not in present]


def check_sections(output: OutputSpec, text: str) -> list[CheckProblem]:
  """Each required section named somewhere in the text (heading wording varies, so a plain containment test)."""
  lowered = text.lower()
  return [CheckProblem(output.name, "missing section", s) for s in output.sections if s.lower() not in lowered]


def check_docx(output: OutputSpec, data: bytes) -> list[CheckProblem]:
  import docx  # pylint: disable=import-outside-toplevel
  text = "\n".join(p.text for p in docx.Document(io.BytesIO(data)).paragraphs)
  return check_sections(output, text)
