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

"""BudgetState: where the run stands against its limits at one moment (D-58, D-60), for state.json and the run log."""

from dataclasses import dataclass


@dataclass
class BudgetState:
  calls: int                      # model calls so far
  usd_spent: float                # money spent so far
  usd_limit: float                # the money limit (0: none)
  usd_left: float                 # money left for new work (final assembly's share kept back; 0 when no limit)
  pass1_usd_left: float           # what is left of pass 1's ceiling (0 when no limit or once it is reached)
  minutes_used: float             # since the run started
  minutes_left: float             # until new work stops
