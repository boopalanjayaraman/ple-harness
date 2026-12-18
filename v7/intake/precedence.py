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
"""Phase 2: one call over all triage cards for each document's standing (status, rank, basis). Code then routes
each document (router.py, PRD-V7S-03 §3 rev v1.2).

Decisions:
  - The model judges standing from all cards together, so an older revision is compared with the newer one; the
    revision-chain rule (prompts.PRECEDENCE_REVISION_RULE) is part of its prompt.
  - Phase 2 sets standing only. Lanes, scan_needed and the vision flag come from the router, in code.
  - A document the answer leaves out keeps status "unknown" and is routed by the same rules; nothing is hidden: every
    file stays indexed and searchable whatever its status.
"""

from __future__ import annotations

import json
from typing import Any

from v6.memory.memory import Memory

from .. import prompts
from ..entities import Standing, V7Settings
from .calls import IntakeCaller, read_json
from .router import route_document, save_route

STATUSES = ("governing", "current", "superseded", "irrelevant", "unknown")


async def run_precedence(memory: Memory, caller: IntakeCaller, task: str, settings: V7Settings) -> list[Standing]:
  """Standings from one call, written to documents; routing written to triage_cards."""
  # 1. The cards, as the model sees them.
  rows = memory.conn.execute(
      "SELECT d.id, d.path, d.kind, d.intake_flag, d.title, d.extraction, d.details, t.* FROM documents d "
      "LEFT JOIN triage_cards t ON t.document_id = d.id ORDER BY d.id").fetchall()
  cards = [{"document_id": r["id"], "path": r["path"], "kind": r["kind"], "intake_flag": r["intake_flag"] or "",
            "title": r["title"] or "", "doc_type": r["doc_type"], "summary": r["summary"],
            "revision_info": r["revision_info"], "relevance": r["relevance"],
            "referenced_docs": json.loads(r["referenced_docs"] or "[]"),
            "prose_targets": json.loads(r["prose_targets_json"] or "[]")} for r in rows]
  text, _, ok = await caller.call("precedence", prompts.PRECEDENCE,
                                  f"## Task\n{task}\n\n## Triage cards\n{json.dumps(cards, indent=1)}")
  answer = read_json(text) if ok else None

  # 2. The standings, checked.
  given = {}
  for entry in (answer or {}).get("documents") or []:
    if isinstance(entry, dict) and str(entry.get("document_id", "")).isdigit():
      given[int(entry["document_id"])] = entry
  standings = [standing_from(r["id"], given.get(r["id"], {})) for r in rows]

  # 3. Written to documents, then routed.
  with memory.conn:
    for standing, row in zip(standings, rows):
      memory.conn.execute("UPDATE documents SET status = ?, rank = ?, basis = ? WHERE id = ?",
                          (standing.status, standing.rank, json.dumps(standing.basis) if standing.basis else None,
                           standing.document_id))
      save_route(memory, standing.document_id, route_document(memory, row, standing.status, settings))
  return standings


def standing_from(doc_id: int, entry: dict[str, Any]) -> Standing:
  status = str(entry.get("status") or "unknown").lower()
  rank = entry.get("rank")
  basis = entry.get("basis") if isinstance(entry.get("basis"), dict) else None
  return Standing(document_id=doc_id, status=status if status in STATUSES else "unknown",
                  rank=int(rank) if isinstance(rank, (int, float)) or str(rank).isdigit() else None, basis=basis,
                  scan_needed=bool(entry.get("scan_needed")), vision_needed=bool(entry.get("vision_needed")),
                  reason=str(entry.get("reason") or "")[:300])


