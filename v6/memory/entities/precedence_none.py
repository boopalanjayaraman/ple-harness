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

"""PrecedenceNone: the decision that no document settles precedence (the fixed kind precedence_none)."""

from dataclasses import dataclass, field


@dataclass
class PrecedenceNone:
  reason: str                                             # why none could be determined
  documents_checked: list[str] = field(default_factory=list)   # where an order of precedence was looked for
