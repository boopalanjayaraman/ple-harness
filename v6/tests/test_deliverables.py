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

"""PRD-8 tests for deliverable preparation (spec, check, zip packaging), with planted faults. Synthetic files only."""

import asyncio
import os
import tempfile
import unittest
import zipfile

import openpyxl

from v6.deliverables.check import check
from v6.deliverables.package import package
from v6.deliverables.spec import load_spec
from v6.memory.entities import DeliverableEntry, PrecedenceNone
from v6.memory.memory import Memory
from v6.tests.local_session import LocalSession


def workbook(path, items_sheet="Items", columns=("item_id", "qty", "rate", "total"), formula=True):
  """A workbook with an Items sheet (total = qty x rate) and a Summary sheet."""
  book = openpyxl.Workbook()
  sheet = book.active
  sheet.title = items_sheet
  sheet.append(list(columns))
  for n in range(2, 5):
    row = {"item_id": f"C0{n}", "qty": n, "rate": 10, "total": f"=B{n}*C{n}" if formula else n * 10}
    sheet.append([row.get(c, "") for c in columns])
  book.create_sheet("Summary").append(["name", "value"])
  book.save(path)


class Package:
  """A task with a template, a recorded spec (a zip of a workbook and a report), and good outputs."""

  def __init__(self):
    base = tempfile.mkdtemp()
    self.root, self.output = os.path.join(base, "task"), os.path.join(base, "task", "output")
    os.makedirs(os.path.join(self.root, "templates"))
    os.makedirs(self.output)
    workbook(os.path.join(self.root, "templates", "study_TEMPLATE.xlsx"))
    workbook(os.path.join(self.output, "study.xlsx"))
    with open(os.path.join(self.output, "report.md"), "w") as f:
      f.write("# Study\n## Recommendation\nCEDB.\n## Costs\nTable.\n")
    self.workspace = os.path.join(base, "agent_mem")
    self.memory = Memory.open(self.workspace)
    self.session = LocalSession("x", self.root)
    self.memory.add_record(PrecedenceNone(reason="a synthetic task with no documents"))
    record = self.memory.set_deliverable
    record(DeliverableEntry(name=f"{self.output}/submission.zip", format="zip",
                            expected={"members": ["study.xlsx", "report.md"]}))
    record(DeliverableEntry(name=f"{self.output}/study.xlsx", format="xlsx",
                            expected={"template": f"{self.root}/templates/study_TEMPLATE.xlsx",
                                      "live_formulas": {"Items": ["total"]}}))
    record(DeliverableEntry(name=f"{self.output}/report.md", format="md",
                            expected={"sections": ["Recommendation", "Costs"]}))

  def run(self):
    """Packages, then checks; gives back the spec, the package results and the problems."""
    async def go():
      spec = await load_spec(self.memory, self.session, self.workspace)
      packed = await package(spec, self.session)
      return spec, packed, await check(spec, self.session, self.memory)
    return asyncio.run(go())


def kinds(report):
  return {p.kind for p in report.problems}


class DeliverablesTest(unittest.TestCase):

  def test_the_spec_takes_sheets_and_headers_from_the_template(self):
    spec, _, _ = Package().run()
    book = next(o for o in spec.outputs if o.name.endswith("study.xlsx"))
    self.assertEqual([(s.name, s.header) for s in book.sheets],
                     [("Items", ["item_id", "qty", "rate", "total"]), ("Summary", ["name", "value"])])
    self.assertEqual(book.sheets[0].live_formula_columns, ["total"])

  def test_good_outputs_pass_and_the_zip_has_its_members_at_the_root(self):
    task = Package()
    _, packed, report = task.run()
    self.assertEqual(report.problems, [])
    self.assertEqual(packed[0].members, ["study.xlsx", "report.md"])
    with zipfile.ZipFile(os.path.join(task.output, "submission.zip")) as z:
      self.assertEqual(sorted(z.namelist()), ["report.md", "study.xlsx"])
    self.assertEqual({d.status for d in task.memory.deliverables()}, {"checked"})

  def test_planted_fault_a_missing_file(self):
    task = Package()
    os.remove(os.path.join(task.output, "report.md"))
    _, packed, report = task.run()
    self.assertEqual(packed[0].missing, ["report.md"])
    self.assertTrue({"missing file", "member missing"} <= kinds(report))

  def test_planted_fault_a_renamed_sheet(self):
    task = Package()
    workbook(os.path.join(task.output, "study.xlsx"), items_sheet="Item list")
    self.assertIn("missing sheet", kinds(task.run()[2]))

  def test_planted_fault_a_missing_column(self):
    task = Package()
    workbook(os.path.join(task.output, "study.xlsx"), columns=("item_id", "qty", "total"))
    report = task.run()[2]
    self.assertIn("missing column", kinds(report))
    self.assertTrue(any("Items.rate" in p.detail for p in report.problems))

  def test_planted_fault_a_value_where_a_formula_is_required(self):
    task = Package()
    workbook(os.path.join(task.output, "study.xlsx"), formula=False)
    report = task.run()[2]
    self.assertIn("formula not live", kinds(report))

  def test_planted_fault_a_zip_member_in_a_subfolder(self):
    task = Package()
    async def go():
      spec = await load_spec(task.memory, task.session, task.workspace)
      with zipfile.ZipFile(os.path.join(task.output, "submission.zip"), "w") as z:
        z.write(os.path.join(task.output, "study.xlsx"), "study.xlsx")
        z.write(os.path.join(task.output, "report.md"), "output/report.md")
      return await check(spec, task.session, task.memory)
    report = asyncio.run(go())
    self.assertIn("member in a subfolder", kinds(report))
    self.assertEqual(next(d for d in task.memory.deliverables() if d.name.endswith(".zip")).status, "built")

  def test_a_file_that_will_not_open(self):
    task = Package()
    with open(os.path.join(task.output, "study.xlsx"), "w") as f:
      f.write("not a workbook")
    self.assertIn("will not open", kinds(task.run()[2]))


  def test_a_section_counts_only_as_a_heading_with_content_under_it(self):
    task = Package()
    report = os.path.join(task.output, "report.md")
    cases = {"# Study\n## Recommendation\nCEDB.\nCosts are in the table.\n": True,     # the word, no heading
             "# Study\n## Recommendation\nCEDB.\n## Costs\n\n## Notes\nx\n": True,     # a heading, nothing under it
             "# Study\n## Recommendation\nCEDB.\n## 4. Costs\n### C01\n120 USD\n": False,  # content in a sub-section
             "Recommendation:\nCEDB.\nCosts\nTable.\n": False}                          # plain-text headings
    for text, missing in cases.items():
      with open(report, "w") as f:
        f.write(text)
      problems = [p for p in task.run()[2].problems if p.kind == "missing section"]
      self.assertEqual(bool(problems), missing, text)

  def test_a_register_or_findings_list_needs_records_behind_it(self):
    task = Package()
    task.memory.set_deliverable(DeliverableEntry(name=f"{task.output}/register.csv", format="csv",
                                                 expected={"columns": ["id"]}))
    task.memory.set_deliverable(DeliverableEntry(name=f"{task.output}/report.md", format="md",
                                                 expected={"sections": ["Recommendation", "Costs", "Findings"]}))
    self.assertTrue({"register not recorded", "findings not recorded"} <= kinds(task.run()[2]))
    for kind in ("requirement", "finding"):
      task.memory.conn.execute("INSERT INTO records (id, kind, version, current, fields) VALUES (?, ?, 1, 1, '{}')",
                               (f"{kind}-1", kind))
    task.memory.conn.commit()
    self.assertFalse({"register not recorded", "findings not recorded"} & kinds(task.run()[2]))

  def test_check_fails_while_precedence_is_not_settled(self):
    task = Package()
    task.memory.conn.execute("UPDATE records SET current = 0 WHERE kind = 'precedence_none'")
    task.memory.conn.commit()
    self.assertIn("precedence not set", kinds(task.run()[2]))


if __name__ == "__main__":
  unittest.main()
