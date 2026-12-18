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
"""PRD-V7S-01 gate tests, offline: the Deliverables list, a planted formula error in a zipped workbook, a missing
deliverable, a TBD cell, identical numbers not flagged, "none", a missing list, DXF boundaries, the zip rebuild."""

import asyncio
import os
import time
import unittest
import zipfile

import openpyxl

from v7.tests.fakes import settings_for, temp_root
from v6.memory.memory import Memory
from v6.tests.local_session import LocalSession
from v7.entities import IntakeResult
from v7.gate.deliverables import read_deliverables
from v7.gate.dxf_check import open_boundaries
from v7.gate.gate import Gate
from v7.gate.package import rebuild_zips
from v7.intake import schema


def run(coro):
  return asyncio.run(coro)


def dxf(entities: str) -> bytes:
  return f"0\nSECTION\n2\nENTITIES\n{entities}0\nENDSEC\n0\nEOF\n".encode()


def lwpolyline(handle: str, layer: str, points: list[tuple[float, float]], closed: bool) -> str:
  body = f"0\nLWPOLYLINE\n5\n{handle}\n8\n{layer}\n90\n{len(points)}\n70\n{1 if closed else 0}\n"
  return body + "".join(f"10\n{x}\n20\n{y}\n" for x, y in points)


class DeliverablesListTest(unittest.TestCase):

  def test_forms(self):
    plan = ("1. Standings ...\n\n## Deliverables\n- `output/study.xlsx` | xlsx\n"
            "- output/package.zip | zip | study.xlsx, report.pdf\n\nThat is all.")
    found = read_deliverables(plan)
    self.assertEqual(found.state, "listed")
    self.assertEqual([(d.path, d.format, d.members) for d in found.items],
                     [("output/study.xlsx", "xlsx", []), ("output/package.zip", "zip", ["study.xlsx", "report.pdf"])])
    self.assertEqual(read_deliverables("plan text\n**Deliverables**\nnone").state, "none")
    self.assertEqual(read_deliverables("Deliverables: none").state, "none")
    self.assertEqual(read_deliverables("a plan with no list").state, "missing")
    self.assertEqual(read_deliverables("## Deliverables\nthe study workbook and a report").state, "malformed")


class GateBase(unittest.TestCase):
  """A synthetic task folder, memory and gate; no tests of its own."""

  def setUp(self):
    self.root = temp_root()
    self.work = os.path.join(self.root, "task")
    self.out = os.path.join(self.work, "output")
    os.makedirs(self.out)
    self.session = LocalSession("made-up task", self.work)
    self.settings = settings_for(self.root)
    self.memory = Memory.open(self.settings.memory_dir)
    schema.add_tables(self.memory.conn)
    self.intake = IntakeResult(task_folder=self.work, output_folder=self.out, soffice="")
    self.gate = Gate(self.session, self.memory, self.settings, self.intake, files_at_start=set())

  def workbook(self, name: str, rows: list[list]) -> str:
    book = openpyxl.Workbook()
    for row in rows:
      book.active.append(row)
    path = os.path.join(self.out, name)
    book.save(path)
    return path

  def check(self, plan: str):
    return run(self.gate.check(read_deliverables(plan)))


class GateTest(GateBase):

  def test_planted_error_in_zipped_workbook_fails(self):
    bad = self.workbook("calc.xlsx", [["a", "b", "ratio"], [1, 0, "=A2/B2"]])
    with zipfile.ZipFile(os.path.join(self.out, "package.zip"), "w") as z:
      z.write(bad, "calc.xlsx")
    os.remove(bad)
    report = self.check("## Deliverables\noutput/package.zip | zip | calc.xlsx")
    self.assertFalse(report.passed)
    self.assertTrue(any("member calc.xlsx" in f and "#DIV/0!" in f for f in report.failures), report.failures)
    self.assertEqual(report.engines, ["calc.xlsx: formulas"])

  def test_missing_member_and_missing_file(self):
    self.workbook("calc.xlsx", [["a"], [1]])
    with zipfile.ZipFile(os.path.join(self.out, "package.zip"), "w") as z:
      z.write(os.path.join(self.out, "calc.xlsx"), "calc.xlsx")
    report = self.check("## Deliverables\noutput/package.zip | zip | calc.xlsx, memo.docx\noutput/report.pdf | pdf")
    self.assertTrue(any("member memo.docx is missing" in f for f in report.failures), report.failures)
    self.assertTrue(any("report.pdf: missing" in f for f in report.failures), report.failures)

  def test_tbd_cell_fails_identical_numbers_pass(self):
    self.workbook("register.xlsx", [["item", "value"], ["cable size", "TBD"]])
    report = self.check("## Deliverables\noutput/register.xlsx | xlsx")
    self.assertTrue(any("placeholder" in f and "B2" in f for f in report.failures), report.failures)
    self.workbook("register.xlsx", [["item", "value"], ["cable A", 240], ["cable B", 240], ["cable C", 240]])
    self.assertTrue(self.check("## Deliverables\noutput/register.xlsx | xlsx").passed)

  def test_template_stub_left_untouched_fails(self):
    from v6.memory.entities import Document, DocTable
    doc_id = self.memory.add_document(Document(path="study_template.xlsx", kind="xlsx", size=1))
    self.memory.add_table(DocTable(document_id=doc_id, location="sheet Sheet", rows=[["item", "[enter value]"]]))
    self.workbook("study.xlsx", [["item", "[enter value]"]])
    report = self.check("## Deliverables\noutput/study.xlsx | xlsx")
    self.assertTrue(any("template stub" in f and "B1" in f for f in report.failures), report.failures)

  def test_none_and_missing_list(self):
    self.assertTrue(self.check("## Deliverables\nnone").passed)   # app-only task: no file checks
    # No list: the output folder is checked instead.
    report = self.check("a plan without the heading")
    self.assertFalse(report.passed)   # nothing written
    self.workbook("study.xlsx", [["x"], [1]])
    with open(os.path.join(self.out, "make.py"), "w") as f:   # scratch: not a deliverable
      f.write("print('TODO')")
    report = self.check("a plan without the heading")
    self.assertTrue(report.passed, report.failures)
    self.assertEqual([os.path.basename(p) for p in report.checked], ["study.xlsx"])

  def test_dxf_boundaries_only(self):
    square = [(0, 0), (10, 0), (10, 10), (0, 10)]
    run_ = [(0, 0), (5, 0), (9, 3)]
    out = dxf(lwpolyline("1A", "SITE-BOUNDARY", square, False) + lwpolyline("1B", "E-CONDUIT", run_, False))
    problems = open_boundaries(out, [])
    self.assertEqual(len(problems), 1)
    self.assertIn("SITE-BOUNDARY", problems[0])
    # Closed in the input (same handle) on a layer with no boundary name: must stay closed.
    before = dxf(lwpolyline("2C", "A-WALLS", square, True))
    after = dxf(lwpolyline("2C", "A-WALLS", square, False))
    self.assertEqual(len(open_boundaries(after, [before])), 1)
    self.assertEqual(open_boundaries(dxf(lwpolyline("2C", "A-WALLS", square, True)), [before]), [])


class ZipRebuildTest(GateBase):

  def test_rebuild_rules(self):
    plan = read_deliverables("## Deliverables\noutput/study.xlsx | xlsx\noutput/package.zip | zip | study.xlsx")
    self.workbook("study.xlsx", [["x"], [1]])
    # 1. Missing: built from its listed member.
    notes = run(rebuild_zips(self.gate, plan))
    self.assertIn("rebuilt", notes[0])
    with zipfile.ZipFile(os.path.join(self.out, "package.zip")) as z:
      self.assertEqual(z.namelist(), ["study.xlsx"])
    # 2. Complete and newer than its member: kept.
    self.assertIn("kept", run(rebuild_zips(self.gate, plan))[0])
    # 3. Older than its member: rebuilt.
    time.sleep(0.05)
    self.workbook("study.xlsx", [["x"], [2]])
    os.utime(os.path.join(self.out, "package.zip"), (time.time() - 100, time.time() - 100))
    self.assertIn("rebuilt", run(rebuild_zips(self.gate, plan))[0])
    # 4. No member on disk: no empty zip.
    empty = read_deliverables("## Deliverables\noutput/other.zip | zip | nothing.xlsx")
    self.assertIn("not written", run(rebuild_zips(self.gate, empty))[0])
    self.assertFalse(os.path.exists(os.path.join(self.out, "other.zip")))

  def test_fallback_members_exclude_scratch(self):
    plan = read_deliverables("## Deliverables\noutput/bundle.zip | zip")
    self.workbook("study.xlsx", [["x"], [1]])
    with open(os.path.join(self.out, "build.py"), "w") as f:
      f.write("x = 1")
    run(rebuild_zips(self.gate, plan))
    with zipfile.ZipFile(os.path.join(self.out, "bundle.zip")) as z:
      self.assertEqual(z.namelist(), ["study.xlsx"])


if __name__ == "__main__":
  unittest.main()
