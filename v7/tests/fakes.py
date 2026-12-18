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
"""Offline test helpers: a scripted model (answers by phase or role, with finish reasons and usage) and synthetic task
files. No task content is used anywhere: every file here is made up."""

from __future__ import annotations

import json
import os
import tempfile
from typing import Any, Callable

os.environ.setdefault("MODEL_NAME", "test-model")
# common/llm.py makes its client at import: a dummy key and an address nothing listens on, so no test can reach a model.
os.environ.setdefault("OPENAI_API_KEY", "offline-test")
os.environ.setdefault("OPENAI_BASE_URL", "http://127.0.0.1:9/v1")

import openpyxl  # pylint: disable=wrong-import-position
import pymupdf  # pylint: disable=wrong-import-position

from v7.entities import V7Settings  # pylint: disable=wrong-import-position


class FakeModel:
  """Answers each call with handler(phase, request) -> {"text"|"tool_calls", "finish_reason", "usage"}."""

  def __init__(self, handler: Callable[[str, dict[str, Any]], dict[str, Any]]):
    self.handler = handler
    self.sent: list[dict[str, Any]] = []

  async def create(self, phase: str, **request: Any) -> dict[str, Any]:
    self.sent.append(json.loads(json.dumps({"phase": phase, **request})))   # a copy: the loop keeps appending
    entry = self.handler(phase, request) or {"text": "{}"}
    message: dict[str, Any] = {"role": "assistant", "content": entry.get("text", "")}
    if entry.get("tool_calls"):
      message["tool_calls"] = [{"id": f"c{len(self.sent)}_{n}", "type": "function",
                                "function": {"name": c["name"], "arguments": json.dumps(c.get("arguments", {}))}}
                               for n, c in enumerate(entry["tool_calls"])]
    usage = entry.get("usage", {"prompt_tokens": 1000, "completion_tokens": 200, "total_tokens": 1200,
                                "prompt_tokens_details": {"cached_tokens": 100},
                                "completion_tokens_details": {"reasoning_tokens": 50}})
    return {"choices": [{"message": message, "finish_reason": entry.get("finish_reason", "stop")}], "usage": usage}

  def phases(self) -> list[str]:
    return [s["phase"] for s in self.sent]


def user_text(request: dict[str, Any]) -> str:
  """The user message's text of a stateless request (string or text parts)."""
  content = request["messages"][-1]["content"]
  return content if isinstance(content, str) else " ".join(p.get("text", "") for p in content if isinstance(p, dict))


def settings_for(root: str, **changes: Any) -> V7Settings:
  settings = V7Settings(memory_dir=os.path.join(root, "mem"), task_mem_dir=os.path.join(root, "task_mem"),
                        log_dir=os.path.join(root, "logs"))
  for key, value in changes.items():
    setattr(settings, key, value)
  return settings


def make_pdf(path: str, pages: list[str], scanned: list[int] = (), drawing: list[int] = ()) -> None:
  """A PDF: text pages; a scanned page is a picture only; a drawing page has many lines and few words."""
  doc = pymupdf.open()
  for number, text in enumerate(pages, 1):
    page = doc.new_page()
    if number in scanned:
      pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 400, 400), False)
      pix.clear_with(200)
      page.insert_image(page.rect, pixmap=pix)
    elif number in drawing:
      for n in range(200):
        page.draw_line((20 + n * 2, 20), (20 + n * 2, 700))
      page.insert_text((40, 760), text[:40])
    else:
      y = 72
      for line in text.splitlines():
        page.insert_text((72, y), line)
        y += 14
  doc.save(path)


def make_png(path: str, size: int) -> None:
  pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, size, size), False)
  pix.clear_with(255)
  for x in range(0, size, 7):   # some content, so the file is not tiny when large
    for y in range(0, size, 11):
      pix.set_pixel(x, y, ((x * 3) % 256, (y * 5) % 256, (x + y) % 256))
  pix.save(path)


def make_rfi_workbook(path: str) -> None:
  book = openpyxl.Workbook()
  sheet = book.active
  sheet.title = "RFI Log"
  sheet.append(["RFI No", "Question", "Answer", "Cost", "Total"])
  sheet.append([1, "Is the conduit fill limit 40 percent for three or more conductors?",
                "Yes. Conduit fill shall not exceed 40% unless the run is under 600 mm long.", 1200, "=D2*2"])
  sheet.append([2, "May the cable tray be aluminium in the substation yard?",
                "No. Cable tray shall be hot-dip galvanized steel; aluminium is not allowed outdoors.", 3400,
                "=D3*2"])
  sheet.append([3, "Which fault level applies to the 13.8 kV bus?",
                "Use 25 kA for 2 seconds, except where the utility letter states a higher value.", 999, "=D4*2"])
  book.save(path)


def temp_root() -> str:
  return tempfile.mkdtemp(prefix="v7test-")
