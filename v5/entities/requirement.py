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

"""Requirement: one rule the deliverables must meet, with its source."""

from __future__ import annotations

from dataclasses import dataclass, field

KINDS = ("hard", "soft", "format", "deliverable")


@dataclass
class Requirement:
  id: str
  text: str                 # the rule in one sentence, with its number and unit
  quote: str                # the source's own words
  file: str                 # the source document, or "instruction"
  page: str = ""
  clause: str = ""
  applies_to: list[str] = field(default_factory=list)   # the deliverables, parts or items it binds
  kind: str = "hard"        # hard: a design rule with a limit; format: what a file must contain;
                            # deliverable: what to hand in; soft: a preference
  verified: bool = False    # the harness found the quote in the source
