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

"""Traced: a result that names the records behind it and a tag, so it is recorded as a calculation with those inputs
(an estimate's line names the rate records it used, PRD-15)."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Traced:
  value: Any                              # a quantity with its unit, or a text
  inputs: list[str] = field(default_factory=list)   # the record ids behind it
  tag: str = ""                           # e.g. "estimate"
