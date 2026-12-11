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

  import sys; sys.path.insert(0, "/tmp/agent_work"); import agent_mem
  agent_mem.note_fact("soil resistivity", 90, "C-cm/W", "geo/report.pdf", "12", "rho = 90 C-cm/W", work_item="C03")

Standard library only (task containers differ). Each call writes one JSON file to the outbox; the harness collects
them after the script's `run` and checks each fact's quote at its source. load_memory() reads the export.
The folder is /tmp/agent_work, or AGENT_MEM_DIR when set (tests).
"""

from __future__ import annotations

import json
import os
import time
import uuid
from typing import Any

ROOT = os.environ.get("AGENT_MEM_DIR", "/tmp/agent_work")


def _write(kind: str, fields: dict[str, Any]) -> None:
  """One outbox file per entry, written whole (a temporary name, then renamed), so the harness never reads half."""
  folder = os.path.join(ROOT, "outbox")
  os.makedirs(folder, exist_ok=True)
  name = f"{time.time_ns()}-{uuid.uuid4().hex[:8]}.json"
  with open(os.path.join(folder, name + ".tmp"), "w", encoding="utf8") as f:
    json.dump({"kind": kind, "fields": fields}, f, default=str)
  os.replace(os.path.join(folder, name + ".tmp"), os.path.join(folder, name))


def note_fact(name: str, value: Any, unit: str, document: str, page: str, quote: str, work_item: str = "",
              clause: str = "") -> None:
  """A fact with its source, to be source-checked and recorded."""
  _write("fact", {"name": name, "value": str(value), "unit": unit, "work_item": work_item, "quote": quote,
                  "source": {"document": document, "page": str(page), "clause": clause}})


def note_calculation(name: str, result: Any, unit: str, inputs: list[str], script: str, function: str = "",
                     work_item: str = "", requirements: list[str] | None = None) -> None:
  """A computed result, with the facts it used (their ids), the script that made it, and the ids of the requirements
  it applies (each tested against its limits when recorded)."""
  _write("calculation", {"name": name, "result": str(result), "unit": unit, "inputs": list(inputs),
                         "script": script, "function": function, "work_item": work_item,
                         "requirements": list(requirements or [])})


def load_memory() -> dict:
  """The read-only export: requirements, facts and work items."""
  with open(os.path.join(ROOT, "memory_export.json"), encoding="utf8") as f:
    return json.load(f)
