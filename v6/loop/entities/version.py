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

"""Version: one round's deliverables, kept in the task's container so the best one can be handed in."""

from dataclasses import dataclass


@dataclass
class Version:
  round: int                      # 0 for the first pass, then each fix round
  failed: int                     # failed checks: deliverable problems plus failed hard requirements
  path: str                       # where the round's output folder was copied, in the task's container
