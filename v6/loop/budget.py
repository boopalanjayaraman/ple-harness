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

"""Budget: the run's limits (PRD-13). No overall call cap (D-60): a run is limited by money and time.

  - Money: the model layer's limit ($15 a task in dev runs). New work stops when what is left would no longer pay for
    final assembly's F calls (D-56): F times the run's own average call, doubled, since final assembly's requests
    carry the whole deliverable's state.
  - Time: new work stops 4 h 15 min after the start (or earlier when the platform's deadline is nearer than final
    assembly needs), so final assembly fits inside 4.5 h.
  - Pass 1's ceiling (D-59): 30 % of the money limit, and up to 10 % more only to draft work items still undrafted.
    The plan is told it in calls too, at the run's average call (until there is one, the settings' estimate).
"""

from __future__ import annotations

import time
from typing import Any, Callable

from ..entities import LoopSettings
from .entities import BudgetState

FINAL_SAFETY = 2   # final assembly's calls are counted at twice the average call


class Budget:

  def __init__(self, settings: LoopSettings, models: Any, session: Any, clock: Callable[[], float] = time.monotonic):
    self.settings = settings
    self.models = models       # the model layer: the money spent and its limit
    self.session = session     # the platform's deadline (time_left)
    self.clock = clock
    self.started = clock()

  # ------------------------------------------------------------------------------------------ money
  def usd_limit(self) -> float:
    return self.models.settings.usd_limit

  def usd_spent(self) -> float:
    return self.models.dollars_spent()

  def call_usd(self, calls: int) -> float:
    """The run's own average call, once it has one; until then the settings' estimate."""
    spent = self.usd_spent()
    return spent / calls if calls and spent else self.settings.call_usd

  def final_reserve_usd(self, calls: int) -> float:
    """Final assembly's money, kept back from new work; none when the run stops after the plan step (no final
    assembly: on Dec 12 a $0.50 plan trial kept back $0.64 and made no call)."""
    if getattr(self.settings, "stop_after_plan", False):
      return 0.0
    return self.settings.final_calls * self.call_usd(calls) * FINAL_SAFETY

  # ------------------------------------------------------------------------------------------ time
  def elapsed_sec(self) -> float:
    return self.clock() - self.started

  def new_work_stop(self, calls: int) -> str:
    """Why new work must stop now ("time limit", "cost limit"), or "" while it may go on."""
    # 1. Time: 4 h 15 min since the start, or the platform's deadline too near for final assembly and hand-in.
    if self.elapsed_sec() >= self.settings.work_stop_sec:
      return "time limit"
    left = self.session.time_left()
    final_sec = self.settings.run_end_sec - self.settings.work_stop_sec
    if left is not None and left < self.settings.reserve_sec + final_sec:
      return "time limit"

    # 2. Money: final assembly's share is never spent on new work.
    limit = self.usd_limit()
    if limit and self.usd_spent() >= limit - self.final_reserve_usd(calls):
      return "cost limit"
    return ""

  def final_stop(self) -> str:
    """Why final assembly must stop now, or "" (its money is the model layer's limit itself)."""
    left = self.session.time_left()
    if self.elapsed_sec() >= self.settings.run_end_sec or (left is not None and left < self.settings.reserve_sec):
      return "time limit"
    return ""

  # ------------------------------------------------------------------------------------------ pass 1
  def pass1_ceiling_usd(self, overrun: bool = False) -> float:
    share = self.settings.pass1_share + (self.settings.pass1_overrun if overrun else 0)
    return self.usd_limit() * share

  def pass1_reached(self, overrun: bool = False) -> bool:
    """True once pass 1 has spent its ceiling (with the overrun, when asked); never without a money limit."""
    return bool(self.usd_limit()) and self.usd_spent() >= self.pass1_ceiling_usd(overrun)

  def pass1_calls(self) -> int:
    """Pass 1's ceiling in calls, as the plan is told it (0 without a money limit)."""
    return int(self.pass1_ceiling_usd() / self.settings.call_usd) if self.usd_limit() else 0

  def share_left(self, calls: int) -> float:
    """The smaller of the shares of money and time left for new work (money counts as all left without a limit)."""
    limit = self.usd_limit()
    money = self.state(calls).usd_left / limit if limit else 1.0
    time_share = max(0.0, self.settings.work_stop_sec - self.elapsed_sec()) / self.settings.work_stop_sec
    return min(money, time_share)

  # ------------------------------------------------------------------------------------------ where it stands
  def state(self, calls: int) -> BudgetState:
    limit, spent = self.usd_limit(), self.usd_spent()
    usd_left = max(0.0, limit - self.final_reserve_usd(calls) - spent) if limit else 0.0
    pass1_left = max(0.0, self.pass1_ceiling_usd() - spent) if limit else 0.0
    minutes_left = max(0.0, (self.settings.work_stop_sec - self.elapsed_sec()) / 60)
    return BudgetState(calls=calls, usd_spent=round(spent, 4), usd_limit=limit, usd_left=round(usd_left, 4),
                       pass1_usd_left=round(pass1_left, 4), minutes_used=round(self.elapsed_sec() / 60, 1),
                       minutes_left=round(minutes_left, 1))
