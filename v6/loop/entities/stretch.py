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

"""Stretch: one run of calls with its own conversation (the plan step, one plan item, or one review)."""

from dataclasses import dataclass


@dataclass
class Stretch:
  mode: str                       # plan, work or review: what the tools allow and how the stretch ends
  phase: str                      # the cost phase and the generic purpose label: plan, work, review, fix
  label: str                      # the purpose label in dev runs, e.g. "work plan-4: size C01 cables"
  brief: str                      # the stretch's first message: what this stretch must do, with what it needs
  max_calls: int                  # the stretch's own call cap
  item_id: str = ""               # the plan item it works on (work mode)
  # V6_PLAN2: the backstop's count of calls with no progress, its last progress mark and whether it was sent; and
  # whether the review was told money or time is short.
  still: int = 0
  mark: tuple | None = None
  backstop_sent: bool = False
  told_short: bool = False
