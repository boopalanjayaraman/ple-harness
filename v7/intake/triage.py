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
"""Phase 1: one stateless triage call per file, in parallel, giving its card (table triage_cards).

Decisions:
  - What each lane shows the model (PRD-V7S-03 §2): prose files their first 5 pages (all of a short one), their
    outline and their last 2 pages; spreadsheets their sheets, headers, row counts, a few sample rows and Phase 0's
    prose-in-cells candidates; DXF files the p1 inventory and a bounded part of the p2 positioned text. Each page is
    cut at PAGE_CHARS, so one huge page cannot flood a triage call.
  - Files with nothing for a model to read (standalone images, unsupported or unreadable files) get a card from code,
    with no call: their content reaches the planner through Phase 4 or the unparsed_files list.
  - prose_targets are kept only for columns that exist in the sheet's header, so Phase 3 never scans a column that
    isn't there.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from v6.memory.memory import Memory

from .. import prompts
from ..entities import TriageCard, V7Settings
from .calls import IntakeCaller, read_json
from .phase0 import IMAGE_KINDS, SPREADSHEET_KINDS, sheet_name

PAGE_CHARS = 6000
SAMPLE_CELL_CHARS = 200
DXF_TEXT_CHARS = 3000
DOC_TYPES = {"standard", "rfp", "spec", "memo", "email", "drawing_pdf", "cad", "spreadsheet", "data", "image", "other"}


async def run_triage(memory: Memory, caller: IntakeCaller, settings: V7Settings, task: str) -> list[TriageCard]:
  """Every document's card, written to triage_cards."""
  docs = memory.conn.execute("SELECT * FROM documents ORDER BY id").fetchall()
  cards = await asyncio.gather(*(triage_one(memory, caller, settings, task, doc) for doc in docs))
  with memory.conn:
    for card in cards:
      save_card(memory, card)
  return list(cards)


async def triage_one(memory: Memory, caller: IntakeCaller, settings: V7Settings, task: str, doc: Any) -> TriageCard:
  """One file's card: from code for files with nothing to read, else from one model call."""
  kind = (doc["kind"] or "").lower()
  extraction = str(doc["extraction"] or "")
  # 1. Cards from code.
  if kind in IMAGE_KINDS:
    return TriageCard(document_id=doc["id"], doc_type="image", summary="a standalone image (read in Phase 4)",
                      relevance="unsure", routing_reason="image: code card")
  if extraction.startswith(("unsupported", "failed", "not read")):
    return TriageCard(document_id=doc["id"], doc_type="other", summary=f"not indexed ({extraction[:120]})",
                      relevance="unsure", routing_reason="unparsed: code card")

  # 2. One call, with what this file's lane shows.
  shown = file_view(memory, doc, settings)
  text, _, ok = await caller.call("triage", prompts.TRIAGE, f"## Task\n{task}\n\n## File\n{shown}")
  answer = read_json(text) if ok else None
  if answer is None:
    return TriageCard(document_id=doc["id"], relevance="unsure",
                      routing_reason="triage gave no usable answer" if ok else "triage call failed")
  return card_from_answer(memory, doc, answer)


def file_view(memory: Memory, doc: Any, settings: V7Settings) -> str:
  """What triage shows of one file, by lane."""
  kind = (doc["kind"] or "").lower()
  details = json.loads(doc["details"] or "{}")
  head = [f"name: {doc['path']}", f"kind: {kind}", f"intake flag: {doc['intake_flag'] or 'none'}",
          f"title: {doc['title'] or ''}", f"pages: {doc['pages']}"]
  pages = memory.conn.execute("SELECT location, text, scanned FROM pages WHERE document_id = ? ORDER BY id",
                              (doc["id"],)).fetchall()
  # 1. Structured: sheets, headers, row counts, sample rows and prose candidates.
  if kind in SPREADSHEET_KINDS:
    parts = head
    for table in memory.conn.execute("SELECT location, rows FROM doc_tables WHERE document_id = ? ORDER BY id",
                                     (doc["id"],)):
      rows = json.loads(table["rows"] or "[]")
      parts.append(f"\n### sheet {sheet_name(table['location'])}: {len(rows)} rows")
      for row in rows[:settings.triage_sample_rows + 1]:
        parts.append(" | ".join("" if c is None else str(c)[:SAMPLE_CELL_CHARS] for c in row))
    parts.append("\nprose-in-cells candidates: " + json.dumps(
        [{"sheet": c["sheet"], "columns": c["columns"]} for c in details.get("prose_candidates", [])]))
    return "\n".join(parts)

  # 2. DXF: the inventory page and a bounded part of the positioned text.
  if kind == "dxf":
    inventory = pages[0]["text"] if pages else ""
    positioned = "\n".join(p["text"] for p in pages[1:])[:DXF_TEXT_CHARS]
    return "\n".join(head + ["\n### p1 inventory", inventory, "\n### p2 positioned text (start)", positioned])

  # 3. Prose: the first pages, the outline, and the last pages of a longer file.
  n_head, n_tail = settings.triage_head_pages, settings.triage_tail_pages
  shown = pages if len(pages) <= n_head + n_tail else pages[:n_head] + pages[-n_tail:]
  parts = head
  if details.get("outline"):
    parts.append("\n### outline\n" + "\n".join(f"{'  ' * (lvl - 1)}{title} (p{page})"
                                                 for lvl, title, page in details["outline"][:120]))
  if details.get("drawing_pages") or any(p["scanned"] for p in pages):
    parts.append(f"\ndrawing sheets: {details.get('drawing_pages', [])}; scanned pages: "
                 f"{[p['location'] for p in pages if p['scanned']]}")
  for page in shown:
    parts.append(f"\n=== {page['location']} ===\n{(page['text'] or '')[:PAGE_CHARS]}")
  if len(shown) < len(pages):
    parts.append(f"\n[{len(pages) - len(shown)} pages in the middle not shown]")
  return "\n".join(parts)


def card_from_answer(memory: Memory, doc: Any, answer: dict[str, Any]) -> TriageCard:
  """The card from the model's JSON, with fields checked and prose targets kept to real columns."""
  doc_type = str(answer.get("doc_type") or "other").lower()
  relevance = str(answer.get("relevance") or "unsure").lower()
  return TriageCard(
      document_id=doc["id"], doc_type=doc_type if doc_type in DOC_TYPES else "other",
      summary=str(answer.get("summary") or "")[:1000], revision_info=str(answer.get("revision_info") or "")[:200],
      relevance=relevance if relevance in ("yes", "unsure", "no") else "unsure",
      referenced_docs=[str(r)[:200] for r in as_list(answer.get("referenced_docs"))][:100],
      visual_pages=[int(p) for p in as_list(answer.get("visual_pages")) if str(p).isdigit()],
      prose_targets=real_targets(memory, doc["id"], as_list(answer.get("prose_targets"))))


def real_targets(memory: Memory, doc_id: int, targets: list[Any]) -> list[dict[str, Any]]:
  """The prose targets whose sheet and columns exist (matched without regard to case or spaces)."""
  headers = {}
  details = json.loads(memory.conn.execute("SELECT details FROM documents WHERE id = ?", (doc_id,)).fetchone()[0]
                       or "{}")
  header_rows = {c["sheet"]: c.get("header_row", 0) for c in details.get("prose_candidates", [])}
  for table in memory.conn.execute("SELECT location, rows FROM doc_tables WHERE document_id = ?", (doc_id,)):
    rows = json.loads(table["rows"] or "[]")
    name = sheet_name(table["location"])
    row = rows[header_rows.get(name, 0)] if rows else []
    headers[name.strip().lower()] = (name, {str(c or "").strip().lower(): str(c or "").strip() for c in row})
  kept = []
  for target in targets:
    if not isinstance(target, dict):
      continue
    sheet = headers.get(str(target.get("sheet") or "").strip().lower())
    if not sheet:
      continue
    columns = [sheet[1][str(c).strip().lower()] for c in as_list(target.get("columns"))
               if str(c).strip().lower() in sheet[1] and str(c).strip()]
    if columns:
      kept.append({"sheet": sheet[0], "columns": columns})
  return kept


def as_list(value: Any) -> list[Any]:
  return value if isinstance(value, list) else []


def save_card(memory: Memory, card: TriageCard) -> None:
  memory.conn.execute(
      "INSERT OR REPLACE INTO triage_cards (document_id, doc_type, summary, revision_info, relevance, referenced_docs,"
      " visual_pages, prose_targets_json, scan_needed, vision_needed, routing_reason) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
      (card.document_id, card.doc_type, card.summary, card.revision_info, card.relevance,
       json.dumps(card.referenced_docs), json.dumps(card.visual_pages), json.dumps(card.prose_targets),
       card.scan_needed, card.vision_needed, card.routing_reason))
