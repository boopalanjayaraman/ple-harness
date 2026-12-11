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

"""RunLog: writes one run's log (FORMAT.md, beside this file). One instance per run, made at the start of the run.

Decisions:
  - Content (requests, replies, messages, tool lists, tool inputs and results) is written only when the content
    switch file exists; git ignores that file, so a submitted entry can never turn it on. Without it, only numbers
    are written, and every purpose label is made here from the role and step number, never model-written text.
  - Each message and tool list is written once, under an id made from its exact JSON text.
  - The run_end totals are the sums of the model_call records this writer wrote, so they always agree.
  - A record that cannot be written is skipped: logging never stops the run. The run end is the exception: when it
    can't be written (after a platform cancel the task bridge refuses every file write, and the log lives in the
    task container), it is sent as a progress message instead, which still reaches the evaluator until the socket
    closes; the local scoring tool puts it back into the log (RUN_END_PREFIX). Numbers only, as in the log.
"""

from __future__ import annotations

import dataclasses
import datetime
import hashlib
import json
import os
import uuid
from typing import Any

from .entities import BudgetRecord, ContextBuild, Graded, ModelCall, PlanRecord, RunEnd, RunStart, SolveRecord, ToolCall

FORMAT_VERSION = 4
RUN_END_PREFIX = "runlog run_end "   # a run end sent as a progress message, when the log can't take it
# Fields written under their OpenTelemetry names (GenAI semantic conventions); the others keep their own names.
OTEL_NAMES = {"model": "gen_ai.request.model", "input_tokens": "gen_ai.usage.input_tokens",
              "output_tokens": "gen_ai.usage.output_tokens"}


def now() -> str:
  """The time now, ISO 8601 UTC."""
  return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds")


def text_id(text: str) -> str:
  """A short id made from a text's exact characters: the same text always gets the same id."""
  return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:20]


def request_hash(messages: list[dict[str, Any]]) -> str:
  """SHA-256 of json.dumps(messages) with Python's defaults (FORMAT.md)."""
  return hashlib.sha256(json.dumps(messages).encode("utf-8", "surrogatepass")).hexdigest()


class RunLog:

  def __init__(self, session: Any, folder: str, content_switch_path: str):
    """session: writes the file (its write_file); folder: where the log goes; content_switch_path: the file whose
    presence allows content."""
    # 1. The run's id and file.
    self._run_id = str(uuid.uuid4())
    self.path = f"{folder.rstrip('/')}/{self._run_id}.runlog.jsonl"
    self.session = session

    # 2. Content only when the switch file exists (see the decision above).
    self._content_allowed = os.path.isfile(content_switch_path)

    # 3. What has been written: stored message and tool-list ids, the step count, the running totals.
    self.stored: set[str] = set()
    self.seq = 0
    self.totals = {"calls": 0, "input_tokens": 0, "cached_tokens": 0, "output_tokens": 0, "thinking_tokens": 0,
                   "cost_usd": 0.0}

  @property
  def run_id(self) -> str:
    return self._run_id

  @property
  def content_allowed(self) -> bool:
    return self._content_allowed

  # ------------------------------------------------------------------------------------------ records
  async def start(self, start: RunStart) -> None:
    start.content_logged = self._content_allowed
    await self._write("run_start", start)

  async def context_build(self, build: ContextBuild) -> None:
    await self._write("context_build", build)

  async def model_call(self, call: ModelCall, messages: list[dict[str, Any]] | None = None,
                       tools: list[dict[str, Any]] | None = None) -> None:
    """Writes one model_call record: with content allowed, its messages and tools are stored once and referred to by
    id; otherwise the numbers only, under a generic purpose label."""
    # 1. Its number in the run: given, or the next one.
    self.seq = call.seq if call.seq else self.seq + 1
    call.seq = self.seq

    # 2. Content, or none.
    if self._content_allowed and messages is not None:
      call.message_ids = [await self._store("message", "message_id", m) for m in messages]
      call.tools_id = await self._store("tools", "tools_id", tools) if tools else ""
      call.request_sha256 = request_hash(messages)
    else:
      call.purpose = f"{call.role} step {call.seq}"
      call.message_ids, call.tools_id, call.request_sha256, call.reply = [], "", "", {}

    # 3. The running totals, then the record.
    self.totals["calls"] += 1
    for key in ("input_tokens", "cached_tokens", "output_tokens", "thinking_tokens", "cost_usd"):
      self.totals[key] += getattr(call, key)
    await self._write("model_call", call)

  async def tool_call(self, call: ToolCall, returned_message: dict[str, Any] | None = None) -> None:
    """Writes one tool_call record; with content allowed, also stores the message the model got back."""
    if self._content_allowed and returned_message is not None:
      call.returned_message_id = await self._store("message", "message_id", returned_message)
    elif not self._content_allowed:
      call.inputs, call.returned_message_id = {}, ""
    await self._write("tool_call", call)

  async def plan(self, plan: PlanRecord) -> None:
    """Writes one plan record; in a submission its counts only (plan text is model content)."""
    if not self._content_allowed:
      plan.problems, plan.approach, plan.items = [], "", []
    await self._write("plan", plan)

  async def budget(self, budget: BudgetRecord) -> None:
    """Writes one budget record; in a submission its numbers, kinds and ids only (gap words and work items are task
    content)."""
    if not self._content_allowed:
      budget.gaps = [{"kind": g.get("kind", ""), "item_id": g.get("item_id", "")} for g in budget.gaps]
      budget.chosen = [{"item_id": c.get("item_id", ""), "cap": c.get("cap", 0)} for c in budget.chosen]
      budget.note = ""
    await self._write("budget", budget)

  async def solve(self, solve: SolveRecord) -> None:
    """Writes one solve record; in a submission its numbers, ids, status and durations only."""
    if not self._content_allowed:
      solve.purpose, solve.inputs, solve.results, solve.printed, solve.script, solve.diagnostics = "", [], [], "", "", ""
    await self._write("solve", solve)

  async def end(self, end: RunEnd) -> None:
    """Writes the run_end record, with the totals of the model calls this writer wrote."""
    for key, value in self.totals.items():
      setattr(end, key, round(value, 6) if key == "cost_usd" else value)
    line = self._line({"record": "run_end", **self._fields(end)})
    if not await self._append_line(line):
      await self._send_as_message(line)

  # ------------------------------------------------------------------------------------------ writing
  async def _store(self, record: str, id_field: str, content: Any) -> str:
    """Writes a message or tool list the first time it is seen; gives back its id."""
    content_id = text_id(json.dumps(content))
    if content_id not in self.stored:
      self.stored.add(content_id)
      await self._append({"record": record, id_field: content_id, ("message" if record == "message" else "tools"): content})
    return content_id

  async def _write(self, record: str, entity: Any) -> None:
    """One record from an entity, with the OpenTelemetry names where they exist."""
    await self._append({"record": record, **self._fields(entity)})

  @staticmethod
  def _fields(entity: Any) -> dict[str, Any]:
    return {OTEL_NAMES.get(k, k): v for k, v in dataclasses.asdict(entity).items()}

  def _line(self, record: dict[str, Any]) -> str:
    return json.dumps({"run_id": self._run_id, "format_version": FORMAT_VERSION, **record}) + "\n"

  async def _append(self, record: dict[str, Any]) -> None:
    await self._append_line(self._line(record))

  async def _append_line(self, line: str) -> bool:
    """Appends one line to the log; False when it couldn't be written."""
    try:
      await self.session.write_file(self.path, line, append=True)
      return True
    except Exception:  # pylint: disable=broad-except
      return False

  async def _send_as_message(self, line: str) -> None:
    """The line as a progress message, the one way out left after a platform cancel."""
    try:
      await self.session.log(RUN_END_PREFIX + line.strip())
    except Exception:  # pylint: disable=broad-except
      pass


def append_graded(log_path: str, graded: Graded) -> None:
  """Appends the graded record to a finished run's log (the local scoring tool, on this machine)."""
  # 1. The run's id, from the log's first readable line.
  run_id = ""
  with open(log_path, encoding="utf8") as f:
    for line in f:
      try:
        run_id = json.loads(line).get("run_id", "")
        break
      except ValueError:
        continue

  # 2. The record.
  record = {"run_id": run_id, "format_version": FORMAT_VERSION, "record": "graded", **dataclasses.asdict(graded)}
  with open(log_path, "a", encoding="utf8") as f:
    f.write(json.dumps(record) + "\n")
