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

"""FallbackResult: what code wrote when final assembly didn't finish (D-56)."""

from dataclasses import dataclass


@dataclass
class FallbackResult:
  file: str = ""                  # the report the section was added to ("" when none: it goes in the final message)
  section: str = ""               # the section as written
  note: str = ""                  # what went wrong, if anything
