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

"""knowledge: the deliverables, the requirements (each source checked by code when added), and the conflicts and
strict readings with their decisions."""

from __future__ import annotations

import os
from typing import Any

from ..entities import KINDS, Conflict, Deliverable, Requirement, Tool, ToolResult
from . import param

async def set_deliverables(state: Any, args: dict[str, Any]) -> ToolResult:
  """Replaces the deliverables list, keeping what is known of each zip's member files."""
  old = {d.path: d for d in state.deliverables}
  state.deliverables = []
  for it in args["deliverables"]:
    path = state.resolve(it["path"])
    d = Deliverable(path, (it.get("kind") or os.path.splitext(path)[1].lstrip(".")).lower(), it.get("contains") or [])
    d.sources = old[path].sources if path in old else {}
    state.deliverables.append(d)
  unknown = [n for n in state.deliverable_names() if n not in state.instruction]
  await state.save()
  return ToolResult(state.render("deliverables") + (f"\nNot named in the instruction (check the spelling): "
                                                f"{', '.join(unknown)}" if unknown else ""))


async def add_requirements(state: Any, args: dict[str, Any]) -> ToolResult:
  """Adds each requirement and checks its quote against its source."""
  rows = []
  for it in args["requirements"]:
    r = Requirement(state.new_id("R"), it.get("text") or it["quote"], it["quote"], it["file"], str(it.get("page", "")),
                    it.get("clause", ""), it.get("applies_to") or [], it.get("kind") if it.get("kind") in KINDS
                    else "hard")
    await state.verify(r)
    state.requirements[r.id] = r
    rows.append(f"{r.id}: {'source found' if r.verified else 'SOURCE NOT FOUND: quote its exact words'}")
  await state.save()
  return ToolResult("\n".join(rows))


async def fix_requirement(state: Any, args: dict[str, Any]) -> ToolResult:
  """Changes a requirement (its source is checked again) or removes it."""
  r = state.requirements.get(args["id"])
  if r is None:
    return ToolResult(f"error: no requirement {args['id']}")
  if args.get("remove"):
    del state.requirements[r.id]
  else:
    for k in ("text", "quote", "file", "page", "clause", "applies_to", "kind"):
      if args.get(k):
        setattr(r, k, args[k])
    await state.verify(r)
  await state.save()
  return ToolResult(f"{r.id} removed" if args.get("remove") else f"{r.id}: {'source found' if r.verified else 'SOURCE NOT FOUND'}")


async def list_requirements(state: Any, args: dict[str, Any]) -> ToolResult:
  """Lists every requirement in full."""
  del args
  return ToolResult("\n".join(f"{r.id} [{r.kind}{'' if r.verified else ', SOURCE NOT FOUND'}] {r.text} | \"{r.quote}\" | "
                          f"{r.file} p{r.page} {r.clause} | {', '.join(r.applies_to)}"
                          for r in state.requirements.values()) or "(none)")


async def add_conflict(state: Any, args: dict[str, Any]) -> ToolResult:
  """Records a disagreement (or an unclear rule) and its decision."""
  c = Conflict(state.new_id("K"), args["topic"], args["says"], args["decision"], args.get("rule", ""))
  state.conflicts[c.id] = c
  await state.save()
  return ToolResult(f"{c.id} recorded")


REQ = {"type": "object", "required": ["quote", "file"], "properties": {
    "text": param("the requirement in one sentence, with its number and unit"),
    "quote": param("the source's exact words"), "file": param("the source document's path, or 'instruction'"),
    "page": param("page"), "clause": param("clause, section, table or note"),
    "applies_to": param("the deliverables, parts or items it binds", "array", items={"type": "string"}),
    "kind": param("hard: a design rule with a limit; format: what a file must contain; deliverable: what to hand in; "
              "soft: a preference", enum=list(KINDS))}}

TOOLS = [
    Tool("set_deliverables", "Record the exact list of deliverables (replaces it): each file to hand in with its exact "
         "path, kind, and a zip's member names.",
         {"deliverables": param("the deliverables", "array", items={"type": "object", "required": ["path"], "properties": {
             "path": param("exact path"), "kind": param("xlsx, md, csv, docx, zip, ..."),
             "contains": param("a zip's member names", "array", items={"type": "string"})}})},
         ["deliverables"], set_deliverables),
    Tool("add_requirements", "Add requirements, one rule each, each with its source's exact words, file, page and "
         "clause. The harness checks each quote is in its source.",
         {"requirements": param("the requirements", "array", items=REQ)}, ["requirements"], add_requirements),
    Tool("fix_requirement", "Change a requirement (its source is checked again), or remove it.",
         {"id": param("the requirement's id"), "remove": param("remove it", "boolean"), **REQ["properties"]}, ["id"],
         fix_requirement),
    Tool("list_requirements", "List every requirement in full.", {}, [], list_requirements),
    Tool("add_conflict", "Record where documents disagree (or one supersedes or amends another), or where a rule is "
         "unclear: what each says, the decision (what governs, or the strict reading followed), and why.",
         {"topic": param("what it is about"), "says": param("what each document says, with its source"),
          "decision": param("what governs"), "rule": param("why: the order of precedence applied")},
         ["topic", "says", "decision"], add_conflict),
]
