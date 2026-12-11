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

"""PRD-15 in the harness: an estimate priced through solve and written into the deliverable's workbook, its records
in memory, and check's estimate checks (roll-ups, rate sources, one recommendation per work item)."""

import asyncio
import json
import os
import tempfile
import unittest

import openpyxl

from v6.deliverables.estimate_check import estimate_problems
from v6.entities import LoopSettings
from v6.deliverables.entities import CheckReport, DeliverableSpec
from v6.loop.gaps import code_gaps
from v6.memory.entities import (Calculation, Decision, DeliverableEntry, Document, Fact, Page, PrecedenceNone,
                                Requirement, Source)
from v6.memory.memory import Memory
from v6.tests.local_session import LocalSession
from v6.tools.layer import ToolLayer

PAGE = "Trench 100 ft. Labor 0.5 h per ft at 40 USD per hour. Material 10 USD per ft. Overhead 10 percent."
SCRIPT = """est = blocks.estimate({"alternatives": [{"name": "A", "work_item": "W01", "lines": [
    {"code": "TR-1", "quantity": "fact-1", "labor_hours_per_unit": "fact-2", "labor_rate": "req-1",
     "material_price": "fact-3"}]}], "markups": [{"name": "overhead", "rate": "req-2", "base": "direct"}]}, INPUTS)
RESULT.update(blocks.estimate_records(est))
report = blocks.write_estimate(FILES["study.xlsx"], "Pricing", {"item_id": "work_item", "direct": "direct",
    "oh_pct": "rate_pct:overhead", "overhead": "markup:overhead", "total": "total"}, est, key="item_id")
print("mismatches", report.mismatches)"""


class Task:
  def __init__(self):
    base = tempfile.mkdtemp()
    self.root = os.path.join(base, "task")
    self.output = os.path.join(self.root, "output")
    os.makedirs(self.output)
    self.workspace = os.path.join(base, "mem")
    self.memory = Memory.open(self.workspace)
    self.memory.compute = self.memory.estimate = True
    doc = self.memory.add_document(Document(path="basis.pdf", kind="pdf", size=1, title="Basis"))
    self.memory.add_page(Page(document_id=doc, location="p1", heading="", text=PAGE))
    source = Source(document="basis.pdf", page="p1")
    for name, value, unit, quote in (("trench length", "100", "ft", "Trench 100 ft"),
                                     ("labor per ft", "0.5", "hour/ft", "Labor 0.5 h per ft"),
                                     ("material price", "10", "USD/ft", "Material 10 USD per ft")):
      self.memory.add_record(Fact(name=name, value=value, unit=unit, quote=quote, source=source))
    self.memory.add_record(Requirement(rule="labor rate", value="40", unit="USD/hour", quote="at 40 USD per hour",
                                       source=Source(document="basis.pdf", page="p1", clause="1")))
    self.memory.add_record(Requirement(rule="overhead", value="10", unit="%", quote="Overhead 10 percent",
                                       source=Source(document="basis.pdf", page="p1", clause="2")))
    book = openpyxl.Workbook()
    book.active.title = "Pricing"
    book.active.append(["item_id", "direct", "oh_pct", "overhead", "total"])
    book.active.append(["W01"])
    self.book = os.path.join(self.output, "study.xlsx")
    book.save(self.book)
    settings = LoopSettings(compute=True, estimate=True, memory_dir=self.workspace)
    self.layer = ToolLayer(LocalSession("x", self.root), self.memory, self.workspace, self.root, [self.output],
                           settings=settings)


class EstimateThroughSolveTest(unittest.TestCase):

  def test_an_estimate_is_priced_recorded_and_written_with_live_formulas(self):
    task = Task()
    result = asyncio.run(task.layer.call("solve", {
        "purpose": "price W01", "work_item": "W01", "script": SCRIPT, "files": ["output/study.xlsx"],
        "inputs": ["fact-1", "fact-2", "fact-3", "req-1", "req-2"],
        "outputs": {"study.xlsx": "output/study.xlsx"}}, 1, "c1"))
    self.assertEqual(result.status, "ok", result.preview)
    self.assertIn("mismatches []", result.preview)
    self.assertIn("study.xlsx copied to", result.preview)
    # 50 h at $40 = 2,000 + material 1,000 = 3,000 direct; overhead 300; total 3,300.
    row = [c.value for c in openpyxl.load_workbook(task.book)["Pricing"][2]]
    self.assertEqual(row, ["W01", 3000.0, 10.0, "=C2/100*(B2)", "=B2+D2"])
    total = task.memory.query("SELECT json_extract(fields, '$.result'), json_extract(fields, '$.tag') FROM records "
                              "WHERE json_extract(fields, '$.name') = 'estimate/A/total'", 1).rows
    self.assertEqual(total, [["3300.0", "estimate"]])
    line = task.memory.query("SELECT json_extract(fields, '$.inputs') FROM records WHERE json_extract(fields, "
                             "'$.name') = 'estimate/A/line/TR-1/labor_cost'", 1).rows[0][0]
    self.assertEqual(json.loads(line), ["fact-1", "fact-2", "req-1", "fact-3"])
    self.assertEqual(estimate_problems(task.memory), [])

  def test_a_written_output_goes_only_to_the_output_folder(self):
    task = Task()
    result = asyncio.run(task.layer.call("solve", {
        "purpose": "x", "script": "open('note.txt', 'w').write('x')\nRESULT['n'] = Q(1, 'dimensionless')",
        "outputs": {"note.txt": "/etc/note.txt"}}, 1, "c1"))
    self.assertIn("note.txt not copied: writing is allowed only under", result.preview)


class EstimateCheckTest(unittest.TestCase):

  def add(self, task, name, result, unit="USD", inputs=(), work_item="W01"):
    return task.memory.add_record(Calculation(name=name, result=str(result), unit=unit, script="solve:x",
                                              inputs=list(inputs), work_item=work_item, tag="estimate")).record_id

  def test_roll_ups_rate_sources_and_recommendations_are_checked(self):
    task = Task()
    self.add(task, "estimate/A/line/TR-1/direct", 3000, inputs=["fact-1"])
    self.add(task, "estimate/A/direct", 2900, inputs=["fact-1"])              # not the lines' sum
    self.add(task, "estimate/A/markup/overhead/base", 2900)
    self.add(task, "estimate/A/markup/overhead", 300, inputs=["req-2"])        # 10 % of 2,900 is 290
    self.add(task, "estimate/A/total", 3200)
    bare = task.memory.add_record(Calculation(name="a rate typed in", result="10", unit="%", script="s.py")).record_id
    self.add(task, "estimate/B/line/MH-1/direct", 500, inputs=["fact-1"])
    self.add(task, "estimate/B/direct", 500)
    self.add(task, "estimate/B/markup/overhead/base", 500)
    self.add(task, "estimate/B/markup/overhead", 50, inputs=[bare])            # a calculation with no inputs
    self.add(task, "estimate/B/total", 550)
    problems = estimate_problems(task.memory)
    kinds = sorted((p.kind, p.detail.split(":")[0]) for p in problems)
    self.assertEqual(kinds, [("estimate rate source", "estimate/B/markup/overhead"),
                             ("estimate recommendation", "W01 has 2 alternatives (A, B) and no recommendation"),
                             ("estimate roll-up", "A"), ("estimate roll-up", "estimate/A/markup/overhead")])

  def test_a_calculation_is_a_rate_source_when_its_inputs_are_recorded(self):
    task = Task()
    derived = task.memory.add_record(Calculation(name="burdened rate", result="10", unit="%", script="s.py",
                                                 inputs=["req-2"])).record_id
    self.add(task, "estimate/A/line/TR-1/direct", 1000, inputs=["fact-1"])
    self.add(task, "estimate/A/direct", 1000, inputs=["fact-1"])
    self.add(task, "estimate/A/markup/overhead/base", 1000)
    self.add(task, "estimate/A/markup/overhead", 100, inputs=[derived])
    self.add(task, "estimate/A/total", 1100)
    self.assertEqual(estimate_problems(task.memory), [])

  def test_a_recommendation_needs_a_permitted_alternative_and_a_decision_naming_requirements(self):
    task = Task()
    for alt in ("A", "B"):
      self.add(task, f"estimate/{alt}/line/L/direct", 100, inputs=["fact-1"])
      self.add(task, f"estimate/{alt}/direct", 100, inputs=["fact-1"])
      self.add(task, f"estimate/{alt}/total", 100)
    self.add(task, "estimate/W01/recommended", "none permitted", unit="")
    self.assertIn("W01: no alternative is recorded as permitted",
                  " ".join(p.detail for p in estimate_problems(task.memory)))
    bare = task.memory.add_record(Decision(question="is A permitted", choice="yes", reason="it fits")).record_id
    self.add(task, "estimate/A/permitted", bare, unit="", inputs=[bare])
    self.add(task, "estimate/W01/recommended", "A", unit="", inputs=[bare])
    self.assertIn(f"A is permitted by {bare}, which is not a recorded decision naming the requirements",
                  " ".join(p.detail for p in estimate_problems(task.memory)))
    named = task.memory.add_record(Decision(question="is A permitted", choice="yes", reason="meets req-1",
                                            requirements=["req-1"])).record_id
    self.add(task, "estimate/A/permitted", named, unit="", inputs=[named])
    self.add(task, "estimate/W01/recommended", "A", unit="", inputs=[named])
    self.assertEqual(estimate_problems(task.memory), [])

  def test_estimate_problems_rank_as_gaps_but_dont_block_finish(self):
    task = Task()
    self.add(task, "estimate/A/line/L/direct", 100, inputs=["fact-1"])
    self.add(task, "estimate/A/direct", 90, inputs=["fact-1"])
    self.add(task, "estimate/A/total", 90)
    problems = estimate_problems(task.memory)
    self.assertTrue(problems and not any(p.blocking for p in problems))
    gaps = code_gaps(task.memory, DeliverableSpec(), CheckReport(problems=problems), [])
    self.assertEqual([g.kind for g in gaps], ["hard requirement"])
    task.memory.add_record(PrecedenceNone(reason="one basis"))
    task.memory.set_deliverable(DeliverableEntry(name=task.book, format="xlsx", expected={}))
    done = asyncio.run(task.layer.call("finish", {"final_message": "priced"}, 1, "c1"))
    self.assertTrue(done.finished, done.preview)


if __name__ == "__main__":
  unittest.main()
