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

"""The v6 loop, offline with the test model on a synthetic task: every way out (finish, the call limit, an error)
ends with the run log's end, the memory copy, and a final message."""

import asyncio
import json
import os
import tempfile
import unittest
from unittest import mock

from v6 import harness
from v6.runlog import reader
from v6.tests.local_session import LocalSession


class Task:
  """A synthetic task folder, a stand-in session, and the settings pointing every folder into a temporary place."""

  def __init__(self, script: list[dict], max_calls: int = 20):
    self.base = tempfile.mkdtemp()
    self.root = os.path.join(self.base, "task")
    os.makedirs(os.path.join(self.root, "output"))
    with open(os.path.join(self.root, "brief.md"), "w") as f:
      f.write("# Brief\nWrite output/report.md with a Summary section.\n")
    script_path = os.path.join(self.base, "script.json")
    with open(script_path, "w") as f:
      json.dump(script, f)
    self.switch = os.path.join(self.base, "switch.json")
    open(self.switch, "w").close()
    self.env = {"MODEL_NAME": "test-model", "V6_MODEL": "replay", "V6_REPLAY_FILE": script_path,
                "V6_MAX_CALLS": str(max_calls), "V6_MEMORY_DIR": os.path.join(self.base, "agent_mem"),
                "V6_TASK_MEM_DIR": os.path.join(self.base, "task_mem"), "V6_LOG_DIR": os.path.join(self.base, "logs")}

  def run(self, session=None) -> tuple[str, object]:
    session = session or LocalSession("Write output/report.md with a Summary section.", self.root, 6 * 3600)
    with mock.patch.dict(os.environ, self.env), mock.patch.object(harness, "CONTENT_SWITCH", self.switch):
      message = asyncio.run(harness.solve(session))
    logs = os.path.join(self.base, "logs")
    path = next(os.path.join(logs, n) for n in os.listdir(logs) if n.endswith(".runlog.jsonl"))
    return message, reader.read_log(path)

  def copied(self) -> list[str]:
    """The memory files copied next to the run log (the counts log models.jsonl and the run log itself left out)."""
    names = os.listdir(os.path.join(self.base, "logs"))
    return sorted(n.split(".", 1)[1] for n in names if ".runlog." not in n and n != "models.jsonl")


def call(*tools: tuple[str, dict]) -> dict:
  return {"phase": "loop", "tool_calls": [{"name": n, "arguments": a} for n, a in tools]}


class LoopTest(unittest.TestCase):

  def test_a_finished_run_builds_checks_and_hands_in(self):
    task = Task([])
    report = os.path.join(task.root, "output", "report.md")
    task_script = [
        call(("record", {"kind": "deliverable", "fields": {"name": report, "format": "md",
                                                          "expected": {"sections": ["Summary"]}}}),
             ("record", {"kind": "precedence_none", "fields": {"reason": "one brief only"}})),
        call(("write", {"path": report, "content": "# Report\n## Summary\nDone.\n"}), ("check", {})),
        call(("finish", {"final_message": "Report written."}))]
    task = Task(task_script)
    report = os.path.join(task.root, "output", "report.md")
    task_script[0]["tool_calls"][0]["arguments"]["fields"]["name"] = report
    task_script[1]["tool_calls"][0]["arguments"]["path"] = report
    with open(task.env["V6_REPLAY_FILE"], "w") as f:
      json.dump(task_script, f)
    message, contents = task.run()
    self.assertEqual(message, "Report written.")
    self.assertEqual((contents.end.outcome, contents.end.calls), ("finished", 3))
    self.assertEqual(len(contents.tools), 5)
    self.assertTrue(os.path.exists(report))
    self.assertEqual(task.copied(), ["memory.db", "state.json", "summary.md"])

  def test_the_call_limit_ends_with_a_last_chance_and_the_same_end(self):
    task = Task([call(("search", {"words": "brief"}))] * 5, max_calls=2)
    message, contents = task.run()
    self.assertEqual(contents.end.outcome, "call limit")
    self.assertEqual(contents.end.calls, 3)   # two calls, then the last chance
    self.assertIn("call limit", message)
    self.assertEqual(task.copied(), ["memory.db", "state.json", "summary.md"])

  def test_an_error_still_ends_the_run_and_returns_a_message(self):
    class Broken(LocalSession):
      async def exec(self, command, timeout_sec=120):
        raise ConnectionError("the task container went away")
    task = Task([])
    message, contents = task.run(Broken("x", task.root, 6 * 3600))
    self.assertTrue(contents.end.outcome.startswith("error: ConnectionError"))
    self.assertIn("error", message)
    self.assertEqual(task.copied(), ["memory.db", "state.json", "summary.md"])

  def test_the_first_plan_item_is_settling_precedence(self):
    task = Task([call(("finish", {}))])
    task.run()
    from v6.memory.memory import Memory  # pylint: disable=import-outside-toplevel
    memory = Memory.open(task.env["V6_MEMORY_DIR"])
    first = memory.query("SELECT text, priority FROM plan_items ORDER BY seq LIMIT 1", 1).rows[0]
    self.assertTrue(first[0].startswith("Settle document precedence"))


if __name__ == "__main__":
  unittest.main()
