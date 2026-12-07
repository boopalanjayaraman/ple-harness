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

"""CheckResult: one of the grader's checks on one item, as its output gives it, with the cause read from it."""

from dataclasses import dataclass


@dataclass
class CheckResult:
  name: str                       # the check's name in the grader's output (e.g. "H04_ampacity")
  passed: bool
  message: str                    # the grader's note for it ("ok", "350 A x 2 vs 640", ...); "" when it gives none
  cause: str = ""                 # for a failed check: missing item, missing value, wrong value (numerical), wrong
                                  # unit, format or structure, or unknown
