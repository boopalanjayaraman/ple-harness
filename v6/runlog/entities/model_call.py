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

"""ModelCall: one call to the model."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ModelCall:
  call_id: str                    # a GUID
  seq: int                        # its number in the run, from 1
  role: str                       # the role or phase (one loop: "loop"; "final" for the last-chance call)
  purpose: str                    # a short label of why the call was made
  start_time: str
  end_time: str
  duration_s: float
  input_tokens: int               # gen_ai.usage.input_tokens; cached included
  cached_tokens: int
  output_tokens: int              # gen_ai.usage.output_tokens; thinking included
  thinking_tokens: int
  cost_usd: float
  retries: int
  outcome: str                    # "ok", or why there was no answer
  raw_usage: dict[str, Any] = field(default_factory=dict)   # the gateway's counts as returned
  step_kind: str = ""             # the stretch: plan, work, review, fix, resolve or final assembly (format 3)
  plan_item: str = ""             # the plan item the stretch works on, if any (format 3)
  round: int = 0                  # the improvement round (0 for pass 1) (format 3)
  pass_name: str = ""             # the pass: draft, round N, final assembly (format 4)
  item_calls_left: int = 0        # the item's calls left before this call (format 4)
  pass1_usd_left: float = 0.0     # what was left of pass 1's ceiling (format 4)
  usd_left: float = 0.0           # money left for new work (format 4)
  minutes_left: float = 0.0       # minutes until new work stops (format 4)
  # Dev runs only (empty otherwise):
  message_ids: list[str] = field(default_factory=list)      # the messages sent, in order
  tools_id: str = ""                                        # the tool list offered
  request_sha256: str = ""                                  # of json.dumps(the exact message list sent)
  reply: dict[str, Any] = field(default_factory=dict)       # text, tool_calls, finish_reason
