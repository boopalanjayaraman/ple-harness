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

"""The instructions every call opens with (the v6 design's "Instructions to the model"): one set per step kind (plan,
work, review), each fixed for every call of its kind, so it is cached within the step. Nothing in them depends on the
task; what varies (which item, how far the plan is, which round) goes in the step's brief.

Decision: a common opening, then only what that step must do (the Dec 2 run gave every step all nine rules, and the
plan step worked instead of planning).

The texts themselves are in prompts/ (one file each, read together); this module puts them together.
"""

from __future__ import annotations

from .prompts.common import COMMON
from .prompts.compute import COMPUTE
from .prompts.estimate import ESTIMATE
from .prompts.plan import PLAN
from .prompts.plan2 import PLAN2
from .prompts.review import REVIEW
from .prompts.stage_final import FINAL2
from .prompts.stage_precedence import PRECEDENCE2
from .prompts.stage_replan import REPLAN2
from .prompts.stage_review import REVIEW2
from .prompts.stage_shared import ENGINEERING_RULES, ROLE
from .prompts.stage_work import WORK2
from .prompts.work import WORK

# Each step kind's text: the common opening, then that step's own (the texts are in prompts/, to be read together).
TEXTS = {"plan": COMMON + PLAN, "work": COMMON + WORK, "review": COMMON + REVIEW}
# The stage prompts (V6_PLAN2 on), by step kind; fix items use the work prompt.
STAGES = {"work2": WORK2, "fix2": WORK2, "review2": REVIEW2, "final2": FINAL2, "replan2": REPLAN2,
          "precedence2": PRECEDENCE2}


def instructions(kind: str, agent_mem_root: str, compute: bool = False, estimate: bool = False) -> str:
  """The instructions for one step kind (fix items use the work instructions); with the computation runtime on, the
  work instructions add how to calculate (PRD-10, about 700 tokens), and with the estimate engine on, how to price
  (PRD-15, about 550 tokens). Kind "plan2" (V6_PLAN2 on) is Boopalan's plan prompt, sent exactly as written; the
  stage kinds (work2, fix2, review2, final2, replan2, precedence2) are the stage prompts, with the role, the engineering
  rules and the scripts' folder filled in."""
  if kind == "plan2":
    return PLAN2
  if kind in STAGES:
    # Filled by plain replacement, never str.format: the prompts hold JSON braces.
    return (STAGES[kind].replace("{ROLE}", ROLE).replace("{ENGINEERING RULES}", ENGINEERING_RULES)
            .replace("{scripts}", f"{agent_mem_root}/scripts"))
  working = kind in ("work", "fix")
  text = (TEXTS["work" if kind == "fix" else kind] + (COMPUTE if compute and working else "")
          + (ESTIMATE if estimate and working else ""))
  return text.format(scripts=f"{agent_mem_root}/scripts", helper=f"{agent_mem_root}/agent_mem.py", root=agent_mem_root)
