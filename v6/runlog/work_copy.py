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

"""Dev runs only: a copy of the model's working folder in the task's container (scripts, the files they wrote, the
outbox and export, the kept versions) next to the run log, as <run_id>.work/, at the end of the run and on any exit.

Decisions:
  - It follows the run log's content switch, like the memory copy: with the switch off nothing is copied.
  - The copy is made inside the task's container, where the log folder is (the log is written through the session),
    by one short Python run, so no file travels through the harness.
  - Files over 20 MB, and anything past 200 MB in all, are left out and listed in LEFT_OUT.txt, never dropped
    silently.
"""

from __future__ import annotations

import json
import os
import shlex
from typing import Any

from .writer import RunLog

MAX_FILE = 20 * 1024 * 1024
MAX_TOTAL = 200 * 1024 * 1024
SCRIPT = """import json, os, shutil, sys
source, target, max_file, max_total = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
copied, left, total = 0, [], 0
for folder, _, names in os.walk(source):
    for name in sorted(names):
        path = os.path.join(folder, name)
        relative = os.path.relpath(path, source)
        size = os.path.getsize(path)
        if size > max_file or total + size > max_total:
            left.append(f"{relative} ({size} bytes)")
            continue
        os.makedirs(os.path.join(target, os.path.dirname(relative)), exist_ok=True)
        shutil.copy2(path, os.path.join(target, relative))
        copied, total = copied + 1, total + size
os.makedirs(target, exist_ok=True)
if left:
    open(os.path.join(target, "LEFT_OUT.txt"), "w").write("\\n".join(left) + "\\n")
print(json.dumps({"copied": copied, "bytes": total, "left_out": len(left)}))"""


async def copy_work(run_log: RunLog, session: Any, root: str) -> dict[str, int]:
  """Copies the working folder next to the run log (dev runs only); gives back the counts copied and left out."""
  if not run_log.content_allowed:
    return {}
  target = f"{os.path.dirname(run_log.path)}/{run_log.run_id}.work"
  arguments = " ".join(shlex.quote(str(a)) for a in (root, target, MAX_FILE, MAX_TOTAL))
  reply = await session.exec(f"python3 - {arguments} <<'PYEOF'\n{SCRIPT}\nPYEOF", timeout_sec=300)
  if reply.get("exit_code") != 0:
    raise OSError(f"the working folder was not copied: {str(reply.get('output', ''))[-300:]}")
  return json.loads(str(reply.get("output", "")).strip().splitlines()[-1])
