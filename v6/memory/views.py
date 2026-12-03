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

"""The two views generated from memory after every step: state.json and summary.md. Code only, capped by code.

Decisions:
  - state.json stays at most 1,000 tokens (about 4 characters a token): when over, lists are replaced by counts, in
    this order: the error list, the in-progress list, the per-item record counts, the deliverables' check details.
  - summary.md recaps the run so far from the actions, errors and plan notes, newest last, capped (about 600 tokens
    to start): when over, the oldest lines go first, with a note of how many were left out.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .plan import next_plan_item

CHARS_PER_TOKEN = 4
STATE_MAX_TOKENS = 1000
SUMMARY_MAX_TOKENS = 600


def state_json(conn: sqlite3.Connection, budget: dict[str, Any]) -> str:
  # 1. Every part, in full.
  deliverables = [{"name": r["name"], "format": r["format"], "status": r["status"], "check": r["check_result"] or ""}
                  for r in conn.execute("SELECT * FROM deliverables ORDER BY name")]
  plan_counts = {r[0]: r[1] for r in conn.execute("SELECT status, COUNT(*) FROM plan_items GROUP BY status")}
  in_progress = [r[0] for r in conn.execute("SELECT text FROM plan_items WHERE status = 'in progress' ORDER BY seq")]
  ready = next_plan_item(conn)   # plan items only: open errors are their own list (the v6 design)
  errors = [f"{r['tool']}: {r['message'][:120]}" for r in conn.execute(
      "SELECT tool, message FROM errors WHERE status = 'open' ORDER BY id")]
  records: dict[str, dict[str, int]] = {}
  for item, kind, count in conn.execute("SELECT COALESCE(work_item, ''), kind, COUNT(*) FROM records "
                                        "WHERE current = 1 GROUP BY 1, 2"):
    records.setdefault(item or "(task)", {})[kind] = count
  state = {"deliverables": deliverables,
           "plan": {"next_ready": f"{ready.item_id}: {ready.text}" if ready else "", "in_progress": in_progress,
                    "counts": plan_counts},
           "open_errors": errors, "records": records, "budget": budget}

  # 2. Over the cap: lists become counts, one part at a time.
  def size() -> int:
    return len(json.dumps(state)) // CHARS_PER_TOKEN
  if size() > STATE_MAX_TOKENS:
    state["open_errors"] = {"count": len(errors), "first": errors[0] if errors else ""}
  if size() > STATE_MAX_TOKENS:
    state["plan"]["in_progress"] = len(in_progress)
  if size() > STATE_MAX_TOKENS:
    totals: dict[str, int] = {}
    for kinds in records.values():
      for kind, count in kinds.items():
        totals[kind] = totals.get(kind, 0) + count
    state["records"] = {"work_items": len(records), "by_kind": totals}
  if size() > STATE_MAX_TOKENS:
    state["deliverables"] = [{"name": d["name"], "status": d["status"]} for d in deliverables]
  return json.dumps(state, indent=1)


def summary_md(conn: sqlite3.Connection, max_tokens: int = SUMMARY_MAX_TOKENS) -> str:
  # 1. One line per step's tool calls, then the errors and the plan notes.
  lines = []
  for step, tools in conn.execute("SELECT step, GROUP_CONCAT(tool || ' ' || outcome || ': ' || "
                                  "SUBSTR(inputs_short, 1, 80), '; ') FROM actions GROUP BY step ORDER BY step"):
    lines.append(f"- step {step}: {tools}")
  for r in conn.execute("SELECT step, tool, message, status, resolution FROM errors ORDER BY id"):
    lines.append(f"- error at step {r[0]} ({r[1]}, {r[3]}): {r[2][:120]}" + (f" -> {r[4][:80]}" if r[4] else ""))
  for r in conn.execute("SELECT id, status, note FROM plan_items WHERE note != '' ORDER BY seq"):
    lines.append(f"- plan {r[0]} ({r[1]}): {r[2][:120]}")

  # 2. Capped: the oldest lines go first.
  cap, dropped = max_tokens * CHARS_PER_TOKEN, 0
  while lines and len("\n".join(lines)) > cap:
    lines.pop(0)
    dropped += 1
  head = f"# Summary of the run so far ({dropped} older lines left out)" if dropped else "# Summary of the run so far"
  return head + "\n" + "\n".join(lines) + "\n"
