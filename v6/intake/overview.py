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

"""The file overview: one short line per file, from the documents table, for the fixed opening of every call, with
each document's headings (a table of contents), so the plan step knows what each file holds without opening it.
Also the templates' sheets and header rows, for the plan step's brief.

Decisions:
  - One line per file (path, type, pages, title, flags), then its headings: the distinct page headings in order, up
    to HEADINGS_PER_FILE, each cut to HEADING_CHARS. When that is over max_tokens, fewer headings per file are kept,
    then none; when even that is over, folders are summarised by their counts of files per type.
  - A template is a file whose path says "template"; its sheets and header rows come from intake's tables (row 1 of
    each sheet), its headings from its pages. No task-specific names.
"""

from __future__ import annotations

import json
import os

from ..memory.memory import Memory

CHARS_PER_TOKEN = 4
HEADINGS_PER_FILE = 12
HEADING_CHARS = 60


def file_list(memory: Memory) -> str:
  """The compact file list of the stages' fixed openings (V6_PLAN2, Dec 13): one line per file, its path, title and
  standing (rank with it, for a ranked document), no headings."""
  rows = memory.conn.execute("SELECT path, title, status, rank FROM documents ORDER BY path").fetchall()
  lines = [f"Task files ({len(rows)}): path | title | standing"]
  lines += [f"- {r['path']} | {' '.join(str(r['title'] or '').split())[:70]} | "
            f"{r['status'] or 'unknown'}{f' (rank {r[3]})' if r[3] else ''}" for r in rows]
  return "\n".join(lines)


def make_overview(memory: Memory, max_tokens: int, standing: bool = False) -> str:
  rows = memory.conn.execute("SELECT id, path, kind, pages, title, status, rank, intake_flag, extraction "
                             "FROM documents ORDER BY path").fetchall()
  headings = {r["id"]: document_headings(memory, r["id"], r["title"] or "") for r in rows}

  # 1. One line per file with its headings; fewer headings per file while it is too long.
  for per_file in (HEADINGS_PER_FILE, 6, 3, 0):
    lines = [f"Task files ({len(rows)}): path | type | pages | title | flags, then the file's headings"]
    for r in rows:
      # A document's standing; with standing (the plan step of V6_PLAN2), "unknown" too.
      precedence = f"{r['status']} (rank {r['rank']})" if r["rank"] else (
          r["status"] if r["status"] != "unknown" or standing else "")
      flags = [f for f in (precedence, r["intake_flag"] or "", "" if r["extraction"] == "ok" else r["extraction"][:60]) if f]
      lines.append(f"- {r['path']} | {r['kind']} | {r['pages'] or ''} | {(r['title'] or '')[:70]} | {'; '.join(flags)}")
      shown = headings[r["id"]][:per_file]
      if shown:
        more = len(headings[r["id"]]) - len(shown)
        lines.append("    headings: " + " · ".join(shown) + (f" · (+{more} more)" if more > 0 else ""))
    text = "\n".join(lines)
    if len(text) <= max_tokens * CHARS_PER_TOKEN:
      return text

  # 2. Too long: one line per folder, with its counts by type.
  folders: dict[str, dict[str, int]] = {}
  for r in rows:
    counts = folders.setdefault(os.path.dirname(r["path"]) or ".", {})
    counts[r["kind"]] = counts.get(r["kind"], 0) + 1
  lines = [f"Task files ({len(rows)}), by folder (search or list them for details):"]
  lines += [f"- {folder}/: " + ", ".join(f"{n} {k}" for k, n in sorted(c.items())) for folder, c in sorted(folders.items())]
  return "\n".join(lines)


def document_headings(memory: Memory, document_id: int, title: str) -> list[str]:
  """A document's distinct page headings, in page order, without its title, each cut short."""
  seen, out = {title.strip().lower(), ""}, []
  for (heading,) in memory.conn.execute("SELECT heading FROM pages WHERE document_id = ? ORDER BY id", (document_id,)):
    text = " ".join(str(heading or "").split())[:HEADING_CHARS]
    if text.lower() not in seen:
      seen.add(text.lower())
      out.append(text)
  return out


def templates_text(memory: Memory) -> str:
  """Each template's sheets with their header rows (workbooks) or headings (reports); "" when there is none."""
  lines = []
  for doc in memory.conn.execute("SELECT id, path, kind FROM documents WHERE lower(path) LIKE '%template%' "
                                 "ORDER BY path").fetchall():
    lines.append(f"- {doc['path']}")
    # 1. A workbook: each sheet's first row, from intake's tables.
    for table in memory.conn.execute("SELECT location, rows FROM doc_tables WHERE document_id = ? ORDER BY id",
                                     (doc["id"],)):
      rows = json.loads(table["rows"] or "[]")
      header = [str(c) for c in (rows[0] if rows else []) if c not in (None, "")]
      lines.append(f"    {table['location']}: {', '.join(header) or '(no header row)'}")
    # 2. A report template: its headings.
    if doc["kind"] in ("md", "docx", "txt"):
      lines.append("    headings: " + " · ".join(document_headings(memory, doc["id"], "")))
  return "\n".join(lines)
