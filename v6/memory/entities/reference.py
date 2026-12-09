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

"""Reference: a document name as requirements cite it, resolved by the model to a task file, or "not provided"
(PRD-11 item 13)."""

from dataclasses import dataclass


@dataclass
class Reference:
  name: str                       # the cited document's name as the citing clause writes it ("Criteria A")
  document: str = ""              # the task file it resolves to (its path), or "" when not provided
  status: str = "provided"        # provided, not provided
  reason: str = ""                # why this file (or why none)
