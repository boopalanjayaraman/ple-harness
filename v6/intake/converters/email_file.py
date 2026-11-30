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

"""Email converter: headers and body.

Each converter is one file with the same two names: EXTENSIONS (the file types it reads) and convert(path, document)
(the extraction). Adding a type adds a file and touches nothing else.
"""

from __future__ import annotations

from ...memory.entities import Document
from ..entities import ExtractedFile

EXTENSIONS = {".eml"}


def convert(path: str, document: Document) -> ExtractedFile:
  """Sender, recipients, date, subject and thread in the document's details; the body as a page; attachments listed as files of their own."""
  raise NotImplementedError
