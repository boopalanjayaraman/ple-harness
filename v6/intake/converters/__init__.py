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

"""The converters, one per file type, found by extension. The thin build has pdf, spreadsheet, text (csv, txt, md),
word and email; later: dxf, ifc, images (OCR), and the rest of the file-type list."""

from __future__ import annotations

from types import ModuleType


def converter_for(path: str) -> ModuleType | None:
  """The converter module whose EXTENSIONS include the file's extension, or None (the file is listed, not read)."""
  raise NotImplementedError
