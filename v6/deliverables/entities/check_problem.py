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

"""CheckProblem: one thing wrong or missing in a deliverable."""

from dataclasses import dataclass


@dataclass
class CheckProblem:
  output: str                     # the output's name
  kind: str                       # missing file, wrong name, missing sheet, missing column, formula not live,
                                  # will not open, member in a subfolder, member missing, app output not found,
                                  # precedence not set, register format, and the coverage kinds
  detail: str
  blocking: bool = True           # False for coverage notes: reported, but they do not stop finish
