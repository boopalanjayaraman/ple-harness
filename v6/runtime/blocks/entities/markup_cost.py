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

"""MarkupCost: one markup step, applied in the basis's order (PRD-15)."""

from dataclasses import dataclass
from typing import Any


@dataclass
class MarkupCost:
  name: str                               # e.g. "overhead"
  rate: float                             # as a fraction (9.5 % is 0.095)
  record: str                             # the record id of its rate
  base: Any                               # the amount it applies to
  base_names: list[str]                   # what the base adds up: "direct" and the markups before it
  amount: Any                             # rate times base
