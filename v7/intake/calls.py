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
"""IntakeCaller: every intake model call goes through v6's model layer (one model, pricing, retries, run log), with
its own output cap and thinking level per phase, and is counted for intake_telemetry.

Decisions:
  - One v6 Models object per phase, because v6 sets the output cap per Models object and intake's caps differ by
    phase (triage ~4k, chunk scan up to 32k, vision ~8k).
  - Every call is stateless: the phase's system prompt and one user message. No chat history.
  - Calls in a phase run in parallel, at most the phase's concurrency at once.
  - Replies are JSON objects; fences and words around the object are tolerated, anything else is "invalid".
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import uuid
from typing import Any

from v6.entities import ModelRequest, ModelSettings
from v6.entities.call_record import CallRecord
from v6.models import Models

from ..entities import PhaseTelemetry, V7Settings
from ..money import Meter

FENCE = re.compile(r"^```[a-zA-Z]*\s*|\s*```\s*$")


class MeteredModels(Models):
  """v6's model layer, with every finished call's record handed to the meter as well."""

  def __init__(self, *args: Any, meter: Meter, **kwargs: Any):
    super().__init__(*args, **kwargs)
    self.meter = meter

  async def _finish(self, request, record: CallRecord, started, started_at, reply):  # pylint: disable=arguments-differ
    self.meter.intake_records.append(record)
    return await super()._finish(request, record, started, started_at, reply)


class IntakeCaller:

  def __init__(self, session: Any, settings: V7Settings, meter: Meter, run_log: Any = None, model: Any = None):
    self.session, self.settings, self.meter, self.run_log, self.model = session, settings, meter, run_log, model
    self.models: dict[str, Models] = {}
    self.locks = {"triage": asyncio.Semaphore(settings.triage_concurrency),
                  "precedence": asyncio.Semaphore(1),
                  "chunk_scan": asyncio.Semaphore(settings.chunk_concurrency),
                  "vision_pass": asyncio.Semaphore(settings.vision_concurrency)}
    self.caps = {"triage": settings.triage_max_tokens, "precedence": settings.precedence_max_tokens,
                 "chunk_scan": settings.chunk_max_tokens, "vision_pass": settings.vision_max_tokens}
    self.levels = {"triage": settings.triage_level, "precedence": settings.precedence_level,
                   "chunk_scan": settings.chunk_level, "vision_pass": settings.vision_level}
    self.counts: dict[str, int] = {}

  def _models(self, phase: str) -> Models:
    """The phase's model layer, made once, with the phase's output cap and the v7 prices."""
    if phase not in self.models:
      model_settings = ModelSettings(model=os.environ.get("MODEL_NAME", ""), prices=self.settings.prices,
                                     max_output_tokens=self.caps[base(phase)])
      self.models[phase] = MeteredModels(self.session, model_settings, model=self.model, run_log=self.run_log,
                                         meter=self.meter)
    return self.models[phase]

  async def call(self, phase: str, system: str, content: Any, tag: str = "") -> tuple[str, str, bool]:
    """One stateless call: (answer text, finish reason, answered). content is a string or a list of content parts
    (text and image_url, always in a user message). tag goes into the call's label (dev run logs: the document)."""
    # 1. The task's whole spend limit (score.py), when set, stops intake too.
    if self.meter.over_total():
      return "", "", False
    async with self.locks[base(phase)]:
      self.counts[phase] = self.counts.get(phase, 0) + 1
      request = ModelRequest(instructions=system, messages=[{"role": "user", "content": content}],
                             label=f"{phase} {self.counts[phase]} {tag}".strip(), phase=phase,
                             level=self.levels[base(phase)],
                             call_id=str(uuid.uuid4()))
      reply = await self._models(phase).call(request)
    return reply.text, reply.finish_reason, reply.ok

  def telemetry(self, phase: str, wall_sec: float, splits: int = 0) -> PhaseTelemetry:
    """The phase's counts from the meter's records of its calls."""
    records = [r for r in self.meter.intake_records if r.phase == phase]
    return PhaseTelemetry(phase=phase, calls=len(records), prompt_tokens=sum(r.input_tokens for r in records),
                          cached_tokens=sum(r.cached_tokens for r in records),
                          output_tokens=sum(r.output_tokens for r in records),
                          thinking_tokens=sum(r.thinking_tokens for r in records),
                          cost_usd=round(sum(r.dollars for r in records), 6), wall_sec=round(wall_sec, 1),
                          retries_or_splits=splits + sum(r.retries for r in records),
                          failed_calls=sum(r.outcome != "ok" for r in records))


def base(phase: str) -> str:
  """The phase whose settings a call uses: a comparison scan (chunk_scan_6) uses the chunk scan's."""
  return "chunk_scan" if phase.startswith("chunk_scan") else phase


def read_json(text: str) -> dict[str, Any] | None:
  """The JSON object in a reply (code fences and words around it allowed), or None."""
  text = FENCE.sub("", (text or "").strip())
  start, end = text.find("{"), text.rfind("}")
  if start < 0 or end <= start:
    return None
  try:
    value = json.loads(text[start:end + 1])
  except ValueError:
    return None
  return value if isinstance(value, dict) else None
