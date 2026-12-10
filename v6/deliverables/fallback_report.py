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

"""write_fallback_section: when final assembly doesn't finish, code adds a section to the report listing the
requirements applied, the findings, the assumptions and what wasn't done, from the records (D-56). The register and
the findings list are written by their own writers at hand-in.

Decisions:
  - The section goes at the end of the spec's Markdown or text report (one whose name says report, else the first);
    with none (a Word report, or no report), it goes in the final message instead: code doesn't edit Word files.
  - Requirements applied are those a calculation or decision names, and those whose status is applied or met.
  - Assumptions are the known gaps of the items that stopped before they were done (D-47); what wasn't done is every
    work or fix item not done.
  - Each list is capped at 40 lines, with a count of the rest.
"""

from __future__ import annotations

import json
import posixpath
from typing import Any

from ..memory.memory import Memory
from .entities import DeliverableSpec, FallbackResult

HEADING = "## Run notes (written by code at hand-in)"
MAX_LINES = 40


async def write_fallback_section(spec: DeliverableSpec, memory: Memory, session: Any) -> FallbackResult:
  """Adds the section to the report; what was written and where ("" when it must go in the final message)."""
  section = fallback_text(memory)
  # 1. The report: a Markdown or text output, one named as a report first.
  texts = [o for o in spec.outputs if o.format in ("md", "txt")]
  target = next((o for o in texts if "report" in posixpath.basename(o.name).lower()), texts[0] if texts else None)
  if target is None:
    return FallbackResult(section=section, note="no Markdown or text report: the section goes in the final message")

  # 2. Appended to what is there.
  try:
    existing = (await session.read_file(target.name)).decode("utf-8", "replace")
  except Exception:  # pylint: disable=broad-except
    existing = ""
  try:
    await session.write_file(target.name, (existing.rstrip("\n") + "\n\n" + section).lstrip("\n"))
  except Exception as exc:  # pylint: disable=broad-except
    return FallbackResult(section=section, note=f"not written: {type(exc).__name__}: {exc}")
  return FallbackResult(file=target.name, section=section)


def fallback_text(memory: Memory) -> str:
  """The section: requirements applied, findings, assumptions, what wasn't done."""
  # 1. Requirements applied: named by a calculation or decision, or marked applied or met.
  named = set()
  for (fields,) in memory.conn.execute("SELECT fields FROM records WHERE kind IN ('calculation', 'decision') "
                                       "AND current = 1"):
    named |= {str(i) for i in json.loads(fields or "{}").get("requirements") or []}
  applied = [f"- {r[0]} ({r[1]} {r[2]}): {(r[3] or '')[:200]}" for r in memory.conn.execute(
      "SELECT id, source_document, clause, wording, status FROM records WHERE kind = 'requirement' AND current = 1 "
      "ORDER BY row") if r[0] in named or r[4] in ("applied", "met")]

  # 2. Findings, with what was used.
  findings = []
  for record_id, fields in memory.conn.execute("SELECT id, fields FROM records WHERE kind = 'finding' AND current = 1 "
                                               "ORDER BY row"):
    values = json.loads(fields or "{}")
    used = f" Used: {values['decision']}." if values.get("decision") else ""
    findings.append(f"- {record_id}: {str(values.get('conflict', ''))[:250]}.{used}")

  # 3. Assumptions (the known gaps of items that stopped), and what wasn't done.
  items = [i for i in memory.plan_items() if i.kind in ("work", "fix")]
  assumptions = [f"- {i.text[:150]}: {i.note[:200]}" for i in items if i.status == "blocked" and i.note]
  not_done = [f"- {i.text[:200]} ({i.status})" for i in items if i.status != "done"]

  parts = [HEADING]
  for title, lines in (("Requirements applied", applied), ("Findings", findings), ("Assumptions", assumptions),
                       ("Not done", not_done)):
    shown = lines[:MAX_LINES] + ([f"- ... and {len(lines) - MAX_LINES} more"] if len(lines) > MAX_LINES else [])
    parts.append(f"### {title}\n" + ("\n".join(shown) or "- none"))
  return "\n\n".join(parts) + "\n"
