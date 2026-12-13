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

"""The v6 loop, offline with the test model on a synthetic task (PRD-13): the plan step (checked by code, sent back
once), pass 1 drafting to its ceiling, improvement rounds on the ranked gaps, final assembly with the code fallback,
and every way out ending with the run log's end, the memory copy, and a final message."""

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
from v6.runlog.writer import RUN_END_PREFIX
from v6.tests.local_session import LocalSession


def call(phase: str, *tools: tuple[str, dict]) -> dict:
  return {"phase": phase, "tool_calls": [{"name": n, "arguments": a} for n, a in tools]}


def answer(phase: str, text: str = "done") -> dict:
  return {"phase": phase, "text": text}


def item(text: str, **fields) -> tuple[str, dict]:
  return ("plan", {"action": "add", "fields": {"text": text, **fields}})


class Task:
  """A synthetic task folder (a brief and an output folder), a stand-in session, and the settings pointing every
  folder into a temporary place. The script is made from the task's own paths."""

  def __init__(self):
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
    """A plan step that passes the check: the deliverable, one work item, the approach, a requirements item, and the
    work item's draft, which writes the report."""
    return [
        call("plan", ("record", {"kind": "deliverable", "fields": {"name": self.report, "format": "md",
                                                                  "expected": {"sections": ["Summary"]}}}),
             ("record", {"kind": "work_item", "fields": {"item_id": "W01"}}),
             item("record the rule, then write the report", kind="plan"),
             item("record the requirements", steps=["search the brief", "record"], outputs=["requirements"],
                  criteria=["the Summary rule is recorded"], cap=3),
             item("draft W01: write the report", serves=["W01", "Summary"], steps=["write output/report.md", "check"],
                  inputs=["requirements"], outputs=["output/report.md"], criteria=["check passes"], cap=4)),
        answer("plan", "plan complete")]

  def work_to_finish(self) -> list[dict]:
    """Precedence, requirements, then the report written, checked and finished."""
    return [
        call("work", ("record", {"kind": "precedence_none", "fields": {"reason": "one brief only"}}),
             ("plan", {"action": "update", "id": "plan-1", "fields": {"status": "done"}})),
        call("work", ("plan", {"action": "update", "id": "plan-3", "fields": {"status": "done", "note": "rule noted"}})),
        call("work", ("write", {"path": self.report, "content": "# Report\n## Summary\nDone.\n"}), ("check", {})),
        call("work", ("finish", {"final_message": "Report written."}))]

  def final(self) -> list[dict]:
    return [call("final assembly", ("check", {}), ("finish", {"final_message": "Report written."}))]


class LoopTest(unittest.TestCase):

  def test_plan_draft_review_and_final_assembly(self):
    task = Task()
    message, contents = task.run(task.good_plan() + task.work_to_finish() + [answer("review", "no problems")]
                                 + task.final())
    self.assertEqual(message, "Report written.")
    self.assertEqual(contents.end.outcome, "no gaps left")
    # Pass 1's review, then the closing review (no gaps while money and time are left, D-72), then final assembly.
    self.assertEqual([c.role for c in contents.calls],
                     ["plan", "plan", "work", "work", "work", "work", "review", "review", "final assembly"])
    closing = str(reader.rebuild_request(contents, contents.calls[-2].call_id)[2]["content"])
    self.assertIn("Code finds no gaps it can measure, but money and time are left", closing)
    statuses = {i.item_id: i.status for i in task.memory().plan_items()}
    self.assertEqual((statuses["plan-1"], statuses["plan-2"], statuses["plan-3"], statuses["plan-4"]),
                     ("done", "done", "done", "done"))
    self.assertEqual(task.copied(), ["memory.db", "state.json", "summary.md", "work"])
    self.assertEqual([b.event for b in contents.budgets], ["budgets set", "pass 1 start", "pass 1 end",
                                                           "final assembly"])

  def test_every_call_shows_its_budget(self):
    task = Task()
    _, contents = task.run(task.good_plan() + task.work_to_finish() + [answer("review")] + task.final())
    work = [c for c in contents.calls if c.role == "work"]
    self.assertEqual((work[1].pass_name, work[1].plan_item, work[1].item_calls_left), ("draft", "plan-3", 3))
    self.assertEqual(contents.calls[-1].pass_name, "final assembly")
    self.assertGreater(work[1].minutes_left, 250)
    state = reader.rebuild_request(contents, work[1].call_id)[-1]["content"]
    self.assertIn('"pass": "draft"', state)
    self.assertIn('"calls_left": 3', state)
    self.assertIn('"minutes_left"', state)
    self.assertNotIn("max_calls", state)                          # no overall call cap (D-60)
    items = {i["item_id"]: i for i in contents.plans[0].items}
    self.assertEqual((items["plan-4"]["pass_name"], items["plan-4"]["cap"]), ("draft", 4))

  def test_a_plan_that_fails_the_check_is_sent_back_once(self):
    task = Task()
    plan = task.good_plan()
    approach = plan[0]["tool_calls"].pop(2)          # the approach left out of the first try
    script = plan + [call("plan", approach), answer("plan", "fixed")] + task.work_to_finish() + [answer("review")]
    _, contents = task.run(script + task.final())
    first_work = next(c for c in contents.calls if c.role == "work")
    sent = json.dumps(reader.rebuild_request(contents, contents.calls[2].call_id))
    self.assertIn("The plan check found these problems", sent)
    self.assertIn("no approach recorded", sent)
    self.assertEqual(contents.calls.index(first_work), 4)   # two plan calls, the send-back's two, then work

  def test_the_plan_step_is_told_pass_1_and_its_ceiling(self):
    task = Task()
    task.env.update(V6_USD_LIMIT="15", V6_PRICES="input=2,cached=0.2,output=10")
    _, contents = task.run([answer("plan")])
    brief = str(reader.rebuild_request(contents, contents.calls[0].call_id)[2]["content"])
    self.assertIn("Pass 1's ceiling is about 112 calls ($4.50)", brief)   # 30 % of $15, at $0.04 a call
    self.assertIn("One draft item per work item", brief)

  def test_each_work_item_gets_only_its_own_brief_and_steps(self):
    task = Task()
    _, contents = task.run(task.good_plan() + task.work_to_finish() + [answer("review")] + task.final())
    work = [c for c in contents.calls if c.role == "work"]
    second = reader.rebuild_request(contents, work[1].call_id)
    conversation = json.dumps(second[2:-1])            # after the fixed opening, before state and summary
    self.assertTrue(conversation.startswith('[{"role": "user", "content": "# Work: plan-3'))
    self.assertIn("Pass: draft; cap 3 calls, 3 left", conversation)
    self.assertNotIn("# Work: plan-1", conversation)
    self.assertNotIn("one brief only", conversation)    # the first item's tool call is not carried over
    review = json.dumps(reader.rebuild_request(contents, contents.calls[-3].call_id))
    self.assertIn("# Review, round 0", review)
    self.assertNotIn("# Work: plan-4", review)          # the review gets no working conversation

  def test_a_review_problem_becomes_an_item_of_the_next_round(self):
    task = Task()
    fix = {"text": "add a Costs line", "serves": ["Summary"], "steps": ["write"], "criteria": ["Costs present"],
           "gap": "report: the Summary names no cost"}
    script = (task.good_plan() + task.work_to_finish()
              + [call("review", ("plan", {"action": "add", "fields": fix})), answer("review", "one problem"),
                 call("fix", ("write", {"path": task.report, "content": "# Report\n## Summary\nDone. Costs.\n"}),
                      ("plan", {"action": "update", "id": "plan-5", "fields": {"status": "done"}})),
                 answer("review", "no problems")] + task.final())
    _, contents = task.run(script)
    self.assertEqual(contents.end.outcome, "no gaps left")
    item5 = task.memory().plan_item("plan-5")
    self.assertEqual((item5.kind, item5.pass_name, item5.cap, item5.status), ("fix", "round 1", 15, "done"))
    self.assertEqual([c.role for c in contents.calls][-5:], ["review", "fix", "review", "review", "final assembly"])
    rounds = [b for b in contents.budgets if b.event == "round start"]
    self.assertEqual(len(rounds), 1)
    self.assertEqual([(g["kind"], g["item_id"]) for g in rounds[0].gaps], [("report", "plan-5")])
    self.assertEqual(rounds[0].chosen, [{"item_id": "plan-5", "cap": 15, "gap": "report: the Summary names no cost"}])

  def test_rounds_end_after_two_without_progress_and_the_fallback_writes(self):
    task = Task()
    fix = {"text": "rewrite", "serves": ["Summary"], "steps": ["write"], "criteria": ["better"], "gap": "report: x"}
    script = (task.good_plan() + task.work_to_finish()
              + [call("review", ("plan", {"action": "add", "fields": fix})), answer("review"),
                 call("fix", ("write", {"path": task.report, "content": "# Report\nnothing here now\n"}),
                      ("plan", {"action": "update", "id": "plan-5", "fields": {"status": "done"}}))])
    _, contents = task.run(script)
    self.assertEqual(contents.end.outcome, "no progress")
    self.assertEqual(task.memory().plan_item("plan-5").status, "blocked")   # done refused: Summary was blank (D-57)
    with open(os.path.join(task.env["V6_MEMORY_DIR"], "messages.jsonl")) as f:
      self.assertIn("not marked done: these parts it serves are still blank: report.md#Summary", f.read())
    with open(task.report) as f:
      report = f.read()
    self.assertIn("## Summary\nDone.", report)                           # pass 1's version, handed back
    self.assertIn("## Run notes (written by code at hand-in)", report)    # the fallback's section
    self.assertEqual([b.event for b in contents.budgets][-2:], ["final assembly", "fallback"])
    self.assertEqual(sum(b.event == "round start" for b in contents.budgets), 2)

  def test_finish_is_refused_until_the_deliverable_is_built_and_checked(self):
    task = Task()
    script = task.good_plan() + [call("work", ("finish", {"final_message": "too early"}))] + task.work_to_finish()
    message, contents = task.run(script + [answer("review")] + task.final())
    refused = [t for t in contents.tools if t.tool == "finish" and t.outcome == "error"]
    self.assertEqual(len(refused), 1)
    self.assertEqual(message, "Report written.")

  def test_the_time_limit_stops_new_work_and_final_assembly_still_runs(self):
    task = Task()
    task.env["V6_WORK_STOP_SEC"] = "0"
    message, contents = task.run(task.good_plan() + task.final())
    self.assertEqual(contents.end.outcome, "time limit")
    self.assertEqual([c.role for c in contents.calls], ["final assembly"])
    self.assertEqual([b.event for b in contents.budgets][-1], "final assembly")

  def test_with_nothing_done_the_fallback_section_goes_in_the_final_message(self):
    task = Task()
    task.env["V6_WORK_STOP_SEC"] = "0"
    message, contents = task.run([])
    self.assertEqual([c.role for c in contents.calls], ["final assembly"] * 3)   # three answers without a tool
    # Code called finish (D-73) with the stretch's last words and the fallback's section.
    self.assertTrue(message.startswith("(test model: nothing scripted)\n\n## Run notes (written by code at hand-in)"))
    self.assertEqual(contents.budgets[-1].note, "section written to the final message; finish called by code; no "
                     "Markdown or text report: the section goes in the final message")

  def test_pass_1_stops_at_its_ceiling_and_the_overrun_drafts_only_undrafted_work_items(self):
    task = Task()
    task.env.update(V6_USD_LIMIT="100", V6_PRICES="input=1000,cached=0,output=0")   # $1 a scripted call
    def paid(entry):
      return {**entry, "usage": {"input": 1000}}
    search = paid(call("work", ("search", {"words": "brief"})))
    plan = [paid(call("plan", ("record", {"kind": "deliverable", "fields": {
                "name": task.report, "format": "md", "expected": {"sections": ["Summary"]}}}),
                ("record", {"kind": "work_item", "fields": {"item_id": "W01"}}),
                ("record", {"kind": "work_item", "fields": {"item_id": "W02"}}),
                item("draft both, then refine", kind="plan"),
                item("record the requirements", steps=["record"], outputs=["requirements"], criteria=["done"],
                     cap=3, priority=60),
                item("draft W01", serves=["W01", "Summary"], steps=["size"], inputs=["requirements"],
                     outputs=["W01 size"], criteria=["sized"], cap=15, priority=50),
                item("record the obvious findings", steps=["record"], outputs=["findings"], criteria=["done"],
                     cap=15, priority=40),
                item("draft W02", serves=["W02", "Summary"], steps=["size"], inputs=["requirements"],
                     outputs=["W02 size"], criteria=["sized"], cap=15, priority=30))),
            paid(answer("plan"))]
    _, contents = task.run(plan + [search] * 40)
    # Plan $2, precedence 8 calls, requirements 3, W01 15: $28; the findings item stops at $30 (the ceiling);
    # the overrun, to $40, goes to W02's draft only.
    items = {i["item_id"]: i for i in next(p for p in contents.plans if p.event == "pass 1").items}
    self.assertEqual((items["plan-1"]["calls_used"], items["plan-1"]["status"]), (8, "blocked"))
    self.assertEqual((items["plan-4"]["calls_used"], items["plan-4"]["status"]), (15, "blocked"))
    self.assertEqual((items["plan-5"]["calls_used"], items["plan-5"]["status"]), (2, "pending"))
    self.assertEqual((items["plan-6"]["calls_used"], items["plan-6"]["status"]), (10, "pending"))
    end = next(b for b in contents.budgets if b.event == "pass 1 end")
    self.assertTrue(end.overrun)
    self.assertEqual((end.usd_used, end.pass1_ceiling_usd), (40.0, 30.0))
    brief = str(reader.rebuild_request(contents, next(c for c in contents.calls if c.plan_item == "plan-6").call_id)[2])
    self.assertIn("give this work item a minimal draft", brief)

  def test_an_item_at_its_cap_stops_without_holding_up_the_items_that_wait_for_it(self):
    task = Task()
    plan = task.good_plan()
    plan[0]["tool_calls"][3]["arguments"]["fields"]["cap"] = 1                      # the requirements item gets one call
    plan[0]["tool_calls"][4]["arguments"]["fields"]["depends_on"] = ["plan-3"]      # the draft waits for it
    rest = task.work_to_finish()
    _, contents = task.run(plan + [rest[0], answer("work", "thinking")] + rest[2:] + [answer("review")]
                           + task.final())
    items = {i["item_id"]: i for i in next(p for p in contents.plans if p.event == "pass 1").items}
    self.assertEqual((items["plan-3"]["status"], items["plan-3"]["note"]), ("blocked", "stopped: call cap"))
    self.assertEqual(items["plan-4"]["status"], "done")
    draft = next(c for c in contents.calls if c.plan_item == "plan-4")
    brief = str(reader.rebuild_request(contents, draft.call_id)[2]["content"])
    self.assertIn("# Known gaps", brief)
    self.assertIn("- plan-3 (record the requirements): stopped: call cap", brief)

  def test_when_nothing_can_start_one_re_plan_runs_then_final_assembly(self):
    task = Task()
    plan = task.good_plan()
    plan[0]["tool_calls"][4]["arguments"]["fields"]["depends_on"] = ["plan-99"]     # waits for an item that doesn't exist
    rest = task.work_to_finish()
    _, contents = task.run(plan + rest[:2] + [answer("plan", "cannot fix it"), answer("review")] + task.final())
    self.assertEqual(contents.end.outcome, "nothing can start")
    self.assertEqual([c.role for c in contents.calls][-4:], ["work", "plan", "review", "final assembly"])
    replan = reader.rebuild_request(contents, contents.calls[-3].call_id)
    self.assertIn("plan-4 (draft W01: write the report) waits for plan-99 (no such item)", str(replan[2]["content"]))
    self.assertIn("re-plan", [p.event for p in contents.plans])
    self.assertNotIn("round start", [b.event for b in contents.budgets])

  def test_no_review_after_a_pass_that_did_no_work(self):
    task = Task()
    plan = task.good_plan()
    plan[0]["tool_calls"] += [{"name": "plan", "arguments": {"action": "update", "id": i, "fields": {"status": "done"}}}
                              for i in ("plan-1", "plan-3")]
    plan[0]["tool_calls"].append({"name": "plan", "arguments": {"action": "block", "id": "plan-4"}})
    _, contents = task.run(plan)
    roles = [c.role for c in contents.calls]
    self.assertNotIn("work", roles)                              # pass 1 had nothing to work on
    self.assertLess(roles.index("fix"), roles.index("review"))   # the first review comes after a round's work

  def test_the_opening_lists_the_packages_and_says_where_the_task_files_are(self):
    task = Task()
    _, contents = task.run([answer("plan")])
    task_message = reader.rebuild_request(contents, contents.calls[0].call_id)[1]["content"]
    self.assertIn("# Python packages in the task's container\nPython 3.", task_message)
    self.assertIn(f"The task's files are in {task.root}", task_message)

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
    self.assertIn("headings: Spec · Cover · Depth", task_message)
    self.assertIn("item_id, cost", brief)
    self.assertIn("is the task's instruction", brief)

  def test_each_step_kind_has_its_own_instructions(self):
    task = Task()
    _, contents = task.run(task.good_plan() + task.work_to_finish() + [answer("review")] + task.final())
    systems = {c.role: str(reader.rebuild_request(contents, c.call_id)[0]["content"]) for c in contents.calls}
    self.assertIn("You are in the plan step", systems["plan"])
    self.assertIn("You are working on one plan item", systems["work"])
    self.assertIn("Draft first: give every work item a quick, complete answer", systems["work"])
    self.assertIn("A quote is one sentence or one bullet", systems["work"])
    self.assertIn("record a requirement you apply that isn't recorded yet", systems["work"])
    self.assertIn("You are reviewing the output", systems["review"])
    self.assertEqual(systems["final assembly"], systems["work"])
    final = str(reader.rebuild_request(contents, contents.calls[-1].call_id)[2]["content"])
    self.assertIn("# Final assembly: 8 calls", final)

  def test_the_plan_is_written_to_the_run_log(self):
    task = Task()
    _, contents = task.run(task.good_plan() + task.work_to_finish() + [answer("review")] + task.final())
    self.assertEqual([p.event for p in contents.plans], ["plan step", "pass 1", "run end"])
    first = contents.plans[0]
    self.assertTrue(first.check_passed)
    self.assertEqual(first.approach, "record the rule, then write the report")
    self.assertEqual([i["item_id"] for i in first.items], ["plan-1", "plan-3", "plan-4"])
    self.assertEqual(contents.plans[-1].counts, {"work done": 3, "plan done": 1})

  def test_in_a_submission_the_plan_and_budget_records_hold_no_words_and_nothing_is_copied(self):
    task = Task()
    os.remove(task.switch)
    fix = {"text": "add a Costs line", "serves": ["Summary"], "steps": ["write"], "criteria": ["c"], "gap": "report: x"}
    _, contents = task.run(task.good_plan() + task.work_to_finish()
                           + [call("review", ("plan", {"action": "add", "fields": fix})), answer("review")])
    self.assertTrue(all(p.items == [] and p.approach == "" and p.problems == [] for p in contents.plans))
    rounds = [b for b in contents.budgets if b.event == "round start"]
    self.assertEqual(rounds[0].gaps, [{"kind": "report", "item_id": "plan-5"}])
    self.assertTrue(all(b.note == "" for b in contents.budgets))
    self.assertEqual(task.copied(), [])

  def test_the_scripts_folder_is_copied_next_to_the_log(self):
    task = Task()
    task.run(task.good_plan() + task.work_to_finish() + [answer("review")] + task.final())
    logs = os.path.join(task.base, "logs")
    work = os.path.join(logs, next(n for n in os.listdir(logs) if n.endswith(".work")))
    self.assertTrue(os.path.isfile(os.path.join(work, "agent_mem.py")))            # the scripts' helper
    self.assertTrue(os.path.isfile(os.path.join(work, "versions", "round-0", "report.md")))   # a kept version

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

  def test_after_a_platform_cancel_the_run_end_is_sent_as_a_message(self):
    # After a cancel the task bridge refuses every file write (the run log lives in the task container); progress
    # messages still get through, so the run end goes that way, and the scoring tool puts it back in the log.
    class Refused(Exception):
      pass

    class CancelledLater(LocalSession):
      cancelled = False
      async def exec(self, command, timeout_sec=120):
        if "cancel-now" in command or self.cancelled:
          self.cancelled = True
          raise Refused("cancelled")
        return await super().exec(command, timeout_sec)
      async def write_file(self, path, data, append=False):
        if self.cancelled:
          raise Refused("cancelled")
        return await super().write_file(path, data, append)
    task = Task()
    session = CancelledLater("Write output/report.md with a Summary section.", task.root, 6 * 3600)
    _, contents = task.run(task.good_plan() + [call("work", ("run", {"command": "echo cancel-now"}))], session)
    self.assertIsNone(contents.end)                                          # the log itself couldn't take it
    sent = [m for m in session.logs if m.startswith(RUN_END_PREFIX)]
    self.assertEqual(len(sent), 1)
    end = json.loads(sent[0][len(RUN_END_PREFIX):])
    self.assertEqual((end["record"], end["run_id"]), ("run_end", contents.run_id))
    self.assertTrue(end["outcome"].startswith("error: Refused"))
    self.assertGreater(end["calls"], 0)

  def test_an_asyncio_cancel_still_runs_the_end_steps(self):
    class Cancelling(LocalSession):
      async def exec(self, command, timeout_sec=120):
        if "cancel-now" in command:
          raise asyncio.CancelledError()
        return await super().exec(command, timeout_sec)
    task = Task()
    with open(task.script_path, "w") as f:
      json.dump(task.good_plan() + [call("work", ("run", {"command": "echo cancel-now"}))], f)
    session = Cancelling("Write output/report.md with a Summary section.", task.root, 6 * 3600)
    with mock.patch.dict(os.environ, task.env), mock.patch.object(harness, "CONTENT_SWITCH", task.switch):
      with self.assertRaises(asyncio.CancelledError):
        asyncio.run(harness.solve(session))
    logs = os.path.join(task.base, "logs")
    contents = reader.read_log(next(os.path.join(logs, n) for n in os.listdir(logs) if n.endswith(".runlog.jsonl")))
    self.assertEqual(contents.end.outcome, "cancelled")
    self.assertEqual(task.copied(), ["memory.db", "state.json", "summary.md", "work"])   # no end step skipped

  def test_no_requirement_after_eight_work_calls_raises_the_requirements_item(self):
    task = Task()
    plan = task.good_plan()
    plan[0]["tool_calls"][4]["arguments"]["fields"]["cap"] = 15
    script = plan + [call("work", ("search", {"words": "brief"}))] * 8 + [
        call("work", ("plan", {"action": "update", "id": "plan-3", "fields": {"status": "done"}}))]
    rest = task.work_to_finish()
    _, contents = task.run(script + [rest[0]] + rest[2:] + [answer("review")] + task.final())
    memory = task.memory()
    self.assertEqual(memory.plan_item("plan-3").priority, 900)
    work = [c for c in contents.calls if c.role == "work"]
    ninth = json.dumps(reader.rebuild_request(contents, work[8].call_id)[2])
    self.assertIn("# Work: plan-3", ninth)                      # the requirements item runs next
    with open(os.path.join(task.env["V6_MEMORY_DIR"], "messages.jsonl")) as f:
      self.assertIn("No requirement is recorded after 8 work calls", f.read())
    self.assertEqual(memory.plan_item("plan-1").status, "done")   # set back to pending, then finished after
    self.assertEqual(contents.end.outcome, "no gaps left")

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
    _, contents = task.run(script + [answer("review")] + task.final())
    with open(os.path.join(inner, "output", "report.md")) as f:
      self.assertIn("## Summary\nDone.", f.read())                     # the scaffold's file, then the write
    self.assertFalse(os.path.exists(os.path.join(task.root, "output", "report.md")))
    self.assertEqual(task.memory().deliverables()[0].name, os.path.join(inner, "output", "report.md"))
    self.assertEqual(contents.end.outcome, "no gaps left")

  def test_the_register_and_findings_are_written_by_code_from_the_records(self):
    task = Task()
    columns = ["req_id", "document", "clause", "requirement", "value", "applies_to"]
    register = os.path.join(task.root, "output", "register.xlsx")
    findings = os.path.join(task.root, "output", "findings.csv")
    script = [call("plan", ("record", {"kind": "deliverable", "fields": {
                  "name": "output/register.xlsx", "format": "xlsx",
                  "expected": {"register": {"sheet": "Register", "columns": columns}}}}),
                   ("record", {"kind": "deliverable", "fields": {
                  "name": "output/findings.csv", "format": "csv",
                  "expected": {"findings": {"columns": ["finding_id", "finding", "documents", "decision"]}}}})),
              answer("plan"),
              call("work", ("record", {"kind": "requirement", "fields": {
                  "rule": "write the report", "quote": "Write output/report.md", "document": "Brief",
                  "source": {"document": "brief.md", "page": "p1", "clause": "1"}}}),
                   ("record", {"kind": "finding", "fields": {
                  "conflict": "the brief names one report", "sources": [{"document": "brief.md", "page": "p1"}],
                  "quotes": ["Write output/report.md"], "decision": "one report", "correction": "one report"}}),
                   ("record", {"kind": "precedence_none", "fields": {"reason": "one brief"}}),
                   ("plan", {"action": "update", "id": "plan-1", "fields": {"status": "done"}}))]
    session = LocalSession("Write output/report.md with a Summary section.", task.root, 6 * 3600)
    _, contents = task.run(script, session)
    rows = list(openpyxl.load_workbook(register)["Register"].iter_rows(values_only=True))
    self.assertEqual(rows, [tuple(columns), ("req-1", "Brief", "1", "Write output/report.md", None, None)])
    with open(findings) as f:
      self.assertEqual(f.read().splitlines(), ["finding_id,finding,documents,decision",
                                               "find-1,the brief names one report,brief.md,one report"])
    self.assertTrue(any(log.startswith("register: 1 rows written") for log in session.logs))
    self.assertTrue(any(log.startswith("findings: 1 rows written") for log in session.logs))
    self.assertTrue(any(log.startswith("hand-in findings: 1 rows") for log in session.logs))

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

  def test_an_item_carried_once_and_stopped_again_is_not_ranked_again(self):
    task = Task()
    _, contents = task.run(task.good_plan())            # no work scripted: every item stops after its nudges
    items = {i.item_id: i for i in task.memory().plan_items()}
    self.assertEqual((items["plan-1"].status, items["plan-1"].carried), ("blocked", 1))
    self.assertEqual(contents.end.outcome, "no progress")

  def test_with_the_runtime_on_a_solve_call_reaches_the_run_log(self):
    task = Task()
    task.env["V6_COMPUTE"] = "1"
    script = task.good_plan() + [call("work", ("solve", {"purpose": "a check", "work_item": "W01",
                                                         "script": "RESULT['span'] = Q(12, 'ft').to('m')"}))]
    _, contents = task.run(script)
    self.assertEqual(len(contents.solves), 1)
    record = contents.solves[0]
    work = next(c for c in contents.calls if c.role == "work")
    self.assertEqual((record.status, record.call_id, record.step_kind, record.plan_item, record.calculation_ids),
                     ("ok", work.call_id, "work", "plan-1", ["calc-1"]))
    system = str(reader.rebuild_request(contents, work.call_id)[0]["content"])
    self.assertIn("Calculate in code, never in your head", system)
    self.assertIn("solve", [t["function"]["name"] for t in contents.tool_lists[work.tools_id]])
    self.assertTrue(contents.start.settings["compute"])

  def test_the_estimate_engine_needs_the_runtime_and_adds_its_instructions(self):
    for compute, expected in (("0", False), ("1", True)):
      task = Task()
      task.env.update(V6_ESTIMATE="1", V6_COMPUTE=compute)
      _, contents = task.run(task.good_plan() + [call("work", ("search", {"words": "brief"}))])
      work = next(c for c in contents.calls if c.role == "work")
      system = str(reader.rebuild_request(contents, work.call_id)[0]["content"])
      self.assertEqual("Price with the estimate engine" in system, expected)
      self.assertEqual(contents.start.settings["estimate"], expected)

  def test_a_files_title_is_its_metadata_title_else_its_file_name(self):
    task = Task()
    task.run([answer("plan")])
    titles = {r[0]: r[1] for r in task.memory().conn.execute("SELECT path, title FROM documents")}
    self.assertEqual(titles["brief.md"], "brief.md")   # its first line is "# Brief": never the title (Dec 13)

  def test_the_first_plan_item_is_settling_precedence(self):
    task = Task()
    _, contents = task.run([answer("plan")])
    first = task.memory().plan_items()[0]
    self.assertTrue(first.text.startswith("Settle document precedence"))
    self.assertEqual((first.outputs, bool(first.steps), bool(first.criteria)), (["precedence"], True, True))
    seeded = contents.plans[0].items[0]                                   # as the plan step left it
    self.assertEqual((seeded["pass_name"], seeded["cap"]), ("draft", 8))


if __name__ == "__main__":
  unittest.main()
