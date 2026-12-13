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

"""The four run18 fixes (Dec 12-13): a deliverable recorded as one zip read inside by the checks (fix 3); formula values
saved with the formulas kept live, and cells the engine can't evaluate listed (fix 2); the done rule judged per sheet,
or per a work item's rows when the sheet has a key column (fix 4, as Boopalan set it on Dec 13). The findings writer
(fix 1) is tested in test_gaps."""

import asyncio
import io
import os
import tempfile
import unittest
import zipfile

import openpyxl

from v6.deliverables.blank_parts import blank_parts
from v6.deliverables.check import check
from v6.deliverables.entities import DeliverableSpec, OutputSpec, SheetSpec
from v6.deliverables.formula_values import formula_problems, save_formula_values
from v6.deliverables.untraced import untraced_numbers
from v6.loop.item_progress import item_start, what_changed
from v6.memory.entities import PlanItem, WorkItem
from v6.memory.memory import Memory
from v6.tests.local_session import LocalSession


def workbook(rows: dict[str, list[list]]) -> bytes:
  """A workbook's bytes, its sheets in order, each with its rows (the first is the header)."""
  book = openpyxl.Workbook()
  book.remove(book.active)
  for name, lines in rows.items():
    sheet = book.create_sheet(name)
    for line in lines:
      sheet.append(line)
  out = io.BytesIO()
  book.save(out)
  return out.getvalue()


class Task:
  """An output folder holding submission.zip with calc.xlsx and report.md, recorded as one zip with sheets and
  sections, as run18's deliverable was."""

  def __init__(self, items=None, beside=False):
    self.root = tempfile.mkdtemp()
    self.out = os.path.join(self.root, "output")
    os.makedirs(self.out)
    self.zip = os.path.join(self.out, "submission.zip")
    self.session = LocalSession("x", self.root)
    self.memory = Memory.open(os.path.join(self.root, "mem"))
    self.spec = DeliverableSpec(outputs=[OutputSpec(
        name=self.zip, format="zip", members=["calc.xlsx", "report.md"], sections=["Summary"],
        sheets=[SheetSpec("Items", header=["item_id", "size", "cost"]), SheetSpec("Markups", header=["parameter", "value"])])])
    self.items = items or [["item_id", "size", "cost"], ["W01", 4, 1200.5]]
    self.pack(self.items, beside=beside)

  def pack(self, items=None, markups=None, report="# Summary\nDone.\n", beside=False):
    items = items or self.items
    files = {"calc.xlsx": workbook({"Items": items, "Markups": markups or [["parameter", "value"], ["profit_pct", 10]]}),
             "report.md": report.encode()}
    with zipfile.ZipFile(self.zip, "w") as z:
      for name, data in files.items():
        z.writestr(name, data)
    if beside:
      for name, data in files.items():
        with open(os.path.join(self.out, name), "wb") as f:
          f.write(data)

  def run(self, coroutine):
    return asyncio.run(coroutine)


class ZipTest(unittest.TestCase):

  def test_blank_parts_are_found_inside_the_zip(self):
    task = Task(items=[["item_id", "size", "cost"], ["W01", None, "TBD"]])
    self.assertEqual(task.run(blank_parts(task.spec, task.session)), ["submission.zip/Items"])

  def test_untraced_numbers_are_found_inside_the_zip(self):
    task = Task()
    found = task.run(untraced_numbers(task.spec, task.memory, task.session, task.root))
    self.assertEqual(sorted((n.output, n.location, n.value) for n in found),
                     [("calc.xlsx", "Items!B2", 4.0), ("calc.xlsx", "Items!C2", 1200.5), ("calc.xlsx", "Markups!B2", 10.0)])

  def test_check_reads_the_zips_workbook_against_the_zips_sheets(self):
    task = Task(items=[["item_id", "size"], ["W01", 4]])
    problems = [(p.kind, p.detail) for p in task.run(check(task.spec, task.session, task.memory)).problems]
    self.assertIn(("missing column", "Items.cost"), problems)

  def test_members_beside_the_zip_are_read_as_they_will_be_handed_in(self):
    task = Task(beside=True)
    with open(os.path.join(task.out, "calc.xlsx"), "wb") as f:
      f.write(workbook({"Items": [["item_id", "size", "cost"], ["W01", None, None]], "Markups": [["p", "v"]]}))
    self.assertIn("submission.zip/Items", task.run(blank_parts(task.spec, task.session)))


class FormulaTest(unittest.TestCase):

  def test_formula_values_are_saved_and_the_formulas_stay_live(self):
    task = Task(items=[["item_id", "size", "cost"], ["W01", 4, "=B2*300"]], beside=True)
    notes = task.run(save_formula_values(task.spec, task.session))
    self.assertEqual(notes, ["calc.xlsx: 1 formula values saved, 0 not"])
    path = os.path.join(task.out, "calc.xlsx")
    self.assertEqual(openpyxl.load_workbook(path)["Items"]["C2"].value, "=B2*300")
    self.assertEqual(openpyxl.load_workbook(path, data_only=True)["Items"]["C2"].value, 1200)

  def test_a_zip_with_no_members_beside_it_has_them_taken_out_first(self):
    task = Task(items=[["item_id", "size", "cost"], ["W01", 4, "=B2*2"]])
    self.assertEqual(task.run(save_formula_values(task.spec, task.session)), ["calc.xlsx: 1 formula values saved, 0 not"])
    self.assertTrue(os.path.exists(os.path.join(task.out, "report.md")))

  def test_check_lists_cells_the_engine_cant_evaluate(self):
    task = Task(items=[["item_id", "size", "cost"], ["W01", "x", "=B2*2"]], beside=True)
    problems = task.run(formula_problems(task.spec, task.session))
    self.assertEqual([(p.kind, p.blocking) for p in problems], [("formula cells not evaluated", False)])
    self.assertIn("Items!C2", problems[0].detail)


class DoneRuleTest(unittest.TestCase):

  def item(self, writes):
    return PlanItem(item_id="I1", text="W01", work_item="W01", outputs=writes, serves=writes)

  def changed(self, task, item, plan2=True, **pack):
    start = task.run(item_start(task.memory, task.session, task.spec, item, plan2))
    task.pack(**pack)
    return task.run(what_changed(task.memory, task.session, task.spec, item, start, plan2))

  def test_with_a_key_column_only_the_items_rows_count(self):
    task = Task(items=[["item_id", "size", "cost"], ["W01", 4, 1], ["W02", 5, 1]])
    item = self.item(["submission.zip > calc.xlsx > Items > W01 rows"])
    self.assertEqual(self.changed(task, item, items=[["item_id", "size", "cost"], ["W01", 4, 1], ["W02", 6, 1]]), [])
    self.assertEqual(self.changed(task, item, items=[["item_id", "size", "cost"], ["W01", 9, 1], ["W02", 6, 1]]),
                     ["calc.xlsx > items > w01"])

  def test_without_a_key_column_the_whole_sheet_counts(self):
    task = Task()
    item = self.item(["calc.xlsx > Markups > W01"])
    self.assertEqual(self.changed(task, item, markups=[["parameter", "value"], ["profit_pct", 12]]),
                     ["calc.xlsx > markups > w01"])

  def test_a_report_counts_per_section(self):
    task = Task(beside=False)
    item = self.item(["report.md > Summary"])
    task.pack(items=[["item_id"]], report="# Summary\nOld.\n# Costs\nA.\n")
    self.assertEqual(self.changed(task, item, items=[["item_id"]], report="# Summary\nOld.\n# Costs\nB.\n"), [])

  def test_todays_loop_reads_what_the_item_serves_and_its_work_items_rows(self):
    task = Task(items=[["item_id", "size", "cost"], ["W01", 4, 1]])
    task.memory.add_record(WorkItem(item_id="W01"))
    item = PlanItem(item_id="plan-4", text="draft W01", serves=["W01"])
    self.assertEqual(self.changed(task, item, plan2=False, items=[["item_id", "size", "cost"], ["W01", 4, 1]]), [])
    precedence = PlanItem(item_id="plan-1", text="settle precedence", serves=["document precedence"])
    self.assertIsNone(self.changed(task, precedence, plan2=False))   # nothing code can look at: not held


if __name__ == "__main__":
  unittest.main()
