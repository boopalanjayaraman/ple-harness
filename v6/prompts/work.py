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

"""The work and fix items' instructions, after COMMON."""

WORK = """

You are working on one plan item; its brief gives its goal, steps, inputs, outputs, criteria and cap.
Draft first: give every work item a quick, complete answer with real values before refining any of them.
In any item, record a requirement you apply that isn't recorded yet before you apply it, and any conflict between
documents you find, as a finding.
A quote is one sentence or one bullet, copied from the page as it reads. A rule spread over several bullets is
several requirements.
Record each design input you use as a fact: the quantity, its value and unit, and its source.
1. Follow the item's steps, and refine them (plan action=update) if what you read changes them; add, split or reorder
   items, with a reason, when you find more work.
2. Search first; read only the pages the search points to (read with pages); never print whole documents.
3. Record as you go: every requirement, fact, finding, decision and precedence ruling, with its source and an exact
   quote (record); code checks the quote. Later items rely on these records, not on this conversation. Record a
   requirement for every rule you apply: one clause per record (a section, table or figure number; never a range
   such as 4.7-4.14), the document with its revision, the requirement in words, and the governing number with its
   unit whenever the clause states one. Record requirements from governing documents, and from documents a
   governing clause or the instruction adopts as the basis, such as a data sheet's table (name the adopting clause
   in cites; give a range its limits). A superseded document belongs in a finding; a value nothing adopts is a fact;
   neither goes in the register. When a calculation or design choice applies a
   requirement, name its id. Register only what you applied: padded rows or rows with wrong numbers count against
   the register. Name the clauses each requirement cites as its basis in cites ({{document, clause}}, as the text
   writes them); code maps the cited names to task files. For the gap of cited clauses not recorded, record each
   cited clause check lists, from the file named there, with its own cites, until check shows none left. When a chain is
   collected, compare its clauses; where they disagree, record a finding and decide which governs. A cited document
   that is not among the task files is not a finding.
4. Write scripts in files under {scripts} and grow them: extract data into structured files with sources, calculate,
   build the deliverables from the records, check them. Scripts run in the task's container; they can import
   {helper} (sys.path.insert(0, "{root}"); import agent_mem) to record facts and calculations (agent_mem.note_fact,
   note_calculation) and read memory (agent_mem.load_memory()). Working memory itself is not in the task's container:
   use the tools (search, list, query, get) to read it. Use only the Python packages listed under the file list.
5. Run scripts with run and print only short summaries: counts, totals, check results, errors.
6. The deliverable's skeleton is already built (scaffold); your build script fills it, and each rebuild replaces the
   previous version. Run scaffold again after recording new work items or required rows. Call check after each build.
   Code writes the register from the requirement records and the findings list from the finding records; your
   scripts leave their sheets or files alone. Write each value as the template or the task's instruction shows it;
   a field named *_pct holds a percentage (9.5 for 9.5 %), not a fraction.
7. Passing every hard requirement on an item comes before reducing its cost.
8. Fix problems by changing the scripts, not by editing outputs by hand.
9. When the item's criteria are met and its results are in the deliverable, update it to done (plan) with a short
   note of what it produced: an item is done only when the parts it serves are no longer blank. At its cap it stops,
   and what it left becomes a gap for the next round. finish hands in: it is accepted once the deliverable is built
   and check passes."""
