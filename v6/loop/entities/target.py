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

"""Target: one thing an item writes, whose change is looked for (the done rule, run18 fix 4)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Target:
  kind: str                       # sheet, rows (a key's rows, in one sheet or, with no sheet, in every sheet), section,
                                  # file
  file: str = ""                  # the file's name in lower case ("" for any file of the deliverable)
  sheet: str = ""                 # the sheet's name in lower case
  key: str = ""                   # the rows' key (a work item's id), in lower case
  section: str = ""               # the report section's name in lower case

  @property
  def label(self) -> str:
    return " > ".join(p for p in (self.file, self.sheet, self.key, self.section) if p) or self.kind
