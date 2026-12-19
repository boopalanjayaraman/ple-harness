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
"""Phase 4: one stateless vision call per picture, in parallel (at most vision_concurrency), into vision_notes.

Decisions:
  - The pictures are those passing the vision gate (router.py): kept standalone images always; scanned pages and
    drawing sheets unless their document is superseded or irrelevant. A drawing card's pages that Phase 0's heuristic did not catch (all of them, D-110) are rendered here
    first, from one more temporary copy of the PDF, removed afterwards.
  - Each picture goes in a role "user" message (images.py), never in a tool message.
  - max_vision_images 0 means no cap while testing; the number of pictures read is logged either way.
  - Vision notes are visual reads: exact dimensions and tolerances are checked in code or on the picture later.
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from typing import Any

import pymupdf

from v6.intake.intake import copy_out
from v6.memory.entities import ImageEntry
from v6.memory.memory import Memory

from .. import prompts
from ..entities import V7Settings, VisionJob, VisionNote
from ..images import image_part
from .calls import IntakeCaller, read_json
from .phase0 import render_page


async def run_vision(session: Any, memory: Memory, caller: IntakeCaller, settings: V7Settings) -> int:
  """Reads every routed picture; gives back how many were sent."""
  await render_visual_pages(session, memory, settings)
  await render_missing(session, memory, settings)
  rows = memory.conn.execute(
      "SELECT i.id, i.document_id, i.page, i.path AS png, i.note, d.path FROM images i JOIN documents d "
      "ON d.id = i.document_id JOIN triage_cards t ON t.document_id = i.document_id WHERE t.vision_needed = 1 "
      "AND (i.note = 'standalone_image' OR COALESCE(d.status, 'unknown') NOT IN ('superseded', 'irrelevant')) "
      "ORDER BY i.id").fetchall()
  if settings.max_vision_images:
    rows = rows[:settings.max_vision_images]
  jobs = [VisionJob(image_id=r["id"], document_id=r["document_id"], path=r["path"],
                    page=int(r["page"][1:]) if str(r["page"]).startswith("p") and r["page"][1:].isdigit() else None,
                    kind=r["note"] or "standalone_image", png_path=r["png"]) for r in rows]
  notes = await asyncio.gather(*(read_picture(caller, job) for job in jobs))
  with memory.conn:
    for job, note in zip(jobs, notes):
      if note is not None:
        memory.conn.execute(
            "INSERT INTO vision_notes (image_id, document_id, page, kind, png_path, title, legend_json, callouts_json,"
            " tables_json, summary) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (job.image_id, job.document_id, job.page, job.kind, job.png_path, note.title, json.dumps(note.legend),
             json.dumps(note.callouts), json.dumps(note.tables), note.summary))
  return len(jobs)


async def read_picture(caller: IntakeCaller, job: VisionJob) -> VisionNote | None:
  """One picture's note, or None when the call gave no usable answer."""
  where = f"{job.path}" + (f", page {job.page}" if job.page else "")
  content = [{"type": "text", "text": f"File: {where}. Kind: {job.kind.replace('_', ' ')}."}, image_part(job.png_path)]
  text, _, ok = await caller.call("vision_pass", prompts.VISION, content)
  answer = read_json(text) if ok else None
  if answer is None:
    return None
  return VisionNote(title=str(answer.get("title") or ""), legend=as_list(answer.get("legend")),
                    callouts=as_list(answer.get("callouts")), tables=as_list(answer.get("tables")),
                    summary=str(answer.get("summary") or ""))


async def render_visual_pages(session: Any, memory: Memory, settings: V7Settings) -> None:
  """PNGs for every page of a drawing card that has none yet (D-110: all its pages are drawing sheets, whatever
  their text length; it was the card's visual pages only). The temporary PDF copy is removed afterwards."""
  cards = memory.conn.execute(
      "SELECT d.id, d.path, d.size, d.pages FROM documents d JOIN triage_cards t ON t.document_id = d.id "
      "WHERE t.vision_needed = 1 AND t.doc_type = 'drawing_pdf' AND lower(d.kind) = 'pdf'").fetchall()
  folder = os.path.join(settings.memory_dir, "page_imgs")
  os.makedirs(folder, exist_ok=True)
  root = session.workdir.rstrip("/") or "/"
  with tempfile.TemporaryDirectory() as scratch:
    for card in cards:
      have = {r["page"] for r in memory.conn.execute("SELECT page FROM images WHERE document_id = ?", (card["id"],))}
      wanted = [p for p in range(1, int(card["pages"] or 0) + 1) if f"p{p}" not in have]
      if not wanted:
        continue
      try:
        local = os.path.join(scratch, f"d{card['id']}.pdf")
        with open(local, "wb") as f:
          f.write(await copy_out(session, f"{root}/{card['path']}", card["size"], "/tmp/agent_work/intake_parts"))
        with pymupdf.open(local) as pdf:
          for number in wanted:
            if 1 <= number <= pdf.page_count:
              png = os.path.join(folder, f"d{card['id']}_p{number}.png")
              render_page(pdf[number - 1], png, settings)
              memory.add_image(ImageEntry(document_id=card["id"], page=f"p{number}", path=png, note="drawing_pdf"))
      except Exception:  # pylint: disable=broad-except
        continue   # the pages stay unrendered; the document's text is still indexed


async def render_missing(session: Any, memory: Memory, settings: V7Settings) -> None:
  """PNGs that the images table names but that are not on disk (a dev run resumed from an earlier run's memory)
  rendered again from their PDF, one temporary copy per PDF, removed afterwards."""
  rows = memory.conn.execute("SELECT i.id, i.document_id, i.page, i.path, d.path AS file, d.size FROM images i JOIN "
                             "documents d ON d.id = i.document_id WHERE lower(d.kind) = 'pdf'").fetchall()
  missing = [r for r in rows if not os.path.exists(r["path"]) and str(r["page"]).startswith("p")]
  if not missing:
    return
  folder = os.path.join(settings.memory_dir, "page_imgs")
  os.makedirs(folder, exist_ok=True)
  root = session.workdir.rstrip("/") or "/"
  with tempfile.TemporaryDirectory() as scratch:
    for doc_id in sorted({r["document_id"] for r in missing}):
      pictures = [r for r in missing if r["document_id"] == doc_id]
      try:
        local = os.path.join(scratch, f"d{doc_id}.pdf")
        with open(local, "wb") as f:
          f.write(await copy_out(session, f"{root}/{pictures[0]['file']}", pictures[0]["size"],
                                 "/tmp/agent_work/intake_parts"))
        with pymupdf.open(local) as pdf:
          for row in pictures:
            png = os.path.join(folder, os.path.basename(row["path"]))
            render_page(pdf[int(row["page"][1:]) - 1], png, settings)
            with memory.conn:
              memory.conn.execute("UPDATE images SET path = ? WHERE id = ?", (png, row["id"]))
      except Exception:  # pylint: disable=broad-except
        continue


def as_list(value: Any) -> list[Any]:
  return value if isinstance(value, list) else []
