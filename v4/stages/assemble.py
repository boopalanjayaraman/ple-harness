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

"""Stage 7: assembly (code only). Builds every deliverable file from the design store and the ledger: workbooks
(one sheet per part, exact headers, formulas kept), CSV files, text files (sections in order), the register (from the
requirements answered "applied"), and zips. The build runs as one script in the task container."""

from __future__ import annotations

import json
import os
import re

from ..records import DesignStore, KnowledgeBase, RequirementLedger, TaskSpec
from .base import Stage

BUILDER = r'''
import csv, json, os, sys, zipfile
job = json.load(open(sys.argv[1]))
out = []
for d in job["deliverables"]:
  path = d["path"]; os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
  if d["kind"] in ("xlsx", "xlsm"):
    import openpyxl
    wb = openpyxl.load_workbook(d["template"]) if d.get("template") else openpyxl.Workbook()
    if not d.get("template"): wb.remove(wb.active)
    for p in d["parts"]:
      ws = wb[p["name"]] if p["name"] in wb.sheetnames else wb.create_sheet(p["name"])
      if ws.max_row > 1: ws.delete_rows(2, ws.max_row - 1)
      for j, c in enumerate(p["columns"], 1): ws.cell(1, j, c)
      for i, r in enumerate(p["rows"], 2):
        for j, c in enumerate(p["columns"], 1):
          v = r.get(c, "")
          ws.cell(i, j, v)
    wb.save(path)
  elif d["kind"] == "csv":
    p = d["parts"][0] if d["parts"] else {"columns": [], "rows": []}
    with open(path, "w", newline="") as f:
      w = csv.DictWriter(f, fieldnames=p["columns"], extrasaction="ignore"); w.writeheader(); [w.writerow(r) for r in p["rows"]]
  elif d["kind"] == "json":
    p = d["parts"][0] if d["parts"] else {"rows": []}
    json.dump(p["rows"], open(path, "w"), indent=1)
  elif d["kind"] in ("md", "txt", "docx", "other"):
    text = d.get("text", "")
    if d["kind"] == "docx":
      try:
        import docx
        doc = docx.Document()
        for para in text.split("\n"): doc.add_paragraph(para)
        doc.save(path)
      except ImportError:
        open(os.path.splitext(path)[0] + ".md", "w").write(text); path = os.path.splitext(path)[0] + ".md"
    else:
      open(path, "w").write(text)
  out.append(path)
for z in job["zips"]:
  os.makedirs(os.path.dirname(z["path"]) or ".", exist_ok=True)
  with zipfile.ZipFile(z["path"], "w", zipfile.ZIP_DEFLATED) as zf:
    for m in z["members"]:
      if os.path.exists(m): zf.write(m, os.path.basename(m))
  out.append(z["path"])
print(json.dumps(out))
'''

REG_FIELDS = [("document", r"document|source|standard|reference"), ("clause", r"clause|section|article|paragraph"),
              ("requirement", r"requirement|description|rule|text"), ("value", r"value|limit|criterion"),
              ("applies_to", r"appl|item|scope|element"), ("id", r"(^|_)id$|^no$|number"), ("status", r"status|complian")]


class AssemblyStage(Stage):
  name = "7-assemble"

  async def run(self, spec: TaskSpec, kb: KnowledgeBase, ledger: RequirementLedger, store: DesignStore,
                templates: dict[str, str]) -> list[str]:
    """templates: deliverable file name -> path of a template workbook in the task's files, if one exists."""
    job = {"deliverables": [], "zips": []}
    for d in spec.deliverables:
      if d.kind == "zip":
        members = [x.path for x in spec.deliverables if x.name in d.contains]
        job["zips"].append({"path": d.path, "members": members})
        continue
      entry = {"path": d.path, "kind": d.kind, "parts": [], "template": templates.get(d.name.lower(), "")}
      texts = []
      for p in d.parts:
        cols = [c.name for c in p.columns]
        if p.kind == "text":
          sec = [(k.split("::", 1)[1], v) for k, v in store.texts.items() if k.startswith(p.name + "::")]
          texts.append("\n\n".join(f"## {s}\n\n{v}" if s else v for s, v in sec))
          continue
        if p.harness_written:
          rows = self.register_rows(cols, kb, ledger)
        else:
          by_item = store.rows.get(p.name, {})
          rows = [r for it in [i.id for i in spec.items] + ["*"] for r in by_item.get(it, [])]
        entry["parts"].append({"name": p.name, "columns": cols, "rows": rows})
      if texts:
        entry["text"] = (f"# {spec.title}\n\n" if d.kind in ("md", "docx") else "") + "\n\n".join(t for t in texts if t)
      job["deliverables"].append(entry)
    await self.ctx.ws.s.write_file("/tmp/eng/assemble.json", json.dumps(job))
    await self.ctx.ws.s.write_file("/tmp/eng/assemble.py", BUILDER)
    r = await self.ctx.ws.exec("python3 /tmp/eng/assemble.py /tmp/eng/assemble.json", 180)
    await self.log(f"built: {r.get('output', '').strip()[-600:]}")
    try:
      return json.loads(r.get("output", "").strip().splitlines()[-1])
    except (ValueError, IndexError):
      return []

  @staticmethod
  def register_rows(columns: list[str], kb: KnowledgeBase, ledger: RequirementLedger) -> list[dict]:
    rows = []
    for e in ledger.entries.values():
      a = e.answer
      if not a or a.outcome != "applied":
        continue
      r = kb.rules[e.rule_id]
      d = kb.documents[r.doc_id]
      docs = [os.path.basename(d.path) + (f" (rev {d.revision})" if d.revision else "")] + \
             [s for s in a.sources if s and s not in os.path.basename(d.path)]
      f = {"document": "; ".join(dict.fromkeys(docs)), "clause": r.clause, "requirement": a.statement or r.statement,
           "value": a.value or (f"{r.quantity.comparator} {r.quantity.value} {r.quantity.unit}".strip() if r.quantity else ""),
           "applies_to": ", ".join(e.items) if e.items != ["*"] else "all items", "id": e.id, "status": "applied"}
      rows.append({c: f.get(next((k for k, pat in REG_FIELDS if re.search(pat, c, re.I)), ""), "") for c in columns})
    return rows
