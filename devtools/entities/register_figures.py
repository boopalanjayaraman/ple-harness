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

"""RegisterFigures: a run's register figures as the grader's output gives them."""

from dataclasses import dataclass, field


@dataclass
class RegisterFigures:
  recall_hard: float | None = None     # register_recall_hard (run-level)
  rows_filed: int | None = None        # register_rows_filed (run-level): the rows the grader read
  wrong_rows: int | None = None        # register_wrong_rows (run-level)
  missing_by_item: dict[str, int] = field(default_factory=dict)   # each item's missing register rows
  per_item_recall: bool = False        # whether the output gives a recall per item (it has not so far)
