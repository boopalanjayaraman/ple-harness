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
not a range, and the governing number with its unit whenever the quoted clause states one.

Decisions:
  - A clause is a section, paragraph, table or figure number. A range of numbered clauses ("4.7-4.14", "4.7 to
    4.14") or a list of them ("2.2, 2.3") is refused with a request to split it: a register row is matched clause by
    clause, so a range loses the clauses inside it. A hyphen inside one clause number ("3-11.2.1") is not a range.
  - A quote that holds a standalone number (not the digits inside an id such as C01) states a number: the record
    must give it as value, with its unit when the quote has one.
"""

from __future__ import annotations

import re

from .entities import Requirement

DOTTED = r"\d+(?:\.\d+)+"
RANGE = re.compile(rf"({DOTTED})\s*(?:-|–|—|\bto\b|\bthrough\b|\bthru\b)\s*({DOTTED})", re.I)
LIST = re.compile(rf"\d+(?:\.\d+)*[a-z]?\s*(?:,|;|\band\b|&)\s*(?:section\s+|table\s+|figure\s+)?\d", re.I)
STANDALONE_NUMBER = re.compile(r"(?<![\w.\-])\d+(?:[.,]\d+)?(?![\w\-])")


def requirement_problems(requirement: Requirement) -> str:
  """"" when the requirement can make a register row; else what to change."""
  clause = requirement.source.clause.strip()
  # 1. One clause.
  if not clause:
    return "a requirement needs its clause (the section, paragraph, table or figure number), in source.clause"
  if RANGE.search(clause) or LIST.search(clause):
    return (f"clause {clause!r} names several clauses: record one requirement per clause (for example one for "
            "4.7 and one for 4.8), never a range or a list")

  # 2. The number the clause states, as value.
  if STANDALONE_NUMBER.search(requirement.quote) and not str(requirement.value).strip():
    return "the quoted clause states a number: give it as value, with its unit"
  return ""
