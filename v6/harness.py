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

"""Harness v6: one model in one loop, working through code and records (the v6 single-loop design, corrected 3 Dec:
plan, work item by item, review, fix rounds).

  1. Start: the run log, working memory, intake of every task file (no model calls), the file overview, the seeded
     first plan item (settle document precedence), the scripts' helper in the task container, the tools.
  2. Plan step: the model records the deliverable spec, the work items, the approach and an item-level plan; code
     checks the plan's shape and sends it back once with the reasons if it fails.
  3. Work: one plan item at a time, each in its own stretch of calls (the fixed opening, the item's brief with the
     records it needs, its own recent steps, then state and summary).
  4. Review: a fresh stretch holds the output against the recorded criteria, requirements and the check; each
     problem becomes a fix item at the top of the plan. 5. Fix rounds: work and review again, up to the round cap.
  6. Hand in: the best version kept when a cap stopped the rounds; zips rebuilt, deliverables checked, final message.

Decisions:
  - Every way out (review passed, a cap, a limit, an error) goes through the same end: the run log's end record, the
    dev-run copy of memory next to the log, and a return to the serve layer, which sends "done". solve never raises.
  - Each stretch has its own conversation and its own context builder; nothing from one stretch's conversation goes
    into another: what later stretches need is in the records (and in messages.jsonl for the record).
  - Rounds: after each review, every item not done (pending, blocked or in progress) goes into the next round as a
    fix item, so a blocked item gets a fresh stretch (D-32). The run ends when every item is done and the review adds
    nothing, or when the work budget or a run-wide limit runs out; there is no cap on rounds.
  - Budgets: the plan step has a few calls and about 8% of the cost limit; the first pass of work stops with 20% of
    the calls and the cost kept back; fix work stops one review's calls before the call limit and with 10% of the
    cost kept back; reviews use what is left. A work item has 15 calls at most, then it is blocked with the reason.
  - A stretch ends: the plan step and the review when the model answers without a tool call (or the review calls
    finish); a work item when it is marked done or blocked, when finish is accepted (the work goes to review), at
    its cap, or after three answers without a tool call.
  - "Best version": each round's output folder is kept in the task's container with its failed checks; when a cap
    ends the rounds, the one with the fewest is handed in.
  - One set of instructions per step kind (plan, work, review; fix items use work's), each fixed for every call of
    its kind; the step's brief carries what varies (which item of how many, the plan as a checklist, the round).
  - The plan step is given the task's instruction labelled as such, every document's headings, the templates'
    sheets and headers and every record kind's fields, so it plans without reading; a plan sent back always gets its
    few calls; once the plan passes, code builds the deliverable's skeleton (scaffold).
  - The outcome says what happened: "finished" only when the last review adds nothing and no item is pending and
    the check passes; otherwise "work budget used" (no budget for another round), "work left after review" (nothing
    left to work on but the check still fails) or the limit that stopped it, and the best version is handed in.
  - The plan is written to the run log after the plan step, after a send-back, after each round and at the end.
  - Cited names are resolved by the model in one call per batch of new names (loop/resolve.py), after any work call
    that records requirements citing names not resolved yet; the answers are reference records (PRD-11 item 13).
  - The register is written by code from the requirement records (deliverables/register.py): after any call whose
    tools changed the requirements, and again at hand-in before the zips are rebuilt. The model's scripts do not
    write it.
  - Records enforced: after 8 work calls with no requirement recorded (the $2 run recorded none in 34 calls), the
    model is told, and the item that records the requirements (or a new one) goes to the top of the plan, above
    fix items; if another item was being worked on, its stretch ends and it goes back to pending. Once per run.
"""

from __future__ import annotations

import dataclasses
import json
import os
import shlex
import time
import uuid
from typing import Any

from .context.builder import ContextBuilder
from .context.entities import FixedOpening
from .deliverables.check import check
from .deliverables.package import package
from .deliverables.register import write_register
from .deliverables.scaffold import scaffold
from .deliverables.spec import load_spec
from .entities import LoopSettings, ModelRequest, NoAnswer
from .instructions import instructions
from .intake.entities import IntakeSettings
from .intake.intake import run_intake
from .intake.overview import make_overview, templates_text
from .intake.packages import list_packages
from .intake.task_folder import task_folder
from .loop.briefs import plan_brief, plan_sent_back, review_brief, work_brief
from .loop.entities import Stretch, Version
from .loop.plan_check import check_plan, deliverable_parts
from .loop import resolve
from .loop.versions import best_version, restore_version, save_version
from .memory.bridges import install_helper
from .memory.entities import PlanChange
from .memory.memory import Memory
from .memory.precedence_plan import seed_precedence_item
from .memory.record_fields import RECORD_FIELDS
from .models import Models
from .runlog import entities as log
from .runlog.memory_copy import copy_memory
from .runlog.work_copy import copy_work
from .runlog.writer import RunLog, now
from .tools.layer import ToolLayer, openai_tools

V6 = os.path.dirname(os.path.abspath(__file__))
CONTENT_SWITCH = os.path.join(V6, "dev_trace.json")   # git-ignored: only a dev entry copy has it
MAX_NUDGES = 3
SEND_BACK_CALLS = 3   # the calls the plan step gets to fix its plan after the check sends it back
NUDGE = "Continue with the tools on this item. When its criteria are met, update it to done with plan."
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
LAST_CHANCE = ("A limit has stopped the work. No deliverable exists yet: build the deliverables now from what is on "
               "disk (one run of your build script, or write them directly), then call finish.")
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
    self.calls = 0
    self.stopped = False         # a run-wide limit (calls, cost, time) stopped the work
    self.outcome = "error: did not start"
    self.final_message = ""
    self.versions: list[Version] = []
    self.now: dict[str, Any] = {}   # the current stretch, shown in state.json
    self.work_calls = 0          # calls in work and fix stretches so far
    self.requirements_seen = 0   # the last requirement version the register was written from
    self.names_sent: set[str] = set()   # cited names already sent to the model to resolve (once each)
    self.requirements_raised = False

  async def go(self) -> str:
    """Start, plan, work and review in rounds, hand in; the same end on every way out."""
    try:
      await self._start()
      await self._plan_step()
      await self._rounds()
      await self._last_chance()
      await self._hand_in()
    except Exception as exc:  # pylint: disable=broad-except
      self.outcome = f"error: {type(exc).__name__}: {str(exc)[:300]}"
      await self._note(f"v6 stopped by an error: {self.outcome}")
    finally:
      await self._end()
    return self.final_message

  # ------------------------------------------------------------------------------------------ start
  async def _start(self) -> None:
    session, settings = self.session, self.settings
    # 1. The run log and the model layer (which logs every call to it).
    self.models = Models(session, run_log=self.run_log)
    await self.run_log.start(log.RunStart(time=now(), task="", harness="v6", model=self.models.settings.model,
                                          settings={"level": settings.level, "max_calls": settings.max_calls,
                                                    "context_limit": settings.context_limit,
                                                    "usd_limit": self.models.settings.usd_limit,
                                                    "prices": vars(self.models.settings.prices),
                                                    "plan_calls": settings.plan_calls,
                                                    "item_calls": settings.item_calls,
                                                    "review_calls": settings.review_calls,
                                                    "reserve_share": settings.reserve_share},
                                          limits=getattr(session, "limits", {}) or {}))

    # 2. Memory, filled by intake (no model calls), and the seeded first plan item.
    self.memory = Memory.open(settings.memory_dir)
    report = await run_intake(session, self.memory, session.workdir, IntakeSettings(time_limit_sec=settings.intake_sec))
    await self._note(f"intake: {report.files_listed} files, {report.files_extracted} extracted, "
                     f"{len(report.failures)} not read, {report.seconds:.0f} s")
    self.precedence_item = seed_precedence_item(self.memory)

    # 3. The scripts' helper in the task container, and the tools (app tools are not built yet).
    await install_helper(session, root=settings.task_mem_dir)
    folder = task_folder(self.memory, session.workdir)   # the working folder, or the subfolder holding the files
    self.output = f"{folder}/output"
    self.layer = ToolLayer(session, self.memory, settings.memory_dir, session.workdir, [self.output],
                           agent_mem_root=settings.task_mem_dir, task_folder=folder)
    if getattr(session, "mcp_servers", None):
      await self._note("this task offers app tools; they are not available in this build")

    # 4. The fixed opening of every request, one per step kind (its own instructions; the rest the same).
    overview = make_overview(self.memory, settings.overview_tokens)
    packages = await list_packages(session)
    self.openings = {kind: FixedOpening(instructions=instructions(kind, settings.task_mem_dir),
                                        task_instruction=session.instruction, file_overview=overview,
                                        memory_schema=f"{self.memory.schema_text()}\n\n{RECORD_FIELDS}",
                                        tools=openai_tools(self.layer.list_tools()), task_packages=packages)
                     for kind in ("plan", "work", "review")}

  # ------------------------------------------------------------------------------------------ plan step
  async def _plan_step(self) -> None:
    """The plan, checked by code; sent back once with the reasons; work then starts with the plan as it stands."""
    # 1. The plan step's stretch, within its calls and its share of the cost.
    item = self.precedence_item
    stretch = Stretch(mode="plan", phase="plan", label="plan step", max_calls=self.settings.plan_calls,
                      brief=plan_brief(f"{item.item_id} ({item.text[:60]}...)", templates_text(self.memory)))
    conversation = [{"role": "user", "content": stretch.brief}]
    builder = ContextBuilder(limit_tokens=self.settings.context_limit)
    await self._stretch(stretch, conversation, builder, self._plan_budget_left)
    if self.stopped:
      return

    # 2. The check; once sent back with the reasons if it fails. The send-back always gets its few calls, even when
    #    the plan's share of the budget is spent (on Dec 2 it had none left).
    report = check_plan(self.memory, await load_spec(self.memory, self.session, self.settings.memory_dir))
    await self._note(f"plan check: {len(report.problems)} problems")
    await self._log_plan("plan step", report)
    if not report.ok:
      self._remember(conversation, {"role": "user", "content": plan_sent_back(report)})
      stretch.max_calls = SEND_BACK_CALLS
      await self._stretch(stretch, conversation, builder, lambda: True)
      report = check_plan(self.memory, await load_spec(self.memory, self.session, self.settings.memory_dir))
      await self._note(f"plan check after the send-back: {len(report.problems)} problems")
      await self._log_plan("send-back", report)

    # 3. The approach is settled; once the plan passes, code builds the deliverable's skeleton; work starts.
    for approach in [i for i in self.memory.plan_items() if i.kind == "plan" and i.status != "done"]:
      self.memory.plan_update(approach.item_id, {"status": "done"})
    if report.ok and not self.stopped:
      built = await scaffold(await load_spec(self.memory, self.session, self.settings.memory_dir), self.session,
                             self.memory)
      await self._note(f"scaffold: {len(built.written)} written, {len(built.left)} left")

  # ------------------------------------------------------------------------------------------ work and review
  async def _rounds(self) -> None:
    """Work, keep the version, review; again while there is work and budget for it (D-32: the review can't end the
    run while items are pending, blocked or in progress)."""
    round_number = 0
    while True:
      # 1. The round's work, then its version kept.
      await self._work(round_number)
      self.versions.append(await save_version(self.session, self.output, self._versions_dir(), round_number,
                                              await self._failed_checks()))
      await self._log_plan(f"round {round_number}")
      if self.stopped:
        break

      # 2. The review; then every item not done goes into the next round as a fix item.
      added = await self._review(round_number)
      if self.stopped:
        break
      carried = self._carry_over(round_number + 1)

      # 3. Nothing added and nothing left: handed in as it is (finished when the check passes).
      if added == 0 and carried == 0:
        if await self._failed_checks() == 0:
          self.outcome = "finished"
          return
        self.outcome = "work left after review"
        break

      # 4. Another round, while the work budget lasts.
      round_number += 1
      if not self._work_budget_left(round_number):
        self.outcome = "work budget used"
        break

    # 5. A limit or the budget ended the rounds: the best version kept is what gets handed in.
    await self._hand_in_best()

  def _carry_over(self, next_round: int) -> int:
    """Every work or fix item pending, blocked or in progress becomes a fix item of the next round, pending, so a
    blocked item gets a fresh stretch, but only once: an item blocked in two rounds stays blocked (PRD-11 item 15;
    on Dec 10 one stuck item was carried through 58 rounds). Gives back how many were carried."""
    carried = 0
    for item in self.memory.plan_items():
      if item.kind not in ("work", "fix") or item.status not in ("pending", "blocked", "in progress"):
        continue
      if item.status == "blocked" and item.carried >= 1:
        continue
      changes = {"kind": "fix", "status": "pending", "round": next_round}
      if item.status == "blocked":
        changes["carried"] = item.carried + 1
      self.memory.plan_update(item.item_id, changes)
      carried += 1
    return carried

  async def _work(self, round_number: int) -> None:
    """One plan item at a time, each in its own stretch, until none is ready, finish is accepted, or the budget for
    this round's work is used."""
    def budget_left() -> bool:
      return self._work_budget_left(round_number)
    while not self.stopped and budget_left():
      # 1. The next ready item, marked in progress.
      item = self.memory.next_plan_item()
      if item is None:
        return
      self.memory.plan_update(item.item_id, {"status": "in progress", "step": self.calls + 1})
      phase = "fix" if item.kind == "fix" else "work"

      # 2. Its stretch: the item's brief and records, then its own calls.
      stretch = Stretch(mode="work", phase=phase, label=f"{phase} {item.item_id}: {item.text[:60]}",
                        brief=work_brief(self.memory, item, phase), max_calls=self.settings.item_calls,
                        item_id=item.item_id)
      reason = await self._stretch(stretch, [{"role": "user", "content": stretch.brief}],
                                   ContextBuilder(limit_tokens=self.settings.context_limit), budget_left,
                                   round_number)

      # 3. Finish accepted (the deliverable is built and its check is clean): the item is done and the work goes to
      #    review. An item its stretch left unfinished otherwise is blocked with the reason (unless a run-wide limit
      #    stopped it), so the queue moves on.
      if reason == "finished":
        self.memory.plan_update(item.item_id, {"status": "done", "note": "finish accepted: built and checked"})
        return
      if reason == "requirements raised":
        self.memory.plan_update(item.item_id, {"status": "pending"})
        continue
      after = self.memory.plan_item(item.item_id)
      if after and after.status not in ("done", "blocked") and not self.stopped:
        self.memory.plan_update(item.item_id, {"status": "blocked", "note": f"stretch ended: {reason}"})

  async def _review(self, round_number: int) -> int:
    """A fresh-context review of the output; gives back the number of fix items it added."""
    # 1. What the review checks against.
    spec = await load_spec(self.memory, self.session, self.settings.memory_dir)
    report = await check(spec, self.session, self.memory)
    listing = await self.session.exec(f"cd {shlex.quote(self.output)} 2>/dev/null && "
                                      "find . -maxdepth 2 -type f -exec ls -l {} +")
    spec_text = "\n".join(f"- {o.name} ({o.format})" for o in spec.outputs) + (
        "\n- final message" if spec.final_message_required else "")
    brief = review_brief(self.memory, deliverable_parts(spec), spec_text, report,
                         (listing.get("output") or "(no output files)")[:4000], round_number)

    # 2. Its stretch, then the fix items it added.
    before = self._fix_items(round_number + 1)
    stretch = Stretch(mode="review", phase="review", label=f"review round {round_number}", brief=brief,
                      max_calls=self.settings.review_calls)
    await self._stretch(stretch, [{"role": "user", "content": brief}],
                        ContextBuilder(limit_tokens=self.settings.context_limit), lambda: True, round_number)
    added = self._fix_items(round_number + 1) - before
    await self._note(f"review round {round_number}: {added} fix items")
    return added

  async def _stretch(self, stretch: Stretch, conversation: list[dict[str, Any]], builder: ContextBuilder,
                     budget_left: Any, round_number: int = 0) -> str:
    """Calls until the stretch ends; gives back why it ended."""
    self.layer.set_stretch(stretch.mode, round_number)
    self.now = {"stretch": stretch.label, "round": round_number}
    calls, nudges = 0, 0
    while True:
      # 1. The run-wide limits, the stretch's cap and its budget.
      if self._run_limit_reached():
        return "run limit"
      if calls >= stretch.max_calls:
        return "call cap"
      if not budget_left():
        return "budget"

      # 2. One call.
      reply, call_id = await self._call(conversation, builder, stretch)
      calls += 1
      if reply is None:
        return "run limit"
      self._remember(conversation, reply.message)
      builder.observe(reply.input_tokens)
      if stretch.mode == "work":
        self.work_calls += 1

      # 3. No tool calls: the plan step and the review are done; work gets a nudge, at most three in a row.
      if not reply.tool_calls:
        if stretch.mode in ("plan", "review"):
          return "answered"
        nudges += 1
        if nudges >= MAX_NUDGES:
          return "the model stopped without finishing the item"
        self._remember(conversation, {"role": "user", "content": NUDGE})
        continue
      nudges = 0

      # 4. Its tool calls, then a checkpoint; finish, or the item done or blocked, ends the stretch.
      if await self._run_tools(conversation, reply, call_id):
        return "finished"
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

    # 2. The item that records the requirements, or a new one, at the top.
    item = next((i for i in self.memory.plan_items() if i.kind in ("work", "fix") and i.status != "done"
                 and any("requirement" in str(o).lower() for o in i.outputs)), None)
    if item is None:
      item = self.memory.plan(PlanChange("add", fields=dict(REQUIREMENTS_ITEM)))
    self.memory.plan_update(item.item_id, {"priority": REQUIREMENTS_PRIORITY, "status": "pending"
                                           if item.item_id != stretch.item_id else "in progress"})

    # 3. The model is told; another item's stretch ends so the requirements item runs next.
    self._remember(conversation, {"role": "user", "content": REQUIREMENTS_NUDGE.format(calls=self.work_calls,
                                                                                      item=item.item_id)})
    return item.item_id != stretch.item_id

  # ------------------------------------------------------------------------------------------ budgets
  def _run_limit_reached(self) -> bool:
    """The run-wide limits: calls and time (the cost limit is the model layer's, seen when a call gets no answer)."""
    if self.stopped:
      return True
    left = self.session.time_left()
    if self.calls >= self.settings.max_calls:
      self.stopped, self.outcome = True, "call limit"
    elif left is not None and left < self.settings.reserve_sec:
      self.stopped, self.outcome = True, "time limit"
    return self.stopped

  def _share_left(self, call_share: float, cost_share: float) -> bool:
    """True while the calls and the cost spent are under these shares of their limits."""
    limit = self.models.settings.usd_limit
    if self.calls >= self.settings.max_calls * call_share:
      return False
    return not limit or self.models.dollars_spent() < limit * cost_share

  def _plan_budget_left(self) -> bool:
    limit = self.models.settings.usd_limit
    return not limit or self.models.dollars_spent() < limit * self.settings.plan_share

  def _work_budget_left(self, round_number: int) -> bool:
    """The first pass keeps the reserve back; fix work keeps one review's calls and half the reserve back."""
    reserve = self.settings.reserve_share
    if round_number == 0:
      return self._share_left(1 - reserve, 1 - reserve)
    calls_share = (self.settings.max_calls - self.settings.review_calls) / self.settings.max_calls
    return self._share_left(calls_share, 1 - reserve / 2)

  # ------------------------------------------------------------------------------------------ one call
  async def _call(self, conversation: list[dict[str, Any]], builder: ContextBuilder, stretch: Stretch) -> tuple[Any, str]:
    """Builds the request, logs the build, calls the model; None when the call gave no answer (a limit or error)."""
    # 1. The request, with the current state and summary last.
    views = self.memory.write_views({"calls": self.calls, "max_calls": self.settings.max_calls,
                                     "usd_spent": round(self.models.dollars_spent(), 2),
                                     "usd_limit": self.models.settings.usd_limit,
                                     "minutes_left": round((self.session.time_left() or 0) / 60), "now": self.now})
    with open(views.state_path, encoding="utf8") as f:
      state = f.read()
    with open(views.summary_path, encoding="utf8") as f:
      summary = f.read()
    built = builder.build(self.openings["work" if stretch.mode == "work" else stretch.mode], conversation, state,
                          summary)
    call_id = str(uuid.uuid4())
    await self.run_log.context_build(log.ContextBuild(
        call_id=call_id, size_tokens=built.size_tokens, limit_tokens=self.settings.context_limit,
        cuts=[log.ContextCut(kind=c.kind, target=c.target, chars=c.chars, reason=c.reason) for c in built.cuts]))

    # 2. The call (the same thinking level on every call).
    self.calls += 1
    reply = await self.models.call(ModelRequest(built.instructions, built.messages, stretch.label, stretch.phase,
                                                self.settings.level, built.tools, call_id=call_id,
                                                plan_item=stretch.item_id, round=self.now.get("round", 0)))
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
    await self._register_if_changed()
    if self.layer.ctx.mode == "work":
      await self._resolve_cited_names()
    return finished

  async def _resolve_cited_names(self) -> None:
    """New cited names mapped to task files by the model in one call, stored as reference records (PRD-11 item 13)."""
    # 1. The names no reference resolves yet, and not sent before.
    names = [(n, c) for n, c in resolve.pending_names(self.memory) if resolve.same(n) not in self.names_sent]
    names = names[:resolve.MAX_NAMES]
    if not names or self._run_limit_reached():
      return
    self.names_sent |= {resolve.same(n) for n, _ in names}

    # 2. One call, with no tools; the answer checked and stored.
    self.calls += 1
    reply = await self.models.call(ModelRequest(
        resolve.INSTRUCTIONS, [{"role": "user", "content": resolve.request_text(names, resolve.file_list(self.memory))}],
        f"resolve {len(names)} cited names", "resolve", self.settings.level, [], call_id=str(uuid.uuid4()),
        round=self.now.get("round", 0)))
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
    result = await write_register(await load_spec(self.memory, self.session, self.settings.memory_dir), self.memory,
                                  self.session)
    if result.file:
      await self._note(f"register: {result.rows} rows written to {result.file}, {result.left_out} left out"
                       + (f"; {result.note}" if result.note else ""))

  def _remember(self, conversation: list[dict[str, Any]], message: dict[str, Any]) -> None:
    """Adds a message to the stretch's conversation and to messages.jsonl in memory's folder."""
    message = {**message, "role": message.get("role", "assistant")}
    conversation.append(message)
    with open(os.path.join(self.settings.memory_dir, "messages.jsonl"), "a", encoding="utf8") as f:
      f.write(json.dumps(message, default=str) + "\n")

  async def _work_left(self) -> bool:
    """True when a work or fix item is still pending or in progress, or the deliverable check still fails."""
    pending = [i for i in self.memory.plan_items() if i.kind in ("work", "fix")
               and i.status in ("pending", "in progress")]
    return bool(pending) or await self._failed_checks() > 0

  async def _log_plan(self, event: str, report: Any = None) -> None:
    """One plan record in the run log: the check's result, the counts, and (dev runs) the approach and items."""
    if report is None:
      report = check_plan(self.memory, await load_spec(self.memory, self.session, self.settings.memory_dir))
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

  def _fix_items(self, round_number: int) -> int:
    return sum(1 for i in self.memory.plan_items() if i.kind == "fix" and i.round == round_number)

  async def _failed_checks(self) -> int:
    """Deliverable problems plus failed hard requirements, as the output stands now."""
    report = await check(await load_spec(self.memory, self.session, self.settings.memory_dir), self.session,
                         self.memory)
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
  async def _deliverables_exist(self) -> bool:
    spec = await load_spec(self.memory, self.session, self.settings.memory_dir)
    await check(spec, self.session, self.memory)
    return any(d.status in ("built", "checked") for d in self.memory.deliverables())

  async def _last_chance(self) -> None:
    """One final call when a limit (not cost) stopped the work and no deliverable exists; its tool calls are run."""
    if self.outcome not in ("call limit", "time limit", "work budget used", "work left after review"):
      return
    left = self.session.time_left()
    if (left is not None and left < 120) or await self._deliverables_exist():
      return
    stretch = Stretch(mode="work", phase="work", label="last chance", brief=LAST_CHANCE, max_calls=1)
    conversation = [{"role": "user", "content": LAST_CHANCE}]
    self.layer.set_stretch("work", 0)
    reply, call_id = await self._call(conversation, ContextBuilder(limit_tokens=self.settings.context_limit), stretch)
    if reply is not None and reply.tool_calls:
      self._remember(conversation, reply.message)
      await self._run_tools(conversation, reply, call_id)

  async def _hand_in(self) -> None:
    """Zips rebuilt from their members, the deliverables checked, and the final message set."""
    spec = await load_spec(self.memory, self.session, self.settings.memory_dir)
    written = await write_register(spec, self.memory, self.session)
    if written.file:
      await self._note(f"hand-in register: {written.rows} rows, {written.left_out} left out"
                       + (f"; {written.note}" if written.note else ""))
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
      try:
        await step()
      except Exception as exc:  # pylint: disable=broad-except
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
