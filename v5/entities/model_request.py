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

"""ModelRequest: everything one model call needs (PRD-1, "It takes")."""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from typing import Any

THINKING_LEVELS = ("low", "medium", "high")


def image_part(png: bytes) -> dict[str, Any]:
  """A PNG page as one part of a message, in the form the model gateway takes."""
  return {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}}


@dataclass
class ModelRequest:
  instructions: str                 # the system prompt: who the model is and what this step must do
  messages: list[dict[str, Any]]    # the conversation after the instructions (OpenAI chat format)
  label: str                        # names the step in the log, e.g. "requirements step 3"
  phase: str                        # the phase whose cost this call counts towards
  level: str                        # how hard the model thinks: low, medium or high
  tools: list[dict[str, Any]] = field(default_factory=list)   # tools the model may call (none: it answers in words)
  images: list[bytes] = field(default_factory=list)           # PNG pages shown after the last message

  @classmethod
  def question(cls, instructions: str, question: str, *, label: str, phase: str, level: str,
               images: list[bytes] | None = None) -> ModelRequest:
    """A one-off question (no conversation, no tools), optionally with page images."""
    return cls(instructions, [{"role": "user", "content": question}], label, phase, level, images=images or [])

  def check(self) -> None:
    """Raises ValueError for a request the model layer must not send. Every call states its thinking level."""
    if self.level not in THINKING_LEVELS:
      raise ValueError(f"thinking level must be one of {THINKING_LEVELS}, not {self.level!r}")

  def to_messages(self) -> list[dict[str, Any]]:
    """The full message list sent to the model: the instructions, the conversation, then any images."""
    messages = [{"role": "system", "content": self.instructions}] + self.messages
    if self.images:
      parts = [{"type": "text", "text": "The page images:"}] + [image_part(png) for png in self.images]
      messages.append({"role": "user", "content": parts})
    return messages

  def size_chars(self) -> int:
    """The size of the question, in characters (images not counted), for the log."""
    return len(self.instructions) + sum(len(str(m.get("content") or "")) for m in self.messages)
