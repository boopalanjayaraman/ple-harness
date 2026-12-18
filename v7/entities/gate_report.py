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
"""GateReport: one finish-gate check's result. The gate reports; it never edits files."""

from dataclasses import dataclass, field


@dataclass
class GateReport:
  failures: list[str] = field(default_factory=list)   # one plain sentence each, naming the file
  checked: list[str] = field(default_factory=list)    # the files checked
  scope: str = ""                 # listed | none | output folder (missing or malformed list)
  engines: list[str] = field(default_factory=list)    # the recalculation engine per workbook: soffice | formulas

  @property
  def passed(self) -> bool:
    return not self.failures
