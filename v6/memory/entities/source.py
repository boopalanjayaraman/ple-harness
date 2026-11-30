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

"""Source: where a record comes from."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Source:
  document: str                   # the document's path, as in the documents table
  page: str                       # the location, as in the pages table ("p12", "sheet Rates")
  clause: str = ""                # section, paragraph, table or figure
