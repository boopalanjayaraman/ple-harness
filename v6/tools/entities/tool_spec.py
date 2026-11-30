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

"""ToolSpec: one tool as the model sees it."""

from dataclasses import dataclass, field


@dataclass
class ToolSpec:
  name: str                       # e.g. "search", "mail.send"
  description: str                # one line
  fields: dict[str, tuple[str, str]] = field(default_factory=dict)   # input name -> (JSON type, short description)
  required: list[str] = field(default_factory=list)
