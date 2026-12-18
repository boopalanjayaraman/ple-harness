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
"""The router (PRD-V7S-03 §3, rev v1.2): after Phase 2, code decides each document's lane from its format, its
standing and the size of its text. Phase 2 sets standing only.

Decisions:
  - Every file is indexed in Phase 0 whatever its lane: a lane decides only whether it is also scanned.
  - Format, never triage's doc_type "data" label, decides the lane; size is measured in estimated tokens
    (characters // 4 of the text the scan would read; an XML file's tag-free text).
  - Prose (PDF, Word, text, Markdown, email; also .sec spec sections, which v6 reads as text) is scanned whole when
    governing within max_governing_scan_tokens, or otherwise within max_auto_scan_tokens and max_auto_scan_pages
    (the page gate is Boopalan's addition of Dec 18, so a 241-page reference stays out). Larger files are
    FTS_ONLY_DEFER_TO_WAVE2: indexed, searchable, listed under "Deferred Large References", never scanned whole.
  - Structured files (xlsx, xlsm, xls, csv, json, xml): only confirmed prose columns; an XML file's tag-free text
    within max_auto_scan_tokens; otherwise index only.
  - DXF files, images and drawing PDFs go to VISION_PLUS_PYTHON: no scan.
  - The vision gate: a kept standalone image always runs (Phase 0 already left icons out); scanned and drawing pages
    run unless their document is superseded or irrelevant.
"""

from __future__ import annotations

import json
from typing import Any

from v6.memory.memory import Memory

from ..entities import Route, V7Settings
from .phase0 import SPREADSHEET_KINDS
from .verify import doc_parts, prose_cells

PROSE_FORMATS = {"pdf", "docx", "txt", "md", "eml", "sec"}
STRUCTURED_FORMATS = SPREADSHEET_KINDS | {"json", "xml"}
SKIP_VISION_STATUSES = ("superseded", "irrelevant")


def route_document(memory: Memory, doc: Any, status: str, settings: V7Settings) -> Route:
  """One document's route. doc: a documents row joined with its triage card."""
  kind = (doc["kind"] or "").lower()
  extraction = str(doc["extraction"] or "")
  details = json.loads(doc["details"] or "{}")
  parts = doc_parts(memory, doc["id"], kind)
  tokens = sum(len(text) for _, text, _ in parts) // 4
  route = Route(lane="PYTHON_INDEX_ONLY", reason="", est_tokens=tokens, pages=len(parts),
                has_outline=int(bool(details.get("outline"))), vision=vision_gate(memory, doc, status))
  targets = json.loads(doc["prose_targets_json"] or "[]")

  # 1. Not scanned: unreadable, superseded or irrelevant files.
  if extraction.startswith(("unsupported", "failed", "not read")):
    return lane(route, "PYTHON_INDEX_ONLY", "unparsed or unsupported format")
  if status in ("superseded", "irrelevant"):
    return lane(route, "PYTHON_INDEX_ONLY", f"{status}: kept in the index only")
  # 2. Drawings and pictures: vision and code.
  if kind == "dxf" or doc["doc_type"] in ("image", "drawing_pdf"):
    return lane(route, "VISION_PLUS_PYTHON", f"drawing or image ({doc['doc_type'] or kind})")
  # 3. Structured files: numbers and formulas stay with code; prose cells or small XML text are scanned.
  if kind in STRUCTURED_FORMATS:
    if targets:
      # The scan reads the confirmed prose cells only, so that is the size reported.
      route.est_tokens = sum(len(text) for _, _, text in prose_cells(memory, doc["id"], targets)) // 4
      return lane(route, "LLM_SCAN_PROSE_CELLS", f"confirmed prose columns in {len(targets)} sheets "
                                                 f"({route.est_tokens:,} est. tokens)")
    if kind == "xml":
      if tokens <= settings.max_auto_scan_tokens:
        return lane(route, "LLM_SCAN_STRIPPED_TEXT", f"small XML ({tokens:,} est. tokens)")
      return lane(route, "FTS_ONLY_DEFER_TO_WAVE2", f"large XML ({tokens:,} est. tokens over the cap)")
    return lane(route, "PYTHON_INDEX_ONLY", "structured data without prose columns")
  # 4. Prose, whatever triage called it.
  if kind in PROSE_FORMATS:
    if status == "governing":
      if tokens <= settings.max_governing_scan_tokens:
        return lane(route, "LLM_SCAN_FULL", f"governing prose ({tokens:,} est. tokens)")
      return lane(route, "FTS_ONLY_DEFER_TO_WAVE2", f"governing prose over the safety cap ({tokens:,} est. tokens)")
    if tokens <= settings.max_auto_scan_tokens and len(parts) <= settings.max_auto_scan_pages:
      return lane(route, "LLM_SCAN_FULL", f"{status} prose within the cap ({tokens:,} est. tokens)")
    return lane(route, "FTS_ONLY_DEFER_TO_WAVE2", f"large {status} prose ({len(parts)} pages, {tokens:,} est. "
                                                  "tokens): indexed and searchable, not scanned")
  return lane(route, "PYTHON_INDEX_ONLY", f"{kind or 'no'} extension: read with code")


def lane(route: Route, name: str, reason: str) -> Route:
  route.lane, route.reason = name, reason
  return route


def promotable(route: Route, kind: str, settings: V7Settings) -> bool:
  """Phase 3c: a small prose file may be scanned whole once when cited (same caps as Wave 1)."""
  return (kind in PROSE_FORMATS and route.est_tokens <= settings.max_auto_scan_tokens
          and route.pages <= settings.max_auto_scan_pages)


def vision_gate(memory: Memory, doc: Any, status: str) -> int:
  """1 when some picture of the document passes the gate: a kept standalone image always; scanned and drawing pages
  (or a drawing card's visual pages) unless the document is superseded or irrelevant."""
  notes = {r[0] for r in memory.conn.execute("SELECT note FROM images WHERE document_id = ?", (doc["id"],))}
  if "standalone_image" in notes:
    return 1
  if status in SKIP_VISION_STATUSES:
    return 0
  visual = doc["doc_type"] == "drawing_pdf" and json.loads(doc["visual_pages"] or "[]")
  return int(bool(notes) or bool(visual))


def save_route(memory: Memory, doc_id: int, route: Route) -> None:
  memory.conn.execute("UPDATE triage_cards SET scan_needed = ?, vision_needed = ?, routing_reason = ?, "
                      "route_lane = ?, est_tokens = ?, has_outline = ? WHERE document_id = ?",
                      (route.scan, route.vision, route.reason, route.lane, route.est_tokens, route.has_outline,
                       doc_id))
