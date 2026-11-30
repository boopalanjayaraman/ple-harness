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

"""ErrorEntry: a failure not yet resolved."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ErrorEntry:
  step: int
  tool: str
  key: str                        # what identifies the same step later (e.g. the command), to close it on success
  message: str
  status: str = "open"            # open, resolved
  resolution: str = ""
