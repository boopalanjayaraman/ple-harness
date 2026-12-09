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

"""Cited names resolved to task files by the model, in one pass (PRD-11 item 13, D-39): the second phase of citation
collection. Requirements name what they cite in `cites` as the text writes it; this step maps each new name to the
closest task file, or "not provided", and stores the answer as a reference record.

Decisions:
  - Only names in requirements' cites are resolved, never every mention in the documents.
  - One model call per batch of new names, with no tools: the names (each with a clause that cites it, for context)
    and the task's file list (path, title, revision, first headings). The answer is a JSON list.
  - Code checks every answer: a file must be one of the listed paths (an unknown path, or a name left out of the
    answer, is stored as "not provided" with the reason), so a reference always points at a real file or at nothing.
  - A name is sent once per run; matching of names ignores case, spacing and punctuation.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ..intake.overview import document_headings
from ..memory.entities import Reference
from ..memory.memory import Memory

MAX_NAMES = 60       # names per call
HEADINGS = 3         # headings per file in the list

INSTRUCTIONS = """You map document names, as engineering documents cite them, to the files of a task.
For each cited name, choose the one file from the list that is that document (the same standard, code, specification,
report or letter, whatever its file name), or answer "not provided" when no file is it. A different revision or
edition of the same document still counts as that document. Never choose a file only because it is on a related
subject.
Answer with a JSON list and nothing else: [{"name": the cited name exactly as given, "file": the file's path exactly
as listed, or "not provided", "reason": a few words}]."""


def same(name: object) -> str:
  """A name for comparing: letters and digits only, lower case."""
  return re.sub(r"[^a-z0-9]+", "", str(name or "").lower())


def pending_names(memory: Memory) -> list[tuple[str, str]]:
  """Each cited name no reference record resolves yet, with one citing clause as context: (name, context)."""
  resolved = {same(json.loads(f or "{}").get("name")) for (f,) in memory.conn.execute(
      "SELECT fields FROM records WHERE kind = 'reference' AND current = 1")}
  found: dict[str, tuple[str, str]] = {}
  for record_id, fields in memory.conn.execute("SELECT id, fields FROM records WHERE kind = 'requirement' "
                                               "AND current = 1 ORDER BY row"):
    data = json.loads(fields or "{}")
    for cite in data.get("cites") or []:
      name = str(cite.get("document") or "").strip()
      if name and same(name) not in resolved and same(name) not in found:
        found[same(name)] = (name, f"{record_id} cites {name} {cite.get('clause', '')}: {str(data.get('rule', ''))[:120]}")
  return list(found.values())


def file_list(memory: Memory) -> str:
  """The task's files as the model sees them: path | title | revision | first headings."""
  lines = []
  for row in memory.conn.execute("SELECT id, path, title, revision FROM documents ORDER BY path"):
    headings = " · ".join(document_headings(memory, row["id"], row["title"] or "")[:HEADINGS])
    lines.append(" | ".join(str(x or "") for x in (row["path"], row["title"], row["revision"], headings)))
  return "\n".join(lines)


def request_text(names: list[tuple[str, str]], files: str) -> str:
  cited = "\n".join(f"- {name}  (context: {context})" for name, context in names)
  return f"# Cited names\n{cited}\n\n# Task files (path | title | revision | first headings)\n{files}"


def read_answer(text: str) -> list[dict[str, Any]]:
  """The JSON list in the model's answer ([] when there is none)."""
  match = re.search(r"\[.*\]", text or "", re.S)
  try:
    answer = json.loads(match.group()) if match else []
  except ValueError:
    return []
  return [a for a in answer if isinstance(a, dict)]


def store_answers(memory: Memory, names: list[tuple[str, str]], answer: list[dict[str, Any]]) -> tuple[int, int]:
  """One reference record per name; gives back (resolved to a file, not provided)."""
  paths = {r[0] for r in memory.conn.execute("SELECT path FROM documents")}
  by_name = {same(a.get("name")): a for a in answer}
  provided = missing = 0
  for name, _ in names:
    given = by_name.get(same(name), {})
    file, reason = str(given.get("file") or "").strip(), str(given.get("reason") or "")
    if file in paths:
      memory.add_record(Reference(name=name, document=file, status="provided", reason=reason[:200]))
      provided += 1
    else:
      why = reason if file.lower() == "not provided" else (f"the answer named a file not in the list: {file}" if file
                                                            else "the answer left this name out")
      memory.add_record(Reference(name=name, status="not provided", reason=why[:200]))
      missing += 1
  return provided, missing
