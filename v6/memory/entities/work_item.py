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

"""WorkItem: a thing the task asks to design, check or report on, named as the task names it."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class WorkItem:
  item_id: str                    # e.g. "C03", as the task names it
  kind: str = ""                  # circuit, footing, array, wall, ...
  status: str = "open"            # open, in progress, done
  note: str = ""
