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

"""ModelRequest: everything one model call needs (from v5's model layer)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

THINKING_LEVELS = ("low", "medium", "high")


@dataclass
class ModelRequest:
  instructions: str                 # the system prompt: who the model is and what this step must do
  messages: list[dict[str, Any]]    # the conversation after the instructions (OpenAI chat format)
  label: str                        # names the step in the log, e.g. "work step 3"
  phase: str                        # the phase whose cost this call counts towards
  level: str                        # how hard the model thinks: low, medium or high
  tools: list[dict[str, Any]] = field(default_factory=list)   # tools the model may call (none: it answers in words)
  tool_choice: str = ""             # "none": the tools stay listed, but the model must answer in words (wrap-up)
  call_id: str = ""                 # the run log's id for this call, made by the loop (links context builds and tools)
  plan_item: str = ""               # the plan item the call's stretch works on, for the run log
  round: int = 0                    # the improvement round (0 for pass 1), for the run log
  # The budget as the call saw it, for the run log (PRD-9, PRD-13):
  pass_name: str = ""               # draft, round N, final assembly
  item_calls_left: int = 0          # the item's calls left before this call (0 outside an item)
  pass1_usd_left: float = 0.0       # what was left of pass 1's ceiling
  usd_left: float = 0.0             # money left for new work
  minutes_left: float = 0.0         # minutes until new work stops

  def check(self) -> None:
    """Raises ValueError for a request the model layer must not send. Every call states its thinking level."""
    if self.level not in THINKING_LEVELS:
      raise ValueError(f"thinking level must be one of {THINKING_LEVELS}, not {self.level!r}")

  def to_messages(self) -> list[dict[str, Any]]:
    """The full message list sent to the model: the instructions, then the conversation."""
    return [{"role": "system", "content": self.instructions}] + self.messages

  def size_chars(self) -> int:
    """The size of the question, in characters, for the log."""
    return len(self.instructions) + sum(len(str(m.get("content") or "")) for m in self.messages)
