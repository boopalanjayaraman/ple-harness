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

"""Infrastructure: everything that touches the task container.

- extract(): runs engkit in the container (text of every document, rows of sheets, drawing objects) and brings the
  result into the harness process.
- run_python(): runs the model's code in an empty work folder; its data comes only through the `kb` module the
  harness writes there (tables, drawings, the current design), never from the task's folders.
- write_text / exec: thin wrappers used by Assembly.
"""

from __future__ import annotations

import gzip
import io
import json
import os
import re
import tarfile
import tempfile

ENG = "/tmp/eng"          # extraction output in the container
WORK = "/tmp/work"        # the model's code runs here
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

KB_MODULE = '''"""Task data for your code (written by the harness). Do not open the task's folders."""
import gzip, json, os
_D = None
def _d():
  global _D
  if _D is None:
    _D = json.load(gzip.open(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".kb.json.gz")))
  return _D
def table(table_id):
  """Rows of a data table, as a list of dicts (column -> value)."""
  return _d()["tables"][table_id]["rows"]
def drawing(drawing_id, layer=None):
  """Objects of a drawing (all layers, or one layer): dicts with type, x, y, points, text, ..."""
  L = _d()["drawings"][drawing_id]["layers"]
  return L.get(layer, []) if layer else [dict(o, layer=k) for k, objs in L.items() for o in objs]
def design(part=None):
  """The current design: {part: {item: [rows]}} (as written by earlier work packages)."""
  d = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".design.json")))
  return d.get(part, {}) if part else d
'''


class Workspace:
  def __init__(self, session, log):
    self.s, self.log = session, log
    self.local = ""

  async def exec(self, cmd: str, timeout: int = 120) -> dict:
    return await self.s.exec(cmd, timeout_sec=timeout)

  async def write(self, path: str, data) -> None:
    for i in range(0, max(len(data), 1), 9_000_000):
      await self.s.write_file(path, data[i:i + 9_000_000], append=i > 0)

  # ------------------------------------------------------------ extraction
  async def extract(self) -> tuple[dict, str]:
    """Runs engkit build in the container; returns (documents.json, local folder holding text/ and records/)."""
    with open(os.path.join(HERE, "common", "engkit.py"), encoding="utf8") as f:
      await self.s.write_file(f"{ENG}/engkit.py", f.read())
    wd = json.dumps(self.s.workdir)
    r = await self.exec(f"mkdir -p {WORK} && cd {wd} && ENGKIT_DEADLINE=480 ENGKIT_OUT={ENG} python3 {ENG}/engkit.py build "
                        f"{wd} > {ENG}/build.log 2>&1; echo exit $?", 600)
    await self.log(f"extraction: {r.get('output', '').strip()[-120:]}")
    r = await self.exec(f"cd {ENG} && tar czf bundle.tgz documents.json text records 2>/dev/null; "
                        f"split -b 9000000 -d bundle.tgz bundle.part. && ls bundle.part.*", 300)
    parts = sorted(p for p in r.get("output", "").split() if p.startswith("bundle.part."))
    blob = b"".join([await self.s.read_file(f"{ENG}/{p}") for p in parts])
    self.local = tempfile.mkdtemp(prefix="v4eng-")
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tf:
      tf.extractall(self.local, filter="data")
    docs = json.load(open(os.path.join(self.local, "documents.json")))
    for d in docs["documents"]:
      for k in ("text_file", "records_file"):
        if d.get(k):
          d[k] = d[k].replace(ENG, self.local, 1)
    return docs, self.local

  # ------------------------------------------------------------ data for the model's code
  async def publish_kb(self, kb) -> None:
    payload = {"tables": {k: {"rows": t.rows, "columns": t.columns} for k, t in kb.tables.items()},
               "drawings": {k: {"layers": d.layers, "units": d.units} for k, d in kb.drawings.items()}}
    await self.write(f"{WORK}/.kb.json.gz", gzip.compress(json.dumps(payload).encode()))
    await self.s.write_file(f"{WORK}/kb.py", KB_MODULE)

  async def publish_design(self, store) -> None:
    await self.s.write_file(f"{WORK}/.design.json", json.dumps(store.rows))

  async def run_python(self, code: str, name: str = "") -> tuple[str, list[str]]:
    """Runs code in the work folder. Returns (output, audit notes about file access in the code)."""
    audit = [m for m in (self.s.workdir.rstrip("/") + "/", "os.listdir", "os.walk", "glob.", "scandir") if m in code]
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", name or "snippet.py")
    if not name.endswith(".py"):
      name += ".py"
    await self.s.write_file(f"{WORK}/{name}", code)
    r = await self.exec(f"cd {WORK} && timeout 115 python3 {name} 2>&1 | tail -c 60000", 120)
    return f"exit {r.get('exit_code')} ({name})\n{r.get('output', '')}", audit
