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

"""The `read` tool: part of a file.

Decisions:
  - A task file intake extracted is read from working memory (pages by number, a sheet's cells), never by printing
    the raw file; a page range is required for long documents, so whole documents are not printed by accident.
  - Any other file (a script, an output, a saved result in artifacts/) is read by lines: artifacts from the memory
    folder here, the rest from the task's container through the session.
"""

from __future__ import annotations

import os
import re
from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec

SPEC = ToolSpec(name="read", description="Read part of a file: pages of a document, cells of a sheet, or lines of "
                "any file (scripts, outputs, saved results).",
                fields={"path": ("string", "the file"), "pages": ("string", "e.g. 3-5"),
                        "cells": ("string", "e.g. Rates!A1:F40"), "lines": ("string", "e.g. 100-180")},
                required=["path"])
MAX_PAGES = 5           # pages per read
PLAN_MAX_PAGES = 2      # pages per read in the plan step, which does not read documents in depth
DEFAULT_LINES = 200     # lines per read when none are asked for


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  path = str(args["path"])
  key = f"read {path}"
  # 1. A task file in memory: pages or cells.
  relative = path[len(ctx.task_root.rstrip("/")) + 1:] if path.startswith(ctx.task_root.rstrip("/") + "/") else path
  document = ctx.memory.conn.execute("SELECT id, pages, kind FROM documents WHERE path = ?", (relative,)).fetchone()
  if document and not args.get("lines"):
    if args.get("cells"):
      return ToolOutput(text=read_cells(ctx, document["id"], str(args["cells"])), error_key=key)
    return ToolOutput(text=read_pages(ctx, document["id"], str(args.get("pages") or "1")), error_key=key)

  # 2. Any other file, by lines.
  if path.startswith(ctx.workspace):
    with open(path, encoding="utf8", errors="replace") as f:
      text = f.read()
  else:
    text = (await ctx.session.read_file(path)).decode("utf-8", "replace")
  lines = text.splitlines()
  first, last = span(str(args.get("lines") or f"1-{DEFAULT_LINES}"), len(lines))
  body = "\n".join(f"{n}: {lines[n - 1]}" for n in range(first, last + 1))
  return ToolOutput(text=f"{path} lines {first}-{last} of {len(lines)}\n{body}", error_key=key)


def span(text: str, total: int) -> tuple[int, int]:
  """A "a-b" or "a" range, within 1..total."""
  first, _, last = text.partition("-")
  first_n = max(1, int(first or 1))
  return first_n, min(total, int(last or first_n)) if total else first_n - 1


def read_pages(ctx: ToolContext, document_id: int, pages: str) -> str:
  """The pages asked for (at most MAX_PAGES), each under its location, in document order. Pages may be one range
  ("3-5") or a list of pages and ranges ("32,49-53,56-57"; five lists failed on Dec 9): the first MAX_PAGES are read,
  and the rest are named so the model can ask for them next."""
  rows = ctx.memory.conn.execute("SELECT location, heading, text FROM pages WHERE document_id = ? ORDER BY id",
                                 (document_id,)).fetchall()
  # 1. The page numbers asked for, in order, without repeats.
  wanted: list[int] = []
  for part in str(pages).split(","):
    if part.strip():
      first, last = span(part.strip(), len(rows))
      wanted += [n for n in range(first, last + 1) if n not in wanted]
  cap = PLAN_MAX_PAGES if ctx.mode == "plan" else MAX_PAGES
  chosen, rest = wanted[:cap], wanted[cap:]

  # 2. Those pages, and a note of the rest.
  parts = [f"--- {rows[n - 1]['location']} ({rows[n - 1]['heading']})\n{rows[n - 1]['text']}" for n in chosen]
  shown = (f"pages {chosen[0]}-{chosen[-1]}" if chosen == list(range(chosen[0], chosen[-1] + 1)) else
           "pages " + ",".join(map(str, chosen))) if chosen else "no pages"
  note = f"\n[not read yet: pages {','.join(map(str, rest))}]" if rest else ""
  return f"{shown} of {len(rows)}\n" + "\n".join(parts) + note


def read_cells(ctx: ToolContext, document_id: int, cells: str) -> str:
  """A sheet's cells in an A1 range ("Sheet!A1:F40"), from the extracted table."""
  sheet, _, cell_range = cells.rpartition("!")
  row = ctx.memory.conn.execute("SELECT rows FROM doc_tables WHERE document_id = ? AND location = ?",
                                (document_id, f"sheet {sheet}")).fetchone()
  if not row:
    raise KeyError(f"no sheet {sheet!r} in this workbook")
  import json  # pylint: disable=import-outside-toplevel
  table = json.loads(row["rows"])
  (c0, r0), (c1, r1) = [a1(part) for part in (cell_range or "A1:Z200").split(":")]
  lines = []
  for r in range(r0, min(r1, len(table)) + 1):
    cells_row = table[r - 1][c0 - 1:c1]
    lines.append(f"{r}: " + " | ".join("" if c is None else str(c) for c in cells_row))
  return f"{sheet}!{cell_range}\n" + "\n".join(lines)


def a1(ref: str) -> tuple[int, int]:
  """An A1 reference as (column, row), 1-based."""
  match = re.fullmatch(r"([A-Za-z]+)(\d+)", ref.strip())
  if not match:
    raise ValueError(f"not a cell reference: {ref}")
  column = 0
  for letter in match.group(1).upper():
    column = column * 26 + ord(letter) - 64
  return column, int(match.group(2))
