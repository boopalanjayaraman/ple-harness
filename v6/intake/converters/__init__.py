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

"""The converters, one per file type, found by extension. The thin build has pdf, spreadsheet, text (csv, txt, md,
sec), word, email, dxf, xml and json; later: ifc, images (OCR), and the rest of the file-type list."""

from __future__ import annotations

import os
from types import ModuleType

from . import dxf, email_file, pdf, spreadsheet, structured, text, word

CONVERTERS = (pdf, spreadsheet, text, word, email_file, dxf, structured)


def converter_for(path: str) -> ModuleType | None:
  """The converter module whose EXTENSIONS include the file's extension, or None (the file is listed, not read)."""
  extension = os.path.splitext(path)[1].lower()
  return next((c for c in CONVERTERS if extension in c.EXTENSIONS), None)
