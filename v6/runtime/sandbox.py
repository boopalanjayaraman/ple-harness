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

"""run_script: one solve script in its own process, isolated by the operating system (PRD-10 requirement 6).

  - A child process (child.py) with limits set before it starts: CPU seconds, memory, the size of any file it
    writes, open files, and no new processes. A script over its time is stopped by the clock too.
  - Inside it, a runtime guard (an audit hook) refuses the network, other programs, and writes outside its folder
    (child.py). Neither is a word list: what the code looks like doesn't matter.
  - Its environment holds nothing of the harness's (no keys): only a PATH and its folder as HOME.

Decisions:
  - Limits (settings in LoopSettings): 90 s of CPU and 120 s by the clock to start, 1,536 MB of memory (the serve
    container has 4 GB), 50 MB per file written, 64 open files.
  - A limit the platform doesn't support (memory on macOS, where tests also run) is skipped, not fatal; the guard
    and the clock still hold.
  - No separate network namespace: making one needs privileges the serve container doesn't have; the guard refuses
    sockets instead.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time

from .entities import SandboxJob, SandboxResult

CHILD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "child.py")
FILE_MB = 50
# The child's whole environment: no harness settings or keys; numerical libraries kept to one thread (the process
# limit counts threads too), and no progress bars.
CHILD_ENV = {"PATH": "/usr/bin:/bin", "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
             "TQDM_DISABLE": "1"}
OPEN_FILES = 64


async def run_script(job: SandboxJob) -> SandboxResult:
  """Runs the job's script in its folder; what it gave back, or why it failed."""
  # 1. The folder: the job, for the child to read.
  os.makedirs(job.folder, exist_ok=True)
  with open(os.path.join(job.folder, "job.json"), "w", encoding="utf8") as f:
    json.dump({"script": job.script, "inputs": job.inputs, "files": job.files}, f)
  with open(os.path.join(job.folder, "script.py"), "w", encoding="utf8") as f:
    f.write(job.script)

  # 2. The child, with the operating system's limits, stopped by the clock if it runs over.
  started = time.monotonic()
  child = await asyncio.create_subprocess_exec(
      sys.executable, "-I", CHILD, job.folder, cwd=job.folder, stdout=asyncio.subprocess.PIPE,
      stderr=asyncio.subprocess.STDOUT, env=CHILD_ENV | {"HOME": job.folder},
      preexec_fn=lambda: set_limits(job))
  try:
    printed, _ = await asyncio.wait_for(child.communicate(), job.wall_sec)
  except asyncio.TimeoutError:
    child.kill()
    await child.wait()
    return SandboxResult(status="timed out", error=f"stopped: ran over its {job.wall_sec} s limit",
                         duration_s=round(time.monotonic() - started, 2))
  text = printed.decode("utf-8", "replace")[-job.output_chars:]
  duration = round(time.monotonic() - started, 2)

  # 3. Its outcome; none means the operating system stopped it (CPU or memory).
  try:
    with open(os.path.join(job.folder, "result.json"), encoding="utf8") as f:
      outcome = json.load(f)
  except (OSError, ValueError):
    stopped = child.returncode is not None and child.returncode < 0
    return SandboxResult(status="timed out" if stopped else "script error", printed=text, duration_s=duration,
                         error=f"stopped by a limit (signal {-child.returncode})" if stopped else
                         f"the script ended without a result (exit code {child.returncode}): {text[-500:]}")
  return SandboxResult(status=outcome["status"], results=outcome.get("results", {}), error=outcome.get("error", ""),
                       printed=text, duration_s=duration, memory_kb=int(outcome.get("memory_kb", 0)),
                       residual=outcome.get("residual"))


def set_limits(job: SandboxJob) -> None:
  """The operating system's limits on the child, set before it starts; one the platform refuses is skipped."""
  import resource  # pylint: disable=import-outside-toplevel
  limits = [(resource.RLIMIT_CPU, job.cpu_sec), (resource.RLIMIT_AS, job.memory_mb * 1024 * 1024),
            (resource.RLIMIT_FSIZE, FILE_MB * 1024 * 1024), (resource.RLIMIT_NOFILE, OPEN_FILES),
            (resource.RLIMIT_NPROC, 0)]
  for kind, value in limits:
    try:
      resource.setrlimit(kind, (value, value))
    except (ValueError, OSError):
      pass
