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

"""Spreadsheet formulas (PRD-10): a task workbook's formulas evaluated by a formula engine (the formulas package), so
a workbook's own method is reused rather than ported by hand.

Decision: the formulas package, not pycel as the PRD first named: the pycel that works with the harness's openpyxl
pins networkx below the version intake's PDF library needs (D-75)."""

from __future__ import annotations

from typing import Any


def evaluate_workbook(path: str, cells: list[str]) -> dict[str, Any]:
  """Each cell ("Sheet!B7", or "B7" on the first sheet) evaluated from the workbook's formulas and values."""
  import formulas  # pylint: disable=import-outside-toplevel
  # 1. The workbook as a model, calculated.
  solution = formulas.ExcelModel().loads(path).finish().calculate()

  # 2. Each cell asked for, matched by sheet and cell (the engine names them "'[book]SHEET'!B7").
  values = {}
  for cell in cells:
    sheet, _, address = cell.rpartition("!")
    for name, value in solution.items():
      where = name.rsplit("!", 1)
      if len(where) == 2 and where[1].upper() == address.upper() and (not sheet or where[0].upper().endswith(
          sheet.upper().strip("'") + "'")):
        found = value.value
        values[cell] = found.tolist()[0][0] if hasattr(found, "tolist") else found
        break
    else:
      raise KeyError(f"cell {cell} not found in the workbook")
  return values
