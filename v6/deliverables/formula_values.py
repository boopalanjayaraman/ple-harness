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

"""save_formula_values: before hand-in, every workbook of the deliverable gets its formula cells' values saved, with
the formulas kept live (run18 fix 2, Dec 12: every formula cell was saved without a value, so the grader read totals,
loaded labor rates and project cost as empty). Works with V6_COMPUTE on or off.

Decisions:
  - Each workbook is evaluated in its own process (formula_child.py), with a time limit, so a slow or broken workbook
    can't stop hand-in; it is then written back in place.
  - Which workbooks: each recorded workbook output, and each workbook member of a zip, read and written beside the zip
    (the zip is rebuilt from its members after this, deliverables/package.py).
  - check lists the formula cells that couldn't be evaluated (formula_problems), as a note: an engine limit doesn't
    block hand-in. Results are kept by the workbook's bytes, so an unchanged workbook isn't evaluated twice.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import posixpath
import shlex
import sys
import tempfile
from typing import Any

from .entities import CheckProblem, DeliverableSpec, OutputFile
from .output_files import output_files
from .register import UNPACK

CHILD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "formula_child.py")
TIMEOUT_SEC = 180
SHEET_FORMATS = ("xlsx", "xlsm")
SEEN: dict[str, dict[str, Any]] = {}   # a workbook's sha256 -> its result, so check doesn't evaluate it twice


async def evaluate(data: bytes) -> tuple[bytes, dict[str, Any]]:
  """The workbook with its formula values saved, and {"saved": n, "failed": [...]}; on failure, the workbook as it
  was and the reason."""
  digest = hashlib.sha256(data).hexdigest()
  folder = tempfile.mkdtemp()
  source, target = os.path.join(folder, "in.xlsx"), os.path.join(folder, "out.xlsx")
  with open(source, "wb") as f:
    f.write(data)
  # 1. The child process, with its time limit.
  child = await asyncio.create_subprocess_exec(sys.executable, "-I", CHILD, source, target,
                                               stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
  try:
    out, err = await asyncio.wait_for(child.communicate(), TIMEOUT_SEC)
  except asyncio.TimeoutError:
    child.kill()
    return data, {"saved": 0, "failed": [], "error": f"not evaluated within {TIMEOUT_SEC} s"}
  # 2. Its result.
  try:
    result = json.loads(out.decode("utf-8").strip().splitlines()[-1])
    with open(target, "rb") as f:
      saved = f.read()
  except (ValueError, IndexError, OSError):
    return data, {"saved": 0, "failed": [], "error": (err.decode("utf-8", "replace").strip().splitlines() or ["?"])[-1]}
  SEEN[digest] = result
  SEEN[hashlib.sha256(saved).hexdigest()] = result
  return saved, result


def workbooks(files: list[OutputFile]) -> list[OutputFile]:
  """The deliverable's workbooks: recorded ones, and a zip's members read beside it."""
  return [f for f in files if f.spec.format in SHEET_FORMATS and f.data and (not f.member or f.beside)]


async def save_formula_values(spec: DeliverableSpec, session: Any) -> list[str]:
  """Every workbook's formula values saved in place; one line per workbook, for the hand-in note."""
  # 1. A zip's workbook members taken out beside it first (only those not there), so they are saved and packed.
  for output in [o for o in spec.outputs if o.format == "zip"]:
    for member in [m for m in output.members if posixpath.splitext(m)[1].lstrip(".").lower() in SHEET_FORMATS]:
      wanted = posixpath.join(posixpath.dirname(output.name), posixpath.normpath(member.lstrip("/")))
      await session.exec(UNPACK + " ".join(shlex.quote(a) for a in (output.name, wanted)))

  # 2. Each workbook's values saved in place.
  notes = []
  for file in workbooks(await output_files(spec, session)):
    path = posixpath.join(posixpath.dirname(file.spec.name), file.member) if file.member else file.spec.name
    data, result = await evaluate(file.data)
    if result.get("error"):
      notes.append(f"{posixpath.basename(path)}: {result['error']}")
      continue
    await session.write_file(path, data)
    notes.append(f"{posixpath.basename(path)}: {result['saved']} formula values saved, {len(result['failed'])} not")
  return notes


async def formula_problems(spec: DeliverableSpec, session: Any) -> list[CheckProblem]:
  """The formula cells that couldn't be evaluated, as notes for check (each workbook evaluated once per version)."""
  problems = []
  for file in [f for f in await output_files(spec, session) if f.spec.format in SHEET_FORMATS and f.data]:
    result = SEEN.get(hashlib.sha256(file.data).hexdigest())
    if result is None:
      _, result = await evaluate(file.data)
    name = posixpath.basename(file.member or file.spec.name)
    if result.get("error"):
      problems.append(CheckProblem(name, "formulas not evaluated", result["error"], blocking=False))
    elif result.get("failed"):
      shown = ", ".join(result["failed"][:10]) + (f" (+{len(result['failed']) - 10} more)" if len(result["failed"]) > 10 else "")
      problems.append(CheckProblem(name, "formula cells not evaluated", shown, blocking=False))
  return problems
