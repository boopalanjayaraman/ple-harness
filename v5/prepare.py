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

"""Prepare (PRD-2), with no model calls: list every file; convert the documents to text with page markers and build
the overview and the index (the extractor, v5/engkit.py, run in the task container); guess the
deliverables from the file names the instruction gives; write a rough placeholder of each. Page images are made on
demand by the view_page tool. Done when every file is in the index."""

from __future__ import annotations

import json
import os
import re
import shlex
from typing import Any

from .state import Deliverable
from .tools import outputs
from .tools.files import engkit

ENGKIT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engkit.py")   # v5's own copy
EXT = "xlsx|xlsm|csv|md|docx|pdf|json|dxf|py|ifc|zip|txt|pptx"
NAME = re.compile(rf"(?<![\w/.-])((?:[\w.-]+/)*[\w.-]+\.(?:{EXT}))(?![\w-])", re.I)
OUT_DIRS = ("output", "submission")


async def prepare(state: Any) -> list[str]:
  """Runs Prepare; returns its gaps (files not in the index)."""
  dirs = " ".join(shlex.quote(state.path(d)) for d in ("code", "calc", "results", "design", "checks", "versions",
                                                         "img", "draft", "eng"))
  await state.sh(f"mkdir -p {dirs}")
  with open(ENGKIT, encoding="utf8") as f:
    await state.session.write_file(state.path("engkit.py"), f.read())
  state.files = sorted(x[2:] for x in (await state.sh("find . -type f -not -path '*/.*' | head -5000")).splitlines()
                       if x.startswith("./"))
  await state.sh(engkit(state, "build", state.root) + " > /dev/null 2>&1", 600)
  state.docs = json.loads(await state.session.read_file(state.path("eng", "documents.json")))["documents"]
  index = (await state.session.read_file(state.path("eng", "index.md"))).decode("utf-8", "replace")
  state.overview = index[:9000] + (f"\n[... the full index is {state.path('eng', 'index.md')}]" if len(index) > 9000
                                   else "")
  out_dirs = [x[2:] for x in (await state.sh("find . -maxdepth 3 -type d \\( -name output -o -name submission \\)"))
              .splitlines() if x.startswith("./")]
  state.deliverables = [Deliverable(state.resolve(p), k, c) for p, k, c in guess_deliverables(
      state.instruction, state.files, out_dirs)]
  await outputs.write_placeholders(state)
  await state.save()
  indexed = {d["path"] for d in state.docs}
  return [f"{f}: not in the index" for f in state.files if f not in indexed]


def guess_deliverables(instruction: str, files: list[str], out_dirs: list[str]) -> list[tuple[str, str, list[str]]]:
  """(path relative to the task's folder, kind, zip members) for each output file the instruction names: a name
  that is not one of the task's files, or one in an output folder. Bare names go in the one output folder (or
  output/); with a zip, bare names are its members."""
  have = {f.lower() for f in files} | {os.path.basename(f).lower() for f in files}
  names = []
  for n in dict.fromkeys(m.group(1).strip("./") for m in NAME.finditer(instruction)):
    in_out = any(p.lower() in OUT_DIRS for p in n.split("/")[:-1])
    if "template" not in n.lower() and (in_out or n.lower() not in have):
      names.append(n)

  def place(n: str) -> str:
    first, _, rest = n.partition("/")
    same = [d for d in out_dirs if os.path.basename(d) == (first if rest else "output")]
    if len(same) == 1:
      return f"{same[0]}/{rest or n}"
    return n if rest else f"output/{n}"

  zips = [n for n in names if n.lower().endswith(".zip")]
  if zips:
    return [(place(zips[0]), "zip", [n for n in names if "/" not in n and not n.lower().endswith(".zip")])]
  return [(place(n), n.rsplit(".", 1)[-1].lower(), []) for n in names]
