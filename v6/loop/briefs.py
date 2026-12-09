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

"""The brief that opens each stretch of calls: the plan step, one plan item, or one review (the v6 design's "what
each call contains", part 2). It is the stretch's first message, after the fixed opening, so it is cached for the
rest of the stretch.

Decisions:
  - A work item's brief carries the records it needs from memory: those for its work items and served parts, those
    named in its inputs (by id or by kind), and the task-wide ones (no work item), capped at about 2,500 tokens with
    a note to search or list for more. Later items get what earlier ones learned this way, not from old
    conversation.
  - The review's brief carries what the review checks against (the spec and its parts, the check report, the plan
    items with their criteria, the hard requirements, the output files), never the working conversation.
"""

from __future__ import annotations

import json

from ..deliverables.entities import CheckReport
from ..memory.entities import PlanItem
from ..memory.memory import Memory
from ..memory.source_text import NUMBER_DIFFERS
from .entities import PlanCheckReport

CHARS_PER_TOKEN = 4
RECORDS_TOKENS = 2500
LIST_TOKENS = 2500

PLAN = """# Plan step
The first user message is the task's instruction (its instruction.md), word for word: plan the work it asks for.
The file list under it shows every document with its headings; the templates are below. Plan from these, reading
only to confirm with short searches. This should take one or two calls.

Record, in this order:
1. The deliverable spec: record kind=deliverable for every output the task asks for (the exact path, the format, and
   expected: template, members, sheets, sections, columns, live_formulas, and rows for the rows the task requires,
   each given by the values of the sheet's first columns), and "final message" when the task asks for one.
2. The work items the task names: record kind=work_item for each (item_id as the task names it).
3. The approach: plan action=add with kind=plan and text = the overall method in a few lines.
4. The items: plan action=add with kind=work for each, with text (the goal), serves ("file/sheet", "file#section", a
   zip member, a work item, "final message"), steps, inputs, outputs, depends_on, criteria and priority.
The precedence item {precedence} is already in the plan; keep it first.

# Templates
{templates}

When the plan is complete, answer with one short line and no tool call."""

PLAN_SENT_BACK = """The plan check found these problems; fix them with plan and record, then answer with one short
line and no tool call:
{problems}"""

WORK = """# Work: {item_id} ({phase}), item {position} of {total}
Goal: {text}
Serves: {serves}
Steps:
{steps}
Inputs: {inputs}
Outputs: {outputs}
Acceptance criteria:
{criteria}
{note}
Work on this item only; refine its steps with plan action=update if what you read changes them, and add, split or
reorder items with a reason when you find more work. Record what you learn as you go: later items get it from
memory, not from this conversation. When the criteria are met, update this item to status done with a short note
of what it produced (or to blocked, with the reason). When the whole deliverable is built and check passes, call
finish.

# Records this item needs
{records}{errors}

# The plan
{checklist}"""

REVIEW = """# Review, round {round}
You are reviewing the work in a fresh context. Hold the output against what was recorded:
- each plan item's acceptance criteria;
- each recorded hard requirement;
- the deliverable check (below);
- the register and findings in the output against the recorded requirements and findings.
Open the output files with run (short Python that prints what you check) or read, and the sources with search and
read. Do not change any output. For each problem, add a plan item with plan action=add, kind=fix, the text, serves,
steps, criteria and depends_on; it goes to the top of the plan. When you have checked everything, answer with one
short line and no tool call (or call finish). No fix items means the work is handed in.
{rounds_left}

# Deliverable spec and parts
{spec}

# Deliverable check
{check}

# Plan items
{plan}

# Hard requirements
{requirements}

# Output files
{listing}"""


def capped(lines: list[str], tokens: int, more: str) -> str:
  """The lines that fit in the cap, with a note of how many were left out."""
  out, used = [], 0
  for line in lines:
    if used + len(line) > tokens * CHARS_PER_TOKEN:
      out.append(f"[{len(lines) - len(out)} more left out; {more}]")
      break
    out.append(line)
    used += len(line) + 1
  return "\n".join(out) or "(none)"


def numbered(values: list[object]) -> str:
  return "\n".join(f"{n}. {v if isinstance(v, str) else json.dumps(v)}" for n, v in enumerate(values, 1)) or "(none)"


def plan_brief(precedence_item: str, templates: str) -> str:
  return PLAN.format(precedence=precedence_item, templates=templates or "(no file named as a template)")


def plan_sent_back(report: PlanCheckReport) -> str:
  return PLAN_SENT_BACK.format(problems="\n".join(f"- {p}" for p in report.problems))


def work_brief(memory: Memory, item: PlanItem, phase: str) -> str:
  """The item's goal, steps, inputs, outputs and criteria, the records it needs, and any open errors."""
  # 1. The records it needs.
  wanted = {s.strip() for s in [item.work_item, *item.serves] if str(s).strip()}
  names = [str(i).strip() for i in item.inputs]
  kinds = [n.lower().rstrip("s").replace(" ", "_") for n in names]
  rows = memory.conn.execute(
      "SELECT id, kind, work_item, wording, source_document, source_page FROM records WHERE current = 1 "
      "AND kind NOT IN ('precedence', 'precedence_none') ORDER BY row").fetchall()
  lines = [f"- {r['id']} [{r['kind']}{', ' + r['work_item'] if r['work_item'] else ''}] {(r['wording'] or '')[:160]}"
           + (f" ({r['source_document']} {r['source_page']})" if r["source_document"] else "")
           for r in rows if r["work_item"] in wanted or r["id"] in names or r["kind"] in kinds or not r["work_item"]]

  # 2. Open errors, carried over from earlier stretches.
  errors = [f"- {r['tool']}: {r['message'][:200]}" for r in memory.conn.execute(
      "SELECT tool, message FROM errors WHERE status = 'open' ORDER BY id")]

  # 3. Where it stands in the plan, and the plan as a checklist.
  items = [i for i in memory.plan_items() if i.kind in ("work", "fix")]
  position = next((n for n, i in enumerate(items, 1) if i.item_id == item.item_id), len(items))
  marks = {"done": "x", "in progress": ">", "blocked": "!", "pending": " "}
  checklist = [f"[{marks.get(i.status, ' ')}] {i.item_id} ({i.status}): {i.text[:90]}" for i in items]
  return WORK.format(item_id=item.item_id, phase=phase, position=position, total=len(items), text=item.text,
                     checklist=capped(checklist, LIST_TOKENS, "use list or query for the rest"), serves=", ".join(map(str, item.serves)) or "-",
                     steps=numbered(item.steps), inputs=", ".join(map(str, item.inputs)) or "-",
                     outputs=", ".join(map(str, item.outputs)) or "-", criteria=numbered(item.criteria),
                     note=f"Note: {item.note}\n" if item.note else "",
                     records=capped(lines, RECORDS_TOKENS, "use search, list or query for more"),
                     errors=("\n\n# Open errors\n" + "\n".join(errors)) if errors else "")


def review_brief(memory: Memory, parts: list[str], spec_text: str, report: CheckReport, listing: str,
                 round_number: int) -> str:
  """What the review checks against: the spec, the check report, the plan, the hard requirements, the outputs."""
  # 1. The check report and the plan items with their criteria.
  # Decision (D-36): records flagged "number differs from page" reach the review even when the check passes, so it
  # can check each against its page; the other notes still show only with a failing check, as before.
  shown = report.problems if not report.ok else [p for p in report.problems if p.kind == NUMBER_DIFFERS]
  check = "\n".join(f"- {p.output}: {p.kind}: {p.detail}" for p in shown) or "no problems"
  plan = [f"- {i.item_id} [{i.kind}, {i.status}] {i.text[:120]} | serves: {', '.join(map(str, i.serves))} | "
          f"criteria: {'; '.join(map(str, i.criteria))[:300]}" for i in memory.plan_items() if i.kind in ("work", "fix")]

  # 2. The hard requirements, with their status.
  hard = [f"- {r['id']} [{r['work_item'] or 'task'}, {r['status']}] {r['source_document']} {r['clause']}: "
          f"{(r['text'] or r['wording'] or '')[:200]}"
          for r in memory.conn.execute("SELECT id, work_item, status, wording, source_document, clause, "
                                       "json_extract(fields, '$.source_text') AS text FROM records WHERE kind = "
                                       "'requirement' AND current = 1 AND json_extract(fields, '$.hard') = 1 ORDER BY row")]
  left = ("Fix items you add, and every plan item not yet done, are worked on in the next round, while calls "
          "remain.")
  return REVIEW.format(round=round_number, rounds_left=left, spec=f"{spec_text}\nParts: {', '.join(parts) or '-'}",
                       check=check, plan=capped(plan, LIST_TOKENS, "use list or query for more"),
                       requirements=capped(hard, LIST_TOKENS, "use list or query for more"), listing=listing)
