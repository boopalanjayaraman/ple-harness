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

"""FactConflict: two facts for the same quantity whose values differ, from different documents (D-71)."""

from dataclasses import dataclass


@dataclass
class FactConflict:
  name: str                       # the quantity, as the facts name it
  unit: str                       # their unit
  work_item: str                  # the work item they are for ("" for the task)
  first_id: str                   # one fact: its id, value and document
  first_value: str
  first_document: str
  second_id: str                  # the other
  second_value: str
  second_document: str
