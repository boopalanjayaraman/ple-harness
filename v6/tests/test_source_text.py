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

from v6.deliverables.check import flagged_notes
from v6.deliverables.entities import CheckProblem, CheckReport
from v6.loop.briefs import review_brief
from v6.memory.entities import DocTable, Document, Page, Requirement, Source
from v6.memory.memory import Memory

PAGE = ("3.5 General. Work shall follow the plans.\n"
        "3.6 Markups. Overhead 9.5 percent of direct cost. Bond on 1,200 USD.\n"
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
    sheet = self.memory.add_document(Document(path="supplier.pdf", kind="pdf", size=1, title="Supplier data"))
    self.memory.add_page(Page(document_id=sheet, location="p3", heading="", text="Table 3 curing 10 30 C"))
    self.memory.add_table(DocTable(document_id=sheet, location="p3 table 1", title="Table 3",
                                   rows=[["property", "min", "max", "unit"], ["curing temperature", 10, 30, "C"]]))

  def record(self, quote="", page="p2", clause="3.6", document="rfp.pdf", cell="", limits=None):
    return self.memory.add_record(Requirement(rule="the model's own words", quote=quote, limits=limits or {},
                                              source=Source(document=document, page=page, clause=clause, cell=cell)))

  def stored(self, result):
    return self.field(result, "source_text")

  def field(self, result, name):
    return self.memory.query(f"SELECT json_extract(fields, '$.{name}') FROM records WHERE id = '{result.record_id}' "
                             "AND current = 1", 1).rows[0][0]


class SourceTextTest(unittest.TestCase):

  def test_the_original_words_are_stored_despite_formatting(self):
    task = Task()
    for quote, original in (("overhead 9.5% of direct cost", "Overhead 9.5 percent of direct cost"),
                            ("Bond on 1200 USD", "Bond on 1,200 USD"),
                            ("prices as of 2026-10-01 apply", "Prices as of 2026-10-01 00:00:00 apply")):
      result = task.record(quote=quote)
      self.assertTrue(result.accepted, result.reason)
      self.assertEqual(task.stored(result), original)

  def test_a_close_paraphrase_keeps_the_page_words_beside_the_quote(self):
    task = Task()
    close = task.record(quote="Overhead 9.5 percent of the direct cost")
    self.assertEqual(task.stored(close), "Overhead 9.5 percent of direct cost")
    self.assertEqual(task.field(close, "quote"), "Overhead 9.5 percent of the direct cost")
    self.assertEqual(task.field(close, "flag"), "")
    self.assertEqual(close.notes, [])

  def test_a_quote_on_another_page_of_the_document_is_kept_from_that_page(self):
    task = Task()
    moved = task.record(quote="Electrician 52.10 USD per hour")          # it is on page 3, not 2
    self.assertTrue(moved.accepted, moved.reason)
    self.assertEqual(task.stored(moved), "Electrician 52.10 USD per hour")
    self.assertEqual(task.field(moved, "source.page"), "p3")
    self.assertIn("the quote is on p3, not on the cited page p2", moved.notes[0])

  def test_refused_only_when_nothing_in_the_document_matches(self):
    task = Task()
    wrong = task.record(quote="Electrician 99 EUR per day")
    self.assertFalse(wrong.accepted)
    self.assertIn("quote not found on p2 or elsewhere in the document; the closest passages are", wrong.reason)
    self.assertIn("(p3, a better match than the cited page)", wrong.reason)

  def test_a_close_match_that_changes_a_number_is_kept_and_flagged(self):
    task = Task()
    # 5 of 6 words match (83 %), but the number differs: kept with the page's words, flagged, the model told (D-36).
    changed = task.record(quote="Overhead 8.5 percent of direct cost")
    self.assertTrue(changed.accepted, changed.reason)
    self.assertEqual(task.stored(changed), "Overhead 9.5 percent of direct cost")
    self.assertEqual(task.field(changed, "flag"), "number differs from page")
    self.assertIn("number differs from page: the quote's 8.5 is not in the page's words", changed.notes[0])
    # The check lists it for the review, without stopping hand-in.
    notes = flagged_notes(task.memory)
    self.assertEqual(len(notes), 1)
    self.assertFalse(notes[0].blocking)
    self.assertIn(f'{changed.record_id} (quote "Overhead 8.5 percent', notes[0].detail)
    # Corrected from the page, the flag goes.
    fixed = task.memory.update_record(changed.record_id, {"quote": "Overhead 9.5 percent of direct cost"})
    self.assertEqual(task.field(fixed, "flag"), "")
    self.assertEqual(flagged_notes(task.memory), [])
    # The review sees the flag even when the check passes; other notes still don't show then.
    flagged = task.record(quote="Overhead 8.5 percent of direct cost")
    other = CheckProblem("memory", "requirement adopted by nothing", "req-9", blocking=False)
    brief = review_brief(task.memory, [], "", CheckReport(problems=flagged_notes(task.memory) + [other]), "", 0)
    self.assertIn(f"number differs from page: 1 requirements have a number", brief)
    self.assertNotIn("adopted by nothing", brief)
    # The same number written differently is the same number: not flagged.
    same = task.record(quote="Bond on the 1200 USD")
    self.assertEqual(task.stored(same), "Bond on 1,200 USD")
    self.assertEqual(task.field(same, "flag"), "")

  def test_with_no_quote_the_clause_text_is_taken(self):
    task = Task()
    result = task.record(quote="", clause="3.6")
    self.assertEqual(task.stored(result), "3.6 Markups. Overhead 9.5 percent of direct cost. Bond on 1,200 USD.")
    self.assertIn("give a quote, or a cell or row", task.record(quote="", clause="9.9").reason)

  def test_a_workbook_cell_or_row_can_be_cited(self):
    task = Task()
    cell = task.record(document="rates.xlsx", page="sheet Rates", clause="Electrician", cell="B2")
    self.assertEqual(task.stored(cell), "52.1")
    row = task.record(document="rates.xlsx", page="sheet Rates", clause="Lineman", cell="row 3")
    self.assertEqual(task.stored(row), "class: Lineman; rate: 61.3")


class TableRowAndLimitsTest(unittest.TestCase):

  def test_a_pdf_table_row_can_be_cited(self):
    task = Task()
    row = task.record(document="supplier.pdf", page="p3 table 1", clause="Table 3", cell="row 2")
    self.assertEqual(task.stored(row), "property: curing temperature; min: 10; max: 30; unit: C")
    wrong = task.record(document="supplier.pdf", page="p3 table 9", clause="Table 3", cell="row 2")
    self.assertIn("its tables include: p3 table 1", wrong.reason)

  def test_limits_are_checked_against_the_source_text(self):
    task = Task()
    def limits(**given):
      return task.record(document="supplier.pdf", page="p3 table 1", clause="Table 3", cell="row 2",
                         limits={"parameter": "curing temperature", "unit": "C", **given})
    self.assertTrue(limits(min=10, max=30).accepted)
    self.assertTrue(limits(min="10.0").accepted)                        # the same number, written differently
    self.assertIn("min 30 is above max 10", limits(min=30, max=10).reason)
    self.assertIn("25 not found in the source text", limits(min=10, max=25).reason)
    self.assertIn("need their unit", limits(min=10, max=30, unit="").reason)
    self.assertIn("a min, a max, or both", limits().reason)


if __name__ == "__main__":
  unittest.main()
