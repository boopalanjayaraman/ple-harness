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

"""LookupResult: a value looked up in a table, and the row it came from."""

from dataclasses import dataclass
from typing import Any


@dataclass
class LookupResult:
  value: Any                              # the value found (interpolated only when the rule says so)
  row: int                                # the row it came from (the lower row when interpolated)
  rule: str                               # the rule used: exact, next_higher, next_lower, interpolate
