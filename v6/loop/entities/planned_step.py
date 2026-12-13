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

"""PlannedStep: one step of a submitted plan item (V6_PLAN2): the tool it uses and what it does."""

from dataclasses import dataclass


@dataclass
class PlannedStep:
  tool: str                       # one of the worker's tools (search, read, record, solve, run, write, check, finish)
  does: str                       # what the step does with it
