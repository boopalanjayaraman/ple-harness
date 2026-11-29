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

"""Infrastructure: one class for every model call (retries, stalls, usage, context memory, size control).

Stages never call the API directly; they call ModelClient.ask (one answer, no tools) or ModelClient.run (a tool loop
until the model answers or a tool ends it).
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any, Awaitable, Callable

import openai

from common import llm as h  # the client, model name, effort, retry helpers shared by every version

RESULT_LIMIT = 8000          # characters one tool result keeps in the conversation (~2k tokens)


def tok(s: str) -> int:
  return len(s) // 4


def json_block(text: str) -> dict:
  """The last JSON object in a reply (```json blocks first, then the outermost braces)."""
  for cand in reversed(re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text or "", re.S) or []):
    try:
      return json.loads(cand)
    except ValueError:
      pass
  t = text or ""
  try:
    return json.loads(t[t.index("{"):t.rindex("}") + 1])
  except ValueError:
    return {}


def tool(name: str, desc: str, props: dict, req: list[str]) -> dict:
  return {"type": "function", "function": {"name": name, "description": desc,
                                            "parameters": {"type": "object", "properties": props, "required": req}}}


class ModelClient:
  """All model calls. Keeps each call within `cap` real prompt tokens with a context memory: older tool results and
  long earlier arguments are stored and replaced by one-line stubs (retrievable with the `get` tool as M#)."""

  def __init__(self, session, log: Callable[[str], Awaitable[None]], cap: int = 30000, stall_sec: float = 600):
    self.s, self.log, self.cap, self.stall = session, log, cap, stall_sec
    self.memory: dict[str, str] = {}
    self._ids: dict[str, str] = {}
    self.calib = 1.0
    self.calls: list[dict] = []

  # ------------------------------------------------------------ public
  async def ask(self, system: str, prompt: str, label: str, until: float) -> str:
    """One answer, no tools."""
    return await self.run(system, prompt, None, None, label, until)

  async def run(self, system: str, prompt: str, tools: list | None,
                on_tool: Callable[[str, dict], Awaitable[tuple[str, bool]]] | None,
                label: str, until: float, max_calls: int = 0, cap: int = 0) -> str:
    """Tool loop. on_tool(name, args) returns (result text, done). Returns the final text, or '' if stopped.
    cap: this loop's per-call token cap (default: the client's)."""
    messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    calls, after_wrap, nudges, waits = 0, 0, 0, iter(h.RETRY_WAITS)
    while True:
      self._compact(messages, cap or self.cap)
      out = self._sendable(messages)
      est = sum(tok(json.dumps(m)) for m in out)
      left = self.s.time_left()
      wrap = (left is not None and left < until) or (max_calls and calls >= max_calls)
      if wrap:
        after_wrap += 1
        if after_wrap > 4:
          await self.log(f"{label}: stopped after the wrap-up request")
          return ""
        if not (messages[-1]["role"] == "user" and str(messages[-1].get("content", "")).startswith("Wrap up")):
          messages.append({"role": "user", "content": "Wrap up now: finish with what you have."})
      limit = self.stall if left is None else max(30, min(left - until, self.stall) if not wrap else min(h.WRAP_UP_SEC, left))
      kw = {"tools": tools, "tool_choice": "auto"} if tools else {}
      t0 = time.time()
      try:
        reply = await asyncio.wait_for(h.client.chat.completions.create(
            model=h.MODEL, messages=h.marked(self._sendable(messages)), reasoning_effort=h.EFFORT,
            max_completion_tokens=h.MAX_OUTPUT_TOKENS, **kw), limit)
      except asyncio.TimeoutError:
        await self.log(f"{label}: no answer in {time.time() - t0:.0f} s; " + ("wrapping up" if wrap else "sending again"))
        if wrap:
          return ""
        continue
      except openai.APIError as exc:
        if await h.recover(self.s, messages, exc, waits, until):
          continue
        raise
      waits = iter(h.RETRY_WAITS)
      calls += 1
      pt = getattr(reply.usage, "prompt_tokens", 0) if reply.usage else 0
      if reply.usage:
        det = getattr(reply.usage, "prompt_tokens_details", None)
        await self.s.usage(h.MODEL, reply.usage.prompt_tokens, reply.usage.completion_tokens,
                           getattr(det, "cached_tokens", 0) or 0)
        if pt and est:
          self.calib = max(0.3, min(1.5, pt / est))
      self.calls.append({"label": label, "est": est, "prompt_tokens": pt, "seconds": round(time.time() - t0, 1),
                         "completion_tokens": getattr(reply.usage, "completion_tokens", 0) if reply.usage else 0,
                         "finish_reason": reply.choices[0].finish_reason if reply.choices else ""})
      await self.log(f"{label}: call {calls} answered in {time.time() - t0:.0f} s; {pt or est:,} prompt tokens")
      msg = reply.choices[0].message
      turn = msg.model_dump(exclude_none=True)
      if not msg.tool_calls:
        if msg.content:
          messages.append(turn)
          return msg.content
        nudges += 1
        if nudges > h.MAX_NUDGES:
          return ""
        messages.append({"role": "user", "content": "Continue, and finish with your answer."})
        continue
      nudges = 0
      messages.append(turn)
      done = False
      for c in turn["tool_calls"]:
        name = c["function"]["name"]
        try:
          args = json.loads(c["function"].get("arguments") or "{}")
          if not isinstance(args, dict):
            raise TypeError("not an object")
          c["function"]["arguments"] = json.dumps(args, allow_nan=False)
          await self.log(f"{label} {name} {c['function']['arguments'][:160]}")
          refetch = name == "get" and str(args.get("id", "")) in self.memory
          if refetch:
            text, fin = self.memory[str(args["id"])], False
          else:
            text, fin = await on_tool(name, args)
        except (TypeError, ValueError) as exc:
          c["function"]["arguments"] = "{}"
          text, fin, refetch = f"error: the arguments are not a JSON object ({exc}); send the call again", False, False
        except Exception as exc:  # pylint: disable=broad-exception-caught
          text, fin, refetch = f"error: {type(exc).__name__}: {exc}", False, False
        done = done or fin
        messages.append({"role": "tool", "tool_call_id": c["id"], "content": self._limit(text), "_refetched": refetch})
      if done:
        return "(finished)"

  # ------------------------------------------------------------ context memory
  @staticmethod
  def _limit(text: str) -> str:
    if len(text) <= RESULT_LIMIT:
      return text
    return (text[:RESULT_LIMIT] + f"\n[... {len(text) - RESULT_LIMIT:,} more characters not shown: ask for less at a "
            "time (a narrower query, a start offset, or print less from code)]")

  @staticmethod
  def _sendable(messages: list[dict]) -> list[dict]:
    out = []
    for m in messages:
      x = {k: v for k, v in m.items() if not k.startswith("_")}
      if m.get("tool_calls"):
        x["tool_calls"] = [{k: v for k, v in c.items() if not k.startswith("_")} for c in m["tool_calls"]]
      out.append(x)
    return out

  def _store(self, text: str) -> str:
    """One id per distinct text: storing the same text again returns its existing id."""
    mid = self._ids.get(text)
    if mid is None:
      mid = self._ids[text] = f"M{len(self.memory) + 1}"
      self.memory[mid] = text
    return mid

  def _compact(self, messages: list[dict], cap: int) -> None:
    """Drop reasoning text of earlier replies (tool-call signatures stay); while the call is over budget, stub tool
    results oldest first (the newest one is kept), then long earlier arguments and long earlier reply text, and only
    last the results the model fetched back from memory (stubbing those again makes it fetch them again)."""
    last_asst = max((i for i, m in enumerate(messages) if m["role"] == "assistant"), default=-1)
    for i, m in enumerate(messages):
      if m["role"] == "assistant" and i != last_asst:
        for k in ("reasoning_content", "thinking_blocks", "reasoning"):
          m.pop(k, None)
    budget = int(cap * 0.85)
    last_tool = max((i for i, m in enumerate(messages) if m["role"] == "tool"), default=-1)

    def size() -> float:
      return self.calib * sum(tok(json.dumps({k: v for k, v in m.items() if not k.startswith("_")})) for m in messages)

    def stub(m: dict) -> None:
      if m.get("_stub") or len(m["content"]) <= 300:
        return
      mid = self._store(m["content"])
      head = m["content"].strip().splitlines()[0][:160] if m["content"].strip() else ""
      m["content"] = f"[{mid}: {len(m['content'])} chars, stored; get('{mid}') for the full text] {head}"
      m["_stub"] = True

    for i, m in enumerate(messages):
      if size() <= budget:
        return
      if m["role"] == "tool" and i < last_tool and not m.get("_refetched"):
        stub(m)
    for i, m in enumerate(messages):
      if size() <= budget:
        return
      if m["role"] == "assistant" and i < last_asst:
        txt = m.get("content")
        if isinstance(txt, str) and len(txt) > 600 and not m.get("_stub_text"):
          m["content"] = f"[{self._store(txt)}: earlier reply text, stored] {txt[:200]}"
          m["_stub_text"] = True
        for c in m.get("tool_calls") or []:
          a = c["function"].get("arguments", "")
          if len(a) > 600 and not c.get("_stub"):
            c["function"]["arguments"] = json.dumps({"stored_as": self._store(a)})
            c["_stub"] = True
    for i, m in enumerate(messages):
      if size() <= budget:
        return
      if m["role"] == "tool" and i < last_tool:
        stub(m)
