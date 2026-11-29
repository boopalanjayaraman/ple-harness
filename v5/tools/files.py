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

"""files: list the task's files, search the index, read chosen pages. The index is built by Prepare with the shared
extractor (v5/engkit.py, run in the task container); a file not in it (a deliverable, a saved result) is read
directly."""

from __future__ import annotations

import re
import shlex
from typing import Any

from ..entities import Tool, ToolResult
from . import param

READ_CHARS = 12000


def engkit(state: Any, *args: str) -> str:
  """The shell command that runs the extractor in the task container."""
  return (f"ENGKIT_OUT={shlex.quote(state.path('eng'))} python3 -I {shlex.quote(state.path('engkit.py'))} "
          + " ".join(shlex.quote(a) for a in args))


async def list_files(state: Any, args: dict[str, Any]) -> ToolResult:
  """Lists the indexed files with their status flags and titles."""
  pattern = args.get("pattern") or ""
  rows = [f"{d['path']} [{','.join(d['flags'])}] {d.get('title', '')[:90]}" for d in state.docs
          if re.search(re.escape(pattern), d["path"], re.I)]
  return ToolResult("\n".join(rows) or "no files match")


async def search(state: Any, args: dict[str, Any]) -> ToolResult:
  """Searches every document's extracted text, through the extractor."""
  try:
    re.compile(args["pattern"])
  except re.error as exc:
    return ToolResult(f"error: not a valid regular expression ({exc})")
  out = await state.sh(engkit(state, "search", args["pattern"], *([args["path"]] if args.get("path") else [])))
  return ToolResult(out.strip() or "no matches")


async def read(state: Any, args: dict[str, Any]) -> ToolResult:
  """Reads a document's text (or any file), in parts of READ_CHARS characters."""
  path, pages, offset = args["path"], str(args.get("pages") or ""), int(args.get("offset") or 0)
  text = await state.sh(engkit(state, "text", state.resolve(path), *([pages] if pages else [])))
  part = text[offset:offset + READ_CHARS]
  more = f"\n[{len(text) - offset - READ_CHARS:,} more characters: read again with offset " \
         f"{offset + READ_CHARS}]" if offset + READ_CHARS < len(text) else ""
  return ToolResult(part + more)


TOOLS = [
    Tool("list_files", "List the task's files with their status flags (superseded, cancelled, ...) and titles, "
         "optionally only paths containing some text.", {"pattern": param("text the path contains")}, [], list_files),
    Tool("search", "Search every document's text for a regular expression (case-insensitive): each hit with its "
         "document, page and surrounding words.",
         {"pattern": param("a regular expression"), "path": param("only documents whose path contains this")}, ["pattern"],
         search),
    Tool("read", "Read a document's text, all of it or some pages ('3', '3-5'), or any other file (a deliverable, a "
         "saved result). Long text comes in parts: pass offset to go on.",
         {"path": param("the file"), "pages": param("pages"), "offset": param("start at this character", "integer")}, ["path"],
         read),
]
