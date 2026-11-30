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

"""DeliverableEntry: one required output, its spec, status and check result."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class DeliverableEntry:
  name: str                       # the output path, app target, or "final message"
  format: str
  expected: dict[str, Any] = field(default_factory=dict)   # the output's spec (from deliverable preparation)
  status: str = "missing"         # missing, built, checked
  check_result: str = ""          # the problems found, or "ok"
