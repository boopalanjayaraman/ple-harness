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

"""ContextCut: one thing cut from a request."""

from dataclasses import dataclass


@dataclass
class ContextCut:
  kind: str                       # "stub" (a tool result replaced by a one-line stub) or "drop" (a whole old step)
  target: str                     # the tool call id or step number cut
  chars: int                      # characters removed
  reason: str                     # e.g. "over the size limit: 103,000 tokens, cut to 70%"
