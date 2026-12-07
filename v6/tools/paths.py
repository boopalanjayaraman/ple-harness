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

"""A path the model gives, made absolute in the task's container.

Decision: an absolute path is kept. A relative path that starts with the task folder's own name is a path as the
file list shows it (relative to the working folder); any other relative path is under the task's folder, as in
"output/x.xlsx" (a command's working folder in the container is neither, so relative paths are never left as given).
"""

from __future__ import annotations

import posixpath

from .entities import ToolContext


def task_path(ctx: ToolContext, path: str) -> str:
  """The path, absolute."""
  if path.startswith("/"):
    return path
  folder = (ctx.task_folder or ctx.task_root).rstrip("/")
  root = ctx.task_root.rstrip("/")
  if folder != root and path.split("/", 1)[0] == posixpath.basename(folder):
    return posixpath.join(root, path)
  return posixpath.join(folder, path)
