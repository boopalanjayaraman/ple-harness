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
"""V7Settings: every v7 setting in one place, read from the environment (submission.yaml env, or score.py --set), so
a measured run can change them without code changes (PRD-V7S-03 §4, PRD-V7S-01)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from v6.entities.token_prices import TokenPrices

# Gemini 4 Argon, standard global price after Dec 1 (US dollars per million tokens). A non-global Vertex endpoint
# costs 10 % more (input=4.4,cached=0.22,output=22.0); set V7_PRICES for that.
DEFAULT_PRICES = "input=4.0,cached=0.2,output=20.0"


@dataclass
class V7Settings:
  # Money for the loop after intake (intake is not capped while testing).
  loop_budget_usd: float = 50.0       # V7_LOOP_BUDGET_USD: a runaway fuse for the first baseline runs
  planner_share: float = 0.10         # the planner wraps up at this share of the loop budget ...
  planner_cap_usd: float = 2.50       # ... or at this many dollars, whichever comes first (D-110: back to $2.50,
                                      # now that the planner only confirms; D-106 had raised it to $5)
  planner_level: str = "medium"       # D-110: the planner's other calls think at this level (the loop's is high)
  planner_max_tool_calls: int = 10    # D-110: then it wraps up
  planner_wrap_level: str = "low"     # the planner's wrap-up call thinks at this level ...
  planner_wrap_tokens: int = 8192     # ... and writes at most this many tokens, to end well inside WRAP_UP_SEC
  worker_reserve: float = 0.25        # the worker's first pass wraps up when this share is left
  verifier_reserve: float = 0.125     # the verifier wraps up when this share is left
  min_step_usd: float = 0.50          # a verifier, fix round or gate retry starts only with this much before its wrap-up
  usd_limit_total: float = 0.0        # V7_USD_LIMIT: score.py's spend limit for the whole task (0: none)
  prices: TokenPrices = field(default_factory=lambda: TokenPrices.parse(DEFAULT_PRICES))
  # Runs.
  intake_only: bool = False           # V7_INTAKE_ONLY: stop after intake (dev runs)
  stop_after_phase0: bool = False     # V7_STOP_AFTER_PHASE0: stop after the free Python base, with a cost estimate
  stop_after_phase2: bool = False     # V7_STOP_AFTER_PHASE2: stop after triage and precedence, to review the routing
  use_test_model: bool = False        # V7_MODEL=replay: the v6 test model, no network
  test_script: str = ""               # V7_REPLAY_FILE: its prepared answers, relative to v7/
  log_dir: str = "/logs/agent/v7"     # V7_LOG_DIR: the run log, in the task container
  memory_dir: str = "/tmp/agent_mem"  # V7_MEMORY_DIR: the intake database and pictures, in the harness container
  task_mem_dir: str = "/tmp/agent_mem"  # where intake_summary.md and system_env.json go in the task container
  # Intake.
  phase0_time_sec: float = 1800       # Phase 0's converters stop starting new files after this long
  chunk_pages: int = 20               # V7_CHUNK_PAGES: pages per chunk scan (15-25 by default)
  chunk_overlap_pages: int = 1
  chunk_cell_chars: int = 40000       # characters of spreadsheet prose per chunk
  triage_concurrency: int = 8
  chunk_concurrency: int = 8
  vision_concurrency: int = 6
  triage_max_tokens: int = 4096
  precedence_max_tokens: int = 32000
  chunk_max_tokens: int = 32000
  vision_max_tokens: int = 8192
  triage_level: str = "low"           # thinking level per phase: low, medium, high
  precedence_level: str = "high"
  chunk_level: str = "medium"
  vision_level: str = "low"
  max_vision_images: int = 0          # 0: no cap while testing (the count is logged)
  triage_head_pages: int = 5          # triage sees the first pages ...
  triage_tail_pages: int = 2          # ... and the last ones of a longer file
  triage_sample_rows: int = 5
  render_dpi: int = 150
  max_image_side: int = 2000          # pixels, the longer side of every picture sent to the model
  min_image_px: int = 64              # smaller standalone images are icons: skipped
  min_image_bytes: int = 2048
  drawing_min_paths: int = 150        # a PDF page with at least this many vector paths is a drawing sheet, whatever
                                      # its text length (D-110; the 1,500-character text limit is gone)
  # Routing (rev v1.2): a file is scanned whole only within these sizes; larger ones are indexed and deferred.
  max_auto_scan_tokens: int = 150000       # est. tokens (characters / 4) for a non-governing file, and for XML text
  max_governing_scan_tokens: int = 300000  # est. tokens for a governing file
  max_auto_scan_pages: int = 200           # pages, also a gate for non-governing files (Boopalan, Dec 18)
  # Dev runs only.
  resume_db: str = ""                 # V7_RESUME_DB: an earlier run's memory.db (relative to v7/) to start from
  resume_after: str = "phase1"        # V7_RESUME_AFTER: phase1 (run Phase 2 on) or phase2 (run Phase 3 on)
  compare_chunk_pages: int = 0        # V7_COMPARE_CHUNK_PAGES: scan some documents again at this chunk size ...
  compare_docs: str = ""              # V7_COMPARE_DOCS: ... these (comma-separated parts of their paths), in a copy
  # Gate.
  gate_max_failures: int = 4
  register_check: bool = False        # V7_REGISTER_CHECK: the register coverage check (D-107 (a), draft): off until
                                      # measured alone on the test task
  soffice_timeout_sec: int = 120

  @classmethod
  def from_env(cls) -> V7Settings:
    env = os.environ.get
    s = cls()
    # 1. Numbers, by name: V7_<NAME> overrides the field of the same name.
    for name, value in vars(s).items():
      raw = env("V7_" + name.upper())
      if raw in (None, "") or isinstance(value, TokenPrices):
        continue
      if isinstance(value, bool):
        setattr(s, name, raw.lower() in ("1", "true", "yes"))
      elif isinstance(value, int):
        setattr(s, name, int(float(raw)))
      elif isinstance(value, float):
        setattr(s, name, float(raw))
      else:
        setattr(s, name, raw)
    # 2. The names score.py and the v6 conventions use.
    s.usd_limit_total = float(env("V7_USD_LIMIT") or 0)
    s.use_test_model = env("V7_MODEL") == "replay"
    s.prices = TokenPrices.parse(env("V7_PRICES") or DEFAULT_PRICES)
    return s

  def planner_wrap_usd(self) -> float:
    """Loop money left at which the planner wraps up: min(10 % of the budget, $2.50) spent."""
    return self.loop_budget_usd - min(self.planner_share * self.loop_budget_usd, self.planner_cap_usd)
