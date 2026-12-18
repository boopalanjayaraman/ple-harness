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
"""Workbook recalculation for the gate (decision 7c): LibreOffice in the task container when it is installed, else
v6's formulas engine in the harness container. Either way the deliverable itself is never touched.

Decisions:
  - LibreOffice works on a temporary copy in /tmp/v7_gate/<job>/, with its own profile folder
    (-env:UserInstallation) set to recalculate on load, under a time limit; the job folder is removed afterwards.
  - If LibreOffice is missing or fails, v6's formula_child (deliverables/formula_values.evaluate) computes the values.
    It is a different engine, so it reports a cell only when the workbook's own saved value is empty or an error:
    a value Excel or LibreOffice saved is trusted over an engine limit.
  - The engine that ran is reported for every workbook.
"""

from __future__ import annotations

import io
import shlex
import uuid
from typing import Any

import openpyxl

from v6.deliverables.formula_values import evaluate

ERRORS = ("#REF!", "#VALUE!", "#NAME?", "#DIV/0!", "#N/A", "#NUM!")
GATE_DIR = "/tmp/v7_gate"
# LibreOffice's setting "recalculate on load" for Excel files: always (0).
PROFILE = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Office.Calc/Formula/Load"><prop oor:name="OOXMLRecalcMode" oor:op="fuse">
<value>0</value></prop></item>
<item oor:path="/org.openoffice.Office.Calc/Formula/Load"><prop oor:name="ODFRecalcMode" oor:op="fuse">
<value>0</value></prop></item>
</oor:items>
"""


def error_cells(data: bytes, limit: int = 20) -> list[str]:
  """Cells whose saved value is an Excel error, as "Sheet!A1 (#REF!)"."""
  book = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
  found = []
  for sheet in book.worksheets:
    for row in sheet.iter_rows():
      for cell in row:
        if isinstance(cell.value, str) and cell.value.strip() in ERRORS:
          found.append(f"{sheet.title}!{cell.coordinate} ({cell.value.strip()})")
          if len(found) >= limit:
            return found
  return found


async def recalculated_errors(session: Any, data: bytes, soffice: str, timeout_sec: int) -> tuple[list[str], str]:
  """(error cells after recalculation, engine used)."""
  if soffice:
    errors = await with_soffice(session, data, soffice, timeout_sec)
    if errors is not None:
      return errors, "soffice"
  return await with_formulas(data), "formulas"


async def with_soffice(session: Any, data: bytes, soffice: str, timeout_sec: int) -> list[str] | None:
  """Errors after LibreOffice recalculates a temporary copy; None when LibreOffice failed."""
  job = f"{GATE_DIR}/{uuid.uuid4().hex[:12]}"
  profile = f"{GATE_DIR}/profile"
  try:
    # 1. The copy and the profile that makes LibreOffice recalculate on load.
    await session.write_file(f"{job}/in.xlsx", data)
    await session.write_file(f"{profile}/user/registrymodifications.xcu", PROFILE)
    # 2. The conversion, under a time limit.
    command = (f"cd {shlex.quote(job)} && timeout {int(timeout_sec)} {shlex.quote(soffice)} "
               f"-env:UserInstallation=file://{profile} --headless --norestore --nologo --calc "
               f"--convert-to xlsx --outdir {shlex.quote(job + '/out')} in.xlsx")
    result = await session.exec(command, timeout_sec=timeout_sec + 30)
    if result.get("exit_code") != 0:
      return None
    out = await session.read_file(f"{job}/out/in.xlsx")
    return error_cells(out)
  except Exception:  # pylint: disable=broad-except
    return None
  finally:
    try:
      await session.exec(f"rm -rf {shlex.quote(job)}", timeout_sec=30)
    except Exception:  # pylint: disable=broad-except
      pass


async def with_formulas(data: bytes) -> list[str]:
  """Errors the formulas engine computes, kept only where the saved value is empty or itself an error."""
  _, result = await evaluate(data)
  computed = [f for f in result.get("failed", []) if any(code in f for code in ERRORS)]
  if not computed:
    return []
  book = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=False)
  kept = []
  for entry in computed:
    ref = entry.split(" (")[0]
    sheet, _, coordinate = ref.rpartition("!")
    try:
      saved = book[sheet.strip("'")][coordinate].value
    except (KeyError, ValueError):
      saved = None
    if saved in (None, "") or (isinstance(saved, str) and saved.strip() in ERRORS):
      kept.append(entry)
  return kept
