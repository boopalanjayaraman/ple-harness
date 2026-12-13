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

"""Every system prompt the harness sends, as string literals in one folder, so they can be reviewed together.

| File | Constant | Sent as | Used by |
| --- | --- | --- | --- |
| common.py | COMMON | the start of the plan, work and review instructions | instructions.py |
| plan.py | PLAN | the plan step's instructions, after COMMON (V6_PLAN2 off) | instructions.py |
| plan2.py | PLAN2 | the plan step's whole instructions, word for word (V6_PLAN2 on) | instructions.py |
| work.py | WORK | work and fix items' instructions, after COMMON | instructions.py |
| review.py | REVIEW | the review's instructions, after COMMON | instructions.py |
| compute.py | COMPUTE | added to WORK with V6_COMPUTE on (PRD-10) | instructions.py |
| estimate.py | ESTIMATE | added to WORK with V6_ESTIMATE on (PRD-15) | instructions.py |
| memory_schema.py | MEMORY_SCHEMA | after the plan, work and review instructions | memory/schema.py |
| record_fields.py | RECORD_FIELDS | after the memory schema | memory/record_fields.py |
| resolve.py | RESOLVE | the cited-names resolve call's instructions (PRD-11 item 13) | loop/resolve.py |
| stage_shared.py | ROLE, ENGINEERING_RULES | filled into the stage prompts below ({ROLE}, {ENGINEERING RULES}) | instructions.py |
| stage_work.py | WORK2 | work and fix items' instructions (V6_PLAN2 on) | instructions.py |
| stage_review.py | REVIEW2 | the review's instructions (V6_PLAN2 on) | instructions.py |
| stage_final.py | FINAL2 | final assembly's instructions (V6_PLAN2 on) | instructions.py |
| stage_replan.py | REPLAN2 | the re-plan's instructions (V6_PLAN2 on) | instructions.py |
| stage_precedence.py | PRECEDENCE2 | the precedence item I0's instructions (V6_PLAN2 on) | instructions.py |
| stage_extract.py | EXTRACT | the extraction step's instructions (PRD-16; not wired in yet) | - |
| solve_reference.py | SOLVE_REFERENCE, ESTIMATE_REFERENCE | in solve's tool description (V6_PLAN2 on; the second with V6_ESTIMATE) | tools/layer.py |
| stage_tools.py | RECORD_KINDS, PLAN_FIELDS, STAGE_MEMORY_SCHEMA | record's fields by kind, plan's fields, and query's memory schema (without the old loop's pass and cap columns), in the stages (V6_PLAN2 on) | tools/layer.py |

Notes for reading them:
  - COMMON, PLAN, WORK, REVIEW, COMPUTE and ESTIMATE pass through str.format: "{{" and "}}" are single braces, and
    {scripts}, {helper} and {root} become the scripts' folder, helper and root in the task's container.
  - PLAN2 is sent exactly as written (no str.format). The stage prompts (stage_*.py) are filled by plain
    replacement: {ROLE}, {ENGINEERING RULES} and {scripts}; their JSON braces stay as written.
  - With V6_PLAN2 on, the plan step's request carries PLAN2 alone, then the plan brief (loop/briefs.py), with the
    search, read and submit_plan tools.
  - Not here: the briefs that open each stretch (loop/briefs.py, user messages) and the tools' one-line
    descriptions (one tool per file in tools/).
"""
