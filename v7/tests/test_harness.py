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
"""PRD-V7S-01 "Done when" tests, offline (synthetic task, scripted model): a full run with separate costs, the gate
loop and its limit, the nudge-limit exit (override 1), empty replies, the money fuse, pictures in user messages,
and the app tools (read-only for the verifier, changing calls not repeated)."""

import asyncio
import glob
import json
import os
import unittest

from v7.tests.fakes import FakeModel, make_pdf, make_png, settings_for, temp_root
from v6.tests.local_session import LocalSession
from v7 import harness, prompts
from v7.tools.apps import Apps


def run(coro):
  return asyncio.run(coro)


def intake_answers(phase, req):
  """Minimal intake answers: everything current, nothing extracted."""
  if phase == "precedence":
    return {"text": json.dumps({"documents": []})}
  return {"text": "{}"}


class Script:
  """A loop script: a list of answers per role, the last one repeated."""

  def __init__(self, **roles):
    self.roles = roles
    self.count = {}

  def __call__(self, phase, req):
    if phase in self.roles:
      n = self.count.get(phase, 0)
      self.count[phase] = n + 1
      answers = self.roles[phase]
      entry = answers[min(n, len(answers) - 1)]
      return entry(req) if callable(entry) else entry
    return intake_answers(phase, req)


def write(path, content):
  return {"tool_calls": [{"name": "write_file", "arguments": {"path": path, "content": content}}]}


PLAN = "1. Standings: as intake says.\n\n## Deliverables\noutput/result.md | md\n"


class HarnessTest(unittest.TestCase):

  def setUp(self):
    self.root = temp_root()
    self.work = os.path.join(self.root, "task")
    os.makedirs(self.work)
    make_pdf(os.path.join(self.work, "brief.pdf"), ["Compute the answer and write output/result.md."])

  def go(self, script, **changes):
    settings = settings_for(self.root, **changes)
    session = LocalSession("Write the result file.", self.work)
    model = FakeModel(script)
    runner = harness.Run(session, settings, model=model)
    final = run(runner.go())
    records = []
    for path in glob.glob(os.path.join(settings.log_dir, "*.runlog.jsonl")):
      with open(path) as f:
        records += [json.loads(line) for line in f]
    return runner, final, model, records

  def test_full_run_costs_kept_apart(self):
    script = Script(planner=[{"text": PLAN}], worker=[write("output/result.md", "Result: 42"),
                                                      {"text": "Wrote output/result.md: 42"}],
                    verifier_1=[{"text": "PASS"}])
    runner, final, model, records = self.go(script)
    self.assertEqual(final, "Wrote output/result.md: 42")
    self.assertEqual(runner.outcome, "finished")
    self.assertTrue(os.path.exists(os.path.join(self.work, "output", "result.md")))
    kinds = [r["record"] for r in records]
    self.assertEqual(kinds.count("intake_telemetry"), 5)
    self.assertIn("gate", kinds)
    end = next(r for r in records if r["record"] == "run_end")
    self.assertGreater(end["intake_cost_usd"], 0)
    self.assertGreater(end["loop_cost_usd"], 0)
    self.assertAlmostEqual(end["total_cost_usd"], end["intake_cost_usd"] + end["loop_cost_usd"], places=6)
    self.assertEqual(set(end["roles"]), {"planner", "worker", "verifier_1"})
    self.assertEqual(end["roles"]["worker"]["calls"], 2)
    # The planner and the worker got the intake summary in their first message.
    first = [s for s in model.sent if s["phase"] in ("planner", "worker")]
    self.assertTrue(all("## Intake summary" in s["messages"][1]["content"] for s in first))
    costs = next(r for r in records if r["record"] == "loop_costs")
    self.assertEqual([g["role"] for g in costs["growth"]], ["planner", "worker", "worker", "verifier_1"])

  def test_gate_failure_goes_back_to_worker(self):
    script = Script(planner=[{"text": PLAN}],
                    worker=[write("output/result.md", "Result: TBD"), {"text": "done"},
                            write("output/result.md", "Result: 42"), {"text": "fixed: 42"}],
                    verifier_1=[{"text": "PASS"}])
    runner, final, model, records = self.go(script)
    self.assertEqual(final, "fixed: 42")
    gates = [r for r in records if r["record"] == "gate"]
    self.assertEqual([g["passed"] for g in gates], [False, True])
    last_worker = [s for s in model.sent if s["phase"] == "worker"][-1]
    self.assertTrue(any(m["role"] == "user" and str(m["content"]).startswith("The harness checked your files")
                        for m in last_worker["messages"]))

  def test_gate_moves_on_after_four_failures(self):
    script = Script(planner=[{"text": PLAN}], worker=[write("output/result.md", "TBD"), {"text": "done"}],
                    verifier_1=[{"text": "PASS"}])
    runner, _, model, records = self.go(script)
    gates = [r for r in records if r["record"] == "gate"]
    self.assertEqual(len(gates), 5)   # the first check and 4 retries' checks, then the run moves on
    last_worker = [s for s in model.sent if s["phase"] == "worker"][-1]
    sent_back = [m for m in last_worker["messages"] if m["role"] == "user"
                 and str(m["content"]).startswith("The harness checked your files")]
    self.assertEqual(len(sent_back), 4)
    self.assertIn("verifier_1", model.phases())   # the run went on to the verifier

  def test_nudge_limit_on_cut_reply_exits(self):
    plan = "## Deliverables\noutput/result.md | md\noutput/pack.zip | zip | result.md\n"
    script = Script(planner=[{"text": plan}],
                    worker=[write("output/result.md", "Result: 42"),
                            {"text": "part of a long answer", "finish_reason": "length"}])
    runner, _, model, records = self.go(script)
    self.assertEqual(runner.outcome, "truncated_at_nudge_limit")
    self.assertEqual(model.phases().count("worker"), 1 + 4)   # the write, then the reply and 3 nudges
    self.assertNotIn("verifier_1", model.phases())
    self.assertNotIn("gate", [r["record"] for r in records])
    self.assertTrue(os.path.exists(os.path.join(self.work, "output", "pack.zip")))   # packaged before ending

  def test_empty_replies_go_to_gate_then_stop(self):
    plan = "## Deliverables\noutput/result.md | md\noutput/pack.zip | zip | result.md\n"
    script = Script(planner=[{"text": plan}], worker=[write("output/result.md", "Result: 42"), {"text": ""}],
                    verifier_1=[{"text": "PASS"}])
    runner, _, model, records = self.go(script)
    gates = [r for r in records if r["record"] == "gate"]
    self.assertEqual(len(gates), 2)   # first finish, one retry; the second empty end stops the retries
    self.assertEqual(runner.outcome, "finished")
    # The reason is logged, and what is on disk is packaged (the listed zip built from its member).
    self.assertIn("gate retries stopped: the worker ended with empty replies twice", runner.session.logs)
    self.assertTrue(os.path.exists(os.path.join(self.work, "output", "pack.zip")))
    self.assertTrue(any(line.startswith("package: output/pack.zip: rebuilt") for line in runner.session.logs))

  def test_money_fuse_stops_and_keeps_files(self):
    looping = {"tool_calls": [{"name": "bash", "arguments": {"command": "echo still working"}}]}
    script = Script(planner=[{"text": PLAN}], worker=[write("output/result.md", "Result: 42"), looping])
    # With no worker reserve, the worker runs until the loop budget is spent: then no call starts.
    runner, _, model, _ = self.go(script, loop_budget_usd=0.05, worker_reserve=0.0)
    self.assertEqual(runner.outcome, "money limit")
    self.assertTrue(os.path.exists(os.path.join(self.work, "output", "result.md")))
    per_call = 0.00762   # 900 input + 100 cached + 200 output at the default prices
    self.assertLessEqual(runner.meter.loop_cost(), 0.05 + per_call + 1e-9)
    self.assertNotIn("verifier_1", model.phases())

  def test_worker_reserve_keeps_money_for_checking(self):
    looping = {"tool_calls": [{"name": "bash", "arguments": {"command": "echo still working"}}]}
    script = Script(planner=[{"text": PLAN}], worker=[write("output/result.md", "Result: 42"), looping])
    runner, _, model, _ = self.go(script, loop_budget_usd=0.20)
    # The worker wraps up when 25 % is left: its last call is the wrap-up (no tools), and money is left over (at
    # most the call that crossed the line and the wrap-up call itself come out of the reserve).
    self.assertGreaterEqual(runner.meter.loop_left(), 0.20 * 0.25 - 2 * 0.00762)
    last_worker = [s for s in model.sent if s["phase"] == "worker"][-1]
    self.assertEqual(last_worker["tool_choice"], "none")

  def test_view_image_sends_picture_in_user_message(self):
    make_png(os.path.join(self.work, "photo.png"), 300)
    script = Script(planner=[{"text": PLAN}],
                    worker=[{"tool_calls": [{"name": "view_image", "arguments": {"image_id": 1}}]},
                            write("output/result.md", "Result: 42"), {"text": "done"}],
                    verifier_1=[{"text": "PASS"}])
    _, _, model, _ = self.go(script)
    second = [s for s in model.sent if s["phase"] == "worker"][1]["messages"]
    tool_message, picture = second[-2], second[-1]
    self.assertEqual(tool_message["role"], "tool")
    self.assertEqual(tool_message["content"], prompts.IMAGE_FOLLOWS)
    self.assertEqual(picture["role"], "user")
    self.assertEqual(picture["content"][1], {"type": "text", "text": "Picture 1: images.id 1, photo.png"})
    self.assertTrue(picture["content"][2]["image_url"]["url"].startswith("data:image/png;base64,"))
    self.assertFalse(any(m["role"] == "tool" and not isinstance(m["content"], str) for m in second))


LOOPING = {"tool_calls": [{"name": "bash", "arguments": {"command": "echo looking"}}]}
DONE = dict(worker=[write("output/result.md", "Result: 42"), {"text": "done"}], verifier_1=[{"text": "PASS"}])


class EmptyPlanTest(unittest.TestCase):
  """The Dec 19 empty-plan fix: a short, low-level planner wrap-up; one retry; the newest partial plan; a loud note."""

  setUp, go = HarnessTest.setUp, HarnessTest.go

  def worker_prompt(self, model):
    return next(s for s in model.sent if s["phase"] == "worker")["messages"][1]["content"]

  def test_planner_wrap_up_is_short_and_low(self):
    planner = [lambda req: {"text": PLAN} if req.get("tool_choice") == "none" else LOOPING]
    # $0.20 loop budget: the planner wraps up after 10 % ($0.02, about three calls).
    _, _, model, _ = self.go(Script(planner=planner, **DONE), loop_budget_usd=0.20)
    calls = [s for s in model.sent if s["phase"] == "planner"]
    self.assertEqual(calls[-1]["tool_choice"], "none")
    self.assertEqual((calls[-1]["reasoning_effort"], calls[-1]["max_completion_tokens"]), ("low", 8192))
    self.assertTrue(all(c["reasoning_effort"] != "low" for c in calls[:-1]))   # only the wrap-up is low
    worker_wrap = [s for s in model.sent if s["phase"] == "worker" and s["tool_choice"] == "none"]
    self.assertTrue(all(s["reasoning_effort"] != "low" for s in worker_wrap))

  def test_empty_plan_gets_one_retry(self):
    planner = [lambda req: {"text": PLAN} if req.get("tool_choice") == "none" else {"text": ""}]
    runner, _, model, _ = self.go(Script(planner=planner, **DONE))
    self.assertIn(PLAN, self.worker_prompt(model))
    self.assertEqual(runner.deliverables.state, "listed")
    self.assertIn("plan given on the retry", runner.session.logs)
    self.assertEqual([s["tool_choice"] for s in model.sent if s["phase"] == "planner"][-1], "none")

  def test_newest_partial_plan_stands(self):
    partial = "Partial plan.\n\n## Deliverables\noutput/result.md | md\n"
    planner = [{"text": partial, **LOOPING}, {"text": ""}]
    runner, _, model, _ = self.go(Script(planner=planner, **DONE))
    self.assertIn(partial, self.worker_prompt(model))
    self.assertEqual(runner.deliverables.state, "listed")
    self.assertIn("plan empty after one retry: the newest partial planner text stands (with a Deliverables list)",
                  runner.session.logs)

  def test_no_plan_is_said_loudly(self):
    runner, _, model, _ = self.go(Script(planner=[{"text": ""}], **DONE))
    self.assertIn(prompts.NO_PLAN, self.worker_prompt(model))
    self.assertIn("ERROR: the planner gave no plan, even after one retry; the worker starts without one",
                  runner.session.logs)
    self.assertEqual(runner.outcome, "finished")   # the worker still works and delivers

  def test_no_plan_gate_reads_worker_first_reply(self):
    first = {"text": "Short plan.\n\n## Deliverables\noutput/result.md | md\n",
             **write("output/result.md", "Result: 42")}
    script = Script(planner=[{"text": ""}], worker=[first, {"text": "done"}], verifier_1=[{"text": "PASS"}])
    runner, _, _, records = self.go(script)
    self.assertEqual(runner.deliverables.state, "listed")
    self.assertEqual([d.path for d in runner.deliverables.items], ["output/result.md"])
    self.assertEqual(next(r for r in records if r["record"] == "gate")["scope"], "listed")

  def test_no_plan_and_no_list_keeps_output_folder_fallback(self):
    runner, _, _, records = self.go(Script(planner=[{"text": ""}], **DONE))
    self.assertEqual(runner.deliverables.state, "missing")
    self.assertEqual(next(r for r in records if r["record"] == "gate")["scope"], "output folder")
    self.assertIn("deliverables list from the worker's first reply: missing, 0 files; the gate checks the output "
                  "folder", runner.session.logs)


class PlannerLimitsTest(unittest.TestCase):
  """D-110: the planner confirms from the intake summary: medium thinking, at most 10 tool calls, then its wrap-up."""

  setUp, go = HarnessTest.setUp, HarnessTest.go

  def planner_calls(self, model):
    return [s for s in model.sent if s["phase"] == "planner"]

  def test_ten_tool_calls_then_wrap_up(self):
    planner = [lambda req: {"text": PLAN} if req.get("tool_choice") == "none" else LOOPING]
    runner, _, model, records = self.go(Script(planner=planner, **DONE))
    calls = self.planner_calls(model)
    self.assertEqual([c["tool_choice"] for c in calls], ["auto"] * 10 + ["none"])
    self.assertEqual(sum(1 for line in runner.session.logs if line.startswith("bash ")), 10)
    self.assertEqual(runner.deliverables.state, "listed")

  def test_calls_past_the_limit_are_not_run(self):
    many = {"tool_calls": [{"name": "bash", "arguments": {"command": f"echo {n}"}} for n in range(4)]}
    planner = [lambda req: {"text": PLAN} if req.get("tool_choice") == "none" else many]
    _, _, model, records = self.go(Script(planner=planner, **DONE))
    calls = self.planner_calls(model)
    self.assertEqual([c["tool_choice"] for c in calls], ["auto"] * 3 + ["none"])   # 4 + 4 + 2 run, 2 not run
    replies = [m for m in calls[-1]["messages"] if m["role"] == "tool"]
    self.assertEqual(len(replies), 12)   # every call answered
    self.assertEqual(sum(m["content"].startswith("not run: this step's limit of 10 tool calls") for m in replies), 2)
    self.assertEqual(sum(1 for r in records if r["record"] == "tool_call"), 10 + 1)   # and the worker's write

  def test_planner_thinks_at_medium_and_wraps_up_low(self):
    planner = [lambda req: {"text": PLAN} if req.get("tool_choice") == "none" else LOOPING]
    _, _, model, _ = self.go(Script(planner=planner, **DONE))
    calls = self.planner_calls(model)
    self.assertTrue(all(c["reasoning_effort"] == "medium" for c in calls[:-1]))
    self.assertEqual(calls[-1]["reasoning_effort"], "low")
    self.assertTrue(all(s["reasoning_effort"] not in ("medium", "low") for s in model.sent if s["phase"] == "worker"))

  def test_prompt_states_the_limit(self):
    _, _, model, _ = self.go(Script(planner=[{"text": PLAN}], **DONE))
    system = self.planner_calls(model)[0]["messages"][0]["content"]
    self.assertIn("only to confirm the deliverables, their paths and formats, and the document standings, in at most "
                  "10 tool calls", system)
    self.assertNotIn("{max_tool_calls}", system)


class MoneySharesTest(unittest.TestCase):

  def test_planner_cap(self):
    from v7.entities import V7Settings
    # $50 fuse: the planner wraps up at $2.50 spent (D-110; D-106 had $5); at $100 the cap holds ($2.50, not $10);
    # at $10 it is 10 % ($1).
    self.assertAlmostEqual(V7Settings(loop_budget_usd=50.0).planner_wrap_usd(), 47.5)
    self.assertAlmostEqual(V7Settings(loop_budget_usd=100.0).planner_wrap_usd(), 97.5)
    self.assertAlmostEqual(V7Settings(loop_budget_usd=10.0).planner_wrap_usd(), 9.0)

  def test_defaults(self):
    from v7.entities import V7Settings
    settings = V7Settings.from_env()
    self.assertEqual((settings.prices.input, settings.prices.cached, settings.prices.output), (4.0, 0.2, 20.0))
    self.assertEqual(settings.loop_budget_usd, 50.0)


class FakeClient:
  def __init__(self):
    self.calls = []

  async def call_tool(self, name, args):
    self.calls.append((name, args))
    return {"content": [{"type": "text", "text": f"ok {name}"}]}


class AppsTest(unittest.TestCase):

  def apps(self):
    apps = Apps(LocalSession("task", "/tmp"))
    client = FakeClient()
    apps.clients["mail"] = client
    listed = [{"name": "get_thread"}, {"name": "post_message"}, {"name": "list_files",
                                                                   "annotations": {"readOnlyHint": True}},
              {"name": "get_or_create", "annotations": {"readOnlyHint": False}}, {"name": "update_cell"},
              {"name": "archive_item"}]
    from v7.tools.apps import read_only
    from v7.entities import AppTool
    for t in listed:
      apps.tools[f"mail__{t['name']}"] = AppTool(server="mail", name=t["name"], model_name=f"mail__{t['name']}",
                                                 read_only=read_only(t))
    return apps, client

  def test_verifier_gets_read_only_tools_only(self):
    apps, _ = self.apps()
    names = {s["function"]["name"] for s in apps.specs("verifier")}
    self.assertEqual(names, {"mail__get_thread", "mail__list_files"})   # get_or_create: readOnlyHint false
    self.assertEqual(len(apps.specs("worker")), 6)
    self.assertEqual(apps.specs("planner"), [])
    self.assertIn("not available", run(apps.call("mail__post_message", {"text": "hi"}, "verifier")))

  def test_changing_call_not_repeated_reads_always_sent(self):
    apps, client = self.apps()
    cell = {"sheet_id": "S1", "cell": "B2", "value": 5}
    run(apps.call("mail__update_cell", cell, "worker"))
    repeat = run(apps.call("mail__update_cell", dict(cell), "worker"))
    self.assertIn("not sent again", repeat)
    run(apps.call("mail__update_cell", {**cell, "value": 6}, "worker"))   # a new value on the same cell: sent
    run(apps.call("mail__update_cell", dict(cell), "worker"))             # back to 5 after 6: sent
    run(apps.call("mail__get_thread", {"thread_id": "T1"}, "worker"))
    run(apps.call("mail__get_thread", {"thread_id": "T1"}, "worker"))     # reads are never deduplicated
    self.assertEqual([n for n, _ in client.calls], ["update_cell", "update_cell", "update_cell", "get_thread",
                                                    "get_thread"])


if __name__ == "__main__":
  unittest.main()
