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

"""The task's own folder: where its files are and where its output folder goes.

Decision: the session's working folder can hold the task's files one level down (on Dec 7, the working folder was
/filesystem and every file was under /filesystem/<task folder>/, whose output/ the grader reads). When every file
intake listed sits under one subfolder, that subfolder is the task's folder; otherwise the working folder is. Read
from the listing, so no task's name is written anywhere.
"""

from __future__ import annotations

import posixpath

from ..memory.memory import Memory


def task_folder(memory: Memory, workdir: str) -> str:
  """The working folder, or the one subfolder that holds every task file."""
  paths = [r[0] for r in memory.conn.execute("SELECT path FROM documents")]
  firsts = {p.split("/", 1)[0] for p in paths}
  if len(firsts) == 1 and all("/" in p for p in paths):
    return posixpath.join(workdir.rstrip("/"), firsts.pop())
  return workdir.rstrip("/")
