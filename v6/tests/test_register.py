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

"""The register written by code from the requirement records (deliverables/register.py), its format check, and the
coverage notes in check. Synthetic documents and records only."""

import asyncio
import os
import tempfile
import unittest
import zipfile

import openpyxl

from v6.deliverables.check import check
from v6.deliverables.register import write_register
from v6.deliverables.spec import load_spec
from v6.memory.entities import Decision, DeliverableEntry, Document, Page, Precedence, Reference, Requirement, Source
from v6.memory.memory import Memory
from v6.tests.local_session import LocalSession

COLUMNS = ["req_id", "document", "clause", "requirement", "value", "applies_to"]


class Task:
  """A governing standard and a superseded one, requirements on both, and a register named in the spec."""

  def __init__(self, register_file: str = "study.xlsx", zipped: bool = False):
    base = tempfile.mkdtemp()
    self.root, self.output = os.path.join(base, "task"), os.path.join(base, "task", "output")
    os.makedirs(self.output)
    self.memory = Memory.open(os.path.join(base, "mem"))
    self.session = LocalSession("x", self.root)
    # 1. Documents: one governing, one superseded, each with a page.
    for path, title, text in (("std/rev3.pdf", "Standard", "Cover not less than 30 in. Spacing at least 7.5 in."),
                              ("std/rev2.pdf", "Standard", "Cover not less than 24 in.")):
      doc = self.memory.add_document(Document(path=path, kind="pdf", size=1, title=title,
                                              revision="Rev 3" if "rev3" in path else "Rev 2"))
      self.memory.add_page(Page(document_id=doc, location="p1", heading="", text=text))
    for path, status, rank in (("std/rev3.pdf", "governing", 1), ("std/rev2.pdf", "superseded", None)):
      self.memory.add_record(Precedence(document=path, status=status, rank=rank, quote="Cover not less than",
                                        source=Source(document=path, page="p1")), confirmed=True)

    # 2. Requirements: two on the governing standard, one on the superseded one.
    for clause, quote, value, path in (("3.1", "Cover not less than 30 in", "30", "std/rev3.pdf"),
                                       ("3.2", "Spacing at least 7.5 in", "7.5", "std/rev3.pdf"),
                                       ("3.1", "Cover not less than 24 in", "24", "std/rev2.pdf")):
      result = self.memory.add_record(Requirement(rule=f"rule {clause}", quote=quote, value=value, unit="in",
                                                  work_item="W01", source=Source(document=path, page="p1",
                                                                                 clause=clause)), confirmed=True)
      assert result.accepted, result.reason

    # 3. The register in the spec: a workbook sheet, or a workbook inside a zip.
    book = os.path.join(self.output, register_file)
    workbook = openpyxl.Workbook()
    workbook.active.title = "Register"
    workbook.active.append(COLUMNS)
    workbook.active.append(["old", "row", "", "", "", ""])
    if zipped:
      local = os.path.join(base, register_file)
      workbook.save(local)
      with zipfile.ZipFile(os.path.join(self.output, "submission.zip"), "w") as z:
        z.write(local, register_file)
      self.memory.set_deliverable(DeliverableEntry(name=os.path.join(self.output, "submission.zip"), format="zip",
                                                   expected={"members": [register_file], "register": {
                                                       "file": book, "sheet": "Register", "columns": COLUMNS}}))
    else:
      workbook.save(book)
      self.memory.set_deliverable(DeliverableEntry(name=book, format="xlsx", expected={
          "register": {"sheet": "Register", "columns": COLUMNS}}))
    self.book = book

  def write(self):
    async def go():
      return await write_register(await load_spec(self.memory, self.session, self.root), self.memory, self.session)
    return asyncio.run(go())

  def check(self):
    async def go():
      return await check(await load_spec(self.memory, self.session, self.root), self.session, self.memory)
    return asyncio.run(go())

  def rows(self):
    return [list(r) for r in openpyxl.load_workbook(self.book)["Register"].iter_rows(values_only=True)]


class RegisterTest(unittest.TestCase):

  def test_the_register_is_written_from_the_records_without_superseded_documents(self):
    task = Task()
    result = task.write()
    self.assertEqual((result.rows, result.left_out, result.note), (2, 1, ""))
    rows = task.rows()
    self.assertEqual(rows[0], COLUMNS)
    self.assertEqual(rows[1], ["req-1", "Standard Rev 3", "3.1", "Cover not less than 30 in", "30 in", "W01"])
    self.assertEqual(len(rows), 3)                   # the old row replaced, the superseded requirement left out
    task.write()
    self.assertEqual(len(task.rows()), 3)            # written again, nothing doubled

  def test_a_register_inside_a_zip_is_written_beside_it_with_the_other_members(self):
    task = Task(zipped=True)
    self.assertFalse(os.path.exists(task.book))
    self.assertEqual(task.write().rows, 2)
    self.assertEqual(task.rows()[2][0], "req-2")      # taken out of the zip, then written

  def test_check_reports_the_register_format_and_coverage_without_blocking(self):
    task = Task()
    task.write()
    self.assertFalse({p.kind for p in task.check().problems} & {"register format"})
    # A decision that names no requirement, and a row whose clause is a range.
    task.memory.add_record(Decision(question="route", choice="north", reason="shorter"))
    book = openpyxl.load_workbook(task.book)
    book["Register"].append(["req-9", "Standard Rev 3", "4.7-4.14", "x", "1", ""])
    book.save(task.book)
    report = task.check()
    kinds = {p.kind: p for p in report.problems}
    self.assertIn("register format", kinds)
    self.assertIn("applies no requirement", kinds)
    self.assertFalse(kinds["applies no requirement"].blocking)
    # A governing document no requirement was recorded from.
    task.memory.conn.execute("UPDATE records SET current = 0 WHERE kind = 'requirement'")
    task.memory.conn.commit()
    notes = [p for p in task.check().problems if p.kind == "governing document without requirements"]
    self.assertTrue(notes and "std/rev3.pdf" in notes[0].detail)


class AdoptionTest(unittest.TestCase):

  def test_a_requirement_from_a_document_nothing_adopts_is_noted_and_a_range_fills_the_value(self):
    task = Task()
    doc = task.memory.add_document(Document(path="data/supplier.pdf", kind="pdf", size=1, title="Supplier data"))
    task.memory.add_page(Page(document_id=doc, location="p1", heading="", text="Curing between 10 and 30 C."))
    fields = {"rule": "curing range", "quote": "between 10 and 30 C",
              "source": Source(document="data/supplier.pdf", page="p1", clause="Table 3"),
              "limits": {"parameter": "curing temperature", "min": 10, "max": 30, "unit": "C"}}
    self.assertTrue(task.memory.add_record(Requirement(**fields)).accepted)
    notes = {p.kind: p for p in task.check().problems}
    self.assertIn("req-4", notes["requirement adopted by nothing"].detail)
    self.assertFalse(notes["requirement adopted by nothing"].blocking)
    # Adopted: the clause that adopts it named in cites; the register shows the range as its value.
    task.memory.update_record("req-4", {"cites": [{"document": "std/rev3.pdf", "clause": "3.1"}]})
    self.assertNotIn("requirement adopted by nothing", {p.kind for p in task.check().problems})
    task.write()
    self.assertIn(["req-4", "Supplier data", "Table 3", "between 10 and 30 C", "10 to 30", "W01"][:5],
                  [r[:5] for r in task.rows()])


class CitationTest(unittest.TestCase):

  def test_check_uses_the_references_to_list_cited_clauses_with_no_record(self):
    task = Task()
    cite = {"rule": "cover", "quote": "Spacing at least 7.5 in", "value": "7.5", "unit": "in",
            "source": Source(document="std/rev3.pdf", page="p1", clause="3.3"),
            "cites": [{"document": "The Standard", "clause": "Section 3.1"}, {"document": "The Standard", "clause": "3.9"},
                      {"document": "Guide Spec 99", "clause": "2.1"}]}
    self.assertTrue(task.memory.add_record(Requirement(**cite), confirmed=True).accepted)
    # 1. Not resolved yet: listed as such.
    notes = {p.kind: p.detail for p in task.check().problems}
    self.assertIn("The Standard", notes["cited name not resolved yet"])
    # 2. Resolved: a clause with no record is listed with its file; a name not provided is left out.
    task.memory.add_record(Reference(name="the standard", document="std/rev3.pdf", status="provided"))
    task.memory.add_record(Reference(name="Guide Spec 99", status="not provided", reason="not among the files"))
    notes = {p.kind: p.detail for p in task.check().problems}
    self.assertIn("The Standard 3.9 -> record it from std/rev3.pdf (cited by req-4)", notes["cited clause not recorded"])
    self.assertNotIn("Section 3.1", notes["cited clause not recorded"])            # 3.1 is recorded from that file
    self.assertNotIn("Guide Spec 99", " ".join(notes.values()))
    self.assertNotIn("cited name not resolved yet", notes)


if __name__ == "__main__":
  unittest.main()
