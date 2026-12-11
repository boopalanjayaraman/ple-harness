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

"""The sandbox's child process: runs one solve script (PRD-10 requirement 6). Started by sandbox.py as
`python -I child.py <folder>`, with the operating system's limits already set (CPU, memory, file size, open files,
child processes); it adds a runtime guard, runs the script, and writes result.json.

The guard (a Python audit hook, which nothing in the script can remove) refuses: network sockets, starting other
programs (subprocess, exec, spawn, fork, system), signalling processes, loading native libraries from outside the
installed packages, and writing, removing or renaming anything outside the folder. The script sees INPUTS (each input
id -> a quantity with its unit, or a text), FILES (each copied file's name -> its path), Q and blocks, and fills RESULT.
"""

import json
import os
import sys
import traceback

FOLDER = os.path.realpath(sys.argv[1])
RUNTIME = os.path.dirname(os.path.realpath(__file__))
LIBRARIES = tuple(os.path.realpath(p) for p in {sys.prefix, sys.base_prefix, sys.exec_prefix})
REFUSED = ("socket.", "subprocess.", "os.exec", "os.posix_spawn", "os.spawn", "os.fork", "os.forkpty", "os.system",
           "os.kill", "os.killpg", "pty.", "webbrowser.")
CHANGES = ("os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.chmod", "os.chown", "os.link", "os.symlink",
           "os.truncate", "os.utime", "shutil.rmtree", "shutil.move", "shutil.copyfile", "shutil.copytree")
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND


def inside(path):
  return os.path.realpath(os.fsdecode(path)).startswith(FOLDER)


def guard(event, args):
  """The runtime guard: what the script may not do, whatever its code looks like."""
  if event.startswith(REFUSED):
    raise PermissionError(f"not allowed in solve: {event}")
  if event == "ctypes.dlopen" and (not args[0] or not os.path.realpath(str(args[0])).startswith(LIBRARIES)):
    raise PermissionError("not allowed in solve: loading a native library from outside the installed packages")
  if event == "open" and not isinstance(args[0], int):
    mode, flags = str(args[1] or ""), int(args[2] or 0)
    if (any(c in mode for c in "wax+") or flags & WRITE_FLAGS) and not inside(args[0]):
      raise PermissionError(f"not allowed in solve: writing outside its folder ({args[0]})")
  if event in CHANGES and not all(inside(a) for a in args[:2] if isinstance(a, (str, bytes, os.PathLike))):
    raise PermissionError(f"not allowed in solve: {event} outside its folder")


def plain(value, units):
  """A RESULT value as JSON: a quantity's number and unit, or a text; a bare number has no unit. A Traced value also
  gives the records behind it and its tag."""
  if type(value).__name__ == "Traced":
    return {**plain(value.value, units), "inputs": list(value.inputs), "tag": value.tag}
  if isinstance(value, units.Quantity):
    return {"value": float(value.magnitude), "unit": f"{value.units:~}" or "dimensionless"}
  if isinstance(value, str):
    return {"text": value}
  raise TypeError(f"no unit: give it as Q(value, unit), Q(value, 'dimensionless'), or a text ({value!r})")


def main():
  # 1. The job, then the guard: from here on the script's limits hold.
  with open(os.path.join(FOLDER, "job.json"), encoding="utf8") as f:
    job = json.load(f)
  sys.path.insert(0, RUNTIME)
  import blocks  # pylint: disable=import-outside-toplevel
  import pint  # pylint: disable=import-outside-toplevel
  sys.addaudithook(guard)

  # 2. The script, with its inputs as quantities.
  inputs = {k: v["text"] if "text" in v else blocks.Q(float(v["value"]), v.get("unit") or "dimensionless")
            for k, v in job["inputs"].items()}
  scope = {"INPUTS": inputs, "FILES": job["files"], "RESULT": {}, "Q": blocks.Q, "blocks": blocks,
           "__name__": "__main__"}
  outcome = {"status": "ok", "results": {}, "error": ""}
  try:
    exec(compile(job["script"], "<script>", "exec"), scope)  # pylint: disable=exec-used
    outcome["results"] = {name: plain(value, blocks.ureg) for name, value in scope["RESULT"].items()}

  # 3. Failures, each with a clear reason (the script's own lines, not the runtime's).
  except (pint.DimensionalityError, pint.UndefinedUnitError, pint.OffsetUnitCalculusError, TypeError) as exc:
    unit = isinstance(exc, pint.errors.PintError) or "no unit" in str(exc)
    outcome.update(status="unit error" if unit else "script error", error=last_lines(exc))
  except blocks.NotConverged as exc:
    outcome.update(status="did not converge", error=str(exc), residual=exc.residual)
  except BaseException as exc:  # pylint: disable=broad-except
    outcome.update(status="script error", error=last_lines(exc))

  # 4. The outcome, with the memory used.
  import resource  # pylint: disable=import-outside-toplevel
  outcome["memory_kb"] = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
  with open(os.path.join(FOLDER, "result.json"), "w", encoding="utf8") as f:
    json.dump(outcome, f)


def last_lines(exc):
  """The error's last lines, from the script's own frames only."""
  frames = [f for f in traceback.extract_tb(exc.__traceback__) if f.filename == "<script>"]
  where = "".join(traceback.format_list(frames[-3:]))
  return (where + f"{type(exc).__name__}: {exc}")[-1500:]


main()
