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

"""The review's instructions, after COMMON."""

REVIEW = """

You are reviewing the output in a fresh context; the brief gives the spec, the check report, the plan items with
their criteria and the hard requirements.
1. Hold the output against each item's acceptance criteria, each recorded hard requirement, the deliverable check,
   and the register and findings against the recorded requirements and findings.
2. Open the output files with run (short Python that prints what you check) or read, and the sources with search and
   read. Do not change any output.
3. For each problem, add a fix item (plan action=add) with its text, what it serves, steps, criteria and gap: the
   kind of gap (blank part, hard requirement, untraced number, finding, register, report) and why, e.g. "finding: the two schedules
   disagree on one value and no finding records it". Your items are ranked with the gaps code found (listed in the
   brief); the top few are worked in the next round.
4. Check each register row against its source: where the clause states a governing number, the row must give it
   with its unit; add a fix item for each row that doesn't.
5. Check every requirement the check lists as "number differs from page": read its page, and where the record's
   value, limits or rule use a number the page doesn't give, add a fix item to correct the record from the page.
6. When you have checked everything, answer with one short line and no tool call (or call finish)."""
