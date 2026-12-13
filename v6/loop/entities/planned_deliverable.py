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

"""PlannedDeliverable: one output a submitted plan names (V6_PLAN2), with its parts."""

from dataclasses import dataclass, field


@dataclass
class PlannedDeliverable:
  path: str                       # the output's path
  format: str                     # xlsx, md, zip, ...
  parts: list[str] = field(default_factory=list)   # its parts: "file > sheet", "file > section", a member
