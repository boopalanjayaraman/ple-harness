#!/usr/bin/env python3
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

"""Uploads v6 dev-run call traces (v6/call_trace.py) to Langfuse, after the run, from this machine.

  python3 v6/devtools/upload_langfuse.py PATH [PATH ...] [--env-file FILE] [--task ID] [--dry-run]

PATH is a trace file (*.trace.jsonl) or a folder searched for them (for example v6/runs/score/<run>). The
destination is whatever LANGFUSE_BASE_URL names: Langfuse Cloud, a self-hosted Langfuse, or a local langfuse-lite.
LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY and LANGFUSE_BASE_URL come from the environment or from --env-file (KEY=value
lines); their values are never printed.

One trace per run:
  solve-task (agent)                       the task's instruction in, the final message out
    plan-task / do-work / check-work / fix-gaps (agent)    one per stretch of calls by one role, in order
      generate-<role> (generation)         one per model call: the exact messages sent, the reply, model,
                                           tokens and cost
      <tool name> (tool)                   one per tool call, a sibling of the generation that asked for it:
                                           its inputs and what the model got back

Decisions (from Langfuse's documentation: OTLP ingestion, v4 format, re-ingesting history):
  - Spans go as plain OTLP JSON to /api/public/otel/v1/traces with the v4 ingestion header: the only way to keep each
    call's original start and end times. Python's standard library only; nothing is installed.
  - IDs are made from the run id, so one run always maps to the same Langfuse trace. Langfuse does not reliably
    de-duplicate a span sent twice, so every span sent is recorded in a local state file
    (v6/runs/langfuse_uploaded.json) and never sent again to the same destination.
  - Token usage goes in exclusive buckets, as Langfuse requires: input (uncached), input_cached_tokens, output (not
    thinking), output_reasoning_tokens. Cost is the run's own logged dollars, split by token type when the run logged
    its prices.
  - Names are stable and say what the step does; run-specific values (step numbers, ids) go in metadata.
  - The trace holds task content (instructions, document text, replies). It goes only where LANGFUSE_BASE_URL points.
"""

from __future__ import annotations

import argparse
import base64
import datetime
import hashlib
import json
import os
import pathlib
import sys
import urllib.error
import urllib.request
from typing import Any

V6 = pathlib.Path(__file__).resolve().parent.parent
STATE = V6 / "runs" / "langfuse_uploaded.json"   # git-ignored, with the runs
ROLE_SPANS = {"plan": "plan-task", "work": "do-work", "check": "check-work", "fix": "fix-gaps"}
MAX_REQUEST_BYTES = 3_000_000   # spans are sent in requests of about this size at most (a larger span goes alone)


# ---------------------------------------------------------------------------------------------- reading
def read_trace(path: pathlib.Path) -> dict[str, Any]:
  """A trace file's records, by kind: header, footer, messages, tool lists, calls, tool calls."""
  trace: dict[str, Any] = {"start": {}, "end": {}, "messages": {}, "tools_lists": {}, "calls": [], "tools": []}
  for line in path.read_text(encoding="utf8").splitlines():
    try:
      record = json.loads(line)
    except ValueError:
      continue   # a half-written last line of a run cut short
    kind = record.get("record")
    if kind == "run_start":
      trace["start"] = record
    elif kind == "run_end":
      trace["end"] = record
    elif kind == "message":
      trace["messages"][record["message_id"]] = record["message"]
    elif kind == "tools":
      trace["tools_lists"][record["tools_id"]] = record["tools"]
    elif kind == "call":
      trace["calls"].append(record)
    elif kind == "tool":
      trace["tools"].append(record)
    trace["run_id"] = record.get("run_id", trace.get("run_id", ""))
  return trace


def task_of(path: pathlib.Path, trace: dict[str, Any], given: str) -> str:
  """The task: as given, else as the trace names it, else from the kit's trial folder name (<task>__<id>)."""
  if given or trace["start"].get("task"):
    return given or trace["start"]["task"]
  for folder in path.parents:
    if "__" in folder.name:
      return folder.name.split("__")[0]
  return "unknown"


# ---------------------------------------------------------------------------------------------- building
def nanos(iso: str) -> str:
  """An ISO time as Unix nanoseconds (OTLP JSON writes 64-bit integers as strings)."""
  stamp = datetime.datetime.fromisoformat(iso)
  return str(int(stamp.timestamp() * 1_000_000_000))


def plus_seconds(iso: str, seconds: float) -> str:
  return (datetime.datetime.fromisoformat(iso) + datetime.timedelta(seconds=seconds or 0)).isoformat()


def attribute(key: str, value: Any) -> dict[str, Any]:
  """One OTLP attribute: strings, booleans and string lists as they are; anything else as a JSON string."""
  if isinstance(value, bool):
    return {"key": key, "value": {"boolValue": value}}
  if isinstance(value, list) and all(isinstance(v, str) for v in value):
    return {"key": key, "value": {"arrayValue": {"values": [{"stringValue": v} for v in value]}}}
  if isinstance(value, str):
    return {"key": key, "value": {"stringValue": value}}
  return {"key": key, "value": {"stringValue": json.dumps(value)}}


class SpanBuilder:
  """Builds a run's OTLP spans, each with the run-wide attributes needed to filter on any of them."""

  def __init__(self, trace: dict[str, Any], task: str):
    self.run_id = trace["run_id"]
    self.trace_id = hashlib.sha256(self.run_id.encode()).hexdigest()[:32]
    harness = trace["start"].get("harness", "")
    # Copied to every span (Langfuse v4 filters observations by these).
    self.shared = {"langfuse.trace.name": "solve-task", "langfuse.environment": "development",
                   "langfuse.version": harness, "langfuse.trace.tags": [harness, task],
                   "langfuse.trace.metadata.run_id": self.run_id, "langfuse.trace.metadata.task": task,
                   "langfuse.trace.metadata.harness": harness}
    self.spans: list[dict[str, Any]] = []

  def span_id(self, key: str) -> str:
    return hashlib.sha256(f"{self.run_id}:{key}".encode()).hexdigest()[:16]

  def add(self, key: str, name: str, kind: str, start: str, end: str, parent: str, attrs: dict[str, Any],
          error: str = "") -> str:
    """Adds one span; returns its id."""
    span_id = self.span_id(key)
    attrs = {**self.shared, "langfuse.observation.type": kind, **attrs}
    if error:
      attrs.update({"langfuse.observation.level": "WARNING", "langfuse.observation.status_message": error})
    span = {"traceId": self.trace_id, "spanId": span_id, "name": name, "kind": 1,
            "startTimeUnixNano": nanos(start), "endTimeUnixNano": nanos(end),
            "attributes": [attribute(k, v) for k, v in attrs.items() if v not in (None, "")],
            "status": {"code": 0}}
    if parent:
      span["parentSpanId"] = parent
    self.spans.append(span)
    return span_id


def usage_and_cost(call: dict[str, Any], prices: dict[str, float]) -> tuple[dict[str, int], dict[str, float]]:
  """Token counts in Langfuse's exclusive buckets, and the call's logged cost (split by type when prices are known)."""
  # 1. The counts: input and output as logged include cached and thinking tokens, so those are taken out.
  input_all, cached = call.get("gen_ai.usage.input_tokens") or 0, call.get("cached_input_tokens") or 0
  output_all, thinking = call.get("gen_ai.usage.output_tokens") or 0, call.get("thinking_tokens") or 0
  usage = {"input": input_all - cached, "input_cached_tokens": cached, "output": output_all - thinking,
           "output_reasoning_tokens": thinking}

  # 2. The cost: the run's own figure; split by type only when the run logged its prices.
  total = call.get("cost_usd") or 0.0
  cost = {"total": total}
  if any(prices.values()):
    cost.update({"input": usage["input"] * prices.get("input", 0) / 1e6,
                 "input_cached_tokens": cached * prices.get("cached", 0) / 1e6,
                 "output": usage["output"] * prices.get("output", 0) / 1e6,
                 "output_reasoning_tokens": thinking * prices.get("output", 0) / 1e6})
  return usage, cost


def reply_message(call: dict[str, Any]) -> dict[str, Any]:
  """The reply as an assistant message in OpenAI form (tool call arguments as JSON strings, as Langfuse renders them)."""
  reply = call.get("reply") or {}
  message: dict[str, Any] = {"role": "assistant", "content": reply.get("text", "")}
  if reply.get("tool_calls"):
    message["tool_calls"] = [{"id": t["id"], "type": "function",
                              "function": {"name": t["name"], "arguments": json.dumps(t["arguments"])}}
                             for t in reply["tool_calls"]]
  return message


def build_spans(trace: dict[str, Any], task: str) -> tuple[str, list[dict[str, Any]]]:
  """The run as OTLP spans: the root, one span per role stretch, a generation per call, a tool span per tool call."""
  b = SpanBuilder(trace, task)
  calls, start, end = trace["calls"], trace["start"], trace["end"]
  model = start.get("gen_ai.request.model", "")
  prices = (start.get("settings") or {}).get("prices") or {}
  messages = trace["messages"]

  # 1. The root: the task's instruction in (the first user message sent), the final message out.
  first = [messages.get(i, {}) for i in (calls[0]["request"]["message_ids"] if calls else [])]
  instruction = next((m.get("content") for m in first if m.get("role") == "user"), "")
  last_time = max([c.get("end_time") or c["start_time"] for c in calls] + [start.get("time", "")])
  root = b.add("root", "solve-task", "agent", start.get("time") or calls[0]["start_time"], end.get("time") or last_time,
               "", {"langfuse.observation.input": instruction,
                    "langfuse.observation.output": end.get("final_message", ""),
                    "langfuse.observation.metadata.outcome": end.get("outcome", "no run_end record"),
                    "langfuse.observation.metadata.settings": start.get("settings", {}),
                    "langfuse.observation.metadata.limits": start.get("limits", {}),
                    "langfuse.observation.metadata.model": model},
               error="" if end else "the run has no run_end record (cut short)")

  # 2. Role stretches: consecutive calls by the same role form one step of the run (plan, work, check, fix ...).
  stretches: list[list[dict[str, Any]]] = []
  for call in calls:
    if stretches and stretches[-1][0]["role"] == call["role"]:
      stretches[-1].append(call)
    else:
      stretches.append([call])
  tools_by_call: dict[int, list[dict[str, Any]]] = {}
  for tool in trace["tools"]:
    tools_by_call.setdefault(tool["call_seq"], []).append(tool)

  for n, stretch in enumerate(stretches, 1):
    role = stretch[0]["role"]
    tool_ends = [plus_seconds(t["start_time"], t["duration_s"]) for c in stretch for t in tools_by_call.get(c["seq"], [])]
    stretch_end = max([c.get("end_time") or c["start_time"] for c in stretch] + tool_ends)
    final_text = next((c["reply"]["text"] for c in reversed(stretch) if (c.get("reply") or {}).get("text")), "")
    parent = b.add(f"stretch:{n}", ROLE_SPANS.get(role, role), "agent", stretch[0]["start_time"], stretch_end, root,
                   {"langfuse.observation.output": final_text, "langfuse.observation.metadata.role": role,
                    "langfuse.observation.metadata.step_in_run": str(n),
                    "langfuse.observation.metadata.calls": str(len(stretch))})

    # 3. Each model call: exactly what was sent and what came back, with its numbers.
    for call in stretch:
      usage, cost = usage_and_cost(call, prices)
      request = call["request"]
      sent = [messages.get(i, {"role": "system", "content": f"[message {i} missing from the trace]"})
              for i in request["message_ids"]]
      outcome = call.get("outcome", "ok")
      b.add(f"call:{call['call_id']}", f"generate-{role}", "generation", call["start_time"],
            call.get("end_time") or call["start_time"], parent,
            {"langfuse.observation.input": sent, "langfuse.observation.output": reply_message(call),
             "langfuse.observation.model.name": model,
             "langfuse.observation.model.parameters": {"reasoning_effort": request.get("level"),
                                                       "tool_choice": request.get("tool_choice")},
             "langfuse.observation.usage_details": usage, "langfuse.observation.cost_details": cost,
             "langfuse.observation.metadata.seq": str(call["seq"]),
             "langfuse.observation.metadata.purpose": call.get("purpose", ""),
             "langfuse.observation.metadata.call_id": call["call_id"],
             "langfuse.observation.metadata.outcome": outcome,
             "langfuse.observation.metadata.retries": str(call.get("retries", 0)),
             "langfuse.observation.metadata.finish_reason": (call.get("reply") or {}).get("finish_reason", ""),
             "langfuse.observation.metadata.context_cut_before": call.get("fold_before", ""),
             "langfuse.observation.metadata.request_sha256": request.get("sha256", ""),
             "langfuse.observation.metadata.raw_usage": call.get("raw_usage") or {}},
            error="" if outcome == "ok" else f"no answer: {outcome}")

      # 4. Its tool calls, as siblings of the generation that asked for them.
      for k, tool in enumerate(tools_by_call.get(call["seq"], []), 1):
        returned = messages.get(tool["message_id"], {}).get("content", "")
        b.add(f"tool:{call['call_id']}:{k}", tool["name"], "tool", tool["start_time"],
              plus_seconds(tool["start_time"], tool["duration_s"]), parent,
              {"langfuse.observation.input": tool["arguments"], "langfuse.observation.output": returned,
               "langfuse.observation.metadata.call_seq": str(tool["call_seq"]),
               "langfuse.observation.metadata.result_chars": str(tool["result_chars"]),
               "langfuse.observation.metadata.returned_chars": str(tool["returned_chars"]),
               "langfuse.observation.metadata.clipped": str(tool["clipped"]),
               "langfuse.observation.metadata.wrote_file": tool.get("wrote_file", "")})
  return b.trace_id, b.spans


# ---------------------------------------------------------------------------------------------- sending
def settings_from(env_file: str) -> dict[str, str]:
  """The destination and keys: the environment, overridden by --env-file. Values are never printed."""
  values = dict(os.environ)
  if env_file:
    for line in pathlib.Path(env_file).read_text().splitlines():
      key, sep, value = line.strip().partition("=")
      if sep and not key.startswith("#"):
        values[key.strip().removeprefix("export ").strip()] = value.strip().strip('"').strip("'")
  base = (values.get("LANGFUSE_BASE_URL") or values.get("LANGFUSE_HOST") or "").rstrip("/")
  missing = [k for k, v in (("LANGFUSE_BASE_URL", base), ("LANGFUSE_PUBLIC_KEY", values.get("LANGFUSE_PUBLIC_KEY")),
                            ("LANGFUSE_SECRET_KEY", values.get("LANGFUSE_SECRET_KEY"))) if not v]
  if missing:
    sys.exit(f"missing: {', '.join(missing)} (set them in the environment or in --env-file)")
  auth = base64.b64encode(f"{values['LANGFUSE_PUBLIC_KEY']}:{values['LANGFUSE_SECRET_KEY']}".encode()).decode()
  return {"base": base, "auth": auth}


def post(settings: dict[str, str], spans: list[dict[str, Any]]) -> None:
  """One OTLP request; raises on anything but success."""
  body = json.dumps({"resourceSpans": [{"resource": {"attributes": [attribute("service.name", "ple-harness")]},
                                        "scopeSpans": [{"scope": {"name": "v6-trace-upload"}, "spans": spans}]}]})
  request = urllib.request.Request(f"{settings['base']}/api/public/otel/v1/traces", data=body.encode(), method="POST",
                                   headers={"Authorization": f"Basic {settings['auth']}",
                                            "Content-Type": "application/json", "x-langfuse-ingestion-version": "4"})
  with urllib.request.urlopen(request, timeout=120) as response:
    if response.status >= 300:
      raise RuntimeError(f"HTTP {response.status}")


def batches(spans: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
  """Spans grouped into requests of at most MAX_REQUEST_BYTES (a larger span goes alone)."""
  groups, current, size = [], [], 0
  for span in spans:
    span_size = len(json.dumps(span))
    if current and size + span_size > MAX_REQUEST_BYTES:
      groups.append(current)
      current, size = [], 0
    current.append(span)
    size += span_size
  return groups + ([current] if current else [])


def trace_link(settings: dict[str, str], trace_id: str) -> str:
  """A link to the trace in the Langfuse UI, as the Langfuse SDK builds it; the trace id alone if the project is unknown."""
  request = urllib.request.Request(f"{settings['base']}/api/public/projects",
                                   headers={"Authorization": f"Basic {settings['auth']}"})
  try:
    with urllib.request.urlopen(request, timeout=30) as response:
      project = json.load(response)["data"][0]["id"]
    return f"{settings['base']}/project/{project}/traces/{trace_id}"
  except (urllib.error.URLError, KeyError, IndexError, ValueError):
    return f"trace id {trace_id}"


# ---------------------------------------------------------------------------------------------- main
def main() -> int:
  ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
  ap.add_argument("paths", nargs="+", type=pathlib.Path, help="trace files, or folders holding them")
  ap.add_argument("--env-file", default="", help="KEY=value lines with the LANGFUSE_* settings")
  ap.add_argument("--task", default="", help="the task id, when the trace and its folder do not name it")
  ap.add_argument("--dry-run", action="store_true", help="build the spans and report them; send nothing")
  args = ap.parse_args()

  # 1. The trace files.
  files = sorted({f for p in args.paths for f in ([p] if p.is_file() else p.rglob("*.trace.jsonl"))})
  if not files:
    sys.exit("no *.trace.jsonl files found")
  settings = None if args.dry_run else settings_from(args.env_file)
  state = json.loads(STATE.read_text()) if STATE.exists() else {}
  sent = state.setdefault(settings["base"], {}) if settings else {}

  for path in files:
    # 2. One run's spans.
    trace = read_trace(path)
    if not trace["calls"]:
      print(f"{path.name}: no model calls; skipped")
      continue
    trace_id, spans = build_spans(trace, task_of(path, trace, args.task))
    kinds = {}
    for span in spans:
      kind = next(a["value"]["stringValue"] for a in span["attributes"] if a["key"] == "langfuse.observation.type")
      kinds[kind] = kinds.get(kind, 0) + 1
    print(f"{path.name}: run {trace['run_id']}, {len(spans)} spans ({kinds}), "
          f"{sum(len(json.dumps(s)) for s in spans) / 1e6:.1f} MB")
    if args.dry_run:
      continue

    # 3. Send what has not been sent to this destination; record each request's spans once accepted.
    done = set(sent.setdefault(trace["run_id"], []))
    todo = [s for s in spans if s["spanId"] not in done]
    for group in batches(todo):
      post(settings, group)
      sent[trace["run_id"]] += [s["spanId"] for s in group]
      STATE.parent.mkdir(parents=True, exist_ok=True)
      STATE.write_text(json.dumps(state, indent=1))
    print(f"  sent {len(todo)} spans ({len(spans) - len(todo)} already sent before) -> {trace_link(settings, trace_id)}")
  return 0


if __name__ == "__main__":
  sys.exit(main())
