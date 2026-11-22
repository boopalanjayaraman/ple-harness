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

"""Stage 1: the task specification. The model writes it from the instruction (and template headers); code checks
that every name it uses appears in the instruction or a template, and fills the output folder."""

from __future__ import annotations

import os
import re

from ..model import json_block
from ..records import Column, Deliverable, Item, Part, TaskSpec
from .base import Stage


class SpecStage(Stage):
  name = "1-spec"

  async def run(self, instruction: str, templates: dict[str, list[str]], until: float) -> TaskSpec:
    """templates: sheet/file name -> header columns, from template documents (to copy names exactly)."""
    tpl = "\n".join(f"- {k}: {', '.join(v)}" for k, v in templates.items()) or "(none)"
    prompt = f"## Task instruction\n{instruction}\n\n## Template headers found in the task's files\n{tpl}"
    reply = await self.ctx.model.ask(self.ctx.guideline("spec"), prompt, self.name, until)
    spec = self.from_json(json_block(reply))
    notes = self.validate(spec, instruction, templates)
    for n in notes:
      await self.log(n)
    return spec

  # ------------------------------------------------------------ parse and validate
  def from_json(self, d: dict) -> TaskSpec:
    dels = []
    for x in d.get("deliverables") or []:
      parts = []
      for p in x.get("parts") or []:
        cols = [Column(name=str(c.get("name", "")), allowed=[str(a) for a in c.get("allowed") or []],
                       fmt=str(c.get("fmt") or ""), per_item=bool(c.get("per_item")))
                for c in p.get("columns") or [] if c.get("name")]
        parts.append(Part(name=str(p.get("name", "")), kind=str(p.get("kind") or "table"), columns=cols,
                          required_rows=[str(r) for r in p.get("required_rows") or []],
                          per_item=bool(p.get("per_item", True)), harness_written=bool(p.get("harness_written")),
                          description=str(p.get("description") or "")))
      dels.append(Deliverable(name=str(x.get("name", "")), path=str(x.get("path", "")), kind=str(x.get("kind") or ""),
                              parts=parts, contains=[str(c) for c in x.get("contains") or []]))
    items = [Item(id=str(i.get("id")), description=str(i.get("description") or "")) for i in d.get("items") or [] if i.get("id")]
    out = self.output_dir([x.path for x in dels])
    return TaskSpec(title=str(d.get("title") or ""), output_dir=out, deliverables=dels, items=items,
                    asks=[str(a) for a in d.get("asks") or []], constraints=[str(a) for a in d.get("constraints") or []],
                    judging=[str(a) for a in d.get("judging") or []], as_of=str(d.get("as_of") or ""))

  def output_dir(self, paths: list[str]) -> str:
    absd = [os.path.dirname(p) for p in paths if p.startswith("/")]
    return absd[0] if absd else os.path.join(self.ctx.session.workdir, "output")

  @staticmethod
  def validate(spec: TaskSpec, instruction: str, templates: dict[str, list[str]]) -> list[str]:
    """Names must appear in the instruction or a template. Unknown names are reported (kept: the model may have read
    them from a template we did not list); parts without columns and items without ids are dropped."""
    text = (instruction + "\n" + "\n".join(f"{k} {' '.join(v)}" for k, v in templates.items())).lower()
    notes = []
    for d in spec.deliverables:
      if d.name.lower() not in text:
        notes.append(f"deliverable name not found in the instruction: {d.name}")
      for p in d.parts:
        if p.name.lower() not in text:
          notes.append(f"part name not found in the instruction: {p.name}")
        for c in p.columns:
          if c.name.lower() not in text:
            notes.append(f"column {p.name}.{c.name} not found in the instruction")
      d.parts = [p for p in d.parts if p.kind == "text" or p.columns]
    ranged = set()                     # ids written as a range: "C01 ... C07", "C01 to C07", "C01-C07"
    for m in re.finditer(r"\b([A-Z]{1,4})(-?)(\d{1,4})`?\s*(?:…|\.\.\.|to|through|–|-)\s*`?\1\2(\d{1,4})\b", instruction):
      w = len(m.group(3))
      ranged |= {f"{m.group(1)}{m.group(2)}{k:0{w}d}" for k in range(int(m.group(3)), int(m.group(4)) + 1)}
    for i in spec.items:
      if i.id not in ranged and not re.search(re.escape(i.id), instruction):
        notes.append(f"item id not found in the instruction: {i.id}")
    notes.append(f"{len(spec.deliverables)} deliverables, {sum(len(d.parts) for d in spec.deliverables)} parts, "
                 f"{len(spec.items)} items; output folder {spec.output_dir}")
    return notes
