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

"""The original words of a requirement, found by code on the cited page (PRD-11 item 10), with synthetic pages."""

import os
import tempfile
import unittest

from v6.memory.entities import DocTable, Document, Page, Requirement, Source
from v6.memory.memory import Memory

PAGE = ("3.5 General. Work shall follow the plans.\n"
        "3.6 Markups. JOOH 9.5 percent of direct cost. Bond on 1,200 USD.\n"
        "3.7 Dates. Prices as of 2026-10-01 00:00:00 apply.")


class Task:
  def __init__(self):
    self.memory = Memory.open(os.path.join(tempfile.mkdtemp(), "mem"))
    doc = self.memory.add_document(Document(path="rfp.pdf", kind="pdf", size=1, title="RFP"))
    self.memory.add_page(Page(document_id=doc, location="p2", heading="", text=PAGE))
    self.memory.add_page(Page(document_id=doc, location="p3", heading="", text="4.1 Rates. Electrician 52.10 USD per hour."))
    book = self.memory.add_document(Document(path="rates.xlsx", kind="xlsx", size=1, title="Rates"))
    self.memory.add_page(Page(document_id=book, location="sheet Rates", heading="Rates", text="class rate"))
    self.memory.add_table(DocTable(document_id=book, location="sheet Rates", title="Rates",
                                   rows=[["class", "rate"], ["Electrician", 52.1], ["Lineman", 61.3]]))

  def record(self, quote="", page="p2", clause="3.6", document="rfp.pdf", cell=""):
    return self.memory.add_record(Requirement(rule="the model's own words", quote=quote,
                                              source=Source(document=document, page=page, clause=clause, cell=cell)))

  def stored(self, result):
    return self.memory.query(f"SELECT json_extract(fields, '$.source_text') FROM records WHERE id = '{result.record_id}'",
                             1).rows[0][0]


class SourceTextTest(unittest.TestCase):

  def test_the_original_words_are_stored_despite_formatting(self):
    task = Task()
    for quote, original in (("jooh 9.5% of direct cost", "JOOH 9.5 percent of direct cost"),
                            ("Bond on 1200 USD", "Bond on 1,200 USD"),
                            ("prices as of 2026-10-01 apply", "Prices as of 2026-10-01 00:00:00 apply")):
      result = task.record(quote=quote)
      self.assertTrue(result.accepted, result.reason)
      self.assertEqual(task.stored(result), original)

  def test_a_close_paraphrase_keeps_the_original_and_a_wrong_one_shows_the_closest_passages(self):
    task = Task()
    close = task.record(quote="JOOH 9.5 percent of the direct cost")
    self.assertEqual(task.stored(close), "JOOH 9.5 percent of direct cost")
    wrong = task.record(quote="Electrician 52.10 USD per hour")          # it is on page 3, not 2
    self.assertFalse(wrong.accepted)
    self.assertIn("the closest passages are", wrong.reason)
    self.assertIn("(p3, a better match than the cited page)", wrong.reason)

  def test_with_no_quote_the_clause_text_is_taken(self):
    task = Task()
    result = task.record(quote="", clause="3.6")
    self.assertEqual(task.stored(result), "3.6 Markups. JOOH 9.5 percent of direct cost. Bond on 1,200 USD.")
    self.assertIn("give a quote, or a cell or row", task.record(quote="", clause="9.9").reason)

  def test_a_workbook_cell_or_row_can_be_cited(self):
    task = Task()
    cell = task.record(document="rates.xlsx", page="sheet Rates", clause="Electrician", cell="B2")
    self.assertEqual(task.stored(cell), "52.1")
    row = task.record(document="rates.xlsx", page="sheet Rates", clause="Lineman", cell="row 3")
    self.assertEqual(task.stored(row), "class: Lineman; rate: 61.3")


if __name__ == "__main__":
  unittest.main()
