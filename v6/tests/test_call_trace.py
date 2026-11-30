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

"""Tests for the dev-run call trace (run log viewer PRD, "Prerequisite"), offline with the test model.

Run: uv run --no-project --with openai==3.26.1 python -m unittest discover -s v6/tests -t .
"""

import asyncio
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from v6 import call_trace, harness
from v6.tests.local_session import LocalSession

ENTRY = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the entry's folder


def run_harness(switch_path):
  """Runs v6 on a local folder with the test model's free script; returns the session and its folder."""
  folder = tempfile.mkdtemp()
  env = {"MODEL_NAME": "test-model", "V6_MODEL": "replay", "V6_REPLAY_FILE": "replay_free.json"}
  with mock.patch.dict(os.environ, env), mock.patch.object(call_trace, "SWITCH", switch_path):
    session = LocalSession("test instruction", folder, 6 * 3600)
    asyncio.run(harness.solve(session))
  return session, folder


class CallTraceTest(unittest.TestCase):

  def test_an_entry_can_never_hold_the_switch(self):
    # The competition builds an entry from the git commit: the switch must be ignored by git and never tracked.
    relative = os.path.relpath(call_trace.SWITCH, ENTRY)
    ignored = subprocess.run(["git", "check-ignore", "-q", relative], cwd=ENTRY, check=False)
    tracked = subprocess.run(["git", "ls-files", relative], cwd=ENTRY, capture_output=True, text=True, check=True)
    self.assertEqual(ignored.returncode, 0, f"{relative} is not ignored by git")
    self.assertEqual(tracked.stdout, "", f"{relative} is tracked by git")

  def test_without_the_switch_nothing_is_traced(self):
    session, folder = run_harness(os.path.join(tempfile.mkdtemp(), "absent.json"))
    written = [f for _, _, files in os.walk(folder) for f in files if f.endswith(".trace.jsonl")]
    self.assertEqual(written, [])
    self.assertEqual(len(session.usages), 6)   # the run itself went ahead

  def test_a_dev_run_logs_every_call_and_its_exact_request(self):
    # 1. A dev run, with the switch naming the trace folder.
    switch = os.path.join(tempfile.mkdtemp(), "dev_trace.json")
    with open(switch, "w") as f:
      json.dump({"dir": "trace"}, f)
    session, folder = run_harness(switch)

    # 2. One file, framed by a header and a footer, with one call record per model call.
    (name,) = os.listdir(os.path.join(folder, "trace"))
    with open(os.path.join(folder, "trace", name), encoding="utf8") as f:
      records = [json.loads(line) for line in f]
    kinds = [r["record"] for r in records]
    self.assertEqual((kinds[0], kinds[-1]), ("run_start", "run_end"))
    calls = [r for r in records if r["record"] == "call"]
    self.assertEqual([c["role"] for c in calls], ["plan", "work", "work", "check", "fix", "check"])
    self.assertEqual(len({r["run_id"] for r in records}), 1)

    # 3. Each request rebuilt from the stored messages is the one that was sent, character for character.
    messages = {r["message_id"]: r["message"] for r in records if r["record"] == "message"}
    for call in calls:
      rebuilt = json.dumps([messages[i] for i in call["request"]["message_ids"]])
      self.assertEqual(hashlib.sha256(rebuilt.encode()).hexdigest(), call["request"]["sha256"])

    # 4. The tool call, linked to the call that asked for it, with its full and returned sizes.
    (tool,) = [r for r in records if r["record"] == "tool"]
    self.assertEqual((tool["name"], tool["call_seq"]), ("bash", 2))
    self.assertEqual(tool["returned_chars"], len(messages[tool["message_id"]]["content"]))
    self.assertGreater(tool["result_chars"], 0)
    self.assertEqual(len(session.usages), 6)


if __name__ == "__main__":
  unittest.main()
