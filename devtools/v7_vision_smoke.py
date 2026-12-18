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
"""Dev tool: the 1-PNG vision smoke test (PRD-V7S-03 §6.6), on the VM with the kit's model proxy. Never part of a
task run; costs a few cents (3 model calls).

  MODEL_PROXY_KEY must be in the environment (the kit's proxy at http://127.0.0.1:4000, as devtools/score.py's runs
  have). The picture is made up here: no task content.

It checks:
  1. Phase 4's path: the picture in a role "user" image_url part, through v6's model layer -> a vision note whose text
     matches the picture's words exactly.
  2. view_image's path: the model calls view_image; the tool result says the picture follows; the picture goes in a
     user message after it -> the model reads the words back.
  3. The usage the gateway sends: prompt_tokens, cached_tokens, reasoning_tokens, completion_tokens, total_tokens.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("MODEL_NAME", "gemini-4-argon")
os.environ["OPENAI_BASE_URL"] = "http://127.0.0.1:4000/v1"
os.environ["OPENAI_API_KEY"] = os.environ["MODEL_PROXY_KEY"]

import openai  # noqa: E402  pylint: disable=wrong-import-position
import pymupdf  # noqa: E402  pylint: disable=wrong-import-position

from v6.tests.local_session import LocalSession  # noqa: E402  pylint: disable=wrong-import-position
from v7 import prompts  # noqa: E402  pylint: disable=wrong-import-position
from v7.entities import V7Settings, VisionJob  # noqa: E402  pylint: disable=wrong-import-position
from v7.images import user_image_message  # noqa: E402  pylint: disable=wrong-import-position
from v7.intake.calls import IntakeCaller  # noqa: E402  pylint: disable=wrong-import-position
from v7.intake.vision import read_picture  # noqa: E402  pylint: disable=wrong-import-position
from v7.money import Meter  # noqa: E402  pylint: disable=wrong-import-position

LINES = ["PLE SMOKE 7Q4X", "TRANSFORMER T-12", "RATED 2,500 kVA AT 13.8 kV", "NOTE 3: GROUND GRID 4/0 AWG"]
OTHER = ["DECOY SHEET 9K2M", "PANEL LP-4", "42 CIRCUITS AT 208 V"]   # a second picture, to check labels keep them apart


def make_png(path: str, lines: list[str] = LINES) -> None:
  doc = pymupdf.open()
  page = doc.new_page(width=600, height=300)
  page.draw_rect(pymupdf.Rect(20, 20, 580, 280))
  for n, line in enumerate(lines):
    page.insert_text((50, 70 + 50 * n), line, fontsize=22)
  page.get_pixmap(matrix=pymupdf.Matrix(2, 2)).save(path)


def found(text: str) -> dict[str, bool]:
  return {line: line in (text or "") for line in LINES}


async def main() -> None:
  folder = tempfile.mkdtemp()
  png = os.path.join(folder, "smoke.png")
  make_png(png)
  decoy = os.path.join(folder, "decoy.png")
  make_png(decoy, OTHER)
  settings = V7Settings(memory_dir=folder, task_mem_dir=folder, log_dir="")
  meter = Meter(settings)

  # 1. Phase 4's path.
  caller = IntakeCaller(LocalSession("smoke", folder), settings, meter)
  note = await read_picture(caller, VisionJob(image_id=1, document_id=1, path="smoke.png", page=None,
                                              kind="standalone_image", png_path=png))
  record = meter.intake_records[-1]
  print("PHASE 4:", record.outcome, "| note:", json.dumps(note.__dict__ if note else None)[:600])
  print("PHASE 4 words found:", found(json.dumps(note.__dict__) if note else ""))
  print("PHASE 4 usage (raw):", json.dumps(record.raw_usage))

  # 2. view_image's path: a tool call, a tool result saying the picture follows, the picture in a user message.
  client = openai.AsyncOpenAI()
  tools = [{"type": "function", "function": {"name": "view_image", "description": prompts.VIEW_IMAGE_TOOL,
                                             "parameters": {"type": "object", "properties": {
                                                 "image_id": {"type": "integer"}}, "required": ["image_id"]}}}]
  messages = [{"role": "system", "content": "You are checking a picture tool."},
              {"role": "user", "content": "Call view_image with image_id 2 and with image_id 1 (two calls). Then "
                                          "copy every line of text in the picture labelled images.id 1 exactly, one "
                                          "per line, and nothing else."}]
  first = await client.chat.completions.create(model=os.environ["MODEL_NAME"], messages=messages, tools=tools,
                                               reasoning_effort="low", max_completion_tokens=4000)
  turn = first.choices[0].message.model_dump(exclude_none=True)
  calls = turn.get("tool_calls") or []
  print("VIEW_IMAGE call 1: tool calls:", [c["function"]["name"] for c in calls], "| usage:",
        json.dumps(first.usage.model_dump() if first.usage else {}))
  if not calls:
    return
  messages.append(turn)
  for call in calls:
    messages.append({"role": "tool", "tool_call_id": call["id"], "content": prompts.IMAGE_FOLLOWS})
  # Pictures in the order of the calls, each after its label (decision of Dec 18: labels keep pictures apart).
  by_id = {1: ("images.id 1, smoke.png", png), 2: ("images.id 2, decoy.png", decoy)}
  order = [json.loads(c["function"]["arguments"] or "{}").get("image_id") for c in calls]
  messages.append(user_image_message(prompts.IMAGES_MESSAGE, [by_id[i] for i in order if i in by_id]))
  print("VIEW_IMAGE pictures sent, in order:", order)
  second = await client.chat.completions.create(model=os.environ["MODEL_NAME"], messages=messages, tools=tools,
                                                reasoning_effort="low", max_completion_tokens=4000)
  text = second.choices[0].message.content or ""
  print("VIEW_IMAGE call 2: accepted | text:", json.dumps(text)[:400])
  print("VIEW_IMAGE words found:", found(text), "| decoy words in the answer (should be none):",
        [w for w in OTHER if w in text])
  print("VIEW_IMAGE call 2 usage:", json.dumps(second.usage.model_dump() if second.usage else {}))


if __name__ == "__main__":
  asyncio.run(main())
