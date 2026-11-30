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

"""RunStart: the first record of a run."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class RunStart:
  time: str                       # ISO 8601 UTC
  task: str                       # the task id, when known ("" otherwise)
  harness: str                    # harness and version, e.g. "v6"
  model: str                      # written as gen_ai.request.model
  settings: dict[str, Any] = field(default_factory=dict)   # thinking level, limits, prices (input, cached, output)
  limits: dict[str, Any] = field(default_factory=dict)     # the task's limits as the session gives them
  content_logged: bool = False    # whether this log holds content (a dev run)
