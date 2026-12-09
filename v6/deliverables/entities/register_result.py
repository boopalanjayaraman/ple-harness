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

"""RegisterResult: what the register writer wrote."""

from dataclasses import dataclass


@dataclass
class RegisterResult:
  file: str = ""                  # where it was written ("" when the spec names no register)
  rows: int = 0                   # requirement rows written
  left_out: int = 0               # requirements held back: their document is superseded, or they are
  note: str = ""                  # why nothing was written, when nothing was
