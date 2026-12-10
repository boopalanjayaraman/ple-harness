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

"""The shape of a deliverable entry's `expected`, checked when it is recorded (the v6 design: "deliverable-spec
entries are checked for known keys and shapes").

Decision: an entry with an unknown key or a wrong shape is refused with the reason and the shape expected, so the
model records it again correctly; nothing is guessed or converted (in the $2 run, sheets given as a mapping crashed
the check later, and the model then dropped the details).
"""

from __future__ import annotations

from typing import Any

# Each known key and the shape it takes, as the model is told when it gets one wrong.
SHAPES = {
    "template": "a path (text)",
    "members": "a list of file names",
    "sections": "a list of section headings",
    "columns": "a list of column names",
    "sheets": 'a list of {"name": sheet name, "header": [column names]}',
    "live_formulas": '{sheet name: [column names that must hold formulas]}',
    "rows": "{sheet name: [[the values of the sheet's first columns for one required row], ...]}",
    "register": ('{"sheet": its sheet, "columns": [its columns, in order], "file": the workbook or CSV holding it when '
                 'this deliverable is a zip, "min_share": the least share of requirements the instruction asks for, '
                 '"counts_against": what counts against it, in the instruction\'s words}'),
    "findings": ('{"sheet": its sheet, "columns": [its columns, in order], "file": the workbook or CSV holding it when '
                 'this deliverable is a zip}'),
}


def shape_problems(name: str, expected: Any, format_: str = "") -> list[str]:
  """What is wrong with an entry's name and expected contents; empty when it is right."""
  problems = []
  # 1. The name, and expected as a mapping of known keys.
  if not str(name or "").strip():
    problems.append("the name (the exact output path, or \"final message\") is missing")
  if not isinstance(expected, dict):
    return problems + [f"expected must be an object with any of: {', '.join(SHAPES)}"]
  for key in expected:
    if key not in SHAPES:
      problems.append(f"unknown key {key!r}; the known keys are {', '.join(SHAPES)}")

  # 2. Each known key's shape.
  def text_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)
  for key in ("members", "sections", "columns"):
    if key in expected and not text_list(expected[key]):
      problems.append(f"{key} must be {SHAPES[key]}")
  if "template" in expected and not isinstance(expected["template"], str):
    problems.append(f"template must be {SHAPES['template']}")
  if "sheets" in expected:
    sheets = expected["sheets"]
    good = isinstance(sheets, list) and all(isinstance(s, dict) and isinstance(s.get("name"), str)
                                            and text_list(s.get("header", [])) for s in sheets)
    if not good:
      problems.append(f"sheets must be {SHAPES['sheets']}")
  if "rows" in expected:
    rows = expected["rows"]
    if not (isinstance(rows, dict) and all(isinstance(keys, list) and all(text_list(k) for k in keys)
                                           for keys in rows.values())):
      problems.append(f"rows must be {SHAPES['rows']}")
  if "register" in expected:
    register = expected["register"]
    good = (isinstance(register, dict) and text_list(register.get("columns")) and register.get("columns")
            and isinstance(register.get("sheet", ""), str) and isinstance(register.get("file", ""), str)
            and isinstance(register.get("counts_against", ""), str)
            and (register.get("min_share") is None or isinstance(register.get("min_share"), (int, float))))
    if not good:
      problems.append(f"register must be {SHAPES['register']}")
    elif format_ == "zip" and not register.get("file"):
      problems.append("register.file: name the workbook or CSV inside the zip that holds the register")
  if "findings" in expected:
    findings = expected["findings"]
    good = (isinstance(findings, dict) and text_list(findings.get("columns")) and findings.get("columns")
            and isinstance(findings.get("sheet", ""), str) and isinstance(findings.get("file", ""), str))
    if not good:
      problems.append(f"findings must be {SHAPES['findings']}")
    elif format_ == "zip" and not findings.get("file"):
      problems.append("findings.file: name the workbook or CSV inside the zip that holds the findings list")
  if "live_formulas" in expected:
    live = expected["live_formulas"]
    if not (isinstance(live, dict) and all(text_list(v) for v in live.values())):
      problems.append(f"live_formulas must be {SHAPES['live_formulas']}")
  return problems
