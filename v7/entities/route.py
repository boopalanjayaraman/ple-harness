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
"""Route: the router's decision for one document after Phase 2 (PRD-V7S-03 §3, rev v1.2)."""

from dataclasses import dataclass

SCAN_LANES = ("LLM_SCAN_FULL", "LLM_SCAN_PROSE_CELLS", "LLM_SCAN_STRIPPED_TEXT")


@dataclass
class Route:
  lane: str                       # PYTHON_INDEX_ONLY | VISION_PLUS_PYTHON | LLM_SCAN_PROSE_CELLS |
                                  # LLM_SCAN_STRIPPED_TEXT | LLM_SCAN_FULL | FTS_ONLY_DEFER_TO_WAVE2
  reason: str
  est_tokens: int = 0             # the text the scan would read, characters // 4
  pages: int = 0
  has_outline: int = 0
  vision: int = 0                 # pictures of this document pass the vision gate

  @property
  def scan(self) -> int:
    return int(self.lane in SCAN_LANES)
