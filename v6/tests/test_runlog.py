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

"""PRD-9 acceptance tests for the run log, offline.

Run the suite as v6/tests/__init__.py says (the entry's own environment).
"""

import asyncio
import hashlib
import json
import os
import subprocess
import tempfile
import unittest

from v6.runlog import reader
from v6.runlog.entities import ContextBuild, ContextCut, Graded, ModelCall, RunEnd, RunStart, ToolCall
from v6.memory.memory import Memory
from v6.runlog.memory_copy import copy_memory
from v6.runlog.writer import RunLog, append_graded
from v6.tests.local_session import LocalSession

ENTRY = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SECRET = "TASK-CONTENT-THAT-MUST-NOT-BE-LOGGED"


def call(n: int, cost: float) -> ModelCall:
  return ModelCall(call_id=f"c{n}", seq=0, role="loop", purpose=f"read {SECRET}", start_time="t", end_time="t",
                   duration_s=1.0, input_tokens=1000 * n, cached_tokens=500 * n, output_tokens=10 * n,
                   thinking_tokens=3, cost_usd=cost, retries=0, outcome="ok", raw_usage={"prompt_tokens": 1000 * n},
                   reply={"text": f"answer {SECRET}", "tool_calls": [], "finish_reason": "stop"})


def write_run(content: bool, end: bool = True) -> str:
  """A three-call run; gives back the log's path."""
  folder = tempfile.mkdtemp()
  switch = os.path.join(folder, "switch.json")
  if content:
    with open(switch, "w") as f:
      f.write("{}")
  log = RunLog(LocalSession("x", folder), folder, switch)

  async def go():
    await log.start(RunStart(time="t", task="demo", harness="v6", model="m"))
    convo = [{"role": "system", "content": "instructions"}, {"role": "user", "content": SECRET}]
    for n, cost in enumerate([0.1234, 0.2345, 0.0101], 1):
      await log.context_build(ContextBuild(call_id=f"c{n}", size_tokens=1000 * n, limit_tokens=100_000,
                                           cuts=[ContextCut("stub", "t1", 500, "over the limit")] if n == 3 else []))
      await log.model_call(call(n, cost), messages=list(convo), tools=[{"type": "function", "name": "run"}])
      result = {"role": "tool", "tool_call_id": f"t{n}", "content": f"result {SECRET}"}
      await log.tool_call(ToolCall(call_id=f"c{n}", tool_call_id=f"t{n}", tool="run", outcome="ok", result_chars=50,
                                   returned_chars=50, artifact_path="", duration_s=0.2, inputs={"command": SECRET}),
                          returned_message=result)
      convo += [{"role": "assistant", "content": f"answer {n}"}, result]
    if end:
      await log.end(RunEnd(time="t", outcome="finished", calls=0, input_tokens=0, cached_tokens=0, output_tokens=0,
                           thinking_tokens=0, cost_usd=0.0))
  asyncio.run(go())
  return log.path


class RunLogTest(unittest.TestCase):

  def test_a_dev_log_holds_every_record_with_one_run_id(self):
    contents = reader.read_log(write_run(content=True))
    self.assertEqual((len(contents.calls), len(contents.tools), len(contents.builds)), (3, 3, 3))
    self.assertIsNotNone(contents.start)
    self.assertIsNotNone(contents.end)
    with open(write_run(content=True)) as f:
      self.assertEqual(len({json.loads(line)["run_id"] for line in f}), 1)
    self.assertEqual([c.seq for c in contents.calls], [1, 2, 3])
    self.assertEqual(contents.builds[2].cuts[0].kind, "stub")

  def test_a_rebuilt_request_matches_what_was_sent(self):
    contents = reader.read_log(write_run(content=True))
    for c in contents.calls:
      rebuilt = json.dumps(reader.rebuild_request(contents, c.call_id))
      self.assertEqual(hashlib.sha256(rebuilt.encode()).hexdigest(), c.request_sha256)
    # Each distinct message once though calls repeat them: 2 opening, 3 tool results, 2 assistant turns sent later.
    self.assertEqual(len(contents.messages), 7)

  def test_run_end_totals_match_the_calls_to_the_cent(self):
    contents = reader.read_log(write_run(content=True))
    self.assertEqual(round(contents.end.cost_usd, 2), round(sum(c.cost_usd for c in contents.calls), 2))
    self.assertEqual(contents.end.input_tokens, sum(c.input_tokens for c in contents.calls))
    self.assertEqual(contents.end.calls, 3)

  def test_a_run_cut_short_still_reads(self):
    contents = reader.read_log(write_run(content=True, end=False))
    self.assertIsNone(contents.end)
    self.assertEqual(len(contents.calls), 3)

  def test_without_the_switch_no_content_is_written(self):
    path = write_run(content=False)
    with open(path) as f:
      text = f.read()
    self.assertNotIn(SECRET, text)
    contents = reader.read_log(path)
    self.assertEqual(contents.messages, {})
    self.assertEqual([c.purpose for c in contents.calls], ["loop step 1", "loop step 2", "loop step 3"])
    self.assertEqual(contents.calls[0].reply, {})
    self.assertEqual(contents.tools[0].inputs, {})
    self.assertFalse(contents.start.content_logged)

  def test_an_entry_can_never_hold_the_content_switch(self):
    relative = "v6/dev_trace.json"   # the switch the harness and the scoring tool use
    ignored = subprocess.run(["git", "check-ignore", "-q", relative], cwd=ENTRY, check=False)
    tracked = subprocess.run(["git", "ls-files", relative], cwd=ENTRY, capture_output=True, text=True, check=True)
    self.assertEqual(ignored.returncode, 0)
    self.assertEqual(tracked.stdout, "")

  def test_the_scoring_tool_appends_the_grade(self):
    path = write_run(content=False)
    append_graded(path, Graded(time="t", score=0.374, parts={"mean_p": 0.97}))
    contents = reader.read_log(path)
    self.assertEqual((contents.graded.score, contents.graded.parts), (0.374, {"mean_p": 0.97}))

  def test_a_version_1_log_still_opens(self):
    v1 = [{"run_id": "r", "record": "run_start", "format_version": 1, "time": "t", "task": "", "harness": "v6",
           "gen_ai.request.model": "m", "settings": {}, "limits": {}},
          {"run_id": "r", "record": "message", "message_id": "m1", "message": {"role": "user", "content": "hi"}},
          {"run_id": "r", "record": "call", "call_id": "c1", "seq": 1, "role": "plan", "purpose": "plan step 1",
           "gen_ai.usage.input_tokens": 7, "gen_ai.usage.output_tokens": 2, "cost_usd": 0.01,
           "request": {"message_ids": ["m1"], "sha256": "x"}, "reply": {"text": "ok"}},
          {"run_id": "r", "record": "tool", "call_id": "c1", "name": "bash", "arguments": {"command": "ls"},
           "result_chars": 9, "returned_chars": 9, "message_id": "m1"},
          {"run_id": "r", "record": "run_end", "outcome": "completed"}]
    path = os.path.join(tempfile.mkdtemp(), "old.trace.jsonl")
    with open(path, "w") as f:
      f.writelines(json.dumps(r) + "\n" for r in v1)
    contents = reader.read_log(path)
    self.assertEqual(contents.format_version, 1)
    self.assertEqual((contents.calls[0].input_tokens, contents.tools[0].tool), (7, "bash"))
    self.assertEqual(reader.rebuild_request(contents, "c1"), [{"role": "user", "content": "hi"}])


  def test_memory_is_copied_next_to_the_log_in_dev_runs_only(self):
    for content in (True, False):
      folder = tempfile.mkdtemp()
      switch = os.path.join(folder, "switch.json")
      if content:
        open(switch, "w").close()
      log = RunLog(LocalSession("x", folder), os.path.join(folder, "logs"), switch)
      memory = Memory.open(os.path.join(folder, "agent_mem"))
      memory.write_views({})
      written = asyncio.run(copy_memory(log, memory))
      names = sorted(os.listdir(os.path.join(folder, "logs"))) if os.path.isdir(os.path.join(folder, "logs")) else []
      if content:
        self.assertEqual([n.split(".", 1)[1] for n in names], ["memory.db", "state.json", "summary.md"])
        self.assertEqual(len(written), 3)
      else:
        self.assertEqual((written, names), ([], []))



class WorkCopyTest(unittest.TestCase):

  def test_the_working_folder_is_copied_with_its_layout_and_big_files_listed_as_left_out(self):
    from unittest import mock  # pylint: disable=import-outside-toplevel
    from v6.runlog import work_copy  # pylint: disable=import-outside-toplevel
    base = tempfile.mkdtemp()
    work = os.path.join(base, "agent_work")
    os.makedirs(os.path.join(work, "scripts"))
    with open(os.path.join(work, "scripts", "build.py"), "w") as f:
      f.write("print('build')")
    with open(os.path.join(work, "big.bin"), "wb") as f:
      f.write(b"x" * 5000)
    for allowed, expected in ((True, {"copied": 1, "left_out": 1}), (False, {})):
      switch = os.path.join(base, f"switch-{allowed}.json")
      if allowed:
        open(switch, "w").close()
      log = RunLog(LocalSession("x", base), os.path.join(base, f"logs-{allowed}"), switch)
      with mock.patch.object(work_copy, "MAX_FILE", 1000):
        counts = asyncio.run(work_copy.copy_work(log, log.session, work))
      self.assertEqual({k: v for k, v in counts.items() if k != "bytes"}, expected)
    target = os.path.join(base, "logs-True", f"{log_id(base)}.work")
    self.assertTrue(os.path.isfile(os.path.join(target, "scripts", "build.py")))
    with open(os.path.join(target, "LEFT_OUT.txt")) as f:
      self.assertIn("big.bin (5000 bytes)", f.read())
    self.assertFalse(os.path.exists(os.path.join(base, "logs-False")))


def log_id(base: str) -> str:
  """The run id of the one copy made in logs-True."""
  return next(n for n in os.listdir(os.path.join(base, "logs-True")) if n.endswith(".work"))[:-len(".work")]


if __name__ == "__main__":
  unittest.main()
