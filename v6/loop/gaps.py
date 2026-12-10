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

"""The gaps of the deliverable, ranked for each improvement round, and the items made to close the top few (PRD-13
item 2, D-59).

The order (the PRD's): parts of the deliverable blank or on placeholders; work items failing a hard requirement (a
failed hard requirement record, or a problem check reports); register gaps (cited clauses not recorded, governing
documents with nothing recorded); findings not recorded; report and final message quality. Within a kind, code's gaps
come first, then the plan items (a review's or a work item's proposals) in plan order.

Decisions:
  - An unfinished item (stopped at its cap or by the budget, without a gap of its own) ranks right after the blank
    parts: it is a part of the draft not yet done, nearest to a placeholder. (Pending; the PRD doesn't place it.)
  - A proposed item names its kind in its gap ("finding: ..."); one with no kind it names ranks last, as "report".
  - A gap whose item was done, or was carried once already and stopped again (D-41), is left out: worked, and not
    closed by working it again.
  - An item code made for a gap is closed by code once the gap is gone (on the next ranking), whoever closed it.
  - Progress: a ranked gap is closed when code no longer finds it, or when its plan item is done.
"""

from __future__ import annotations

from ..deliverables.entities import CheckReport, DeliverableSpec
from ..memory.entities import PlanChange, PlanItem
from ..memory.memory import Memory
from .entities import Gap

KINDS = ("blank part", "unfinished item", "hard requirement", "register", "finding", "report")
GAP_TEXT = "Close this gap: "          # the text every item code makes for a gap starts with
FIX_PRIORITY = 500                     # as the review's fix items: above the draft's items
BLANK_PROBLEMS = ("missing file", "missing sheet", "missing section", "missing row", "member missing",
                  "member in a subfolder")   # check problems the blank parts already cover
REGISTER_NOTES = ("cited clause not recorded", "governing document without requirements", "register not recorded")
FINDING_PROBLEMS = ("findings not recorded",)
STEPS = ["find what is missing with check, search, list and query", "record what it needs (requirements, facts, "
         "findings, calculations), with sources", "write the result into the deliverable with the build script",
         "check"]


def code_gaps(memory: Memory, spec: DeliverableSpec, report: CheckReport, blank: list[str]) -> list[Gap]:
  """The gaps code finds, in the order of KINDS."""
  gaps = [Gap("blank part", f"{part} is blank or on placeholders", part=part, from_code=True) for part in blank]

  # 1. Hard requirements: each work item's failed hard requirements, then check's other blocking problems.
  failed: dict[str, list[str]] = {}
  for record_id, work_item in memory.conn.execute(
      "SELECT id, COALESCE(work_item, '') FROM records WHERE kind = 'requirement' AND current = 1 "
      "AND status = 'failed' AND json_extract(fields, '$.hard') = 1 ORDER BY row"):
    failed.setdefault(work_item, []).append(record_id)
  for work_item, ids in failed.items():
    where = work_item or "the task"
    gaps.append(Gap("hard requirement", f"{where} fails {len(ids)} hard requirements: {', '.join(ids[:8])}",
                    work_item=work_item, from_code=True))
  for problem in report.problems:
    if problem.blocking and problem.kind not in BLANK_PROBLEMS + REGISTER_NOTES + FINDING_PROBLEMS:
      gaps.append(Gap("hard requirement", f"{problem.output}: {problem.kind}: {problem.detail[:300]}",
                      from_code=True))

  # 2. The register's gaps (only when the deliverable has a register), then findings not recorded.
  has_register = any(o.register is not None for o in spec.outputs)
  for problem in report.problems:
    if problem.kind in REGISTER_NOTES and has_register:
      gaps.append(Gap("register", f"{problem.kind}: {problem.detail[:300]}", from_code=True))
    if problem.kind in FINDING_PROBLEMS:
      gaps.append(Gap("finding", f"{problem.kind}: {problem.detail[:300]}", from_code=True))
  return gaps


def close_gone(memory: Memory, code: list[Gap]) -> int:
  """Items code made for a gap code no longer finds are done; gives back how many."""
  labels = {g.label for g in code}
  closed = 0
  for item in memory.plan_items():
    if item.text.startswith(GAP_TEXT) and item.status != "done" and item.gap not in labels:
      memory.plan_update(item.item_id, {"status": "done", "note": "the gap is closed"})
      closed += 1
  return closed


def rank_gaps(memory: Memory, code: list[Gap]) -> list[Gap]:
  """Code's gaps and the plan's unfinished and proposed items, in the order of KINDS; worked ones left out."""
  items = [i for i in memory.plan_items() if i.kind in ("work", "fix")]
  by_gap = {i.gap: i for i in items if i.gap}

  # 1. Code's gaps, without those whose item was done or stopped again after being carried.
  gaps = [g for g in code if g.label not in by_gap or not worked(by_gap[g.label])]
  for gap in gaps:
    gap.item_id = by_gap[gap.label].item_id if gap.label in by_gap else ""

  # 2. Items not done and not tied to a code gap: unfinished ones, and those naming a gap (proposals, or items
  #    opened for one before), with the kind their gap names.
  for item in items:
    if item.status == "done" or worked(item) or item.text.startswith(GAP_TEXT):
      continue
    if item.gap or not item.pass_name:
      gaps.append(Gap(kind_of(item.gap), item.text[:300], work_item=item.work_item, item_id=item.item_id))
    else:
      gaps.append(Gap("unfinished item", f"{item.item_id} stopped before it was done: {item.text[:200]}"
                      + (f" ({item.note[:120]})" if item.note else ""), work_item=item.work_item, item_id=item.item_id))

  # 3. In the order of KINDS; code's first within a kind (a stable sort keeps the order above).
  return sorted(gaps, key=lambda g: KINDS.index(g.kind))


def kind_of(gap: str) -> str:
  """The kind a gap's words name ("finding: ..."), or "report" when they name none."""
  kind = gap.split(":", 1)[0].strip().lower()
  return kind if kind in KINDS else "report"


def worked(item: PlanItem) -> bool:
  """Done, or carried into a round once already and stopped again (D-41)."""
  return item.status == "done" or (item.status == "blocked" and item.carried >= 1)


def gap_items(memory: Memory, gaps: list[Gap], round_number: int, count: int, cap: int) -> list[PlanItem]:
  """The top gaps as items of this round, each capped at cap calls and naming the gap it closes."""
  chosen = []
  for rank, gap in enumerate(gaps[:count]):
    changes = {"pass_name": f"round {round_number}", "status": "pending", "kind": "fix", "round": round_number,
               "priority": FIX_PRIORITY + count - rank}
    # 1. A plan item already (unfinished, proposed, or made for this gap before): opened again, with a new cap.
    if gap.item_id:
      item = memory.plan_item(gap.item_id)
      changes.update(cap=item.calls_used + cap, gap=item.gap or gap.label)
      if item.status == "blocked":
        changes["carried"] = item.carried + 1
      chosen.append(memory.plan_update(item.item_id, changes))
      continue

    # 2. A gap code found: a new item for it.
    target = [gap.part or gap.work_item] if gap.part or gap.work_item else []
    chosen.append(memory.plan(PlanChange("add", fields={
        **changes, "text": GAP_TEXT + gap.why, "gap": gap.label, "cap": cap, "serves": target,
        "work_item": gap.work_item, "steps": STEPS, "inputs": ["task files"], "outputs": target or ["the deliverable"],
        "criteria": [f"closed: {gap.why[:200]}"]})))
  return chosen


def closed_gaps(ranked: list[Gap], memory: Memory, code_after: list[Gap]) -> int:
  """How many of a round's ranked gaps are closed now: code no longer finds it, or its item is done."""
  labels = {g.label for g in code_after}
  closed = 0
  for gap in ranked:
    if gap.from_code:
      closed += gap.label not in labels
    else:
      item = memory.plan_item(gap.item_id)
      closed += item is not None and item.status == "done"
  return closed
