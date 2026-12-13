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

"""A workbook's formula values, saved with the formulas kept live (run18 fix 2): run on its own as
`python -I formula_child.py IN OUT`, so a slow or failing workbook can't stop the harness. It prints one JSON line:
{"saved": n, "failed": ["Sheet!B7 (#VALUE!)", ...]}.

Decisions:
  - The formulas package (shipped in the entry for PRD-10) evaluates the workbook; nothing depends on V6_COMPUTE.
  - Each formula cell's value is written into the sheet's XML as its cached value (<v>), and the formula stays as it
    is: on Dec 11 every formula cell was saved with no value, so the grader read totals and rates as empty.
  - A cell the engine can't evaluate (no value, or an error such as #VALUE!) keeps its formula, gets no value, and is
    listed as failed.
  - Self-contained (no imports from the harness): it runs by its path with -I.
"""

import json
import re
import sys
import zipfile
from xml.sax.saxutils import escape

CELL = re.compile(r"<c\s([^>]*?)(?:/>|>(.*?)</c>)", re.S)
FORMULA = re.compile(r"<f\b[^>]*/>|<f\b[^>]*>.*?</f>", re.S)
TAG = re.compile(r"<(sheet|Relationship)\b([^>]*)/?>")
ATTR = re.compile(r"([\w:]+)=\"([^\"]*)\"")


def tags(xml, name):
  """Each tag of that name as a dict of its attributes, whatever their order."""
  return [dict(ATTR.findall(attrs)) for tag, attrs in TAG.findall(xml) if tag == name]


def values_by_cell(path):
  """Every computed cell's value, by (SHEET in upper case, cell)."""
  import formulas  # pylint: disable=import-outside-toplevel
  solution = formulas.ExcelModel().loads(path).finish().calculate()
  values = {}
  for name, ranged in solution.items():
    sheet, _, cell = name.rpartition("!")
    if ":" in cell:
      continue
    value = getattr(ranged, "value", ranged)
    value = value.tolist()[0][0] if hasattr(value, "tolist") else value
    values[(sheet.split("]")[-1].strip("'").upper(), cell.upper())] = value
  return values


def cached(value):
  """The cell's type attribute and <v> text for a value; None when it has none."""
  if value is None:
    return None
  text = str(value)
  if text.startswith("#"):
    return None
  if isinstance(value, bool) or text in ("True", "False") and not isinstance(value, (int, float)):
    return "b", "1" if text == "True" else "0"
  if isinstance(value, (int, float)) or type(value).__name__.startswith(("float", "int")):
    return "", repr(float(value)) if not float(value).is_integer() else str(int(float(value)))
  return "str", escape(text)


def patch(xml, sheet, values, failed):
  """A sheet's XML with each formula cell's value written in; failed collects the cells left without one."""
  saved = 0

  def one(match):
    nonlocal saved
    attrs, inner = match.group(1), match.group(2) or ""
    formula = FORMULA.search(inner)
    if not formula:
      return match.group(0)
    ref = re.search(r"\br=\"([A-Z]+[0-9]+)\"", attrs)
    value = values.get((sheet.upper(), ref.group(1))) if ref else None
    found = cached(value)
    if found is None:
      failed.append(f"{sheet}!{ref.group(1) if ref else '?'} ({value if value is not None else 'no value'})")
      return match.group(0)
    kind, text = found
    attrs = re.sub(r"\s*\bt=\"[^\"]*\"", "", attrs)
    attrs = attrs + (f' t="{kind}"' if kind else "")
    saved += 1
    return f"<c {attrs.strip()}>{formula.group(0)}<v>{text}</v></c>"

  return CELL.sub(one, xml), saved


def main(source, target):
  values = values_by_cell(source)
  failed, saved = [], 0
  with zipfile.ZipFile(source) as book:
    workbook = book.read("xl/workbook.xml").decode("utf-8")
    rels = {t.get("Id"): t.get("Target", "") for t in tags(book.read("xl/_rels/workbook.xml.rels").decode("utf-8"),
                                                              "Relationship")}
    paths = {}
    for sheet in tags(workbook, "sheet"):
      part = rels.get(sheet.get("r:id"), "")
      if part:
        paths["xl/" + part.lstrip("/").removeprefix("xl/")] = sheet.get("name", "")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
      for item in book.infolist():
        data = book.read(item.filename)
        if item.filename in paths:
          text, count = patch(data.decode("utf-8"), paths[item.filename], values, failed)
          data, saved = text.encode("utf-8"), saved + count
        out.writestr(item, data)
  print(json.dumps({"saved": saved, "failed": failed}))


if __name__ == "__main__":
  main(sys.argv[1], sys.argv[2])
