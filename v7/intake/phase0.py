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
"""Phase 0: the Python base (PRD-V7S-03 §2, no model calls). v6's intake runs unchanged, then v7's additions.

Decisions:
  - v6's run_intake does the files: listing, converters, pages, tables, geometry, FTS, version flags. It is called as
    it is, so v6 stays untouched.
  - The additions need the bytes of PDFs and images again (v6 keeps no copy), so those files are copied out once more
    into one temporary folder, which is removed when this phase ends: no duplicate copies are left behind. Only the
    rendered PNGs stay, in <memory>/page_imgs/.
  - A file v6 could not read because it has no converter is marked "unsupported: <reason>" (it is listed in
    unparsed_files); images are not unsupported, they are rendered here.
  - The prose-in-cells detector only proposes candidates; Phase 1 triage confirms them.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from typing import Any

import pymupdf

from v6.intake.entities import IntakeSettings
from v6.intake.intake import copy_out, run_intake
from v6.intake.packages import list_packages
from v6.intake.task_folder import task_folder
from v6.memory.entities import ImageEntry
from v6.memory.memory import Memory

from ..entities import IntakeResult, PhaseTelemetry, V7Settings

IMAGE_KINDS = {"png", "jpg", "jpeg", "webp", "gif", "bmp", "tif", "tiff"}
SPREADSHEET_KINDS = {"xlsx", "xlsm", "xls", "csv"}
# Column headers that usually hold sentences (RFI logs, comment sheets, requirement lists).
PROSE_HEADER = re.compile(r"rfi|question|answer|response|repl(y|ies)|comment|remark|note|description|requirement|"
                          r"criteri|clarification|condition|narrative|issue|reason|explanation|scope|text|query", re.I)
SENTENCE = re.compile(r"[a-z]{2,}[.?!](\s|$)|\s(shall|must|should|will|is|are)\s", re.I)


async def run_phase0(session: Any, memory: Memory, settings: V7Settings) -> tuple[IntakeResult, PhaseTelemetry]:
  """v6 intake, then outlines, drawing sheets, pictures, prose-in-cells candidates, unsupported files and the
  task container's software. Gives back the folders found and the phase's telemetry."""
  started = time.monotonic()
  result = IntakeResult()
  parts: dict[str, float] = {}   # seconds per sub-step, for the telemetry

  # 1. v6's intake: every file listed, converted and indexed.
  root = session.workdir.rstrip("/") or "/"
  await run_intake(session, memory, root, IntakeSettings(time_limit_sec=settings.phase0_time_sec))
  parts["v6_intake"] = time.monotonic() - started
  result.task_folder = task_folder(memory, session.workdir)
  result.output_folder = f"{result.task_folder}/output"

  # 2. The additions that need the file bytes again, in one temporary folder removed at the end.
  folder = os.path.join(settings.memory_dir, "page_imgs")
  os.makedirs(folder, exist_ok=True)
  with tempfile.TemporaryDirectory() as scratch:
    for doc in memory.conn.execute("SELECT * FROM documents ORDER BY id").fetchall():
      kind = (doc["kind"] or "").lower()
      try:
        if kind == "pdf" and not str(doc["extraction"]).startswith(("failed", "not read")):
          step = time.monotonic()
          data = await copy_out(session, f"{root}/{doc['path']}", doc["size"], "/tmp/agent_work/intake_parts")
          add_time(parts, "pdf_copy_again", step)
          add_pdf_extras(memory, doc, data, folder, scratch, settings, parts)
        elif kind in IMAGE_KINDS:
          step = time.monotonic()
          data = await copy_out(session, f"{root}/{doc['path']}", doc["size"], "/tmp/agent_work/intake_parts")
          add_standalone_image(memory, doc, data, folder, settings)
          add_time(parts, "images", step)
        elif str(doc["extraction"]).startswith("not read: no converter"):
          # 3. No converter: unsupported, listed in unparsed_files, never a crash.
          set_extraction(memory, doc["id"], "unsupported: " + str(doc["extraction"])[len("not read: "):])
      except Exception as exc:  # pylint: disable=broad-except
        set_extraction(memory, doc["id"], f"{doc['extraction']}; pictures failed: {type(exc).__name__}: "
                       f"{str(exc)[:150]}")

  # 3b. XML files' text without tags, for the scan (the routing decides by its size).
  step = time.monotonic()
  await add_xml_text(session, memory, root)
  add_time(parts, "xml_text", step)

  # 4. Prose-in-cells candidates in spreadsheets.
  step = time.monotonic()
  detect_prose_in_cells(memory)
  add_time(parts, "prose_in_cells", step)

  # 5. The task container's software: Python packages, and whether LibreOffice is there.
  step = time.monotonic()
  result.soffice = await find_soffice(session)
  env = {"python": await list_packages(session), "soffice": result.soffice}
  with open(os.path.join(settings.memory_dir, "system_env.json"), "w", encoding="utf8") as f:
    json.dump(env, f, indent=1)
  try:
    await session.write_file(f"{settings.task_mem_dir}/system_env.json", json.dumps(env, indent=1))
  except Exception:  # pylint: disable=broad-except
    pass
  add_time(parts, "system_env", step)
  return result, PhaseTelemetry(phase="python_base", wall_sec=round(time.monotonic() - started, 1),
                                parts={k: round(v, 1) for k, v in parts.items()})


def add_time(parts: dict[str, float], name: str, since: float) -> None:
  parts[name] = parts.get(name, 0.0) + time.monotonic() - since


def add_pdf_extras(memory: Memory, doc: Any, data: bytes, folder: str, scratch: str, settings: V7Settings,
                   parts: dict[str, float] | None = None) -> None:
  """A PDF's outline, its drawing sheets, and PNGs of its scanned pages and drawing sheets."""
  path = os.path.join(scratch, f"d{doc['id']}.pdf")
  with open(path, "wb") as f:
    f.write(data)
  details = json.loads(doc["details"] or "{}")
  scanned = {int(r["location"][1:]) for r in memory.conn.execute(
      "SELECT location FROM pages WHERE document_id = ? AND scanned = 1", (doc["id"],)) if r["location"][1:].isdigit()}
  with pymupdf.open(path) as pdf:
    # 1. The outline (bookmarks), when the PDF has one.
    toc = pdf.get_toc()
    if toc:
      details["outline"] = [[level, title, page] for level, title, page in toc[:300]]

    # 2. Drawing sheets: many vector paths, whatever the page's text length (D-110; it was little text and many
    # paths). A file triage labels drawing_pdf has every page read as a drawing sheet later (vision.py).
    step = time.monotonic()
    drawings = []
    for number, page in enumerate(pdf, 1):
      if number in scanned:
        continue
      if len(page.get_drawings()) >= settings.drawing_min_paths:
        drawings.append(number)
    if drawings:
      details["drawing_pages"] = drawings
    if parts is not None:
      add_time(parts, "pdf_drawing_detection", step)
    step = time.monotonic()

    # 3. PNGs of scanned pages and drawing sheets, one images row each (note = its kind).
    for number in sorted(scanned | set(drawings)):
      png = os.path.join(folder, f"d{doc['id']}_p{number}.png")
      render_page(pdf[number - 1], png, settings)
      memory.add_image(ImageEntry(document_id=doc["id"], page=f"p{number}", path=png,
                                  note="scanned_page" if number in scanned else "drawing_pdf"))
    if parts is not None:
      add_time(parts, "pdf_render", step)
  with memory.conn:
    memory.conn.execute("UPDATE documents SET details = ? WHERE id = ?", (json.dumps(details), doc["id"]))


def render_page(page: Any, png: str, settings: V7Settings) -> None:
  """One page as a PNG at the settings' resolution, its longer side no more than max_image_side pixels."""
  zoom = min(settings.render_dpi / 72, settings.max_image_side / max(page.rect.width, page.rect.height))
  page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).save(png)


def add_standalone_image(memory: Memory, doc: Any, data: bytes, folder: str, settings: V7Settings) -> None:
  """A standalone image as a PNG (scaled down to max_image_side); icons and thumbnails are skipped."""
  # 1. Tiny files and tiny pictures are decoration.
  if len(data) < settings.min_image_bytes:
    set_extraction(memory, doc["id"], "ok (image skipped: icon-sized file)")
    return
  with pymupdf.open(stream=data, filetype=doc["kind"]) as picture:
    page = picture[0]
    width, height = page.rect.width, page.rect.height
    if min(width, height) < settings.min_image_px:
      set_extraction(memory, doc["id"], "ok (image skipped: icon-sized picture)")
      return
    # 2. The PNG, and its images row.
    png = os.path.join(folder, f"d{doc['id']}.png")
    zoom = min(1.0, settings.max_image_side / max(width, height))
    page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).save(png)
  memory.add_image(ImageEntry(document_id=doc["id"], page="", path=png, note="standalone_image"))
  set_extraction(memory, doc["id"], "ok (image)")


async def add_xml_text(session: Any, memory: Memory, root: str, part_chars: int = 4000) -> None:
  """Each XML file's text with the tags taken out, in reading order (an element's text, its children, then their
  trailing text), stored in xml_text in parts of about part_chars characters. A file that will not parse has its tags
  removed by pattern instead."""
  done = {r[0] for r in memory.conn.execute("SELECT DISTINCT document_id FROM xml_text")}
  for doc in memory.conn.execute("SELECT id, path, size FROM documents WHERE lower(kind) = 'xml'").fetchall():
    if doc["id"] in done:
      continue
    try:
      raw = (await copy_out(session, f"{root}/{doc['path']}", doc["size"], "/tmp/agent_work/intake_parts")
             ).decode("utf-8", "replace")
      lines = xml_text_lines(raw)
    except Exception:  # pylint: disable=broad-except
      continue   # the file stays indexed as v6 read it; it is just not scanned
    parts, current = [], ""
    for line in lines:
      if current and len(current) + len(line) > part_chars:
        parts.append(current)
        current = ""
      current += line + "\n"
    if current:
      parts.append(current)
    with memory.conn:
      for number, text in enumerate(parts, 1):
        memory.conn.execute("INSERT INTO xml_text (document_id, part, text) VALUES (?,?,?)", (doc["id"], number, text))


def xml_text_lines(raw: str) -> list[str]:
  """An XML document's text in reading order, one line per text piece, without tags."""
  import xml.etree.ElementTree as ElementTree  # pylint: disable=import-outside-toplevel
  try:
    top = ElementTree.fromstring(raw)
  except ElementTree.ParseError:
    return [line for line in (" ".join(t.split()) for t in re.split(r"<[^>]+>", raw)) if line]
  lines: list[str] = []

  def walk(element: Any) -> None:
    for piece in (element.text,):
      if piece and piece.strip():
        lines.append(" ".join(piece.split()))
    for child in element:
      walk(child)
      if child.tail and child.tail.strip():
        lines.append(" ".join(child.tail.split()))
  walk(top)
  return lines


def detect_prose_in_cells(memory: Memory) -> None:
  """Marks spreadsheet columns that hold sentences as candidates (documents.details.prose_candidates)."""
  rows = memory.conn.execute(
      "SELECT t.id, t.document_id, t.location, t.title, t.rows, t.formulas, d.details FROM doc_tables t "
      "JOIN documents d ON d.id = t.document_id WHERE lower(d.kind) IN ('xlsx','xlsm','xls','csv')").fetchall()
  found: dict[int, list[dict[str, Any]]] = {}
  for table in rows:
    cells = json.loads(table["rows"] or "[]")
    formulas = json.loads(table["formulas"] or "null") or []
    for header_row, columns in prose_columns(cells, formulas):
      found.setdefault(table["document_id"], []).append(
          {"sheet": sheet_name(table["location"]), "table_id": table["id"], "header_row": header_row,
           "columns": columns})
  with memory.conn:
    for doc_id, candidates in found.items():
      details = json.loads(memory.conn.execute("SELECT details FROM documents WHERE id = ?",
                                               (doc_id,)).fetchone()[0] or "{}")
      details["prose_candidates"] = candidates
      memory.conn.execute("UPDATE documents SET details = ? WHERE id = ?", (json.dumps(details), doc_id))


def prose_columns(cells: list[list[Any]], formulas: list[list[str]]) -> list[tuple[int, list[str]]]:
  """[(header row index, [column headers])] for the columns of one table that hold sentences."""
  # 1. The header row: the first of the first 10 rows that is mostly text.
  header_row = next((n for n, row in enumerate(cells[:10])
                     if sum(isinstance(c, str) and c.strip() != "" for c in row) >= max(2, len(row) // 2)), None)
  if header_row is None:
    return []
  header = [str(c or "").strip() for c in cells[header_row]]
  picked = []
  for col, name in enumerate(header):
    # 2. The column's values below the header, leaving out formula cells.
    values = [row[col] for n, row in enumerate(cells[header_row + 1:], header_row + 1)
              if col < len(row) and row[col] not in (None, "") and not formula_at(formulas, n, col)]
    if not values:
      continue
    texts = [v for v in values if isinstance(v, str) and not number_like(v)]
    if len(texts) < max(1, len(values) // 2):
      continue   # mostly numbers: a data column
    avg = sum(len(t) for t in texts) / len(texts)
    sentences = sum(bool(SENTENCE.search(t)) for t in texts) / len(texts)
    # 3. A prose header with real text in it, or long sentence-like text under any header.
    if (PROSE_HEADER.search(name) and avg >= 15) or (avg >= 40 and sentences >= 0.3):
      picked.append(name or f"column {col + 1}")
  return [(header_row, picked)] if picked else []


def formula_at(formulas: list[list[str]], row: int, col: int) -> bool:
  return row < len(formulas) and col < len(formulas[row]) and bool(formulas[row][col])


def number_like(text: str) -> bool:
  return bool(re.fullmatch(r"[\s$€£%+\-.,0-9()]*", text))


def sheet_name(location: str) -> str:
  return location[len("sheet "):] if location.startswith("sheet ") else location


def set_extraction(memory: Memory, doc_id: int, text: str) -> None:
  with memory.conn:
    memory.conn.execute("UPDATE documents SET extraction = ? WHERE id = ?", (text, doc_id))


async def find_soffice(session: Any) -> str:
  """LibreOffice's path in the task container, or "" when it is not installed."""
  try:
    result = await session.exec("command -v soffice || command -v libreoffice || true", timeout_sec=30)
  except Exception:  # pylint: disable=broad-except
    return ""
  return (str(result.get("output") or "").strip().splitlines() or [""])[0]

