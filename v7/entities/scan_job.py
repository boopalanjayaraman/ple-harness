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
"""ScanJob: one stateless chunk-scan call's input (Phase 3a): pages of a prose document, or prose cells of a sheet."""

from dataclasses import dataclass, field


@dataclass
class ScanJob:
  document_id: int
  path: str
  source_kind: str                # prose_page | cell_prose
  # prose_page: (page number, text) per page; cell_prose: (cell_ref, "[sheet | row | header]: text") per cell
  parts: list[tuple] = field(default_factory=list)
  split: int = 0                  # 0: as planned; 1: a half of a chunk that was cut off or unreadable
  doc_status: str = ""
