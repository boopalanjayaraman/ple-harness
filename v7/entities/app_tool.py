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
"""AppTool: one workplace app tool from a task's MCP server, as offered to the model."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class AppTool:
  server: str                     # the MCP server's name
  name: str                       # the tool's own name on that server
  model_name: str                 # the name the model calls ("<server>__<name>", cut to 64 characters)
  description: str = ""
  schema: dict[str, Any] = field(default_factory=dict)
  read_only: bool = False         # readOnlyHint true, or a read-only name prefix (7e); unsure means False
