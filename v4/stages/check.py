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

"""Stage 6: the checks (code only, on the design store and the ledger; no model).

1. completeness: every per-item part has rows for every item; shared parts and required rows exist; text parts are
   written.
2. register: every requirement in the ledger is answered; every item's requirements are answered.
3. limits: each requirement answered with a check (part.column op value) holds on the stored rows.
Each failure names the work package that owns the part and item, so the fix goes back to it.
"""

from __future__ import annotations

import re

from ..records import CheckReport, DesignStore, Failure, Plan, RequirementLedger, TaskSpec
from .base import Stage


def num(x):
  try:
    return float(re.sub(r"[^\d.\-eE]", "", str(x)) or "x")
  except ValueError:
    return None


def holds(v, op: str, target: str) -> bool | None:
  a, b = num(v), num(target)
  if op in (">=", "<=", ">", "<") and a is not None and b is not None:
    return {">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b}[op]
  if op == "==":
    return str(v).strip().lower() == str(target).strip().lower()
  if op == "!=":
    return str(v).strip().lower() != str(target).strip().lower()
  if op in ("in", "not in"):
    opts = [s.strip().lower() for s in re.split(r"[,/|]", str(target))]
    return (str(v).strip().lower() in opts) == (op == "in")
  return None


class CheckStage(Stage):
  name = "6-check"

  def run(self, spec: TaskSpec, plan: Plan, ledger: RequirementLedger, store: DesignStore) -> CheckReport:
    rep = CheckReport()

    def owner(part: str, item: str) -> str:
      for p in plan.packages:
        if part in p.parts and (item in p.items or item == "*" or not p.items):
          return p.id
      return plan.packages[-1].id if plan.packages else ""

    items = [i.id for i in spec.items]
    for _, p in spec.parts():
      if p.harness_written:
        continue
      if p.kind == "text":
        if not any(k.startswith(p.name + "::") for k in store.texts):
          rep.failures.append(Failure("completeness", p.name, "*", f"the text part {p.name} has no sections yet",
                                      owner(p.name, "*")))
        continue
      by_item = store.rows.get(p.name, {})
      if p.per_item:
        for it in items:
          if not by_item.get(it):
            rep.failures.append(Failure("completeness", p.name, it, f"{p.name} has no rows for item {it}", owner(p.name, it)))
      elif not by_item.get("*"):
        rep.failures.append(Failure("completeness", p.name, "*", f"the shared part {p.name} has no rows", owner(p.name, "*")))
      if p.required_rows:
        keys = {str(v) for rows in by_item.values() for r in rows for v in r.values()}
        missing = [x for x in p.required_rows if x not in keys]
        if missing:
          rep.failures.append(Failure("completeness", p.name, "*", f"{p.name} lacks the required rows {missing}",
                                      owner(p.name, "*")))
    for e in ledger.entries.values():
      if e.answer is None:
        rep.failures.append(Failure("register", "", ",".join(e.items), f"requirement {e.id} is not answered", e.owner))
        continue
      ck = e.answer.check
      if e.answer.outcome == "applied" and ck and ck.part and ck.column:
        for it, rows in store.rows.get(ck.part, {}).items():
          for r in rows:
            if ck.where and "==" in ck.where:
              c, v = [x.strip() for x in ck.where.split("==", 1)]
              if str(r.get(c, "")).strip().lower() != v.strip("'\" ").lower():
                continue
            if ck.column in r:
              ok = holds(r[ck.column], ck.op, ck.value)
              if ok is False:
                rep.failures.append(Failure("limit", ck.part, it,
                                            f"{e.id}: {ck.part}.{ck.column} = {r[ck.column]} but the requirement needs "
                                            f"{ck.op} {ck.value}", owner(ck.part, it)))
    if not rep.failures:
      rep.passed.append("all checks")
    return rep
