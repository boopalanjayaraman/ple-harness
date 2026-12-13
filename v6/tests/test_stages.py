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

"""The stages with V6_PLAN2 on (Stage prompts (draft), Dec 13): each prompt word for word with the "Each turn" blocks,
each stage's tools, solve's reference in its description, submit_review, solve as the only way to calculate, the
done rule (an item must change what it writes), the backstop, and a whole run: plan, I0 by the precedence prompt,
work, review, fix, the same gap again (an open item), and final assembly ending with finish."""

import asyncio
import copy
import json
import tempfile
import unittest

from v6.entities import LoopSettings
from v6.instructions import instructions
from v6.loop.review2_shape import parse_review
from v6.memory.memory import Memory
from v6.prompts.solve_reference import ESTIMATE_REFERENCE, SOLVE_REFERENCE
from v6.prompts.stage_shared import ENGINEERING_RULES, ROLE
from v6.runlog import reader
from v6.tests.test_harness import Task, answer, call
from v6.tools.layer import STAGE_TOOLS, ToolLayer

WORK_TURN = """# Each turn
1. Think: which done_when you are working toward, and the one action that moves it forward.
2. Act: one tool call, or a few that don't depend on each other.
3. Check the result: did it do what you expected? If not, change the approach; don't repeat the same call.
Repeat until every done_when is confirmed."""

GAP = {"id": "G1", "where": "report.md > Summary", "kind": "report", "work_item": "W01", "problem": "no basis stated",
       "evidence": "report.md line 2", "fix": "the Summary states the basis"}

PLAN = {"approach": "Write the summary for W01 from the brief.", "work_items": [{"id": "W01", "name": "the summary"}],
        "deliverables": [{"path": "output/report.md", "format": "md", "parts": ["report.md > Summary"]}],
        "items": [{"id": "I1", "title": "Write the summary", "work_item": "W01", "priority": 2, "depends_on": [],
                   "applies": [], "steps": [{"tool": "write", "does": "the Summary"}],
                   "writes": ["report.md > Summary"], "done_when": ["report.md has a Summary section"]}],
        "open_points": []}


class PromptsTest(unittest.TestCase):

  def test_work_has_the_role_the_rules_and_each_turn_after_how_to_work(self):
    text = instructions("work2", "/tmp/agent_work")
    self.assertTrue(text.startswith(ROLE))
    self.assertIn(ENGINEERING_RULES, text)
    self.assertIn("8. If you find work the plan doesn't have", text)
    self.assertIn("rerun after each change.", text)
    self.assertIn("in /tmp/agent_work/scripts and", text)
    before, after = text.split(WORK_TURN)
    self.assertIn("# How to work", before)
    self.assertTrue(after.startswith("\n\n# Tools in this step"))

  def test_review_has_the_adapted_turn_before_its_rules(self):
    text = instructions("review2", "/tmp/agent_work")
    self.assertTrue(text.startswith("You are the checking engineer."))
    self.assertIn("1. Think: which check you are working on", text)
    self.assertLess(text.index("# What to check"), text.index("# Each turn"))
    self.assertLess(text.index("# Each turn"), text.index("# Rules"))

  def test_no_placeholder_is_left_in_any_stage(self):
    for kind in ("work2", "fix2", "review2", "final2", "replan2", "precedence2"):
      text = instructions(kind, "/tmp/agent_work")
      for placeholder in ("{ROLE}", "{ENGINEERING RULES}", "{scripts}"):
        self.assertNotIn(placeholder, text, kind)


class DecidedTest(unittest.TestCase):
  """Boopalan's decisions of Dec 13 on the stage prompts' findings."""

  def test_the_plan_prompt_plans_no_finish_and_names_solve_and_run(self):
    text = instructions("plan2", "/tmp/w")
    self.assertNotIn("finish  hand in", text)
    self.assertIn("Final assembly hands in; don't plan finish.", text)
    self.assertIn("solve   every calculation and price", text)
    self.assertIn("run     files only (read inputs, build the deliverable)", text)
    self.assertIn("Code writes the register and the findings list from records", text)

  def test_the_engineering_rules_let_the_instruction_win_and_mark_provisional_values(self):
    self.assertTrue(ENGINEERING_RULES.startswith("# Engineering rules\nWhere the task instruction says otherwise, "
                                                 "follow the instruction.\n1."))
    self.assertIn("A value the task allows as provisional is marked as such", ENGINEERING_RULES)

  def test_one_build_script_and_rule_4_of_the_plan(self):
    self.assertIn("The deliverable has one build script, /tmp/w/scripts/build.py. Each item adds its part to it and "
                  "reruns it.", instructions("work2", "/tmp/w"))
    self.assertIn("The findings item compares the recorded facts and records the findings; code writes the findings "
                  "list.", instructions("plan2", "/tmp/w"))

  def test_the_review_recomputes_without_saving(self):
    layer = ToolLayer(session=None, memory=Memory.open(tempfile.mkdtemp()), workspace=tempfile.mkdtemp(),
                      task_root="/t", output_paths=["/t/o"], settings=LoopSettings(compute=True, plan2=True))
    layer.set_stretch("review2", 0)
    result = asyncio.run(layer.call("solve", {"purpose": "recompute", "script": 'RESULT["x"] = Q(2, "m") * 3'}, 1, "c"))
    self.assertIn("x = 6", result.preview)
    self.assertIn("nothing recorded", result.preview)
    self.assertEqual(layer.ctx.memory.conn.execute("SELECT COUNT(*) FROM records").fetchone()[0], 0)

  def test_record_query_and_plan_describe_themselves_in_the_stages(self):
    layer = ToolLayer(session=None, memory=Memory.open(tempfile.mkdtemp()), workspace=tempfile.mkdtemp(),
                      task_root="/t", output_paths=["/t/o"], settings=LoopSettings(compute=True))
    specs = {s.name: s for s in layer.stage_tools("work2")}
    self.assertIn("- finding: conflict (what is wrong, with the values), correction (what it should be)",
                  specs["record"].description)
    self.assertNotIn("calculation", specs["record"].fields["kind"][1])
    self.assertIn("Memory database", specs["query"].description)
    for column in ("pass_name", "cap", "calls_used", "round"):
      self.assertNotIn(column, specs["query"].description.split("plan_items(")[1].split("- errors")[0])
    self.assertNotIn("cap", specs["plan"].fields["fields"][1])

  def test_briefs_list_requirements_compactly_and_documents_by_file_name(self):
    from v6.loop.stage_briefs import precedence2_brief, requirement_lines
    from v6.memory.entities import Document, Page, Requirement, Source
    memory = Memory.open(tempfile.mkdtemp())
    doc = memory.add_document(Document(path="criteria/Std_Rev3.pdf", kind="pdf", size=1, title="Standard"))
    memory.add_page(Page(document_id=doc, location="p2", heading="", text="Cover shall be not less than 36 inches."))
    memory.add_record(Requirement(rule="minimum cover", source=Source("criteria/Std_Rev3.pdf", "p2", "3.2"),
                                  quote="not less than 36 inches", document="Std Rev 3", value="36", unit="in",
                                  work_item="W01, W02"))
    self.assertIn("- req-1 [W01, W02] Std Rev 3 3.2: 36 in | minimum cover", requirement_lines(memory))
    self.assertIn("| file Std_Rev3.pdf |", precedence2_brief(memory, "the task"))


class SubmitPlanTest(unittest.TestCase):

  def test_deliverable_paths_are_stored_under_the_task_folder(self):
    layer = ToolLayer(session=None, memory=Memory.open(tempfile.mkdtemp()), workspace=tempfile.mkdtemp(),
                      task_root="/filesystem", output_paths=["/filesystem/task/output"],
                      task_folder="/filesystem/task", settings=LoopSettings(plan2=True))
    layer.set_stretch("plan2", 0)
    asyncio.run(layer.call("submit_plan", PLAN, 1, "c1"))
    self.assertEqual([d.name for d in layer.ctx.memory.deliverables()], ["/filesystem/task/output/report.md"])


class ToolsTest(unittest.TestCase):

  def layer(self, **settings) -> ToolLayer:
    return ToolLayer(session=None, memory=Memory.open(tempfile.mkdtemp()), workspace=tempfile.mkdtemp(),
                     task_root="/t", output_paths=["/t/o"], settings=LoopSettings(**settings))

  def test_each_stage_has_the_tools_its_prompt_lists(self):
    layer = self.layer(compute=True, estimate=True)
    names = {stage: [s.name for s in layer.stage_tools(stage)] for stage in STAGE_TOOLS}
    self.assertEqual(names["work2"], ["search", "read", "get", "list", "query", "record", "solve", "run", "write",
                                      "scaffold", "check", "plan"])
    self.assertEqual(names["review2"], ["search", "read", "get", "list", "query", "run", "solve", "check",
                                        "submit_review"])
    self.assertEqual(names["final2"], ["read", "run", "write", "check", "finish"])
    self.assertEqual(names["replan2"], ["plan", "search", "read"])
    self.assertEqual(names["precedence2"], ["search", "read", "record"])

  def test_solve_carries_its_reference_in_the_stages_only(self):
    layer = self.layer(compute=True, estimate=True)
    solve = next(s for s in layer.stage_tools("work2") if s.name == "solve")
    self.assertIn(SOLVE_REFERENCE, solve.description)
    self.assertIn(ESTIMATE_REFERENCE, solve.description)
    plain = next(s for s in layer.list_tools() if s.name == "solve")
    self.assertNotIn("blocks.solve_equations", plain.description)
    without = next(s for s in self.layer(compute=True).stage_tools("work2") if s.name == "solve")
    self.assertNotIn(ESTIMATE_REFERENCE, without.description)

  def test_a_stage_refuses_tools_it_doesnt_list(self):
    layer = self.layer(compute=True)
    layer.set_stretch("final2", 0)
    refused = asyncio.run(layer.call("plan", {"action": "add"}, 1, "c1"))
    self.assertIn("this step's tools are: read, run, write, check, finish", refused.preview)
    layer.set_stretch("work2", 0)
    refused = asyncio.run(layer.call("submit_review", {"verdict": "pass", "gaps": [], "checked": []}, 2, "c2"))
    self.assertIn("this step's tools are: search, read, get", refused.preview)   # a stage names its own tools
    layer.set_stretch("work", 0)
    refused = asyncio.run(layer.call("submit_review", {"verdict": "pass", "gaps": [], "checked": []}, 3, "c3"))
    self.assertIn("submit_review belongs to the review step", refused.preview)


class ReviewShapeTest(unittest.TestCase):

  def test_a_review_of_the_right_shape_is_read(self):
    review, problems = parse_review({"verdict": "gaps", "gaps": [GAP], "checked": ["1. every ask: answered"]})
    self.assertEqual(problems, [])
    self.assertEqual((review.verdict, review.gaps[0].fix), ("gaps", "the Summary states the basis"))

  def test_pass_only_with_no_gaps_and_kinds_from_the_list(self):
    self.assertIn('verdict "pass" only when the gaps list is empty',
                  "; ".join(parse_review({"verdict": "pass", "gaps": [GAP], "checked": []})[1]))
    bad = dict(GAP, kind="style", fix="")
    problems = "; ".join(parse_review({"verdict": "gaps", "gaps": [bad], "checked": []})[1])
    self.assertIn("kind must be one of", problems)
    self.assertIn("fix is empty", problems)


class SolveOnlyTest(unittest.TestCase):

  def test_a_calculation_is_refused_by_record_when_solve_is_the_only_way(self):
    layer = ToolLayer(session=None, memory=Memory.open(tempfile.mkdtemp()), workspace=tempfile.mkdtemp(),
                      task_root="/t", output_paths=["/t/o"], settings=LoopSettings(compute=True, plan2=True))
    layer.ctx.memory.solve_only = True
    layer.set_stretch("work2", 0)
    refused = asyncio.run(layer.call("record", {"kind": "calculation", "fields": {"name": "x", "result": "1"}}, 1, "c"))
    self.assertIn("calculations are recorded by solve only", refused.preview)


class RunTest(unittest.TestCase):

  def run_task(self, script: list[dict]) -> tuple[str, object, Task]:
    task = Task()
    task.env.update(V6_PLAN2="1")
    message, contents = task.run(script)
    return message, contents, task

  def test_a_whole_run_through_every_stage(self):
    write = ("write", {"path": "output/report.md", "content": "# Summary\nThe summary.\n"})
    rewrite = ("write", {"path": "output/report.md", "content": "# Summary\nThe summary, on the brief's basis.\n"})
    done = ("plan", {"action": "update", "id": "I1", "fields": {"status": "done", "note": "produced: report.md; "
                                                                "checked: Summary present; open: none"}})
    script = [call("plan", ("submit_plan", PLAN)), answer("plan", "plan ready"),
              call("precedence", ("record", {"kind": "precedence_none", "fields": {"reason": "one brief only"}})),
              answer("precedence", "brief.md | unknown | - | one document"),
              call("work", done),                                     # refused: nothing it writes changed yet
              call("work", write), call("work", done),
              call("review", ("submit_review", {"verdict": "gaps", "gaps": [GAP], "checked": ["7: no basis"]})),
              call("fix", rewrite), call("fix", ("plan", {"action": "update", "id": "F1", "fields": {
                  "status": "done", "note": "produced: the basis line"}})),
              call("review", ("submit_review", {"verdict": "gaps", "gaps": [GAP], "checked": ["7: still"]})),
              call("final assembly", ("finish", {"final_message": "Handed in: report.md."}))]
    message, contents, task = self.run_task(script)
    # 1. The stages in order; finish called by the model in final assembly.
    roles = [c.role for c in contents.calls]
    self.assertEqual(roles, ["precedence", "precedence", "plan", "plan", "work", "work", "work", "review", "fix", "fix",
                             "review", "final assembly"])   # precedence before the plan (Dec 13)
    self.assertEqual(message, "Handed in: report.md.")
    # 2. The done rule: refused once, then done with the report.
    first_done = [t for t in contents.tools if t.tool == "plan"][0]
    self.assertEqual(first_done.inputs["id"], "I1")
    items = {i.item_id: i for i in task.memory().plan_items()}
    self.assertNotIn("I0", items)
    self.assertEqual((items["I1"].status, items["F1"].status), ("done", "done"))
    self.assertIn("checked: Summary present", items["I1"].note)
    self.assertIn("evidence: report.md line 2", items["F1"].gap)
    # 3. The gap that came back reached final assembly as an open item; the run says why the loop ended.
    final = json.dumps(reader.rebuild_request(contents, contents.calls[-1].call_id))
    self.assertIn("no basis stated (came back after its fix)", final)
    self.assertIn("gaps came back after their fixes", contents.end.outcome)
    # 4. Each stage got its prompt and only its tools; the work brief shows money, time and the follow-up line.
    work = contents.calls[4]
    self.assertEqual([t["function"]["name"] for t in contents.tool_lists[work.tools_id]][-1], "plan")
    sent = json.dumps(reader.rebuild_request(contents, work.call_id))
    self.assertIn("A review and fixes follow the work.", sent)
    self.assertIn("# The task's instruction, word for word", sent)      # work opens with the instruction (Dec 13)
    self.assertIn("Task files (1): path | title | standing", sent)      # ... then the compact file list
    self.assertIn("brief.md", sent)
    review = json.dumps(reader.rebuild_request(contents, contents.calls[7].call_id))
    self.assertIn("# The task's instruction, word for word", review)
    self.assertIn("# Money and time left", review)
    self.assertNotIn("state.json", sent)
    refused = json.dumps(reader.rebuild_request(contents, contents.calls[5].call_id))
    self.assertIn("not marked done: since I1 started, nothing it writes (report.md > summary) has changed", refused)

  def test_after_the_re_plan_an_item_still_waiting_on_a_blocked_one_starts_with_its_gaps(self):
    plan = copy.deepcopy(PLAN)
    plan["items"].append({"id": "I2", "title": "Write the appendix", "work_item": "W01", "priority": 2,
                          "depends_on": ["I1"], "applies": [], "steps": [{"tool": "write", "does": "the appendix"}],
                          "writes": ["report.md > Appendix"], "done_when": ["the appendix is written"]})
    plan["deliverables"][0]["parts"].append("report.md > Appendix")
    script = [call("plan", ("submit_plan", plan)), answer("plan", "plan ready"),
              call("work", ("plan", {"action": "update", "id": "I1", "fields": {"status": "blocked",
                                                                                "note": "no source for the summary"}})),
              answer("replan", "nothing to change"),                    # the re-plan leaves I2 waiting
              call("work", ("write", {"path": "output/report.md", "content": "# Appendix\nA.\n"})),
              call("work", ("plan", {"action": "update", "id": "I2", "fields": {"status": "done", "note": "produced"}})),
              call("review", ("submit_review", {"verdict": "pass", "gaps": [], "checked": ["all"]})),
              call("final assembly", ("finish", {"final_message": "done"}))]
    _, contents, task = self.run_task(script)
    roles = [c.role for c in contents.calls]
    self.assertIn("replan", roles)
    self.assertLess(roles.index("replan"), len(roles) - 1 - roles[::-1].index("work"))   # I2 worked after it
    work = [c for c in contents.calls if c.role == "work"][-1]
    brief = json.dumps(reader.rebuild_request(contents, work.call_id))
    self.assertIn("# Assumptions from blocked items", brief)
    self.assertIn("I1 (Write the summary): no source for the summary", brief)
    self.assertEqual(task.memory().plan_item("I2").status, "done")

  def test_the_backstop_asks_once_after_three_calls_without_progress(self):
    search = ("search", {"words": "brief"})
    script = [call("plan", ("submit_plan", PLAN)), answer("plan", "plan ready"),
              call("precedence", ("record", {"kind": "precedence_none", "fields": {"reason": "one brief"}})),
              answer("precedence", "done"),
              call("work", search), call("work", search), call("work", search), call("work", search),
              call("work", ("plan", {"action": "update", "id": "I1", "fields": {"status": "blocked",
                                                                                "note": "nothing to write from"}})),
              call("review", ("submit_review", {"verdict": "pass", "gaps": [], "checked": ["all"]})),
              call("final assembly", ("finish", {"final_message": "done"}))]
    _, contents, _ = self.run_task(script)
    work = [c for c in contents.calls if c.role == "work"]
    texts = [json.dumps(reader.rebuild_request(contents, c.call_id)) for c in work]
    self.assertEqual(["no progress in its last 3 calls" in t for t in texts], [False, False, False, True, True])
    self.assertIn("the review passed", contents.end.outcome)


if __name__ == "__main__":
  unittest.main()
