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
from v6.deliverables.scaffold import scaffold
from v6.deliverables.spec import load_spec
from v6.memory.entities import DeliverableEntry, PrecedenceNone, WorkItem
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

  def test_the_scaffold_builds_a_complete_skeleton_and_never_overwrites(self):
    task = Package()
    for name in ("study.xlsx", "report.md"):
      os.remove(os.path.join(task.output, name))
    for item in ("W01", "W02"):
      task.memory.add_record(WorkItem(item_id=item))
    task.memory.set_deliverable(DeliverableEntry(name=f"{task.output}/study.xlsx", format="xlsx", expected={
        "template": f"{task.root}/templates/study_TEMPLATE.xlsx", "rows": {"Summary": [["jooh_pct"], ["profit_pct"]]}}))

    async def build():
      spec = await load_spec(task.memory, task.session, task.workspace)
      return await scaffold(spec, task.session, task.memory), await check(spec, task.session, task.memory)
    result, report = asyncio.run(build())
    # Every sheet, header, required row, section heading and zip member is there.
    self.assertFalse({"missing sheet", "missing column", "member missing", "missing row", "missing file"}
                     & kinds(report))
    book = openpyxl.load_workbook(os.path.join(task.output, "study.xlsx"))
    self.assertEqual(book.sheetnames, ["Items", "Summary"])
    self.assertEqual([r[0] for r in book["Items"].iter_rows(min_row=2, values_only=True)], ["W01", "W02"])
    with zipfile.ZipFile(os.path.join(task.output, "submission.zip")) as z:
      self.assertEqual(sorted(z.namelist()), ["report.md", "study.xlsx"])
    self.assertEqual(len(result.written), 3)
    # Sections have headings only, so the check still says they have no content.
    self.assertIn("missing section", kinds(report))

    # Run again: a value the model wrote stays; nothing is added twice.
    book["Items"]["C2"] = 12.5
    book.save(os.path.join(task.output, "study.xlsx"))
    again, _ = asyncio.run(build())
    self.assertEqual([w.split(":")[0] for w in again.written], [f"{task.output}/submission.zip"])
    book = openpyxl.load_workbook(os.path.join(task.output, "study.xlsx"))
    self.assertEqual((book["Items"]["C2"].value, book["Items"].max_row), (12.5, 3))

  def test_a_required_row_that_is_missing_is_reported(self):
    task = Package()
    task.memory.set_deliverable(DeliverableEntry(name=f"{task.output}/study.xlsx", format="xlsx", expected={
        "template": f"{task.root}/templates/study_TEMPLATE.xlsx", "live_formulas": {"Items": ["total"]},
        "rows": {"Items": [["C02"], ["C09"]]}}))
    report = task.run()[2]
    self.assertTrue(any(p.kind == "missing row" and "C09" in p.detail and "C02" not in p.detail
                        for p in report.problems))

  def test_a_zip_whose_members_are_not_beside_it_is_kept_as_it_is(self):
    task = Package()
    zip_path = os.path.join(task.output, "submission.zip")
    with zipfile.ZipFile(zip_path, "w") as z:
      z.writestr("study.xlsx", "the model's own workbook")
      z.writestr("report.md", "# the model's own report")
    os.remove(os.path.join(task.output, "report.md"))
    spec = asyncio.run(load_spec(task.memory, task.session, task.workspace))
    packed = asyncio.run(package(spec, task.session))
    self.assertEqual((packed[0].kept, packed[0].missing), (True, ["report.md"]))
    with zipfile.ZipFile(zip_path) as z:
      self.assertEqual(z.read("report.md"), b"# the model's own report")

  def test_percentages_written_as_fractions_are_reported_unless_the_template_formats_them(self):
    def markups(path, values, percent_format=False):
      book = openpyxl.Workbook()
      sheet = book.active
      sheet.title = "Markups"
      sheet.append(["parameter", "value"])
      for name, value in values:
        sheet.append([name, value])
      if percent_format:
        sheet["B2"].number_format = "0.0%"
      book.save(path)
    task = Package()
    template = os.path.join(task.root, "templates", "markups_TEMPLATE.xlsx")
    markups(template, [])
    out = os.path.join(task.output, "markups.xlsx")
    task.memory.set_deliverable(DeliverableEntry(name=out, format="xlsx", expected={"template": template}))
    markups(out, [("jooh_pct", 0.095), ("bond_rate_pct", 0.0085), ("escalation_factor", 1.031)])
    self.assertIn("percentage as a fraction", kinds(task.run()[2]))
    markups(out, [("jooh_pct", 9.5), ("bond_rate_pct", 0.85), ("escalation_factor", 1.031)])
    self.assertNotIn("percentage as a fraction", kinds(task.run()[2]))
    markups(template, [("jooh_pct", 0.1)], percent_format=True)      # the template shows fractions as percent
    markups(out, [("jooh_pct", 0.095), ("bond_rate_pct", 0.0085)])
    for name in os.listdir(os.path.join(task.workspace, "templates")):   # the template copy is read afresh
      os.remove(os.path.join(task.workspace, "templates", name))
    self.assertNotIn("percentage as a fraction", kinds(task.run()[2]))

  def test_check_fails_while_precedence_is_not_settled(self):
    task = Package()
    task.memory.conn.execute("UPDATE records SET current = 0 WHERE kind = 'precedence_none'")
    task.memory.conn.commit()
    self.assertIn("precedence not set", kinds(task.run()[2]))


if __name__ == "__main__":
  unittest.main()
