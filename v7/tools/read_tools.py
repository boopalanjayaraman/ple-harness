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
"""The intake read tools every role gets (search, read, query) and the picture tools of the worker and verifier
(view_image, view_page), PRD-V7S-01 item 4 and PRD-V7S-03 §5.

Decisions:
  - read and query are v6's tools, called as they are (pages by number, cells by A1 range, read-only SQL on a
    read-only connection). search is v7's: v6's page and table search plus the extracted rows (extracted_fts).
  - The picture tools return the text prompts.IMAGE_FOLLOWS and the PNG's path; the harness sends the picture in a
    user message after the turn's tool results (images.py), never inside the tool message.
  - view_page renders a PDF page that has no picture yet, from a temporary copy of the PDF that is removed at once.
"""

from __future__ import annotations

import os
import tempfile
from typing import Any

import pymupdf

from v6.intake.intake import copy_out
from v6.memory.entities import ImageEntry, SearchQuery
from v6.memory.memory import Memory, fts_terms
from v6.tools import query as v6_query
from v6.tools import read as v6_read
from v6.tools.entities import ToolContext

from .. import prompts
from ..entities import ToolReply, V7Settings
from ..intake.phase0 import render_page
from ..intake.schema import describe

READ_TOOL_NAMES = ("search", "read", "query")
IMAGE_TOOL_NAMES = ("view_image", "view_page")


def spec(name: str, description: str, fields: dict[str, tuple[str, str]], required: list[str]) -> dict[str, Any]:
  return {"type": "function", "function": {"name": name, "description": description, "parameters": {
      "type": "object", "properties": {k: {"type": t, "description": d} for k, (t, d) in fields.items()},
      "required": required}}}


class ReadTools:

  def __init__(self, session: Any, memory: Memory, settings: V7Settings, task_folder: str):
    self.session, self.memory, self.settings = session, memory, settings
    self.ctx = ToolContext(session=session, memory=memory, workspace=settings.memory_dir,
                           task_root=session.workdir.rstrip("/") or "/", task_folder=task_folder, mode="work")

  def specs(self, with_images: bool) -> list[dict[str, Any]]:
    tools = [
        spec("search", prompts.SEARCH_TOOL, {"words": ("string", "words to find"),
                                             "document": ("string", "limit to a file path (end of it)"),
                                             "limit": ("integer", "default 20")}, ["words"]),
        spec("read", prompts.READ_TOOL, {"path": ("string", "the file"), "pages": ("string", "e.g. 3-5"),
                                         "cells": ("string", "e.g. Rates!A1:F40"),
                                         "lines": ("string", "e.g. 100-180")}, ["path"]),
        spec("query", prompts.QUERY_TOOL.format(tables=describe(self.memory.conn)),
             {"sql": ("string", "a SELECT")}, ["sql"]),
    ]
    if with_images:
      tools += [spec("view_image", prompts.VIEW_IMAGE_TOOL, {"image_id": ("integer", "images.id")}, ["image_id"]),
                spec("view_page", prompts.VIEW_PAGE_TOOL, {"document_id": ("integer", "documents.id"),
                                                           "page": ("integer", "page number, from 1")},
                     ["document_id", "page"])]
    return tools

  async def run(self, name: str, args: dict[str, Any]) -> ToolReply:
    try:
      if name == "search":
        return ToolReply(self.search(args))
      if name in ("read", "query"):
        out = await (v6_read if name == "read" else v6_query).run(self.ctx, args)
        return ToolReply(out.text if out.ok else f"error: {out.error}", ok=out.ok)
      if name == "view_image":
        return self.view_image(int(args["image_id"]))
      if name == "view_page":
        return await self.view_page(int(args["document_id"]), int(args["page"]))
    except (KeyError, ValueError, TypeError, IndexError) as exc:
      return ToolReply(f"error: {type(exc).__name__}: {exc}", ok=False)
    return ToolReply(f"error: there is no tool named {name}", ok=False)

  def search(self, args: dict[str, Any]) -> str:
    """Pages and tables (v6), then extracted rows, each line with an id to read or query."""
    words, document = str(args.get("words") or ""), str(args.get("document") or "")
    try:
      limit = max(1, int(float(args.get("limit") or 20)))
    except (TypeError, ValueError):
      limit = 20
    hits = [f"{h.item_id} [{h.kind}] {h.source} :: {h.title} :: {h.snippet}" for kind in ("page", "table")
            for h in self.memory.search(SearchQuery(words=words, kind=kind, document=document, limit=limit))]
    rows = []
    if words and self.memory.fts:
      try:
        rows = self.memory.conn.execute(
            "SELECT f.table_name, f.row_id, d.path, snippet(extracted_fts, 4, '[', ']', ' ... ', 24) AS snip "
            "FROM extracted_fts f JOIN documents d ON d.id = f.document_id WHERE extracted_fts MATCH ? "
            "AND d.path LIKE ? ORDER BY rank LIMIT ?", (fts_terms(words), "%" + document, limit)).fetchall()
      except Exception:  # pylint: disable=broad-except
        rows = []
    hits += [f"{r['table_name']} id {r['row_id']} :: {r['path']} :: {r['snip']}" for r in rows]
    return f"{len(hits)} results\n" + "\n".join(hits[:2 * limit])

  def view_image(self, image_id: int) -> ToolReply:
    row = self.memory.conn.execute("SELECT i.path, i.page, d.path AS file FROM images i JOIN documents d "
                                   "ON d.id = i.document_id WHERE i.id = ?", (image_id,)).fetchone()
    if not row or not os.path.exists(row["path"]):
      return ToolReply(f"error: no picture with images.id {image_id}", ok=False)
    label = f"images.id {image_id}, {row['file']}" + (f" page {row['page'][1:]}" if row["page"] else "")
    return ToolReply(prompts.IMAGE_FOLLOWS, images=[(label, row["path"])])

  async def view_page(self, document_id: int, page: int) -> ToolReply:
    # 1. A picture of that page already made.
    doc = self.memory.conn.execute("SELECT path, kind, size FROM documents WHERE id = ?", (document_id,)).fetchone()
    label = f"document {document_id}, {doc['path'] if doc else '?'} page {page}"
    row = self.memory.conn.execute("SELECT path FROM images WHERE document_id = ? AND page = ? AND region = ''",
                                   (document_id, f"p{page}")).fetchone()
    if row and os.path.exists(row["path"]):
      return ToolReply(prompts.IMAGE_FOLLOWS, images=[(label, row["path"])])
    # 2. Otherwise rendered now, from a PDF only.
    if not doc or (doc["kind"] or "").lower() != "pdf":
      return ToolReply("error: view_page shows pages of indexed PDF documents only; use view_image for pictures",
                       ok=False)
    folder = os.path.join(self.settings.memory_dir, "page_imgs")
    os.makedirs(folder, exist_ok=True)
    png = os.path.join(folder, f"d{document_id}_p{page}.png")
    with tempfile.TemporaryDirectory() as scratch:
      local = os.path.join(scratch, "page.pdf")
      with open(local, "wb") as f:
        f.write(await copy_out(self.session, f"{self.ctx.task_root}/{doc['path']}", doc["size"],
                               "/tmp/agent_work/intake_parts"))
      with pymupdf.open(local) as pdf:
        if not 1 <= page <= pdf.page_count:
          return ToolReply(f"error: the document has pages 1-{pdf.page_count}", ok=False)
        render_page(pdf[page - 1], png, self.settings)
    self.memory.add_image(ImageEntry(document_id=document_id, page=f"p{page}", path=png, note="view_page"))
    return ToolReply(prompts.IMAGE_FOLLOWS, images=[(label, png)])
