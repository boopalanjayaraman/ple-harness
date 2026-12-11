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

The order (PRD-13 item 15, D-70): parts of the deliverable blank or on placeholders; unfinished items; work items
failing a hard requirement (a failed hard requirement record, or a problem check reports); untraced numbers (a
number in the deliverable no record produced, per work item); findings (findings not recorded, and facts that
disagree, D-71); register gaps (each group of documents no improvement item has recorded yet, cited clauses not
recorded, governing documents with nothing recorded); report and final message quality. Within a kind, code's gaps
come first, then the plan items (a review's or a work item's proposals) in plan order.

Decisions:
  - An unfinished item (stopped at its cap or by the budget, without a gap of its own) ranks right after the blank
    parts: it is a part of the draft not yet done, nearest to a placeholder. (Pending; the PRD doesn't place it.)
  - A proposed item names its kind in its gap ("finding: ..."); one with no kind it names ranks last, as "report".
  - A gap whose item was done, or was carried once already and stopped again (D-41), is left out: worked, and not
    closed by working it again.
  - An item code made for a gap is closed by code once the gap is gone (on the next ranking), whoever closed it.
  - Progress: a ranked gap is closed when code no longer finds it, or when its plan item is done.
  - The register's recording groups are register gaps, not pass 1 items (D-67, pass 1 kept thin): with a register in
    the spec, each group the deliverable needs (cost basis only when anything is priced) is a gap until an item of an
    improvement round that records requirements and names the group is done. Pass 1's key-requirements item doesn't
    count, whatever it names.
"""

from __future__ import annotations

from ..deliverables.entities import CheckReport, DeliverableSpec, UntracedNumber
from ..memory.entities import FactConflict, PlanChange, PlanItem, StaleCalculation
from ..memory.memory import Memory
from .entities import Gap
from .plan_check import deliverable_parts, norm

KINDS = ("blank part", "unfinished item", "hard requirement", "untraced number", "finding", "register", "report")
SHOWN = 6   # untraced numbers named in a gap's words, the rest counted
GAP_TEXT = "Close this gap: "          # the text every item code makes for a gap starts with
FIX_PRIORITY = 500                     # as the review's fix items: above the draft's items
BLANK_PROBLEMS = ("missing file", "missing sheet", "missing section", "missing row", "member missing",
                  "member in a subfolder")   # check problems the blank parts already cover
REGISTER_NOTES = ("cited clause not recorded", "governing document without requirements", "register not recorded")
FINDING_PROBLEMS = ("findings not recorded",)
# The groups of documents requirements are recorded from when there is a register, with the words that name each in
# an item (the plan instructions' groups (a) to (e)).
RECORDING_GROUPS = {"design criteria": ("design criteria", "criteria", "codes", "standards"),
                    "project documents": ("project document",),
                    "methods": ("method",),
                    "cost basis": ("cost basis",),
                    "governance": ("governance", "precedence")}
PRICING_WORDS = ("cost", "usd", "price", "rate")
STEPS = ["find what is missing with check, search, list and query", "record what it needs (requirements, facts, "
         "findings, calculations), with sources", "write the result into the deliverable with the build script",
         "check"]


def code_gaps(memory: Memory, spec: DeliverableSpec, report: CheckReport, blank: list[str],
              untraced: list[UntracedNumber] | None = None, conflicts: list[FactConflict] | None = None,
              stale: list[StaleCalculation] | None = None) -> list[Gap]:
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
    ranked = problem.blocking or problem.output == "estimate"   # an estimate problem ranks without blocking finish
    if ranked and problem.kind not in BLANK_PROBLEMS + REGISTER_NOTES + FINDING_PROBLEMS:
      gaps.append(Gap("hard requirement", f"{problem.output}: {problem.kind}: {problem.detail[:300]}",
                      from_code=True))

  # 2. Untraced numbers, one gap per work item (D-70).
  by_item: dict[str, list[UntracedNumber]] = {}
  for number in untraced or []:
    by_item.setdefault(number.work_item, []).append(number)
  for work_item, numbers in by_item.items():
    shown = ", ".join(f"{n.output} {n.location} = {n.value:g}" for n in numbers[:SHOWN])
    gaps.append(Gap("untraced number", f"{work_item or 'the task'}: {len(numbers)} numbers in the deliverable that no "
                    f"calculation or fact produced (calculate each in code and record it, or record the fact it comes "
                    f"from): {shown}", work_item=work_item, from_code=True))

  # 2a. Stale calculations (PRD-10): their inputs changed and no re-run replaced them; ranked with the untraced
  #     numbers, since the deliverable's value no longer follows from the records.
  for calc in stale or []:
    gaps.append(Gap("untraced number", f"{calc.work_item or 'the task'}: {calc.calculation_id} ({calc.name}) is "
                    f"stale: {', '.join(calc.changed)} changed since; calculate it again and update the deliverable",
                    work_item=calc.work_item, from_code=True))

  # 3. Findings: none recorded, and facts that disagree (D-71; the model decides whether they conflict).
  for problem in report.problems:
    if problem.kind in FINDING_PROBLEMS:
      gaps.append(Gap("finding", f"{problem.kind}: {problem.detail[:300]}", from_code=True))
  for c in conflicts or []:
    gaps.append(Gap("finding", f"possible finding: '{c.name}' is {c.first_value} {c.unit} in {c.first_document} "
                    f"({c.first_id}) and {c.second_value} {c.unit} in {c.second_document} ({c.second_id}); record a "
                    f"finding, or a decision saying why they don't conflict, naming {c.first_id} and {c.second_id}",
                    work_item=c.work_item, from_code=True))

  # 4. The register's gaps (only when the deliverable has a register): the recording groups no round item has
  #    recorded, then check's notes.
  has_register = any(o.register is not None for o in spec.outputs)
  if has_register:
    gaps += [Gap("register", f"requirements: {group} not recorded yet", from_code=True)
             for group in unrecorded_groups(memory, spec)]
  for problem in report.problems:
    if problem.kind in REGISTER_NOTES and has_register:
      gaps.append(Gap("register", f"{problem.kind}: {problem.detail[:300]}", from_code=True))
  return gaps


def unrecorded_groups(memory: Memory, spec: DeliverableSpec) -> list[str]:
  """The recording groups the deliverable needs that no finished improvement-round item records."""
  # 1. The groups: cost basis only when a part or column names a price.
  names = " ".join(deliverable_parts(spec) + [c for o in spec.outputs for s in o.sheets for c in s.header]
                   + [c for o in spec.outputs for c in o.columns]).lower()
  groups = {g: w for g, w in RECORDING_GROUPS.items() if g != "cost basis" or any(p in names for p in PRICING_WORDS)}

  # 2. Each covered by a done item of a round (not pass 1) that records requirements and names the group.
  recorded = [norm(" ".join([i.text, *map(str, i.outputs)])) for i in memory.plan_items()
              if i.status == "done" and i.pass_name not in ("", "draft")]
  recorded = [r for r in recorded if "requirement" in r]
  return [g for g, words in groups.items() if not any(any(w in r for w in words) for r in recorded)]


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
    changes = {"status": "pending", "kind": "fix", "round": round_number, "priority": FIX_PRIORITY + count - rank}
    # 1. A plan item already (unfinished, proposed, or made for this gap before): opened again, with a new cap. It
    #    keeps its pass (a draft item stays one of pass 1's); a proposal joins this round.
    if gap.item_id:
      item = memory.plan_item(gap.item_id)
      changes.update(cap=item.calls_used + cap, gap=item.gap or gap.label,
                     pass_name=item.pass_name or f"round {round_number}")
      if item.status == "blocked":
        changes["carried"] = item.carried + 1
      chosen.append(memory.plan_update(item.item_id, changes))
      continue

    # 2. A gap code found: a new item for it.
    target = [gap.part or gap.work_item] if gap.part or gap.work_item else []
    chosen.append(memory.plan(PlanChange("add", fields={
        **changes, "pass_name": f"round {round_number}", "text": GAP_TEXT + gap.why, "gap": gap.label, "cap": cap, "serves": target,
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
