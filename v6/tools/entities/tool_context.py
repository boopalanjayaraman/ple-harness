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

"""ToolContext: what every tool can use."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolContext:
  session: Any                    # the platform's session (commands and files in the task's container, app tools)
  memory: Any                     # working memory
  workspace: str                  # the memory folder (harness container)
  task_root: str                  # the session's working folder (task container); file-list paths are relative to it
  task_folder: str = ""           # the task's own folder (the working folder, or the one subfolder holding its files)
  output_paths: list[str] = field(default_factory=list)   # where writes are allowed (task container)
  agent_mem_root: str = "/tmp/agent_work"   # the scripts' working folder in the task container
  step: int = 0                   # the current model call
  mode: str = "work"              # the stretch: plan, work, review or final (what the tools allow, how finish behaves)
  round: int = 0                  # the improvement round (0 for pass 1)
  pass_name: str = ""             # the pass items added now belong to: "draft", "round N" ("" in a review)
  settings: Any = None            # the loop's settings (LoopSettings): the computation runtime's switch and limits
  solve_records: list[Any] = field(default_factory=list)   # solve calls made, for the loop to write to the run log
  submitted_review: Any = None    # the review submit_review took (V6_PLAN2), for the loop to read
  item_starts: dict[str, Any] = field(default_factory=dict)   # V6_PLAN2: each item's start (records and files)
