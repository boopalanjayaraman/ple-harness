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

"""What a requirement record must hold to make a register row that counts (the v6 register work, Dec 9): one clause,
not a range or a list.

Decisions:
  - A clause is a section, paragraph, table or figure number. A range of numbered clauses ("4.7-4.14", "4.7 to
    4.14") or a list of them ("2.2, 2.3") is refused with a request to split it: a register row is matched clause by
    clause, so a range loses the clauses inside it. A hyphen inside one clause number ("3-11.2.1") is not a range.
  - Whether a number in the quote is the governing value is the model's judgement, not a check here: the work
    instructions ask for it, and the review checks each register row against its source.
"""

from __future__ import annotations

import re

from .entities import Requirement

DOTTED = r"\d+(?:\.\d+)+"
RANGE = re.compile(rf"({DOTTED})\s*(?:-|–|—|\bto\b|\bthrough\b|\bthru\b)\s*({DOTTED})", re.I)
LIST = re.compile(rf"\d+(?:\.\d+)*[a-z]?\s*(?:,|;|\band\b|&)\s*(?:section\s+|table\s+|figure\s+)?\d", re.I)


def requirement_problems(requirement: Requirement) -> str:
  """"" when the requirement can make a register row; else what to change."""
  clause = requirement.source.clause.strip()
  # 1. One clause.
  if not clause:
    return "a requirement needs its clause (the section, paragraph, table or figure number), in source.clause"
  if RANGE.search(clause) or LIST.search(clause):
    return (f"clause {clause!r} names several clauses: record one requirement per clause (for example one for "
            "4.7 and one for 4.8), never a range or a list")
  return ""
