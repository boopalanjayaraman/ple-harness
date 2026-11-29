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

"""outputs: write deliverables, build a zip, check every deliverable. The orchestrator uses the same code for the
draft placeholders, for rebuilding each zip from its members after the last change, and for the final check."""

from __future__ import annotations

import json
import os
import shlex
from typing import Any

from ..entities import Deliverable, Tool, ToolResult
from ..state import PLACEHOLDER
from . import param

# Opens each deliverable (and each zip member) with the library for its kind; flags placeholders and TBD.
CHECK = r'''
import io, json, re, sys, zipfile
spec = json.load(open(sys.argv[1]))
bad_text = re.compile(r"\bTBD\b|" + re.escape(spec["mark"]))
def text_of(name, data):
    ext = name.rsplit(".", 1)[-1].lower()
    if ext in ("xlsx", "xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data))
        return " ".join(str(v) for ws in wb for row in ws.iter_rows(values_only=True) for v in row if v is not None)
    if ext == "docx":
        import docx
        d = docx.Document(io.BytesIO(data))
        return " ".join([p.text for p in d.paragraphs] + [c.text for t in d.tables for r in t.rows for c in r.cells])
    if ext == "json":
        json.loads(data)
    if ext == "pdf":
        return "" if data.startswith(b"%PDF") else "TBD (not a PDF)"
    return data.decode("utf-8", "replace")
out = []
for d in spec["deliverables"]:
    problems = []
    try:
        data = open(d["path"], "rb").read()
        if d["kind"] == "zip":
            z = zipfile.ZipFile(io.BytesIO(data))
            names = z.namelist()
            problems += [f"member {m} missing" for m in d["contains"] if m not in names]
            parts = [(n, z.read(n)) for n in names if not n.endswith("/")]
        else:
            parts = [(d["path"], data)]
        for name, part in parts:
            try:
                if not part.strip():
                    problems.append(f"{name} is empty")
                elif bad_text.search(text_of(name, part)):
                    problems.append(f"{name} has placeholder text (TBD or a draft)")
            except ImportError:
                pass   # no library to open it in this container
            except Exception as e:
                problems.append(f"{name} does not open: {type(e).__name__}: {e}"[:200])
    except FileNotFoundError:
        problems.append("missing")
    except Exception as e:
        problems.append(f"does not open: {type(e).__name__}: {e}"[:200])
    out.append({"path": d["path"], "problems": problems})
print("@@" + json.dumps(out))
'''

# Builds a zip from {member name: source file}; a missing source is left out (the check then reports it).
ZIP = r'''
import json, os, sys, zipfile
spec = json.load(open(sys.argv[1]))
os.makedirs(os.path.dirname(spec["path"]), exist_ok=True)
with zipfile.ZipFile(spec["path"], "w", zipfile.ZIP_DEFLATED) as z:
    for name, source in spec["members"].items():
        if os.path.isfile(source):
            z.write(source, name)
print("ok")
'''


async def _script(state: Any, name: str, code: str, spec: Any) -> str:
  """Saves one of this file's helper scripts and its input in the working folder, and runs it."""
  await state.session.write_file(state.path("code", f"{name}.py"), code)
  await state.session.write_file(state.path("code", f"{name}.json"), json.dumps(spec))
  return await state.sh(f"python3 -I {shlex.quote(state.path('code', name + '.py'))} "
                        f"{shlex.quote(state.path('code', name + '.json'))}", 300)


async def check_all(state: Any) -> list[str]:
  """Opens every deliverable, sets its status, and returns the problems found (empty when all are fine)."""
  spec = {"mark": PLACEHOLDER, "deliverables": [{"path": d.path, "kind": d.kind, "contains": d.contains}
                                                 for d in state.deliverables]}
  out = await _script(state, "check", CHECK, spec)
  if "@@" not in out:
    return [f"the check did not run: {out[-300:]}"]
  problems = []
  for d, r in zip(state.deliverables, json.loads(out.split("@@", 1)[1])):
    d.status = "; ".join(r["problems"]) or "ok"
    problems += [f"{d.path}: {p}" for p in r["problems"]]
  await state.save()
  return problems


async def rebuild_zips(state: Any) -> None:
  """Rebuilds each zip from the files its members came from, so it never holds a stale member."""
  for d in state.deliverables:
    if d.kind == "zip" and d.sources:
      await _script(state, "zip", ZIP, {"path": d.path, "members": d.sources})


async def write_placeholders(state: Any) -> None:
  """A rough draft of each deliverable not yet on disk: a copy of a matching template, or a line of placeholder
  text for a text file. A zip gets drafts of its members."""
  for d in state.deliverables:
    if "yes" in await state.sh(f"test -e {shlex.quote(d.path)} && echo yes"):
      continue   # never replace what is already there
    for name in d.contains if d.kind == "zip" else [os.path.basename(d.path)]:
      target = shlex.quote(state.path("draft", name) if d.kind == "zip" else d.path)
      stem = os.path.splitext(name)[0].lower()
      template = next((state.resolve(f) for f in state.files
                       if "template" in f.lower() and os.path.basename(f).lower().startswith(stem)), "")
      if template:
        await state.sh(f"mkdir -p $(dirname {target}) && cp {shlex.quote(template)} {target}")
      elif name.rsplit(".", 1)[-1].lower() in ("md", "txt", "csv"):
        await state.sh(f"mkdir -p $(dirname {target}) && echo {shlex.quote(PLACEHOLDER)} > {target}")
    if d.kind == "zip" and d.contains:
      d.sources = {n: state.path("draft", n) for n in d.contains}
      await _script(state, "zip", ZIP, {"path": d.path, "members": d.sources})


async def write_file(state: Any, args: dict[str, Any]) -> ToolResult:
  """Writes a text file, only inside the task's folder or the working folder."""
  if not state.inside(args["path"]):
    return ToolResult(f"error: write only inside {state.root} or {state.work}")
  await state.session.write_file(state.resolve(args["path"]), args["content"])
  return ToolResult(f"wrote {state.resolve(args['path'])}")


async def make_zip(state: Any, args: dict[str, Any]) -> ToolResult:
  """Builds the zip and remembers its member files, so it can be rebuilt after later changes."""
  path = state.resolve(args["path"])
  members = {os.path.basename(m): state.resolve(m) for m in args["members"]}
  out = await _script(state, "zip", ZIP, {"path": path, "members": members})
  if "ok" not in out:
    return ToolResult(f"error: the zip was not built: {out[-500:]}")
  d = next((d for d in state.deliverables if d.path == path), None)
  if d is None:
    d = Deliverable(path, "zip", list(members))
    state.deliverables.append(d)
  d.sources = members
  await state.save()
  return ToolResult(f"built {path} with {', '.join(members)}; it is rebuilt from these files after the last change")


async def check_deliverables(state: Any, args: dict[str, Any]) -> ToolResult:
  """Opens every deliverable and reports its problems."""
  del args
  problems = await check_all(state)
  return ToolResult("\n".join(problems) or f"all {len(state.deliverables)} deliverables open, with no placeholder left")


TOOLS = [
    Tool("write_file", "Write a text file (report, CSV, JSON, script) in the task's folder or the working folder. "
         "Write workbooks and Word files with run_python (openpyxl, python-docx).",
         {"path": param("the file"), "content": param("the full text")}, ["path", "content"], write_file),
    Tool("make_zip", "Build a zip from its member files (each stored under its own file name). The harness rebuilds "
         "it from the same files after the last change.",
         {"path": param("the zip"), "members": param("the member files", "array", items={"type": "string"})},
         ["path", "members"], make_zip),
    Tool("check_deliverables", "Open every deliverable (and each zip member) and report anything missing, empty, "
         "damaged or still a placeholder.", {}, [], check_deliverables),
]
