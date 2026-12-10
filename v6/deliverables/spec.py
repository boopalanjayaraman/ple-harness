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

"""The deliverable spec (PRD-8): what the task asks to hand in, from the model's deliverable entries and the templates.

Decisions:
  - The model records what only the instruction says (paths, formats, members, sections, columns, live-formula
    columns, a final message) through the `record` tool as deliverable entries; code reads the templates those
    entries name (sheet names and header rows) and fills them in. No task-specific code: everything comes from the
    entries and the templates.
  - A template's header row wins over a typed-in one only when the entry gives none for that sheet.
  - Templates are copied out of the task's container into the memory folder and read there with the shipped
    libraries.
"""

from __future__ import annotations

import os
from typing import Any

from ..memory.memory import Memory
from .entities import DeliverableSpec, FindingsSpec, OutputSpec, RegisterSpec, SheetSpec, TemplateFile

FINAL_MESSAGE = "final message"


def spec_from_templates(templates: list[TemplateFile]) -> DeliverableSpec:
  """What the templates fix: each workbook template's sheets and header rows, each Markdown template's headings."""
  spec = DeliverableSpec()
  for template in templates:
    extension = os.path.splitext(template.local_path)[1].lower()
    output = OutputSpec(name=template.task_path, format=extension.lstrip("."), template=template.task_path)
    if extension in (".xlsx", ".xlsm"):
      output.sheets = template_sheets(template.local_path)
    elif extension == ".md":
      with open(template.local_path, encoding="utf8", errors="replace") as f:
        output.sections = [line.strip("# ").strip() for line in f if line.startswith("#")]
    spec.outputs.append(output)
  return spec


def template_sheets(path: str) -> list[SheetSpec]:
  """Each sheet's name, its header row (row 1, up to the last non-empty cell), and the columns its first data row
  formats as percentages."""
  import openpyxl  # pylint: disable=import-outside-toplevel
  book = openpyxl.load_workbook(path)
  sheets = []
  for sheet in book.worksheets:
    first = [c.value for c in sheet[1]]
    header = [str(c).strip() for c in first if c is not None and str(c).strip()]
    second = list(sheet[2]) if sheet.max_row >= 2 else []
    percent = [str(first[n]).strip() for n, cell in enumerate(second)
               if n < len(first) and first[n] is not None and "%" in str(cell.number_format)]
    sheets.append(SheetSpec(name=sheet.title, header=header, percent_formats=percent))
  return sheets


async def load_spec(memory: Memory, session: Any, workspace: str) -> DeliverableSpec:
  """The current spec: the model's deliverable entries, with the sheets of the templates they name filled in."""
  spec = DeliverableSpec()
  for entry in memory.deliverables():
    # 1. A final message, or an output with what the entry says.
    if entry.name == FINAL_MESSAGE or entry.format == FINAL_MESSAGE:
      spec.final_message_required = True
      continue
    expected = entry.expected
    live = expected.get("live_formulas") or {}
    keys = expected.get("rows") or {}
    register = expected.get("register")
    findings = expected.get("findings")
    output = OutputSpec(name=entry.name, format=entry.format, template=expected.get("template", ""),
                        columns=list(expected.get("columns") or []), sections=list(expected.get("sections") or []),
                        members=list(expected.get("members") or []),
                        sheets=[SheetSpec(name=s["name"], header=list(s.get("header") or []),
                                          live_formula_columns=list(live.get(s["name"], [])),
                                          rows=list(keys.get(s["name"], [])))
                                for s in expected.get("sheets") or []])

    if isinstance(register, dict):
      output.register = RegisterSpec(file=register.get("file") or entry.name, sheet=register.get("sheet", ""),
                                     columns=list(register.get("columns") or []), min_share=register.get("min_share"),
                                     counts_against=register.get("counts_against", ""))
    if isinstance(findings, dict):
      output.findings = FindingsSpec(file=findings.get("file") or entry.name, sheet=findings.get("sheet", ""),
                                     columns=list(findings.get("columns") or []))

    # 2. The template's sheets, where the entry names one.
    if output.template and output.format in ("xlsx", "xlsm"):
      local = await copy_template(session, output.template, workspace)
      given = {s.name: s for s in output.sheets}
      for sheet in template_sheets(local):
        if sheet.name not in given:
          sheet.live_formula_columns = list(live.get(sheet.name, []))
          sheet.rows = list(keys.get(sheet.name, []))
          output.sheets.append(sheet)
        elif not given[sheet.name].header:
          given[sheet.name].header = sheet.header
    spec.outputs.append(output)
  return spec


async def copy_template(session: Any, task_path: str, workspace: str) -> str:
  """A template's copy in the memory folder (copied once)."""
  folder = os.path.join(workspace, "templates")
  os.makedirs(folder, exist_ok=True)
  local = os.path.join(folder, task_path.strip("/").replace("/", "__"))
  if not os.path.exists(local):
    with open(local, "wb") as f:
      f.write(await session.read_file(task_path))
  return local
