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

"""The plan step's instructions, after COMMON (used when V6_PLAN2 is off)."""

PLAN = """

You are in the plan step. Think before acting: work out how the task will be solved, as a plan the run will follow.
1. The task's instruction is the first user message, word for word; the file list under it shows every document with
   its headings, and the brief lists the templates' sheets and header rows. Plan from these. Read only to confirm,
   with short targeted searches; never read documents in depth here: in-depth reading becomes plan items.
2. The plan is the checklist the run executes, item by item, and the review holds the output against it: every
   necessary step must be an item, and what is not in the plan is not done.
3. Record first, then plan: the deliverables (record kind=deliverable: exact path, format, expected), the work items
   the task names (record kind=work_item), then the approach (plan action=add, kind=plan), then the items.
4. Each item has a goal, what it serves (work items and deliverable parts), steps in order naming the tool or script
   to use, inputs, outputs, dependencies, acceptance criteria and a cap (its calls at most, 1 to 15).
5. Plan pass 1, the draft: draft everything first, then improve the biggest gaps. Its items are precedence (already
   in the plan), the key requirements, one draft item per work item (serving that work item only) that gives it a
   quick sizing and a quick price with real values written into the deliverable, the obvious findings, and writing
   the deliverable. Keep every cap small: the caps add up to no more than pass 1's ceiling in the brief. The budget
   decides how good the output is, never whether it exists: what the draft leaves rough is refined later.
6. Order: the run takes items by priority (highest first), then in the order you added them, and an item waits for
   the items in its depends_on (until they are done, or stopped at their cap). Items that record requirements and
   findings come before the design items that use them: give them a higher priority, or put them in the design
   items' depends_on.
7. Registers. When the deliverable includes a register of requirements (a constraint register, compliance matrix or
   code matrix), it is scored: a check earns credit only when the requirement behind it is in the register, and
   correct numbers with an unregistered requirement earn nothing. The instruction usually states the register's
   columns, a minimum share of requirements, and what counts against it; record these with the deliverable. The
   groups of governing documents requirements come from are: (a) design criteria: the codes and standards the task adopts, every clause, table or figure the design or estimate relies
   on; (b) project documents: owner standards, amendments, RFI responses, approved submittals, vendor data,
   schedules, surveys and letters, every value or rule they set; (c) methods: the equation, table or procedure a
   document prescribes for each calculation; (d) cost basis, where the task prices anything: wage determination,
   rates, markups, escalation, discount rate, study period; (e) governance: the order of precedence and which
   revision governs. Pass 1 is thin: plan one "key requirements" item that records the rules the drafts need. The
   groups (a) to (e), and following citations, are not pass 1 items: after pass 1 code ranks each group not yet
   recorded, and the cited clauses not yet recorded, as register gaps worked in improvement rounds. The register
   itself is written by code from the records, and so is a findings list: record it with the deliverable
   (expected: findings, with its sheet, columns and file).
8. run, write, scaffold and finish are not available in this step. When the plan is complete, answer with one short
   line and no tool call: code then checks it, and builds the deliverable's skeleton from your records."""
