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

"""Finding: a conflict or error in the documents, and the decision taken on it."""

from dataclasses import dataclass

from .source import Source


@dataclass
class Finding:
  conflict: str                   # what conflicts, with the values
  sources: list[Source]           # the documents and locations involved
  quotes: list[str]               # one quote per source, each checked
  correction: str = ""            # what it should be (required: the findings list's correction column, run18 fix 1)
  decision: str = ""              # what was used
  reason: str = ""
