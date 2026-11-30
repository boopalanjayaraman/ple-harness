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

"""PRD-2 acceptance tests: a whole task end to end with the test model, offline, on a small made-up task (no
dataset content); a folder on this machine plays the task container."""

import asyncio
import os
import tempfile
import unittest
import zipfile

from v5.entities import ModelSettings, TokenPrices
from v5.models import Models
from v5.orchestrator import Orchestrator
from v5.prepare import guess_deliverables
from v5.state import RunState
from v5.test_model import TestModel
from v5.tests.local_session import LocalSession

INSTRUCTION = """Check the cable runs of a small site.
Deliver `output/submission.zip` containing `report.md` and `runs_checked.csv`.
Check each cable run in data/runs.csv against the design criteria.
The report must state for each run whether it passes."""

FILES = {"criteria/rev_b.txt": "Revision B.\n3.2 The length of any cable run shall not exceed 120 ft.\n",
         "criteria/rev_a.txt": "SUPERSEDED BY REVISION B\n3.2 The length of any cable run shall not exceed 150 ft.\n",
         "data/runs.csv": "run,length_ft\nA,100\nB,110\n"}

CALC = """import csv, json, os
rows = [dict(r, length_ft=float(r["length_ft"])) for r in csv.DictReader(open("data/runs.csv"))]
json.dump({"runs": rows, "limit_ft": 120}, open(os.path.join(os.environ["V5_DESIGN"], "runs.json"), "w"))"""
CHECK = """def check(design, state):
    over = [r["run"] for r in design["runs"]["runs"] if r["length_ft"] >= design["runs"]["limit_ft"]]
    return not over, f"at or over the limit: {over}\""""
CSV = """import json, os
d = json.load(open(os.path.join(os.environ["V5_DESIGN"], "runs.json")))
open("output/runs_checked.csv", "w").write("run,length_ft,passes\\n" + "".join(
    f"{r['run']},{r['length_ft']},{'Y' if r['length_ft'] < d['limit_ft'] else 'N'}\\n" for r in d["runs"]))"""


def tool(name, **args):
  return {"name": name, "arguments": args}


def step(phase, *calls):
  return {"phase": phase, "tool_calls": list(calls)}


ROUND_ONE = [
    step("requirements",
         tool("set_deliverables", deliverables=[{"path": "output/submission.zip", "kind": "zip",
                                                 "contains": ["report.md", "runs_checked.csv"]}]),
         tool("add_requirements", requirements=[
             {"text": "A cable run is at most 120 ft.", "quote": "The length of any cable run shall not exceed 120 ft.",
              "file": "criteria/rev_b.txt", "clause": "3.2", "applies_to": ["runs_checked.csv"]},
             {"text": "The report says whether each run passes.", "kind": "format", "file": "instruction",
              "quote": "The report must state for each run whether it passes.",
              "applies_to": ["report.md", "submission.zip"]},
             {"text": "Cables are purple.", "quote": "All cables shall be purple.", "file": "criteria/rev_b.txt"}])),
    step("requirements", tool("finish", summary="too early")),   # refused: R003's source is not found
    step("requirements", tool("fix_requirement", id="R003", remove=True), tool("finish", summary="2 requirements")),
    step("conflicts", tool("add_conflict", topic="cable run limit", says="rev A 150 ft; rev B 120 ft",
                           decision="120 ft", rule="revision B supersedes revision A"),
         tool("finish", summary="120 ft governs")),
    step("design", tool("run_python", code=CALC)),
    step("design", tool("write_check", id="C-length", description="every run under 120 ft", requirement_ids=["R001"],
                        code=CHECK)),
    step("design", tool("run_python", code="raise ValueError('a failing step')"), tool("no_such_tool")),
    step("design", tool("save_version"), tool("finish", summary="both runs pass")),
    step("produce", tool("write_file", path="output/report.md", content="# Runs\nA: passes.\nB: passes.\n"),
         tool("run_python", code=CSV)),
    step("produce", tool("make_zip", path="output/submission.zip", members=["output/report.md",
                                                                            "output/runs_checked.csv"]),
         tool("check_deliverables"), tool("finish", summary="Delivered output/submission.zip: both runs pass.")),
    step("review", tool("report_problems", problems=[{"problem": "no limit or lengths in the report",
                                                      "phase": "design"}])),
]
BETTER_ROUND_TWO = [
    step("design", tool("finish", summary="unchanged")),
    step("produce", tool("write_file", path="output/report.md",
                         content="# Runs\nLimit 120 ft (rev B, 3.2).\nA: 100 ft, passes.\nB: 110 ft, passes.\n"),
         tool("finish", summary="Delivered output/submission.zip: both runs pass the 120 ft limit.")),
    step("review", tool("report_problems", problems=[])),
]
WORSE_ROUND_TWO = [
    step("design", tool("finish", summary="unchanged")),
    step("produce", tool("write_file", path="output/report.md", content="# Runs\nTBD\n"), tool("finish", summary="x")),
    step("produce", tool("finish", summary="x")), step("produce", tool("finish", summary="x")),
    step("review", tool("report_problems", problems=[])),
]


def run_task(script, time_left=None, usd_limit=0.0):
  tmp = tempfile.mkdtemp()
  root = os.path.join(tmp, "task")
  for rel, text in FILES.items():
    os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
    open(os.path.join(root, rel), "w").write(text)
  os.makedirs(os.path.join(root, "output"))
  session = LocalSession(INSTRUCTION, root, time_left)
  settings = ModelSettings(log_dir=os.path.join(tmp, "logs"), usd_limit=usd_limit, prices=TokenPrices(input=1.0, output=1.0))
  models = Models(session, settings, TestModel(script))
  orch = Orchestrator(session, models, RunState(session, work=os.path.join(tmp, "work")))
  return asyncio.run(orch.run()), session, orch, root, tmp


def member(root, name):
  with zipfile.ZipFile(os.path.join(root, "output", "submission.zip")) as z:
    return z.read(name).decode()


class RunTest(unittest.TestCase):

  def test_whole_task_with_the_review_sending_work_back_to_design(self):
    message, session, orch, root, tmp = run_task(ROUND_ONE + BETTER_ROUND_TWO)
    st = orch.state
    started = [x[4:] for x in session.logs if x.startswith("v5: ")]
    self.assertEqual(started, ["prepare", "r1-requirements", "r1-conflicts", "r1-design", "r1-produce", "r1-review",
                               "r2-design", "r2-produce", "r2-review"])
    self.assertEqual(sorted(st.requirements), ["R001", "R002"])          # the unfound source was refused, then removed
    self.assertTrue(all(r.verified for r in st.requirements.values()))
    self.assertEqual((st.checks["C_length"].status, st.conflicts["K001"].decision), ("pass", "120 ft"))
    self.assertIn("Limit 120 ft", member(root, "report.md"))              # the zip was rebuilt after the last change
    self.assertIn("A,100.0,Y", member(root, "runs_checked.csv"))
    self.assertEqual(st.deliverables[0].status, "ok")
    self.assertIn("both runs pass the 120 ft limit", message)
    self.assertIn("r1-design ended: finish", " ".join(session.logs))      # a failing tool did not stop the phase
    written = {os.path.relpath(os.path.join(d, f), root) for d, _, fs in os.walk(root) for f in fs}
    self.assertEqual(written - set(FILES), {"output/report.md", "output/runs_checked.csv", "output/submission.zip"})
    self.assertEqual(len(session.usages), sum(c.calls for c in orch.models.costs.values()))
    self.assertTrue(os.path.exists(os.path.join(tmp, "logs", "models.jsonl")))
    self.assertFalse(any("cable" in x for x in session.logs))              # no task text in the platform's log

  def test_a_worse_round_is_not_kept(self):
    message, _, orch, root, _ = run_task(ROUND_ONE + WORSE_ROUND_TWO)
    self.assertNotIn("TBD", member(root, "report.md"))
    self.assertNotIn("TBD", open(os.path.join(root, "output", "report.md")).read())
    self.assertEqual(orch.history[-1]["kept"], False)
    self.assertIn("Delivered output/submission.zip", message)

  def test_with_the_time_nearly_up_the_drafts_are_handed_in(self):
    message, _, orch, root, _ = run_task(ROUND_ONE, time_left=200)
    self.assertEqual(orch.models.costs, {})
    self.assertTrue(os.path.exists(os.path.join(root, "output", "submission.zip")))
    self.assertIn("output/submission.zip", message)

  def test_at_the_cost_limit_the_best_version_is_handed_in(self):
    # At $1 per million tokens, every call costs $0.50; the $0.75 limit is passed in Requirements, so its next call
    # is refused.
    script = [dict(entry, usage={"input": 400_000, "output": 100_000}) for entry in ROUND_ONE]
    message, session, orch, root, _ = run_task(script, usd_limit=0.75)
    self.assertTrue(orch.models.over_budget())
    self.assertEqual(sum(c.calls for c in orch.models.costs.values()), 3)   # 2 answered, then 1 refused: budget
    self.assertIn("no answer (budget)", " ".join(session.logs))
    self.assertTrue(os.path.exists(os.path.join(root, "output", "submission.zip")))   # the draft is on disk
    self.assertIn("output/submission.zip", message)                                  # and named in the final message
    self.assertEqual(session.final_message, message)

  def test_guessed_deliverables(self):
    self.assertEqual(guess_deliverables(INSTRUCTION, list(FILES), ["output"]),
                     [("output/submission.zip", "zip", ["report.md", "runs_checked.csv"])])
    self.assertEqual(guess_deliverables("Saved as Correspondence/Client/Memo.docx.", ["a.pdf"], []),
                     [("Correspondence/Client/Memo.docx", "docx", [])])


if __name__ == "__main__":
  unittest.main()
