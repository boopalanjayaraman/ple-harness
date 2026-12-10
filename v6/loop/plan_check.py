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

"""The code check of the plan's shape (the v6 design's plan step), run when the plan step ends and on every later
change to the plan.

The plan passes when:
  1. the approach is recorded (a plan item of kind plan) and at least one deliverable is recorded;
  2. every deliverable part (each sheet, each section, each zip member without its own entry, the final message
     where asked) and every recorded work item is served by at least one work item of the plan;
  3. every work or fix item has steps and acceptance criteria;
  4. every input an item needs is produced by an earlier item (earlier in the queue's order, or one it depends on)
     or exists already (a task file, a record id, a kind of record already recorded, the task instruction);
  5. requirements are recorded before design: some item records requirements, and every item serving a work item
     comes after an item that records requirements for that work item or for the whole task;
  6. when the spec has a register, a "resolve citations" item comes after every recording item (PRD-11 item 14), and
     requirements are recorded by group: some recording item (its outputs name
     requirements) covers each of design criteria, project documents, methods and governance, and cost basis when the
     deliverable prices anything (a part or column naming cost, usd, price or rate). The register itself is written
     by code from the records, so no item has to build it;
  7. pass 1 drafts every work item (D-54, D-59): each recorded work item has a draft item (one of pass 1's items
     that serves that work item and no other); every pass 1 item has a cap of 1 to 15 calls, and the caps add up to
     no more than pass 1's ceiling in calls, when the run has a money limit.

Decisions:
  - Names are matched loosely (case and spacing ignored; a part matches its full name "file/sheet" or the sheet or
    section name alone; an input matches an output that contains it or that it contains), so the check catches
    missing work, not wording.
  - Items already done are checked like the rest; blocked items count as present (a reason was given).
"""

from __future__ import annotations

import os
import re

from ..deliverables.entities import DeliverableSpec
from ..memory.entities import PlanItem
from ..memory.memory import Memory
from .entities import PlanCheckReport

FINAL_MESSAGE = "final message"
# The groups of governing documents requirements are recorded from when there is a register, with the words that name
# each in an item (the plan instructions' groups (a) to (e)).
RECORDING_GROUPS = {"design criteria": ("design criteria", "criteria", "codes", "standards"),
                    "project documents": ("project document",),
                    "methods": ("method",),
                    "cost basis": ("cost basis",),
                    "governance": ("governance", "precedence")}
PRICING_WORDS = ("cost", "usd", "price", "rate")
ALWAYS_THERE = ("task instruction", "instruction", "task files", "templates", "file overview")
MAX_CAP = 15   # an item's calls at most (the loop's item cap)


def norm(text: object) -> str:
  return re.sub(r"\s+", " ", str(text)).strip().lower()


def deliverable_parts(spec: DeliverableSpec) -> list[str]:
  """Each part the plan must cover, named as "file/sheet", "file#section", a zip member, a file, or the final
  message."""
  # 1. Outputs recorded on their own (a zip's members among them are covered by their own parts).
  parts: list[str] = []
  own = {os.path.basename(o.name) for o in spec.outputs}
  for output in spec.outputs:
    base = os.path.basename(output.name)
    if output.sheets:
      parts += [f"{base}/{s.name}" for s in output.sheets]
    elif output.sections:
      parts += [f"{base}#{s}" for s in output.sections]
    elif output.members:
      parts += [m for m in output.members if os.path.basename(m) not in own]
    else:
      parts.append(base)

  # 2. The final message, where the task asks for one.
  if spec.final_message_required:
    parts.append(FINAL_MESSAGE)
  return parts


def serves_part(item: PlanItem, part: str) -> bool:
  """True when the item names the part, or its sheet or section alone."""
  names = {norm(s) for s in item.serves}
  short = re.split(r"[/#]", part, maxsplit=1)[-1]
  return norm(part) in names or norm(short) in names


def serves_work_item(item: PlanItem, work_item: str) -> bool:
  return norm(work_item) in {norm(s) for s in item.serves} | {norm(item.work_item)}


def matches(need: str, made: str) -> bool:
  """An input matches an output that contains it, or that it contains."""
  need, made = norm(need), norm(made)
  return bool(need) and bool(made) and (need in made or made in need)


def check_plan(memory: Memory, spec: DeliverableSpec, pass1_calls: int = 0, max_cap: int = MAX_CAP) -> PlanCheckReport:
  """The plan against the rules above; the reasons it fails, in words for the model. pass1_calls: pass 1's ceiling
  in calls (0: none known, so the caps' sum isn't checked)."""
  items = memory.plan_items()
  work = [i for i in items if i.kind in ("work", "fix")]
  work_items = [r[0] for r in memory.conn.execute(
      "SELECT DISTINCT work_item FROM records WHERE kind = 'work_item' AND current = 1 AND work_item != ''")]
  report = PlanCheckReport(parts=deliverable_parts(spec), work_items=work_items)

  # 1. The approach and the deliverable spec.
  if not any(i.kind == "plan" and i.text.strip() for i in items):
    report.problems.append("no approach recorded: add a plan item of kind plan whose text is the approach")
  if not spec.outputs and not spec.final_message_required:
    report.problems.append("no deliverable recorded: record kind=deliverable for every output the task asks for")

  # 2. Every deliverable part and work item served by an item.
  missing_parts = [p for p in report.parts if not any(serves_part(i, p) for i in work)]
  if missing_parts:
    report.problems.append("no item serves these deliverable parts (name them in an item's serves): "
                           + ", ".join(missing_parts))
  missing_items = [w for w in work_items if not any(serves_work_item(i, w) for i in work)]
  if missing_items:
    report.problems.append("no item serves these work items: " + ", ".join(missing_items))

  # 3. Steps and acceptance criteria on every item.
  for item in work:
    if not item.steps:
      report.problems.append(f"{item.item_id} has no steps (each naming the tool or script to use)")
    if not item.criteria:
      report.problems.append(f"{item.item_id} has no acceptance criteria")

  # 4. Every input produced earlier or there already; 5. requirements before design.
  report.problems += unproduced_inputs(memory, work)
  report.problems += design_before_requirements(work, work_items)
  if any(o.register is not None for o in spec.outputs):
    report.problems += missing_recording_groups(spec, work)

  # 7. Pass 1 drafts every work item, within its caps and its ceiling.
  report.problems += draft_problems(work, work_items, pass1_calls, max_cap)
  return report


def drafted_work_item(item: PlanItem, work_items: list[str]) -> str:
  """The one work item the item serves, or "" when it serves none or several."""
  served = [w for w in work_items if serves_work_item(item, w)]
  return served[0] if len(served) == 1 else ""


def draft_problems(work: list[PlanItem], work_items: list[str], pass1_calls: int, max_cap: int) -> list[str]:
  """Rule 7: a draft item per work item, a cap on every pass 1 item, and the caps within pass 1's ceiling."""
  drafts = [i for i in work if i.pass_name == "draft"]
  problems = []
  # 1. A draft item for every work item, serving it alone.
  drafted = {drafted_work_item(i, work_items) for i in drafts}
  undrafted = [w for w in work_items if w not in drafted]
  if undrafted:
    problems.append("pass 1 drafts every work item: add one item per work item that gives it a quick, complete "
                    "answer with real values in the deliverable (serving that work item only), for: "
                    + ", ".join(undrafted))

  # 2. Every pass 1 item capped, within the item cap.
  for item in drafts:
    if not 1 <= item.cap <= max_cap:
      problems.append(f"{item.item_id} needs a cap: its calls at most, from 1 to {max_cap} (plan action=update, "
                      "fields cap)")

  # 3. The caps within pass 1's ceiling.
  total = sum(i.cap for i in drafts)
  if pass1_calls and total > pass1_calls:
    problems.append(f"pass 1's caps add up to {total} calls, over its ceiling of about {pass1_calls} calls: lower "
                    "them (a draft is quick; improvement rounds refine it)")
  return problems


def missing_recording_groups(spec: DeliverableSpec, work: list[PlanItem]) -> list[str]:
  """Rule 6: a recording item for each group of governing documents (cost basis only when anything is priced)."""
  # 1. The groups this deliverable needs.
  names = " ".join(deliverable_parts(spec) + [c for o in spec.outputs for s in o.sheets for c in s.header]
                   + [c for o in spec.outputs for c in o.columns]).lower()
  groups = dict(RECORDING_GROUPS)
  if not any(word in names for word in PRICING_WORDS):
    groups.pop("cost basis")

  # 2. Each covered by a recording item that names it.
  recording = [norm(" ".join([i.text, *map(str, i.outputs), *map(str, i.serves)])) for i in work
               if any("requirement" in norm(o) for o in i.outputs)]
  problems = [f"the deliverable has a register, and no requirement-recording item covers {group}: add one before "
              f"the design items, naming the group in its outputs (for example \"requirements: {group}\")"
              for group, words in groups.items() if not any(any(w in r for w in words) for r in recording)]

  # 3. A resolve-citations item after every recording item (PRD-11 item 14).
  def is_recording(item: PlanItem) -> bool:
    return any("requirement" in norm(o) for o in item.outputs)
  resolvers = [i for i in work if "citation" in norm(" ".join([i.text, *map(str, i.steps)]))]
  recorders = [i for i in work if is_recording(i) and i not in resolvers]
  good = [i for i in resolvers if all(r in earlier_items(i, work) for r in recorders)
          and any("cited clause" in norm(c) for c in i.criteria)]
  if not good:
    problems.append("the deliverable has a register: add a \"resolve citations\" item after every requirement-recording "
                    "item (give it a lower priority, or put them in its depends_on), which records the cited clauses "
                    "check lists, with \"check shows no cited clause left unrecorded\" among its criteria")
  return problems


def earlier_items(item: PlanItem, ordered: list[PlanItem]) -> list[PlanItem]:
  """The items before it in the queue's order, and every item it depends on, directly or not."""
  by_id = {i.item_id: i for i in ordered}
  found = {i.item_id for i in ordered[:ordered.index(item)]}
  waiting = list(item.depends_on)
  while waiting:
    item_id = waiting.pop()
    if item_id in by_id and item_id not in found:
      found.add(item_id)
      waiting += by_id[item_id].depends_on
  return [i for i in ordered if i.item_id in found]


def unproduced_inputs(memory: Memory, work: list[PlanItem]) -> list[str]:
  """Each input that no earlier item produces and that does not exist already."""
  problems = []
  for item in work:
    made = [o for earlier in earlier_items(item, work) for o in earlier.outputs]
    for need in item.inputs:
      if not any(matches(need, m) for m in made) and not exists_already(memory, str(need)):
        problems.append(f"{item.item_id} needs {need!r}, which no earlier item produces and which does not exist "
                        "yet (add the item that produces it, or a dependency on it)")
  return problems


def exists_already(memory: Memory, need: str) -> bool:
  """A task file, a record id, a kind of record already recorded, or the task instruction."""
  # 1. Always there: the instruction and the task's files.
  if norm(need) in ALWAYS_THERE:
    return True
  tail = need.strip().strip("/")
  if tail and memory.conn.execute("SELECT 1 FROM documents WHERE path = ? OR path LIKE ?",
                                  (tail, "%/" + tail)).fetchone():
    return True

  # 2. A record by its id, or a kind of record already recorded.
  if memory.conn.execute("SELECT 1 FROM records WHERE id = ? AND current = 1", (tail,)).fetchone():
    return True
  kind = norm(need).rstrip("s").replace(" ", "_")
  return bool(memory.conn.execute("SELECT 1 FROM records WHERE kind = ? AND current = 1", (kind,)).fetchone())


def design_before_requirements(work: list[PlanItem], work_items: list[str]) -> list[str]:
  """Rule 5: an item records requirements, and each item for a work item comes after one that records them."""
  def records_requirements(item: PlanItem) -> bool:
    return any("requirement" in norm(o) for o in item.outputs)
  if work and not any(records_requirements(i) for i in work):
    return ["no item records the requirements (an item whose outputs include requirements)"]
  problems = []
  for item in work:
    if records_requirements(item):
      continue
    for work_item in [w for w in work_items if serves_work_item(item, w)]:
      before = [e for e in earlier_items(item, work) if records_requirements(e)]
      if not any(serves_work_item(e, work_item) or not any(serves_work_item(e, w) for w in work_items)
                 for e in before):
        problems.append(f"{item.item_id} works on {work_item} before any item records its requirements (give the "
                        f"item that records them a higher priority, or add it to {item.item_id}'s depends_on)")
  return problems
