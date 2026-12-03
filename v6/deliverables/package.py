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

"""package: every zip in the spec rebuilt from its members (PRD-8).

Decisions:
  - A zip's members are taken from the zip's own folder by their names (output/x.xlsx for a member x.xlsx; a member
    with a folder, such as specs/a.docx, from output/specs/a.docx), and stored under those names, so they sit at the
    zip's root unless the spec gives a folder.
  - The zip is built inside the task's container with Python's standard zipfile, so no file has to travel; each
    rebuild replaces the previous zip.
  - Rebuilt only when every member is present beside it: otherwise the zip is left as it is and the missing members
    are reported (a model that writes its members straight into the zip would lose them to a rebuild).
"""

from __future__ import annotations

import json
import posixpath
import shlex
from typing import Any

from .entities import DeliverableSpec, PackageResult

ZIP_COMMAND = r'''python3 -c "
import json, os, sys, zipfile
target, members = sys.argv[1], json.loads(sys.argv[2])
folder = os.path.dirname(target)
present = [m for m in members if os.path.isfile(os.path.join(folder, m))]
missing = [m for m in members if m not in present]
if missing and os.path.isfile(target):
    print(json.dumps({'members': [], 'missing': missing, 'size': os.path.getsize(target), 'kept': True}))
    sys.exit(0)
with zipfile.ZipFile(target + '.tmp', 'w', zipfile.ZIP_DEFLATED) as z:
    for m in present:
        z.write(os.path.join(folder, m), m)
os.replace(target + '.tmp', target)
print(json.dumps({'members': present, 'missing': missing, 'size': os.path.getsize(target), 'kept': False}))
" '''


async def package(spec: DeliverableSpec, session: Any) -> list[PackageResult]:
  """Every zip in the spec rebuilt from its members."""
  results = []
  for output in spec.outputs:
    if output.format != "zip" or not output.members:
      continue
    members = [posixpath.normpath(m.lstrip("/")) for m in output.members]
    command = ZIP_COMMAND + " ".join(shlex.quote(a) for a in (output.name, json.dumps(members)))
    reply = await session.exec(command, timeout_sec=300)
    if reply.get("exit_code") != 0:
      raise OSError(f"could not build {output.name}: {reply.get('output', '')[-300:]}")
    made = json.loads(reply["output"].strip().splitlines()[-1])
    results.append(PackageResult(path=output.name, members=made["members"], size=made["size"], missing=made["missing"],
                                 kept=made["kept"]))
  return results
