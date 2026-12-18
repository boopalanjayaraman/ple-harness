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
"""TriageCard: Phase 1's card for one file (table triage_cards)."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class TriageCard:
  document_id: int
  doc_type: str = "other"         # standard | rfp | spec | memo | email | drawing_pdf | cad | spreadsheet | data | image | other
  summary: str = ""
  revision_info: str = ""
  relevance: str = "unsure"       # yes | unsure | no
  referenced_docs: list[str] = field(default_factory=list)
  visual_pages: list[int] = field(default_factory=list)
  prose_targets: list[dict[str, Any]] = field(default_factory=list)   # [{sheet, columns}] for structured files
  scan_needed: int = 0            # set in Phase 2 and 3c
  vision_needed: int = 0          # set in Phase 2
  routing_reason: str = ""
