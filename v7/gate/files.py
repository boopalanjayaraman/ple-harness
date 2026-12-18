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
"""Files in the task container for the gate and the zip rebuild: listing with size and time, reading, zipping.

Decisions:
  - Listing and zipping run as small Python commands in the task container, so they work whatever its tools.
  - Scratch files never count as deliverables nor go into a fallback zip: scripts, logs, temporary and backup files,
    hidden files, Office lock files and cache folders.
"""

from __future__ import annotations

import json
import posixpath
import re
import shlex
from typing import Any

from v6.intake.intake import copy_out

from ..entities import OutputFile

SCRATCH = re.compile(r"(^|/)(\.|~\$|__pycache__/|\.ipynb_checkpoints/|tmp/|scratch/)|"
                     r"\.(py|pyc|sh|log|tmp|bak|swp)$", re.I)
LIST = r'''python3 - "$@" <<'PYEOF'
import json, os, sys
out = []
for root in json.loads(sys.argv[1]):
    if os.path.isfile(root):
        s = os.stat(root); out.append([root, s.st_size, s.st_mtime]); continue
    for top, dirs, files in os.walk(root):
        for name in files:
            p = os.path.join(top, name)
            try:
                s = os.stat(p)
            except OSError:
                continue
            out.append([p, s.st_size, s.st_mtime])
print(json.dumps(out))
PYEOF'''
ZIP = r'''python3 - "$@" <<'PYEOF'
import json, os, sys, zipfile
target, members = sys.argv[1], json.loads(sys.argv[2])
tmp = target + ".part"
with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
    for path, name in members:
        z.write(path, name)
os.replace(tmp, target)
print(len(members))
PYEOF'''


async def list_files(session: Any, roots: list[str]) -> list[OutputFile]:
  """Every file under the given folders (and the given files), with size and modification time."""
  if not roots:
    return []
  result = await session.exec(f"bash -c {shlex.quote(LIST)} _ {shlex.quote(json.dumps(roots))}", timeout_sec=120)
  try:
    rows = json.loads((str(result.get("output") or "").strip().splitlines() or ["[]"])[-1])
  except ValueError:
    return []
  return [OutputFile(path=p, size=s, mtime=m) for p, s, m in rows]


def is_scratch(path: str, folder: str) -> bool:
  relative = posixpath.relpath(path, folder) if path.startswith(folder.rstrip("/") + "/") else path
  return bool(SCRATCH.search(relative))


async def read_bytes(session: Any, file: OutputFile) -> bytes:
  return await copy_out(session, file.path, file.size, "/tmp/agent_work/gate_parts")


async def write_zip(session: Any, target: str, members: list[tuple[str, str]]) -> bool:
  """Writes target from (path, name in zip) members, through a temporary file; False when it failed."""
  command = f"bash -c {shlex.quote(ZIP)} _ {shlex.quote(target)} {shlex.quote(json.dumps(members))}"
  result = await session.exec(command, timeout_sec=300)
  return result.get("exit_code") == 0
