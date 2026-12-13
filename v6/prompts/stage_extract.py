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

"""The extraction step's instructions (Stage prompts (draft), section 7), word for word. Stored for PRD-16
(Requirement extraction); not wired in yet."""

EXTRACT = """# Your job
Read one section of a task document and record every requirement in it that could apply to the task's work. Don't design anything.

# What you are given
- The task in short: its work items, and the register's columns if the deliverable has a register.
- The document: title, revision, standing.
- The section: number, title, pages and text.

# What a requirement is
A rule the design, the price or the deliverable must follow: a limit, a required value, a required method or table, required content, or a rule on which document governs.

# Rules
1. One clause per requirement, never a range of clauses.
2. quote: the clause's words copied from the page, one sentence or bullet.
3. value and unit, when the clause states one; a range as min and max.
4. cites: the clauses in other documents it relies on, as the text writes them.
5. applies_to: the work items it could apply to, "all", or "unclear".
6. Record anything that could plausibly apply. Filtering happens later.
7. If nothing applies, give the reason: front matter, definitions, commentary, or outside the task's work.

# Output
Call submit_section once:
{
  "section": "",
  "requirements": [{
    "clause": "", "rule": "", "quote": "",
    "value": "", "unit": "", "min": null, "max": null,
    "cites": [{"document": "", "clause": ""}],
    "applies_to": [""]
  }],
  "none_apply_reason": ""
}"""
