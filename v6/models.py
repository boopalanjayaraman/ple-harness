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

"""The model access layer (PRD-1): the single doorway between the harness and the model.

One method, `Models.call(ModelRequest) -> ModelReply`. A call:
  1. is refused when the task's spend has reached its dollar limit (no_answer = budget);
  2. is refused when the task is too close to its deadline (time_up), so there is always time to save the answer;
  3. is sent to the one model the entry declares, with the thinking level the request names;
  4. after a temporary failure (no answer, timeout, rate limit, server error) is sent again after a wait;
  5. after a rejection is not sent again (rejected): the same request would be refused again, and rejections
     count against the entry;
  6. when the conversation is too long, says so (too_long) instead of crashing, so the caller can shorten it;
  7. is recorded: priced (each token type at its price, thinking counted as output), one usage report to the
     competition, one line of counts in the local log (with the gateway's raw counts), and added to its phase's
     totals.

Decisions:
  - The cost limit is in US dollars. The spend is counted after every call, with each token type (uncached input,
    cached input, output) at its own price. A call starts only while the spend is below the limit, so the limit
    is overshot by at most one call. A limit needs prices: without them every call would cost $0.
  - 401 and 403 are retried, not treated as rejections: they come from the model gateway refreshing its
    credentials (as in the control harness). The entry only ever calls its own model, so they are not real refusals.
  - The client's own quick retries are switched off; this layer does all retrying, so every retry is counted.
  - A call may wait up to 30 minutes for its answer: the competition's network proxy closes a connection that is
    idle for 30 minutes.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

from .entities import CallRecord, ModelReply, ModelRequest, ModelSettings, NoAnswer, PhaseCost, ToolCall
from .model_logger import ModelLogger
from .runlog import entities as runlog_entities
from .runlog.writer import now
from .test_model import TestModel

RETRY_WAITS = (2, 5, 15, 30, 60, 120)   # seconds between tries; after the last, keep waiting 120 s while time is left
RETRY_STATUSES = (401, 403, 408, 409, 429)   # plus every 5xx
# How model gateways word "the conversation is too long" (Claude, OpenAI, vLLM, Gemini, xAI).
TOO_LONG_WORDING = re.compile(r"context.?(length|window)|prompt is too long|too many tokens"
                              r"|exceed[^.]{0,40}(token|context)", re.I)
CALL_TIMEOUT_SEC = 1800


class LiveModel:
  """The real model, through the competition's OpenAI-compatible gateway. Its address and key are in the
  environment (OPENAI_BASE_URL, OPENAI_API_KEY), never in the code."""

  def __init__(self):
    import openai  # pylint: disable=import-outside-toplevel
    self.client = openai.AsyncOpenAI(max_retries=0, timeout=CALL_TIMEOUT_SEC)

  async def create(self, phase: str, **request: Any) -> dict[str, Any]:
    del phase   # only the test model uses it
    response = await self.client.chat.completions.create(**request)
    # As a plain dict, kept whole: Gemini refuses a tool call later if its turn comes back without its extra fields.
    return response.model_dump(exclude_none=True)


class Models:

  def __init__(self, session: Any, settings: ModelSettings | None = None, model: Any = None,
               sleep: Any = asyncio.sleep, run_log: Any = None):
    self.session = session
    self.settings = settings or ModelSettings.from_env()
    self.logger = ModelLogger(session, self.settings.model, self.settings.log_dir)
    self.run_log = run_log   # the run log (runlog.writer.RunLog): numbers always, content only in dev runs
    self.sleep = sleep   # replaced in tests, so retries do not really wait
    self.costs: dict[str, PhaseCost] = {}   # per phase
    if self.settings.usd_limit and not self.settings.prices.is_set():
      raise ValueError("V6_USD_LIMIT needs V6_PRICES: without prices every call would cost $0")

    # The model itself: the one passed in (tests), the test model, or the real one.
    if model is not None:
      self.model = model
    elif self.settings.use_test_model:
      self.model = TestModel.from_file(self.settings.test_script)
    else:
      self.model = LiveModel()

  # ------------------------------------------------------------------------------------------ the call
  async def call(self, request: ModelRequest) -> ModelReply:
    request.check()
    record = CallRecord(request.label, request.phase, request.level, question_chars=request.size_chars())
    started, started_at = time.monotonic(), now()

    # 1. The cost limit: no call once the spend has reached the limit.
    if self.over_budget():
      return await self._finish(request, record, started, started_at, ModelReply.failed(NoAnswer.BUDGET))

    waits = iter(RETRY_WAITS)
    while True:
      # 2. The deadline: no call this close to it.
      time_left = self.session.time_left()   # None when the task has no time limit
      if time_left is not None and time_left <= self.settings.stop_before_sec:
        return await self._finish(request, record, started, started_at, ModelReply.failed(NoAnswer.TIME_UP))

      # 3. Send it; the wait for the answer ends at the deadline's stop.
      try:
        response = await self._send(request, time_left)
        break
      except Exception as exc:  # pylint: disable=broad-except
        error = exc
      kind = self._failure_kind(error)
      if kind is None:   # not a model failure: a bug, so it is raised
        raise error

      # 5 and 6. A rejection or "too long": reported to the caller, never sent again unchanged.
      if kind != "retry":
        return await self._finish(request, record, started, started_at, ModelReply.failed(kind))

      # 4. A temporary failure: wait, then try again, unless the wait would run into the deadline's stop.
      wait = next(waits, RETRY_WAITS[-1])
      time_left = self.session.time_left()
      if time_left is not None and wait >= time_left - self.settings.stop_before_sec:
        return await self._finish(request, record, started, started_at, ModelReply.failed(NoAnswer.TIME_UP))
      record.retries += 1
      await self.logger.retrying(request.label, error, wait)
      await self.sleep(wait)

    # 7. The answer, read and recorded.
    reply = self._read_reply(response)
    self._read_usage(response.get("usage") or {}, record)
    record.answer_chars = len(reply.text)
    reply.input_tokens = record.input_tokens
    record.dollars = self.settings.prices.dollars(record.input_tokens, record.cached_tokens, record.output_tokens)
    return await self._finish(request, record, started, started_at, reply)

  async def _send(self, request: ModelRequest, time_left: float | None) -> dict[str, Any]:
    params: dict[str, Any] = {
        "model": self.settings.model,              # only the declared model: others are refused in evaluation
        "messages": request.to_messages(),
        "reasoning_effort": request.level,         # the thinking level
        "max_completion_tokens": self.settings.max_output_tokens,
    }
    if request.tools:
      params["tools"] = request.tools
    if request.tool_choice:
      params["tool_choice"] = request.tool_choice
    timeout = CALL_TIMEOUT_SEC if time_left is None else min(CALL_TIMEOUT_SEC, time_left - self.settings.stop_before_sec)
    response = await asyncio.wait_for(self.model.create(request.phase, **params), timeout)
    if not response.get("choices"):
      raise ConnectionError("the model returned no answer")   # treated as a temporary failure
    return response

  @staticmethod
  def _failure_kind(error: Exception) -> str | None:
    """"retry", NoAnswer.TOO_LONG or NoAnswer.REJECTED for a model failure; None for anything else."""
    status = getattr(error, "status_code", None)

    # No HTTP status: a dropped connection or a timeout (from the client library, or our own wait) is temporary.
    if status is None:
      from_client = type(error).__module__.split(".")[0] in ("openai", "httpx", "httpcore")
      return "retry" if from_client or isinstance(error, (ConnectionError, TimeoutError)) else None

    if status == 413 or (status == 400 and TOO_LONG_WORDING.search(str(error))):
      return NoAnswer.TOO_LONG
    if status in RETRY_STATUSES or status >= 500:
      return "retry"
    return NoAnswer.REJECTED

  @staticmethod
  def _read_reply(response: dict[str, Any]) -> ModelReply:
    choice = response["choices"][0]
    message = choice["message"]
    tool_calls = []
    for call in message.get("tool_calls") or []:
      function = call["function"]
      try:
        args = json.loads(function.get("arguments") or "{}")
        error = "" if isinstance(args, dict) else "the arguments are not a JSON object"
      except ValueError as exc:
        args, error = {}, f"the arguments are not valid JSON ({exc})"
      if error:
        args = {}
      # The arguments are written back in a clean form: strict gateways refuse a conversation holding broken JSON.
      function["arguments"] = json.dumps(args)
      tool_calls.append(ToolCall(call["id"], function["name"], args, error))
    return ModelReply(message.get("content") or "", tool_calls, message, finish_reason=choice.get("finish_reason") or "")

  @staticmethod
  def _read_usage(usage: dict[str, Any], record: CallRecord) -> None:
    """Reads the call's token counts into the record.

    Thinking tokens are billed as output, so they are counted as output. Gateways report them in two ways: inside
    completion_tokens (OpenAI's way, with the thinking part in completion_tokens_details), or apart from it, so
    that only total_tokens includes them. Output is therefore the larger of completion_tokens and total minus
    input: right either way.
    """
    # The counts exactly as sent (numbers only), kept in the local log to recompute the cost later.
    record.raw_usage = _numbers_only(usage)

    # Input: cached tokens are part of prompt_tokens.
    record.input_tokens = usage.get("prompt_tokens") or 0
    record.cached_tokens = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0

    # Output, thinking included.
    completion = usage.get("completion_tokens") or 0
    total = usage.get("total_tokens") or 0
    record.output_tokens = max(completion, total - record.input_tokens)
    record.thinking_tokens = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0

  async def _finish(self, request: ModelRequest, record: CallRecord, started: float, started_at: str,
                    reply: ModelReply) -> ModelReply:
    """Adds the call to its phase's totals and logs it: the usage report and local counts, and the run log."""
    record.seconds = round(time.monotonic() - started, 1)
    record.outcome = reply.no_answer or "ok"
    self.costs.setdefault(record.phase, PhaseCost()).add(record)
    await self.logger.call_done(record)
    if self.run_log:
      await self._log_call(request, reply, record, started_at)
    return reply

  async def _log_call(self, request: ModelRequest, reply: ModelReply, record: CallRecord, started_at: str) -> None:
    """One model_call record (the writer keeps the content out of a submission's log)."""
    call = runlog_entities.ModelCall(
        call_id=request.call_id, seq=0, role=request.phase, purpose=request.label, start_time=started_at,
        end_time=now(), duration_s=record.seconds, input_tokens=record.input_tokens,
        cached_tokens=record.cached_tokens, output_tokens=record.output_tokens,
        thinking_tokens=record.thinking_tokens, cost_usd=record.dollars, retries=record.retries,
        outcome=record.outcome, raw_usage=record.raw_usage, step_kind=request.phase, plan_item=request.plan_item,
        round=request.round, pass_name=request.pass_name, item_calls_left=request.item_calls_left,
        pass1_usd_left=request.pass1_usd_left, usd_left=request.usd_left, minutes_left=request.minutes_left,
        reply={"text": reply.text, "finish_reason": reply.finish_reason,
               "tool_calls": [{"id": c.id, "name": c.name, "arguments": c.args} for c in reply.tool_calls]})
    await self.run_log.model_call(call, messages=request.to_messages(), tools=request.tools)

  # ------------------------------------------------------------------------------------------ cost
  def dollars_spent(self) -> float:
    """The task's spend so far, over every phase."""
    return sum(cost.dollars for cost in self.costs.values())

  def over_budget(self) -> bool:
    """Whether the spend has reached the dollar limit (never, when there is no limit)."""
    return bool(self.settings.usd_limit) and self.dollars_spent() >= self.settings.usd_limit


def _numbers_only(usage: dict[str, Any]) -> dict[str, Any]:
  """The usage counts with anything that is not a number left out, so the log can never hold text."""
  kept: dict[str, Any] = {}
  for key, value in usage.items():
    if isinstance(value, dict):
      kept[key] = _numbers_only(value)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
      kept[key] = value
  return kept
