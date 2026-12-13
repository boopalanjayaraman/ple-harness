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

"""ContextBuilder: the context builder's contract (PRD-7).

Order of every request: the fixed opening (a system message with the instructions and the memory schema, then a
user message with the task's instruction and the file overview: identical byte for byte, so it is cached); the
conversation, with older tool results cut; then one user message with state.json and summary.md (they change every
step, so they go last).

Decisions:
  - Cutting is done by code, never by asking the model: when the request would pass the limit (100,000 tokens to
    start), the oldest tool results are replaced by one-line stubs until it is under the target (about 70% of the
    limit), so cuts are rare and large.
  - Never cut: the fixed opening, the model's own messages, the last two steps in full, state and summary.
  - A tool call and its result are always kept or stubbed together (a stub replaces the result's text only).
  - Stable cuts: once stubbed, a result stays stubbed in every later request (the builder remembers its stubs and
    the steps it dropped).
  - Still too long after every allowed stub (rare): drop the oldest whole steps, which summary.md covers.
  - The conversation record itself is never changed; the builder only decides what goes into each request.
  - A step is one assistant message and the tool results that answer it.
  - The size estimate is calibrated on the previous call's real input count (tokens per character of that request),
    padded by 10%. In the $2 run, characters / 4 overstated the real size up to 2.6 times late in the run (each turn
    carries its reasoning twice and its signatures, which count far less than text), so the builder cut at 40-50k
    real tokens; calibrated on the call before, the estimate stayed within 0.93-1.30 of the real size on all 34
    calls. Before the first answer of a builder, characters / 4 with the margin.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .entities import BuiltRequest, Cut, FixedOpening

CHARS_PER_TOKEN = 4
SAFETY_MARGIN = 1.10   # the character estimate is padded by 10%, as estimates run low on numbers and code
SAVED_AT = re.compile(r"saved at (\S+)")


class ContextBuilder:

  def __init__(self, limit_tokens: int = 100_000, target_share: float = 0.70, keep_steps: int = 2,
               count_tokens: Any = None):
    """count_tokens: the models part's token count, if it has one; else about 4 characters per token, with a margin."""
    self.limit_tokens = limit_tokens
    self.target_tokens = int(limit_tokens * target_share)
    self.keep_steps = keep_steps
    self.count_tokens = count_tokens
    self.stubbed: dict[str, str] = {}   # tool call id -> its stub, kept for every later request
    self.dropped_steps = 0              # the oldest steps dropped so far, kept dropped
    self.tokens_per_char: float | None = None   # from the last call's real input count; None until one is known
    self.last_chars = 0                 # the size in characters of the last request built

  def build(self, opening: FixedOpening, conversation: list[dict[str, Any]], state_json: str,
            summary_md: str) -> BuiltRequest:
    """The request for the next call: messages in order, its estimated size, and the cuts made for it."""
    # 1. The fixed parts: the opening, and the state at the end.
    #    An opening with no task instruction or file overview (the plan step with V6_PLAN2: its brief carries them)
    #    sends no task message, and one without state sends none at the end.
    instructions = "\n\n".join(p for p in (opening.instructions, opening.memory_schema) if p)
    packages = f"\n\n# Python packages in the task's container\n{opening.task_packages}" if opening.task_packages else ""
    files = f"\n\n# Task files\n{opening.file_overview}" if opening.file_overview else ""
    task = [{"role": "user", "content": f"# The task's instruction, word for word\n{opening.task_instruction}"
                                        f"{files}{packages}"}] if opening.task_instruction or opening.file_overview else []
    state = [{"role": "user", "content": f"# state.json\n{state_json}\n\n# summary.md\n{summary_md}"}] \
        if opening.with_state else []

    # 2. The conversation as steps, with the stable cuts made before applied again.
    steps = split_steps(conversation)
    cuts: list[Cut] = []
    kept = steps[self.dropped_steps:]

    def request() -> list[dict[str, Any]]:
      return task + [self._with_stubs(m) for step in kept for m in step] + state

    def size(messages: list[dict[str, Any]]) -> int:
      return self._estimate(instructions, messages, opening.tools)

    # 3. Over the limit: stub the oldest results (not in the last steps) until under the target.
    if size(request()) > self.limit_tokens:
      for message in [m for step in kept[:-self.keep_steps or None] for m in step]:
        if size(request()) <= self.target_tokens:
          break
        if message.get("role") == "tool" and message.get("tool_call_id") not in self.stubbed:
          cuts.append(self._stub(message, size(request())))

    # 4. Still over (rare): drop the oldest whole steps, keeping the last ones.
    while size(request()) > self.limit_tokens and len(kept) > self.keep_steps:
      dropped = kept.pop(0)
      self.dropped_steps += 1
      cuts.append(Cut(kind="drop", target=f"step {self.dropped_steps}",
                      chars=len(json.dumps(dropped)), reason="over the limit after every allowed stub"))

    messages = request()
    self.last_chars = self._chars(instructions, messages, opening.tools)
    return BuiltRequest(instructions=instructions, messages=messages, tools=opening.tools,
                        size_tokens=size(messages), cuts=cuts)

  def _with_stubs(self, message: dict[str, Any]) -> dict[str, Any]:
    """The message as sent: a stubbed tool result's text replaced by its stub (the record is not changed)."""
    stub = self.stubbed.get(message.get("tool_call_id", "")) if message.get("role") == "tool" else None
    return {**message, "content": stub} if stub is not None else message

  def _stub(self, message: dict[str, Any], size_before: int) -> Cut:
    """Replaces a tool result by a one-line stub, from now on."""
    text = str(message.get("content") or "")
    saved = SAVED_AT.search(text)
    where = f"full result saved at {saved.group(1)}" if saved else "read or rerun it if needed"
    self.stubbed[message["tool_call_id"]] = f"[older tool result cut to save space: {len(text):,} characters; {where}]"
    return Cut(kind="stub", target=message["tool_call_id"], chars=len(text),
               reason=f"request at {size_before:,} tokens, over the {self.limit_tokens:,} limit; cutting to "
                      f"{self.target_tokens:,}")

  def observe(self, real_input_tokens: int) -> None:
    """The last request's real size, as the gateway counted it: calibrates the next estimates."""
    if real_input_tokens > 0 and self.last_chars > 0:
      self.tokens_per_char = real_input_tokens / self.last_chars

  @staticmethod
  def _chars(instructions: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> int:
    return len(instructions) + len(json.dumps(messages)) + len(json.dumps(tools))

  def _estimate(self, instructions: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> int:
    """The request's size in tokens: the models part's count if given; else calibrated on the last call's real
    count; else characters / 4; with a margin."""
    if self.count_tokens is not None:
      return int(self.count_tokens(instructions + json.dumps(messages) + json.dumps(tools)))
    chars = self._chars(instructions, messages, tools)
    per_char = self.tokens_per_char if self.tokens_per_char is not None else 1 / CHARS_PER_TOKEN
    return int(chars * per_char * SAFETY_MARGIN)


def split_steps(conversation: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
  """The conversation as steps: each assistant message with the messages after it, up to the next assistant message."""
  steps: list[list[dict[str, Any]]] = []
  for message in conversation:
    if message.get("role") == "assistant" or not steps:
      steps.append([])
    steps[-1].append(message)
  return steps
