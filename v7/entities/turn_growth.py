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
"""TurnGrowth: one loop call's prompt size and how much it grew since the role's previous call (7d)."""

from dataclasses import dataclass


@dataclass
class TurnGrowth:
  role: str
  seq: int
  prompt_tokens: int
  growth: int                     # prompt_tokens minus the role's previous call's
  images_in_context: int          # pictures in the conversation sent
