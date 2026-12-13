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
  context_limit: int = 100_000      # V6_CONTEXT_LIMIT: tokens per call; the context builder cuts below it
  intake_sec: float = 1200          # V6_INTAKE_SEC: intake's time share
  reserve_sec: float = 600          # V6_RESERVE_SEC: the task deadline's last seconds, kept for hand-in
  overview_tokens: int = 8000       # the file overview's size in the fixed opening, headings included
  memory_dir: str = "/tmp/agent_mem"   # V6_MEMORY_DIR: working memory, in the harness's own container
  task_mem_dir: str = "/tmp/agent_work"  # V6_TASK_MEM_DIR: the scripts' folder (helper, outbox, export) in the task's
  log_dir: str = "/logs/agent/v6"   # V6_LOG_DIR, else this: the run log (numbers only unless the dev switch is on)
  level: str = "high"               # the thinking level of every call
  plan_calls: int = 6               # V6_PLAN_CALLS: the plan step's calls at most ("a few calls")
  plan_share: float = 0.08          # V6_PLAN_SHARE: the plan step's share of the cost limit (5-10%)
  item_calls: int = 15              # V6_ITEM_CALLS: one item's cap at most (D-59); at its cap it stops (D-47)
  review_calls: int = 8             # V6_REVIEW_CALLS: one review's calls at most
  # D-60: no overall call cap. Money is the model layer's V6_USD_LIMIT ($15 a task in dev runs); time is below.
  work_stop_sec: float = 15300      # V6_WORK_STOP_SEC: new work stops 4 h 15 min after the start
  run_end_sec: float = 16200        # V6_RUN_END_SEC: everything done by 4.5 h (final assembly fits between the two)
  pass1_share: float = 0.30         # pass 1's ceiling: this share of the money limit (D-59, D-60)
  pass1_overrun: float = 0.10       # more pass 1 may spend, only to draft work items still undrafted
  final_calls: int = 8              # F: final assembly's calls, always kept (D-56)
  round_items: int = 3              # the "top few" gaps worked in each improvement round (D-59's example: three)
  no_progress_rounds: int = 2       # improvement rounds in a row closing no gap before the run ends (D-60)
  compute: bool = False             # V6_COMPUTE=1: the computation runtime (PRD-10): solve, calculations checked and
                                    # tested against limits, stale re-runs. Off by default, so a holdout can be scored
                                    # without it; the dev scoring tool turns it on.
  estimate: bool = False            # V6_ESTIMATE=1 (with V6_COMPUTE): the estimate engine and writer, and check's
                                    # estimate checks (PRD-15). Off by default; the dev scoring tool turns it on.
  solve_cpu_sec: int = 90           # one solve script's CPU seconds at most
  solve_wall_sec: int = 120         # ... and seconds by the clock
  solve_memory_mb: int = 1536       # ... and memory (the serve container has 4 GB)
  solve_output_chars: int = 4000    # ... and printed output kept
  plan2: bool = False               # V6_PLAN2=1: the plan step with Boopalan's plan prompt (prompts/plan2.py), the
                                    # submit_plan tool and its own check; off: the plan step as before
  stop_after_plan: bool = False     # V6_STOP_AFTER_PLAN=1 (dev runs only): the run ends after the plan step, so a
                                    # plan step can be tried with the real model without the work loop
  call_usd: float = 0.04            # V6_CALL_USD: a call's cost until the run has its own average (Dec 10: $0.036
                                    # a call, the plan step $0.043); turns pass 1's money ceiling into calls

  @classmethod
  def from_env(cls) -> LoopSettings:
    env = os.environ.get
    return cls(context_limit=int(env("V6_CONTEXT_LIMIT") or 100_000),
               intake_sec=float(env("V6_INTAKE_SEC") or 1200), reserve_sec=float(env("V6_RESERVE_SEC") or 600),
               memory_dir=env("V6_MEMORY_DIR") or "/tmp/agent_mem", log_dir=env("V6_LOG_DIR") or "/logs/agent/v6",
               task_mem_dir=env("V6_TASK_MEM_DIR") or "/tmp/agent_work",
               plan_calls=int(env("V6_PLAN_CALLS") or 6), plan_share=float(env("V6_PLAN_SHARE") or 0.08),
               item_calls=int(env("V6_ITEM_CALLS") or 15), review_calls=int(env("V6_REVIEW_CALLS") or 8),
               work_stop_sec=float(env("V6_WORK_STOP_SEC") or 15300),
               run_end_sec=float(env("V6_RUN_END_SEC") or 16200), call_usd=float(env("V6_CALL_USD") or 0.04),
               compute=env("V6_COMPUTE") == "1",
               estimate=env("V6_ESTIMATE") == "1" and env("V6_COMPUTE") == "1",
               plan2=env("V6_PLAN2") == "1", stop_after_plan=env("V6_STOP_AFTER_PLAN") == "1")
