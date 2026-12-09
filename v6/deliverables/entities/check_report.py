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

"""CheckReport: the result of check."""

from dataclasses import dataclass, field

from .check_problem import CheckProblem


@dataclass
class CheckReport:
  problems: list[CheckProblem] = field(default_factory=list)
  checked: list[str] = field(default_factory=list)        # the outputs checked

  @property
  def ok(self) -> bool:
    """No blocking problem (coverage notes are reported, but do not count)."""
    return not any(p.blocking for p in self.problems)
