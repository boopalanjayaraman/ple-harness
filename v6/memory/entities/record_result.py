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

"""RecordResult: what adding or updating a record gave back."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class RecordResult:
  accepted: bool
  record_id: str = ""             # e.g. "req-12"; set when accepted
  reason: str = ""                # why it was rejected (e.g. "quote not found at doc X p12")
  warning: str = ""               # a warning the model must confirm (record again with confirm) before it is kept
  notes: list[str] = field(default_factory=list)   # what else happened: a conflict found, a plan item opened
