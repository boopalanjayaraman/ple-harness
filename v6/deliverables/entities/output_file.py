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

"""OutputFile: one file of the deliverable as it will be handed in: an output, or a member of a zip, with its spec."""

from dataclasses import dataclass

from .output_spec import OutputSpec


@dataclass
class OutputFile:
  spec: OutputSpec                # what it must hold: its own spec, or (a zip's member) the zip's sheets or sections
  member: str                     # its name inside the zip; "" for an output recorded on its own
  data: bytes                     # its bytes ("" when missing)
  beside: bool = False            # a zip's member read from the file beside the zip (packing rebuilds the zip from it)
