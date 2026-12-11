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

"""write_estimate (PRD-15): the estimate into a workbook sheet the deliverable names, with live formulas where asked,
the values from the engine, so formulas and values agree.

The model names the sheet and maps its columns to the estimate's fields (columns = {header: field}); headers are
matched as written in the sheet's first row. Fields:
  one row per alternative (level "alternative"): alternative, work_item, labor_hours, labor_cost, equipment,
    material, subcontract, direct, rate:<markup> (a fraction, 0.095) or rate_pct:<markup> (a percentage, 9.5, as a
    field named *_pct holds it), markup:<markup>, total, life_cycle, recommended
  one row per line (level "line"): alternative, work_item, code, quantity, unit, labor_hours_per_unit, labor_rate,
    labor_hours, labor_cost, equipment_price, equipment, material_price, material, subcontract_price, subcontract,
    direct
A row goes where its key column (key = a header) already holds its key (the work item, or the line's code); else
below the last row.

Live formulas (live=True), each written only when the columns it refers to are on the sheet: a line's hours and costs
from its quantity and unit rates; a direct cost as the sum of its costs; a markup as its rate times its base (the
direct cost, the running total, or the cells its base names); a total as the direct cost plus the markups. Every
other cell holds the engine's value. After saving, the workbook is evaluated (the formulas package) and each formula
cell compared with the engine's value; a difference is reported, not hidden.
"""

from __future__ import annotations

from typing import Any

from .entities import EstimateResult, WriteReport

TOLERANCE = 1e-6
LINE_COSTS = ("labor_cost", "equipment", "material", "subcontract")


def magnitude(value: Any) -> Any:
  return float(value.magnitude) if hasattr(value, "magnitude") else value


def alternative_rows(result: EstimateResult) -> list[tuple[str, dict[str, Any]]]:
  """Each alternative's key (its work item, else its name) and fields."""
  rows = []
  for alt in result.alternatives:
    fields: dict[str, Any] = {"alternative": alt.name, "work_item": alt.work_item, "direct": alt.direct,
                              "total": alt.total, "life_cycle": alt.life_cycle,
                              "recommended": "yes" if result.recommended.get(alt.work_item) == alt.name else "no"}
    for name in ("labor_hours", *LINE_COSTS):
      fields[name] = sum(magnitude(getattr(line, name)) for line in alt.lines)
    for markup in alt.markups:
      fields[f"rate:{markup.name}"], fields[f"markup:{markup.name}"] = markup.rate, markup.amount
      fields[f"rate_pct:{markup.name}"] = markup.rate * 100
    rows.append((alt.work_item or alt.name, fields))
  return rows


def line_rows(result: EstimateResult) -> list[tuple[str, dict[str, Any]]]:
  """Each line's key (its code) and fields."""
  rows = []
  for alt in result.alternatives:
    for line in alt.lines:
      fields = {"alternative": alt.name, "work_item": alt.work_item, "code": line.code, "quantity": line.quantity,
                "unit": f"{line.quantity.units:~}", "labor_hours": line.labor_hours, "direct": line.direct,
                **{name: getattr(line, name) for name in LINE_COSTS}, **line.rates}
      rows.append((line.code, fields))
  return rows


def formula(field: str, cell: dict[str, str], markups: list[Any]) -> str:
  """The live formula for a derived field from the row's own cells, or "" when a cell it needs isn't on the sheet."""
  def has(*names: str) -> bool:
    return all(n in cell for n in names)
  # 1. A line's hours and costs from its quantity and unit rates.
  per_unit = {"labor_hours": "labor_hours_per_unit", "equipment": "equipment_price", "material": "material_price",
              "subcontract": "subcontract_price"}
  if field in per_unit and has("quantity", per_unit[field]):
    return f"={cell['quantity']}*{cell[per_unit[field]]}"
  if field == "labor_cost" and has("labor_hours", "labor_rate"):
    return f"={cell['labor_hours']}*{cell['labor_rate']}"
  # 2. A direct cost, a markup, a total, from the cells that make them.
  parts = [cell[n] for n in LINE_COSTS if n in cell]
  if field == "direct" and parts:
    return "=" + "+".join(parts)
  names = [m.name for m in markups]
  name = field[7:]
  if field.startswith("markup:") and name in names and (has(f"rate:{name}") or has(f"rate_pct:{name}")):
    base = markups[names.index(name)].base_names
    cells = [cell.get(n if n == "direct" else f"markup:{n}") for n in base]
    rate = cell[f"rate:{name}"] if has(f"rate:{name}") else f"{cell[f'rate_pct:{name}']}/100"
    return f"={rate}*({'+'.join(cells)})" if None not in cells else ""
  if field == "total" and has("direct") and all(f"markup:{n}" in cell for n in names):
    return "=" + "+".join([cell["direct"]] + [cell[f"markup:{n}"] for n in names])
  return ""


def write_estimate(path: str, sheet: str, columns: dict[str, str], result: EstimateResult, level: str = "alternative",
                   key: str = "", live: bool = True) -> WriteReport:
  """Writes the estimate into the sheet (the workbook at path, saved in place); what was written, and the formula
  cells whose recalculated value differs from the engine's."""
  import openpyxl  # pylint: disable=import-outside-toplevel
  from openpyxl.utils import get_column_letter  # pylint: disable=import-outside-toplevel
  # 1. The sheet, its header row and the columns mapped to fields.
  book = openpyxl.load_workbook(path)
  ws = book[sheet] if sheet in book.sheetnames else book.create_sheet(sheet)
  header = {str(c.value).strip(): c.column for c in ws[1] if c.value not in (None, "")}
  missing = [h for h in columns if h not in header]
  if missing:
    raise KeyError(f"columns not on sheet {sheet}: {', '.join(missing)} (its headers: {', '.join(header)})")
  where = {field: header[h] for h, field in columns.items()}

  # 2. Each row: found by its key, else below the last row; values first, then formulas over them.
  rows = alternative_rows(result) if level == "alternative" else line_rows(result)
  markups = result.alternatives[0].markups if result.alternatives else []
  expected: dict[str, float] = {}
  formulas_written = 0
  for row_key, fields in rows:
    row = next((r for r in range(2, ws.max_row + 1) if key in header and
                str(ws.cell(r, header[key]).value or "").strip() == row_key), ws.max_row + 1)
    cell = {f: f"{get_column_letter(c)}{row}" for f, c in where.items()}
    for field, column in where.items():
      value = magnitude(fields.get(field, ""))
      text = formula(field, cell, markups) if live else ""
      ws.cell(row, column, text or value)
      if text:
        formulas_written += 1
        expected[f"{sheet}!{cell[field]}"] = value
  book.save(path)

  # 3. The formulas recalculated and compared with the engine's values.
  mismatches = []
  if expected:
    from .spreadsheet import evaluate_workbook  # pylint: disable=import-outside-toplevel
    found = evaluate_workbook(path, list(expected))
    for where_, value in expected.items():
      got = float(found[where_])
      if abs(got - value) > TOLERANCE * max(1.0, abs(value)):
        mismatches.append(f"{where_}: the formula gives {got:g}, the engine {value:g}")
  return WriteReport(rows=len(rows), formulas=formulas_written, mismatches=mismatches)
