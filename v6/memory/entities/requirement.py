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

"""Requirement: one rule, one per document and clause."""

from dataclasses import dataclass, field
from typing import Any

from .source import Source


@dataclass
class Requirement:
  rule: str                       # the rule in words
  source: Source
  quote: str = ""                 # the model's best quote; with none, code takes the clause's own text (PRD-11)
  work_item: str = ""             # the item it binds ("" = the whole task)
  hard: bool = True
  value: str = ""
  unit: str = ""
  condition: str = ""             # when it applies
  status: str = "open"            # open, applied, met, failed, superseded
  document: str = ""              # the document as the register names it: number or title, with its revision
  cites: list[dict[str, str]] = field(default_factory=list)   # the clauses it cites as its basis: {document, clause}
  source_text: str = ""           # the original words at the source, stored by code (never the model's wording)
  limits: dict[str, Any] = field(default_factory=dict)   # the range a value must fall in: parameter, min, max, unit,
                                                         # min_included, max_included, condition (PRD-10)
  flag: str = ""                  # set by code: "number differs from page" when a number in the quote isn't in
                                  # source_text; the model and the review check it (D-36)
