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

"""Harness v6: one model in one loop, working through code and files (the v6 single-loop design).

  1. Start: the run log, working memory, intake of every task file (no model calls), the file overview, the seeded
     first plan item (settle document precedence), the scripts' helper in the task container, the tools.
  2. Repeat: build the request (context builder), call the model (high thinking), run the tools it asks for, until it
     calls finish or a limit is reached (calls, cost, time).
  3. One last chance: if a limit stopped the loop and no deliverable exists, one final call to build it from disk.
  4. Hand in: zips rebuilt from their members, the deliverables checked, the final message set.

Decisions:
  - Every way out (finish, a limit, an error) goes through the same end: the run log's end record, the dev-run copy
    of memory next to the log, and a return to the serve layer, which sends "done". solve never raises.
  - The conversation is kept whole (and in memory's folder as messages.jsonl); the context builder decides what each
    request carries, so cutting never touches the record.
  - A reply without tool calls gets a short nudge to continue; three in a row end the loop.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from typing import Any

from .context.builder import ContextBuilder
from .context.entities import FixedOpening
from .deliverables.check import check
from .deliverables.package import package
from .deliverables.spec import load_spec
from .entities import LoopSettings, ModelRequest, NoAnswer
from .instructions import instructions
from .intake.entities import IntakeSettings
from .intake.intake import run_intake
from .intake.overview import make_overview
from .memory.bridges import install_helper
from .memory.memory import Memory
from .memory.precedence_plan import seed_precedence_item
from .models import Models
from .runlog import entities as log
from .runlog.memory_copy import copy_memory
from .runlog.writer import RunLog, now
from .tools.layer import ToolLayer, openai_tools

V6 = os.path.dirname(os.path.abspath(__file__))
CONTENT_SWITCH = os.path.join(V6, "dev_trace.json")   # git-ignored: only a dev entry copy has it
MAX_NUDGES = 3
NUDGE = "Continue with the tools. When everything is built and checked, call finish."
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
    self.conversation: list[dict[str, Any]] = []
    self.calls = 0
    self.outcome = "error: did not start"
    self.final_message = ""

  async def go(self) -> str:
    """Start, loop, hand in; the same end on every way out."""
    try:
      await self._start()
      await self._loop()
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
                                                    "prices": vars(self.models.settings.prices)},
                                          limits=getattr(session, "limits", {}) or {}))

    # 2. Memory, filled by intake (no model calls), and the seeded first plan item.
    self.memory = Memory.open(settings.memory_dir)
    report = await run_intake(session, self.memory, session.workdir, IntakeSettings(time_limit_sec=settings.intake_sec))
    await self._note(f"intake: {report.files_listed} files, {report.files_extracted} extracted, "
                     f"{len(report.failures)} not read, {report.seconds:.0f} s")
    seed_precedence_item(self.memory)

    # 3. The scripts' helper in the task container, and the tools (app tools are not built yet).
    await install_helper(session, root=settings.task_mem_dir)
    output = f"{session.workdir.rstrip('/')}/output"
    self.layer = ToolLayer(session, self.memory, settings.memory_dir, session.workdir, [output],
                           agent_mem_root=settings.task_mem_dir)
    if getattr(session, "mcp_servers", None):
      await self._note("this task offers app tools; they are not available in this build")

    # 4. The fixed opening of every request.
    self.opening = FixedOpening(instructions=instructions(settings.task_mem_dir), task_instruction=session.instruction,
                                file_overview=make_overview(self.memory, settings.overview_tokens),
                                memory_schema=self.memory.schema_text(), tools=openai_tools(self.layer.list_tools()))
    self.builder = ContextBuilder(limit_tokens=settings.context_limit)

  # ------------------------------------------------------------------------------------------ loop
  async def _loop(self) -> None:
    nudges = 0
    while True:
      # 1. The limits: calls and time (the cost limit is the model layer's).
      if self.calls >= self.settings.max_calls:
        self.outcome = "call limit"
        return
      left = self.session.time_left()
      if left is not None and left < self.settings.reserve_sec:
        self.outcome = "time limit"
        return

      # 2. One call.
      reply, call_id = await self._call(self.conversation)
      if reply is None:
        return
      self._remember(reply.message)

      # 3. No tool calls: a nudge, at most three in a row.
      if not reply.tool_calls:
        nudges += 1
        if nudges > MAX_NUDGES:
          self.outcome = "the model stopped without finishing"
          return
        self._remember({"role": "user", "content": NUDGE})
        continue
      nudges = 0

      # 4. Its tool calls, then a checkpoint; finish ends the loop.
      if await self._run_tools(reply, call_id):
        self.outcome = "finished"
        return
      self.memory.save_checkpoint({"calls": self.calls, "messages": "messages.jsonl"})

  async def _call(self, conversation: list[dict[str, Any]]) -> tuple[Any, str]:
    """Builds the request, logs the build, calls the model; None when the call gave no answer (a limit or error)."""
    # 1. The request, with the current state and summary last.
    views = self.memory.write_views({"calls": self.calls, "max_calls": self.settings.max_calls,
                                     "usd_spent": round(self.models.dollars_spent(), 2),
                                     "usd_limit": self.models.settings.usd_limit,
                                     "minutes_left": round((self.session.time_left() or 0) / 60)})
    with open(views.state_path, encoding="utf8") as f:
      state = f.read()
    with open(views.summary_path, encoding="utf8") as f:
      summary = f.read()
    built = self.builder.build(self.opening, conversation, state, summary)
    call_id = str(uuid.uuid4())
    await self.run_log.context_build(log.ContextBuild(
        call_id=call_id, size_tokens=built.size_tokens, limit_tokens=self.settings.context_limit,
        cuts=[log.ContextCut(kind=c.kind, target=c.target, chars=c.chars, reason=c.reason) for c in built.cuts]))

    # 2. The call (high thinking, every call).
    self.calls += 1
    reply = await self.models.call(ModelRequest(built.instructions, built.messages, f"loop step {self.calls}", "loop",
                                                self.settings.level, built.tools, call_id=call_id))
    if not reply.ok:
      self.outcome = OUTCOMES.get(reply.no_answer, f"error: {reply.no_answer}")
      return None, call_id
    return reply, call_id

  async def _run_tools(self, reply: Any, call_id: str) -> bool:
    """Runs each tool call; logs each to the run log; True when finish was called."""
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
      self._remember(message)
      await self.run_log.tool_call(log.ToolCall(call_id=call_id, tool_call_id=tool_call.id, tool=tool_call.name,
                                                outcome=status, result_chars=full, returned_chars=len(result_text),
                                                artifact_path=artifact, duration_s=round(time.monotonic() - started, 2),
                                                inputs=tool_call.args), returned_message=message)
      if result is not None and result.finished:
        finished, self.final_message = True, result.final_message
    return finished

  def _remember(self, message: dict[str, Any]) -> None:
    """Adds a message to the conversation and to messages.jsonl in memory's folder."""
    message = {**message, "role": message.get("role", "assistant")}
    self.conversation.append(message)
    with open(os.path.join(self.settings.memory_dir, "messages.jsonl"), "a", encoding="utf8") as f:
      f.write(json.dumps(message, default=str) + "\n")

  # ------------------------------------------------------------------------------------------ the end
  async def _deliverables_exist(self) -> bool:
    spec = await load_spec(self.memory, self.session, self.settings.memory_dir)
    await check(spec, self.session, self.memory)
    return any(d.status in ("built", "checked") for d in self.memory.deliverables())

  async def _last_chance(self) -> None:
    """One final call when a limit (not cost) stopped the loop and no deliverable exists; its tool calls are run."""
    if self.outcome not in ("call limit", "time limit", "the model stopped without finishing"):
      return
    left = self.session.time_left()
    if (left is not None and left < 120) or await self._deliverables_exist():
      return
    self._remember({"role": "user", "content": LAST_CHANCE})
    reply, call_id = await self._call(self.conversation)
    if reply is not None and reply.tool_calls:
      await self._run_tools(reply, call_id)

  async def _hand_in(self) -> None:
    """Zips rebuilt from their members, the deliverables checked, and the final message set."""
    spec = await load_spec(self.memory, self.session, self.settings.memory_dir)
    packed = await package(spec, self.session)
    report = await check(spec, self.session, self.memory)
    problems = "; ".join(f"{p.output}: {p.kind}" for p in report.problems[:10]) or "none"
    await self._note(f"hand-in: {len(packed)} zips rebuilt, {len(report.checked)} outputs checked, problems: {problems}")
    if not self.final_message:
      statuses = ", ".join(f"{d.name} ({d.status})" for d in self.memory.deliverables()) or "none recorded"
      self.final_message = f"The run ended ({self.outcome}). Deliverables: {statuses}."
    self.session.final_message = self.final_message

  async def _end(self) -> None:
    """The run log's end and the dev-run memory copy, whatever happened."""
    try:
      await self.run_log.end(log.RunEnd(time=now(), outcome=self.outcome, calls=0, input_tokens=0, cached_tokens=0,
                                        output_tokens=0, thinking_tokens=0, cost_usd=0.0))
      if self.memory is not None:
        self.memory.write_views({"calls": self.calls, "outcome": self.outcome})
        await copy_memory(self.run_log, self.memory)
    except Exception as exc:  # pylint: disable=broad-except
      await self._note(f"v6 end: {type(exc).__name__}: {exc}")
    if not self.final_message:
      self.final_message = f"The run ended ({self.outcome})."

  async def _note(self, text: str) -> None:
    try:
      await self.session.log(text)
    except Exception:  # pylint: disable=broad-except
      pass
