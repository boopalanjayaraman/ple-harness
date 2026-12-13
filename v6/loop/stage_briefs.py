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

"""The briefs of the stages with V6_PLAN2 on (Stage prompts (draft), Dec 13): each carries exactly what its prompt's
"What you are given" lists, in that order, and nothing about passes, rounds or caps.

Decisions:
  - Money and time left go only where the prompt lists them (work); the work brief adds "A review and fixes follow the
    work." Final assembly is told its calls left, as its prompt lists.
  - A fix item's gap is stored on the item as "kind: problem | evidence: ... | fix: ..." (code makes it from the
    review's gap) and shown as the gap it must close.
  - Lists are capped like the other briefs (capped), with a note to search, list or query for the rest.
  - Code's evidence for the review comes from code's checks: the check report (blocking problems and other notes), the
    untraced numbers, the facts that disagree, the requirements whose limits failed, and what isn't covered (governing
    documents without requirements, cited clauses or names not recorded or resolved).
"""

from __future__ import annotations

from ..deliverables.entities import CheckReport, DeliverableSpec, UntracedNumber
from ..intake.overview import HEADING_CHARS, document_headings
from ..memory.entities import FactConflict, PlanItem
from ..memory.memory import Memory
from ..memory.plan import plan_order
from .briefs import LIST_TOKENS, RECORDS_TOKENS, capped, item_records, numbered

FOLLOW_UP = "A review and fixes follow the work."
NOT_COVERED = ("governing document without requirements", "cited clause not recorded", "cited name not resolved yet")
MARKS = {"done": "x", "in progress": ">", "blocked": "!", "pending": " "}
DOCUMENT_TOKENS = 8000
CHARS_PER_TOKEN = 4


def money_and_time(usd_left: float | None, minutes_left: float) -> str:
  money = f"${usd_left:.2f}" if usd_left is not None else "no money limit set"
  return f"Money left: {money}. Time left: {minutes_left:.0f} minutes."


def one_line(text: object, chars: int) -> str:
  """A text on one line (a page's words keep their line breaks), cut short."""
  return " ".join(str(text or "").split())[:chars]


def in_order(memory: Memory) -> list[PlanItem]:
  """The work and fix items in the order the loop takes them: priority 1 first, then the oldest."""
  return [i for i in plan_order(memory.conn, lowest_first=True) if i.kind in ("work", "fix")]


def stage_records(memory: Memory, item: PlanItem) -> list[str]:
  """The records an item needs (briefs.item_records), and the requirements of its work item where a requirement
  names several work items at once ("C01, C02, C03")."""
  lines = item_records(memory, item)
  if item.work_item:
    for r in memory.conn.execute("SELECT id, work_item, wording, source_document, clause FROM records WHERE current = 1 "
                                 "AND kind = 'requirement' AND work_item LIKE ? ORDER BY row", (f"%{item.work_item}%",)):
      names = [w.strip() for w in str(r["work_item"]).split(",")]
      if item.work_item in names and len(names) > 1:
        lines.append(f"- {r['id']} [requirement, {r['work_item']}] {one_line(r['wording'], 160)} "
                     f"({r['source_document']} {r['clause'] or ''})".rstrip())
  return [one_line(line, 400) for line in lines]


def checklist(memory: Memory) -> str:
  """The plan as a checklist, each item with its status, in the order the loop takes them."""
  lines = [f"[{MARKS.get(i.status, ' ')}] {i.item_id} ({i.status}): {one_line(i.text, 90)}" for i in in_order(memory)]
  return capped(lines, LIST_TOKENS, "use list or query for the rest")


def work2_brief(memory: Memory, item: PlanItem, usd_left: float | None, minutes_left: float) -> str:
  """The item, its gap (a fix item), the records it needs, the plan, and money and time left."""
  # 1. The item.
  parts = [f"# The item\n{item.item_id}: {item.text}\nWork item: {item.work_item or 'shared'}\n"
           f"Requirements it applies: {', '.join(map(str, item.inputs)) or 'none named'}\n"
           f"Steps:\n{numbered(item.steps)}\nParts it writes: {', '.join(map(str, item.outputs)) or '-'}\n"
           f"done_when:\n{numbered(item.criteria)}"]
  # 2. A fix item's gap, with its evidence.
  if item.kind == "fix" and item.gap:
    parts.append("# The gap it must close\n" + item.gap)
  # 3. The records it needs; the plan; money and time.
  parts.append("# Records it needs\n" + capped(stage_records(memory, item), RECORDS_TOKENS,
                                                "use search, list and get for more"))
  parts.append("# The plan\n" + checklist(memory))
  parts.append("# Money and time left\n" + money_and_time(usd_left, minutes_left) + "\n" + FOLLOW_UP)
  return "\n\n".join(parts)


def spec_text(spec: DeliverableSpec) -> str:
  """The deliverable spec: files, sheets with their columns, sections, members, required rows."""
  lines = []
  for output in spec.outputs:
    lines.append(f"- {output.name} ({output.format})")
    lines += [f"    sheet {s.name}: {', '.join(s.header) or '(columns from the template)'}"
              + (f"; required rows: {', '.join('/'.join(r) for r in s.rows[:20])}" if s.rows else "")
              for s in output.sheets]
    lines += [f"    columns: {', '.join(output.columns)}"] if output.columns else []
    lines += [f"    section: {s}" for s in output.sections]
    lines += [f"    member: {m}" for m in output.members]
  if spec.final_message_required:
    lines.append("- final message")
  return "\n".join(lines) or "(no deliverable recorded)"


def review2_brief(memory: Memory, instruction: str, spec: DeliverableSpec, report: CheckReport,
                  untraced: list[UntracedNumber], conflicts: list[FactConflict], listing: str) -> str:
  """The task instruction, the spec, the plan items with done_when and report, the requirements with their page's
  words, code's evidence, and the deliverable's files."""
  # 1. The plan items, each with its done_when and its report (the done note).
  items = [f"- {i.item_id} [{i.kind}, {i.status}] {one_line(i.text, 120)} | done_when: "
           f"{one_line('; '.join(map(str, i.criteria)), 300)} | report: {one_line(i.note, 400) or '-'}"
           for i in in_order(memory)]

  # 2. The requirements, each with the words of its page.
  requirements = [f"- {r['id']} [{r['work_item'] or 'task'}, {r['status']}] {r['source_document']} {r['clause'] or ''}: "
                  f"{one_line(r['text'] or r['wording'], 240)}" + (f" ({r['value']} {r['unit'] or ''}".rstrip() + ")"
                                                                   if r["value"] not in (None, "") else "")
                  for r in memory.conn.execute(
                      "SELECT id, work_item, status, wording, source_document, clause, json_extract(fields, "
                      "'$.source_text') AS text, json_extract(fields, '$.value') AS value, json_extract(fields, "
                      "'$.unit') AS unit FROM records WHERE kind = 'requirement' AND current = 1 ORDER BY row")]

  # 3. Code's evidence.
  problems = [f"- {p.output}: {p.kind}: {p.detail[:300]}" for p in report.problems if p.kind not in NOT_COVERED]
  covered = [f"- {p.kind}: {p.detail[:400]}" for p in report.problems if p.kind in NOT_COVERED]
  numbers = [f"- {n.output} {n.location} = {n.value:g}" + (f" ({n.work_item})" if n.work_item else "") for n in untraced]
  disagree = [f"- {c.name} ({c.unit}{', ' + c.work_item if c.work_item else ''}): {c.first_id} {c.first_value} in "
              f"{c.first_document}; {c.second_id} {c.second_value} in {c.second_document}" for c in conflicts]
  failed = [f"- {r[0]} [{r[1] or 'task'}] {(r[2] or '')[:200]}" for r in memory.conn.execute(
      "SELECT id, work_item, wording FROM records WHERE kind = 'requirement' AND current = 1 AND status = 'failed' "
      "ORDER BY row")]
  evidence = ("## The check report\n" + ("\n".join(problems) or "no problems") +
              "\n\n## Numbers in the deliverable no record produced\n" +
              capped(numbers, LIST_TOKENS, "the rest are of the same kind") +
              "\n\n## Recorded facts that disagree\n" + ("\n".join(disagree) or "none") +
              "\n\n## Requirement limits that failed\n" + ("\n".join(failed) or "none") +
              "\n\n## Documents or sections not covered\n" + ("\n".join(covered) or "none"))

  # 4. In the prompt's order.
  return ("# The task's instruction, word for word\n" + instruction.strip() + "\n\n"
          "# The deliverable spec\n" + spec_text(spec) + "\n\n"
          "# The plan items\n" + capped(items, LIST_TOKENS, "use list or query for the rest") + "\n\n"
          "# The requirements recorded\n" + capped(requirements, RECORDS_TOKENS, "use list or query for the rest") +
          "\n\n# Code's evidence\n" + evidence + "\n\n"
          "# The deliverable's files\n" + listing)


def final2_brief(memory: Memory, listing: str, report: CheckReport, blank: list[str], not_in: list[str],
                 open_gaps: list[str], calls: int) -> str:
  """The deliverable's files and check report, blank parts, results not yet in it, open gaps and blocked items, and
  the calls left."""
  check = "\n".join(f"- {p.output}: {p.kind}: {p.detail[:200]}" for p in report.problems if p.blocking) or "no problems"
  blocked = [f"- {i.item_id} (blocked): {i.text[:100]}: {i.note[:200]}" for i in memory.plan_items()
             if i.kind in ("work", "fix") and i.status == "blocked"]
  return ("# The deliverable's files\n" + listing + "\n\n# Its check report\n" + check + "\n\n"
          "# Parts still blank\n" + ("\n".join(f"- {b}" for b in blank) or "none") + "\n\n"
          "# Results recorded but not yet in the deliverable\n" + (capped(not_in, RECORDS_TOKENS, "use list for the "
                                                                          "rest") or "none") + "\n\n"
          "# Open gaps from the last review, and blocked items\n" + ("\n".join(open_gaps + blocked) or "none") +
          "\n\n# Calls left\n" + str(calls))


def replan2_brief(memory: Memory) -> str:
  """The plan, each item with its status, what it waits for, and each blocked item's reason."""
  items = {i.item_id: i for i in in_order(memory)}
  lines = []
  for item in items.values():
    waits = [f"{d} ({items[d].status if d in items else 'no such item'})" for d in item.depends_on
             if d not in items or items[d].status != "done"]
    lines.append(f"- {item.item_id} [{item.status}] {item.text[:100]}" + (f" | waits for: {', '.join(waits)}" if waits
                                                                              else "")
                 + (f" | blocked: {item.note[:200]}" if item.status == "blocked" else ""))
  return "# The plan\n" + capped(lines, LIST_TOKENS, "use list for the rest")


def precedence2_brief(memory: Memory, instruction: str) -> str:
  """The task instruction, and the task's documents with their titles, revisions, dates and section titles."""
  rows = memory.conn.execute("SELECT id, path, title, revision, date FROM documents ORDER BY path").fetchall()
  headings = {r["id"]: document_headings(memory, r["id"], r["title"] or "") for r in rows}
  # The documents, with fewer section titles per file while the list is too long.
  for per_file in (12, 6, 3, 0):
    lines = []
    for r in rows:
      lines.append(f"- {r['path']} | {(r['title'] or '')[:80]} | revision {r['revision'] or '-'} | {r['date'] or '-'}")
      shown = [h[:HEADING_CHARS] for h in headings[r["id"]][:per_file]]
      if shown:
        lines.append("    sections: " + " · ".join(shown))
    text = "\n".join(lines)
    if len(text) <= DOCUMENT_TOKENS * CHARS_PER_TOKEN:
      break
  return "# The task's instruction, word for word\n" + instruction.strip() + "\n\n# The task's documents\n" + text
