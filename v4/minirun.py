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

"""Dev only: run the v4 pipeline on a small controlled task (instruction.md + filesystem/) and grade it.

  python -m v4.minirun <task_dir> <out_dir> --image <task image> [--grader <grader_dir>] [--stop-after <stage>]

--stop-after skips the later stages: spec | knowledge | plan | a package id (P1, ...). The run still builds the
deliverables from what exists, and the grader grades what it can (rules and traps after knowledge).

- starts a container from <task image> with the task's files at /filesystem (copied in);
- runs the v4 pipeline with the real model (OPENAI_BASE_URL / OPENAI_API_KEY / MODEL_NAME from the environment,
  e.g. the kit's local model proxy);
- copies the saved records (V4_DIAG_DIR) and the built deliverables to <out_dir>;
- runs <grader_dir>/grade.py on them, if given.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time

CTR = "v4mini"


class LocalSession:
  """The parts of taskbridge.Session the harness uses, backed by `docker exec` into the task container."""

  def __init__(self, instruction: str, workdir: str = "/filesystem", limit: float = 6 * 3600):
    self.instruction, self.workdir, self.final_message = instruction, workdir, ""
    self.deadline = time.monotonic() + limit
    self.usage_total = {"prompt": 0, "completion": 0, "cached": 0, "calls": 0}

  def time_left(self):
    return self.deadline - time.monotonic()

  async def exec(self, command, timeout_sec=120):
    p = await asyncio.to_thread(subprocess.run, ["docker", "exec", CTR, "bash", "-c", command], capture_output=True,
                                timeout=timeout_sec + 30)
    return {"exit_code": p.returncode, "output": (p.stdout + p.stderr).decode("utf8", "replace")[-200000:]}

  async def read_file(self, path):
    p = await asyncio.to_thread(subprocess.run, ["docker", "exec", CTR, "cat", path], capture_output=True)
    return p.stdout

  async def write_file(self, path, data, append=False):
    data = data.encode() if isinstance(data, str) else data
    await asyncio.to_thread(subprocess.run, ["docker", "exec", "-i", CTR, "sh", "-c",
                                             f"mkdir -p \"$(dirname '{path}')\" && cat {'>>' if append else '>'} '{path}'"],
                            input=data, check=True)
    return len(data)

  async def log(self, text):
    print(text[:300], flush=True)

  async def usage(self, model, prompt, completion, cached):
    u = self.usage_total
    u["prompt"] += prompt or 0
    u["completion"] += completion or 0
    u["cached"] += cached or 0
    u["calls"] += 1


def sh(*args, **kw):
  return subprocess.run(list(args), check=kw.pop("check", True), capture_output=True, text=True, **kw)


def main():
  args = sys.argv[1:]

  def opt(name, default=""):
    if name in args:
      i = args.index(name)
      v = args[i + 1]
      del args[i:i + 2]
      return v
    return default

  image, grader, stop = opt("--image"), opt("--grader"), opt("--stop-after")
  if stop:
    os.environ["V4_STOP_AFTER"] = stop
  task_dir, out_dir = os.path.abspath(args[0]), os.path.abspath(args[1])
  os.makedirs(out_dir, exist_ok=True)
  os.environ.setdefault("HARNESS", "v4")
  os.environ.setdefault("V4_DIAG_DIR", "/logs/agent/v4")
  sh("docker", "rm", "-f", CTR, check=False)
  sh("docker", "run", "-d", "--platform", "linux/amd64", "--name", CTR, "-w", "/", "--entrypoint", "sleep", image, "infinity")
  sh("docker", "exec", "-w", "/", CTR, "sh", "-c", "rm -rf /filesystem; mkdir -p /filesystem /logs/agent")
  sh("docker", "cp", os.path.join(task_dir, "filesystem") + "/.", f"{CTR}:/filesystem")
  sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
  import harness  # noqa: E402  pylint: disable=import-outside-toplevel
  session = LocalSession(open(os.path.join(task_dir, "instruction.md")).read())
  t0 = time.time()
  final = asyncio.run(harness.solve(session))
  secs = time.time() - t0
  sh("docker", "cp", f"{CTR}:/logs/agent/v4/.", os.path.join(out_dir, "records"), check=False)
  sh("docker", "cp", f"{CTR}:/filesystem/.", os.path.join(out_dir, "filesystem"), check=False)
  u = session.usage_total
  cost = (u["prompt"] - u["cached"]) * 2e-6 + u["cached"] * 0.2e-6 + u["completion"] * 10e-6
  summary = {"seconds": round(secs), "usage": u, "cost_usd_est": round(cost, 2), "final_message": final}
  json.dump(summary, open(os.path.join(out_dir, "run.json"), "w"), indent=1)
  print(json.dumps({k: v for k, v in summary.items() if k != "final_message"}))
  sh("docker", "rm", "-f", CTR, check=False)
  if grader:
    wb = next((os.path.join(d, f) for d, _, fs in os.walk(os.path.join(out_dir, "filesystem")) for f in fs
               if f.endswith(".xlsx") and "output" in d), "")
    r = subprocess.run([sys.executable, os.path.join(grader, "grade.py"), os.path.join(out_dir, "records")] + ([wb] if wb else []),
                       capture_output=True, text=True)
    print(r.stdout[-3000:], r.stderr[-1000:])


if __name__ == "__main__":
  main()
