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

"""RegisterSpec: the register the task asks for, as its instruction states it, recorded with the deliverable."""

from dataclasses import dataclass, field


@dataclass
class RegisterSpec:
  file: str                       # the workbook or CSV that holds it (a zip's member is the file beside the zip)
  sheet: str = ""                 # its sheet, in a workbook
  columns: list[str] = field(default_factory=list)   # its columns, in order, as the instruction names them
  min_share: float | None = None  # the least share of requirements the instruction asks for, if it states one
  counts_against: str = ""        # what the instruction says counts against the register, in its words
