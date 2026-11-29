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

"""The fresh-eyes review (PRD-2): a reviewer that has not seen the working conversations gets only the task, the
records and the deliverables, and reports each problem with the earliest phase that caused it."""

from __future__ import annotations

from typing import Any

from .context import Conversation
from .loop import report_tool, run_phase
from .phases import CONFIG

SYSTEM = """You review an engineer's finished work on one task with fresh eyes, in a Linux container with no \
internet access, through the tools. Change nothing in the task's folder ({root}); run_python is for recomputing.

Check the deliverables against the instruction and the requirements: every requested file at its exact path, with \
every part and item asked for and no placeholders; the key numbers, recomputed; every hard requirement met, read \
literally; the governing documents used, and sources that really say what is claimed.

Then call report_problems. Each problem says what is wrong and where, with the earliest phase that caused it: \
requirements (a requirement or deliverable missed or wrong), conflicts (a superseded or wrong document or value \
used), design (a wrong number, a rule not met), produce (a file, part, name or format wrong). Report only problems \
you have checked; an empty list means the work is right."""

TOOLS = ["list_files", "search", "read", "view_page", "run_python", "list_requirements", "check_deliverables"]


async def review(state: Any, models: Any, registry: dict[str, Any], *, rnd: int, until: float | None, log: Any):
  level, _, max_calls = CONFIG["review"]
  opening = "\n\n".join(f"# {title}\n{text}" for title, text in [
      ("The task: the instruction, word for word", state.instruction), ("The task's files", state.overview),
      ("Deliverables", state.render("deliverables")), ("Requirements", state.render("requirements")),
      ("Conflicts and decisions", state.render("conflicts")), ("Facts", state.render("facts")),
      ("Rule checks", state.render("checks")), ("What the engineer says was delivered", state.final_summary)])
  convo = Conversation(state, SYSTEM.format(root=state.root), opening, f"r{rnd}-review")
  return await run_phase(state, models, convo, {n: registry[n] for n in TOOLS}, phase="review", level=level,
                         max_calls=max_calls, until=until, end_tool=report_tool(), log=log)
