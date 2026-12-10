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

"""write_register: the task's register written by code from the current requirement records, into the file, sheet
and columns the deliverable spec names (the v6 register work, Dec 9: on Dec 8, 18 requirements were recorded and the
graded register held 1 row, because no build ever wrote them).

Decisions:
  - One row per current requirement. A requirement whose own status is superseded, or whose document working memory
    marks superseded, is left out: a row citing a superseded document counts against a register.
  - Columns are filled by their names (case, spaces and "_" ignored): an id column takes the record's id; a document
    column the document as the record names it (with its revision), else the document's title and revision from
    intake, else its file name; a clause column the clause; a requirement column the original words stored by code
    (source_text; the model's own wording only when there are none, as in older records); a value column the value
    (with its unit when there is no unit column); a unit column the unit; an applies-to column the work items; a
    condition column the condition. A column with any other name is left blank.
  - The sheet's rows below the header are replaced each time, so it always matches the records; the header is kept
    when there is one, else the spec's columns are written.
  - A register inside a zip lives in a file beside the zip (the zip is rebuilt from its members): when that file is
    not there but the zip is, the zip's members are taken out beside it first, so the rebuilt zip keeps them all.
  - Never fails the run: what went wrong comes back as the note.
"""

from __future__ import annotations

import csv
import io
import json
import posixpath
import re
import shlex
from typing import Any

from ..memory.memory import Memory
from .entities import DeliverableSpec, FindingsSpec, RegisterResult, RegisterSpec

FIELDS = {
    "id": ("reqid", "requirementid", "id", "ref", "refid", "no", "number"),
    "document": ("document", "doc", "documentrevision", "standard", "sourcedocument", "authority"),
    "clause": ("clause", "section", "paragraph", "clauseref", "reference", "tableorfigure"),
    "requirement": ("requirement", "requirementtext", "text", "rule", "description"),
    "value": ("value", "governingvalue", "limit", "criterion", "criteria"),
    "unit": ("unit", "units"),
    "applies_to": ("appliesto", "itemsbound", "items", "workitems", "appliesto"),
    "condition": ("condition", "conditions"),
}
UNPACK = r'''python3 -c "
import os, sys, zipfile
target, wanted = sys.argv[1], sys.argv[2]
folder = os.path.dirname(target)
if os.path.isfile(target) and not os.path.exists(wanted):
    with zipfile.ZipFile(target) as z:
        if os.path.basename(wanted) in z.namelist():
            for name in z.namelist():
                if not os.path.exists(os.path.join(folder, name)):
                    z.extract(name, folder)
" '''


def same_name(name: object) -> str:
  return re.sub(r"[\s_\-/()]+", "", str(name or "")).lower()


def register_spec(spec: DeliverableSpec) -> RegisterSpec | None:
  return next((o.register for o in spec.outputs if o.register is not None), None)


async def write_register(spec: DeliverableSpec, memory: Memory, session: Any) -> RegisterResult:
  """Writes the register from the records; what was written, or why not."""
  register = register_spec(spec)
  if register is None:
    return RegisterResult(note="the spec names no register")
  try:
    # 1. The rows, from the current requirements on governing documents.
    rows, left_out = register_rows(memory)

    # 2. The file: taken out of its zip when it is only inside one.
    await unpack_if_zipped(spec, register, session)

    # 3. Written: a CSV whole, or a workbook's sheet below its header.
    if register.file.lower().endswith(".csv"):
      columns = register.columns
      data = csv_text(columns, rows)
    else:
      data, columns = await workbook_bytes(register, rows, session)
    await session.exec(f"mkdir -p {shlex.quote(posixpath.dirname(register.file))}")
    await session.write_file(register.file, data)
    return RegisterResult(file=register.file, rows=len(rows), left_out=left_out)
  except Exception as exc:  # pylint: disable=broad-except
    return RegisterResult(file=register.file, note=f"not written: {type(exc).__name__}: {exc}")


def register_rows(memory: Memory) -> tuple[list[dict[str, str]], int]:
  """One row of named values per current requirement, those on superseded documents left out; and how many were."""
  documents = {r["path"]: r for r in memory.conn.execute("SELECT path, title, revision, status FROM documents")}
  rows, left_out = [], 0
  for record in memory.conn.execute("SELECT id, status, source_document, clause, fields FROM records "
                                    "WHERE kind = 'requirement' AND current = 1 ORDER BY row"):
    # 1. Held back: superseded itself, or on a superseded document.
    document = documents.get(record["source_document"]) or next(
        (d for p, d in documents.items() if p.endswith("/" + str(record["source_document"]))), None)
    if record["status"] == "superseded" or (document is not None and document["status"] == "superseded"):
      left_out += 1
      continue

    # 2. The named values.
    fields = json.loads(record["fields"] or "{}")
    name = fields.get("document") or (
        " ".join(str(x) for x in (document["title"], document["revision"]) if x) if document else "") or \
        posixpath.basename(str(record["source_document"] or ""))
    rows.append({"id": record["id"], "document": name, "clause": record["clause"] or "",
                 "requirement": fields.get("source_text") or fields.get("rule", ""),
                 "value": str(fields.get("value", "") or "") or limits_text(fields.get("limits") or {}),
                 "unit": str(fields.get("unit", "") or ""), "applies_to": fields.get("work_item", "") or "",
                 "condition": fields.get("condition", "") or ""})
  return rows, left_out


def limits_text(limits: dict) -> str:
  """A range as the register shows it when the record gives no value: "10 to 30", "at least 10", "at most 30"."""
  low, high = limits.get("min"), limits.get("max")
  if low not in (None, "") and high not in (None, ""):
    return f"{low} to {high}"
  if low not in (None, ""):
    return f"at least {low}"
  return f"at most {high}" if high not in (None, "") else ""


def cells(columns: list[str], row: dict[str, str], fields: dict[str, tuple[str, ...]] = FIELDS) -> list[str]:
  """A row's values under the given column names (blank where a name means nothing known); fields maps each value
  to the column names that take it (the register's by default; the findings list has its own)."""
  names = {same_name(c) for c in columns}
  out = []
  for column in columns:
    field = next((f for f, keys in fields.items() if same_name(column) in keys), None)
    value = row.get(field, "") if field else ""
    if field == "value" and row.get("unit") and not names & set(FIELDS["unit"]):
      value = f"{value} {row['unit']}".strip()
    out.append(value)
  return out


def csv_text(columns: list[str], rows: list[dict[str, str]], fields: dict[str, tuple[str, ...]] = FIELDS) -> bytes:
  out = io.StringIO()
  writer = csv.writer(out)
  writer.writerow(columns)
  writer.writerows(cells(columns, r, fields) for r in rows)
  return out.getvalue().encode("utf-8")


async def workbook_bytes(register: RegisterSpec | FindingsSpec, rows: list[dict[str, str]], session: Any,
                         fields: dict[str, tuple[str, ...]] = FIELDS,
                         default_sheet: str = "Register") -> tuple[bytes, list[str]]:
  """The workbook with its register (or findings) sheet rewritten below the header."""
  import openpyxl  # pylint: disable=import-outside-toplevel
  # 1. The workbook as it is, or a new one.
  try:
    book = openpyxl.load_workbook(io.BytesIO(await session.read_file(register.file)))
  except Exception:  # pylint: disable=broad-except
    book = openpyxl.Workbook()
    book.active.title = register.sheet or default_sheet
  sheet_name = register.sheet or book.sheetnames[0]
  sheet = book[sheet_name] if sheet_name in book.sheetnames else book.create_sheet(sheet_name)

  # 2. The header kept (or written from the spec), every row below it replaced.
  header = [c.value for c in sheet[1] if c.value not in (None, "")]
  if not header:
    header = list(register.columns)
    for n, name in enumerate(header, 1):
      sheet.cell(row=1, column=n, value=name)
  if sheet.max_row > 1:
    sheet.delete_rows(2, sheet.max_row - 1)
  for row in rows:
    sheet.append(cells([str(h) for h in header], row, fields))
  out = io.BytesIO()
  book.save(out)
  return out.getvalue(), [str(h) for h in header]


async def unpack_if_zipped(spec: DeliverableSpec, register: RegisterSpec | FindingsSpec, session: Any) -> None:
  """When the register's file is not there but a zip beside it holds it, the zip's members are taken out beside it
  (only those not there already; the check runs in the task's container)."""
  for output in spec.outputs:
    if output.format == "zip" and posixpath.dirname(output.name) == posixpath.dirname(register.file):
      await session.exec(UNPACK + " ".join(shlex.quote(a) for a in (output.name, register.file)))
