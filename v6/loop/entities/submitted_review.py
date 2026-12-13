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

"""SubmittedReview: the review's whole output, taken by the submit_review tool in one call (V6_PLAN2)."""

from dataclasses import dataclass, field

from .review_gap import ReviewGap


@dataclass
class SubmittedReview:
  verdict: str                    # "pass" (no gaps) or "gaps"
  gaps: list[ReviewGap] = field(default_factory=list)
  checked: list[str] = field(default_factory=list)   # one line per check, with what the reviewer found
