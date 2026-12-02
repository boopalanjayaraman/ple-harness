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

"""The Python packages installed in the task's container, listed once at the start for the fixed opening, so the
model's scripts use what is there (in the $2 run, scripts failed on pandas and pypdf, which were not).

Decisions:
  - Read with the standard library only (importlib.metadata), as pip may be missing; the Python version first.
    The script goes in as a heredoc, so no quoting can break it.
  - Names and versions, sorted, comma-separated, capped at about 750 tokens with a note of how many were left out.
  - Never fails the run: a failure is listed as "could not be listed" with the reason.
"""

from __future__ import annotations

from typing import Any

MAX_CHARS = 3000
SCRIPT = """import sys, importlib.metadata as m
print(sys.version.split()[0])
names = {f"{d.metadata['Name']} {d.version}" for d in m.distributions() if d.metadata['Name']}
print("\\n".join(sorted(names, key=str.lower)))"""


async def list_packages(session: Any) -> str:
  """"Python 3.x; packages: a 1.0, b 2.1, ..." from the task's container."""
  # 1. The listing, from the container's python3.
  try:
    result = await session.exec(f"python3 - <<'PYEOF'\n{SCRIPT}\nPYEOF", timeout_sec=60)
  except Exception as exc:  # pylint: disable=broad-except
    return f"could not be listed ({type(exc).__name__})"
  lines = [line.strip() for line in str(result.get("output") or "").splitlines() if line.strip()]
  if result.get("exit_code") != 0 or not lines:
    return f"could not be listed (exit code {result.get('exit_code')})"

  # 2. The version, then the packages, capped.
  text, shown = f"Python {lines[0]}; packages: ", 0
  for name in lines[1:]:
    if len(text) + len(name) > MAX_CHARS:
      break
    text += ("" if shown == 0 else ", ") + name
    shown += 1
  left = len(lines) - 1 - shown
  return text + (f" [{left} more left out]" if left else "")
