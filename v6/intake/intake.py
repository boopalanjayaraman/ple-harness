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

"""run_intake: the intake contract (PRD-4).

Decisions:
  - Runs in the harness's own container, with the libraries shipped in the entry: each file is copied out of the
    task's container through the session and extracted here. Nothing is written into the task's folder.
  - The listing (with each file's size and SHA-256) is made by a small Python command in the task's container, so it
    works whatever that container's tools are; a rerun skips files whose SHA-256 is unchanged.
  - Files over the session's single-read limit are split into parts in /tmp/agent_work/ in the task container, read
    part by part, and the parts removed.
  - Every file is listed; a file that cannot be read is recorded with the reason, and intake carries on.
  - Files that look like versions of the same document are flagged in intake_flag, never decided: "possibly
    superseded" when the name or folder says so, else "one of several versions". The precedence status itself is the
    model's to set (record, kind precedence).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import tempfile
import time
from typing import Any

from ..memory.entities import Document
from ..memory.memory import Memory
from .converters import converter_for
from .entities import IntakeFailure, IntakeReport, IntakeSettings

READ_LIMIT = 9_000_000   # bytes per read; the session refuses single reads over 10 MB
LIST_COMMAND = r'''python3 -c "
import hashlib, json, os, sys
root = sys.argv[1]
for top, dirs, files in os.walk(root):
    dirs.sort()
    for name in sorted(files):
        path = os.path.join(top, name)
        digest = hashlib.sha256()
        with open(path, 'rb') as f:
            for block in iter(lambda: f.read(1 << 20), b''):
                digest.update(block)
        print(json.dumps([os.path.relpath(path, root), os.path.getsize(path), digest.hexdigest()]))
" '''
SPLIT_COMMAND = r'''python3 -c "
import os, sys
path, out, size = sys.argv[1], sys.argv[2], int(sys.argv[3])
os.makedirs(out, exist_ok=True)
with open(path, 'rb') as f:
    n = 0
    while True:
        block = f.read(size)
        if not block:
            break
        with open(os.path.join(out, '%05d' % n), 'wb') as part:
            part.write(block)
        n += 1
print(n)
" '''
# Names that mark a file as an older version (folder or file name); versions of one document share the rest.
SUPERSEDED_WORDS = re.compile(r"supersed|archive|obsolete|withdrawn|cancel", re.I)
VERSION_PART = re.compile(r"(_|-|\s)*(rev(ision)?[\s_-]*[a-z0-9]+|r\d+|v\d+(\.\d+)*|amd\d+|amendment[\s_-]*\d+|"
                          r"mod\d+|\d{4}[-_]?\d{2}[-_]?\d{2}|\d{4}|c\d+|superseded)(?=(_|-|\s|\.|$))", re.I)


async def run_intake(session: Any, memory: Memory, task_root: str, settings: IntakeSettings) -> IntakeReport:
  """Lists every file under task_root, extracts each with its converter into memory, flags possible versions, and
  reports what was done, what failed and why."""
  started = time.monotonic()
  report = IntakeReport(files_listed=0, files_extracted=0, files_skipped_unchanged=0, pages=0, tables=0)

  # 1. Every file, with its size and SHA-256.
  listing = await session.exec(LIST_COMMAND + shlex.quote(task_root), timeout_sec=600)
  files = [json.loads(line) for line in listing.get("output", "").splitlines() if line.startswith("[")]
  report.files_listed = len(files)

  with tempfile.TemporaryDirectory() as scratch:
    for rel, size, sha in files:
      # 2. Unchanged since a previous intake: skipped.
      known = memory.document_by_path(rel)
      if known and known.sha256 == sha:
        report.files_skipped_unchanged += 1
        continue
      document = Document(path=rel, kind=os.path.splitext(rel)[1].lower().lstrip(".") or "none", size=size,
                          sha256=sha)

      # 3. Out of time, or no converter: listed, with the reason.
      converter = converter_for(rel)
      reason = ""
      if time.monotonic() - started > settings.time_limit_sec:
        reason = "intake's time share ran out before this file"
      elif converter is None:
        reason = f"no converter for .{document.kind}"
      if reason:
        document.extraction = f"not read: {reason}"
        memory.add_document(document)
        report.failures.append(IntakeFailure(rel, reason))
        continue

      # 4. Copied here, converted, and written into memory; a failure is recorded and intake carries on.
      try:
        local = os.path.join(scratch, "file" + os.path.splitext(rel)[1])
        with open(local, "wb") as f:
          f.write(await copy_out(session, f"{task_root.rstrip('/')}/{rel}", size, settings.parts_dir))
        extracted = converter.convert(local, document)
        # The title: the document's metadata title, else its file name; never a first line (Dec 13). The converter
        # sees a copy named "file.<ext>", so the name comes from the task's path.
        document.title = " ".join(str(document.title or "").split()) or os.path.basename(rel)
        store(memory, extracted)
        report.files_extracted += 1
        report.pages += len(extracted.pages)
        report.tables += len(extracted.tables)
      except Exception as exc:  # pylint: disable=broad-except
        document.extraction = f"failed: {type(exc).__name__}: {str(exc)[:200]}"
        memory.add_document(document)
        report.failures.append(IntakeFailure(rel, document.extraction))

  # 5. Possible versions flagged, then the report.
  report.possibly_superseded = flag_versions(memory)
  report.seconds = round(time.monotonic() - started, 1)
  return report


async def copy_out(session: Any, path: str, size: int, parts_dir: str) -> bytes:
  """A file's bytes from the task container: in one read, or in parts when over the read limit."""
  if size <= READ_LIMIT:
    return await session.read_file(path)
  # Split in the task container, read each part, then remove the parts.
  folder = f"{parts_dir}/{os.urandom(4).hex()}"
  result = await session.exec(SPLIT_COMMAND + " ".join(shlex.quote(a) for a in (path, folder, str(READ_LIMIT))),
                              timeout_sec=600)
  count = int(result.get("output", "0").strip() or 0)
  data = b"".join([await session.read_file(f"{folder}/{n:05d}") for n in range(count)])
  await session.exec(f"rm -rf {shlex.quote(folder)}")
  if len(data) != size:
    raise OSError(f"read {len(data)} of {size} bytes")
  return data


def store(memory: Memory, extracted: Any) -> None:
  """One converted file into memory: its document entry, then its pages, tables and drawing geometry."""
  extracted.document.pages = extracted.document.pages or len(extracted.pages)
  doc_id = memory.add_document(extracted.document)
  for page in extracted.pages:
    page.document_id = doc_id
    memory.add_page(page)
  for table in extracted.tables:
    table.document_id = doc_id
    memory.add_table(table)
  for item in extracted.geometry:
    item.document_id = doc_id
    memory.add_geometry(item)


def flag_versions(memory: Memory) -> list[str]:
  """Flags files that look like older versions: named or filed as superseded, or one of several files whose names
  differ only by revision, date or amendment. Gives back the paths flagged."""
  rows = memory.conn.execute("SELECT id, path FROM documents").fetchall()
  # 1. Files whose name differs only in its version part, grouped.
  groups: dict[str, list[tuple[int, str]]] = {}
  for row in rows:
    stem = VERSION_PART.sub("", os.path.splitext(os.path.basename(row["path"]))[0]).lower()
    groups.setdefault(stem, []).append((row["id"], row["path"]))

  # 2. Named or filed as superseded: "possibly superseded". One of several versions, with nothing saying which is
  #    current: "one of several versions", with the others' paths. Which one governs is the conflicts stage's call.
  flagged = []
  with memory.conn:
    for members in groups.values():
      for doc_id, path in members:
        others = [p for _, p in members if p != path]
        status = "possibly superseded" if SUPERSEDED_WORDS.search(path) else "one of several versions" if others else ""
        if status:
          memory.conn.execute("UPDATE documents SET intake_flag = ?, details = json_set(details, '$.versions', "
                              "json(?)) WHERE id = ?", (status, json.dumps(others), doc_id))
          flagged.append(path)
  return flagged
