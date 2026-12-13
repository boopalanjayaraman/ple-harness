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

"""Part names in a submitted plan (V6_PLAN2): "calc.xlsx > Items > W01 rows", "report.md > Summary", a member.

Decision: a part is read as its segments, split at ">", "/", "#" and "!", compared without case or extra spaces; a
segment with a file extension is a file. The plan check and the plan store both read parts this way.
"""

from __future__ import annotations

import os
import re

SPLIT = re.compile(r"\s*[>/#!]\s*")


def segments(part: str) -> list[str]:
  """A part's segments, lower case, spaces collapsed, empty ones dropped."""
  return [" ".join(s.split()).lower() for s in SPLIT.split(part or "") if s.strip()]


def is_file(segment: str) -> bool:
  """True when the segment names a file (it has an extension of 2 to 5 letters or digits)."""
  extension = os.path.splitext(segment)[1]
  return 3 <= len(extension) <= 6 and extension[1:].isalnum()


def covers(write: str, part: str) -> bool:
  """True when a write fills the part: the part's last segment is among the write's segments, and any file the
  write names is one the part names (a write "x.xlsx > Items > C01 rows" covers "out.zip > x.xlsx > Items")."""
  wanted, written = segments(part), segments(write)
  if not wanted or wanted[-1] not in written:
    return False
  files = [s for s in written if is_file(s)]
  return not files or any(f in wanted for f in files) or len(wanted) == 1
