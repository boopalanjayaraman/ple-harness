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

"""PhaseResult: how one phase (or the review) ended."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class PhaseResult:
  summary: str = ""                                    # the model's summary, given when it finished
  gaps: list[str] = field(default_factory=list)        # what the "done when" check still found open
  problems: list[dict[str, Any]] | None = None         # the review's problems (None: it gave no report)
  ended_by: str = ""                                   # finish, limit, no report, or a NoAnswer reason
  calls: int = 0                                       # model calls made
  refusals: int = 0                                    # finishes sent back because the phase was not done
