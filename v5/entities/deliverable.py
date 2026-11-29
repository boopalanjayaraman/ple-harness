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

"""Deliverable: one file the task asks to hand in."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Deliverable:
  path: str                                               # its exact path in the task container
  kind: str                                               # the file type: xlsx, md, zip, docx, ...
  contains: list[str] = field(default_factory=list)       # for a zip: its members' file names
  sources: dict[str, str] = field(default_factory=dict)   # for a zip: member name -> the file it is built from
  status: str = "not checked"                             # "ok", or what the last check found wrong
