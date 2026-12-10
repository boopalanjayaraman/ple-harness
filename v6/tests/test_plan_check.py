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

"""The code check of the plan's shape (the v6 design's plan step), on a synthetic memory: a good plan passes, and
each rule fails with its reason."""

import os
import tempfile
import unittest

from v6.deliverables.entities import DeliverableSpec, OutputSpec, RegisterSpec, SheetSpec
from v6.loop.plan_check import check_plan, deliverable_parts
from v6.memory.entities import Document, PlanChange, WorkItem
from v6.memory.memory import Memory


def spec() -> DeliverableSpec:
  """A workbook with two sheets and a report with one section, zipped, and a final message."""
  return DeliverableSpec(outputs=[
      OutputSpec(name="/t/output/study.xlsx", format="xlsx", sheets=[SheetSpec("Items"), SheetSpec("Register")]),
      OutputSpec(name="/t/output/report.md", format="md", sections=["Costs"]),
      OutputSpec(name="/t/output/submission.zip", format="zip", members=["study.xlsx", "report.md", "notes.txt"])],
      final_message_required=True)


class Plan:
  """A memory with one task file, two work items, and a plan that passes."""

  def __init__(self):
    self.memory = Memory.open(os.path.join(tempfile.mkdtemp(), "mem"))
    self.memory.add_document(Document(path="task/rates.xlsx", kind="xlsx", size=1, title="Rates"))
    for name in ("C01", "C02"):
      self.memory.add_record(WorkItem(item_id=name, kind="circuit"))
    self.add(kind="plan", text="record the rules, size by script, build from records")
    self.add(text="record requirements", serves=["C01", "C02"], steps=["search", "record"], inputs=["task files"],
             outputs=["requirements"], criteria=["every hard rule recorded"])
    self.add(text="draft C01", serves=["C01", "study.xlsx/Items"], steps=["run size.py"],
             inputs=["requirements", "task/rates.xlsx"], outputs=["sizes"], criteria=["each size passes the rules"])
    self.add(text="build", serves=["Register", "report.md#Costs", "notes.txt", "final message"],
             steps=["run build.py", "check"], inputs=["sizes", "requirements"], outputs=["the workbook"],
             criteria=["check passes"])
    self.add(text="draft C02", serves=["C02"], steps=["run size.py"], inputs=["requirements"], outputs=["C02 size"],
             criteria=["sized"])

  def add(self, **fields):
    """An item of pass 1, with a small cap unless given."""
    if fields.get("kind") != "plan":
      fields = {"pass_name": "draft", "cap": 5, **fields}
    return self.memory.plan(PlanChange("add", fields=fields))

  def problems(self) -> list[str]:
    return check_plan(self.memory, spec()).problems


class PlanCheckTest(unittest.TestCase):

  def test_the_parts_of_a_deliverable(self):
    self.assertEqual(deliverable_parts(spec()), ["study.xlsx/Items", "study.xlsx/Register", "report.md#Costs",
                                                 "notes.txt", "final message"])

  def test_a_good_plan_passes(self):
    self.assertEqual(Plan().problems(), [])

  def test_no_approach(self):
    plan = Plan()
    plan.memory.conn.execute("DELETE FROM plan_items WHERE kind = 'plan'")
    self.assertIn("no approach recorded", " ".join(plan.problems()))

  def test_a_part_or_a_work_item_no_item_serves(self):
    plan = Plan()
    plan.memory.plan(PlanChange("update", "plan-4", {"serves": ["Register"]}))
    plan.memory.add_record(WorkItem(item_id="C03"))
    problems = " ".join(plan.problems())
    self.assertIn("report.md#Costs, notes.txt, final message", problems)
    self.assertIn("no item serves these work items: C03", problems)

  def test_an_item_without_steps_or_criteria(self):
    plan = Plan()
    plan.add(text="vague", serves=["C01"], inputs=["requirements"])
    problems = " ".join(plan.problems())
    self.assertIn("plan-6 has no steps", problems)
    self.assertIn("plan-6 has no acceptance criteria", problems)

  def test_an_input_nothing_produces(self):
    plan = Plan()
    plan.memory.plan(PlanChange("update", "plan-4", {"inputs": ["sizes", "cable prices"]}))
    self.assertIn("plan-4 needs 'cable prices'", " ".join(plan.problems()))

  def test_an_input_produced_only_later_fails_unless_depended_on(self):
    plan = Plan()
    plan.memory.plan(PlanChange("update", "plan-3", {"priority": 10}))    # sizing now runs before the requirements
    self.assertIn("plan-3 needs 'requirements'", " ".join(plan.problems()))
    plan.memory.plan(PlanChange("update", "plan-3", {"depends_on": ["plan-2"]}))
    self.assertNotIn("plan-3 needs 'requirements'", " ".join(plan.problems()))

  def test_with_a_register_requirements_are_recorded_by_group(self):
    plan = Plan()
    with_register = spec()
    with_register.outputs[0].register = RegisterSpec(file="/t/output/study.xlsx", sheet="Register",
                                                     columns=["req_id", "document", "clause"])
    with_register.outputs[0].sheets[0].header = ["item_id", "cost_usd"]   # the deliverable prices something
    problems = " ".join(check_plan(plan.memory, with_register).problems)
    for group in ("design criteria", "project documents", "methods", "cost basis", "governance"):
      self.assertIn(f"covers {group}", problems)
    for n, group in enumerate(("design criteria", "project documents", "methods", "cost basis", "governance")):
      plan.add(text=f"record {group}", serves=["C01"], steps=["search", "record"], inputs=["task files"],
               outputs=[f"requirements: {group}"], criteria=["recorded"], priority=50 - n)
    self.assertNotIn("no requirement-recording item", " ".join(check_plan(plan.memory, with_register).problems))

  def test_with_a_register_a_resolve_citations_item_comes_after_the_recording_items(self):
    plan = Plan()
    with_register = spec()
    with_register.outputs[0].register = RegisterSpec(file="/t/output/study.xlsx", sheet="Register", columns=["req_id"])
    self.assertIn("add a \"resolve citations\" item", " ".join(check_plan(plan.memory, with_register).problems))
    resolver = dict(text="resolve citations", serves=["C01"], steps=["record the cited clauses check lists"],
                    inputs=["requirements"], outputs=["cited requirements"],
                    criteria=["check shows no cited clause left unrecorded"])
    plan.add(priority=99, **resolver)                     # before the recording item: not good enough
    self.assertIn("add a \"resolve citations\" item", " ".join(check_plan(plan.memory, with_register).problems))
    plan.memory.plan(PlanChange("update", "plan-6", {"depends_on": ["plan-2"]}))
    self.assertNotIn("resolve citations", " ".join(check_plan(plan.memory, with_register).problems))

  def test_the_ordering_problem_says_how_to_fix_it(self):
    plan = Plan()
    plan.memory.plan(PlanChange("update", "plan-3", {"priority": 10, "inputs": ["task/rates.xlsx"]}))
    self.assertIn("give the item that records them a higher priority, or add it to plan-3's depends_on",
                  " ".join(plan.problems()))

  def test_pass_1_drafts_every_work_item_with_an_item_serving_it_alone(self):
    plan = Plan()
    plan.memory.plan(PlanChange("update", "plan-5", {"serves": ["C01", "C02"]}))   # one item for both: no draft of C02
    self.assertIn("pass 1 drafts every work item: add one item per work item", " ".join(plan.problems()))
    self.assertIn("for: C02", " ".join(plan.problems()))

  def test_every_pass_1_item_needs_a_cap_within_the_item_cap(self):
    plan = Plan()
    plan.memory.plan(PlanChange("update", "plan-3", {"cap": 0}))
    plan.memory.plan(PlanChange("update", "plan-4", {"cap": 20}))
    problems = " ".join(plan.problems())
    self.assertIn("plan-3 needs a cap: its calls at most, from 1 to 15", problems)
    self.assertIn("plan-4 needs a cap", problems)

  def test_the_caps_add_up_to_no_more_than_pass_1s_ceiling(self):
    plan = Plan()                                                        # four items of 5 calls: 20
    self.assertEqual(check_plan(plan.memory, spec(), pass1_calls=20).problems, [])
    self.assertIn("pass 1's caps add up to 20 calls, over its ceiling of about 19 calls",
                  " ".join(check_plan(plan.memory, spec(), pass1_calls=19).problems))

  def test_items_proposed_later_are_not_held_to_pass_1s_rules(self):
    plan = Plan()
    plan.memory.plan(PlanChange("add", fields={"text": "refine C01", "serves": ["C01"], "steps": ["s"],
                                               "inputs": ["requirements"], "criteria": ["c"]}))
    self.assertEqual(plan.problems(), [])

  def test_design_before_requirements(self):
    plan = Plan()
    plan.memory.plan(PlanChange("update", "plan-2", {"outputs": ["rules list"]}))
    self.assertIn("no item records the requirements", " ".join(plan.problems()))


if __name__ == "__main__":
  unittest.main()
