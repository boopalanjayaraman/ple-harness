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

"""PlanCheckReport: what the code check of the plan found."""

from dataclasses import dataclass, field


@dataclass
class PlanCheckReport:
  problems: list[str] = field(default_factory=list)   # each a reason the plan fails, in words for the model
  parts: list[str] = field(default_factory=list)      # the deliverable parts the plan must cover
  work_items: list[str] = field(default_factory=list)  # the work items the plan must cover

  @property
  def ok(self) -> bool:
    return not self.problems
