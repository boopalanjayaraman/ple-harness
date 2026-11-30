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

"""ToolOutput: what one tool gives the layer, before capping."""

from dataclasses import dataclass, field


@dataclass
class ToolOutput:
  text: str                       # the full result, as text
  ok: bool = True
  error: str = ""                 # the error, when not ok
  error_key: str = ""             # what identifies the same step later, to close its error on success
  files_written: list[str] = field(default_factory=list)
  images: list[bytes] = field(default_factory=list)      # pictures for the model (look)
  finished: bool = False          # finish was called
  final_message: str = ""
