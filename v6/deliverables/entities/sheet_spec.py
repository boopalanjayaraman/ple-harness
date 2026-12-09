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

"""SheetSpec: one required sheet of a workbook."""

from dataclasses import dataclass, field


@dataclass
class SheetSpec:
  name: str
  header: list[str] = field(default_factory=list)         # row 1, in order
  live_formula_columns: list[str] = field(default_factory=list)
  rows: list[list[str]] = field(default_factory=list)       # required rows: the values of the first columns
  percent_formats: list[str] = field(default_factory=list)  # template columns formatted as percentages ("0.0%"),
                                                            # where a fraction (0.095) is the right value
