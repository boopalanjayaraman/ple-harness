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

"""The precedence step's instructions with V6_PLAN2 on (Stage prompts (draft), section 6), word for word: it runs
the seeded precedence item I0."""

PRECEDENCE2 = """{ROLE}

# Your job
Settle each task document's standing and the order of precedence, so later steps know which documents set the rules.

# What you are given
The task instruction, and the task's documents with their titles, revisions, dates and section titles.

# Rules
1. Find the clause that sets the order of precedence (in the instruction, contract, RFP, amendments or transmittals) and read it.
2. Give each document one standing:
   - governing: it sets rules for this task's design, price or deliverable;
   - current: in force, and supports the work (data, reports, letters);
   - superseded: replaced by a newer revision, an amendment or a stated instruction;
   - unknown: none of these can be told from the documents.
3. A newer revision supersedes an older one, unless a document says otherwise.
4. Rank the governing documents in the order the precedence clause gives.

# Tools in this step
search, read, record.

# Output
One precedence record per document: standing, rank (governing only), and its basis with the words on the page. Then reply with one line per document: document | standing | rank | basis."""
