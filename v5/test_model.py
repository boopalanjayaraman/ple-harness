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

"""TestModel: replays prepared answers, so the whole harness runs for free and offline (PRD-1, requirement 9).

It answers in the same shape as the real model's gateway (an OpenAI chat completion), so the model layer treats both
the same way. A script is a list of entries; each call takes the first unused entry for its phase (an entry with no
"phase" fits any phase). An entry gives one of:
  {"text": "..."}                                            an answer in words
  {"tool_calls": [{"name": "read", "arguments": {...}}]}     tool calls
  {"error": {"status": 503}}                                 a failure (status null: a dropped connection)
and optionally "usage": {"input": n, "cached": n, "output": n}, or "gateway_usage": the usage as a gateway sends
it. With no entry left, it answers with a short text,
which ends any tool loop.
"""

from __future__ import annotations

import json
import os
from typing import Any

V5_FOLDER = os.path.dirname(os.path.abspath(__file__))


class ScriptedFailure(Exception):
  """A failure the script asked for; `status_code` like the real client's errors."""

  def __init__(self, status: int, message: str):
    super().__init__(message)
    self.status_code = status


class TestModel:

  def __init__(self, script: list[dict[str, Any]]):
    self.script = list(script)
    self.sent: list[dict[str, Any]] = []   # every request sent, for tests to look at

  @classmethod
  def from_file(cls, path: str) -> TestModel:
    if path and not os.path.isabs(path):
      path = os.path.join(V5_FOLDER, path)
    if not path:
      return cls([])
    with open(path, encoding="utf8") as f:
      return cls(json.load(f))

  async def create(self, phase: str, **request: Any) -> dict[str, Any]:
    self.sent.append({"phase": phase, **request})

    # Take the next entry for this phase.
    entry = next((e for e in self.script if e.get("phase", phase) == phase), None)
    if entry is None:
      entry = {"text": "(test model: nothing scripted)"}
    else:
      self.script.remove(entry)

    # A scripted failure.
    if "error" in entry:
      status = entry["error"].get("status")
      if status is None:
        raise ConnectionError("scripted dropped connection")
      raise ScriptedFailure(status, entry["error"].get("message", "scripted failure"))

    # An answer, shaped like the gateway's.
    message: dict[str, Any] = {"role": "assistant", "content": entry.get("text", "")}
    if entry.get("tool_calls"):
      message["tool_calls"] = [
          {"id": f"call{len(self.sent)}_{n}", "type": "function",
           "function": {"name": c["name"], "arguments": json.dumps(c.get("arguments", {}))}}
          for n, c in enumerate(entry["tool_calls"])]
    # "gateway_usage" gives the usage exactly as a gateway would send it, to test how its counts are read.
    usage = entry.get("usage", {})
    gateway_usage = entry.get("gateway_usage") or {
        "prompt_tokens": usage.get("input", 0), "completion_tokens": usage.get("output", 0),
        "prompt_tokens_details": {"cached_tokens": usage.get("cached", 0)}}
    return {"choices": [{"message": message}], "usage": gateway_usage}
