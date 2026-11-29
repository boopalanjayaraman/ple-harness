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

"""design: rule checks as code, run against the design data; accepted failures; saved design versions.

A rule check is a file in the working folder's checks/ defining `check(design, state)` that returns
(passed, message). `design` maps each JSON file in the design folder (name without .json) to its content; `state`
is the run's records (state.json).
"""

from __future__ import annotations

import json
import shlex
from typing import Any

from ..entities import Check, Tool, ToolResult
from . import param

RUNNER = r'''
import glob, importlib.util, json, os, sys
work = sys.argv[1]
design = {os.path.basename(p)[:-5]: json.load(open(p)) for p in glob.glob(os.path.join(work, "design", "*.json"))}
state = json.load(open(os.path.join(work, "state.json")))
out = {}
for p in sorted(glob.glob(os.path.join(work, "checks", "*.py"))):
    try:
        spec = importlib.util.spec_from_file_location("check", p)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        ok, msg = m.check(design, state)
        out[os.path.basename(p)[:-3]] = ["pass" if ok else "fail", str(msg)[:500]]
    except Exception as e:
        out[os.path.basename(p)[:-3]] = ["error", f"{type(e).__name__}: {e}"[:500]]
print("@@" + json.dumps(out))
'''


async def run_all_checks(state: Any) -> str:
  """Runs every rule check and updates its status; returns one line per check."""
  await state.save()
  await state.session.write_file(state.path("code", "run_checks.py"), RUNNER)
  out = await state.sh(f"python3 -I {shlex.quote(state.path('code', 'run_checks.py'))} {shlex.quote(state.work)}", 600)
  if "@@" not in out:
    return f"error: the checks did not run: {out[-600:]}"
  for cid, (status, msg) in json.loads(out.split("@@", 1)[1]).items():
    if cid in state.checks:
      state.checks[cid].status, state.checks[cid].message = status, msg
  await state.save()
  return state.render("checks")


async def write_check(state: Any, args: dict[str, Any]) -> ToolResult:
  """Saves a rule check and runs the checks once."""
  cid = "".join(ch if ch.isalnum() else "_" for ch in args.get("id") or state.new_id("C"))
  await state.session.write_file(state.path("checks", f"{cid}.py"), args["code"])
  state.checks[cid] = Check(cid, args["description"], args.get("requirement_ids") or [])
  await run_all_checks(state)
  c = state.checks[cid]
  return ToolResult(f"check {cid} saved; it {c.status}es: {c.message}" if c.status in ("pass", "fail")
                else f"check {cid} saved; it gives an error: {c.message}")


async def run_checks(state: Any, args: dict[str, Any]) -> ToolResult:
  """Runs every rule check."""
  del args
  return ToolResult(await run_all_checks(state))


async def accept_failure(state: Any, args: dict[str, Any]) -> ToolResult:
  """Accepts a failing check, with the reason."""
  if args["id"] not in state.checks:
    return ToolResult(f"error: no check {args['id']}")
  state.checks[args["id"]].accepted = args["reason"]
  await state.save()
  return ToolResult(f"failure of {args['id']} accepted")


async def save_version(state: Any, args: dict[str, Any]) -> ToolResult:
  """Saves the design folder as a numbered archive."""
  name = state.new_id("v")
  await state.session.write_file(state.path("versions", f"{name}.txt"), args.get("note") or "")
  await state.sh(f"tar czf {shlex.quote(state.path('versions', name + '.tgz'))} -C {shlex.quote(state.work)} design")
  return ToolResult(f"design saved as version {name}")


TOOLS = [
    Tool("write_check", "Write (or replace) an automatic rule check: code defining check(design, state) that returns "
         "(passed, message); design maps each JSON file in the design folder (name without .json) to its content. "
         "A value at or beyond a hard limit fails. It runs once when saved.",
         {"id": param("a short id"), "description": param("what it checks"),
          "requirement_ids": param("the requirements it checks", "array", items={"type": "string"}),
          "code": param("the Python code")}, ["description", "requirement_ids", "code"], write_check),
    Tool("run_checks", "Run every rule check against the current design data.", {}, [], run_checks),
    Tool("accept_failure", "Accept a check that cannot pass, with the reason.",
         {"id": param("the check"), "reason": param("why it cannot pass")}, ["id", "reason"], accept_failure),
    Tool("save_version", "Save the current design data as a version.", {"note": param("what it is")}, [], save_version),
]
