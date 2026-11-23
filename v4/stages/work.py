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

"""Stage 5: the work packages (where the engineering happens).

Each package runs in a fresh model session with: the instruction, the exact definition of the parts it fills, the
current design for its items, the requirements it must answer, and short indexes of relevant rules and data. Its only
tools go through the harness: find / get (knowledge base and design store), run_python (data via the `kb` module),
write_rows / write_text (the design store, validated against the specification), answer (the ledger), finish.
"""

from __future__ import annotations

import json
import os
import re

from ..model import tool
from ..records import (Answer, CheckSpec, DesignStore, KnowledgeBase, Plan, RequirementLedger, TaskSpec,
                       WorkPackage)
from .base import Stage

TOOLS = [
    tool("find", "Search the knowledge base: rules, data tables, drawings (and the design store with kind 'design'). "
         "Returns one-line index entries with ids.",
         {"query": {"type": "string"}, "kind": {"type": "string", "description": "rule | data | drawing | design | all"}},
         ["query"]),
    tool("get", "Full content of one id: a rule (R...) or requirement (REQ-...) not already listed in your package, a table (T..., page with start), a "
         "drawing (G.. or G..:LAYER), a document (D...), the design of a part ('design:<part>'), or a stored "
         "earlier result (M...).", {"id": {"type": "string"}, "start": {"type": "integer"}}, ["id"]),
    tool("run_python", "Run Python 3 in the work folder (115 s). Data only via the kb module: kb.table(id), "
         "kb.drawing(id, layer), kb.design(part).", {"code": {"type": "string"}, "save_as": {"type": "string"}},
         ["code"]),
    tool("write_rows", "Write rows of a table part to the design store, for one item (or '*' for a shared part). "
         "mode 'replace' (default) replaces that item's rows; 'append' adds. Each row is an object keyed by the "
         "part's exact column names. Rejected rows come back with the reason.",
         {"part": {"type": "string"}, "item": {"type": "string"}, "rows": {"type": "array", "items": {"type": "object"}},
          "mode": {"type": "string"}}, ["part", "item", "rows"]),
    tool("write_text", "Write a section of a text part (report, memo, note) to the design store.",
         {"part": {"type": "string"}, "section": {"type": "string"}, "text": {"type": "string"}},
         ["part", "section", "text"]),
    tool("answer", "Record outcomes for requirements (REQ ids).",
         {"outcomes": {"type": "array", "items": {"type": "object", "properties": {
             "id": {"type": "string"}, "outcome": {"type": "string", "enum": ["applied", "not_applicable", "noted"]},
             "statement": {"type": "string"}, "value": {"type": "string"},
             "sources": {"type": "array", "items": {"type": "string"}},
             "check": {"type": "object", "properties": {"part": {"type": "string"}, "column": {"type": "string"},
                                                        "op": {"type": "string"}, "value": {"type": "string"},
                                                        "where": {"type": "string"}}}},
             "required": ["id", "outcome"]}}}, ["outcomes"]),
    tool("finish", "End this package with a short report (what was produced, key results, open issues).",
         {"report": {"type": "string"}}, ["report"]),
]


class WorkStage(Stage):
  name = "5-work"

  def __init__(self, ctx, spec: TaskSpec, kb: KnowledgeBase, ledger: RequirementLedger, store: DesignStore):
    super().__init__(ctx)
    self.spec, self.kb, self.ledger, self.store = spec, kb, ledger, store

  async def run(self, plan: Plan, pk: WorkPackage, until: float, max_calls: int, fix: str = "") -> str:
    tries = {"finish": 0}
    prompt = self.prompt(plan, pk, fix)
    await self.ctx.save(f"C-{pk.id}{'-fix' if fix else ''}-prompt.md", prompt)
    await self.log(f"{pk.id}: start, prompt ~{len(prompt) // 4:,} tokens, {len(self.ledger.open_for(pk.id))} requirements")

    async def on_tool(name: str, a: dict):
      if name == "find":
        return self.ctx.retriever.find(str(a.get("query", "")), str(a.get("kind") or "all")), False
      if name == "get":
        return self.ctx.retriever.get(str(a.get("id", "")).strip(), int(a.get("start") or 0)), False
      if name == "run_python":
        await self.ctx.ws.publish_design(self.store)
        out, audit = await self.ctx.ws.run_python(str(a.get("code", "")), str(a.get("save_as") or ""))
        if audit:
          await self.log(f"{pk.id} audit: code touches files: {audit}")
        return out, False
      if name == "write_rows":
        return self.write_rows(pk.id, str(a.get("part", "")), str(a.get("item", "")), a.get("rows") or [],
                               str(a.get("mode") or "replace")), False
      if name == "write_text":
        key = f"{a.get('part', '')}::{a.get('section', '')}"
        self.store.texts[key] = str(a.get("text", ""))
        self.store.history.append({"by": pk.id, "text": key})
        return f"stored section {key} ({len(self.store.texts[key])} chars)", False
      if name == "answer":
        return self.answer(pk.id, a.get("outcomes") or []), False
      if name == "finish":
        left = self.ledger.open_for(pk.id)
        tries["finish"] += 1
        if left and tries["finish"] <= 2:
          return f"refused: answer these first: {', '.join(e.id for e in left[:60])}", False
        pk.report = str(a.get("report", ""))
        return "finished", True
      return f"error: no tool {name}", False

    system = self.ctx.guideline("worker")
    await self.ctx.model.run(system, prompt, TOOLS, on_tool, f"{self.name} {pk.id}", until, max_calls,
                             cap=int(os.environ.get("V4_WORK_CAP_TOKENS", "60000")))
    return pk.report

  # ------------------------------------------------------------ the package's starting context
  def prompt(self, plan: Plan, pk: WorkPackage, fix: str) -> str:
    spec = self.spec
    L = [f"## Your work package {pk.id}" + (" (fixing what the checks found)" if fix else ""),
         f"Goal: {pk.goal}", f"Items: {', '.join(pk.items) or '(shared parts)'}", f"Parts you fill: {', '.join(pk.parts)}",
         f"Method: {pk.method}", f"Done when: {pk.done_when}"]
    if fix:
      L += ["", "## What the checks found (fix each)", fix]
    L += ["", "## The plan"] + [f"{'>>' if p is pk else '  '} {p.id} {p.goal[:150]}" for p in plan.packages]
    L += ["", "## The task as given (binding for formats)", self.ctx.session.instruction or ""]
    L += ["", "## Definitions of the parts you fill (exact names; writes are checked against these)"]
    for _, p in spec.parts():
      if p.name in pk.parts:
        scope = "per item" if p.per_item else 'shared, item "*"'
        L.append(f"- {p.name} ({p.kind}, {scope}): {p.description[:400]}")
        for c in p.columns:
          L.append(f"    - {c.name}" + (f" one of {c.allowed}" if c.allowed else "") + (f"; {c.fmt}" if c.fmt else ""))
        if p.required_rows:
          L.append(f"    required rows: {', '.join(p.required_rows)}")
    L += ["", "## Current design of your parts (from earlier packages)"]
    shown = 0
    for part in pk.parts:
      for item, rows in self.store.rows.get(part, {}).items():
        if item in pk.items or item == "*":
          L.append(f"- {part} / {item}: {len(rows)} rows" + (f"; first: {json.dumps(rows[0])[:300]}" if rows else ""))
          shown += 1
    if not shown:
      L.append("(nothing yet)")
    deps = [p for p in plan.packages if p.id in pk.depends_on and p.report]
    if deps:
      L += ["", "## Reports of the packages you build on"] + [f"- {p.id}: {p.report[:600]}" for p in deps]
    own = self.ledger.open_for(pk.id)
    L += ["", f"## Requirements you answer for ({len(own)}), in full (no need to get them)"]
    for e in own:
      L += self.requirement(e)
    topics = " ".join(pk.topics + [pk.goal])
    L += ["", "## Index: rules on your topics (more with find)"] + (self.ctx.retriever.rules_for(topics, 30) or ["(none)"])
    L += ["", "## Index: data and drawings on your topics"] + (self.ctx.retriever.data_for(topics, 25) or ["(none)"])
    return "\n".join(L)

  def requirement(self, e) -> list[str]:
    """One requirement as the knowledge base holds it: the stage-2 rule in full, with its items."""
    r = self.kb.rules[e.rule_id]
    d = self.kb.documents[r.doc_id]
    L = [f"- {e.id} (rule {r.id}; {r.level}; {r.kind}) "
         f"{os.path.basename(d.path)} {r.clause}; items {', '.join(e.items)}",
         f"    statement: {r.statement}"]
    if r.quantity:
      L.append(f"    limit: {r.quantity.comparator} {r.quantity.value} {r.quantity.unit}".replace("  ", " "))
    if r.condition:
      L.append(f"    when: {r.condition}")
    if r.applies_to:
      L.append(f"    applies to: {', '.join(r.applies_to)}")
    L.append(f"    source quote (checked against the document): \"{r.quote}\"")
    return L

  def write_rows(self, by: str, part: str, item: str, rows: list, mode: str) -> str:
    p = self.spec.part(part)
    if p is None or p.kind != "table":
      return f"rejected: no table part named {part}; parts: {', '.join(x.name for _, x in self.spec.parts() if x.kind == 'table')}"
    if p.harness_written:
      return f"rejected: {part} is written by the harness from the answered requirements; use answer instead"
    items = {i.id for i in self.spec.items}
    if p.per_item and item not in items:
      return f"rejected: {part} has rows per item; item must be one of {sorted(items)}"
    if not p.per_item:
      item = "*"
    cols = {c.name: c for c in p.columns}
    good, errors = [], []
    for k, row in enumerate(rows):
      if not isinstance(row, dict):
        errors.append(f"row {k}: not an object")
        continue
      bad = [c for c in row if c not in cols]
      wrong = [f"{c}={row[c]!r} (allowed {cols[c].allowed})" for c in row
               if c in cols and cols[c].allowed and str(row[c]) not in cols[c].allowed and not str(row[c]).startswith("=")]
      if bad or wrong:
        errors.append(f"row {k}: " + (f"unknown columns {bad} (columns are {list(cols)}); " if bad else "")
                      + (f"values not allowed: {wrong}" if wrong else ""))
        continue
      for c in p.columns:          # the item id column is filled in
        if c.per_item and p.per_item and not row.get(c.name):
          row[c.name] = item
      good.append(row)
    if good:
      slot = self.store.rows.setdefault(part, {})
      slot[item] = (slot.get(item, []) + good) if mode == "append" else good
      self.store.history.append({"by": by, "part": part, "item": item, "rows": len(good), "mode": mode})
    return (f"stored {len(good)} rows in {part}/{item}" + (f"; rejected {len(errors)}: " + "; ".join(errors[:10]) if errors else ""))

  def answer(self, by: str, outcomes: list) -> str:
    n = 0
    for o in outcomes:
      e = self.ledger.entries.get(str(o.get("id", "")).strip())
      if not e:
        continue
      ck = o.get("check") if isinstance(o.get("check"), dict) and o["check"].get("part") else None
      e.answer = Answer(outcome=str(o.get("outcome") or "noted"), statement=str(o.get("statement") or ""),
                        value=str(o.get("value") or ""), sources=[str(x) for x in o.get("sources") or []],
                        check=CheckSpec(**{k: str(ck.get(k, "")) for k in ("part", "column", "op", "value", "where")}) if ck else None,
                        by=by)
      n += 1
    left = self.ledger.open_for(by)
    return f"recorded {n}; {len(left)} of your requirements still open" + (f": {', '.join(e.id for e in left[:40])}" if left else "")
