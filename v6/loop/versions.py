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

"""Each round's deliverables kept, so the best one is handed in when a cap stops the fix rounds (the v6 design's
"best version kept").

Decisions:
  - A version is a copy of the task's output folder, made in the task's container (cp -a), under the scripts'
    working folder (never inside the task's folder).
  - "Best" is the fewest failed checks: deliverable problems plus failed hard requirements; on a tie the later
    round wins, as it holds more of the work.
"""

from __future__ import annotations

import shlex
from typing import Any

from .entities import Version


async def save_version(session: Any, output_dir: str, versions_dir: str, round_number: int, failed: int) -> Version:
  """Copies the output folder as this round's version."""
  path = f"{versions_dir.rstrip('/')}/round-{round_number}"
  await session.exec(f"rm -rf {shlex.quote(path)} && mkdir -p {shlex.quote(path)} && "
                     f"cp -a {shlex.quote(output_dir.rstrip('/'))}/. {shlex.quote(path)}/ 2>/dev/null || true")
  return Version(round=round_number, failed=failed, path=path)


def best_version(versions: list[Version]) -> Version | None:
  """The version with the fewest failed checks; the later one on a tie."""
  best = None
  for version in versions:
    if best is None or version.failed <= best.failed:
      best = version
  return best


async def restore_version(session: Any, version: Version, output_dir: str) -> None:
  """Puts a kept version back in the output folder, in place of what is there."""
  out = shlex.quote(output_dir.rstrip("/"))
  await session.exec(f"mkdir -p {out} && find {out} -mindepth 1 -delete && cp -a {shlex.quote(version.path)}/. {out}/")
