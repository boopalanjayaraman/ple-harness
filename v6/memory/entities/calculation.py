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

"""Calculation: a computed result, traceable to its inputs and script."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Calculation:
  name: str
  result: str
  script: str                     # the script file, in the task container
  function: str = ""
  inputs: list[str] = field(default_factory=list)   # ids of the facts it used
  unit: str = ""
  work_item: str = ""
  requirements: list[str] = field(default_factory=list)   # the ids of the requirements it applies
  tag: str = ""                   # what it belongs to, e.g. "estimate" (PRD-15); "" for a plain calculation
