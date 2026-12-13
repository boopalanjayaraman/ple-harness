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

"""Harness v6: one model in one loop, working through code and records (the v6 single-loop design; PRD-13: draft
everything first, then improve the biggest gaps).

  1. Start: the run log, working memory, intake of every task file (no model calls), the file overview, the seeded
     first plan item (settle document precedence), the scripts' helper in the task container, the tools.
  2. Plan step: the model records the deliverable spec, the work items, the approach and pass 1's items, each with a
     cap; code checks the plan's shape (a draft item per work item, caps within pass 1's ceiling) and sends it back
     once with the reasons if it fails. With V6_PLAN2 on (off by default), the plan step instead runs Boopalan's plan
     prompt (prompts/plan2.py) with search, read and submit_plan only: the whole plan in one call, stored by code,
     checked (loop/plan2_check.py) and sent back once. The precedence item is I0. The work loop is unchanged; it waits
     for the loop PRD (PRD-17). V6_STOP_AFTER_PLAN (dev runs) ends the run after the plan step.
  3. Pass 1, the draft: the plan's items one at a time, each in its own stretch of at most its cap, until they are
     done or pass 1's ceiling is spent (then, within the overrun, only drafts of work items still undrafted).
  4. Improvement rounds: code ranks the gaps (the review's proposals among them), the top few become items capped at
     15 calls, they are worked and written back, and a review follows a round that did work.
  5. Final assembly: F calls that only assemble; when it doesn't finish, code writes a report section from the
     records. 6. Hand in: the register and findings from the records, zips rebuilt, deliverables checked.

Decisions:
  - No overall call cap (D-60): new work stops on money (final assembly's share kept back), at 4 h 15 min, when two
    rounds in a row close no gap, when no gaps remain, or when nothing can start after one re-plan (D-48). Final
    assembly then always runs (D-56), within 4.5 h. loop/budget.py holds the limits.
  - Every way out (a limit, an error) goes through the same end: the run log's end record, the dev-run copy of
    memory next to the log, and a return to the serve layer, which sends "done". solve never raises.
  - Each stretch has its own conversation and its own context builder; nothing from one stretch's conversation goes
    into another: what later stretches need is in the records (and in messages.jsonl for the record).
  - An item stops at its cap without holding up the items that wait for it (D-47): it is blocked with the reason,
    and becomes a gap for the next ranking; an item the budget stopped goes back to pending. D-41's limit stays: an
    item carried into a round once and stopped again isn't ranked again.
  - A review runs only after a pass or round that did work (D-49), and gets code's ranked gaps. The one exception
    (D-72): when code finds no gaps while more than 20 % of the money and the time are left, one closing review
    checks each work item's design and every ask of the instruction; only if it adds nothing do the rounds end.
  - Final assembly ends with finish (D-73): if its stretch doesn't call it, code does, with the stretch's last words
    and the fallback's section as the final message (last words alone may be a working remark, not a summary).
  - A stretch ends: the plan step and the review when the model answers without a tool call (or the review calls
    finish); a work item when it is marked done or blocked, when finish is accepted, at its cap, when the budget
    stops new work, or after three answers without a tool call; final assembly at finish or after its F calls.
  - "Best version": the output folder is kept after pass 1 and each round with its failed checks; the one with the
    fewest is handed back before final assembly.
  - One set of instructions per step kind (plan, work, review; fix items and final assembly use work's), each fixed
    for every call of its kind; the step's brief carries what varies.
  - The plan is written to the run log after the plan step, a send-back, a re-plan, pass 1, each round and at the
    end; a budget record marks each turning point (budgets set, pass 1 start and end, each round with its ranked
    gaps and chosen items, final assembly, the fallback).
  - Cited names are resolved by the model in one call per batch of new names (loop/resolve.py), after any work call
    that records requirements citing names not resolved yet; the answers are reference records (PRD-11 item 13).
  - The register and the findings list are written by code from the records (deliverables/register.py, findings.py):
    after any call whose tools changed them, and again at hand-in. The model's scripts do not write them.
  - Records enforced: after 8 work calls with no requirement recorded (the $2 run recorded none in 34 calls), the
    model is told, and the item that records the requirements (or a new one) goes to the top of the plan; if another
    item was being worked on, its stretch ends and it goes back to pending. Once per run.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import shlex
import time
import uuid
from typing import Any

from .context.builder import ContextBuilder
from .context.entities import FixedOpening
from .deliverables.blank_parts import blank_parts
from .deliverables.check import check
from .deliverables.fallback_report import write_fallback_section
from .deliverables.findings import write_findings
from .deliverables.formula_values import save_formula_values
from .deliverables.package import package
from .deliverables.register import write_register
from .deliverables.scaffold import scaffold
from .deliverables.spec import load_spec
from .deliverables.untraced import results_not_in, untraced_numbers
from .entities import LoopSettings, ModelRequest, NoAnswer
from .instructions import instructions
from .intake.entities import IntakeSettings
from .intake.intake import run_intake
from .intake.overview import file_list, make_overview, templates_text
from .intake.packages import list_packages
from .intake.task_folder import task_folder
from .loop.briefs import (final_brief, plan2_brief, plan2_sent_back, plan_brief, plan_sent_back, replan_brief,
                          review_brief, work_brief)
from .loop.budget import Budget
from .loop.entities import Gap, Stretch, Version
from .loop.gaps import close_gone, closed_gaps, code_gaps, gap_items, rank_gaps
from .loop.plan_check import check_plan, deliverable_parts, drafted_work_item
from .loop.item_progress import item_start, progress_mark
from .loop.plan2_check import check_plan2
from .loop.stage_briefs import final2_brief, precedence2_brief, replan2_brief, review2_brief, work2_brief
from .loop import resolve
from .loop.versions import best_version, restore_version, save_version
from .memory.bridges import install_helper
from .memory.entities import PlanChange, PlanItem
from .memory.fact_conflicts import fact_conflicts
from .memory.stale import stale_calculations
from .memory.memory import Memory
from .memory.precedence_plan import seed_precedence_item
from .memory.record_fields import RECORD_FIELDS
from .models import Models
from .runlog import entities as log
from .runlog.memory_copy import copy_memory
from .runlog.work_copy import copy_work
from .runlog.writer import RunLog, now
from .tools.layer import ToolLayer, openai_tools
from .tools.solve import rerun_solve

V6 = os.path.dirname(os.path.abspath(__file__))
CONTENT_SWITCH = os.path.join(V6, "dev_trace.json")   # git-ignored: only a dev entry copy has it
MAX_NUDGES = 3
SEND_BACK_CALLS = 3   # the calls the plan step gets to fix its plan after the check sends it back
NUDGE = "Continue with the tools on this item. When its criteria are met, update it to done with plan."
# The stages of V6_PLAN2: no per-item or per-review call caps (only the run's money and time), the backstop after
# BACKSTOP_CALLS calls on an item with no new record and no change in the output folder, and the messages code sends.
UNCAPPED = 10**6
BACKSTOP_CALLS = 3
STAGES = ("work2", "review2", "final2", "replan2", "precedence2")
WITH_INSTRUCTION = ("work2", "review2", "final2")   # stages whose fixed opening carries the task instruction
WITH_FILES = ("work2", "review2")                    # ... and then the compact file list (fix items use work2's)
NUDGE2 = ("Continue the item with the tools. When each done_when is confirmed, update it to done (plan action=update) "
          "with the report; if it can't be done, mark it blocked with what is missing.")
BACKSTOP = ("This item has made no progress in its last {calls} calls: no new record and no change in the output. "
            "Mark it blocked (plan action=update) with what is missing and the assumption the work would use, and the "
            "run moves on to the next item.")
REVIEW_NUDGE = "Call submit_review with the verdict, the gaps and what you checked."
REVIEW_SHORT = "Money or time is running short: call submit_review now with what you have found so far."
MINIMAL_DRAFT = ("Pass 1's ceiling is reached: give this work item a minimal draft now (quick values written into "
                 "the deliverable), then mark the item done; improvement rounds refine it.")
REQUIREMENTS_AFTER = 8          # work calls with no requirement recorded before the requirements item is raised
REQUIREMENTS_PRIORITY = 900     # above fix items (500), below open errors and failed hard requirements (1000)
REQUIREMENTS_NUDGE = ("No requirement is recorded after {calls} work calls. Record the requirements before more "
                      "design work (record kind=requirement, each with its source and an exact quote): {item} is now "
                      "at the top of the plan.")
REQUIREMENTS_ITEM = {"text": "Record the requirements", "kind": "work", "serves": [], "inputs": ["task files"],
                     "outputs": ["requirements"],
                     "steps": ["search the governing documents for the rules on each work item and deliverable",
                               "read the pages found", "record kind=requirement for each rule, with its source and "
                               "an exact quote"],
                     "criteria": ["every hard rule that applies to a work item or a deliverable is recorded"]}
CLOSING_SHARE = 0.20           # a closing review runs when code finds no gaps with more than this share left (D-72)
OUTCOMES = {NoAnswer.BUDGET: "cost limit", NoAnswer.TIME_UP: "time limit", NoAnswer.REJECTED: "error: call rejected",
            NoAnswer.TOO_LONG: "error: request too long"}


async def solve(session: Any) -> str:
  """Runs one task; always returns the final message (the serve layer then sends "done")."""
  run = Run(session, LoopSettings.from_env())
  return await run.go()


class Run:

  def __init__(self, session: Any, settings: LoopSettings):
    self.session = session
    self.settings = settings
    self.run_log = RunLog(session, settings.log_dir, CONTENT_SWITCH)
    self.memory: Memory | None = None
    self.models: Models | None = None
    self.budget: Budget | None = None
    self.calls = 0
    self.stopped = False         # a call got no answer (the model layer's cost or time limit, or an error)
    self.ending = ""             # why new work ended: a limit, no progress, no gaps left, nothing can start
    self.outcome = "error: did not start"
    self.final_message = ""
    self.closing_review_done = False   # the one review allowed when code finds no gaps early (D-72)
    self.last_text = ""          # the model's last words in the current stretch (final assembly's final message)
    self.versions: list[Version] = []
    self.now: dict[str, Any] = {}   # the current stretch, shown in state.json
    self.pass_name = ""          # draft, round N, final assembly
    self.round_number = 0        # 0 for pass 1, then each improvement round
    self.overrun = False         # pass 1 ran past its ceiling, drafting undrafted work items
    self.replanned = False       # the one re-plan was used (D-48)
    self.nothing_can_start = False
    self.round_items: set[str] | None = None   # the items the current round works (None in pass 1)
    self.work_calls = 0          # calls in work and fix stretches so far
    self.requirements_seen = 0   # the last requirement version the register was written from
    self.findings_seen = 0       # the last finding version the findings list was written from
    self.names_sent: set[str] = set()   # cited names already sent to the model to resolve (once each)
    self.reruns_tried: set[tuple[str, int]] = set()   # stale solve results re-run, by calculation and input change
    self.requirements_raised = False
    self.seen_gaps: set[str] = set()   # V6_PLAN2: every review gap so far, by where, kind and work item
    self.open_gaps: list[str] = []     # V6_PLAN2: gaps that came back after their fix, for final assembly
    self.fix_count = 0                 # V6_PLAN2: fix items made from review gaps (F1, F2, ...)

  async def go(self) -> str:
    """Start, plan, draft, improve in rounds, assemble, hand in; the same end on every way out."""
    try:
      await self._start()
      if self.settings.plan2:
        # Precedence between intake and the plan (Dec 13); the stages' openings then carry each document's standing.
        await self._precedence_step2()
        self._stage_openings()
        await self._plan_step2()
      else:
        await self._plan_step()
      if self.settings.stop_after_plan:
        # A dev run of the plan step alone (V6_STOP_AFTER_PLAN): no work, no hand-in.
        self.outcome = self.outcome if self.stopped else "stopped after the plan step (V6_STOP_AFTER_PLAN)"
        return self.final_message
      if self.settings.plan2:
        # The stages (V6_PLAN2): work every item, review, fix and review again; then final assembly and hand-in.
        await self._loop2()
        self.outcome = self.outcome if self.stopped else (self.ending or "nothing left to work")
      else:
        await self._pass_one()
        await self._rounds()
        self.outcome = self.outcome if self.stopped else (self.ending or "nothing left to work")
        await self._hand_in_best()
      await self._final_assembly()
      await self._hand_in()
    except asyncio.CancelledError:
      # A platform cancel stopped the task (the serve layer cancels solve a few seconds after the cancel frame):
      # the end steps still run, then the cancel goes on.
      self.outcome = "cancelled"
      raise
    except Exception as exc:  # pylint: disable=broad-except
      self.outcome = f"error: {type(exc).__name__}: {str(exc)[:300]}"
      await self._note(f"v6 stopped by an error: {self.outcome}")
    finally:
      await self._end()
    return self.final_message

  # ------------------------------------------------------------------------------------------ start
  async def _start(self) -> None:
    session, settings = self.session, self.settings
    # 1. The run log, the model layer (which logs every call to it) and the budget.
    self.models = Models(session, run_log=self.run_log)
    self.budget = Budget(settings, self.models, session)
    limits = {"usd_limit": self.models.settings.usd_limit, "work_stop_sec": settings.work_stop_sec,
              "run_end_sec": settings.run_end_sec, "pass1_share": settings.pass1_share,
              "pass1_overrun": settings.pass1_overrun, "final_calls": settings.final_calls,
              "item_calls": settings.item_calls, "round_items": settings.round_items, "compute": settings.compute,
              "estimate": settings.estimate}
    await self.run_log.start(log.RunStart(time=now(), task="", harness="v6", model=self.models.settings.model,
                                          settings={"level": settings.level, "context_limit": settings.context_limit,
                                                    "prices": vars(self.models.settings.prices),
                                                    "plan_calls": settings.plan_calls,
                                                    "review_calls": settings.review_calls, **limits},
                                          limits=getattr(session, "limits", {}) or {}))
    await self._log_budget("budgets set", limits=limits)

    # 2. Memory, filled by intake (no model calls), and the seeded first plan item.
    self.memory = Memory.open(settings.memory_dir)
    self.memory.compute = settings.compute   # PRD-10: calculations checked and tested against limits, only when on
    self.memory.estimate = settings.estimate # PRD-15: check checks the estimate's records, only when on
    self.memory.solve_only = settings.plan2  # V6_PLAN2: calculations come from solve only
    report = await run_intake(session, self.memory, session.workdir, IntakeSettings(time_limit_sec=settings.intake_sec))
    await self._note(f"intake: {report.files_listed} files, {report.files_extracted} extracted, "
                     f"{len(report.failures)} not read, {report.seconds:.0f} s")
    # With V6_PLAN2, precedence is its own step between intake and the plan (Dec 13), not a plan item.
    self.precedence_item = None if settings.plan2 else seed_precedence_item(self.memory)

    # 3. The scripts' helper in the task container, and the tools (app tools are not built yet).
    await install_helper(session, root=settings.task_mem_dir)
    folder = task_folder(self.memory, session.workdir)   # the working folder, or the subfolder holding the files
    self.output = f"{folder}/output"
    self.layer = ToolLayer(session, self.memory, settings.memory_dir, session.workdir, [self.output],
                           agent_mem_root=settings.task_mem_dir, task_folder=folder, settings=settings)
    if getattr(session, "mcp_servers", None):
      await self._note("this task offers app tools; they are not available in this build")

    # 4. The fixed opening of every request, one per step kind (its own instructions; the rest the same). It says
    #    where the task files really are (PRD-13 item 12: on Dec 10, 4 reads failed on a path that doesn't exist).
    where = (f"The task's files are in {folder}; the paths below are relative to {session.workdir}. Outputs go in "
             f"{self.output}.\n\n")
    overview = where + make_overview(self.memory, settings.overview_tokens)
    packages = await list_packages(session)
    self.openings = {kind: FixedOpening(instructions=instructions(kind, settings.task_mem_dir, settings.compute,
                                                                  settings.estimate),
                                        task_instruction=session.instruction, file_overview=overview,
                                        memory_schema=f"{self.memory.schema_text()}\n\n{RECORD_FIELDS}",
                                        tools=openai_tools(self.layer.list_tools()), task_packages=packages)
                     for kind in ("plan", "work", "review")}
    # With V6_PLAN2, the plan step's own opening: Boopalan's prompt alone, and search, read and submit_plan; its
    # brief carries the instruction, the files and the budget.
    self.where = where
    if settings.plan2:
      self.openings["plan2"] = FixedOpening(instructions=instructions("plan2", settings.task_mem_dir),
                                            task_instruction="", file_overview="", memory_schema="",
                                            tools=openai_tools(self.layer.plan2_tools()), with_state=False)
      self._stage_openings()

  def _stage_openings(self) -> None:
    """Each stage's opening (V6_PLAN2): its prompt, its own tools, and no state.json. Work, fix, review and final
    assembly open with the task instruction, word for word; work, fix and review then with the compact file list
    (path, title, standing), made again after the precedence step so it carries each document's standing (Dec 13)."""
    for kind in STAGES:
      task = self.session.instruction if kind in WITH_INSTRUCTION else ""
      files = file_list(self.memory) if kind in WITH_FILES else ""
      self.openings[kind] = FixedOpening(instructions=instructions(kind, self.settings.task_mem_dir),
                                         task_instruction=task, file_overview=files, memory_schema="",
                                         tools=openai_tools(self.layer.stage_tools(kind)), with_state=False)

  # ------------------------------------------------------------------------------------------ plan step
  async def _plan_step(self) -> None:
    """The plan, checked by code; sent back once with the reasons; pass 1 then starts with the plan as it stands."""
    # 1. The plan step's stretch, within its calls and its share of the cost; what it adds belongs to pass 1.
    self.pass_name = "draft"
    item = self.precedence_item
    pass1_calls = self.budget.pass1_calls()
    stretch = Stretch(mode="plan", phase="plan", label="plan step", max_calls=self.settings.plan_calls,
                      brief=plan_brief(f"{item.item_id} ({item.text[:60]}...)", templates_text(self.memory),
                                       pass1_calls, self.budget.pass1_ceiling_usd(), self.settings.item_calls))
    conversation = [{"role": "user", "content": stretch.brief}]
    builder = ContextBuilder(limit_tokens=self.settings.context_limit)
    await self._stretch(stretch, conversation, builder, self._plan_budget_left)
    if self.stopped:
      return

    # 2. The check; once sent back with the reasons if it fails. The send-back always gets its few calls, even when
    #    the plan's share of the budget is spent (on Dec 2 it had none left).
    report = check_plan(self.memory, await self._spec(), pass1_calls, self.settings.item_calls)
    await self._note(f"plan check: {len(report.problems)} problems")
    await self._log_plan("plan step", report)
    if not report.ok:
      self._remember(conversation, {"role": "user", "content": plan_sent_back(report)})
      stretch.max_calls = SEND_BACK_CALLS
      await self._stretch(stretch, conversation, builder, lambda: not self._new_work_stop())
      report = check_plan(self.memory, await self._spec(), pass1_calls, self.settings.item_calls)
      await self._note(f"plan check after the send-back: {len(report.problems)} problems")
      await self._log_plan("send-back", report)

    # 3. The approach is settled; once the plan passes, code builds the deliverable's skeleton.
    for approach in [i for i in self.memory.plan_items() if i.kind == "plan" and i.status != "done"]:
      self.memory.plan_update(approach.item_id, {"status": "done"})
    if report.ok and not self.stopped:
      built = await scaffold(await self._spec(), self.session, self.memory)
      await self._note(f"scaffold: {len(built.written)} written, {len(built.left)} left")

  async def _plan_step2(self) -> None:
    """The plan step with V6_PLAN2 on: Boopalan's plan prompt, the whole plan in one submit_plan call, checked by
    code and sent back once with the reasons. The precedence item I0 is already in the plan."""
    # 1. The stretch: the brief (instruction, deliverables, files, requirements, budget), within the plan's calls.
    self.pass_name = "draft"
    state = self.budget.state(self.calls)
    overview = self.where + make_overview(self.memory, self.settings.overview_tokens, standing=True)
    brief = plan2_brief(self.memory, self.session.instruction, overview, templates_text(self.memory),
                        state.usd_left if state.usd_limit else None, state.minutes_left)
    stretch = Stretch(mode="plan2", phase="plan", label="plan step", max_calls=self.settings.plan_calls, brief=brief)
    conversation = [{"role": "user", "content": brief}]
    builder = ContextBuilder(limit_tokens=self.settings.context_limit)
    await self._stretch(stretch, conversation, builder, self._plan_budget_left)
    if self.stopped:
      return

    # 2. The check; once sent back with the reasons if it fails (the send-back gets its few calls in any case).
    report = check_plan2(self.memory, self.output)
    await self._note(f"plan check: {len(report.problems)} problems")
    await self._log_plan("plan step", report)
    if not report.ok:
      self._remember(conversation, {"role": "user", "content": plan2_sent_back(report)})
      stretch.max_calls = SEND_BACK_CALLS
      await self._stretch(stretch, conversation, builder, lambda: not self._new_work_stop())
      report = check_plan2(self.memory, self.output)
      await self._note(f"plan check after the send-back: {len(report.problems)} problems")
      await self._log_plan("send-back", report)

    # 3. The approach is settled; once the plan passes, code builds the deliverable's skeleton, as before.
    for approach in [i for i in self.memory.plan_items() if i.kind == "plan" and i.status != "done"]:
      self.memory.plan_update(approach.item_id, {"status": "done"})
    if report.ok and not self.stopped and not self.settings.stop_after_plan:
      built = await scaffold(await self._spec(), self.session, self.memory)
      await self._note(f"scaffold: {len(built.written)} written, {len(built.left)} left")

  # ------------------------------------------------------------------------------------------ stages (V6_PLAN2)
  async def _loop2(self) -> None:
    """Work every item, then a review; its gaps become fix items, worked, and reviewed again. It ends when a review
    passes, when a review's gaps all came back after their fix (they go to final assembly as open items), or when
    money or time runs out (Stage prompts (draft), Dec 13)."""
    while not self.stopped:
      # 1. Every item that can start, one at a time.
      await self._work_items2()
      reason = self._new_work_stop()
      if self.stopped or reason:
        self.ending = self.ending or reason
        return

      # 2. The review; its verdict decides.
      review = await self._review2()
      if self.stopped or self._new_work_stop():
        self.ending = self.ending or self._new_work_stop()
        return
      if review is None:
        self.ending = "the review submitted nothing"
        return
      if review.verdict == "pass":
        self.ending = "the review passed"
        return

      # 3. Its new gaps become fix items; gaps that came back go to final assembly as open items.
      if not self._fix_items2(review):
        self.ending = "the review's gaps came back after their fixes"
        return

  async def _work_items2(self) -> None:
    """The plan's items, priority 1 first, until none can start or money or time runs out; one re-plan when items
    remain that can't start (D-48). After the re-plan, an item still waiting on a blocked one starts anyway, with the
    blocked item's gaps as stated assumptions, as D-47 did (D-93's fallback, Dec 14)."""
    while not self.stopped:
      if self._new_work_stop():
        return
      # A blocked dependency holds its item (Dec 14), so items waiting on it go to the one re-plan.
      item = self.memory.next_plan_item(lowest_first=True, blocked_holds=True)
      if item is None:
        waiting = [i for i in self.memory.plan_items() if i.kind in ("work", "fix")
                   and i.status in ("pending", "in progress")]
        if waiting and not self.replanned:
          await self._replan2()
          continue
        # D-93's fallback: after the re-plan, a blocked dependency no longer holds (its gaps go into the brief).
        item = self.memory.next_plan_item(lowest_first=True) if waiting else None
        if item is None:
          return
      await self._work_item2(item)

  async def _work_item2(self, item: PlanItem) -> None:
    """One item, with no call cap: done when its prompt's report is in and it changed what it writes; blocked by the
    model (or after it stopped without finishing); back to pending when money or time stopped it."""
    # 1. Started: in progress, and where it starts (for the done rule).
    self.memory.plan_update(item.item_id, {"status": "in progress", "step": self.calls + 1})
    self.layer.ctx.item_starts[item.item_id] = await item_start(self.memory, self.session, await self._spec(), item, True)

    # 2. Its stretch: the work prompt, and its brief.
    phase = "fix" if item.kind == "fix" else "work"
    state = self.budget.state(self.calls)
    brief = work2_brief(self.memory, self.memory.plan_item(item.item_id),
                        state.usd_left if state.usd_limit else None, state.minutes_left)
    stretch = Stretch(mode="work2", phase=phase, label=f"{phase} {item.item_id}: {item.text[:60]}", brief=brief,
                      max_calls=UNCAPPED, item_id=item.item_id)
    stretch.mark = await progress_mark(self.memory, self.session, self.output)   # the backstop counts from here
    reason = await self._stretch(stretch, [{"role": "user", "content": brief}],
                                 ContextBuilder(limit_tokens=self.settings.context_limit),
                                 lambda: not self._new_work_stop())

    # 3. How it ended.
    after = self.memory.plan_item(item.item_id)
    if after is None or after.status in ("done", "blocked"):
      return
    if reason in ("budget", "run limit"):
      self.memory.plan_update(item.item_id, {"status": "pending"})
      return
    self.memory.plan_update(item.item_id, {"status": "blocked", "note": f"stopped: {reason}"})

  async def _precedence_step2(self) -> None:
    """The precedence step (V6_PLAN2), between intake and the plan (Dec 13): the precedence prompt settles each
    document's standing; the plan step then sees it. Not a plan item."""
    self.pass_name = "precedence"
    brief = precedence2_brief(self.memory, self.session.instruction)
    stretch = Stretch(mode="precedence2", phase="precedence", label="precedence", brief=brief, max_calls=UNCAPPED)
    await self._stretch(stretch, [{"role": "user", "content": brief}],
                        ContextBuilder(limit_tokens=self.settings.context_limit), lambda: not self._new_work_stop())
    settled = self.memory.precedence_settled()
    await self._note("precedence: " + ("settled" if settled else "no document's standing was recorded"))

  async def _review2(self) -> Any:
    """The review, with the review prompt and no call cap: what it submitted, or None."""
    # 1. Its brief: the instruction, the spec, the plan, the requirements, code's evidence, the files.
    spec = await self._spec()
    report = await check(spec, self.session, self.memory)
    untraced = await untraced_numbers(spec, self.memory, self.session, self.settings.memory_dir)
    state = self.budget.state(self.calls)
    brief = review2_brief(self.memory, spec, report, untraced, fact_conflicts(self.memory.conn), await self._listing(),
                          state.usd_left if state.usd_limit else None, state.minutes_left)

    # 2. Its stretch, until submit_review (or money or time).
    self.layer.ctx.submitted_review = None
    self.round_number += 1
    stretch = Stretch(mode="review2", phase="review", label=f"review {self.round_number}", brief=brief,
                      max_calls=UNCAPPED)
    await self._stretch(stretch, [{"role": "user", "content": brief}],
                        ContextBuilder(limit_tokens=self.settings.context_limit), lambda: not self._new_work_stop(),
                        self.round_number)
    review = self.layer.ctx.submitted_review
    await self._note(f"review {self.round_number}: " + (f"{review.verdict}, {len(review.gaps)} gaps" if review
                                                         else "nothing submitted"))
    return review

  def _fix_items2(self, review: Any) -> int:
    """Each new gap as a fix item (F1, F2, ...); a gap that came back after its fix is an open item instead. Gives
    back how many fix items were added."""
    added = 0
    for gap in review.gaps:
      # 1. A gap is the same when its place, kind and work item are.
      key = "|".join(" ".join(str(v).lower().split()) for v in (gap.where, gap.kind, gap.work_item))
      if key in self.seen_gaps:
        self.open_gaps.append(f"- {gap.where}: {gap.problem} (came back after its fix)")
        continue
      self.seen_gaps.add(key)

      # 2. Its fix item: what correct looks like is its done_when; the evidence goes with the gap.
      self.fix_count += 1
      shared = gap.work_item.lower() in ("", "shared")
      self.memory.add_plan_item(f"F{self.fix_count}", {
          "text": gap.problem, "kind": "fix", "priority": 2, "work_item": "" if shared else gap.work_item,
          "outputs": [gap.where], "serves": [gap.where] + ([] if shared else [gap.work_item]), "criteria": [gap.fix],
          "round": self.round_number, "gap": f"{gap.kind}: {gap.problem} | evidence: {gap.evidence} | fix: {gap.fix}"})
      added += 1
    return added

  async def _replan2(self) -> None:
    """The one re-plan (D-48), with the re-plan prompt: the plan, what each item waits for, the blocked reasons."""
    self.replanned = True
    brief = replan2_brief(self.memory)
    stretch = Stretch(mode="replan2", phase="replan", label="re-plan", brief=brief, max_calls=self.settings.plan_calls)
    await self._stretch(stretch, [{"role": "user", "content": brief}],
                        ContextBuilder(limit_tokens=self.settings.context_limit), lambda: not self._new_work_stop())
    await self._log_plan("re-plan")

  async def _backstop(self, conversation: list[dict[str, Any]], stretch: Stretch) -> None:
    """After BACKSTOP_CALLS calls on an item with no new record and no change in the output folder, one message
    asking the model to mark it blocked and move on."""
    mark = await progress_mark(self.memory, self.session, self.output)
    stretch.still = stretch.still + 1 if mark == stretch.mark else 0
    stretch.mark = mark
    if stretch.still >= BACKSTOP_CALLS and not stretch.backstop_sent:
      stretch.backstop_sent = True
      self._remember(conversation, {"role": "user", "content": BACKSTOP.format(calls=BACKSTOP_CALLS)})

  def _short(self) -> bool:
    """Money or time is short: less than three calls' money, or ten minutes, left for new work."""
    state = self.budget.state(self.calls)
    return bool(state.usd_limit and state.usd_left < 3 * self.budget.call_usd(self.calls)) or state.minutes_left < 10

  # ------------------------------------------------------------------------------------------ pass 1
  async def _pass_one(self) -> None:
    """Pass 1, the draft (D-59): the plan's items to its ceiling, then the version kept and a review."""
    if self.stopped:
      return
    await self._log_budget("pass 1 start")
    worked = await self._work_pass("draft", 0)
    await self._log_budget("pass 1 end", overrun=self.overrun,
                           note=f"{worked} work calls; ended: {self._new_work_stop() or 'items done or ceiling'}")
    await self._keep_version(0)
    await self._log_plan("pass 1")
    if worked and not self.stopped and not self._new_work_stop():
      await self._review(0)

  async def _work_pass(self, pass_name: str, round_number: int, chosen: set[str] | None = None) -> int:
    """The items of one pass (pass 1's draft items, or a round's chosen items), one at a time, until none is ready or
    the budget stops new work; one re-plan when nothing can start (D-48). Gives back the work calls made."""
    self.pass_name = pass_name
    self.round_items = chosen
    before = self.work_calls
    while not self.stopped:
      # 1. The budget: new work may go on; past pass 1's ceiling, only drafts of undrafted work items (the overrun).
      reason = self._new_work_stop()
      if reason:
        self.ending = reason
        break
      only = chosen
      if pass_name == "draft" and self.budget.pass1_reached():
        self.overrun = True
        only = self._undrafted_items()
        if self.budget.pass1_reached(overrun=True) or not only:
          break

      # 2. The next ready item; when none is ready but some still wait, the one re-plan, then the run moves on.
      in_pass = "draft" if pass_name == "draft" else None
      item = self.memory.next_plan_item(in_pass, only)
      if item is None:
        waiting = [i for i in self.memory.plan_items() if i.kind in ("work", "fix")
                   and i.status in ("pending", "in progress") and (in_pass is None or i.pass_name == in_pass)
                   and (only is None or i.item_id in only)]
        if not waiting:
          break
        if self.replanned:
          self.nothing_can_start = True
          self.ending = "nothing can start"
          break
        await self._replan(waiting, round_number)
        continue

      # 3. Its stretch.
      await self._work_item(item, round_number, minimal=pass_name == "draft" and only is not None)
    return self.work_calls - before

  def _undrafted_items(self) -> set[str]:
    """Pass 1's draft items, not done, of work items no done draft covers yet."""
    work_items = self._work_items()
    drafts = [i for i in self.memory.plan_items() if i.pass_name == "draft" and drafted_work_item(i, work_items)]
    drafted = {drafted_work_item(i, work_items) for i in drafts if i.status == "done"}
    return {i.item_id for i in drafts if i.status in ("pending", "in progress")
            and drafted_work_item(i, work_items) not in drafted}

  def _work_items(self) -> list[str]:
    return [r[0] for r in self.memory.conn.execute(
        "SELECT DISTINCT work_item FROM records WHERE kind = 'work_item' AND current = 1 AND work_item != ''")]

  async def _work_item(self, item: PlanItem, round_number: int, minimal: bool = False) -> None:
    """One item's stretch, to its cap; then done, back to pending (the budget stopped it), or blocked (stopped at
    its cap or without finishing: D-47, nothing waits on it)."""
    # 1. Marked in progress, with its cap (an item given none gets the loop's item cap from here).
    cap = item.cap or item.calls_used + self.settings.item_calls
    self.memory.plan_update(item.item_id, {"status": "in progress", "step": self.calls + 1, "cap": cap})
    # Where it starts, for the done rule (D-57 as amended Dec 13: done means it changed what it serves).
    self.layer.ctx.item_starts[item.item_id] = await item_start(self.memory, self.session, await self._spec(), item, False)
    phase = "fix" if item.kind == "fix" else "work"
    pass_name = self.pass_name

    # 2. Its stretch: the item's brief and records, then its own calls: what its cap leaves, and never more than the
    #    item cap in one stretch (the model can change a cap with plan; the loop's item cap still holds).
    stretch = Stretch(mode="work", phase=phase, label=f"{phase} {item.item_id}: {item.text[:60]}",
                      brief=work_brief(self.memory, self.memory.plan_item(item.item_id), phase, cap,
                                       MINIMAL_DRAFT if minimal else ""),
                      max_calls=max(0, min(cap - item.calls_used, self.settings.item_calls)), item_id=item.item_id)
    reason = await self._stretch(stretch, [{"role": "user", "content": stretch.brief}],
                                 ContextBuilder(limit_tokens=self.settings.context_limit),
                                 lambda: self._may_work(pass_name), round_number)

    # 3. How it ended.
    if reason == "finished":
      self.memory.plan_update(item.item_id, {"status": "done", "note": "finish accepted: built and checked"})
      return
    after = self.memory.plan_item(item.item_id)
    if reason == "requirements raised" or (reason == "budget" and after.status not in ("done", "blocked")):
      self.memory.plan_update(item.item_id, {"status": "pending"})
      return
    if not self.stopped and after.status not in ("done", "blocked"):
      self.memory.plan_update(item.item_id, {"status": "blocked", "note": f"stopped: {reason}"})

  # ------------------------------------------------------------------------------------------ improvement rounds
  async def _rounds(self) -> None:
    """Rank the gaps, work the top few, write back, review; while money and time last, gaps remain, and rounds
    close gaps (D-59, D-60)."""
    quiet = 0
    while not self.stopped and not self.ending:
      # 1. The ranked gaps; none left ends the rounds.
      gaps = await self._gaps()
      if not gaps and not self.closing_review_done and self.budget.share_left(self.calls) > CLOSING_SHARE:
        self.closing_review_done = True
        await self._review(self.round_number, closing=True)
        gaps = await self._gaps()
      if not gaps:
        self.ending = "no gaps left"
        break

      # 2. The top few become this round's items, each capped; the ranking goes to the run log.
      self.round_number += 1
      chosen = gap_items(self.memory, gaps, self.round_number, self.settings.round_items, self.settings.item_calls)
      await self._log_budget("round start", round_number=self.round_number, gaps=gaps, chosen=chosen)

      # 3. Worked and written back; the version kept; progress counted.
      worked = await self._work_pass(f"round {self.round_number}", self.round_number, {i.item_id for i in chosen})
      closed = closed_gaps(gaps, self.memory, await self._code_gaps())
      await self._keep_version(self.round_number)
      await self._log_plan(f"round {self.round_number}")
      await self._note(f"round {self.round_number}: {len(chosen)} items, {worked} work calls, {closed} gaps closed")
      quiet = 0 if closed else quiet + 1
      if quiet >= self.settings.no_progress_rounds:
        self.ending = self.ending or "no progress"
        break

      # 4. A review, after a round that did work (D-49).
      if worked and not self.stopped and not self._new_work_stop():
        await self._review(self.round_number)

  async def _code_gaps(self) -> list[Gap]:
    """What code finds: blank parts, check's problems, untraced numbers (D-70), facts that disagree (D-71)."""
    spec = await self._spec()
    report = await check(spec, self.session, self.memory)
    untraced = await untraced_numbers(spec, self.memory, self.session, self.settings.memory_dir)
    stale = stale_calculations(self.memory.conn) if self.settings.compute else []
    return code_gaps(self.memory, spec, report, await blank_parts(spec, self.session), untraced,
                     fact_conflicts(self.memory.conn), stale)

  async def _gaps(self) -> list[Gap]:
    """The ranked gaps: code's, with the plan's unfinished and proposed items; items made for gaps now gone closed."""
    code = await self._code_gaps()
    close_gone(self.memory, code)
    return rank_gaps(self.memory, code)

  async def _review(self, round_number: int, closing: bool = False) -> None:
    """A fresh-context review of the output; its fix items are proposals ranked with code's gaps next round. closing:
    the review code runs when it finds no gaps early (D-72)."""
    # 1. What the review checks against, with code's ranked gaps.
    spec = await self._spec()
    report = await check(spec, self.session, self.memory)
    listing = await self._listing()
    spec_text = "\n".join(f"- {o.name} ({o.format})" for o in spec.outputs) + (
        "\n- final message" if spec.final_message_required else "")
    brief = review_brief(self.memory, deliverable_parts(spec), spec_text, report, listing, round_number,
                         await self._gaps(), closing)

    # 2. Its stretch.
    stretch = Stretch(mode="review", phase="review", label=f"review round {round_number}", brief=brief,
                      max_calls=self.settings.review_calls)
    before = len(self.memory.plan_items())
    await self._stretch(stretch, [{"role": "user", "content": brief}],
                        ContextBuilder(limit_tokens=self.settings.context_limit), lambda: not self._new_work_stop(),
                        round_number)
    await self._note(f"review round {round_number}: {len(self.memory.plan_items()) - before} fix items")

  async def _replan(self, waiting: list[PlanItem], round_number: int) -> None:
    """The one re-plan stretch (D-48): the plan step again, told why nothing can start."""
    self.replanned = True
    stretch = Stretch(mode="plan", phase="plan", label="re-plan", brief=replan_brief(self.memory, waiting),
                      max_calls=self.settings.plan_calls)
    await self._stretch(stretch, [{"role": "user", "content": stretch.brief}],
                        ContextBuilder(limit_tokens=self.settings.context_limit), lambda: not self._new_work_stop(),
                        round_number)
    await self._log_plan("re-plan")
    await self._note(f"re-plan: {len(waiting)} items could not start")

  # ------------------------------------------------------------------------------------------ final assembly
  async def _final_assembly(self) -> None:
    """F calls that only assemble (D-56); when they don't finish, code writes a report section from the records."""
    self.pass_name = "final assembly"
    await self._log_budget("final assembly", note=f"new work ended: {self.outcome}")
    finished = False
    if not self.stopped and not self.budget.final_stop():
      # 1. Its brief: the deliverable as it is, the results recorded, what was never done.
      spec = await self._spec()
      report = await check(spec, self.session, self.memory)
      blank = await blank_parts(spec, self.session)
      if self.settings.plan2:
        # The final-assembly prompt's brief: open gaps (came back, or fix items not done) and blocked items included.
        unfinished = [f"- {i.item_id}: {i.text[:160]} ({i.status})" for i in self.memory.plan_items()
                      if i.kind == "fix" and i.status != "done"]
        brief = final2_brief(self.memory, await self._listing(), report, blank,
                             await results_not_in(spec, self.memory, self.session), self.open_gaps + unfinished,
                             self.settings.final_calls)
      else:
        brief = final_brief(self.memory, self.settings.final_calls, await self._listing(), report, blank)

      # 2. Its stretch, in final mode (no plan changes; finish always accepted).
      stretch = Stretch(mode="final2" if self.settings.plan2 else "final", phase="final assembly",
                        label="final assembly", brief=brief, max_calls=self.settings.final_calls)
      reason = await self._stretch(stretch, [{"role": "user", "content": brief}],
                                   ContextBuilder(limit_tokens=self.settings.context_limit),
                                   lambda: not self.budget.final_stop(), self.round_number)
      finished = reason == "finished"

    # 3. The code fallback: the report section, then finish called by code, with the stretch's last words and the
    #    section as the final message (D-73).
    if not finished:
      result = await write_fallback_section(await self._spec(), self.memory, self.session)
      message = "\n\n".join(t for t in (self.last_text.strip(), result.section) if t)
      self.layer.set_stretch("final2" if self.settings.plan2 else "final", self.round_number, self.pass_name)
      done = await self.layer.call("finish", {"final_message": message}, self.calls, "code")
      self.final_message = done.final_message or message
      await self._log_budget("fallback", note=f"section written to {result.file or 'the final message'}; finish "
                             f"called by code" + (f"; {result.note}" if result.note else ""))
      await self._note(f"final assembly did not finish: code wrote a report section ({result.file or 'final message'}) "
                       "and called finish")

  # ------------------------------------------------------------------------------------------ one stretch
  async def _stretch(self, stretch: Stretch, conversation: list[dict[str, Any]], builder: ContextBuilder,
                     budget_left: Any, round_number: int = 0) -> str:
    """Calls until the stretch ends; gives back why it ended."""
    self.layer.set_stretch(stretch.mode, round_number, self.pass_name)
    self.now = {"stretch": stretch.label, "round": round_number, "pass": self.pass_name, "phase": stretch.phase,
                "item": stretch.item_id}
    self.last_text = ""
    calls, nudges = 0, 0
    while True:
      # 1. A call that got no answer, the stretch's cap, and its budget.
      if self.stopped:
        return "run limit"
      if calls >= stretch.max_calls:
        return "call cap"
      if not budget_left():
        return "budget"

      # 2. One call, counted against the item.
      reply, call_id = await self._call(conversation, builder, stretch)
      calls += 1
      if stretch.item_id:
        item = self.memory.plan_item(stretch.item_id)
        self.memory.plan_update(stretch.item_id, {"calls_used": item.calls_used + 1})
      if reply is None:
        return "run limit"
      self._remember(conversation, reply.message)
      builder.observe(reply.input_tokens)
      self.last_text = reply.text or self.last_text
      if stretch.mode in ("work", "work2"):
        self.work_calls += 1

      # 3. No tool calls: the plan step and the review are done; work gets a nudge, at most three in a row.
      if not reply.tool_calls:
        if stretch.mode in ("plan", "plan2", "review", "precedence2", "replan2"):
          return "answered"
        nudges += 1
        if nudges >= MAX_NUDGES:
          return "the model stopped without finishing the item"
        nudge = {"work2": NUDGE2, "review2": REVIEW_NUDGE}.get(stretch.mode, NUDGE)
        self._remember(conversation, {"role": "user", "content": nudge})
        continue
      nudges = 0

      # 4. Its tool calls, then a checkpoint; finish, or the item done or blocked, ends the stretch.
      if await self._run_tools(conversation, reply, call_id):
        return "finished"
      if stretch.mode == "work2":
        await self._backstop(conversation, stretch)
      if stretch.mode == "review2" and not stretch.told_short and self._short():
        stretch.told_short = True
        self._remember(conversation, {"role": "user", "content": REVIEW_SHORT})
      if stretch.mode == "work" and self._raise_requirements(conversation, stretch):
        return "requirements raised"
      self.memory.save_checkpoint({"calls": self.calls, "stretch": stretch.label, "messages": "messages.jsonl"})
      if stretch.item_id:
        item = self.memory.plan_item(stretch.item_id)
        if item is None or item.status in ("done", "blocked"):
          return f"item {item.status if item else 'removed'}"

  def _raise_requirements(self, conversation: list[dict[str, Any]], stretch: Stretch) -> bool:
    """After REQUIREMENTS_AFTER work calls with no requirement recorded: the nudge, and the requirements item at the
    top of the plan. True when the stretch must end so that item runs next."""
    # 1. Acted on once, when the work calls (counted in _stretch) reach the mark with none recorded.
    recorded = self.memory.conn.execute("SELECT COUNT(*) FROM records WHERE kind = 'requirement' AND current = 1")
    if self.requirements_raised or self.work_calls < REQUIREMENTS_AFTER or recorded.fetchone()[0]:
      return False
    self.requirements_raised = True

    # 2. The item that records the requirements, or a new one in this pass, at the top.
    item = next((i for i in self.memory.plan_items() if i.kind in ("work", "fix") and i.status != "done"
                 and any("requirement" in str(o).lower() for o in i.outputs)), None)
    if item is None:
      item = self.memory.plan(PlanChange("add", fields={**REQUIREMENTS_ITEM, "pass_name": self.pass_name,
                                                        "cap": self.settings.item_calls}))
    self.memory.plan_update(item.item_id, {"priority": REQUIREMENTS_PRIORITY, "pass_name": self.pass_name,
                                           "status": "pending" if item.item_id != stretch.item_id else "in progress"})
    if self.round_items is not None:
      self.round_items.add(item.item_id)          # in a round, it runs among the round's items

    # 3. The model is told; another item's stretch ends so the requirements item runs next.
    self._remember(conversation, {"role": "user", "content": REQUIREMENTS_NUDGE.format(calls=self.work_calls,
                                                                                      item=item.item_id)})
    return item.item_id != stretch.item_id

  # ------------------------------------------------------------------------------------------ budgets
  def _new_work_stop(self) -> str:
    """Why new work must stop now (time limit, cost limit), or "" (loop/budget.py)."""
    return self.budget.new_work_stop(self.calls)

  def _may_work(self, pass_name: str) -> bool:
    """New work may go on, and in pass 1 its ceiling (with the overrun, once in it) is not spent."""
    if self._new_work_stop():
      return False
    return pass_name != "draft" or not self.budget.pass1_reached(overrun=self.overrun)

  def _plan_budget_left(self) -> bool:
    limit = self.models.settings.usd_limit
    if self._new_work_stop():
      return False
    return not limit or self.models.dollars_spent() < limit * self.settings.plan_share

  async def _log_budget(self, event: str, round_number: int = 0, gaps: list[Gap] | None = None,
                        chosen: list[PlanItem] | None = None, overrun: bool = False, note: str = "",
                        limits: dict[str, Any] | None = None) -> None:
    """One budget record in the run log: where the money and time stand, and for a round its gaps and items."""
    state = self.budget.state(self.calls)
    await self.run_log.budget(log.BudgetRecord(
        event=event, calls=self.calls, usd_used=state.usd_spent, usd_left=state.usd_left,
        minutes_used=state.minutes_used, minutes_left=state.minutes_left,
        pass1_ceiling_usd=round(self.budget.pass1_ceiling_usd(), 4), round=round_number, limits=limits or {},
        overrun=overrun, note=note,
        gaps=[{"kind": g.kind, "item_id": g.item_id, "work_item": g.work_item, "why": g.why} for g in gaps or []],
        chosen=[{"item_id": i.item_id, "cap": i.cap, "gap": i.gap} for i in chosen or []]))

  # ------------------------------------------------------------------------------------------ one call
  async def _call(self, conversation: list[dict[str, Any]], builder: ContextBuilder, stretch: Stretch) -> tuple[Any, str]:
    """Builds the request, logs the build, calls the model; None when the call gave no answer (a limit or error)."""
    # 1. The request, with the current state and summary last; state.json shows the budget (D-58): the item's cap
    #    and calls left, the pass, and what is left of pass 1, the money and the time.
    state = self.budget.state(self.calls)
    item = self.memory.plan_item(stretch.item_id) if stretch.item_id else None
    left = max(0, item.cap - item.calls_used) if item else 0
    views = self.memory.write_views({**dataclasses.asdict(state), "pass": self.pass_name,
                                     "item": {"id": item.item_id, "cap": item.cap, "calls_left": left} if item else {},
                                     "now": self.now})
    with open(views.state_path, encoding="utf8") as f:
      state_text = f.read()
    with open(views.summary_path, encoding="utf8") as f:
      summary = f.read()
    opening = self.openings["work" if stretch.mode in ("work", "final") else stretch.mode]
    built = builder.build(opening, conversation, state_text, summary)
    call_id = str(uuid.uuid4())
    await self.run_log.context_build(log.ContextBuild(
        call_id=call_id, size_tokens=built.size_tokens, limit_tokens=self.settings.context_limit,
        cuts=[log.ContextCut(kind=c.kind, target=c.target, chars=c.chars, reason=c.reason) for c in built.cuts]))

    # 2. The call (the same thinking level on every call).
    self.calls += 1
    reply = await self.models.call(ModelRequest(built.instructions, built.messages, stretch.label, stretch.phase,
                                                self.settings.level, built.tools, call_id=call_id,
                                                plan_item=stretch.item_id, round=self.now.get("round", 0),
                                                pass_name=self.pass_name, item_calls_left=left,
                                                pass1_usd_left=state.pass1_usd_left, usd_left=state.usd_left,
                                                minutes_left=state.minutes_left))
    if not reply.ok:
      self.stopped = True
      self.outcome = OUTCOMES.get(reply.no_answer, f"error: {reply.no_answer}")
      return None, call_id
    return reply, call_id


  async def _run_tools(self, conversation: list[dict[str, Any]], reply: Any, call_id: str) -> bool:
    """Runs each tool call; logs each to the run log; True when finish was accepted."""
    finished = False
    for tool_call in reply.tool_calls:
      started = time.monotonic()
      if tool_call.error:   # the arguments could not be read: the tool is not run
        result_text, status, full, artifact = f"error: {tool_call.error}; send the call again", "error", 0, ""
        result = None
      else:
        result = await self.layer.call(tool_call.name, tool_call.args, self.calls, call_id)
        result_text, status, full, artifact = result.preview, result.status, result.full_chars, result.artifact_path
      message = {"role": "tool", "tool_call_id": tool_call.id, "content": result_text}
      self._remember(conversation, message)
      await self.run_log.tool_call(log.ToolCall(call_id=call_id, tool_call_id=tool_call.id, tool=tool_call.name,
                                                outcome=status, result_chars=full, returned_chars=len(result_text),
                                                artifact_path=artifact, duration_s=round(time.monotonic() - started, 2),
                                                inputs=tool_call.args), returned_message=message)
      if result is not None and result.finished:
        finished = True
        self.final_message = result.final_message or self.final_message
    await self._log_solves(call_id)
    await self._register_if_changed()
    await self._findings_if_changed()
    if self.settings.compute:
      await self._rerun_stale()
    if self.layer.ctx.mode in ("work", "work2"):
      await self._resolve_cited_names()
    return finished

  async def _resolve_cited_names(self) -> None:
    """New cited names mapped to task files by the model in one call, stored as reference records (PRD-11 item 13)."""
    # 1. The names no reference resolves yet, and not sent before.
    names = [(n, c) for n, c in resolve.pending_names(self.memory) if resolve.same(n) not in self.names_sent]
    names = names[:resolve.MAX_NAMES]
    if not names or self.stopped:
      return
    self.names_sent |= {resolve.same(n) for n, _ in names}

    # 2. One call, with no tools; the answer checked and stored.
    if self._new_work_stop():
      return
    self.calls += 1
    reply = await self.models.call(ModelRequest(
        resolve.INSTRUCTIONS, [{"role": "user", "content": resolve.request_text(names, resolve.file_list(self.memory))}],
        f"resolve {len(names)} cited names", "resolve", self.settings.level, [], call_id=str(uuid.uuid4()),
        round=self.now.get("round", 0), pass_name=self.pass_name))
    if not reply.ok:
      self.stopped = True
      self.outcome = OUTCOMES.get(reply.no_answer, f"error: {reply.no_answer}")
      return
    provided, missing = resolve.store_answers(self.memory, names, resolve.read_answer(reply.text))
    await self._note(f"cited names resolved: {provided} to task files, {missing} not provided")

  async def _register_if_changed(self) -> None:
    """The register rewritten from the records when the requirements changed since it was last written."""
    latest = self.memory.conn.execute("SELECT COALESCE(MAX(row), 0) FROM records WHERE kind = 'requirement'").fetchone()[0]
    if latest == self.requirements_seen:
      return
    self.requirements_seen = latest
    result = await write_register(await self._spec(), self.memory, self.session)
    if result.file:
      await self._note(f"register: {result.rows} rows written to {result.file}, {result.left_out} left out"
                       + (f"; {result.note}" if result.note else ""))

  async def _log_solves(self, call_id: str) -> None:
    """The solve calls of this model call written to the run log, with their stretch (PRD-9's solve record)."""
    for record in self.layer.ctx.solve_records:
      record.call_id, record.step_kind = call_id, self.now.get("phase", "")
      record.plan_item, record.round = self.now.get("item", ""), self.now.get("round", 0)
      await self.run_log.solve(record)
    self.layer.ctx.solve_records.clear()

  async def _rerun_stale(self) -> None:
    """Stale solve results re-run by code with their inputs as they are now (PRD-10 requirement 3), once per change;
    one that fails, or a script's own calculation, stays stale and is ranked as a gap."""
    for stale in stale_calculations(self.memory.conn):
      key = (stale.calculation_id, stale.inputs_row)
      if not stale.script.startswith("solve:") or key in self.reruns_tried:
        continue
      self.reruns_tried.add(key)
      result = await rerun_solve(self.memory, self.session, self.settings.memory_dir, self.session.workdir,
                                 self.settings, stale.script.split(":", 1)[1])
      await self._note(f"re-ran {stale.calculation_id} after {', '.join(stale.changed)} changed: {result.status}")

  async def _findings_if_changed(self) -> None:
    """The findings list rewritten from the records when the findings changed since it was last written (D-52)."""
    latest = self.memory.conn.execute("SELECT COALESCE(MAX(row), 0) FROM records WHERE kind = 'finding'").fetchone()[0]
    if latest == self.findings_seen:
      return
    self.findings_seen = latest
    result = await write_findings(await self._spec(), self.memory, self.session)
    if result.file:
      await self._note(f"findings: {result.rows} rows written to {result.file}" + (f"; {result.note}" if result.note
                                                                                  else ""))

  def _remember(self, conversation: list[dict[str, Any]], message: dict[str, Any]) -> None:
    """Adds a message to the stretch's conversation and to messages.jsonl in memory's folder."""
    message = {**message, "role": message.get("role", "assistant")}
    conversation.append(message)
    with open(os.path.join(self.settings.memory_dir, "messages.jsonl"), "a", encoding="utf8") as f:
      f.write(json.dumps(message, default=str) + "\n")


  async def _log_plan(self, event: str, report: Any = None) -> None:
    """One plan record in the run log: the check's result, the counts, and (dev runs) the approach and items."""
    if report is None:   # with V6_PLAN2, its own check (the old one asks for caps and passes it doesn't have)
      report = (check_plan2(self.memory, self.output) if self.settings.plan2 else
                check_plan(self.memory, await self._spec(), self.budget.pass1_calls(), self.settings.item_calls))
    items = self.memory.plan_items()
    counts: dict[str, int] = {}
    for item in items:
      counts[f"{item.kind} {item.status}"] = counts.get(f"{item.kind} {item.status}", 0) + 1
    approach = " / ".join(i.text for i in items if i.kind == "plan")
    await self.run_log.plan(log.PlanRecord(event=event, check_passed=report.ok, problem_count=len(report.problems),
                                           counts=counts, problems=list(report.problems), approach=approach,
                                           items=[dataclasses.asdict(i) for i in items if i.kind != "plan"]))


  # ------------------------------------------------------------------------------------------ versions
  def _versions_dir(self) -> str:
    return f"{self.settings.task_mem_dir.rstrip('/')}/versions"

  async def _keep_version(self, round_number: int) -> None:
    """The output folder kept after pass 1 (round 0) and each round, with its failed checks."""
    self.versions.append(await save_version(self.session, self.output, self._versions_dir(), round_number,
                                            await self._failed_checks()))

  async def _failed_checks(self) -> int:
    """Deliverable problems plus failed hard requirements, as the output stands now."""
    report = await check(await self._spec(), self.session, self.memory)
    failed = self.memory.conn.execute("SELECT COUNT(*) FROM records WHERE kind = 'requirement' AND current = 1 AND "
                                      "status = 'failed' AND json_extract(fields, '$.hard') = 1").fetchone()[0]
    return len(report.problems) + failed

  async def _hand_in_best(self) -> None:
    """When a cap or limit ended the rounds: the kept version with the fewest failed checks back in the output
    folder, if it beats what is there now."""
    best = best_version(self.versions)
    current = self.versions[-1] if self.versions else None
    if best is not None and current is not None and best.failed < current.failed:
      await restore_version(self.session, best, self.output)
      await self._note(f"handed in round {best.round}'s version ({best.failed} failed checks, against "
                       f"{current.failed})")


  # ------------------------------------------------------------------------------------------ the end
  async def _spec(self) -> Any:
    return await load_spec(self.memory, self.session, self.settings.memory_dir)

  async def _listing(self) -> str:
    """The output folder's files, as ls shows them."""
    listing = await self.session.exec(f"cd {shlex.quote(self.output)} 2>/dev/null && "
                                      "find . -maxdepth 2 -type f -exec ls -l {} +")
    return (listing.get("output") or "(no output files)")[:4000]

  async def _hand_in(self) -> None:
    """The register and findings from the records, the workbooks' formula values saved, zips rebuilt, the deliverables
    checked, the final message set."""
    spec = await self._spec()
    written = await write_register(spec, self.memory, self.session)
    if written.file:
      await self._note(f"hand-in register: {written.rows} rows, {written.left_out} left out"
                       + (f"; {written.note}" if written.note else ""))
    findings = await write_findings(spec, self.memory, self.session)
    if findings.file:
      await self._note(f"hand-in findings: {findings.rows} rows" + (f"; {findings.note}" if findings.note else ""))
    # Every workbook's formula values saved, formulas kept live, before the zips are rebuilt (run18 fix 2).
    values = await save_formula_values(spec, self.session)
    await self._note("hand-in formula values: " + ("; ".join(values) or "no workbook"))
    packed = await package(spec, self.session)
    report = await check(spec, self.session, self.memory)
    problems = "; ".join(f"{p.output}: {p.kind}" for p in report.problems[:10]) or "none"
    await self._note(f"hand-in: {len(packed)} zips rebuilt, {len(report.checked)} outputs checked, problems: {problems}")
    if not self.final_message:
      statuses = ", ".join(f"{d.name} ({d.status})" for d in self.memory.deliverables()) or "none recorded"
      self.final_message = f"The run ended ({self.outcome}). Deliverables: {statuses}."
    self.session.final_message = self.final_message

  async def _end(self) -> None:
    """The plan's last record, the run log's end, and the dev-run copies, whatever happened; each step on its own,
    so one failing (the task container gone) does not skip the others."""
    async def guarded(name: str, step: Any) -> None:
      # A cancel arriving during the end steps (asyncio's CancelledError is not an Exception) doesn't skip the rest.
      try:
        await step()
      except (Exception, asyncio.CancelledError) as exc:  # pylint: disable=broad-except
        await self._note(f"v6 end, {name}: {type(exc).__name__}: {exc}")

    async def views_and_memory() -> None:
      self.memory.write_views({"calls": self.calls, "outcome": self.outcome})
      await copy_memory(self.run_log, self.memory)

    if self.memory is not None:
      await guarded("plan record", lambda: self._log_plan("run end"))
    await guarded("run end", lambda: self.run_log.end(log.RunEnd(
        time=now(), outcome=self.outcome, calls=0, input_tokens=0, cached_tokens=0, output_tokens=0,
        thinking_tokens=0, cost_usd=0.0)))
    if self.memory is not None:
      await guarded("memory copy", views_and_memory)
      await guarded("working folder copy", lambda: copy_work(self.run_log, self.session, self.settings.task_mem_dir))
    if not self.final_message:
      self.final_message = f"The run ended ({self.outcome})."

  async def _note(self, text: str) -> None:
    try:
      await self.session.log(text)
    except Exception:  # pylint: disable=broad-except
      pass
