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

"""ModelSettings: the model layer's settings, read from the entry's settings file (submission.yaml env, PRD-1)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from .token_prices import TokenPrices


@dataclass
class ModelSettings:
  model: str = ""                 # MODEL_NAME: the one model the entry declares (the competition sets it)
  use_test_model: bool = False    # V5_MODEL=replay: the test model, which needs no network
  test_script: str = ""           # V5_REPLAY_FILE: the test model's prepared answers (JSON), relative to v5/
  stop_before_sec: float = 240    # V5_STOP_BEFORE_SEC: no new call this close to the deadline
  usd_limit: float = 0.0          # V5_USD_LIMIT: the task's cost limit in US dollars (0: none)
  prices: TokenPrices = field(default_factory=TokenPrices)   # V5_PRICES: e.g. "input=2,cached=0.2,output=10"
  log_dir: str = ""               # V5_LOG_DIR: the local log folder (counts only); unset in a submission
  max_output_tokens: int = 32000  # MAX_OUTPUT_TOKENS: the longest answer

  @classmethod
  def from_env(cls) -> ModelSettings:
    env = os.environ.get
    return cls(model=env("MODEL_NAME", ""), use_test_model=env("V5_MODEL") == "replay",
               test_script=env("V5_REPLAY_FILE", ""), stop_before_sec=float(env("V5_STOP_BEFORE_SEC") or 240),
               usd_limit=float(env("V5_USD_LIMIT") or 0), prices=TokenPrices.parse(env("V5_PRICES", "")),
               log_dir=env("V5_LOG_DIR", ""),
               max_output_tokens=int(env("MAX_OUTPUT_TOKENS") or 32000))
