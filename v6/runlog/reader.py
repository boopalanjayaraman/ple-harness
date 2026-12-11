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

"""Reads a run log of any format version into a RunLogContents (for the viewer and the tests).

Version 1 is the earlier v6 trace (records `call` and `tool`, written by v6/call_trace.py); versions 2 and 3 are
FORMAT.md (3 adds the plan record and the stretch fields of a model call; 4 the budget record and budget fields).
"""

from __future__ import annotations

import dataclasses
import json
from typing import Any

from .entities import (BudgetRecord, ContextBuild, SolveRecord, ContextCut, Graded, ModelCall, PlanRecord, RunEnd, RunLogContents, RunStart,
                       ToolCall)

# OpenTelemetry names back to the entities' field names.
OWN_NAMES = {"gen_ai.request.model": "model", "gen_ai.usage.input_tokens": "input_tokens",
             "gen_ai.usage.output_tokens": "output_tokens"}
ENVELOPE = ("record", "run_id", "format_version")


# An empty value per field type, for fields an older record does not have.
EMPTY = {"int": 0, "float": 0.0, "str": "", "bool": False}


def fields_for(cls: type, record: dict[str, Any]) -> dict[str, Any]:
  """A record's fields that the class has, under the class's own names; a required field the record lacks (an older
  format) gets an empty value of its type."""
  fields = cls.__dataclass_fields__  # pylint: disable=no-member
  renamed = {OWN_NAMES.get(k, k): v for k, v in record.items() if k not in ENVELOPE}
  kept = {k: v for k, v in renamed.items() if k in fields}
  for name, f in fields.items():
    no_default = f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING
    if name not in kept and no_default:
      kept[name] = EMPTY.get(str(f.type), None)
  return kept


def read_log(path: str) -> RunLogContents:
  """Every record of a log file, by type. An unreadable line (a run cut short) is counted, not fatal."""
  contents = RunLogContents(run_id="", format_version=0)
  with open(path, encoding="utf8") as f:
    lines = f.read().splitlines()

  for line in lines:
    # 1. One record per line.
    try:
      record = json.loads(line)
    except ValueError:
      contents.unreadable_lines += 1
      continue
    contents.run_id = contents.run_id or record.get("run_id", "")
    contents.format_version = contents.format_version or record.get("format_version", 1)

    # 2. Each kind to its place (version 1 names included).
    kind = record.get("record")
    if kind == "run_start":
      contents.start = RunStart(**fields_for(RunStart, record))
    elif kind == "message":
      contents.messages[record["message_id"]] = record["message"]
    elif kind == "tools":
      contents.tool_lists[record["tools_id"]] = record["tools"]
    elif kind == "context_build":
      build = ContextBuild(**fields_for(ContextBuild, record))
      build.cuts = [ContextCut(**c) for c in record.get("cuts", [])]
      contents.builds.append(build)
    elif kind == "model_call":
      contents.calls.append(ModelCall(**fields_for(ModelCall, record)))
    elif kind == "tool_call":
      contents.tools.append(ToolCall(**fields_for(ToolCall, record)))
    elif kind == "solve":
      contents.solves.append(SolveRecord(**fields_for(SolveRecord, record)))
    elif kind == "budget":
      contents.budgets.append(BudgetRecord(**fields_for(BudgetRecord, record)))
    elif kind == "plan":
      contents.plans.append(PlanRecord(**fields_for(PlanRecord, record)))
    elif kind == "run_end":
      contents.end = RunEnd(**fields_for(RunEnd, record))
    elif kind == "graded":
      contents.graded = Graded(**fields_for(Graded, record))
    elif kind == "call":
      contents.calls.append(model_call_v1(record))
    elif kind == "tool":
      contents.tools.append(tool_call_v1(record))
  return contents


def model_call_v1(record: dict[str, Any]) -> ModelCall:
  """A version 1 `call` record as a ModelCall."""
  request = record.get("request") or {}
  return ModelCall(
      call_id=record.get("call_id", ""), seq=record.get("seq", 0), role=record.get("role", ""),
      purpose=record.get("purpose", ""), start_time=record.get("start_time", ""), end_time=record.get("end_time", ""),
      duration_s=record.get("duration_s", 0.0), input_tokens=record.get("gen_ai.usage.input_tokens", 0),
      cached_tokens=record.get("cached_input_tokens", 0), output_tokens=record.get("gen_ai.usage.output_tokens", 0),
      thinking_tokens=record.get("thinking_tokens", 0), cost_usd=record.get("cost_usd", 0.0),
      retries=record.get("retries", 0), outcome=record.get("outcome", ""), raw_usage=record.get("raw_usage") or {},
      message_ids=request.get("message_ids") or [], tools_id=request.get("tools_id", ""),
      request_sha256=request.get("sha256", ""), reply=record.get("reply") or {})


def tool_call_v1(record: dict[str, Any]) -> ToolCall:
  """A version 1 `tool` record as a ToolCall."""
  return ToolCall(
      call_id=record.get("call_id", ""), tool_call_id="", tool=record.get("name", ""), outcome="ok",
      result_chars=record.get("result_chars", 0), returned_chars=record.get("returned_chars", 0), artifact_path="",
      duration_s=record.get("duration_s", 0.0), inputs=record.get("arguments") or {},
      returned_message_id=record.get("message_id", ""))


def rebuild_request(contents: RunLogContents, call_id: str) -> list[dict]:
  """The exact message list a call sent, rebuilt from the stored messages (dev logs only)."""
  call = next(c for c in contents.calls if c.call_id == call_id)
  return [contents.messages[i] for i in call.message_ids]
