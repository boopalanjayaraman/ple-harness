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
"""Phase 5: intake_summary.md and the intake_telemetry rows (no model calls).

The summary goes into the planner's and the worker's first message, and is written to the task container's
/tmp/agent_mem/ so code can read it too.
"""

from __future__ import annotations

import os
from typing import Any

from v6.memory.memory import Memory

from ..entities import PhaseTelemetry, V7Settings
from .schema import EXTRACTED_TABLES

COUNTED = ("documents", "pages", "doc_tables", "geometry", "images", *EXTRACTED_TABLES, "vision_notes")


def save_telemetry(memory: Memory, telemetry: list[PhaseTelemetry]) -> None:
  with memory.conn:
    memory.conn.execute("DELETE FROM intake_telemetry")
    for t in telemetry:
      memory.conn.execute("INSERT INTO intake_telemetry (phase, calls, prompt_tokens, cached_tokens, output_tokens, "
                          "thinking_tokens, cost_usd, wall_sec, retries_or_splits) VALUES (?,?,?,?,?,?,?,?,?)",
                          (t.phase, t.calls, t.prompt_tokens, t.cached_tokens, t.output_tokens, t.thinking_tokens,
                           t.cost_usd, t.wall_sec, t.retries_or_splits))


def write_summary(memory: Memory, telemetry: list[PhaseTelemetry], settings: V7Settings, soffice: str,
                  note: str = "") -> str:
  """The summary text, also saved as <memory>/intake_summary.md."""
  q = memory.conn.execute
  lines = ["# Intake summary", ""]
  if note:
    lines += [note, ""]

  # 1. Each document's standing and routing.
  lines += ["## Documents", "", "| id | path | doc_type | status | rank | scan_needed | vision | route_lane | "
            "est_tokens | routing_reason | extraction |", "|---|---|---|---|---|---|---|---|---|---|---|"]
  for r in q("SELECT d.id, d.path, d.status, d.rank, d.extraction, t.doc_type, t.scan_needed, t.vision_needed, "
             "t.route_lane, t.est_tokens, t.routing_reason FROM documents d LEFT JOIN triage_cards t "
             "ON t.document_id = d.id ORDER BY d.id"):
    lines.append(f"| {r['id']} | {r['path']} | {r['doc_type'] or ''} | {r['status'] or 'unknown'} | "
                 f"{'' if r['rank'] is None else r['rank']} | {r['scan_needed'] or 0} | {r['vision_needed'] or 0} | "
                 f"{r['route_lane'] or ''} | {r['est_tokens'] or 0} | {r['routing_reason'] or ''} | "
                 f"{(r['extraction'] or '')[:60]} |")

  # 1b. Large references not scanned (rev v1.2), and the citations of them Phase 3c did not follow.
  lines += ["", "## Deferred Large References (FTS5 Searchable)", "",
            "Not blanket-scanned due to size; all text and outlines are fully indexed. Query them directly before "
            "finalizing rules, specs, or rates that cite them.", ""]
  deferred = q("SELECT d.id, d.path, d.pages, d.status, t.est_tokens, t.has_outline FROM documents d "
               "JOIN triage_cards t ON t.document_id = d.id WHERE t.route_lane = 'FTS_ONLY_DEFER_TO_WAVE2' "
               "ORDER BY d.id").fetchall()
  lines += [f"- {r['id']} {r['path']}: {r['pages']} pages, {r['est_tokens']:,} est. tokens, outline "
            f"{'yes' if r['has_outline'] else 'no'}, {r['status'] or 'unknown'}" for r in deferred] or ["- none"]
  cited = q("SELECT x.cited_name, x.cited_clause, s.path AS source, d.path AS target FROM extracted_refs x "
            "JOIN documents s ON s.id = x.source_doc_id JOIN documents d ON d.id = x.resolved_doc_id "
            "WHERE x.scan_scope = 'deferred:fts_only' ORDER BY d.path").fetchall()
  if cited:
    lines += ["", "Citations of deferred references, not scanned (the section slicer is off):"]
    lines += [f"- {r['target']} cited by {r['source']} as \"{r['cited_name']}\""
              + (f" ({r['cited_clause']})" if r["cited_clause"] else "") for r in cited[:60]]

  # 2. Rows per table.
  lines += ["", "## Rows per table", ""]
  lines += [f"- {t}: {q(f'SELECT COUNT(*) FROM {t}').fetchone()[0]}" for t in COUNTED]

  # 3. Unverified extraction rows, by file.
  lines += ["", "## Unverified extracted rows (quote_verified = 0)", ""]
  unverified = []
  for table in ("extracted_requirements", "extracted_criteria", "extracted_project_info"):
    for r in q(f"SELECT d.path, COUNT(*) AS n, SUM(x.quote_verified = 0) AS bad FROM {table} x "
               f"JOIN documents d ON d.id = x.document_id GROUP BY d.path"):
      if r["bad"]:
        unverified.append(f"- {r['path']}: {r['bad']} of {r['n']} {table[len('extracted_'):]} rows unverified")
  lines += unverified or ["- none"]

  # 4. Drawings: dropped DXF entities and the vision notes.
  lines += ["", "## Drawing caveats", ""]
  for r in q("SELECT d.path, p.text FROM documents d JOIN pages p ON p.document_id = d.id "
             "WHERE lower(d.kind) = 'dxf' AND p.location = 'p1'"):
    first = (r["text"] or "").splitlines()[0] if r["text"] else ""
    if "not kept:" in first:
      lines.append(f"- {r['path']}: {first.split('not kept:', 1)[1].strip()} not kept in geometry; open the raw file "
                   "with code for them")
  notes = q("SELECT v.id, v.image_id, d.path, v.page, v.kind, v.title FROM vision_notes v JOIN documents d "
            "ON d.id = v.document_id ORDER BY v.id").fetchall()
  lines.append(f"- vision_notes: {len(notes)} (visual reads; check dimensions and tolerances in code or with "
               "view_image)")
  lines += [f"  - note {n['id']} (image {n['image_id']}): {n['path']}{' p' + str(n['page']) if n['page'] else ''}, "
            f"{n['kind']}: {(n['title'] or '')[:80]}" for n in notes[:60]]

  # 5. Unparsed files and the container's software.
  lines += ["", "## Unparsed files", ""]
  unparsed = q("SELECT path, extraction FROM unparsed_files").fetchall()
  lines += [f"- {r['path']}: {r['extraction']}" for r in unparsed] or ["- none"]
  lines += ["", f"Installed software in the task container: {settings.task_mem_dir}/system_env.json "
            f"(LibreOffice: {soffice or 'not installed'})."]

  # 6. Telemetry per phase.
  lines += ["", "## Intake telemetry", "", "| phase | calls | prompt | cached | output | thinking | cost USD | "
            "wall s | splits/retries |", "|---|---|---|---|---|---|---|---|---|"]
  for t in telemetry:
    lines.append(f"| {t.phase} | {t.calls} | {t.prompt_tokens} | {t.cached_tokens} | {t.output_tokens} | "
                 f"{t.thinking_tokens} | {t.cost_usd:.4f} | {t.wall_sec} | {t.retries_or_splits} |")
  base = next((t for t in telemetry if t.parts), None)
  if base:
    lines += ["", "Phase 0 seconds by step: " + ", ".join(f"{k} {v}" for k, v in base.parts.items())]
  text = "\n".join(lines) + "\n"
  with open(os.path.join(settings.memory_dir, "intake_summary.md"), "w", encoding="utf8") as f:
    f.write(text)
  return text


def estimate_cost(memory: Memory, settings: V7Settings, task_chars: int) -> dict[str, Any]:
  """A rough upper bound of Phases 1-4's cost from Phase 0's counts, for the pause-and-ask check (about 4 characters
  a token; every prose file scanned; output a quarter of the scan input, 1,500 tokens per triage and per picture)."""
  q = memory.conn.execute
  prose = q("SELECT COUNT(*), COALESCE(SUM(LENGTH(p.text)), 0) FROM pages p JOIN documents d ON d.id = p.document_id "
            "WHERE lower(d.kind) IN ('pdf','docx','txt','md','eml','sec')").fetchone()
  files = q("SELECT COUNT(*) FROM documents").fetchone()[0]
  pictures = q("SELECT COUNT(*) FROM images").fetchone()[0]
  prices = settings.prices
  task_tokens = task_chars // 4
  triage_in = files * (task_tokens + 1000 + 7 * 1500)
  overlap = 1 + settings.chunk_overlap_pages / max(1, settings.chunk_pages - settings.chunk_overlap_pages)
  scan_in = int(prose[1] / 4 * overlap) + 800 * max(1, prose[0] // max(1, settings.chunk_pages))
  vision_in = pictures * 1800
  out = files * 1500 + scan_in // 4 + pictures * 1500 + 8000
  dollars = ((triage_in + scan_in + vision_in + files * 300) * prices.input + out * prices.output) / 1_000_000
  return {"files": files, "prose_pages": prose[0], "prose_chars": prose[1], "pictures": pictures,
          "input_tokens": triage_in + scan_in + vision_in, "output_tokens": out, "usd_upper_bound": round(dollars, 2)}

