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

"""The file overview: one short line per file, from the documents table, for the fixed opening of every call.

Decision: one line per file (path, type, pages, title, status flag); when that is over max_tokens, folders are
summarised by their counts of files per type instead, so the overview always fits.
"""

from __future__ import annotations

import os

from ..memory.memory import Memory

CHARS_PER_TOKEN = 4


def make_overview(memory: Memory, max_tokens: int) -> str:
  rows = memory.conn.execute("SELECT path, kind, pages, title, status, rank, intake_flag, extraction FROM documents "
                             "ORDER BY path").fetchall()

  # 1. One line per file.
  lines = [f"Task files ({len(rows)}): path | type | pages | title | flags"]
  for r in rows:
    precedence = f"{r['status']} (rank {r['rank']})" if r["rank"] else (r["status"] if r["status"] != "unknown" else "")
    flags = [f for f in (precedence, r["intake_flag"] or "", "" if r["extraction"] == "ok" else r["extraction"][:60]) if f]
    lines.append(f"- {r['path']} | {r['kind']} | {r['pages'] or ''} | {(r['title'] or '')[:70]} | {'; '.join(flags)}")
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
