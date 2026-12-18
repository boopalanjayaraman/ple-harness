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
"""The safe image payload helper, used by Phase 4 and by view_image and view_page (PRD-V7S-03 §5).

Decision: pictures go to the model only inside a role "user" message, as Chat Completions image_url parts holding a
base64 PNG data URL. Never inside a role "tool" message: a tool result only says the picture follows
(prompts.IMAGE_FOLLOWS), and the harness adds the user message after all of that turn's tool results. One code path
(Chat Completions, the same client and model as every other call); Gemini's native inlineData is not used.
"""

from __future__ import annotations

import base64
from typing import Any


def image_part(png_path: str) -> dict[str, Any]:
  """One Chat Completions image part: the PNG as a data URL."""
  with open(png_path, "rb") as f:
    data = base64.b64encode(f.read()).decode("ascii")
  return {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}}


def user_image_message(text: str, pictures: list[tuple[str, str]]) -> dict[str, Any]:
  """A role "user" message: the text, then each picture after its own label text (which file and page it is), so
  the model cannot mix pictures up when it cites them. pictures: (label, PNG path) pairs."""
  content: list[dict[str, Any]] = [{"type": "text", "text": text}]
  for number, (label, path) in enumerate(pictures, 1):
    content += [{"type": "text", "text": f"Picture {number}: {label}"}, image_part(path)]
  return {"role": "user", "content": content}


def count_images(messages: list[dict[str, Any]]) -> int:
  """Pictures in a conversation (for the prompt-growth log)."""
  return sum(1 for m in messages if isinstance(m.get("content"), list)
             for part in m["content"] if isinstance(part, dict) and part.get("type") == "image_url")
