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

"""agent_mem: the helper the model's scripts import inside the task container (copied there by bridges.py).

Standard library only (task containers differ). Writes one JSON file per call to /tmp/agent_mem/outbox/; the harness
collects them after the script's `run`. Reads the export with load_memory().
"""

from __future__ import annotations

from typing import Any


def note_fact(name: str, value: Any, unit: str, document: str, page: str, quote: str, work_item: str = "",
              clause: str = "") -> None:
  """A fact with its source, to be source-checked and recorded."""
  raise NotImplementedError


def note_calculation(name: str, result: Any, unit: str, inputs: list[str], script: str, function: str,
                     work_item: str = "") -> None:
  """A computed result, with the facts it used (their ids) and the script that made it."""
  raise NotImplementedError


def load_memory() -> dict:
  """The read-only export: requirements, facts and work items."""
  raise NotImplementedError
