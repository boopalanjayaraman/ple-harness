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

"""PRD-10 in the harness, with the computation runtime on: calculations checked when recorded, tested against their
requirements' limits, found stale and re-run by code; the solve tool end to end; and nothing of it when off."""

import asyncio
import json
import os
import tempfile
import unittest

from v6.entities import LoopSettings
from v6.memory.entities import Calculation, Document, Fact, Page, Requirement, Source
from v6.memory.memory import Memory
from v6.memory.stale import stale_calculations
from v6.runlog.entities import SolveRecord
from v6.tests.local_session import LocalSession
from v6.tools.layer import ToolLayer
from v6.tools.solve import rerun_solve

LIMITS = {"parameter": "current", "min": 10, "max": 30, "unit": "A"}


class Task:
  """A memory with a page, two facts and a requirement with limits; a tool layer with the runtime on or off."""

  def __init__(self, compute: bool = True):
    base = tempfile.mkdtemp()
    self.root = os.path.join(base, "task")
    os.makedirs(self.root)
    self.workspace = os.path.join(base, "mem")
    self.memory = Memory.open(self.workspace)
    self.memory.compute = compute
    doc = self.memory.add_document(Document(path="spec.pdf", kind="pdf", size=1, title="Spec"))
    self.memory.add_page(Page(document_id=doc, location="p1", heading="",
                              text="Load 4800 W at 240 V. Current between 10 and 30 A."))
    self.power = self.memory.add_record(Fact(name="load", value="4800", unit="W", quote="Load 4800 W",
                                             source=Source(document="spec.pdf", page="p1"))).record_id
    self.volts = self.memory.add_record(Fact(name="voltage", value="240", unit="V", quote="at 240 V",
                                             source=Source(document="spec.pdf", page="p1"))).record_id
    self.rule = self.memory.add_record(Requirement(rule="current within limits", quote="Current between 10 and 30 A",
                                                   limits=dict(LIMITS),
                                                   source=Source(document="spec.pdf", page="p1", clause="1"))).record_id
    self.settings = LoopSettings(compute=compute, memory_dir=self.workspace)
    self.session = LocalSession("x", self.root)
    self.layer = ToolLayer(self.session, self.memory, self.workspace, self.root, [self.root], settings=self.settings)

  def calculation(self, result, unit="A", inputs=None):
    return self.memory.add_record(Calculation(name="current", result=str(result), unit=unit, script="size.py",
                                              inputs=inputs if inputs is not None else [self.power],
                                              requirements=[self.rule]))

  def status(self, record_id):
    return self.memory.conn.execute("SELECT status FROM records WHERE id = ? AND current = 1", (record_id,)).fetchone()[0]

  def solve(self, script, **args):
    return asyncio.run(self.layer.call("solve", {"purpose": "current", "script": script, **args}, 1, "c1"))


class CalculationRecordsTest(unittest.TestCase):

  def test_a_calculation_needs_recorded_inputs_a_script_and_a_known_unit(self):
    task = Task()
    self.assertIn("inputs not recorded: fact-99", task.calculation(20, inputs=["fact-99"]).reason)
    self.assertIn("is not a known unit", task.calculation(20, unit="amperez").reason)
    self.assertTrue(task.calculation(20).accepted)
    self.assertTrue(task.memory.add_record(Calculation(name="size", result="4/0", unit="", script="s.py")).accepted)

  def test_a_result_is_tested_against_the_requirements_limits(self):
    task = Task()
    self.assertEqual(task.calculation(20).notes, [])
    self.assertEqual(task.status(task.rule), "met")
    failed = task.calculation(40000, unit="mA")                          # 40 A, after converting
    self.assertIn("rule failed: calc-2 current = 40000 mA is outside req-1's limits", failed.notes[0])
    self.assertEqual(task.status(task.rule), "failed")
    self.assertIn("unit error", task.calculation(20, unit="ft").notes[0])

  def test_limits_need_a_known_unit_only_with_the_runtime_on(self):
    for compute, refused in ((True, True), (False, False)):
      task = Task(compute)
      result = task.memory.add_record(Requirement(rule="r", quote="Current between 10 and 30 A",
                                                  limits={**LIMITS, "unit": "amperez"},
                                                  source=Source(document="spec.pdf", page="p1", clause="2")))
      self.assertEqual(not result.accepted, refused)

  def test_with_the_runtime_off_nothing_is_tested(self):
    task = Task(compute=False)
    self.assertTrue(task.calculation(40000, unit="mA", inputs=["fact-99"]).accepted)
    self.assertEqual(task.status(task.rule), "open")
    self.assertNotIn("solve", [t.name for t in task.layer.list_tools()])
    self.assertIn("not available", task.solve("RESULT['x'] = Q(1, 'A')").preview)

  def test_a_calculation_is_stale_when_an_input_changes_until_replaced(self):
    task = Task()
    calc = task.calculation(20).record_id
    self.assertEqual(stale_calculations(task.memory.conn), [])
    task.memory.update_record(task.power, {"value": "6000", "quote": "Load 4800 W"})
    self.assertEqual([(s.calculation_id, s.changed) for s in stale_calculations(task.memory.conn)],
                     [(calc, [task.power])])
    task.calculation(25)                                                 # recalculated under the same name
    self.assertEqual(stale_calculations(task.memory.conn), [])


class SolveToolTest(unittest.TestCase):

  def test_solve_records_results_with_their_inputs_and_tests_the_checks(self):
    task = Task()
    result = task.solve("RESULT['current'] = (INPUTS['fact-1'] / INPUTS['fact-2']).to('A')",
                        inputs=[task.power, task.volts], checks=[task.rule], work_item="W01")
    self.assertEqual(result.status, "ok", result.preview)
    self.assertIn("current = 20.0 A (calc-1)", result.preview)
    calc = task.memory.get("calc-1").fields
    self.assertEqual((calc["result"], calc["unit"], calc["inputs"], calc["requirements"], calc["work_item"]),
                     ("20.0", "A", [task.power, task.volts], [task.rule], "W01"))
    self.assertTrue(calc["script"].startswith("solve:"))
    self.assertEqual(task.status(task.rule), "met")
    record = task.layer.ctx.solve_records[0]
    self.assertEqual((record.status, record.calculation_ids, record.input_ids), ("ok", ["calc-1"], ["fact-1", "fact-2"]))

  def test_a_failed_limit_is_rule_failed_and_a_unit_error_is_reported(self):
    task = Task()
    over = task.solve("RESULT['current'] = Q(45, 'A')", checks=[task.rule])
    self.assertIn("status: rule failed", over.preview)
    self.assertEqual(task.layer.ctx.solve_records[-1].failed_requirement, task.rule)
    bad = task.solve("RESULT['current'] = INPUTS['fact-1'].to('A')", inputs=[task.power])
    self.assertEqual(bad.status, "error")
    self.assertIn("unit error", bad.preview)

  def test_a_stale_solve_result_is_rerun_by_code(self):
    task = Task()
    task.solve("RESULT['current'] = (INPUTS['fact-1'] / INPUTS['fact-2']).to('A')", inputs=[task.power, task.volts])
    task.memory.update_record(task.power, {"value": "6000", "quote": "Load 4800 W"})
    stale = stale_calculations(task.memory.conn)[0]
    result = asyncio.run(rerun_solve(task.memory, task.session, task.workspace, task.root, task.settings,
                                      stale.script.split(":", 1)[1]))
    self.assertEqual(result.status, "ok")
    self.assertEqual(task.memory.get("calc-1").fields["result"], "25.0")
    self.assertEqual(stale_calculations(task.memory.conn), [])

  def test_a_task_file_is_copied_in_for_the_script(self):
    task = Task()
    with open(os.path.join(task.root, "rates.json"), "w") as f:
      json.dump({"rate": 52.1}, f)
    result = task.solve("import json\nRESULT['rate'] = Q(json.load(open(FILES['rates.json']))['rate'], 'USD/h')",
                        files=["rates.json"])
    self.assertIn("rate = 52.1 USD / h", result.preview)


class SolveRecordTest(unittest.TestCase):

  def test_in_a_submission_a_solve_record_holds_no_script_or_task_values(self):
    from v6.runlog.writer import RunLog
    folder = tempfile.mkdtemp()
    session = LocalSession("x", folder)
    log = RunLog(session, folder, os.path.join(folder, "no-switch.json"))
    asyncio.run(log.solve(SolveRecord(call_id="c1", status="ok", script_hash="abc", input_ids=["fact-1"],
                                      purpose="size W01", inputs=[{"id": "fact-1", "value": 4800}],
                                      results=[{"name": "current", "value": 20}], script="RESULT = ...")))
    with open(log.path) as f:
      written = json.loads(f.readline())
    self.assertEqual((written["record"], written["input_ids"], written["purpose"], written["inputs"],
                      written["results"], written["script"]), ("solve", ["fact-1"], "", [], [], ""))


if __name__ == "__main__":
  unittest.main()
