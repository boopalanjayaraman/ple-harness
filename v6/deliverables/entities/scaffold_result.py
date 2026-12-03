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

"""ScaffoldResult: what the scaffold wrote or added, per output."""

from dataclasses import dataclass, field


@dataclass
class ScaffoldResult:
  written: list[str] = field(default_factory=list)   # one line per output changed: what was added
  left: list[str] = field(default_factory=list)      # outputs left alone, with why (complete, or a format not scaffolded)
