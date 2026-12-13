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
formula is required, a required row missing (rows keyed by their first columns), a file that will not open, a zip
member in a subfolder or missing.

Decisions:
  - Column names are compared ignoring case, spaces, "_" and "-", as graders commonly do.
  - A zip's member is checked against the output spec of the same name, when the model recorded one; otherwise
    against the zip's own sheets, sections or columns, read as it will be handed in (output_files.py: beside the zip,
    or inside it). On Dec 11 the deliverable was recorded as one zip and its workbook was never checked (run18 fix 3).
  - App outputs and the final message are not checked in this build (app tools are not built yet).
  - Document precedence must be settled: check fails while no document is marked governing and no precedence_none
    decision is recorded.
  - Records behind the outputs: when a deliverable part is a register (its name says so), check fails while no
    requirement is recorded; when one is a findings list, while no finding is recorded. The build writes these from
    the records, so an empty memory means an empty or made-up register.
  - Adoption (PRD-11 item 17, D-42): requirements from a document not marked governing that name no adopting clause
    in cites are listed as a note.
  - Numbers (D-36): requirements flagged "number differs from page" (a number in the quote that isn't in the
    page's words) are listed as a note, with the quote and the page's words, for the review to check.
  - Citations (PRD-11 items 13, 14): using the reference records, cited clauses with no record of their own (with
    the file to record them from), and cited names not resolved yet, are listed as notes.
  - The register, when the spec names one: its file and sheet are there with the spec's columns, and every row has
    a document and one clause (no range). Coverage notes too, which are reported but do not stop finish: calculations
    and decisions that name no requirement they apply, and governing documents no requirement was recorded from.
  - Percentages as the spec names them: a field named *_pct (or "percent") holds a percentage (9.5 for 9.5 %). When
    every such value in a sheet is below 1 (0.095, 0.045, ...), they were written as fractions, and check says so,
    unless the template formats those cells as percentages (then a fraction is right). The template is read first;
    the field names are the spec's (the Dec 8 run wrote every markup as a fraction).
  - A section counts as present only as a heading (a Markdown heading, a Word heading style, or a line that is just
    the section's name) with content under it before the next heading of the same or a higher level; a mention of
    the word elsewhere does not count. Heading wording varies, so the heading need only contain the name.
  - The estimate (PRD-15, with V6_ESTIMATE on): its roll-ups, rate sources and recommendations (estimate_check.py).
  - Formula cells the engine can't evaluate are listed as notes (formula_values.py, run18 fix 2).
  - The findings list (run18 fix 1): a row with an empty cell is a problem when its column is one the findings writer
    fills from the finding record (the record lacks it); a column the writer can't fill is a note.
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
from .estimate_check import estimate_problems
from ..memory.memory import Memory
from ..memory.requirement_rules import LIST, RANGE
from ..memory.source_text import NUMBER_DIFFERS
from .entities import CheckProblem, CheckReport, DeliverableSpec, OutputFile, OutputSpec, RegisterSpec, SheetSpec
from .formula_values import formula_problems
from .output_files import output_files


def same_name(name: str) -> str:
  """A column name for comparing: lower case, without spaces, "_" or "-"."""
  return re.sub(r"[\s_\-]+", "", str(name or "")).lower()


async def check(spec: DeliverableSpec, session: Any, memory: Memory) -> CheckReport:
  """The problems found (empty when all is right); each deliverable's status in memory is updated."""
  report = CheckReport()
  if not memory.precedence_settled():
    report.problems.append(CheckProblem("document precedence", "precedence not set",
                                        "no document is marked governing (record kind=precedence), and no "
                                        "precedence_none decision is recorded"))
  report.problems += missing_records(spec, memory)
  register = next((o.register for o in spec.outputs if o.register is not None), None)
  if register is not None:
    report.problems += await register_problems(register, session)
    report.problems += coverage_notes(memory)
  report.problems += await formula_problems(spec, session)   # notes: cells the formula engine can't evaluate
  findings = next((o.findings for o in spec.outputs if o.findings is not None), None)
  if findings is not None:
    report.problems += findings_problems(findings, memory)
  report.problems += cited_notes(memory)
  report.problems += adoption_notes(memory)
  report.problems += flagged_notes(memory)
  if getattr(memory, "estimate", False):
    report.problems += estimate_problems(memory)
  by_name = {posixpath.basename(o.name): o for o in spec.outputs}
  members = [f for f in await output_files(spec, session) if f.member]
  for output in spec.outputs:
    if output.format in ("app", "final message"):
      continue
    # 1. The file, copied here.
    try:
      data = await session.read_file(output.name)
    except Exception as exc:  # pylint: disable=broad-except
      problems = [CheckProblem(output.name, "missing file", f"not found ({type(exc).__name__})")]
    else:
      # 2. Its content, by format; a zip's members against the zip's own sheets, sections or columns too.
      problems = check_bytes(output, data, by_name)
      if output.format == "zip":
        problems += member_problems(output, members, by_name)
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


def findings_problems(findings: Any, memory: Memory) -> list[CheckProblem]:
  """The findings rows code would write, cell by cell: an empty cell of a column the writer fills is a problem (the
  finding record lacks it); a column it can't fill is a note."""
  from .findings import FIELDS, findings_rows   # pylint: disable=import-outside-toplevel  (findings writes, check reads)
  from .register import cells                   # pylint: disable=import-outside-toplevel
  problems, unknown = [], []
  known = {name for names in FIELDS.values() for name in names}
  for row in findings_rows(memory):
    empty = [c for c, v in zip(findings.columns, cells(findings.columns, row, FIELDS)) if not str(v).strip()]
    filled_by_writer = [c for c in empty if same_name(c) in known]
    unknown += [c for c in empty if same_name(c) not in known and c not in unknown]
    if filled_by_writer:
      problems.append(CheckProblem("findings", "findings row incomplete", f"{row['id']}: empty {', '.join(filled_by_writer)} "
                                   "(update the finding record: correction is what it should be; each source needs "
                                   "its page and clause)"))
  if unknown:
    problems.append(CheckProblem("findings", "findings column not filled", f"the findings writer fills no column named "
                                 f"{', '.join(unknown)}", blocking=False))
  return problems


def member_problems(output: OutputSpec, members: list[OutputFile], by_name: dict[str, OutputSpec]) -> list[CheckProblem]:
  """The zip's members with no spec of their own, checked against the zip's sheets, sections or columns."""
  problems = []
  for file in members:
    if file.spec.name != output.name or not file.data:
      continue
    if file.spec.sheets or file.spec.sections or file.spec.columns:
      inner = OutputSpec(**{**file.spec.__dict__, "name": f"{output.name}!{file.member}"})
      problems += check_bytes(inner, file.data, by_name)
  return problems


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

    # 4. Percentages written as fractions.
    problem = fractions_for_percentages(output, sheet_spec, sheet, header)
    if problem:
      problems.append(problem)

    # 5. Required rows: each key's values in the sheet's first columns, in some data row.
    present = {tuple(str(v).strip() if v is not None else "" for v in row[:width])
               for width in {len(k) for k in sheet_spec.rows}
               for row in sheet.iter_rows(min_row=2, values_only=True)}
    missing = [k for k in sheet_spec.rows if tuple(str(v).strip() for v in k) not in present]
    if missing:
      problems.append(CheckProblem(output.name, "missing row", f"{sheet_spec.name}: {len(missing)} required rows "
                                   f"missing, e.g. {', '.join('/'.join(k) for k in missing[:5])}"))
  return problems


async def register_problems(register: RegisterSpec, session: Any) -> list[CheckProblem]:
  """The register's format: its file and sheet, the spec's columns, a document and one clause on every row."""
  # 1. Its rows, from the CSV or the workbook's sheet.
  try:
    data = await session.read_file(register.file)
  except Exception:  # pylint: disable=broad-except
    return [CheckProblem(register.file, "register format", "the register's file is not there")]
  if register.file.lower().endswith(".csv"):
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig", "replace"))))
  else:
    import openpyxl  # pylint: disable=import-outside-toplevel
    book = openpyxl.load_workbook(io.BytesIO(data), read_only=True)
    sheet = register.sheet or book.sheetnames[0]
    if sheet not in book.sheetnames:
      return [CheckProblem(register.file, "register format", f"no sheet {sheet}")]
    rows = [list(r) for r in book[sheet].iter_rows(values_only=True)]

  # 2. The columns, then each row's document and clause.
  header = [same_name(h) for h in (rows[0] if rows else [])]
  problems = [CheckProblem(register.file, "register format", f"missing column {c}")
              for c in register.columns if same_name(c) not in header]
  def column(*names: str) -> int | None:
    return next((n for n, h in enumerate(header) if h in names), None)
  document, clause = column("document", "doc", "documentrevision", "standard"), column("clause", "section", "paragraph")
  def cell(row: list[Any], n: int | None) -> str:
    return "" if n is None or n >= len(row) or row[n] is None else str(row[n]).strip()
  for number, row in enumerate(rows[1:], 2):
    if document is not None and not cell(row, document):
      problems.append(CheckProblem(register.file, "register format", f"row {number} has no document"))
    text = cell(row, clause)
    if clause is not None and (not text or RANGE.search(text) or LIST.search(text)):
      problems.append(CheckProblem(register.file, "register format", f"row {number}: clause {text!r} is not one clause"))
  return problems[:20]


def plain(text: object) -> str:
  """Letters and digits only, lower case: for matching document names and clause numbers loosely."""
  return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


def clause_key(clause: object) -> str:
  return plain(re.sub(r"(?i)\b(section|clause|table|figure|para(graph)?)\b", "", str(clause or "")))


def cited_notes(memory: Memory) -> list[CheckProblem]:
  """The citation chain (PRD-11 items 13 and 14), using the reference records the model resolved: each cited clause
  whose file is known but which has no record of its own (with the file to record it from), and each cited name not
  resolved yet. Names resolved as not provided are left out: they are references, not findings (D-40)."""
  # 1. The references (cited name -> file), and the clauses recorded from each file.
  references = {plain(f.get("name")): f for f in (json.loads(r[0] or "{}") for r in memory.conn.execute(
      "SELECT fields FROM records WHERE kind = 'reference' AND current = 1"))}
  recorded = {(r[0], clause_key(r[1])) for r in memory.conn.execute(
      "SELECT source_document, clause FROM records WHERE kind = 'requirement' AND current = 1")}

  # 2. Each cite of each current requirement.
  unrecorded, unresolved = [], []
  for record_id, fields in memory.conn.execute("SELECT id, fields FROM records WHERE kind = 'requirement' "
                                               "AND current = 1 ORDER BY row"):
    for cite in json.loads(fields or "{}").get("cites") or []:
      name = str(cite.get("document") or "").strip()
      reference = references.get(plain(name))
      if not name:
        continue
      if reference is None:
        unresolved.append(name)
      elif reference.get("status") == "provided" and cite.get("clause") and not any(
          path == reference.get("document") or path.endswith("/" + str(reference.get("document"))) or
          str(reference.get("document")).endswith("/" + str(path))
          for path, clause in recorded if clause == clause_key(cite.get("clause"))):
        unrecorded.append(f"{name} {cite.get('clause')} -> record it from {reference.get('document')} "
                          f"(cited by {record_id})")
  notes = []
  if unrecorded:
    notes.append(CheckProblem("memory", "cited clause not recorded", f"{len(unrecorded)} cited clauses have no record "
                              f"of their own: {'; '.join(unrecorded[:15])}", blocking=False))
  if unresolved:
    notes.append(CheckProblem("memory", "cited name not resolved yet", f"{len(set(unresolved))} cited names are not "
                              f"resolved to task files yet (code resolves them after the next call): "
                              f"{', '.join(sorted(set(unresolved))[:15])}", blocking=False))
  return notes


def flagged_notes(memory: Memory) -> list[CheckProblem]:
  """Requirements kept with the flag "number differs from page" (D-36): a number in the model's quote isn't in the
  page's words stored as source_text. The model and the review check each against its page."""
  flagged = memory.conn.execute(
      "SELECT id, json_extract(fields, '$.quote'), json_extract(fields, '$.source_text') FROM records "
      "WHERE kind = 'requirement' AND current = 1 AND json_extract(fields, '$.flag') = ? ORDER BY row",
      (NUMBER_DIFFERS,)).fetchall()
  if not flagged:
    return []
  shown = "; ".join(f'{i} (quote "{q[:80]}"; page "{s[:80]}")' for i, q, s in flagged[:10])
  return [CheckProblem("memory", NUMBER_DIFFERS, f"{len(flagged)} requirements have a number in their quote that "
                       f"isn't in the page's words; check each against its page and correct the record where it is "
                       f"wrong: {shown}", blocking=False)]


def adoption_notes(memory: Memory) -> list[CheckProblem]:
  """Requirements from a document not marked governing whose cites name no adopting clause (PRD-11 item 17): a
  reference document's value is a requirement only when a governing clause or the instruction adopts it. Superseded
  documents are left to precedence (their requirements are already kept out of the register)."""
  unadopted = [r[0] for r in memory.conn.execute(
      "SELECT r.id FROM records r LEFT JOIN documents d ON d.path = r.source_document OR d.path LIKE '%/' || "
      "r.source_document WHERE r.kind = 'requirement' AND r.current = 1 "
      "AND COALESCE(d.status, '') NOT IN ('governing', 'superseded') "
      "AND COALESCE(json_array_length(json_extract(r.fields, '$.cites')), 0) = 0 GROUP BY r.id ORDER BY r.row")]
  if not unadopted:
    return []
  return [CheckProblem("memory", "requirement adopted by nothing", f"{len(unadopted)} requirements come from documents "
                       f"not marked governing and name no adopting clause in cites (name it, or record the value as a "
                       f"fact): {', '.join(unadopted[:10])}", blocking=False)]


def coverage_notes(memory: Memory) -> list[CheckProblem]:
  """What may be applied but not registered: results naming no requirement, and governing documents with none."""
  notes = []
  # 1. Calculations and decisions that name no requirement they apply.
  bare = [r[0] for r in memory.conn.execute(
      "SELECT id FROM records WHERE kind IN ('calculation', 'decision') AND current = 1 "
      "AND COALESCE(json_array_length(json_extract(fields, '$.requirements')), 0) = 0 ORDER BY row")]
  if bare:
    notes.append(CheckProblem("memory", "applies no requirement", f"{len(bare)} calculations or decisions name no "
                              f"requirement id they apply: {', '.join(bare[:10])}", blocking=False))

  # 2. Governing documents with no requirement recorded from them.
  quiet = [r[0] for r in memory.conn.execute(
      "SELECT path FROM documents d WHERE status IN ('governing', 'current') AND NOT EXISTS (SELECT 1 FROM records r "
      "WHERE r.kind = 'requirement' AND r.current = 1 AND (r.source_document = d.path OR d.path LIKE '%/' || "
      "r.source_document)) ORDER BY path")]
  if quiet:
    notes.append(CheckProblem("memory", "governing document without requirements", f"{len(quiet)} governing documents "
                              f"have no requirement recorded from them: {', '.join(quiet[:10])}", blocking=False))
  return notes


def is_percent_name(name: object) -> bool:
  text = str(name or "").strip().lower()
  return text.endswith("_pct") or text.endswith(" pct") or "percent" in text


def fractions_for_percentages(output: OutputSpec, sheet_spec: SheetSpec, sheet: Any,
                              header: list[Any]) -> CheckProblem | None:
  """A problem when every *_pct value in the sheet is a number below 1 (columns named *_pct, or rows keyed *_pct
  in the first column with the value in the second), unless the template formats those cells as percentages."""
  # 1. The values: by column name, and by row key (a parameter/value sheet).
  allowed = {same_name(c) for c in sheet_spec.percent_formats}
  found: list[tuple[str, float]] = []
  rows = list(sheet.iter_rows(min_row=2, values_only=True))
  for n, name in enumerate(header):
    if is_percent_name(name) and same_name(name) not in allowed:
      found += [(str(name), r[n]) for r in rows if n < len(r) and isinstance(r[n], (int, float))]
  value_column = str(header[1]) if len(header) > 1 else ""
  if same_name(value_column) not in allowed:
    found += [(str(r[0]), r[1]) for r in rows if len(r) > 1 and is_percent_name(r[0]) and isinstance(r[1], (int, float))]

  # 2. All below 1 (and not all zero): written as fractions.
  values = [abs(v) for _, v in found if not isinstance(v, bool)]
  if not values or max(values) >= 1 or max(values) == 0:
    return None
  name, value = found[0]
  return CheckProblem(output.name, "percentage as a fraction",
                      f"{sheet_spec.name}: every *_pct value is below 1 (e.g. {name} {value}); write a percentage "
                      f"as the number of percent ({value * 100:g} for {value}), as the template and the field names show")


def check_csv(output: OutputSpec, data: bytes) -> list[CheckProblem]:
  header = next(csv.reader(io.StringIO(data.decode("utf-8-sig", "replace"))), [])
  present = {same_name(h) for h in header}
  return [CheckProblem(output.name, "missing column", c) for c in output.columns if same_name(c) not in present]


MARKDOWN_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
REGISTER, FINDINGS = "register", "finding"


def missing_records(spec: DeliverableSpec, memory: Memory) -> list[CheckProblem]:
  """A register with no requirement recorded, or a findings list with no finding recorded."""
  # 1. The names of every part: files, sheets, sections, members.
  names = []
  for output in spec.outputs:
    names += [posixpath.basename(output.name), *[s.name for s in output.sheets], *output.sections, *output.members]
  wanted = " ".join(names).lower()

  # 2. The records behind them.
  def count(kind: str) -> int:
    return memory.conn.execute("SELECT COUNT(*) FROM records WHERE kind = ? AND current = 1", (kind,)).fetchone()[0]
  problems = []
  if REGISTER in wanted and count("requirement") == 0:
    problems.append(CheckProblem("memory", "register not recorded", "the task asks for a register, and no requirement "
                                 "is recorded: record them (record kind=requirement); code writes the register from them"))
  if FINDINGS in wanted and count("finding") == 0:
    problems.append(CheckProblem("memory", "findings not recorded", "the task asks for findings, and no finding is "
                                 "recorded: record them (record kind=finding); code writes the list from them"))
  return problems


def check_sections(output: OutputSpec, text: str) -> list[CheckProblem]:
  """Each required section as a heading with content under it (Markdown headings, or a line that is the name)."""
  lines = []
  for line in text.splitlines():
    heading = MARKDOWN_HEADING.match(line)
    lines.append((len(heading.group(1)), heading.group(2)) if heading else (0, line))
  return sections_missing(output, lines)


def check_docx(output: OutputSpec, data: bytes) -> list[CheckProblem]:
  """As check_sections, with Word's heading styles ("Heading 2" is level 2; "Title" is level 1) as headings."""
  import docx  # pylint: disable=import-outside-toplevel
  lines = []
  for paragraph in docx.Document(io.BytesIO(data)).paragraphs:
    style = paragraph.style.name if paragraph.style is not None else ""
    level = re.search(r"Heading\s*(\d)", style)
    lines.append((int(level.group(1)), paragraph.text) if level else (1 if style == "Title" else 0, paragraph.text))
  return sections_missing(output, lines)


def sections_missing(output: OutputSpec, lines: list[tuple[int, str]]) -> list[CheckProblem]:
  """The required sections not found as a heading with content under it. lines: (heading level, text), level 0 for
  body text; a body line that is just a section's name (numbering and a colon allowed) counts as a level-1 heading."""
  def bare(text: str) -> str:
    return re.sub(r"^[\d.\s]+|[:\s]+$", "", text).strip().lower()
  names = {s.lower() for s in output.sections}
  lines = [(1, text) if level == 0 and bare(text) in names else (level, text) for level, text in lines]

  problems = []
  for section in output.sections:
    found = False
    for n, (level, text) in enumerate(lines):
      if level == 0 or section.lower() not in text.lower():
        continue
      # Content under it: a non-empty line before the next heading of the same or a higher level.
      for next_level, next_text in lines[n + 1:]:
        if next_level and next_level <= level:
          break
        if next_text.strip() and not next_level:
          found = True
          break
      if found:
        break
    if not found:
      problems.append(CheckProblem(output.name, "missing section", f"{section} (no heading with content under it)"))
  return problems
