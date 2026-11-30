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

"""Email converter (.eml): sender, recipients, date, subject and thread in the document's details; the body as a page.

Decisions:
  - Python's standard email library reads it (nothing else needed).
  - The body is the plain-text part; without one, the HTML part with its tags removed.
  - Attachments are listed in the document's details by name; reading them is not in the thin build.
"""

from __future__ import annotations

import email
import re
from email import policy

from ...memory.entities import Document, Page
from ..entities import ExtractedFile

EXTENSIONS = {".eml"}


def convert(path: str, document: Document) -> ExtractedFile:
  with open(path, "rb") as f:
    message = email.message_from_binary_file(f, policy=policy.default)

  # 1. The headers.
  document.title = str(message.get("subject", ""))
  document.date = str(message.get("date", ""))
  document.details.update({"from": str(message.get("from", "")), "to": str(message.get("to", "")),
                           "cc": str(message.get("cc", "")), "subject": document.title,
                           "thread": str(message.get("in-reply-to", "") or message.get("references", "")),
                           "attachments": [p.get_filename() for p in message.iter_attachments() if p.get_filename()]})

  # 2. The body.
  part = message.get_body(preferencelist=("plain", "html"))
  body = part.get_content() if part is not None else ""
  if part is not None and part.get_content_type() == "text/html":
    body = re.sub(r"<[^>]+>", " ", body)
  header = f"From: {document.details['from']}\nTo: {document.details['to']}\nDate: {document.date}\n" \
           f"Subject: {document.title}\n\n"
  out = ExtractedFile(document=document)
  out.pages.append(Page(document_id=0, location="body", heading=document.title, text=header + body))
  return out
