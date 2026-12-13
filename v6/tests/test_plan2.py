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

"""The plan step with V6_PLAN2 on: Boopalan's plan prompt word for word, the submit_plan tool (its shape check and how
the plan is stored), the plan check's five rules, the tools the step is offered, and a run that stops after the plan
step. Also the prompts folder: every system prompt read from prompts/."""

import copy
import json
import tempfile
import unittest

from v6.context.builder import ContextBuilder
from v6.context.entities import FixedOpening
from v6.instructions import TEXTS, instructions
from v6.loop.plan2_check import check_plan2
from v6.loop.plan2_parts import covers
from v6.loop.plan2_shape import parse_plan
from v6.loop.plan2_store import store_plan
from v6.memory.memory import Memory
from v6.prompts.common import COMMON
from v6.prompts.plan2 import PLAN2
from v6.prompts.work import WORK
from v6.runlog import reader
from v6.tests.test_harness import Task, answer, call
from v6.tools.layer import ToolLayer

PLAN = {
    "approach": "Settle precedence, record the requirements, design each work item, then the findings and the report.",
    "work_items": [{"id": "W01", "name": "first"}, {"id": "W02", "name": "second"}],
    "deliverables": [{"path": "output/out.zip", "format": "zip",
                      "parts": ["out.zip > calc.xlsx > Items", "out.zip > calc.xlsx > Findings", "out.zip > report.md"]}],
    "items": [
        {"id": "I1", "title": "Record the requirements", "work_item": "shared", "priority": 1, "depends_on": [],
         "applies": [], "steps": [{"tool": "search", "does": "find the clauses"}, {"tool": "record", "does": "save"}],
         "writes": ["records: requirements"], "done_when": ["every clause used is recorded"]},
        {"id": "I2", "title": "Design W01", "work_item": "W01", "priority": 2, "depends_on": ["I1"],
         "applies": ["minimum cover"], "steps": [{"tool": "solve", "does": "size it"}, {"tool": "write", "does": "rows"}],
         "writes": ["calc.xlsx > Items > W01 rows"], "done_when": ["W01's row holds its size"]},
        {"id": "I3", "title": "Design W02", "work_item": "W02", "priority": 2, "depends_on": ["I1"],
         "applies": ["minimum cover"], "steps": [{"tool": "solve", "does": "size it"}, {"tool": "write", "does": "rows"}],
         "writes": ["calc.xlsx > Items > W02 rows"], "done_when": ["W02's row holds its size"]},
        {"id": "I4", "title": "Findings and report", "work_item": "shared", "priority": 3, "depends_on": ["I2", "I3"],
         "applies": [], "steps": [{"tool": "record", "does": "findings"}, {"tool": "write", "does": "the report"}],
         "writes": ["calc.xlsx > Findings", "report.md"], "done_when": ["the report states the findings"]}],
    "open_points": ["which revision governs: I0 settles it"],
}


def memory() -> Memory:
  return Memory.open(tempfile.mkdtemp())


def stored(plan: dict) -> Memory:
  """A memory with the plan stored (precedence runs before the plan since Dec 13: no I0)."""
  mem = memory()
  parsed, problems = parse_plan(plan)
  assert parsed is not None, problems
  store_plan(mem, parsed)
  return mem


class PromptsTest(unittest.TestCase):

  def test_the_plan2_prompt_is_sent_word_for_word(self):
    self.assertEqual(instructions("plan2", "/tmp/agent_work"), PLAN2)
    self.assertTrue(PLAN2.startswith("You are the design engineer responsible for this deliverable."))
    self.assertTrue(PLAN2.endswith('Then reply "plan ready".'))

  def test_the_other_steps_are_put_together_from_the_prompts_folder(self):
    self.assertEqual(TEXTS["work"], COMMON + WORK)
    self.assertTrue(instructions("work", "/tmp/w").startswith(COMMON.format()))


class ShapeTest(unittest.TestCase):

  def test_a_plan_of_the_right_shape_is_read(self):
    plan, problems = parse_plan(PLAN)
    self.assertEqual(problems, [])
    self.assertEqual([i.id for i in plan.items], ["I1", "I2", "I3", "I4"])
    self.assertEqual(plan.items[1].steps[0].tool, "solve")

  def test_shape_problems_are_named_and_nothing_is_read(self):
    bad = copy.deepcopy(PLAN)
    bad["approach"] = ""
    bad["items"][1]["priority"] = 7
    bad["items"][2]["id"] = "I1"
    bad["items"][3]["writes"] = "report.md"
    plan, problems = parse_plan(bad)
    self.assertIsNone(plan)
    text = "; ".join(problems)
    for expected in ("approach", "priority must be 1, 2 or 3", "I1: the id is used twice", "writes: a list of texts"):
      self.assertIn(expected, text)

  def test_priority_as_text_is_taken(self):
    plan = copy.deepcopy(PLAN)
    plan["items"][0]["priority"] = "1"
    self.assertEqual(parse_plan(plan)[1], [])


class StoreTest(unittest.TestCase):

  def test_items_keep_their_ids_writes_priority_and_dependencies_with_no_caps(self):
    mem = stored(PLAN)
    items = {i.item_id: i for i in mem.plan_items()}
    self.assertEqual(set(items), {"approach", "I1", "I2", "I3", "I4"})
    design = items["I2"]
    self.assertEqual((design.priority, design.depends_on, design.outputs, design.criteria, design.cap),
                     (2, ["I1"], ["calc.xlsx > Items > W01 rows"], ["W01's row holds its size"], 0))
    self.assertEqual((design.work_item, design.inputs, design.steps[0]), ("W01", ["minimum cover"], "solve: size it"))
    self.assertEqual(items["I1"].work_item, "")                       # shared
    self.assertEqual(items["approach"].kind, "plan")
    self.assertIn("which revision governs", items["approach"].note)

  def test_work_items_and_deliverables_are_recorded(self):
    mem = stored(PLAN)
    work = [r[0] for r in mem.conn.execute("SELECT work_item FROM records WHERE kind = 'work_item' AND current = 1")]
    self.assertEqual(sorted(work), ["W01", "W02"])
    entry = mem.deliverables()[0]
    self.assertEqual((entry.name, entry.format), ("output/out.zip", "zip"))
    self.assertEqual(entry.expected["members"], ["calc.xlsx", "report.md"])
    self.assertEqual([s["name"] for s in entry.expected["sheets"]], ["Items", "Findings"])

  def test_a_plan_submitted_again_replaces_the_one_before(self):
    mem = stored(PLAN)
    again = copy.deepcopy(PLAN)
    again["items"] = again["items"][:2]
    store_plan(mem, parse_plan(again)[0])
    self.assertEqual({i.item_id for i in mem.plan_items()}, {"approach", "I1", "I2"})


class CheckTest(unittest.TestCase):

  def test_a_complete_plan_passes(self):
    report = check_plan2(stored(PLAN))
    self.assertEqual(report.problems, [])

  def test_each_rule_names_what_fails(self):
    bad = copy.deepcopy(PLAN)
    del bad["items"][2]                                               # W02 has no item; nothing writes its rows
    bad["items"][2]["writes"] = ["report.md"]                         # the Findings sheet is no longer written
    bad["items"][1]["steps"].append({"tool": "calculate", "does": "by hand"})
    bad["items"][1]["done_when"] = []
    bad["items"][1]["depends_on"] = ["I9"]
    bad["items"][2]["title"] = "Same as I2, for the report"
    problems = "; ".join(check_plan2(stored(bad)).problems)
    for expected in ("work item W02 has no item", "\"out.zip > calc.xlsx > Findings\" is in no item's writes",
                     "I2 step 3: \"calculate\" is not one of the worker's tools", "I2: no done_when",
                     "I2: depends_on I9", "I4: says \"same as\""):
      self.assertIn(expected, problems)

  def test_a_deliverable_outside_the_output_folder_is_sent_back(self):
    plan = copy.deepcopy(PLAN)
    plan["deliverables"] = [{"path": "/t/output/out.zip", "format": "zip", "parts": []},
                            {"path": "/t/output/out.zip > calc.xlsx", "format": "xlsx", "parts": []},
                            {"path": "/t/notes/x.md", "format": "md", "parts": []}]
    problems = "; ".join(check_plan2(stored(plan), "/t/output").problems)
    self.assertNotIn('"/t/output/out.zip" is not', problems)
    self.assertIn('deliverable "/t/output/out.zip > calc.xlsx" is not one file in the task\'s output folder', problems)
    self.assertIn('deliverable "/t/notes/x.md" is not one file', problems)

  def test_a_write_covers_a_part_named_through_its_zip(self):
    self.assertTrue(covers("calc.xlsx > Items > W01 rows", "out.zip > calc.xlsx > Items"))
    self.assertTrue(covers("Items", "calc.xlsx / Items"))
    self.assertFalse(covers("other.xlsx > Items", "out.zip > calc.xlsx > Items"))
    self.assertFalse(covers("calc.xlsx > Items", "out.zip > calc.xlsx > Findings"))


class ToolsTest(unittest.TestCase):

  def layer(self) -> ToolLayer:
    return ToolLayer(session=None, memory=memory(), workspace=tempfile.mkdtemp(), task_root="/t", output_paths=["/t/o"])

  def test_the_plan_step_is_offered_search_read_and_submit_plan_only(self):
    layer = self.layer()
    self.assertEqual([s.name for s in layer.plan2_tools()], ["search", "read", "submit_plan"])
    self.assertNotIn("submit_plan", [s.name for s in layer.list_tools()])

  def test_other_tools_are_refused_in_the_plan_step_and_submit_plan_elsewhere(self):
    import asyncio
    layer = self.layer()
    layer.set_stretch("plan2", 0)
    refused = asyncio.run(layer.call("record", {"kind": "fact"}, 1, "c1"))
    self.assertIn("search and read only", refused.preview)
    layer.set_stretch("work", 0)
    refused = asyncio.run(layer.call("submit_plan", PLAN, 2, "c2"))
    self.assertIn("submit_plan belongs to the plan step", refused.preview)


class BuilderTest(unittest.TestCase):

  def test_the_plan2_request_is_the_prompt_then_the_brief_alone(self):
    opening = FixedOpening(instructions=PLAN2, task_instruction="", file_overview="", memory_schema="",
                           with_state=False)
    built = ContextBuilder().build(opening, [{"role": "user", "content": "the brief"}], "{}", "")
    self.assertEqual(built.instructions, PLAN2)
    self.assertEqual(built.messages, [{"role": "user", "content": "the brief"}])


class RunTest(unittest.TestCase):

  def test_a_run_with_plan2_plans_checks_sends_back_once_and_stops_after_the_plan(self):
    task = Task()
    task.env.update(V6_PLAN2="1", V6_STOP_AFTER_PLAN="1")
    first = copy.deepcopy(PLAN)
    first["items"][3]["done_when"] = []                               # fails the check once
    script = [call("plan", ("search", {"words": "brief"}), ("submit_plan", first)), answer("plan", "plan ready"),
              call("plan", ("submit_plan", PLAN)), answer("plan", "plan ready"), call("work", ("finish", {}))]
    message, contents = task.run(script)
    # 1. The request: the prompt word for word, the brief in its order, the step's three tools. Precedence runs first
    #    (Dec 13), so the plan step's first call follows it.
    first = next(c for c in contents.calls if c.role == "plan")
    request = reader.rebuild_request(contents, first.call_id)
    tools = [t["function"]["name"] for t in contents.tool_lists[first.tools_id]]
    self.assertEqual(tools, ["search", "read", "submit_plan"])
    brief = str(request[1]["content"]) if request[0].get("role") == "system" else str(request[0]["content"])
    order = [brief.index(h) for h in ("# The task's instruction, word for word", "# Deliverables", "# Task files",
                                      "# Requirements already extracted", "# Budget")]
    self.assertEqual(order, sorted(order))
    for line in ("A review and fixes follow the work.", "none yet"):
      self.assertIn(line, brief)
    self.assertNotIn("I0", brief)
    # 2. Checked, sent back once, passed; no work call; the run says why it stopped.
    self.assertEqual([(p.event, p.check_passed) for p in contents.plans],
                     [("plan step", False), ("send-back", True), ("run end", True)])   # the run end uses this check too
    plans = [c for c in contents.calls if c.role == "plan"]
    self.assertEqual([c.role for c in contents.calls], ["precedence"] + ["plan"] * 4)
    self.assertIn("I4: no done_when", json.dumps(reader.rebuild_request(contents, plans[2].call_id)))
    self.assertIn("stopped after the plan step", contents.end.outcome)
    self.assertEqual({i.item_id for i in task.memory().plan_items()}, {"approach", "I1", "I2", "I3", "I4"})


class StopAfterPlanTest(unittest.TestCase):

  def test_a_plan_trial_keeps_no_money_back_for_final_assembly(self):
    from unittest import mock
    from v6.entities import LoopSettings
    from v6.loop.budget import Budget
    models = mock.Mock(dollars_spent=lambda: 0.0, settings=mock.Mock(usd_limit=0.5))
    session = mock.Mock(time_left=lambda: None)
    self.assertEqual(Budget(LoopSettings(stop_after_plan=True), models, session).new_work_stop(0), "")
    self.assertEqual(Budget(LoopSettings(), models, session).new_work_stop(0), "cost limit")   # 8 calls x $0.08


if __name__ == "__main__":
  unittest.main()
