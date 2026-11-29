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

"""Conflict: where documents disagree (or a rule is unclear), and the decision that settles it."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Conflict:
  id: str
  topic: str
  says: str        # what each document says; for an unclear rule, what is unclear
  decision: str    # what governs; for an unclear rule, the strict reading followed
  rule: str = ""   # why: the order of precedence applied
