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
    items with their criteria, the hard requirements, the output files), and the gaps code ranked for the next round,
    never the working conversation.
  - A work item's brief gives its cap and calls left (D-58), and the known gaps of the items it depends on that
    stopped before they were done, to state as assumptions (D-47).
  - The re-plan brief says why nothing can start (D-48); final assembly's brief lists what the deliverable holds,
    the results recorded, and what was never done (D-56).
"""

from __future__ import annotations

import json

from ..deliverables.entities import CheckReport
from ..memory.entities import PlanItem
from ..memory.memory import Memory
from ..memory.source_text import NUMBER_DIFFERS
from .entities import Gap, PlanCheckReport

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
4. The items of pass 1, the draft: plan action=add with kind=work for each, with text (the goal), serves
   ("file/sheet", "file#section", a zip member, a work item, "final message"), steps, inputs, outputs, depends_on,
   criteria, priority and cap (its calls at most, 1 to 15). One draft item per work item, serving that work item only.
The precedence item {precedence} is already in the plan; keep it first (change its cap if you need to).

# Budget
{budget}

# Templates
{templates}

When the plan is complete, answer with one short line and no tool call."""

PLAN_SENT_BACK = """The plan check found these problems; fix them with plan and record, then answer with one short
line and no tool call:
{problems}"""

WORK = """# Work: {item_id} ({phase}), item {position} of {total}
Pass: {pass_name}; cap {cap} calls, {left} left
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
{records}{errors}{gaps}

# The plan
{checklist}"""

REVIEW = """# Review, round {round}
You are reviewing the work in a fresh context. Hold the output against what was recorded:
- each plan item's acceptance criteria;
- each recorded hard requirement;
- the deliverable check (below);
- the register and findings in the output against the recorded requirements and findings.
Open the output files with run (short Python that prints what you check) or read, and the sources with search and
read. Do not change any output. For each problem code's list doesn't already name, add a plan item with plan
action=add, kind=fix, the text, serves, steps, criteria and gap ("kind: why"). Your items are ranked with code's
gaps, and the top few are worked in the next round. When you have checked everything, answer with one short line and
no tool call (or call finish).
{rounds_left}{closing}

# Gaps code ranked for the next round
{gaps}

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


REPLAN = """# Re-plan
No item of the plan can start: each waits for an item that is neither done nor stopped.
{reasons}

Fix the plan with plan action=update (depends_on, status) or add, split or drop items, so work can go on; then answer
with one short line and no tool call. If nothing can start after this, the run goes to final assembly.

# The plan
{checklist}"""

FINAL = """# Final assembly: {calls} calls
All other work has stopped. Only assemble now: write recorded results into the deliverable, finish the report
(include the assumptions made and what wasn't done), write the final message, run check, then call finish with the
final message. Your last call must be finish: leave calls for it. Don't start new work or change the plan. If you
don't call finish, code does, and writes the register, the findings and a report section from the records.

# The deliverable now
{listing}

# Its check
{check}

# Parts still blank
{blank}

# Results recorded (make sure each is in the deliverable)
{results}

# Never done
{not_done}"""


CLOSING = """

Code finds no gaps it can measure, but money and time are left. Check each work item's design against its recorded
requirements (every hard rule it must meet), and the deliverable against every ask in the task's instruction, and
add a fix item for each problem you find. If you add none, the run goes to final assembly."""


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


def plan_brief(precedence_item: str, templates: str, pass1_calls: int, pass1_usd: float, max_cap: int) -> str:
  """The plan step's brief, with pass 1's ceiling in calls and dollars (none without a money limit)."""
  if pass1_calls:
    budget = (f"Pass 1's ceiling is about {pass1_calls} calls (${pass1_usd:.2f}); the caps of its items add up to no "
              f"more than that, each at most {max_cap}. Improvement rounds use the rest of the money and time.")
  else:
    budget = (f"No money limit is set for this run; keep pass 1 small all the same, each cap at most {max_cap}. "
              "Improvement rounds use the rest of the time.")
  return PLAN.format(precedence=precedence_item, templates=templates or "(no file named as a template)",
                     budget=budget)


def plan_sent_back(report: PlanCheckReport) -> str:
  return PLAN_SENT_BACK.format(problems="\n".join(f"- {p}" for p in report.problems))


PLAN2_SENT_BACK = """The plan check found these problems. Fix them and call submit_plan again with the whole plan, then
reply "plan ready":
{problems}"""
PLAN2_STANDING = "Document standing is settled by item I0, already in the plan."
PLAN2_REVIEW = "A review and fixes follow the work."


def plan2_brief(memory: Memory, instruction: str, overview: str, templates: str, usd_left: float | None,
                minutes_left: float) -> str:
  """The plan step's brief with V6_PLAN2 on, in Boopalan's order: the task instruction word for word; the
  deliverables (the templates' paths, formats, sheets and columns: the outputs themselves are named in the
  instruction); the task files with their standing and headings; the requirements already extracted; the budget.
  Put together by concatenation, never str.format: the instruction may hold braces."""
  # 1. The requirements already extracted, counted by document and by work item.
  by_document = memory.conn.execute("SELECT source_document, COUNT(*) FROM records WHERE kind = 'requirement' AND "
                                    "current = 1 GROUP BY source_document ORDER BY source_document").fetchall()
  by_item = memory.conn.execute("SELECT COALESCE(NULLIF(work_item, ''), 'no work item'), COUNT(*) FROM records "
                                "WHERE kind = 'requirement' AND current = 1 GROUP BY 1 ORDER BY 1").fetchall()
  if by_document:
    requirements = ("By document:\n" + "\n".join(f"- {d}: {n}" for d, n in by_document)
                    + "\nBy work item:\n" + "\n".join(f"- {w}: {n}" for w, n in by_item))
  else:
    requirements = "none yet"

  # 2. The budget: money and time left.
  money = f"${usd_left:.2f}" if usd_left is not None else "no money limit set"
  budget = f"Money left: {money}. Time left: {minutes_left:.0f} minutes.\n{PLAN2_REVIEW}"

  # 3. The brief, in order.
  return ("# The task's instruction, word for word\n" + instruction.strip() + "\n\n"
          "# Deliverables\nThe outputs' paths and formats are named in the instruction above. The templates the task "
          "gives, with their sheets and columns:\n" + (templates or "(no file named as a template)") + "\n\n"
          "# Task files\n" + PLAN2_STANDING + "\n" + overview + "\n\n"
          "# Requirements already extracted\n" + requirements + "\n\n"
          "# Budget\n" + budget)


def plan2_sent_back(report: PlanCheckReport) -> str:
  return PLAN2_SENT_BACK.format(problems="\n".join(f"- {p}" for p in report.problems))


def work_brief(memory: Memory, item: PlanItem, phase: str, cap: int, notice: str = "") -> str:
  """The item's goal, steps, inputs, outputs, criteria and cap, the records it needs, any open errors, and the known
  gaps of the items it waits for that stopped; notice: a line from the loop (pass 1's minimal draft)."""
  # 1. The records it needs.
  lines = item_records(memory, item)

  # 2. Open errors, carried over from earlier stretches.
  errors = [f"- {r['tool']}: {r['message'][:200]}" for r in memory.conn.execute(
      "SELECT tool, message FROM errors WHERE status = 'open' ORDER BY id")]

  # 3. The known gaps of the items it depends on that stopped before they were done (D-47).
  stopped = [memory.plan_item(d) for d in item.depends_on]
  gaps = [f"- {s.item_id} ({s.text[:80]}): {s.note[:200] or 'stopped at its cap'}" for s in stopped
          if s is not None and s.status == "blocked"]

  # 4. Where it stands in the plan, and the plan as a checklist.
  items = [i for i in memory.plan_items() if i.kind in ("work", "fix")]
  position = next((n for n, i in enumerate(items, 1) if i.item_id == item.item_id), len(items))
  marks = {"done": "x", "in progress": ">", "blocked": "!", "pending": " "}
  checklist = [f"[{marks.get(i.status, ' ')}] {i.item_id} ({i.status}): {i.text[:90]}" for i in items]
  return WORK.format(item_id=item.item_id, phase=phase, position=position, total=len(items), text=item.text,
                     pass_name=item.pass_name or "-", cap=cap, left=max(0, cap - item.calls_used),
                     checklist=capped(checklist, LIST_TOKENS, "use list or query for the rest"), serves=", ".join(map(str, item.serves)) or "-",
                     steps=numbered(item.steps), inputs=", ".join(map(str, item.inputs)) or "-",
                     outputs=", ".join(map(str, item.outputs)) or "-", criteria=numbered(item.criteria),
                     note=(f"Note: {item.note}\n" if item.note else "") + (f"{notice}\n" if notice else ""),
                     records=capped(lines, RECORDS_TOKENS, "use search, list or query for more"),
                     errors=("\n\n# Open errors\n" + "\n".join(errors)) if errors else "",
                     gaps=("\n\n# Known gaps (items this one waits for stopped before they were done: work from what "
                           "is recorded, and state these as assumptions in the report)\n" + "\n".join(gaps))
                     if gaps else "")


def item_records(memory: Memory, item: PlanItem) -> list[str]:
  """The records an item needs, one line each: those of its work items and served parts, those its inputs name (by
  id or by kind), and the task-wide ones (no work item)."""
  wanted = {s.strip() for s in [item.work_item, *item.serves] if str(s).strip()}
  names = [str(i).strip() for i in item.inputs]
  kinds = [n.lower().rstrip("s").replace(" ", "_") for n in names]
  rows = memory.conn.execute(
      "SELECT id, kind, work_item, wording, source_document, source_page FROM records WHERE current = 1 "
      "AND kind NOT IN ('precedence', 'precedence_none') ORDER BY row").fetchall()
  return [f"- {r['id']} [{r['kind']}{', ' + r['work_item'] if r['work_item'] else ''}] {(r['wording'] or '')[:160]}"
          + (f" ({r['source_document']} {r['source_page']})" if r["source_document"] else "")
          for r in rows if r["work_item"] in wanted or r["id"] in names or r["kind"] in kinds or not r["work_item"]]


def review_brief(memory: Memory, parts: list[str], spec_text: str, report: CheckReport, listing: str,
                 round_number: int, gaps: list[Gap] | None = None, closing: bool = False) -> str:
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
  left = "Rounds go on while money and time last, and end when no gaps remain or two rounds close none."
  ranked = [f"{n}. {g.label}" for n, g in enumerate(gaps or [], 1)]
  return REVIEW.format(round=round_number, rounds_left=left, closing=CLOSING if closing else "", spec=f"{spec_text}\nParts: {', '.join(parts) or '-'}",
                       gaps=capped(ranked, LIST_TOKENS, "the rest come after these"),
                       check=check, plan=capped(plan, LIST_TOKENS, "use list or query for more"),
                       requirements=capped(hard, LIST_TOKENS, "use list or query for more"), listing=listing)


def replan_brief(memory: Memory, waiting: list[PlanItem]) -> str:
  """Why nothing can start: each waiting item with what it waits for (neither done nor stopped, or no such item)."""
  # 1. Each waiting item's unmet dependencies.
  reasons = []
  for item in waiting:
    unmet = []
    for dependency in item.depends_on:
      other = memory.plan_item(dependency)
      if other is None:
        unmet.append(f"{dependency} (no such item)")
      elif other.status not in ("done", "blocked"):
        unmet.append(f"{dependency} ({other.status}{', not in this pass' if other.pass_name != item.pass_name else ''})")
    reasons.append(f"- {item.item_id} ({item.text[:80]}) waits for {', '.join(unmet) or 'nothing it names'}")

  # 2. The plan as a checklist.
  marks = {"done": "x", "in progress": ">", "blocked": "!", "pending": " "}
  checklist = [f"[{marks.get(i.status, ' ')}] {i.item_id} ({i.status}, {i.pass_name or 'proposed'}): {i.text[:90]}"
               for i in memory.plan_items() if i.kind in ("work", "fix")]
  return REPLAN.format(reasons="\n".join(reasons), checklist=capped(checklist, LIST_TOKENS, "use list for the rest"))


def final_brief(memory: Memory, calls: int, listing: str, report: CheckReport, blank: list[str]) -> str:
  """Final assembly's brief: the deliverable as it is, its check, its blank parts, the results recorded, and what was
  never done."""
  # 1. The check's blocking problems.
  check = "\n".join(f"- {p.output}: {p.kind}: {p.detail[:200]}" for p in report.problems if p.blocking) or "no problems"

  # 2. The results recorded: calculations and decisions, newest last.
  results = [f"- {r['id']} [{r['kind']}{', ' + r['work_item'] if r['work_item'] else ''}] {(r['wording'] or '')[:160]}"
             for r in memory.conn.execute("SELECT id, kind, work_item, wording FROM records WHERE current = 1 AND "
                                          "kind IN ('calculation', 'decision') ORDER BY row")]

  # 3. What was never done.
  not_done = [f"- {i.item_id} ({i.status}): {i.text[:120]}" for i in memory.plan_items()
              if i.kind in ("work", "fix") and i.status != "done"]
  return FINAL.format(calls=calls, listing=listing, check=check, blank="\n".join(f"- {b}" for b in blank) or "none",
                      results=capped(results, RECORDS_TOKENS, "use list or query for the rest"),
                      not_done=capped(not_done, LIST_TOKENS, "use list for the rest"))
