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
"""Workplace app tools: each task MCP server's tools passed to the worker as they are (PRD-V7S-01 item 9), and the
read-only ones to the verifier (decision 7e).

Decisions:
  - Read-only means the server marks the tool readOnlyHint = true, or, when the server says nothing, its name starts
    with a read-only verb (get_, list_, read_, search_, fetch_, find_, describe_, check_, query_). A tool marked
    readOnlyHint = false is never read-only. When unsure, a tool is treated as changing something and withheld from
    the verifier. There is no list of "changing" verbs: such a list misses post_, reply_, close_, submit_ and others.
  - Read-only calls are never deduplicated. A changing call is not sent again when it repeats the last changing call
    on the same tool and the same target with the same arguments (key: tool, target, arguments hash); the earlier
    result is returned instead. A different value on the same target, or a later return to an earlier value, is sent,
    so legitimate step-by-step updates go through. A call that failed is not remembered, so it can be retried.
  - The model sees each tool as "<server>__<tool>" (letters, digits, _ and - only, at most 64 characters).
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

import taskbridge

from ..entities import AppTool

READ_PREFIXES = ("get_", "list_", "read_", "search_", "fetch_", "find_", "describe_", "check_", "query_")
# Argument names that name the object a call acts on (plus every name ending in _id).
TARGET_KEYS = ("id", "path", "file", "file_path", "filename", "url", "sheet", "sheet_name", "range", "cell", "to",
               "recipient", "recipients", "name", "title", "table", "key", "row")


class Apps:

  def __init__(self, session: Any):
    self.session = session
    self.tools: dict[str, AppTool] = {}
    self.clients: dict[str, Any] = {}
    self.last_change: dict[tuple[str, str], tuple[str, str]] = {}   # (tool, target) -> (args hash, result)
    self.problems: list[str] = []

  async def start(self) -> list[AppTool]:
    """Connects to each MCP server and lists its tools; a server that fails is noted and skipped."""
    for server in getattr(self.session, "mcp_servers", None) or []:
      name = str(server.get("name") or "app")
      try:
        client = taskbridge.MCPClient(self.session, str(server.get("url") or ""), client="ple-harness-v7")
        await client.initialize()
        listed = await client.list_tools()
      except Exception as exc:  # pylint: disable=broad-except
        self.problems.append(f"app server {name}: {type(exc).__name__}")
        continue
      self.clients[name] = client
      for tool in listed:
        model_name = re.sub(r"[^A-Za-z0-9_-]", "_", f"{name}__{tool['name']}")[:64]
        self.tools[model_name] = AppTool(server=name, name=tool["name"], model_name=model_name,
                                         description=tool.get("description", ""), schema=tool.get("inputSchema") or {},
                                         read_only=read_only(tool))
    return list(self.tools.values())

  def specs(self, role: str) -> list[dict[str, Any]]:
    """OpenAI tool definitions: every app tool for the worker, the read-only ones for the verifier, none otherwise."""
    if role == "worker":
      chosen = list(self.tools.values())
    elif role == "verifier":
      chosen = [t for t in self.tools.values() if t.read_only]
    else:
      chosen = []
    return [{"type": "function", "function": {"name": t.model_name, "description": t.description[:1000],
                                              "parameters": parameters(t.schema)}} for t in chosen]

  def has(self, model_name: str) -> bool:
    return model_name in self.tools

  async def call(self, model_name: str, args: dict[str, Any], role: str) -> str:
    """Runs one app tool call for a role; a repeated changing call returns the earlier result."""
    tool = self.tools[model_name]
    # 1. The verifier gets read-only tools only.
    if role != "worker" and not tool.read_only:
      return f"error: {model_name} can change the app; it is not available to this role"

    # 2. A changing call that repeats the last one on its target is not sent again.
    key = (tool.model_name, target_key(args))
    digest = hashlib.sha256(json.dumps(args, sort_keys=True, default=str).encode()).hexdigest()
    if not tool.read_only and key in self.last_change and self.last_change[key][0] == digest:
      return ("not sent again: the same change was already made with these arguments. Its result was:\n"
              + self.last_change[key][1])

    # 3. The call, its result as text, and the change remembered when it worked.
    try:
      result = await self.clients[tool.server].call_tool(tool.name, args)
    except Exception as exc:  # pylint: disable=broad-except
      return f"error: {type(exc).__name__}: {str(exc)[:500]}"
    text = result_text(result)
    if not tool.read_only and not result.get("isError"):
      self.last_change[key] = (digest, text)
    return text


def read_only(tool: dict[str, Any]) -> bool:
  """readOnlyHint when the server gives it; otherwise a read-only verb at the start of the name."""
  hint = (tool.get("annotations") or {}).get("readOnlyHint") if isinstance(tool.get("annotations"), dict) else None
  if hint is not None:
    return hint is True
  return str(tool.get("name") or "").lower().startswith(READ_PREFIXES)


def target_key(args: dict[str, Any]) -> str:
  """The arguments that name the object acted on, as canonical JSON ("" when none)."""
  picked = {k: v for k, v in args.items() if k.lower() in TARGET_KEYS or k.lower().endswith("_id")}
  return json.dumps(picked, sort_keys=True, default=str)


def parameters(schema: dict[str, Any]) -> dict[str, Any]:
  """The tool's input schema as function parameters (an object schema, always)."""
  if schema.get("type") == "object":
    return schema
  return {"type": "object", "properties": schema.get("properties") or {}}


def result_text(result: dict[str, Any]) -> str:
  """An MCP tool result as text (text parts, resources as JSON, structured content when there is nothing else)."""
  parts = []
  for item in result.get("content") if isinstance(result.get("content"), list) else []:
    kind = item.get("type") if isinstance(item, dict) else None
    if kind == "text":
      parts.append(str(item.get("text", "")))
    elif kind in ("resource", "resource_link"):
      parts.append(json.dumps(item)[:20000])
    else:
      parts.append(f"[{kind or 'unknown'} content not shown]")
  if not parts and result.get("structuredContent") is not None:
    parts.append(json.dumps(result["structuredContent"]))
  text = "\n".join(parts) or "(no content)"
  return f"error: {text}" if result.get("isError") else text
