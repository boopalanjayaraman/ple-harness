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

"""CallTrace: the dev-run call log, in the run log viewer's trace format, version 1 (run-log-viewer/FORMAT.md).

One file per run (<run id>.trace.jsonl), one JSON record per line, appended as the run goes: a run_start record,
every message and tool list once (by id), one call record per model call (the ids of the messages it sent, the
reply, the numbers), one tool record per tool call, and a run_end record.

Decisions:
  - Dev runs only, and impossible to switch on in an entry: it is on only when the file v6/dev_trace.json exists.
    Git ignores that file, so it is never in a commit, and the competition builds an entry from the commit. The
    scoring tool (devtools/score.py) writes it into its own copy of the entry. No setting in submission.yaml can
    turn it on. The competition forbids storing task content, which this log holds.
  - A message is stored once, under an id made from its exact text, so a call lists its messages by id and the log
    stays small although every call repeats the conversation.
  - A call record also holds the SHA-256 of the exact message list sent, so the viewer can confirm that the request
    it rebuilds from the stored messages is the one that was sent, character for character.
  - Logging never stops the run: a record that cannot be written is skipped.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import uuid
from typing import Any

SWITCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dev_trace.json")
FORMAT_VERSION = 1


def now() -> str:
  """The time now, as an ISO 8601 UTC string."""
  return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds")


def text_id(text: str) -> str:
  """A short id made from a text's exact characters: the same text always gets the same id."""
  return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:20]


class CallTrace:

  def __init__(self, session: Any, path: str, run_id: str):
    self.session = session
    self.path = path
    self.run_id = run_id
    self.seq = 0                 # the number of the latest model call
    self.last_call_id = ""       # the call whose tool calls are being run
    self.fold_note = ""          # set when the conversation was cut or summarised; goes on the next call
    self.stored: set[str] = set()   # ids of the messages and tool lists already in the file

  @classmethod
  def open(cls, session: Any) -> CallTrace | None:
    """The trace for this run, or None when the switch file is absent (always, in a submitted entry)."""
    # 1. Off unless the switch file exists (see the decision above).
    if not os.path.isfile(SWITCH):
      return None

    # 2. The switch file names the folder to write in; the run gets a new id.
    with open(SWITCH, encoding="utf8") as f:
      folder = json.load(f)["dir"]
    run_id = str(uuid.uuid4())
    return cls(session, f"{folder}/{run_id}.trace.jsonl", run_id)

  # ------------------------------------------------------------------------------------------ records
  async def start(self, harness: str, model: str, settings: dict[str, Any]) -> None:
    """The run header: who ran, with which model, settings and limits."""
    task = self.session.task if isinstance(getattr(self.session, "task", None), dict) else {}
    await self._write({"record": "run_start", "format_version": FORMAT_VERSION, "time": now(),
                       "task": task.get("id") or task.get("task_id") or "", "harness": harness,
                       "gen_ai.request.model": model, "settings": settings,
                       "limits": getattr(self.session, "limits", {}) or {}})

  async def call(self, request: Any, reply: Any, record: Any, started: str, ended: str) -> None:
    """One model call: the ids of what was sent, what came back, and its numbers."""
    # 1. The messages and tools sent, each stored once.
    messages = request.to_messages()
    message_ids = [await self._store_message(m) for m in messages]
    tools_id = await self._store_tools(request.tools) if request.tools else ""

    # 2. The call record.
    self.seq += 1
    self.last_call_id = str(uuid.uuid4())
    tool_calls = [{"id": c.id, "name": c.name, "arguments": c.args} for c in reply.tool_calls]
    await self._write({
        "record": "call", "call_id": self.last_call_id, "seq": self.seq,
        "role": request.phase, "purpose": request.label, "start_time": started, "end_time": ended,
        "duration_s": record.seconds, "outcome": record.outcome, "retries": record.retries,
        "fold_before": self.fold_note,
        "request": {"message_ids": message_ids, "tools_id": tools_id, "level": request.level,
                    "tool_choice": request.tool_choice,
                    "sha256": hashlib.sha256(json.dumps(messages).encode("utf-8", "surrogatepass")).hexdigest()},
        "reply": {"text": reply.text, "tool_calls": tool_calls, "finish_reason": reply.finish_reason},
        "gen_ai.usage.input_tokens": record.input_tokens, "gen_ai.usage.output_tokens": record.output_tokens,
        "cached_input_tokens": record.cached_tokens, "thinking_tokens": record.thinking_tokens,
        "cost_usd": record.dollars, "raw_usage": record.raw_usage})
    self.fold_note = ""

  async def tool(self, name: str, arguments: Any, message: dict[str, Any], full_chars: int, started: str,
                 seconds: float) -> None:
    """One tool call the model made: its inputs, its full result size, and what the model got back."""
    # 1. What the model got back is a message of the conversation, stored once.
    message_id = await self._store_message(message)

    # 2. The tool record, linked to the call that asked for it.
    returned = len(message.get("content") or "")
    path = arguments.get("path", "") if name == "write_file" and isinstance(arguments, dict) else ""
    await self._write({"record": "tool", "call_id": self.last_call_id, "call_seq": self.seq, "name": name,
                       "arguments": arguments, "start_time": started, "duration_s": round(seconds, 2),
                       "result_chars": full_chars, "returned_chars": returned, "clipped": full_chars > returned,
                       "message_id": message_id, "wrote_file": path})

  def note_fold(self, note: str) -> None:
    """Marks the next call as made after the conversation was cut or summarised."""
    self.fold_note = note

  async def end(self, outcome: str, final_message: str) -> None:
    """The run footer."""
    await self._write({"record": "run_end", "time": now(), "outcome": outcome, "calls": self.seq,
                       "final_message": final_message or "", "final_message_chars": len(final_message or "")})

  # ------------------------------------------------------------------------------------------ storage
  async def _store_message(self, message: dict[str, Any]) -> str:
    """Stores a message the first time it is seen; returns its id."""
    text = json.dumps(message)
    message_id = text_id(text)
    if message_id not in self.stored:
      self.stored.add(message_id)
      await self._write({"record": "message", "message_id": message_id, "message": message})
    return message_id

  async def _store_tools(self, tools: list[dict[str, Any]]) -> str:
    """Stores a tool list the first time it is seen; returns its id."""
    tools_id = text_id(json.dumps(tools))
    if tools_id not in self.stored:
      self.stored.add(tools_id)
      await self._write({"record": "tools", "tools_id": tools_id, "tools": tools})
    return tools_id

  async def _write(self, record: dict[str, Any]) -> None:
    """Appends one record, stamped with the run id."""
    line = json.dumps({"run_id": self.run_id, **record}) + "\n"
    try:
      await self.session.write_file(self.path, line, append=True)
    except Exception:  # pylint: disable=broad-except
      pass
