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

"""CallRecord: what is recorded for every model call (PRD-1, "It records for every call"). Counts only: never the
question or the answer, which hold task content."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class CallRecord:
  label: str                 # the step
  phase: str
  level: str                 # the thinking level
  question_chars: int = 0    # the size of the question
  answer_chars: int = 0      # the size of the answer
  input_tokens: int = 0      # all input tokens, cached ones included
  cached_tokens: int = 0
  output_tokens: int = 0     # all output tokens, thinking ones included: both are billed as output
  thinking_tokens: int = 0   # the thinking part of the output, when the gateway reports it
  raw_usage: dict[str, Any] = field(default_factory=dict)   # the gateway's counts as sent, to recompute the cost later
  dollars: float = 0.0       # what the call cost, each token type at its price
  seconds: float = 0.0       # time taken, retries and waits included
  retries: int = 0
  outcome: str = "ok"        # "ok", or the NoAnswer reason
