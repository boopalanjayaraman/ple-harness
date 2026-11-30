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

"""ContextBuild: one request built, and what was cut from it."""

from dataclasses import dataclass, field

from .context_cut import ContextCut


@dataclass
class ContextBuild:
  call_id: str                    # the model call this request is for
  size_tokens: int                # estimated size of the request
  limit_tokens: int               # the size limit in force
  cuts: list[ContextCut] = field(default_factory=list)   # new cuts made for this request (stable ones are not repeated)
