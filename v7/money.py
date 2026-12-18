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
"""Meter: what the run has spent, kept apart for intake and the loop, and the loop's money shares.

Decisions:
  - Intake is not capped while testing (override 2); the loop budget (V7_LOOP_BUDGET_USD, a $50 fuse for the first
    baseline runs) applies to the planner, worker, verifier and fix rounds only, so intake's cost is never taken
    from it.
  - The shares mirror the control's time shares: the planner wraps up at min(10 % of the budget, $2.50) spent, the
    worker's first pass when 25 % is left, the verifier when 12.5 % is left; a verifier, fix round or gate retry
    starts only with min_step_usd before its wrap-up point.
  - The dollars are estimates from the token counts at V7_PRICES (the gateway's counts, read the way v6 reads them:
    thinking tokens count as output). They are not the billed amount.
  - score.py's spend limit (V7_USD_LIMIT), when set, stops every call once intake and loop together reach it.
"""

from __future__ import annotations

from typing import Any

from v6.entities.call_record import CallRecord
from v6.models import Models

from .entities import RoleCost, TurnGrowth, V7Settings


class Meter:

  def __init__(self, settings: V7Settings):
    self.settings = settings
    self.intake_records: list[CallRecord] = []   # every intake call, from v6's model layer
    self.roles: dict[str, RoleCost] = {}         # planner, worker, verifier_N, fix_round_N
    self.growth: list[TurnGrowth] = []           # per loop call: prompt size and its growth (7d)
    self._last_prompt: dict[str, int] = {}

  # ------------------------------------------------------------------------------------------ totals
  def intake_cost(self) -> float:
    return sum(r.dollars for r in self.intake_records)

  def loop_cost(self) -> float:
    return sum(r.cost_usd for r in self.roles.values())

  def total_cost(self) -> float:
    return self.intake_cost() + self.loop_cost()

  def loop_left(self) -> float:
    return self.settings.loop_budget_usd - self.loop_cost()

  def over_total(self) -> bool:
    """score.py's spend limit for the whole task is reached (never when unset)."""
    return bool(self.settings.usd_limit_total) and self.total_cost() >= self.settings.usd_limit_total

  def loop_spent_out(self) -> bool:
    """No loop call may start: the loop budget, or the whole task's limit, is used up."""
    return self.loop_left() <= 0 or self.over_total()

  def money_for(self, wrap_usd: float) -> bool:
    """A step whose wrap-up comes when wrap_usd is left may start: at least min_step_usd before it."""
    return not self.over_total() and self.loop_left() - wrap_usd >= self.settings.min_step_usd

  # ------------------------------------------------------------------------------------------ recording
  def add_loop_call(self, role: str, usage: dict[str, Any], images: int, seq: int) -> CallRecord:
    """One loop call's usage, priced and added to its role; also its prompt growth."""
    # 1. The counts, read as v6 reads them (cached inside prompt, thinking inside output), and the price.
    record = CallRecord(label=role, phase=role, level="")
    Models._read_usage(usage or {}, record)   # pylint: disable=protected-access
    record.dollars = self.settings.prices.dollars(record.input_tokens, record.cached_tokens, record.output_tokens)

    # 2. The role's totals.
    cost = self.roles.setdefault(role, RoleCost())
    cost.calls += 1
    cost.prompt_tokens += record.input_tokens
    cost.cached_tokens += record.cached_tokens
    cost.output_tokens += record.output_tokens
    cost.thinking_tokens += record.thinking_tokens
    cost.cost_usd += record.dollars

    # 3. How much the prompt grew since this role's previous call, with the pictures in it.
    family = role.split("_")[0]   # a fix round continues the worker's conversation
    family = "worker" if family in ("worker", "fix", "gate") else family
    growth = record.input_tokens - self._last_prompt.get(family, record.input_tokens)
    self._last_prompt[family] = record.input_tokens
    self.growth.append(TurnGrowth(role=role, seq=seq, prompt_tokens=record.input_tokens, growth=growth,
                                  images_in_context=images))
    return record
