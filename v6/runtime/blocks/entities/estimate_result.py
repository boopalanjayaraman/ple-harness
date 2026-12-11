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

"""EstimateResult: an estimate priced by the engine (PRD-15)."""

from dataclasses import dataclass
from typing import Any


@dataclass
class EstimateResult:
  currency: str                           # e.g. "USD"
  alternatives: list[Any]                 # its AlternativeCosts
  recommended: dict[str, str]             # each work item -> the recommended alternative (empty when none is asked for)
