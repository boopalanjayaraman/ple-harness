# Copyright 2026 Google LLC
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

"""The v7 slim harness (PRD-V7S-01): the control harness's plan-work-verify loop, with the intake module in front
and a money limit, a finish gate and workplace app tools around it. Selected with HARNESS=v7.

Copied from control/harness.py. Kept as they were: the planner, the one worker conversation, the fresh verifier, the
2 fix rounds, the time shares, result clipping, the wrap-up, the continuation nudges and the call recovery
(common/llm.py). Added:

1. Intake (PRD-V7S-03) on every task before the planner; intake_summary.md in the planner's and the worker's first
   message. The time shares are taken of the time left after intake.
2. Read tools for every role (search, read, query over the intake tables), view_image and view_page for the worker
   and the verifier (pictures in a user message after the tool results, never inside a tool message).
3. Money (override 2): intake uncapped; the loop budget V7_LOOP_BUDGET_USD shared like the time: the planner wraps up
   at min(10 %, $2.50) spent, the worker's first pass when 25 % is left, the verifier when 12.5 % is left; a check, a
   fix round or a gate retry starts only with min_step_usd before its wrap-up. Spent out, no call starts.
4. The finish: a reply without a tool call. Cut-off or empty replies are nudged as in the control. When the nudge
   limit is reached on a cut-off reply, the run logs truncated_at_nudge_limit, packages what is on disk and ends
   (override 1): no gate, no verifier. On empty replies at the limit it goes on to the gate; a second empty end in
   the gate's retries stops the retries.
5. The finish gate (gate/gate.py) after the worker's finish and after each fix round; its failures go back to the
   same worker conversation, at most gate_max_failures times, each retry within the step's own wrap-up time and money.
6. Workplace app tools: all to the worker, read-only ones to the verifier (decision 7e); a repeated changing call is
   not sent twice.
7. The end, however the run ends: what is on disk stays; a listed zip is rebuilt only when it needs it (decision 7b).
8. The run log (v6's writer, harness "v7"): every model and tool call, intake telemetry per phase, gate results, and
   the costs per role (planner, worker, verifier_N, fix_round_N) with intake, loop and total cost kept apart.
"""

import asyncio
import json
import os
import time
import uuid

import openai
from openai.types.chat import ChatCompletion

import taskbridge
from common.llm import (EFFORT, MAX_NUDGES, MAX_OUTPUT_TOKENS, MODEL, RETRY_WAITS, WRAP_UP_SEC, client, marked,
                        recover)
from v6.runlog import entities as log
from v6.runlog.memory_copy import copy_memory
from v6.runlog.writer import RunLog, now
from v6.test_model import TestModel

from . import prompts
from .entities import AgentEnd, DeliverablesList, RunEndV7, ToolReply, V7Settings
from .gate.deliverables import read_deliverables
from .gate.files import list_files
from .gate.gate import Gate
from .gate.package import rebuild_zips
from .gate.register_gap import GapReport, register_gaps
from .images import count_images, user_image_message
from .intake.run import copy_summary, run_v7_intake
from .money import Meter
from .tools.apps import Apps
from .tools.read_tools import IMAGE_TOOL_NAMES, READ_TOOL_NAMES, ReadTools

V7 = os.path.dirname(os.path.abspath(__file__))
CONTENT_SWITCH = os.path.join(V7, "dev_trace.json")   # git-ignored: only a dev entry copy has it

WRAP_UP = {
    "role": "user",
    "content": "Time is up for this step. Stop and reply with your answer.",
}
RESULT_CHARS = 20_000  # a longer tool result loses its middle
# the planner wraps up once it has used this share of the task's time
PLAN_SHARE = 0.1
# the worker wraps up when this share is left, to keep time for checking and
# fixing
CHECK_SHARE = 0.25
# a check or a fix round starts only with this long to work before its own
# wrap-up
MIN_STEP_SEC = 120
MAX_FIX_ROUNDS = 2

PLANNER = prompts.PLANNER
WORKER = prompts.WORKER
VERIFIER = prompts.VERIFIER


def tool(name, description, **params):
  """Builds an OpenAI function-tool definition dictionary (as in the control)."""
  return {
      "type": "function",
      "function": {
          "name": name,
          "description": description,
          "parameters": {
              "type": "object",
              "properties": {k: {"type": v} for k, v in params.items()},
              "required": list(params),
          },
      },
  }


TOOLS = [
    tool(
        "bash",
        "Run a bash command (120 s limit) and return its exit code and output.",
        command="string",
    ),
    tool("read_file", "Read a text file.", path="string"),
    tool(
        "write_file",
        "Create or overwrite a file; parent folders are created.",
        path="string",
        content="string",
    ),
]
READ_ONLY = TOOLS[:2]


def clip(text):
  """Truncates `text` in the middle if it exceeds `RESULT_CHARS` characters (as in the control)."""
  if len(text) <= RESULT_CHARS:
    return text
  half = RESULT_CHARS // 2
  return (
      f"{text[:half]}\n[... {len(text) - RESULT_CHARS} characters cut"
      f" ...]\n{text[-half:]}"
  )


def conversation(system, session, prompt):
  """Creates the initial `[system, user]` message list for a role (as in the control)."""
  return [
      {"role": "system", "content": system.format(workdir=session.workdir)},
      {"role": "user", "content": prompt},
  ]


class TruncatedExit(Exception):
  """The worker's reply was still cut off when the nudge limit was reached (override 1): the run ends."""

  def __init__(self, text):
    super().__init__("truncated_at_nudge_limit")
    self.text = text


async def solve(session):
  """Runs one task with the v7 slim harness; always returns the final message."""
  run = Run(session, V7Settings.from_env())
  return await run.go()


class Run:
  """One task's run: what the loop's steps share (session, settings, meter, run log, tools, gate)."""

  def __init__(self, session, settings, model=None):
    self.session = session
    self.settings = settings
    self.meter = Meter(settings)
    self.run_log = RunLog(session, settings.log_dir, CONTENT_SWITCH)
    # The model: the one passed in (tests), the v6 test model (V7_MODEL=replay), or the real one (None).
    if model is None and settings.use_test_model:
      script = settings.test_script
      model = TestModel.from_file(script if os.path.isabs(script) else os.path.join(V7, script))
    self.model = model
    self.memory = None
    self.intake = None
    self.read_tools = None
    self.apps = None
    self.gate = None
    self.deliverables = DeliverablesList(state="missing")
    self.outcome = "error: did not start"
    self.gate_failures = 0
    self.packaged = False

  # ------------------------------------------------------------------------------------------ the run
  async def go(self):
    session, settings = self.session, self.settings
    try:
      await self.run_log.start(log.RunStart(
          time=now(), task="", harness="v7", model=MODEL,
          settings={"level": EFFORT, "prices": vars(settings.prices), "loop_budget_usd": settings.loop_budget_usd,
                    "planner_wrap_usd": settings.planner_wrap_usd(), "planner_level": settings.planner_level,
                    "planner_max_tool_calls": settings.planner_max_tool_calls,
                    "drawing_min_paths": settings.drawing_min_paths, "worker_reserve": settings.worker_reserve,
                    "verifier_reserve": settings.verifier_reserve, "min_step_usd": settings.min_step_usd,
                    "usd_limit_total": settings.usd_limit_total, "chunk_pages": settings.chunk_pages,
                    "intake_only": settings.intake_only, "max_output_tokens": MAX_OUTPUT_TOKENS},
          limits=getattr(session, "limits", {}) or {}))

      # 1. Intake, on every task.
      self.memory, self.intake = await run_v7_intake(session, settings, self.meter, self.run_log, self.model,
                                                     stop_after_phase0=settings.stop_after_phase0)
      await copy_summary(session, settings, self.intake.summary)
      await self.note(f"intake done: ${self.meter.intake_cost():.2f}"
                      + (f"; {self.intake.stopped}" if self.intake.stopped else ""))
      if settings.intake_only or settings.stop_after_phase0 or settings.stop_after_phase2:
        self.outcome = "intake only"
        session.final_message = "intake only (V7_INTAKE_ONLY, V7_STOP_AFTER_PHASE0 or V7_STOP_AFTER_PHASE2): no deliverables"
        return session.final_message

      # 2. The tools and the gate.
      self.read_tools = ReadTools(session, self.memory, settings, self.intake.task_folder)
      self.apps = Apps(session)
      await self.apps.start()
      for problem in self.apps.problems:
        await self.note(problem)
      at_start = {f.path for f in await list_files(session, [self.intake.output_folder])}
      self.gate = Gate(session, self.memory, settings, self.intake, at_start)

      # 3. The loop.
      summary = await self.loop()
      self.outcome = self.outcome if self.outcome.startswith(("truncated", "money", "time")) else "finished"
      return summary
    except TruncatedExit as exc:
      self.outcome = "truncated_at_nudge_limit"
      return exc.text or session.final_message
    except asyncio.CancelledError:
      self.outcome = "cancelled"
      raise
    except Exception as exc:  # pylint: disable=broad-except
      self.outcome = f"error: {type(exc).__name__}: {str(exc)[:300]}"
      await self.note(f"v7 stopped by an error: {self.outcome}")
      return session.final_message
    finally:
      await self.end()

  async def loop(self):
    """Planner, worker, gate, verifier and fix rounds: the control's solve() with v7's additions."""
    session, settings, meter = self.session, self.settings, self.meter
    total = session.time_left()   # after intake: the shares are of the time left

    def until(share):
      """Remaining seconds when `share` of the loop's time is left (0 without a time limit)."""
      return 0 if total is None else total * share

    def time_for(wrap_up):
      """Whether at least MIN_STEP_SEC remain before `wrap_up`."""
      left = session.time_left()
      return left is None or left - wrap_up >= MIN_STEP_SEC

    budget = settings.loop_budget_usd
    worker_wrap, verifier_wrap = budget * settings.worker_reserve, budget * settings.verifier_reserve
    task, intake_summary = session.instruction, self.intake.summary

    # 1. The plan, and its Deliverables list read by code. An empty plan is never passed on silently.
    planner = PLANNER.replace("{max_tool_calls}", str(settings.planner_max_tool_calls))
    plan = await self.make_plan(conversation(planner, session, f"{task}\n\n## Intake summary\n{intake_summary}"),
                                until(1 - PLAN_SHARE))
    await session.log(f"plan: {plan[:1000]}")
    self.deliverables = read_deliverables(plan)
    await self.note(f"deliverables list: {self.deliverables.state}, {len(self.deliverables.items)} files")

    # 2. The worker's first pass, then the gate.
    work = conversation(WORKER, session, f"{task}\n\n## Plan\n{plan}\n\n## Intake summary\n{intake_summary}")
    end = await self.agent(work, self.tools("worker"), until(CHECK_SHARE), worker_wrap, "worker", final=True)
    if plan == prompts.NO_PLAN:
      await self.deliverables_from_first_reply(work)
    await self.exit_if_truncated(end)
    summary = end.text
    summary = await self.gate_loop(work, until(CHECK_SHARE), worker_wrap, "worker", time_for) or summary
    register_left = ""
    if settings.register_check:
      summary, register_left = await self.register_round(work, summary, until(CHECK_SHARE), worker_wrap, time_for)

    # 3. The verifier and the fix rounds, each fix round followed by the gate.
    for round_number in range(1, MAX_FIX_ROUNDS + 1):
      if self.cut_off() or not time_for(until(CHECK_SHARE / 2)) or not meter.money_for(verifier_wrap):
        break
      review = (
          f"## Task\n{task}\n\n## Plan\n{plan}\n\n## The engineer's"
          f" summary\n{summary}"
      ) + (f"\n\n{register_left}" if register_left else "")
      verdict = (await self.agent(conversation(VERIFIER, session, review), self.tools("verifier"),
                                  until(CHECK_SHARE / 2), verifier_wrap, f"verifier_{round_number}")).text
      await session.log(f"verifier: {verdict[:1000]}")
      # PASS alone in any letter case (Markdown emphasis and a full stop aside),
      # or an empty reply, names no gaps
      if verdict.strip("*_. \r\n\t").upper() in ("", "PASS") or not time_for(
          WRAP_UP_SEC
      ) or not meter.money_for(settings.min_step_usd):
        break
      work.append({
          "role": "user",
          "content": (
              "A reviewer checked your files and found these"
              f" gaps:\n{verdict}\n\nFix them, then reply with your updated"
              " summary."
          ),
      })
      role = f"fix_round_{round_number}"
      end = await self.agent(work, self.tools("worker"), WRAP_UP_SEC, settings.min_step_usd, role, final=True)
      await self.exit_if_truncated(end)
      summary = end.text or summary
      summary = await self.gate_loop(work, WRAP_UP_SEC, settings.min_step_usd, role, time_for) or summary
    if self.cut_off():
      self.outcome = "money limit" if meter.loop_spent_out() else "time limit"
    await self.package()
    return summary or session.final_message

  async def make_plan(self, planning, until_sec):
    """The planner's plan (Boopalan, Dec 19, after the baseline's empty plan).

    Its wrap-up call is short and thinks at a low level. An empty answer gets one more wrap-up call (no tools). If
    that is empty too, the newest planner text with a Deliverables list stands, or else the newest planner text. If
    there is none, the run log says so loudly and the worker is told there is no plan.
    """
    settings, tools = self.settings, self.tools("planner")
    # D-110: it thinks at planner_level, and runs at most planner_max_tool_calls tool calls before its wrap-up
    short = dict(wrap_level=settings.planner_wrap_level, wrap_tokens=settings.planner_wrap_tokens,
                 level=settings.planner_level, max_tool_calls=settings.planner_max_tool_calls)
    end = await self.agent(planning, tools, until_sec, settings.planner_wrap_usd(), "planner", **short)
    if end.text.strip():
      return end.text
    await self.note(f"plan empty (the planner ended by {end.how}): asking once more")
    if not self.meter.loop_spent_out():
      # money_until at the whole loop budget: this call is a wrap-up at once (no tools, short, low level)
      end = await self.agent(planning, tools, until_sec, settings.loop_budget_usd, "planner", **short)
      if end.text.strip():
        await self.note("plan given on the retry")
        return end.text
    texts = [m["content"] for m in planning if m.get("role") == "assistant"
             and isinstance(m.get("content"), str) and m["content"].strip()]
    listed = [t for t in texts if read_deliverables(t).state != "missing"]
    if texts:
      await self.note("plan empty after one retry: the newest partial planner text stands "
                      f"({'with' if listed else 'without'} a Deliverables list)")
      return (listed or texts)[-1]
    await self.note("ERROR: the planner gave no plan, even after one retry; the worker starts without one")
    return prompts.NO_PLAN

  async def register_gaps(self):
    """The register coverage report for the delivered workbooks (D-107 (a)); a report with no register when the
    deliverables have none or the check fails."""
    try:
      return register_gaps(self.memory.conn, await self.gate.workbooks(self.deliverables))
    except Exception as exc:  # pylint: disable=broad-except
      await self.note(f"register check failed: {type(exc).__name__}")
      return GapReport()

  async def register_round(self, work, summary, until_sec, money_wrap, time_for):
    """The register coverage check (D-107 (a), draft). Only when a delivered workbook holds a register table: its
    gaps go back to the worker once (it may answer N/A with a reason), never as a gate failure; the gate checks the
    files again after. Gives back the newest summary and the verifier's checklist of what is still not cited ("" for
    none). Run-log notes give counts only, never clause text."""
    report = await self.register_gaps()
    if not report.register:
      await self.note("register check: no register table in the deliverables")
      return summary, ""
    counts = report.counts()
    await self.note(f"register check: {report.register_rows} register rows; {counts['keys']} clauses and RFIs, "
                    f"{counts['uncited']} not cited, {counts['whole_part_only']} cited only as a whole Part")
    if not report.gaps:
      return summary, ""
    if self.cut_off() or not time_for(until_sec) or not self.meter.money_for(money_wrap):
      await self.note("register check: no time or money left to send the gaps back")
    else:
      work.append({"role": "user", "content": prompts.REGISTER_GAPS.format(register=report.register,
                                                                            gaps=report.text())})
      end = await self.agent(work, self.tools("worker"), until_sec, money_wrap, "worker", final=True)
      await self.exit_if_truncated(end)
      summary = end.text or summary
      summary = await self.gate_loop(work, until_sec, money_wrap, "worker", time_for) or summary
      report = await self.register_gaps()
      counts = report.counts()
      await self.note(f"register check after the round: {counts['uncited']} not cited, "
                      f"{counts['whole_part_only']} cited only as a whole Part")
    left = prompts.VERIFIER_REGISTER.format(register=report.register, gaps=report.text()) if report.gaps else ""
    return summary, left

  async def deliverables_from_first_reply(self, work):
    """With no plan (NO_PLAN), the finish gate reads the Deliverables list from the worker's first reply, which
    NO_PLAN asks for. If that reply has none, the list stays missing and the gate keeps its fallback: it checks
    the files in the output folder (Boopalan, Dec 19)."""
    first = next((m["content"] for m in work[2:] if m.get("role") == "assistant"
                  and isinstance(m.get("content"), str) and m["content"].strip()), "")
    found = read_deliverables(first)
    if found.state != "missing":
      self.deliverables = found
    await self.note(f"deliverables list from the worker's first reply: {found.state}, {len(found.items)} files"
                    + ("" if found.state != "missing" else "; the gate checks the output folder"))

  async def gate_loop(self, work, until_sec, money_wrap, role, time_for):
    """The finish gate; its failures go back to the worker while retries, time and money allow. Gives back the
    worker's newest summary, or "" when it did not answer again."""
    summary, empty_ends = "", 0
    while True:
      report = await self.gate.check(self.deliverables)
      await self.log_gate(report)
      if report.passed:
        return summary
      self.gate_failures += 1
      # Moves on after gate_max_failures failed checks, or when the step has no time or money left for a retry.
      if self.gate_failures > self.settings.gate_max_failures:
        await self.note(f"gate failed {self.gate_failures - 1} times; moving on with {len(report.failures)} problems")
        return summary
      if self.cut_off() or not time_for(until_sec) or not self.meter.money_for(money_wrap):
        await self.note("gate failed; no time or money left in this step for a retry")
        return summary
      work.append({"role": "user", "content": prompts.GATE_FAILED.format(
          failures="\n".join(f"- {f}" for f in report.failures))})
      end = await self.agent(work, self.tools("worker"), until_sec, money_wrap, role, final=True)
      await self.exit_if_truncated(end)
      summary = end.text or summary
      # Repeated empty ends at the nudge limit: no more retries (no loop on empty replies).
      empty_ends += end.how == "nudge_limit_empty"
      if empty_ends >= 2:
        await self.note("gate retries stopped: the worker ended with empty replies twice")
        return summary

  async def exit_if_truncated(self, end):
    """Override 1: still cut off at the nudge limit, the run packages what is on disk and ends."""
    if end.how != "nudge_limit_cut":
      return
    await self.note("truncated_at_nudge_limit: the reply was still cut off after the continuation nudges; "
                    "packaging what is on disk and ending the run")
    await self.package()
    raise TruncatedExit(end.text)

  def cut_off(self):
    """The loop's money (or the task's whole limit) is spent, or the task's time is over."""
    left = self.session.time_left()
    return self.meter.loop_spent_out() or (left is not None and left <= 0)

  async def package(self):
    """What is on disk stays; listed zips rebuilt only when they need it (once per run)."""
    if self.packaged or self.gate is None:
      return
    self.packaged = True
    for line in await rebuild_zips(self.gate, self.deliverables):
      await self.note(f"package: {line}")

  # ------------------------------------------------------------------------------------------ tools
  def tools(self, role):
    """The role's tools: the control's, the intake read tools, the picture tools and the app tools."""
    if role == "planner":
      return READ_ONLY + self.read_tools.specs(with_images=False)
    if role == "verifier":
      return READ_ONLY + self.read_tools.specs(with_images=True) + self.apps.specs("verifier")
    return TOOLS + self.read_tools.specs(with_images=True) + self.apps.specs("worker")

  async def run_tool(self, fn, role):
    """Executes one tool call (the control's run_tool, with v7's tools added).

    Rewrites `fn["arguments"]` as canonical JSON (or `"{}"` if invalid) so the conversation history remains valid
    for strict endpoints. Any tool failure is returned as an error string for the model.
    """
    session = self.session
    name = fn["name"]
    try:
      args = json.loads(fn["arguments"] or "{}")
      if not isinstance(args, dict):
        raise TypeError("not a JSON object")
      fn["arguments"] = json.dumps(args, allow_nan=False)
    except (TypeError, ValueError) as exc:
      fn["arguments"] = "{}"
      return ToolReply(f"error: the arguments are not a JSON object ({exc}); send the call again", ok=False)
    try:
      if name == "bash":
        result = await session.exec(args["command"])
        return ToolReply(clip(f"exit code {result['exit_code']}\n{result['output']}"))
      if name == "read_file":
        return ToolReply(clip((await session.read_file(args["path"])).decode("utf-8", "replace")))
      if name == "write_file":
        if role == "planner" or role.startswith("verifier"):
          return ToolReply("error: this role does not create or change files", ok=False)
        size = await session.write_file(args["path"], args["content"])
        return ToolReply(f"wrote {size} bytes to {args['path']}")
      if name in READ_TOOL_NAMES or (name in IMAGE_TOOL_NAMES and role != "planner"):
        reply = await self.read_tools.run(name, args)
        return ToolReply(clip(reply.text), reply.images, reply.ok)
      if self.apps.has(name):
        return ToolReply(clip(await self.apps.call(name, args, "worker" if role_is_worker(role) else "verifier")))
      return ToolReply(f"error: there is no tool named {name}", ok=False)
    # ValueError: content with an unpaired surrogate
    except (taskbridge.TaskError, KeyError, ValueError) as exc:
      return ToolReply(f"error: {type(exc).__name__}: {exc}", ok=False)

  # ------------------------------------------------------------------------------------------ the model loop
  async def agent(self, messages, tools, until, money_until, role, final=False, wrap_level=None, wrap_tokens=None,
                  level=None, max_tool_calls=None):
    """Runs the tool-calling loop on `messages` until the model answers (the control's agent()).

    Wraps up once fewer than `until` seconds remain on the task clock, or once no more than `money_until` dollars
    of the loop budget are left. No call starts once the loop's money is spent. When `final` is `True`, updates
    `session.final_message` with each non-empty response. Gives back the answer and how the loop ended.
    `wrap_level` and `wrap_tokens`, when given, are the wrap-up call's thinking level and output cap (the planner's
    wrap-up, Dec 19: short and quick, so it ends inside WRAP_UP_SEC). `level`, when given, is the thinking level of
    the other calls. `max_tool_calls`, when given, is how many tool calls this step may run: calls past it are
    answered "not run", and the next call is the wrap-up (the planner, D-110).
    """
    session = self.session
    # head: the start of an answer cut off at the output limit
    nudges, head, waits, tool_calls = 0, "", iter(RETRY_WAITS), 0
    while True:
      # The money fuse: spent out, no call starts; the answer so far stands.
      if self.meter.loop_spent_out():
        return AgentEnd(head, "money")
      left = session.time_left()  # None when the task has no time limit
      money_wrap = self.meter.loop_left() <= money_until
      tools_used_up = max_tool_calls is not None and tool_calls >= max_tool_calls
      wrap_up = (left is not None and left < until) or money_wrap or tools_used_up
      if wrap_up and messages[-1:] != [WRAP_UP]:  # asked once, also on a retry
        messages.append(dict(WRAP_UP))
      # A call still running when the wrap-up starts is stopped. The wrap-up call
      # itself gets at most WRAP_UP_SEC and stops at the time limit; if it takes
      # longer, the step returns head, its answer so far.
      if left is None:
        timeout = None
      elif wrap_up:
        timeout = min(WRAP_UP_SEC, left)
      else:
        timeout = left - until
      started, started_at = time.monotonic(), now()
      try:
        reply = await asyncio.wait_for(
            self.create(
                role,
                model=MODEL,
                messages=marked(messages),
                tools=tools,
                tool_choice="none" if wrap_up else "auto",
                reasoning_effort=(wrap_level if wrap_up and wrap_level else level or EFFORT),
                max_completion_tokens=(wrap_tokens if wrap_up and wrap_tokens else MAX_OUTPUT_TOKENS),
            ),
            timeout,
        )
      except asyncio.TimeoutError:
        if wrap_up:
          return AgentEnd(head, "time")
        continue
      except openai.APIError as exc:
        if await recover(session, messages, exc, waits, until):
          continue
        raise
      waits = iter(RETRY_WAITS)
      await self.record_call(role, reply, messages, tools, started, started_at)
      message, cut = (
          reply.choices[0].message,
          reply.choices[0].finish_reason == "length",
      )
      text = head + (message.content or "")
      if final and text:
        session.final_message = text
      # sent back as returned: Gemini refuses a tool call without its thought
      # signature
      turn = message.model_dump(exclude_none=True)
      if wrap_up or not message.tool_calls:
        turn.pop("tool_calls", None)  # calls made at the wrap-up are not run
        if message.content:
          # a fix round, or the request to go on after a cut-off reply, continues
          # from this answer
          messages.append(turn)
        if wrap_up:
          return AgentEnd(text, "wrap_up")
        if message.content and not cut:
          return AgentEnd(text, "answered")
        if nudges == MAX_NUDGES:
          # Override 1: still cut off at the limit ends the run; empty replies go on to the gate.
          return AgentEnd(text, "nudge_limit_cut" if cut else "nudge_limit_empty")
        nudges, head = nudges + 1, text
        messages.append({
            "role": "user",
            "content": (
                "Your reply was cut off; continue where it stopped."
                if cut
                else "Continue, and finish with your answer."
            ),
        })
        continue
      nudges, head = 0, ""
      messages.append(turn)
      pictures = []
      for call in turn["tool_calls"]:
        if max_tool_calls is not None and tool_calls >= max_tool_calls:
          # every call needs its tool message; past the step's limit it is not run
          messages.append({"role": "tool", "tool_call_id": call["id"],
                           "content": f"not run: this step's limit of {max_tool_calls} tool calls is reached"})
          continue
        tool_calls += 1
        await session.log(
            f"{call['function']['name']} {call['function']['arguments'][:200]}"
        )
        tool_started = time.monotonic()
        result = await self.run_tool(call["function"], role)
        returned = {"role": "tool", "tool_call_id": call["id"], "content": result.text}
        messages.append(returned)
        pictures += result.images
        await self.log_tool(call, result, returned, tool_started)
      if left is not None:
        messages[-1]["content"] += (
            f"\n[{int((session.time_left() - until) // 60)} minutes left for this"
            " step]"
        )
      # Pictures go in a user message after all of this turn's tool results, never inside a tool message.
      if pictures:
        messages.append(user_image_message(prompts.IMAGES_MESSAGE, pictures))

  async def create(self, role, **params):
    """One chat completion: the real client, or a test model (its answer read into the same type)."""
    if self.model is None:
      return await client.chat.completions.create(**params)
    response = await self.model.create(role, **params)
    choices = [{"index": n, "finish_reason": c.get("finish_reason") or "stop", **c}
               for n, c in enumerate(response.get("choices") or [])]
    usage = response.get("usage")
    if usage and "total_tokens" not in usage:   # v6's test model leaves it out
      response["usage"] = {**usage, "total_tokens": usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0)}
    return ChatCompletion.model_validate({"id": "test", "object": "chat.completion", "created": 0, "model": MODEL,
                                          **response, "choices": choices})

  # ------------------------------------------------------------------------------------------ logging
  async def record_call(self, role, reply, messages, tools, started, started_at):
    """One loop call: the usage report (as the control), its cost in the meter, and its run-log record."""
    usage = reply.usage.model_dump() if reply.usage else {}
    if reply.usage:
      details = getattr(reply.usage, "prompt_tokens_details", None)
      await self.session.usage(
          MODEL,
          reply.usage.prompt_tokens,
          reply.usage.completion_tokens,
          getattr(details, "cached_tokens", 0) or 0,
      )
    record = self.meter.add_loop_call(role, usage, count_images(messages), self.run_log.seq + 1)
    choice = reply.choices[0]
    try:
      await self.run_log.model_call(log.ModelCall(
          call_id=str(uuid.uuid4()), seq=0, role=role, purpose=role, start_time=started_at, end_time=now(),
          duration_s=round(time.monotonic() - started, 1), input_tokens=record.input_tokens,
          cached_tokens=record.cached_tokens, output_tokens=record.output_tokens,
          thinking_tokens=record.thinking_tokens, cost_usd=record.dollars, retries=0, outcome="ok",
          raw_usage=record.raw_usage, step_kind=role, usd_left=round(self.meter.loop_left(), 4),
          minutes_left=round((self.session.time_left() or 0) / 60, 1),
          reply={"text": choice.message.content or "", "finish_reason": choice.finish_reason or "",
                 "tool_calls": [{"id": c.id, "name": c.function.name, "arguments": c.function.arguments}
                                for c in choice.message.tool_calls or []]}),
          messages=messages, tools=tools)
    except Exception:  # pylint: disable=broad-except
      pass   # logging never stops the run

  async def log_tool(self, call, result, returned, started):
    try:
      await self.run_log.tool_call(log.ToolCall(
          call_id="", tool_call_id=call["id"], tool=call["function"]["name"], outcome="ok" if result.ok else "error",
          result_chars=len(result.text), returned_chars=len(returned["content"]), artifact_path="",
          duration_s=round(time.monotonic() - started, 1), inputs=json.loads(call["function"]["arguments"] or "{}")),
          returned_message=returned)
    except Exception:  # pylint: disable=broad-except
      pass

  async def log_gate(self, report):
    """One gate record: counts always; the failures' text in dev runs only (it names task files)."""
    await self.note(f"gate: {'passed' if report.passed else f'{len(report.failures)} problems'} "
                    f"({report.scope}; {len(report.checked)} files checked)")
    record = {"record": "gate", "time": now(), "passed": report.passed, "problems": len(report.failures),
              "files_checked": len(report.checked), "scope": report.scope.split(" (")[0],
              "engines": [e.split(": ")[-1] for e in report.engines]}
    if self.run_log.content_allowed:
      record.update(failures=report.failures, checked=report.checked, engines=report.engines)
    try:
      await self.run_log._append(record)   # pylint: disable=protected-access
    except Exception:  # pylint: disable=broad-except
      pass

  async def note(self, text):
    try:
      await self.session.log(text)
    except Exception:  # pylint: disable=broad-except
      pass

  async def end(self):
    """The same end on every way out: costs per role and per phase, the run end, and (dev runs) the memory copy."""
    meter = self.meter
    roles = {name: vars(cost) for name, cost in meter.roles.items()}
    try:
      await self.run_log._append({   # pylint: disable=protected-access
          "record": "loop_costs", "time": now(), "roles": roles,
          "growth": [vars(g) for g in meter.growth],
          "intake": [vars(t) for t in (self.intake.telemetry if self.intake else [])]})
      await self.run_log.end(RunEndV7(
          time=now(), outcome=self.outcome, calls=0, input_tokens=0, cached_tokens=0, output_tokens=0,
          thinking_tokens=0, cost_usd=0.0, intake_cost_usd=round(meter.intake_cost(), 6),
          loop_cost_usd=round(meter.loop_cost(), 6), total_cost_usd=round(meter.total_cost(), 6), roles=roles,
          gate_failures=self.gate_failures))
    except Exception:  # pylint: disable=broad-except
      pass
    await self.note(f"v7 end: {self.outcome}; intake ${meter.intake_cost():.2f}, loop ${meter.loop_cost():.2f}, "
                    f"total ${meter.total_cost():.2f}")
    if self.memory is not None:
      try:
        await copy_memory(self.run_log, self.memory)
        if self.run_log.content_allowed and self.intake is not None:
          folder = os.path.dirname(self.run_log.path)
          await self.session.write_file(f"{folder}/{self.run_log.run_id}.intake_summary.md", self.intake.summary)
      except Exception:  # pylint: disable=broad-except
        pass


def role_is_worker(role):
  return role == "worker" or role.startswith("fix_round")
