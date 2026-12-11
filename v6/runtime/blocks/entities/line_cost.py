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

"""LineCost: one take-off line priced: its quantity, unit rates (with their record ids) and costs (PRD-15)."""

from dataclasses import dataclass
from typing import Any


@dataclass
class LineCost:
  code: str                               # the line's code
  quantity: Any                           # the quantity, with its unit
  rates: dict[str, Any]                   # each unit rate used (labor_hours_per_unit, labor_rate, equipment_price, material_price, subcontract_price) as a quantity
  records: dict[str, str]                 # each input (quantity and rates) -> the record id it came from
  labor_hours: Any                        # total labor hours
  labor_cost: Any                         # currency
  equipment: Any                          # currency
  material: Any                           # currency
  subcontract: Any                        # currency
  direct: Any                             # the line's direct cost
