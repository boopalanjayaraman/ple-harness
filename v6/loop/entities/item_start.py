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

"""ItemStart: where an item started (V6_PLAN2): the newest record then, and a digest of each file it writes."""

from dataclasses import dataclass, field


@dataclass
class ItemStart:
  record_row: int                 # the records table's last row when the item started
  prints: dict[str, str] = field(default_factory=dict)   # file name -> digest of its bytes ("" when missing)
