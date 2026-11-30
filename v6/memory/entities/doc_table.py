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

"""DocTable: one table in a document or sheet, as rows and columns."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class DocTable:
  document_id: int
  location: str                   # page or sheet, and the range or position
  rows: list[list[Any]]           # first row: the header, when there is one
  title: str = ""
  formulas: list[list[str]] | None = None   # spreadsheets: the formula behind each cell, kept
