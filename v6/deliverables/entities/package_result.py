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

"""PackageResult: one container built."""

from dataclasses import dataclass, field


@dataclass
class PackageResult:
  path: str
  members: list[str] = field(default_factory=list)
  size: int = 0
  missing: list[str] = field(default_factory=list)        # members the spec names that were not there
  kept: bool = False              # True when members were missing and the existing zip was left as it was
