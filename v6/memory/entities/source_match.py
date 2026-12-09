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

"""SourceMatch: what code found at a requirement's source (PRD-11 "Source text", D-36)."""

from dataclasses import dataclass, field


@dataclass
class SourceMatch:
  text: str = ""                  # the page's words, stored as source_text
  problem: str = ""               # why the record is refused ("" when it is kept)
  page: str = ""                  # where the words were found, when not on the cited page ("" = the cited page)
  numbers: list[str] = field(default_factory=list)   # the quote's numbers missing from the page's words
