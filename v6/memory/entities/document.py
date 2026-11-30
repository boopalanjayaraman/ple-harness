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

"""Document: one input file, as intake found it."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Document:
  path: str                       # relative to the task's folder; inside a zip: "archive.zip!member"
  kind: str                       # pdf, xlsx, docx, csv, txt, eml, dxf, ...
  size: int
  title: str = ""
  revision: str = ""
  date: str = ""
  status: str = "unknown"         # precedence, set by the model: governing, current, superseded, unknown
  intake_flag: str = ""           # intake's hint: "possibly superseded" or "one of several versions" (never a decision)
  rank: int | None = None         # precedence rank, 1 = highest (set by the model)
  pages: int = 0                  # pages, sheets or sections
  extraction: str = "ok"          # ok, partial, failed: <reason>
  sha256: str = ""                # of the file's bytes, so a rerun skips unchanged files
  details: dict[str, Any] = field(default_factory=dict)   # by type: email sender, recipients, date, thread; sheet names
