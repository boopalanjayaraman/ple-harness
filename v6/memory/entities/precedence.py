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

"""Precedence: where one document stands: governing, current, superseded or unknown, its rank, and the basis."""

from dataclasses import dataclass

from .source import Source


@dataclass
class Precedence:
  document: str                   # the document's path, as in the documents table
  status: str                     # governing, current, superseded, unknown
  source: Source                  # where the basis is (e.g. the order of precedence clause of a standard)
  quote: str                      # text at that source, checked
  rank: int | None = None         # 1 = highest; required for governing and current
