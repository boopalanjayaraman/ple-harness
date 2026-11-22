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

"""Stage 4: the plan (who does what).

Model: the planner splits the work into packages, from the specification, a project overview and the rule families
       (no browsing). A separate reviewer writes a checklist without seeing the plan, then maps it to the plan.
Code:  every part (except harness-written ones) and every item must be covered; dependencies must point backwards.
       Gaps go back to the planner (at most ROUNDS times).
"""

from __future__ import annotations

import json
from ..model import json_block
from ..records import KnowledgeBase, Plan, TaskSpec, WorkPackage, to_json
from .base import Stage

ROUNDS = 2


class PlanStage(Stage):
  name = "4-plan"

  async def run(self, spec: TaskSpec, kb: KnowledgeBase, max_packages: int, until: float) -> Plan:
    base = f"{self.spec_text(spec)}\n\n{self.ctx.retriever.overview()}\n\n{self.ctx.retriever.families()}"
    planner = self.ctx.guideline("planner").replace("MAX_PACKAGES", str(max_packages))
    plan = self.parse(json_block(await self.ctx.model.ask(planner, base, f"{self.name} planner", until)))
    checklist = json_block(await self.ctx.model.ask(self.ctx.guideline("reviewer"), "Pass 1.\n\n" + base,
                                                    f"{self.name} checklist", until)).get("checklist") or []
    for rnd in range(ROUNDS + 1):
      mp = json_block(await self.ctx.model.ask(
          self.ctx.guideline("reviewer"), f"Pass 2.\n\n{base}\n\n## Your checklist\n{json.dumps(checklist)}\n\n"
          f"## The plan\n{to_json(plan)}", f"{self.name} mapping", until))
      gaps = self.coverage(spec, plan, mp, checklist, max_packages)
      await self.log(f"round {rnd}: {len(plan.packages)} packages, {len(gaps)} gaps")
      plan.checklist, plan.mapping, plan.gaps = checklist, mp.get("mapping") or [], gaps
      if not gaps or rnd == ROUNDS:
        break
      revised = self.parse(json_block(await self.ctx.model.ask(
          planner, f"{base}\n\n## Your previous plan\n{to_json(plan)}\n\n## Gaps found by the reviewer and the "
          "coverage check\n" + "\n".join(f"- {g}" for g in gaps) + "\n\nReply with the complete revised plan.",
          f"{self.name} planner", until)))
      if revised.packages:
        plan.packages = revised.packages
    if not plan.packages:            # fallback: one package for everything
      plan.packages = [WorkPackage(id="P1", goal="Produce every part of the specification for every item.",
                                   items=[i.id for i in spec.items], parts=[p.name for _, p in spec.parts()
                                                                            if not p.harness_written])]
    return plan

  # ------------------------------------------------------------ inputs the planner and reviewer get
  @staticmethod
  def spec_text(spec: TaskSpec) -> str:
    L = [f"## Task specification: {spec.title}", f"Output folder: {spec.output_dir}",
         "Items: " + "; ".join(f"{i.id} ({i.description})" for i in spec.items)]
    for d, p in spec.parts():
      cols = ", ".join(c.name + (f" [{'/'.join(c.allowed)}]" if c.allowed else "") for c in p.columns)
      L.append(f"- part {p.name} of {d.name} ({p.kind}, {'per item' if p.per_item else 'shared'})"
               + (" -- written by the harness" if p.harness_written else "") + (f": {cols}" if cols else "")
               + (f"; required rows {', '.join(p.required_rows)}" if p.required_rows else ""))
    for k in ("asks", "constraints", "judging"):
      if getattr(spec, k):
        L.append(f"{k.capitalize()}:")
        L += [f"- {x[:300]}" for x in getattr(spec, k)]
    return "\n".join(L)

  # ------------------------------------------------------------ parse and check
  @staticmethod
  def parse(d: dict) -> Plan:
    pk = []
    for i, x in enumerate(d.get("packages") or [], 1):
      if isinstance(x, dict):
        pk.append(WorkPackage(id=str(x.get("id") or f"P{i}"), goal=str(x.get("goal") or ""),
                              items=[str(a) for a in x.get("items") or []], parts=[str(a) for a in x.get("parts") or []],
                              topics=[str(a) for a in x.get("topics") or []],
                              depends_on=[str(a) for a in x.get("depends_on") or []],
                              method=str(x.get("method") or ""), done_when=str(x.get("done_when") or "")))
    return Plan(packages=pk)

  @staticmethod
  def coverage(spec: TaskSpec, plan: Plan, mapping: dict, checklist: list, max_packages: int) -> list[str]:
    gaps, ids = [], [p.id for p in plan.packages]
    if not 1 <= len(plan.packages) <= max_packages:
      gaps.append(f"the plan has {len(plan.packages)} packages; it must have 1 to {max_packages}")
    for i, p in enumerate(plan.packages):
      for d in p.depends_on:
        if d not in ids[:i]:
          gaps.append(f"{p.id}: depends_on {d} is not an earlier package")
    parts = {x.lower() for p in plan.packages for x in p.parts}
    for _, p in spec.parts():
      if not p.harness_written and p.name.lower() not in parts:
        gaps.append(f"part {p.name} is filled by no package")
    items = {x for p in plan.packages for x in p.items}
    for it in spec.items:
      if it.id not in items:
        gaps.append(f"item {it.id} is covered by no package")
    need = {k.get("id"): k.get("need", "") for k in checklist}
    for m in mapping.get("mapping") or []:
      if not m.get("package") or m.get("package") not in ids:
        gaps.append(f"checklist {m.get('check')}: {need.get(m.get('check'), '')} -- no package delivers it")
    for o in mapping.get("overloaded") or []:
      if o.get("package") in ids and len(plan.packages) < max_packages:
        gaps.append(f"package {o.get('package')} is too much for one session; split it ({o.get('reason', '')})")
    return gaps
