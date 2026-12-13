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

"""ToolLayer: the tool layer's contract (PRD-6).

Decisions:
  - Every result is capped at about 1,500 tokens: over that, the full output is saved to artifacts/ in the memory
    folder and the model gets the first ~20 lines, the full size and the path.
  - A failing tool never crashes the loop: its error comes back as text, an error is opened in working memory, and
    it is closed when the same step (same tool and key) later succeeds.
  - Every call is logged as an action in working memory, whatever happens.
  - The tool list is fixed at the start of the run (harness tools in a fixed order, then app tools) and never
    changes, so it is cached.
  - After every `run`, the scripts' outbox is collected and the memory export refreshed (memory/bridges.py).
  - Writes only in the allowed places (the task's output locations and the working area in the task container).
  - The tool list stays the same in every stretch (so it is cached); what a stretch does not allow is refused when
    called, with the reason: run and write in the plan step (it plans, it does not work), write in the review (it
    checks, it does not change outputs).
  - With V6_PLAN2 on, each stage is the exception: it is offered exactly the tools its prompt lists (STAGE_TOOLS; its
    own request, so its own cache), and anything else is refused there. submit_plan and submit_review are refused
    outside their stage. In these stages solve's description carries its programming reference
    (prompts/solve_reference.py), which no longer sits in the work instructions.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

from ..memory import bridges
from ..memory.entities import ActionEntry, ErrorEntry
from ..memory.memory import Memory
import dataclasses

from . import (app, check, finish, get, list_records, look, plan, query, read, record, run, scaffold, search, solve,
               submit_plan, submit_review, write)
from ..prompts.memory_schema import MEMORY_SCHEMA
from ..prompts.solve_reference import ESTIMATE_REFERENCE, SOLVE_REFERENCE
from ..prompts.stage_tools import PLAN_FIELDS, RECORD_KINDS
from .entities import ToolContext, ToolOutput, ToolResult, ToolSpec

CAP_TOKENS = 1500
CHARS_PER_TOKEN = 4
PREVIEW_LINES = 20
HARNESS_TOOLS = (run, read, search, get, list_records, query, look, write, scaffold, record, plan, check, finish, solve)
COMPUTE_TOOLS = ("solve",)   # offered only with the computation runtime on (PRD-10)
PLAN2_TOOLS = (search, read, submit_plan)   # the plan step's tools with V6_PLAN2 on, and nothing else there
# Each stage's tools with V6_PLAN2 on, as its prompt lists them (Stage prompts (draft), "Tools in this step").
STAGE_TOOLS = {"plan2": PLAN2_TOOLS,
               "work2": (search, read, get, list_records, query, record, solve, run, write, scaffold, check, plan),
               "review2": (search, read, get, list_records, query, run, solve, check, submit_review),
               "final2": (read, run, write, check, finish),
               "replan2": (plan, search, read),
               "precedence2": (search, read, record)}
OWN_STAGE = {"submit_plan": "plan2", "submit_review": "review2"}   # tools that belong to one stage only
REFUSED = "not allowed in this stretch"   # a refusal is answered, but opens no error: nothing failed
NOT_IN = {"plan": {"run": "the plan step does not run commands: make it a step of a plan item",
                   "write": "the plan step does not write files: make it a step of a plan item",
                   "scaffold": "the scaffold runs by itself once the plan passes its check"},
          "review": {"write": "the review does not change outputs: add a fix item with plan instead",
                     "scaffold": "the review does not change outputs: add a fix item with plan instead"},
          "final": {"plan": "final assembly only assembles: write the results into the deliverable, then finish"}}
PLAN2_ONLY = "the plan step may use search and read only, then submit_plan with the whole plan"
NOT_IN_STAGE = "this step's tools are: {tools}"


class ToolLayer:

  def __init__(self, session: Any, memory: Memory, workspace: str, task_root: str, output_paths: list[str],
               agent_mem_root: str = bridges.ROOT, task_folder: str = "", settings: Any = None):
    """workspace: the memory folder (artifacts/ goes there); task_root: the task's folder in its container;
    output_paths: where writes are allowed in the task's container; agent_mem_root: the scripts' folder there."""
    self.ctx = ToolContext(session=session, memory=memory, workspace=workspace, task_root=task_root, task_folder=task_folder or task_root,
                           output_paths=list(output_paths), agent_mem_root=agent_mem_root, settings=settings)
    self.tools = {module.SPEC.name: module for module in (*HARNESS_TOOLS, submit_plan, submit_review)}
    self.app_specs: list[ToolSpec] = []
    self.saved = 0   # artifacts saved so far, for unique names

  def set_stretch(self, mode: str, round_number: int, pass_name: str = "") -> None:
    """The stretch the next calls belong to: plan, work, review or final, the round, and the pass."""
    self.ctx.mode, self.ctx.round, self.ctx.pass_name = mode, round_number, pass_name

  def list_tools(self) -> list[ToolSpec]:
    """Every tool's name, one-line description and input fields, in a fixed order (solve only with the runtime on)."""
    compute = self.ctx.settings is not None and self.ctx.settings.compute
    return [m.SPEC for m in HARNESS_TOOLS if compute or m.SPEC.name not in COMPUTE_TOOLS] + self.app_specs

  def plan2_tools(self) -> list[ToolSpec]:
    """The plan step's tools with V6_PLAN2 on: search, read and submit_plan."""
    return self.stage_tools("plan2")

  def stage_tools(self, stage: str) -> list[ToolSpec]:
    """One stage's tools with V6_PLAN2 on, in its prompt's order; solve with its programming reference (and the
    estimate's with V6_ESTIMATE), and only with the computation runtime on."""
    settings = self.ctx.settings
    compute = settings is not None and settings.compute
    specs = []
    for module in STAGE_TOOLS[stage]:
      if module is solve and not compute:
        continue
      specs.append(stage_spec(module, settings))
    return specs

  def register_app_tools(self, app_tools: list[dict[str, Any]]) -> list[ToolSpec]:
    """Adds the session's app tools under their app's name; called once, before the first call (app tools are not
    built in this work order, so a task that offers them is refused here)."""
    if app_tools:
      self.app_specs = app.specs_for(app_tools)
    return self.app_specs

  async def call(self, name: str, args: dict[str, Any], step: int, call_id: str) -> ToolResult:
    """Runs one tool: the result capped, the action logged, errors opened or closed."""
    started = time.monotonic()
    self.ctx.step = step

    # 1. Run it; any failure comes back as text.
    module = self.tools.get(name)
    refused = refusal(self.ctx.mode, name)
    if module is None:
      output = ToolOutput(text="", ok=False, error=f"there is no tool named {name}", error_key=name)
    elif refused:
      output = ToolOutput(text="", ok=False, error=refused, error_key=REFUSED)
    else:
      try:
        output = await module.run(self.ctx, args)
      except Exception as exc:  # pylint: disable=broad-except
        output = ToolOutput(text="", ok=False, error=f"{type(exc).__name__}: {exc}", error_key=name)

    # 2. After a script ran: its outbox into memory, and a fresh export for the next scripts.
    if name == "run":
      output.text += await self._collect_outbox()

    # 3. Capped, logged, and its error opened or closed.
    result = self._capped(output, name, step)
    self._log(name, args, output, result, step, call_id, time.monotonic() - started)
    return result

  async def _collect_outbox(self) -> str:
    """The outbox's records added to memory; a note of what happened, for the model."""
    try:
      results = await bridges.collect_outbox(self.ctx.memory, self.ctx.session, self.ctx.agent_mem_root)
      await bridges.write_export(self.ctx.memory, self.ctx.session, self.ctx.agent_mem_root)
    except Exception as exc:  # pylint: disable=broad-except
      return f"\n[memory outbox not collected: {type(exc).__name__}: {exc}]"
    if not results:
      return ""
    rejected = [r.reason for r in results if not r.accepted]
    notes = [n for r in results if r.accepted for n in r.notes]   # a failed limit, a possible conflict: told at once
    note = f"\n[memory outbox: {len(results) - len(rejected)} records added"
    note += (f", {len(rejected)} rejected: " + "; ".join(rejected[:5])) if rejected else ""
    return note + ("; notes: " + "; ".join(notes[:5]) if notes else "") + "]"

  def _capped(self, output: ToolOutput, name: str, step: int) -> ToolResult:
    """The result as the model gets it: whole when small; else the first lines, the size and the saved file."""
    text = output.text if output.ok else f"error: {output.error}" + (f"\n{output.text}" if output.text else "")
    status = "ok" if output.ok else "error"
    if len(text) <= CAP_TOKENS * CHARS_PER_TOKEN:
      return ToolResult(status=status, preview=text, full_chars=len(text), images=output.images,
                        finished=output.finished, final_message=output.final_message)

    # Over the cap: saved in full, and a preview of the first lines.
    self.saved += 1
    folder = os.path.join(self.ctx.workspace, "artifacts")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"step{step:03d}-{name}-{self.saved}.txt")
    with open(path, "w", encoding="utf8") as f:
      f.write(text)
    head = "\n".join(text.splitlines()[:PREVIEW_LINES])[:CAP_TOKENS * CHARS_PER_TOKEN - 200]
    preview = f"{head}\n[... {len(text):,} characters in total; the full result is saved at {path} (read it with read)]"
    return ToolResult(status=status, preview=preview, full_chars=len(text), artifact_path=path, images=output.images,
                      finished=output.finished, final_message=output.final_message)

  def _log(self, name: str, args: dict[str, Any], output: ToolOutput, result: ToolResult, step: int, call_id: str,
           seconds: float) -> None:
    """The action, always; an error opened on failure, or the same step's open errors closed on success."""
    memory = self.ctx.memory
    memory.log_action(ActionEntry(step=step, call_id=call_id, tool=name, inputs_short=json.dumps(args)[:200],
                                  outcome=result.status, artifact_path=result.artifact_path,
                                  duration_s=round(seconds, 2)))
    if not output.ok and output.error_key != REFUSED:
      memory.log_error(ErrorEntry(step=step, tool=name, key=output.error_key, message=output.error[:500]))
    elif output.error_key:
      memory.resolve_errors(name, output.error_key, f"succeeded at step {step}")


def stage_spec(module: Any, settings: Any) -> ToolSpec:
  """A tool's spec in the stages (V6_PLAN2, Dec 13): solve with its programming reference, record with each kind's
  fields, query with the memory schema, plan without caps; the others as they are."""
  spec = module.SPEC
  if module is solve:
    reference = SOLVE_REFERENCE + ("\n" + ESTIMATE_REFERENCE if settings.estimate else "")
    return dataclasses.replace(spec, description=f"{spec.description}\n{reference}")
  if module is record:
    kinds = "requirement, fact, finding, decision, work_item, precedence, precedence_none, deliverable"
    return dataclasses.replace(spec, description=f"Add or update a record ({kinds}), with its source and an exact "
                               f"quote. Calculations come from solve.\n{RECORD_KINDS}",
                               fields={**spec.fields, "kind": ("string", kinds),
                                       "fields": ("object", "the kind's fields, as listed above")})
  if module is query:
    return dataclasses.replace(spec, description=f"Run a read-only SQL query on the memory database.\n{MEMORY_SCHEMA}")
  if module is plan:
    return dataclasses.replace(spec, description="Add, update or block a plan item.",
                               fields={**spec.fields, "fields": ("object", PLAN_FIELDS)})
  return spec


def refusal(mode: str, name: str) -> str:
  """Why the stretch doesn't allow the tool, or "" when it does."""
  # 1. A stage (V6_PLAN2): only the tools its prompt lists.
  if mode in STAGE_TOOLS:
    names = [m.SPEC.name for m in STAGE_TOOLS[mode]]
    if name in names:
      return ""
    return PLAN2_ONLY if mode == "plan2" else NOT_IN_STAGE.format(tools=", ".join(names))
  # 2. A tool that belongs to one stage, elsewhere; then the old steps' refusals.
  if name in OWN_STAGE:
    return f"{name} belongs to the {OWN_STAGE[name].rstrip('2')} step"
  return NOT_IN.get(mode, {}).get(name, "")


def openai_tools(specs: list[ToolSpec]) -> list[dict[str, Any]]:
  """The tool list in the model API's format (OpenAI function tools)."""
  tools = []
  for spec in specs:
    properties = {}
    for field, (kind, description) in spec.fields.items():
      properties[field] = {"type": kind, "description": description} if description else {"type": kind}
    tools.append({"type": "function", "function": {"name": spec.name, "description": spec.description,
                                                   "parameters": {"type": "object", "properties": properties,
                                                                  "required": list(spec.required)}}})
  return tools
