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

"""check: the deliverables against the spec (PRD-8). Runs in the harness's own container on copies of the outputs.

Finds: a missing file, a wrong name, a missing sheet or column, a value where a live formula is required, a file
that will not open, a zip member in a subfolder or missing, an app output not found.
"""

from __future__ import annotations

from typing import Any

from ..memory.memory import Memory
from .entities import CheckReport, DeliverableSpec


async def check(spec: DeliverableSpec, session: Any, memory: Memory) -> CheckReport:
  """The problems found (empty when all is right); each deliverable's status in memory is updated."""
  raise NotImplementedError
