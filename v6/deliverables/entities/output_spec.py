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

"""OutputSpec: one required output."""

from dataclasses import dataclass, field

from .findings_spec import FindingsSpec
from .register_spec import RegisterSpec
from .sheet_spec import SheetSpec


@dataclass
class OutputSpec:
  name: str                       # the path in the task's container, or the app target (e.g. "mail: reply to X")
  format: str                     # xlsx, csv, md, docx, pdf, dxf, json, ifc, py, zip, app, final message
  template: str = ""              # the template it must follow, if any
  sheets: list[SheetSpec] = field(default_factory=list)
  columns: list[str] = field(default_factory=list)        # csv
  sections: list[str] = field(default_factory=list)       # reports
  members: list[str] = field(default_factory=list)        # a container's members, at its root unless a path says so
  register: RegisterSpec | None = None                    # the register this output holds or names, if any
  findings: FindingsSpec | None = None                    # the findings list this output holds or names, if any
