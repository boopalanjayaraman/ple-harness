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

"""Cited names resolved by the model in one pass (PRD-11 item 13): the request, the answer checked and stored, and
the step run by the loop after a work call that records requirements citing new names. Synthetic files only."""

import json
import os
import tempfile
import unittest

from v6.loop import resolve
from v6.memory.entities import Document, Page, Requirement, Source
from v6.memory.memory import Memory


def memory_with_cites() -> Memory:
  memory = Memory.open(os.path.join(tempfile.mkdtemp(), "mem"))
  for path, title in (("criteria/Criteria_A_Rev2.pdf", "Criteria A: Power Distribution"),
                      ("specs/Guide_Spec_B.pdf", "Guide Specification B")):
    doc = memory.add_document(Document(path=path, kind="pdf", size=1, title=title, revision="Rev 2"))
    memory.add_page(Page(document_id=doc, location="p1", heading="1 General", text="5.1.2 Ducts shall be encased."))
  memory.add_record(Requirement(rule="encased ducts", quote="Ducts shall be encased",
                                source=Source(document="criteria/Criteria_A_Rev2.pdf", page="p1", clause="5.1.2"),
                                cites=[{"document": "CRITERIA-A", "clause": "5.1.2"}, {"document": "Spec B", "clause": "3.7"},
                                       {"document": "Code Z", "clause": "1.1"}]))
  return memory


class ResolveTest(unittest.TestCase):

  def test_the_request_lists_each_new_name_once_with_the_files(self):
    memory = memory_with_cites()
    names = resolve.pending_names(memory)
    self.assertEqual([n for n, _ in names], ["CRITERIA-A", "Spec B", "Code Z"])
    text = resolve.request_text(names, resolve.file_list(memory))
    self.assertIn("criteria/Criteria_A_Rev2.pdf | Criteria A: Power Distribution | Rev 2", text)
    self.assertIn("req-1 cites Spec B 3.7", text)

  def test_answers_are_checked_and_stored_as_references(self):
    memory = memory_with_cites()
    names = resolve.pending_names(memory)
    answer = resolve.read_answer('Here: [{"name": "criteria-a", "file": "criteria/Criteria_A_Rev2.pdf", "reason": "same '
                                 'number"}, {"name": "Spec B", "file": "specs/Spec_B_old.pdf", "reason": "guess"}]')
    self.assertEqual(resolve.store_answers(memory, names, answer), (1, 2))
    stored = {json.loads(f)["name"]: json.loads(f) for (f,) in memory.conn.execute(
        "SELECT fields FROM records WHERE kind = 'reference'")}
    self.assertEqual(stored["CRITERIA-A"]["document"], "criteria/Criteria_A_Rev2.pdf")
    self.assertIn("named a file not in the list", stored["Spec B"]["reason"])     # never a made-up file
    self.assertIn("left this name out", stored["Code Z"]["reason"])
    self.assertEqual(resolve.pending_names(memory), [])                             # each name resolved once


if __name__ == "__main__":
  unittest.main()
