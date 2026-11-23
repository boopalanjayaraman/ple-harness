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

"""The v4 pipeline: stages in a fixed order, each passing records to the next (see DESIGN.md).

  extract -> 1 Spec -> 2 Knowledge -> 3 Ledger.build -> 4 Plan -> 3 Ledger.assign -> 5 Work (each package)
          -> 6 Check -> 5 Work (fixes, by owner) -> 6 Check -> 7 Assemble

Every record is saved for review in dev runs (V4_DIAG_DIR). The pipeline owns time: each stage gets a share, and the
work packages share their time by workload.
"""

from __future__ import annotations

import os
import time
from collections import defaultdict

from . import retrieval
from .model import ModelClient
from .records import DesignStore, KnowledgeBase, RequirementLedger, to_json
from .stages.assemble import AssemblyStage
from .stages.base import Context
from .stages.check import CheckStage
from .stages.knowledge import KnowledgeStage
from .stages.ledger import LedgerStage
from .stages.plan import PlanStage
from .stages.spec import SpecStage
from .stages.work import WorkStage
from .workspace import Workspace

TASK_TIME_SEC = float(os.environ.get("TASK_TIME_SEC", "21600"))
MAX_PACKAGES = int(os.environ.get("V4_MAX_PACKAGES", "8"))
CALLS_PER_WEIGHT = int(os.environ.get("V4_CALLS_PER_WEIGHT", "40"))
FIX_ROUNDS = int(os.environ.get("V4_FIX_ROUNDS", "2"))
MAX_CALLS_PER_PACKAGE = int(os.environ.get("V4_MAX_CALLS_PER_PACKAGE", "60"))
STOP_AFTER = os.environ.get("V4_STOP_AFTER", "")        # dev only: "spec", "knowledge", "plan", or a package id
# shares of the task's time, as "wrap up when this share is left"
END_PREP, END_PLAN, END_WORK, END_FIX = 0.85, 0.78, 0.15, 0.05


class Pipeline:
  def __init__(self, session):
    if session.time_left() is None:
      session.deadline = time.monotonic() + TASK_TIME_SEC
    self.s = session
    diag = os.environ.get("V4_DIAG_DIR", "")
    self.ctx = Context(session, None, None, diag)
    self.ctx.model = ModelClient(session, self.ctx.log, int(os.environ.get("CALL_CAP_TOKENS", "30000")),
                                 float(os.environ.get("STALL_SEC", "600")))
    self.ctx.ws = Workspace(session, self.ctx.log)

  async def run(self) -> str:
    ctx, s = self.ctx, self.s
    await ctx.log(f"v4 start; time limit {ctx.total:.0f} s")
    docs_json, _ = await ctx.ws.extract()

    # 2 (code part first: tables are needed for template headers) -- the knowledge stage runs fully below
    ks = KnowledgeStage(ctx)
    kb_pre = await self._templates(docs_json)
    spec = await SpecStage(ctx).run(s.instruction or "", kb_pre["headers"], ctx.until(END_PREP))
    await ctx.save("1-spec.json", to_json(spec))
    if STOP_AFTER == "spec":                       # stage tests still hand in a graded package
      await AssemblyStage(ctx).run(spec, KnowledgeBase(), RequirementLedger(), DesignStore(), kb_pre["paths"])
      return "stopped after the specification (stage test)"
    task = (f"{spec.title}. Items: " + "; ".join(f"{i.id} {i.description}" for i in spec.items)
            + ". Deliverable parts: " + ", ".join(p.name for _, p in spec.parts())
            + ". Asks: " + " | ".join(spec.asks[:12]) + ". Constraints: " + " | ".join(spec.constraints[:12]))
    kb = await ks.run(docs_json, ctx.until(END_PREP), task[:6000])
    await ctx.save("2-knowledge.json", to_json(kb))
    await ctx.ws.publish_kb(kb)
    if STOP_AFTER == "knowledge":
      await AssemblyStage(ctx).run(spec, kb, RequirementLedger(), DesignStore(), kb_pre["paths"])
      return "stopped after the knowledge base (stage test)"

    ls = LedgerStage(ctx)
    ledger = ls.build(kb, spec)
    store = DesignStore()
    ctx.retriever = retrieval.make(os.environ.get("V4_RETRIEVER", "keyword"), kb, ledger, store)
    await ctx.log(f"retriever: {ctx.retriever.name}")
    plan = await PlanStage(ctx).run(spec, kb, MAX_PACKAGES, ctx.until(END_PLAN))
    counts = ls.assign(ledger, kb, plan)
    for p in plan.packages:                       # workload: items x parts, plus requirements to answer
      p.weight = max(1.0, len(p.items) * max(1, len(p.parts)) / 4 + counts.get(p.id, 0) / 25)
    await ctx.log(f"plan: {len(plan.packages)} packages; requirements per package {counts}; "
                  f"weights {[round(p.weight, 1) for p in plan.packages]}")
    await ctx.save("3-ledger.json", to_json(ledger))
    await ctx.save("4-plan.json", to_json(plan))
    if STOP_AFTER == "plan":
      await AssemblyStage(ctx).run(spec, kb, ledger, store, kb_pre["paths"])
      return "stopped after the plan (stage test)"

    work = WorkStage(ctx, spec, kb, ledger, store)
    for i, p in enumerate(plan.packages):
      left = s.time_left()
      end = ctx.until(END_WORK)
      rest = sum(x.weight for x in plan.packages[i:])
      p_until = end if left is None else left - (left - end) * p.weight / rest
      await work.run(plan, p, p_until, min(MAX_CALLS_PER_PACKAGE, int(CALLS_PER_WEIGHT * p.weight)))
      await ctx.save("5-design.json", to_json(store))
      if STOP_AFTER == p.id:
        break

    check = CheckStage(ctx)
    for rnd in range(FIX_ROUNDS + 1):
      rep = check.run(spec, plan, ledger, store)
      await ctx.save(f"6-check-{rnd}.json", to_json(rep))
      await ctx.log(f"[6-check] round {rnd}: {len(rep.failures)} failures")
      if not rep.failures or rnd == FIX_ROUNDS or STOP_AFTER:
        break
      by_owner = defaultdict(list)
      for f in rep.failures:
        by_owner[f.owner].append(f"- {f.check}: {f.message}" + (f" (item {f.item})" if f.item not in ("", "*") else ""))
      left = s.time_left()
      end = ctx.until(END_FIX)
      for k, (owner, msgs) in enumerate(by_owner.items()):
        pk = next((p for p in plan.packages if p.id == owner), plan.packages[-1])
        p_until = end if left is None else s.time_left() - (s.time_left() - end) / (len(by_owner) - k)
        await work.run(plan, pk, p_until, 20, fix="\n".join(msgs[:40]))
      await ctx.save("5-design.json", to_json(store))

    files = await AssemblyStage(ctx).run(spec, kb, ledger, store, kb_pre["paths"])
    calls = ctx.model.calls
    await ctx.log(f"done: {len(files)} files; {len(calls)} model calls; max prompt "
                  f"{max([c['prompt_tokens'] for c in calls] or [0]):,} tokens")
    await ctx.save("D-calls.json", __import__("json").dumps(calls, indent=1))
    reports = "\n".join(f"- {p.id}: {p.report[:400]}" for p in plan.packages if p.report)
    return f"{spec.title}\n\nDeliverables:\n" + "\n".join(f"- {f}" for f in files) + f"\n\nWork packages:\n{reports}"

  async def _templates(self, docs_json: dict) -> dict:
    """Headers of template workbooks (to copy names exactly) and their container paths (to fill them in)."""
    import json as _json
    headers, paths = {}, {}
    for d in docs_json["documents"]:
      if "TEMPLATE" not in (d.get("flags") or []) or not d.get("records_file") or not os.path.exists(d["records_file"]):
        continue
      rec = _json.load(open(d["records_file"]))
      if rec.get("kind") != "tables":
        continue
      for t in rec["tables"]:
        first = next((r for r in t["rows"] if len([c for c in r[1:] if c not in ("", None)]) >= 2), None)
        if first:
          headers[f"{os.path.basename(d['path'])} / {t['sheet']}"] = [str(c) for c in first[1:] if c not in ("", None)]
      base = os.path.basename(d["path"]).lower().replace("_template", "").replace("-template", "")
      paths[base] = os.path.join(self.s.workdir, d["path"])
    return {"headers": headers, "paths": paths}


async def solve(session):
  return await Pipeline(session).run()
