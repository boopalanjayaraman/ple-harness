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

"""Conversation: one phase's conversation, kept small (PRD-2, "Keeping the model's memory small").

- Results go to disk: a tool result longer than PREVIEW characters is saved as a file in the working folder; the
  model sees its start and the file's name, and reads on with the `read` tool.
- A running summary: past FOLD_AT characters, or when the model says the conversation is too long, the older steps
  are folded into a short summary (one low-effort model call); the last KEEP steps stay in full.
- Fresh start per phase: each phase builds a new Conversation from the run's records (see phases.opening).
"""

from __future__ import annotations

from typing import Any

from .entities import ModelRequest, image_part

PREVIEW = 12000     # characters of a tool result shown in the conversation
FOLD_AT = 150_000   # characters of conversation before the older steps are folded
KEEP = 6            # steps kept in full when folding
FOLD_INSTRUCTIONS = ("Summarise these steps of an engineer's work for the engineer to carry on from: every decision "
                     "and finding, each number with its unit and source, the files that matter, and what is still "
                     "open. Plain text, at most 400 words.")


class Conversation:

  def __init__(self, state: Any, instructions: str, opening: str, label: str):
    self.state = state
    self.instructions = instructions   # the phase's system prompt
    self.opening = opening             # the first message: the task and the records so far
    self.label = label                 # e.g. "r1-design": names the saved results
    # One step is the model's turn followed by its tool results (and any page images). Steps are kept whole, so a
    # tool result is never separated from the call that asked for it.
    self.steps: list[list[dict[str, Any]]] = []
    self.summary = ""                  # the folded older steps
    self.saved = 0

  def messages(self) -> list[dict[str, Any]]:
    """The conversation after the instructions: the opening (with the summary, if any), then the steps."""
    opening = self.opening
    if self.summary:
      opening += f"\n\n# Your earlier steps in this phase, in short\n{self.summary}"
    return [{"role": "user", "content": opening}] + [message for step in self.steps for message in step]

  def add(self, message: dict[str, Any]) -> None:
    """The model's turn starts a new step; anything else joins the current step."""
    if message["role"] == "assistant" or not self.steps:
      self.steps.append([message])
    else:
      self.steps[-1].append(message)

  def add_user(self, text: str) -> None:
    self.add({"role": "user", "content": text})

  async def add_result(self, call_id: str, text: str) -> None:
    """A tool's result; a long one is saved to a file and only its start is shown."""
    if len(text) > PREVIEW:
      self.saved += 1
      path = self.state.path("results", f"{self.label}-{self.saved}.txt")
      await self.state.session.write_file(path, text)
      text = text[:PREVIEW] + f"\n[... {len(text) - PREVIEW:,} more characters, saved as {path}]"
    self.add({"role": "tool", "tool_call_id": call_id, "content": text})

  def add_images(self, images: list[bytes]) -> None:
    self.add({"role": "user", "content": [{"type": "text", "text": "The page(s) you asked to see:"}]
              + [image_part(png) for png in images]})

  def size(self) -> int:
    return len(self.instructions) + len(str(self.messages()))

  async def fold(self, models: Any, phase: str, too_long: bool = False) -> bool:
    """Folds the older steps into the summary. Returns whether anything was folded.

    Normally only once the conversation passes FOLD_AT, keeping the last KEEP steps. When the model has said the
    conversation is too long (`too_long`), half the steps are folded, whatever the size.
    """
    if (not too_long and self.size() < FOLD_AT) or len(self.steps) < 2:
      return False

    # Split: the older steps go into the summary, the newer ones stay in full.
    keep = KEEP if len(self.steps) > KEEP and not too_long else len(self.steps) // 2
    old, self.steps = self.steps[:-keep], self.steps[-keep:]

    # Summarise the older steps (images left out), adding to the summary so far.
    text = "\n".join(f"{m['role']}: {str(m.get('content') or m.get('tool_calls'))[:800]}"
                     for step in old for m in step if not isinstance(m.get("content"), list))
    request = ModelRequest.question(FOLD_INSTRUCTIONS, f"Summary so far:\n{self.summary}\n\nSteps:\n{text[:100000]}",
                                    label=f"{self.label} fold", phase=phase, level="low")
    reply = await models.call(request)
    if reply.ok and reply.text:
      self.summary = reply.text
    else:   # the summary call failed: say what was dropped, and go on
      self.summary += f"\n({len(old)} earlier steps were dropped to save space)"

    # Page images are sent once: in the kept steps, all but the latest are replaced by a note.
    for step in self.steps[:-1]:
      for message in step:
        if isinstance(message.get("content"), list):
          message["content"] = "[page image no longer shown: view the page again if needed]"
    return True
