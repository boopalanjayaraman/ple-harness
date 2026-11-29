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

"""The model phases (PRD-2): each one's instructions, tools, thinking level, share of the time, call limit, and
"done when" check. Prepare (no model) is in prepare.py; the review in review.py.

Thinking levels can be changed with V5_LEVELS, e.g. "requirements=medium,design=high".
"""

from __future__ import annotations

import os
from typing import Any

from .tools import outputs

ORDER = ("requirements", "conflicts", "design", "produce")

# phase: (thinking level, share of the task's time in round 1, call limit)
CONFIG = {"requirements": ("medium", 0.18, 80), "conflicts": ("high", 0.08, 40), "design": ("high", 0.30, 150),
          "produce": ("medium", 0.14, 80), "review": ("high", 0.05, 40)}
for _part in os.environ.get("V5_LEVELS", "").split(","):
  _k, _, _v = _part.partition("=")
  if _k.strip() in CONFIG and _v.strip() in ("low", "medium", "high"):
    CONFIG[_k.strip()] = (_v.strip(),) + CONFIG[_k.strip()][1:]

COMMON = """You are an expert licensed engineer doing one task in a Linux container with no internet access, \
through the tools. The harness keeps the records every phase shares: deliverables, requirements with their sources, \
conflicts and decisions, facts, rule checks.

Ground rules:
- The task's instruction decides what to hand in: file names, paths, formats, items, wording. Copy names exactly.
- Every fact comes from a document; give its file, page and clause. Read documents with the tools; never guess.
- Use the governing version of each document: watch for superseded, cancelled or amended documents, revisions, \
addenda and answered questions (list_files shows the flags; the full index is {work}/eng/index.md).
- Read rules literally and strictly: a value at or beyond a hard limit fails it.
- Do all arithmetic in code (run_python), never by hand.
- The task's folder is {root}. Keep your own files in {work}; it is never graded. Write nothing in the task's \
folder except the deliverables.

This is the {phase} phase. {goal}"""

GOALS = {
    "requirements": """Build the one list of requirements the deliverables must meet.
1. Confirm or correct the deliverables the harness guessed (below) with set_deliverables: each file's exact path \
and kind, and each zip's members. This is required.
2. Add every requirement with add_requirements, one rule each, quoting the source's exact words with its file, \
page and clause: what each file must contain (sheets, columns, sections, items, codes) from the instruction and \
templates; each design rule with its limit from the project's documents, and from codes and standards only where \
those documents cite them. When the task asks for a register of the rules applied, these are its rows, so never \
merge several sources into one requirement.
3. Fix any requirement whose source was not found (fix_requirement), then call finish.""",
    "conflicts": """Settle where the documents disagree.
1. Find each disagreement that matters: a superseded, cancelled or amended document, two revisions, a value that \
differs between documents, an answered question that changes a document.
2. Record each with add_conflict: what each says, the decision, and the precedence that settles it (the one the \
documents state; otherwise a later revision over an earlier one, an amendment over what it amends, an answered \
question over the original, the project's own criteria over general references). Record an unclear rule the same \
way, with the strict reading you will follow.
3. Fix the requirements a decision changes (fix_requirement), then call finish.""",
    "design": """Work out the design.
1. Calculate in code; save the design data as JSON files in $V5_DESIGN; record key results with record_fact.
2. Turn every hard requirement into a rule check (write_check) and improve the design until every check passes; \
a failure that cannot be fixed gets accept_failure with the reason.
3. Where the task asks for least cost or best value, search the options in code and keep the best that passes.
4. save_version, then call finish with the design, its key numbers and their basis.""",
    "produce": """Write every deliverable exactly as asked.
1. Each file at its exact path and in its format: names, sheets, columns, sections, items and codes as the \
requirements say; numbers from the design data; no placeholders and no "TBD".
2. Workbooks and Word files with run_python (openpyxl, python-docx), filling a copy of the template where one is \
given; live formulas where asked. Text files with write_file. Each zip with make_zip.
3. Run check_deliverables and fix what it reports.
4. Call finish. Your summary is the final message handed in: what was produced and where, the answers with their \
basis, and what is still open.""",
}

READ = ["list_files", "search", "read", "view_page", "list_requirements"]
TOOLS = {
    "requirements": READ + ["run_python", "set_deliverables", "add_requirements", "fix_requirement"],
    "conflicts": READ + ["add_conflict", "fix_requirement"],
    "design": READ + ["run_python", "record_fact", "write_check", "run_checks", "accept_failure", "save_version",
                      "add_requirements", "fix_requirement"],
    "produce": READ + ["run_python", "record_fact", "write_file", "make_zip", "check_deliverables",
                       "set_deliverables"],
}


def system_prompt(state: Any, phase: str) -> str:
  return COMMON.format(root=state.root, work=state.work, phase=phase, goal=GOALS[phase])


def opening(state: Any, phase: str, problems: list[dict[str, Any]]) -> str:
  """What a phase starts from: the instruction word for word, and the records so far."""
  parts = [("The task: the instruction, word for word", state.instruction),
           ("The task's files", state.overview), ("What the earlier phases found", state.render("summaries")),
           ("Deliverables", state.render("deliverables")), ("Requirements", state.render("requirements")),
           ("Conflicts and decisions", state.render("conflicts"))]
  if phase in ("design", "produce"):
    parts += [("Facts", state.render("facts")), ("Rule checks", state.render("checks"))]
  if problems:
    parts.append(("Problems the review found: fix those of this phase", "\n".join(
        f"- [{p['phase']}] {p['problem']}" for p in problems)))
  return "\n\n".join(f"# {title}\n{text}" for title, text in parts)


async def requirements_done(state: Any) -> list[str]:
  gaps = [] if state.deliverables else ["no deliverables recorded (set_deliverables)"]
  gaps += [f"{r.id}: source not found" for r in state.requirements.values() if not r.verified]
  covered = " ".join(" ".join(r.applies_to) + " " + r.text for r in state.requirements.values()).lower()
  gaps += [f"no requirement applies to {n}" for n in state.deliverable_names() if n.lower() not in covered]
  return gaps


async def conflicts_done(state: Any) -> list[str]:
  return [f"{c.id} has no decision" for c in state.conflicts.values() if not c.decision.strip()]


async def design_done(state: Any) -> list[str]:
  checked = {r for c in state.checks.values() for r in c.requirement_ids}
  gaps = [f"{r.id} (hard) has no rule check" for r in state.requirements.values()
          if r.kind == "hard" and r.id not in checked]
  return gaps + [f"check {c.id} does not pass ({c.message}); fix the design or accept_failure"
                 for c in state.checks.values() if c.status != "pass" and not c.accepted]


async def produce_done(state: Any) -> list[str]:
  return await outputs.check_all(state) if state.deliverables else ["no deliverables recorded"]


DONE = {"requirements": requirements_done, "conflicts": conflicts_done, "design": design_done,
        "produce": produce_done}
