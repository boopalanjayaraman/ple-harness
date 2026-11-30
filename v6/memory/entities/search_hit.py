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

"""SearchHit: one short result of search or list_records."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class SearchHit:
  item_id: str                    # e.g. "page-341", "req-12"
  kind: str
  title: str                      # a short label: heading, rule, fact name
  snippet: str                    # a short excerpt around the match
  source: str                     # "doc p12 clause 3.2"
