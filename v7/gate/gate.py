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
"""The finish gate (PRD-V7S-01 item 7, override 3): code checks after a finish and after each fix round. It reports
and never edits files.

Decisions:
  - Scope: the plan's listed deliverables; none for "Deliverables: none" (app-only tasks); for a missing or malformed
    list, every file the run wrote in the output folder (not there when the run started, scratch files left out).
  - Per file: it exists and opens in its format; a zip holds its listed members, and its .xlsx and .dxf members are
    checked like loose files; workbooks have no error values after recalculation; no placeholder sentinels (TBD,
    TODO, PLACEHOLDER, XXX) and no template stub left untouched; boundary polylines in DXF files are closed.
  - Identical numbers are never flagged: no check compares numbers.
  - A relative path is looked for under the working folder, the task's folder and its output folder, in that order.
"""

from __future__ import annotations

import io
import json
import posixpath
import re
import zipfile
from typing import Any

import openpyxl

from v6.intake.intake import copy_out
from v6.memory.memory import Memory

from ..entities import DeliverablesList, GateReport, IntakeResult, OutputFile, V7Settings
from .dxf_check import open_boundaries
from .files import is_scratch, list_files, read_bytes
from .recalc import error_cells, recalculated_errors
from .register_gap import workbooks_in

SENTINEL = re.compile(r"\b(TBD|TODO|PLACEHOLDER)\b", re.I)
SENTINEL_CASE = re.compile(r"\bXXX\b")
STUB = re.compile(r"^\s*(\[[^\]]*\]|<[^>]*>|\{[^}]*\}|(enter|insert|fill in|type)\b.*|to be (completed|provided|"
                  r"confirmed|determined)\b.*)\s*$", re.I)
TEXT_FORMATS = {"md", "txt", "csv", "json", "html", "htm", "xml", "tex", "yaml", "yml"}
MAX_LINES = 30


class Gate:

  def __init__(self, session: Any, memory: Memory, settings: V7Settings, intake: IntakeResult,
               files_at_start: set[str]):
    self.session, self.memory, self.settings, self.intake = session, memory, settings, intake
    self.files_at_start = files_at_start   # output-folder files present before the run (not the run's)
    self._inputs: dict[str, Any] = {}

  # ------------------------------------------------------------------------------------------ scope
  async def resolve(self, path: str) -> OutputFile | None:
    """A deliverable path found in the task container, or None."""
    workdir = self.session.workdir.rstrip("/")
    candidates = [path] if path.startswith("/") else [posixpath.join(base, path) for base in
                                                       (workdir, self.intake.task_folder, self.intake.output_folder)]
    found = await list_files(self.session, [c for c in dict.fromkeys(candidates)])
    by_path = {f.path: f for f in found}
    return next((by_path[c] for c in candidates if c in by_path), None)

  async def run_written(self) -> list[OutputFile]:
    """The files the run wrote in the output folder, scratch files left out."""
    folder = self.intake.output_folder
    return [f for f in await list_files(self.session, [folder])
            if f.path not in self.files_at_start and not is_scratch(f.path, folder)]

  # ------------------------------------------------------------------------------------------ the check
  async def check(self, deliverables: DeliverablesList) -> GateReport:
    report = GateReport()
    if deliverables.state == "none":
      report.scope = "none"
      return report
    if deliverables.state == "listed":
      report.scope = "listed"
      for item in deliverables.items:
        found = await self.resolve(item.path)
        if found is None:
          report.failures.append(f"{item.path}: missing (listed as a deliverable, not found)")
          continue
        await self.check_file(found, item.format, item.members, report)
    else:
      report.scope = f"output folder ({deliverables.state} Deliverables list)"
      written = await self.run_written()
      if not written:
        report.failures.append(f"no deliverable: the plan's Deliverables list is {deliverables.state} and the run "
                               f"wrote no file in {self.intake.output_folder}")
      for found in written:
        await self.check_file(found, extension(found.path), [], report)
    report.failures = report.failures[:MAX_LINES]
    return report

  async def workbooks(self, deliverables: DeliverablesList) -> list[tuple[str, bytes]]:
    """The delivered workbooks, also those inside a delivered zip, in the gate's scope (the listed files, or the
    files the run wrote in the output folder): for the register coverage check."""
    if deliverables.state == "none":
      return []
    if deliverables.state == "listed":
      files = [f for f in [await self.resolve(item.path) for item in deliverables.items] if f is not None]
    else:
      files = await self.run_written()
    out = []
    for file in files:
      if file.size and file.path.lower().endswith((".xlsx", ".xlsm", ".zip")):
        out += workbooks_in(file.path, await read_bytes(self.session, file))
    return out

  async def check_file(self, file: OutputFile, fmt: str, members: list[str], report: GateReport) -> None:
    report.checked.append(file.path)
    if file.size == 0:
      report.failures.append(f"{file.path}: empty file")
      return
    data = await read_bytes(self.session, file)
    for problem in await self.check_bytes(file.path, fmt or extension(file.path), data, members, report):
      report.failures.append(f"{file.path}: {problem}")

  async def check_bytes(self, name: str, fmt: str, data: bytes, members: list[str],
                        report: GateReport) -> list[str]:
    """Problems with one file's contents, by format."""
    fmt = fmt.lower()
    try:
      if fmt in ("xlsx", "xlsm"):
        return await self.check_workbook(name, data, report)
      if fmt == "zip":
        return await self.check_zip(data, members, report)
      if fmt == "dxf":
        return await self.check_dxf(name, data)
      if fmt == "docx":
        return check_docx(data)
      if fmt == "pdf":
        return [] if data[:5] == b"%PDF-" else ["not a PDF file"]
      if fmt in TEXT_FORMATS:
        text = data.decode("utf-8", "replace")
        if fmt == "json":
          json.loads(text)
        return sentinel_lines(text.splitlines())
    except Exception as exc:  # pylint: disable=broad-except
      return [f"does not open as {fmt}: {type(exc).__name__}: {str(exc)[:150]}"]
    return []

  async def check_workbook(self, name: str, data: bytes, report: GateReport) -> list[str]:
    problems = []
    book = openpyxl.load_workbook(io.BytesIO(data), data_only=False)   # opens, or raises: not a workbook
    # 1. Error values, as saved and after recalculation.
    saved = error_cells(data)
    computed, engine = await recalculated_errors(self.session, data, self.intake.soffice,
                                                 self.settings.soffice_timeout_sec)
    report.engines.append(f"{posixpath.basename(name)}: {engine}")
    errors = list(dict.fromkeys(saved + computed))
    if errors:
      problems.append(f"error values ({engine} recalculation): {', '.join(errors[:10])}")
    # 2. Placeholders: sentinels and untouched template stubs.
    cells = [(sheet.title, c.coordinate, c.value) for sheet in book.worksheets for row in sheet.iter_rows()
             for c in row if isinstance(c.value, str)]
    hits = [f"{s}!{ref}" for s, ref, v in cells if SENTINEL.search(v) or SENTINEL_CASE.search(v)]
    if hits:
      problems.append(f"placeholder values (TBD, TODO, PLACEHOLDER or XXX) in {', '.join(hits[:10])}")
    stubs = self.template_stubs(book)
    if stubs:
      problems.append(f"template stub values left as they were in {', '.join(stubs[:10])}")
    return problems

  def template_stubs(self, book: Any) -> list[str]:
    """Cells still holding a template's stub text (a template: a task spreadsheet with a sheet of the same name,
    whose path says template, or the deliverable's own file name)."""
    found = []
    templates = self.memory.conn.execute(
        "SELECT t.location, t.rows FROM doc_tables t JOIN documents d ON d.id = t.document_id "
        "WHERE lower(d.kind) IN ('xlsx','xlsm') AND lower(d.path) LIKE '%templat%'").fetchall()
    for template in templates:
      sheet_name = template["location"][len("sheet "):] if template["location"].startswith("sheet ") else ""
      if sheet_name not in book.sheetnames:
        continue
      rows = json.loads(template["rows"] or "[]")
      sheet = book[sheet_name]
      for r, row in enumerate(rows, 1):
        for c, value in enumerate(row, 1):
          if isinstance(value, str) and STUB.match(value) and sheet.cell(row=r, column=c).value == value:
            found.append(f"{sheet_name}!{openpyxl.utils.get_column_letter(c)}{r}")
    return found

  async def check_zip(self, data: bytes, members: list[str], report: GateReport) -> list[str]:
    problems = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
      names = [n for n in archive.namelist() if not n.endswith("/")]
      if not names:
        return ["the zip is empty"]
      # 1. The listed members are there (matched by path ending, so a folder prefix in the zip is fine).
      for member in members:
        if not any(n == member or n.endswith("/" + member.lstrip("./")) or posixpath.basename(n) == member
                   for n in names):
          problems.append(f"member {member} is missing from the zip")
      # 2. Workbook and drawing members checked like loose files.
      for name in names:
        fmt = extension(name)
        if fmt in ("xlsx", "xlsm", "dxf"):
          problems += [f"member {name}: {p}" for p in
                       await self.check_bytes(name, fmt, archive.read(name), [], report)]
    return problems

  async def check_dxf(self, name: str, data: bytes) -> list[str]:
    if b"SECTION" not in data[:4096] and b"SECTION" not in data:
      return ["not a DXF drawing (no SECTION)"]
    return open_boundaries(data, await self.input_drawings())

  async def input_drawings(self) -> list[bytes]:
    """The task's own DXF files (read once), to know which polylines were closed before."""
    if "dxf" not in self._inputs:
      drawings = []
      root = self.session.workdir.rstrip("/") or "/"
      for doc in self.memory.conn.execute("SELECT path, size FROM documents WHERE lower(kind) = 'dxf'"):
        try:
          drawings.append(await copy_out(self.session, f"{root}/{doc['path']}", doc["size"],
                                         "/tmp/agent_work/gate_parts"))
        except Exception:  # pylint: disable=broad-except
          continue
      self._inputs["dxf"] = drawings
    return self._inputs["dxf"]


def check_docx(data: bytes) -> list[str]:
  import docx  # pylint: disable=import-outside-toplevel
  document = docx.Document(io.BytesIO(data))
  lines = [p.text for p in document.paragraphs]
  lines += [cell.text for table in document.tables for row in table.rows for cell in row.cells]
  return sentinel_lines(lines)


def sentinel_lines(lines: list[str]) -> list[str]:
  hits = [n for n, line in enumerate(lines, 1) if SENTINEL.search(line) or SENTINEL_CASE.search(line)]
  return [f"placeholder text (TBD, TODO, PLACEHOLDER or XXX) on lines {', '.join(map(str, hits[:10]))}"] if hits else []


def extension(path: str) -> str:
  return posixpath.splitext(path)[1].lower().lstrip(".")
