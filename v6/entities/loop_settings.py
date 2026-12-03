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

"""LoopSettings: the single loop's limits and places (the v6 design's "Limits and hand-in"), from the entry's settings."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass
class LoopSettings:
  max_calls: int = 120              # V6_MAX_CALLS: model calls at most, then hand in
  context_limit: int = 100_000      # V6_CONTEXT_LIMIT: tokens per call; the context builder cuts below it
  intake_sec: float = 1200          # V6_INTAKE_SEC: intake's time share
  reserve_sec: float = 600          # V6_RESERVE_SEC: stop the loop with this much time left, for hand-in
  overview_tokens: int = 8000       # the file overview's size in the fixed opening, headings included
  memory_dir: str = "/tmp/agent_mem"   # V6_MEMORY_DIR: working memory, in the harness's own container
  task_mem_dir: str = "/tmp/agent_work"  # V6_TASK_MEM_DIR: the scripts' folder (helper, outbox, export) in the task's
  log_dir: str = "/logs/agent/v6"   # V6_LOG_DIR, else this: the run log (numbers only unless the dev switch is on)
  level: str = "high"               # the thinking level of every call
  plan_calls: int = 6               # V6_PLAN_CALLS: the plan step's calls at most ("a few calls")
  plan_share: float = 0.08          # V6_PLAN_SHARE: the plan step's share of the cost limit (5-10%)
  item_calls: int = 15              # V6_ITEM_CALLS: one plan item's calls at most, then it is blocked
  review_calls: int = 8             # V6_REVIEW_CALLS: one review's calls at most
  fix_rounds: int = 2               # V6_FIX_ROUNDS: fix rounds at most, to start
  reserve_share: float = 0.20       # V6_RESERVE_SHARE: share of the calls and the cost kept back for review and the
                                    # last rebuild; the first pass of work stops there

  @classmethod
  def from_env(cls) -> LoopSettings:
    env = os.environ.get
    return cls(max_calls=int(env("V6_MAX_CALLS") or 120), context_limit=int(env("V6_CONTEXT_LIMIT") or 100_000),
               intake_sec=float(env("V6_INTAKE_SEC") or 1200), reserve_sec=float(env("V6_RESERVE_SEC") or 600),
               memory_dir=env("V6_MEMORY_DIR") or "/tmp/agent_mem", log_dir=env("V6_LOG_DIR") or "/logs/agent/v6",
               task_mem_dir=env("V6_TASK_MEM_DIR") or "/tmp/agent_work",
               plan_calls=int(env("V6_PLAN_CALLS") or 6), plan_share=float(env("V6_PLAN_SHARE") or 0.08),
               item_calls=int(env("V6_ITEM_CALLS") or 15), review_calls=int(env("V6_REVIEW_CALLS") or 8),
               fix_rounds=int(env("V6_FIX_ROUNDS") or 2), reserve_share=float(env("V6_RESERVE_SHARE") or 0.20))
