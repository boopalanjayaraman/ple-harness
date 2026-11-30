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

"""WriterContent: what a build script gives a writer."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class WriterContent:
  rows: dict[str, list[dict[str, Any]]] = field(default_factory=dict)   # sheet or table -> records by column
  formulas: dict[str, dict[str, str]] = field(default_factory=dict)     # sheet -> column -> formula pattern
  sections: list[tuple[str, str]] = field(default_factory=list)         # (heading, text) for reports
  elements: list[dict[str, Any]] = field(default_factory=list)          # drawing or model elements
