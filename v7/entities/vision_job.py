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
"""VisionJob: one picture for Phase 4."""

from dataclasses import dataclass


@dataclass
class VisionJob:
  image_id: int
  document_id: int
  path: str                       # the task file
  page: int | None
  kind: str                       # standalone_image | scanned_page | drawing_pdf
  png_path: str                   # the PNG in the harness container
