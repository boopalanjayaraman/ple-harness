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

"""The v6 loop, offline with the test model on a synthetic task: plan step (checked by code, sent back once), work
one plan item at a time, review in a fresh context, fix rounds up to the cap with the best version handed in, and
every way out (review passed, a cap, the call limit, an error) ending with the run log's end, the memory copy, and a
final message."""

import asyncio
import json
import os
import tempfile
import unittest
from unittest import mock

import openpyxl

from v6 import harness
from v6.memory.memory import Memory
from v6.runlog import reader
from v6.tests.local_session import LocalSession


def call(phase: str, *tools: tuple[str, dict]) -> dict:
  return {"phase": phase, "tool_calls": [{"name": n, "arguments": a} for n, a in tools]}


def answer(phase: str, text: str = "done") -> dict:
  return {"phase": phase, "text": text}


class Task:
  """A synthetic task folder (a brief and an output folder), a stand-in session, and the settings pointing every
  folder into a temporary place. The script is made from the task's own paths."""

  def __init__(self, max_calls: int = 60):
    self.base = tempfile.mkdtemp()
    self.root = os.path.join(self.base, "task")
    self.report = os.path.join(self.root, "output", "report.md")
    os.makedirs(os.path.join(self.root, "output"))
    with open(os.path.join(self.root, "brief.md"), "w") as f:
      f.write("# Brief\nWrite output/report.md with a Summary section.\n")
    self.switch = os.path.join(self.base, "switch.json")
    open(self.switch, "w").close()
    self.script_path = os.path.join(self.base, "script.json")
    self.env = {"MODEL_NAME": "test-model", "V6_MODEL": "replay", "V6_REPLAY_FILE": self.script_path,
                "V6_MAX_CALLS": str(max_calls),
                "V6_MEMORY_DIR": os.path.join(self.base, "agent_mem"),
                "V6_TASK_MEM_DIR": os.path.join(self.base, "agent_work"), "V6_LOG_DIR": os.path.join(self.base, "logs")}

  def run(self, script: list[dict], session=None) -> tuple[str, object]:
    with open(self.script_path, "w") as f:
      json.dump(script, f)
    session = session or LocalSession("Write output/report.md with a Summary section.", self.root, 6 * 3600)
    with mock.patch.dict(os.environ, self.env), mock.patch.object(harness, "CONTENT_SWITCH", self.switch):
      message = asyncio.run(harness.solve(session))
    logs = os.path.join(self.base, "logs")
    path = next(os.path.join(logs, n) for n in os.listdir(logs) if n.endswith(".runlog.jsonl"))
    return message, reader.read_log(path)

  def memory(self) -> Memory:
    return Memory.open(self.env["V6_MEMORY_DIR"])

  def copied(self) -> list[str]:
    """The memory files copied next to the run log (the counts log models.jsonl and the run log itself left out)."""
    names = os.listdir(os.path.join(self.base, "logs"))
    return sorted(n.split(".", 1)[1] for n in names if ".runlog." not in n and n != "models.jsonl")

  # ---------------------------------------------------------------- script parts
  def good_plan(self) -> list[dict]:
    """A plan step that passes the check: the deliverable, the approach, a requirements item, a report item."""
    return [
        call("plan", ("record", {"kind": "deliverable", "fields": {"name": self.report, "format": "md",
                                                                  "expected": {"sections": ["Summary"]}}}),
             ("plan", {"action": "add", "fields": {"kind": "plan", "text": "record the rule, then write the report"}}),
             ("plan", {"action": "add", "fields": {"text": "record the requirements", "serves": ["report.md#Summary"],
                                                   "steps": ["search the brief", "record"], "outputs": ["requirements"],
                                                   "criteria": ["the Summary rule is recorded"]}}),
             ("plan", {"action": "add", "fields": {"text": "write the report", "serves": ["Summary"],
                                                   "steps": ["write output/report.md", "check"],
                                                   "inputs": ["requirements"], "outputs": ["output/report.md"],
                                                   "criteria": ["check passes"]}})),
        answer("plan", "plan complete")]

  def work_to_finish(self) -> list[dict]:
    """Precedence, requirements, then the report written, checked and finished."""
    return [
        call("work", ("record", {"kind": "precedence_none", "fields": {"reason": "one brief only"}}),
             ("plan", {"action": "update", "id": "plan-1", "fields": {"status": "done"}})),
        call("work", ("plan", {"action": "update", "id": "plan-3", "fields": {"status": "done", "note": "rule noted"}})),
        call("work", ("write", {"path": self.report, "content": "# Report\n## Summary\nDone.\n"}), ("check", {})),
        call("work", ("finish", {"final_message": "Report written."}))]


class LoopTest(unittest.TestCase):

  def test_plan_work_review_and_hand_in(self):
    task = Task()
    message, contents = task.run(task.good_plan() + task.work_to_finish() + [answer("review", "no problems")])
    self.assertEqual(message, "Report written.")
    self.assertEqual(contents.end.outcome, "finished")
    self.assertEqual([c.role for c in contents.calls], ["plan", "plan", "work", "work", "work", "work", "review"])
    self.assertTrue(os.path.exists(task.report))
    statuses = {i.item_id: i.status for i in task.memory().plan_items()}
    self.assertEqual((statuses["plan-1"], statuses["plan-2"], statuses["plan-3"]), ("done", "done", "done"))
    self.assertEqual(task.copied(), ["memory.db", "state.json", "summary.md", "work"])

  def test_a_plan_that_fails_the_check_is_sent_back_once(self):
    task = Task()
    plan = task.good_plan()
    approach = plan[0]["tool_calls"].pop(1)          # the approach left out of the first try
    script = plan + [call("plan", approach), answer("plan", "fixed")] + task.work_to_finish() + [answer("review")]
    _, contents = task.run(script)
    first_work = next(c for c in contents.calls if c.role == "work")
    sent = json.dumps(reader.rebuild_request(contents, contents.calls[2].call_id))
    self.assertIn("The plan check found these problems", sent)
    self.assertIn("no approach recorded", sent)
    self.assertEqual(contents.calls.index(first_work), 4)   # two plan calls, the send-back's two, then work

  def test_each_work_item_gets_only_its_own_brief_and_steps(self):
    task = Task()
    _, contents = task.run(task.good_plan() + task.work_to_finish() + [answer("review")])
    work = [c for c in contents.calls if c.role == "work"]
    second = reader.rebuild_request(contents, work[1].call_id)
    conversation = json.dumps(second[2:-1])            # after the fixed opening, before state and summary
    self.assertTrue(conversation.startswith('[{"role": "user", "content": "# Work: plan-3'))
    self.assertNotIn("# Work: plan-1", conversation)
    self.assertNotIn("one brief only", conversation)    # the first item's tool call is not carried over
    review = json.dumps(reader.rebuild_request(contents, contents.calls[-1].call_id))
    self.assertIn("# Review, round 0", review)
    self.assertNotIn("# Work: plan-4", review)          # the review gets no working conversation

  def test_a_review_problem_becomes_a_fix_round(self):
    task = Task()
    fix = {"text": "add a Costs line", "serves": ["Summary"], "steps": ["write"], "criteria": ["Costs present"]}
    script = (task.good_plan() + task.work_to_finish()
              + [call("review", ("plan", {"action": "add", "fields": fix})), answer("review", "one problem"),
                 call("fix", ("write", {"path": task.report, "content": "# Report\n## Summary\nDone. Costs.\n"}),
                      ("plan", {"action": "update", "id": "plan-5", "fields": {"status": "done"}})),
                 answer("review", "no problems")])
    _, contents = task.run(script)
    self.assertEqual(contents.end.outcome, "finished")
    item = task.memory().plan_item("plan-5")
    self.assertEqual((item.kind, item.priority, item.round, item.status), ("fix", 500, 1, "done"))
    self.assertEqual([c.role for c in contents.calls][-3:], ["review", "fix", "review"])

  def test_when_the_work_budget_runs_out_the_best_version_is_handed_in(self):
    task = Task(max_calls=19)   # round 2 would start at call 11, when only 19 - 8 (one review's calls) are left
    fix = {"text": "rewrite", "serves": ["Summary"], "steps": ["write"], "criteria": ["better"]}
    script = (task.good_plan() + task.work_to_finish()
              + [call("review", ("plan", {"action": "add", "fields": fix})), answer("review"),
                 call("fix", ("write", {"path": task.report, "content": "# Report\nnothing here now\n"}),
                      ("plan", {"action": "update", "id": "plan-5", "fields": {"status": "done"}})),
                 call("review", ("plan", {"action": "add", "fields": fix})), answer("review")])
    _, contents = task.run(script)
    self.assertEqual(contents.end.outcome, "work budget used")
    with open(task.report) as f:
      self.assertIn("## Summary", f.read())            # round 0's version, with no failed checks, is handed in
    self.assertEqual(task.memory().plan_item("plan-4").status, "done")   # finish ended it, not a cap

  def test_finish_is_refused_until_the_deliverable_is_built_and_checked(self):
    task = Task()
    script = task.good_plan() + [call("work", ("finish", {"final_message": "too early"}))] + task.work_to_finish()
    script += [answer("review")]
    message, contents = task.run(script)
    refused = [t for t in contents.tools if t.tool == "finish" and t.outcome == "error"]
    self.assertEqual(len(refused), 1)
    self.assertEqual(message, "Report written.")

  def test_the_call_limit_ends_the_run_the_same_way_with_the_scaffold_handed_in(self):
    task = Task(max_calls=3)
    message, contents = task.run(task.good_plan() + [call("work", ("search", {"words": "brief"}))] * 5)
    self.assertEqual(contents.end.outcome, "call limit")
    self.assertEqual(contents.end.calls, 3)   # no last chance: the scaffold built the report once the plan passed
    with open(task.report) as f:
      self.assertIn("## Summary", f.read())
    self.assertIn("call limit", message)

  def test_with_no_deliverable_the_call_limit_gives_a_last_chance(self):
    task = Task(max_calls=3)
    message, contents = task.run([answer("plan")] + [call("work", ("search", {"words": "brief"}))] * 5)
    self.assertEqual(contents.end.outcome, "call limit")
    self.assertEqual(contents.end.calls, 4)   # plan, send-back, one work call, then the last chance
    self.assertIn("call limit", message)
    self.assertEqual(task.copied(), ["memory.db", "state.json", "summary.md", "work"])

  def test_an_error_still_ends_the_run_and_returns_a_message(self):
    class Broken(LocalSession):
      async def exec(self, command, timeout_sec=120):
        raise ConnectionError("the task container went away")
    task = Task()
    message, contents = task.run([], Broken("x", task.root, 6 * 3600))
    self.assertTrue(contents.end.outcome.startswith("error: ConnectionError"))
    self.assertIn("error", message)
    # The container is gone, so its working folder cannot be copied; memory's copy still is (each end step alone).
    self.assertEqual(task.copied(), ["memory.db", "state.json", "summary.md"])

  def test_no_requirement_after_eight_work_calls_raises_the_requirements_item(self):
    task = Task()
    script = task.good_plan() + [call("work", ("search", {"words": "brief"}))] * 8 + [
        call("work", ("plan", {"action": "update", "id": "plan-3", "fields": {"status": "done"}}))]
    rest = task.work_to_finish()
    _, contents = task.run(script + [rest[0]] + rest[2:] + [answer("review")])
    memory = task.memory()
    self.assertEqual(memory.plan_item("plan-3").priority, 900)
    work = [c for c in contents.calls if c.role == "work"]
    ninth = json.dumps(reader.rebuild_request(contents, work[8].call_id)[2])
    self.assertIn("# Work: plan-3", ninth)                      # the requirements item runs next
    with open(os.path.join(task.env["V6_MEMORY_DIR"], "messages.jsonl")) as f:
      self.assertIn("No requirement is recorded after 8 work calls", f.read())
    self.assertEqual(memory.plan_item("plan-1").status, "done")   # set back to pending, then finished after
    self.assertEqual(contents.end.outcome, "finished")

  def test_the_opening_lists_the_task_containers_python_packages(self):
    task = Task()
    _, contents = task.run([answer("plan")])
    task_message = reader.rebuild_request(contents, contents.calls[0].call_id)[1]["content"]
    self.assertIn("# Python packages in the task's container\nPython 3.", task_message)

  def test_the_plan_call_is_given_what_it_needs(self):
    task = Task()
    with open(os.path.join(task.root, "spec.md"), "w") as f:
      f.write("# Spec\n## Cover\nAt least 30 in.\n## Depth\nAt most 8 ft.\n")
    os.makedirs(os.path.join(task.root, "templates"))
    book = openpyxl.Workbook()
    book.active.title = "Items"
    book.active.append(["item_id", "cost"])
    book.save(os.path.join(task.root, "templates", "study_TEMPLATE.xlsx"))
    _, contents = task.run([answer("plan")])
    request = reader.rebuild_request(contents, contents.calls[0].call_id)
    system, task_message, brief = (str(m["content"]) for m in request[:3])
    self.assertIn("You are in the plan step", system)
    self.assertIn("Record fields", system)
    self.assertTrue(task_message.startswith("# The task's instruction, word for word\nWrite output/report.md"))
    self.assertIn("headings: Cover · Depth", task_message)
    self.assertIn("item_id, cost", brief)
    self.assertIn("is the task's instruction", brief)

  def test_each_step_kind_has_its_own_instructions_and_a_work_brief_says_where_it_stands(self):
    task = Task()
    _, contents = task.run(task.good_plan() + task.work_to_finish() + [answer("review")])
    systems = {c.role: str(reader.rebuild_request(contents, c.call_id)[0]["content"]) for c in contents.calls}
    self.assertIn("You are in the plan step", systems["plan"])
    self.assertIn("You are working on one plan item", systems["work"])
    self.assertIn("You are reviewing the output", systems["review"])
    self.assertIn("Check each register row against its source", systems["review"])
    work = [c for c in contents.calls if c.role == "work"]
    second = str(reader.rebuild_request(contents, work[1].call_id)[2]["content"])
    self.assertIn("# Work: plan-3 (work), item 2 of 3", second)
    self.assertIn("[x] plan-1 (done)", second)
    self.assertIn("[>] plan-3 (in progress)", second)
    self.assertEqual((work[1].step_kind, work[1].plan_item, work[1].round), ("work", "plan-3", 0))

  def test_the_plan_is_written_to_the_run_log(self):
    task = Task()
    _, contents = task.run(task.good_plan() + task.work_to_finish() + [answer("review")])
    self.assertEqual([p.event for p in contents.plans], ["plan step", "round 0", "run end"])
    first = contents.plans[0]
    self.assertTrue(first.check_passed)
    self.assertEqual(first.approach, "record the rule, then write the report")
    self.assertEqual([i["item_id"] for i in first.items], ["plan-1", "plan-3", "plan-4"])
    self.assertEqual(contents.plans[-1].counts, {"work done": 3, "plan done": 1})

  def test_in_a_submission_the_plan_record_holds_counts_only_and_nothing_is_copied(self):
    task = Task()
    os.remove(task.switch)
    _, contents = task.run(task.good_plan() + task.work_to_finish() + [answer("review")])
    self.assertTrue(contents.plans)
    self.assertTrue(all(p.items == [] and p.approach == "" and p.problems == [] for p in contents.plans))
    self.assertEqual(contents.plans[-1].counts, {"work done": 3, "plan done": 1})
    self.assertEqual(task.copied(), [])

  def test_the_scripts_folder_is_copied_next_to_the_log(self):
    task = Task()
    task.run(task.good_plan() + task.work_to_finish() + [answer("review")])
    logs = os.path.join(task.base, "logs")
    work = os.path.join(logs, next(n for n in os.listdir(logs) if n.endswith(".work")))
    self.assertTrue(os.path.isfile(os.path.join(work, "agent_mem.py")))            # the scripts' helper
    self.assertTrue(os.path.isfile(os.path.join(work, "versions", "round-0", "report.md")))   # a kept version

  def test_a_review_that_adds_nothing_does_not_end_the_run_while_items_are_left(self):
    task = Task()
    task.env["V6_RESERVE_SHARE"] = "0.97"     # the first pass of work stops at once: every item stays pending
    carried = [{**entry, "phase": "fix"} for entry in task.work_to_finish()]   # carried items run as fix stretches
    _, contents = task.run(task.good_plan() + [answer("review", "no problems")] + carried
                           + [answer("review", "no problems")])
    roles = [c.role for c in contents.calls]
    self.assertEqual(roles[:3], ["plan", "plan", "review"])
    self.assertIn("fix", roles[3:])                                # the pending items were worked in round 1
    carried = task.memory().plan_item("plan-3")
    self.assertEqual((carried.kind, carried.round, carried.status), ("fix", 1, "done"))
    self.assertEqual(contents.end.outcome, "finished")

  def test_a_task_one_folder_down_gets_its_output_there(self):
    # The working folder holds the task's files one level down (as on the VM): outputs go to that folder's output/.
    task = Task()
    inner = os.path.join(task.root, "job_folder")
    os.makedirs(os.path.join(inner, "output"))
    os.replace(os.path.join(task.root, "brief.md"), os.path.join(inner, "brief.md"))
    script = task.good_plan()
    script[0]["tool_calls"][0]["arguments"]["fields"]["name"] = "output/report.md"   # relative, as models write it
    script += [call("work", ("record", {"kind": "precedence_none", "fields": {"reason": "one brief"}}),
                    ("plan", {"action": "update", "id": "plan-1", "fields": {"status": "done"}})),
               call("work", ("plan", {"action": "update", "id": "plan-3", "fields": {"status": "done"}})),
               call("work", ("write", {"path": "output/report.md", "content": "Done.\n", "append": True}),
                    ("check", {})),
               call("work", ("finish", {}))]
    _, contents = task.run(script + [answer("review")])
    with open(os.path.join(inner, "output", "report.md")) as f:
      self.assertIn("## Summary\nDone.", f.read())                     # the scaffold's file, then the write
    self.assertFalse(os.path.exists(os.path.join(task.root, "output", "report.md")))
    self.assertEqual(task.memory().deliverables()[0].name, os.path.join(inner, "output", "report.md"))
    self.assertEqual(contents.end.outcome, "finished")

  def test_the_register_is_written_by_code_when_a_requirement_is_recorded(self):
    task = Task()
    columns = ["req_id", "document", "clause", "requirement", "value", "applies_to"]
    register = os.path.join(task.root, "output", "register.xlsx")
    script = [call("plan", ("record", {"kind": "deliverable", "fields": {
                  "name": "output/register.xlsx", "format": "xlsx",
                  "expected": {"register": {"sheet": "Register", "columns": columns}}}})), answer("plan"),
              call("work", ("record", {"kind": "requirement", "fields": {
                  "rule": "write the report", "quote": "Write output/report.md", "document": "Brief",
                  "source": {"document": "brief.md", "page": "p1", "clause": "1"}}}),
                   ("record", {"kind": "precedence_none", "fields": {"reason": "one brief"}}),
                   ("plan", {"action": "update", "id": "plan-1", "fields": {"status": "done"}}))]
    session = LocalSession("Write output/report.md with a Summary section.", task.root, 6 * 3600)
    task.run(script, session)
    rows = list(openpyxl.load_workbook(register)["Register"].iter_rows(values_only=True))
    self.assertEqual(rows, [tuple(columns), ("req-1", "Brief", "1", "Write output/report.md", None, None)])
    self.assertTrue(any(log.startswith("register: 1 rows written") for log in session.logs))
    self.assertTrue(any(log.startswith("hand-in register: 1 rows") for log in session.logs))

  def test_cited_names_are_resolved_by_one_model_call_after_a_work_call(self):
    task = Task()
    script = [answer("plan"),
              call("work", ("record", {"kind": "requirement", "fields": {
                  "rule": "write the report", "quote": "Write output/report.md", "document": "Brief",
                  "source": {"document": "brief.md", "page": "p1", "clause": "1"},
                  "cites": [{"document": "THE BRIEF", "clause": "2"}, {"document": "Code Z", "clause": "1.1"}]}})),
              {"phase": "resolve", "text": '[{"name": "THE BRIEF", "file": "brief.md", "reason": "same document"}, '
                                           '{"name": "Code Z", "file": "not provided", "reason": "no such file"}]'}]
    session = LocalSession("Write output/report.md with a Summary section.", task.root, 6 * 3600)
    _, contents = task.run(script, session)
    self.assertIn("resolve", [c.step_kind for c in contents.calls])
    references = {r[0]: (r[1], r[2]) for r in task.memory().conn.execute(
        "SELECT json_extract(fields, '$.name'), json_extract(fields, '$.document'), json_extract(fields, '$.status') "
        "FROM records WHERE kind = 'reference'")}
    self.assertEqual(references, {"THE BRIEF": ("brief.md", "provided"), "Code Z": ("", "not provided")})
    self.assertIn("cited names resolved: 1 to task files, 1 not provided", session.logs)

  def test_an_item_blocked_in_two_rounds_is_not_carried_again(self):
    task = Task()
    _, contents = task.run(task.good_plan())            # no work scripted: every item is blocked after its nudges
    items = {i.item_id: i for i in task.memory().plan_items()}
    self.assertEqual((items["plan-1"].status, items["plan-1"].carried, items["plan-1"].round), ("blocked", 1, 1))
    self.assertEqual(max(c.round for c in contents.calls), 1)   # no third round
    self.assertEqual(contents.end.outcome, "work left after review")

  def test_the_first_plan_item_is_settling_precedence(self):
    task = Task()
    task.run([answer("plan")])
    first = task.memory().plan_items()[0]
    self.assertTrue(first.text.startswith("Settle document precedence"))
    self.assertEqual((first.outputs, bool(first.steps), bool(first.criteria)), (["precedence"], True, True))


if __name__ == "__main__":
  unittest.main()
