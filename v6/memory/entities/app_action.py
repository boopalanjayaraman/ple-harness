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

"""AppAction: a change made through a task app (email sent, event created, record updated)."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class AppAction:
  app: str
  action: str                     # the app tool, e.g. "send"
  target: str                     # recipient, calendar, record id, file
  content_short: str              # a short form of what was sent or changed
  step: int
  result: str = ""
