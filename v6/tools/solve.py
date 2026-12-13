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

"""The `solve` tool (PRD-10): a short script, run in the harness's own container with the building blocks, its inputs
taken from memory with their units, its results recorded as calculations. Offered only with V6_COMPUTE on.

Steps: the inputs by id from memory (a fact's value, a requirement's value, a calculation's result, each with its
unit); task files copied in; the script run in the sandbox (runtime/sandbox.py); each RESULT recorded as a
calculation (script "solve:<hash>", its inputs, the requirements in checks), which memory tests against the limits;
a solve record for the run log.

Decisions:
  - The script and its call (inputs, files, checks) are kept in the memory folder by the script's hash, so code can
    re-run it when an input changes (rerun_solve, PRD-10 requirement 3).
  - A result failing a requirement's limits makes the status "rule failed"; the calculation is still recorded (it
    is what the design gives) and the requirement is marked failed, a gap for the next round.
  - In the review with V6_PLAN2 (Dec 13), solve recomputes without saving: no calculation records, no requirement
    status changes, and no outputs; its results come back to the reviewer only.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec
from .paths import task_path
from .write import allowed

from ..memory.entities import Calculation
from ..runlog.entities import SolveRecord
from ..runtime.entities import SandboxJob, SandboxResult
from ..runtime.sandbox import run_script

SPEC = ToolSpec(name="solve", description="Calculate in code: a short Python script with the building blocks, its "
                "inputs from memory by id (as quantities with units), its RESULT recorded as calculations.",
                fields={"purpose": ("string", "a short label, e.g. 'size cable for W01'"),
                        "work_item": ("string", "the work item it serves"),
                        "inputs": ("array", "ids of facts, requirements or calculations; INPUTS[id] in the script"),
                        "files": ("array", "task files to copy in; FILES[name] is the copy's path"),
                        "script": ("string", "Python that fills RESULT[name] = Q(value, unit) or a text"),
                        "checks": ("array", "ids of requirements the results apply (tested against their limits)"),
                        "outputs": ("object", "files the script wrote in its folder -> the task path to copy each to "
                                              "(the task's output folder only), e.g. a workbook filled by "
                                              "blocks.write_estimate")},
                required=["purpose", "script"])
NUMBER = re.compile(r"-?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE]-?\d+)?")
VALUE_FIELD = {"fact": "value", "requirement": "value", "calculation": "result"}


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  if ctx.settings is None or not ctx.settings.compute:
    return ToolOutput(text="", ok=False, error="solve is not available in this run", error_key="solve")
  if ctx.mode == "review2" and args.get("outputs"):
    return ToolOutput(text="", ok=False, error="the review changes nothing: recompute without outputs", error_key="solve")
  # 1. The call, kept by its script's hash so it can be re-run.
  call = {"purpose": str(args.get("purpose", "")), "work_item": str(args.get("work_item") or ""),
          "inputs": [str(i) for i in args.get("inputs") or []], "files": [str(f) for f in args.get("files") or []],
          "checks": [str(c) for c in args.get("checks") or []], "script": str(args["script"]),
          "outputs": {str(k): str(v) for k, v in (args.get("outputs") or {}).items()}}
  digest = hashlib.sha256(call["script"].encode()).hexdigest()[:16]

  # 2. Run, then record each result as a calculation.
  result, inputs, folder = await run_call(ctx.memory, ctx.session, ctx.workspace, ctx.task_root, ctx.settings, call,
                                          digest)
  recorded, notes = {}, []
  if result.status == "ok" and ctx.mode == "review2":
    # The review recomputes without saving (Dec 13): no calculation records, no requirement status changes.
    notes.append("recomputed for the review: nothing recorded")
  elif result.status == "ok":
    recorded, notes = record_results(ctx.memory, call, digest, result)
    save_call(ctx.workspace, digest, call, list(recorded.values()))
    notes += await copy_outputs(ctx, folder, call["outputs"])
  calculation_ids = list(recorded.values())
  failed = next((c for c in call["checks"] if ctx.memory.conn.execute(
      "SELECT 1 FROM records WHERE id = ? AND current = 1 AND status = 'failed'", (c,)).fetchone()), "")
  status = "rule failed" if failed else result.status

  # 3. The solve record, for the loop to write to the run log; then the answer.
  ctx.solve_records.append(SolveRecord(
      call_id="", status=status, script_hash=digest, work_item=call["work_item"], input_ids=call["inputs"],
      calculation_ids=calculation_ids, failed_requirement=failed, residual=result.residual,
      duration_s=result.duration_s, memory_kb=result.memory_kb, purpose=call["purpose"], inputs=inputs,
      results=[{"name": n, **v} for n, v in result.results.items()], printed=result.printed[-2000:],
      script=call["script"], diagnostics=result.error))
  shown = "; ".join(f"{n} = {v.get('text', '')}{v.get('value', '')} {v.get('unit', '')}".strip()
                    + (f" ({recorded[n]})" if n in recorded else "") for n, v in result.results.items())
  text = f"status: {status}\nresults: {shown or '-'}" + (f"\nnotes: {'; '.join(notes)}" if notes else "")
  text += (f"\nprinted:\n{result.printed[-1500:]}" if result.printed.strip() else "")
  if result.status != "ok":
    return ToolOutput(text=text, ok=False, error=f"{result.status}: {result.error}", error_key="solve")
  return ToolOutput(text=text, error_key="solve")


async def run_call(memory: Any, session: Any, workspace: str, task_root: str, settings: Any, call: dict[str, Any],
                   digest: str) -> tuple[SandboxResult, list[dict[str, Any]], str]:
  """The call's script run in a fresh folder, with its inputs from memory now and its files copied in."""
  # 1. The inputs, as values with units (or texts); an unknown id fails the call.
  inputs, shown = {}, []
  for record_id in call["inputs"]:
    try:
      view = memory.get(record_id)
    except KeyError:
      return SandboxResult(status="script error", error=f"no record {record_id}"), shown, ""
    raw = str(view.fields.get(VALUE_FIELD.get(view.kind, "value"), ""))
    number = NUMBER.search(raw)
    inputs[record_id] = ({"value": float(number.group().replace(",", "")), "unit": view.fields.get("unit", "")}
                         if number else {"text": raw})
    shown.append({"id": record_id, **inputs[record_id]})

  # 2. A fresh folder, with the files copied in.
  folder = new_folder(workspace, digest)
  files = {}
  for path in call["files"]:
    full = path if path.startswith("/") else f"{task_root.rstrip('/')}/{path}"
    local = os.path.join(folder, os.path.basename(path))
    with open(local, "wb") as f:
      f.write(await session.read_file(full))
    files[os.path.basename(path)] = local

  # 3. The sandbox.
  result = await run_script(SandboxJob(script=call["script"], inputs=inputs, files=files, folder=folder,
                                       cpu_sec=settings.solve_cpu_sec, wall_sec=settings.solve_wall_sec,
                                       memory_mb=settings.solve_memory_mb, output_chars=settings.solve_output_chars))
  return result, shown, folder


async def copy_outputs(ctx: ToolContext, folder: str, outputs: dict[str, str]) -> list[str]:
  """Each file the script wrote, copied to its task path (only where the write tool may write); notes of what was
  copied or refused."""
  notes = []
  for name, target in outputs.items():
    local, path = os.path.join(folder, os.path.basename(name)), task_path(ctx, target)
    if not allowed(ctx, path):
      notes.append(f"{name} not copied: writing is allowed only under {', '.join(ctx.output_paths)}")
    elif not os.path.isfile(local):
      notes.append(f"{name} not copied: the script wrote no such file in its folder")
    else:
      with open(local, "rb") as f:
        await ctx.session.write_file(path, f.read())
      notes.append(f"{name} copied to {path}")
  return notes


def new_folder(workspace: str, digest: str) -> str:
  """A fresh scratch folder for one run, numbered in order."""
  parent = os.path.join(workspace, "solve")
  os.makedirs(parent, exist_ok=True)
  folder = os.path.join(parent, f"{len(os.listdir(parent)) + 1:04d}-{digest}")
  os.makedirs(folder)
  return folder


def record_results(memory: Any, call: dict[str, Any], digest: str,
                   result: SandboxResult) -> tuple[dict[str, str], list[str]]:
  """Each result as a calculation record; each recorded result's id by its name, and memory's notes (limit tests
  among them)."""
  ids, notes = {}, []
  for name, value in result.results.items():
    calculation = Calculation(name=name, result=str(value.get("value", value.get("text", ""))),
                              unit=str(value.get("unit", "")), script=f"solve:{digest}", function="solve",
                              inputs=value.get("inputs", call["inputs"]), work_item=call["work_item"],
                              requirements=call["checks"], tag=str(value.get("tag", "")))
    recorded = memory.add_record(calculation)
    if recorded.accepted:
      ids[name] = recorded.record_id
      notes += recorded.notes
    else:
      notes.append(f"{name} not recorded: {recorded.reason}")
  return ids, notes


def save_call(workspace: str, digest: str, call: dict[str, Any], calculation_ids: list[str]) -> None:
  """The call and the calculations it made, kept for a re-run."""
  folder = os.path.join(workspace, "scripts")
  os.makedirs(folder, exist_ok=True)
  with open(os.path.join(folder, f"{digest}.json"), "w", encoding="utf8") as f:
    json.dump({**call, "calculation_ids": calculation_ids}, f)


async def rerun_solve(memory: Any, session: Any, workspace: str, task_root: str, settings: Any,
                      digest: str) -> SandboxResult:
  """A kept solve call run again with its inputs as they are now; its calculations updated when it succeeds."""
  # 1. The kept call.
  path = os.path.join(workspace, "scripts", f"{digest}.json")
  if not os.path.exists(path):
    return SandboxResult(status="script error", error="the solve call was not kept")
  with open(path, encoding="utf8") as f:
    call = json.load(f)

  # 2. Run again; each calculation updated with its new result (and tested against its limits again).
  result, _, _ = await run_call(memory, session, workspace, task_root, settings, call, digest)
  if result.status == "ok":
    by_name = {memory.get(i).fields.get("name"): i for i in call["calculation_ids"]}
    for name, value in result.results.items():
      if name in by_name:
        memory.update_record(by_name[name], {"result": str(value.get("value", value.get("text", ""))),
                                             "unit": str(value.get("unit", ""))})
  return result
