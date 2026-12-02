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

"""ModelReply: what one model call gives back (PRD-1, "It gives back"): the answer, or the reason there is none."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .tool_call import ToolCall


class NoAnswer:
  """Why a call gave no answer. The calling code decides what to do next."""
  TOO_LONG = "too_long"   # the conversation no longer fits the model: shorten it and call again
  BUDGET = "budget"       # the task's cost limit is reached: no more calls
  TIME_UP = "time_up"     # too close to the task's deadline to start or wait for a call
  REJECTED = "rejected"   # the request was refused; sending it again unchanged would be refused again


@dataclass
class ModelReply:
  text: str = ""                                               # the answer in words
  tool_calls: list[ToolCall] = field(default_factory=list)     # the tools the model asks to run
  message: dict[str, Any] | None = None   # the model's turn exactly as returned, to add to the conversation
  no_answer: str = ""                     # a NoAnswer reason; "" when the call was answered
  finish_reason: str = ""                 # why the answer ended; "length": cut off at the output limit
  input_tokens: int = 0                   # the request's real size as the gateway counted it (the context builder
                                          # calibrates its estimate on it)

  @property
  def ok(self) -> bool:
    return not self.no_answer

  @classmethod
  def failed(cls, reason: str) -> ModelReply:
    return cls(no_answer=reason)
