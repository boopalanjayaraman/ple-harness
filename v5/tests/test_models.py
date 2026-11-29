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

"""PRD-1 acceptance tests for the model layer, with the test model (no network).

Run: uv run --no-project --with openai==3.26.1 python -m unittest discover -s v5/tests -t .
"""

import asyncio
import json
import os
import tempfile
import unittest

from v5.entities import ModelRequest, ModelSettings, NoAnswer
from v5.models import Models
from v5.test_model import TestModel
from v5.tests.local_session import LocalSession

SECRET = "TASK-TEXT-THAT-MUST-NOT-BE-LOGGED"


def make(script, time_left=None, **settings):
  """A model layer over the test model, with retries that do not really wait."""
  folder = tempfile.mkdtemp()
  session, waits = LocalSession("instruction", folder, time_left), []

  async def no_wait(seconds):
    waits.append(seconds)

  model = TestModel(script)
  models = Models(session, ModelSettings(model="test-model", **settings), model, sleep=no_wait)
  return models, session, model, waits, folder


def ask(models, phase="p", level="low", **extra):
  request = ModelRequest.question("instructions", SECRET, label=f"{phase} step", phase=phase, level=level, **extra)
  return asyncio.run(models.call(request))


class ModelsTest(unittest.TestCase):

  def test_temporary_failures_are_retried_and_one_usage_report_is_sent(self):
    models, session, model, waits, _ = make([{"error": {"status": 503}}, {"error": {"status": None}},
                                             {"text": "hello", "usage": {"input": 10, "cached": 4, "output": 3}}])
    reply = ask(models)
    self.assertEqual((reply.ok, reply.text), (True, "hello"))
    self.assertEqual((len(model.sent), waits), (3, [2, 5]))
    self.assertEqual(session.usages, [("test-model", 10, 3, 4)])
    self.assertEqual(models.costs["p"].retries, 2)

  def test_a_rejection_is_not_sent_again(self):
    models, _, model, _, _ = make([{"error": {"status": 400, "message": "invalid parameter"}}, {"text": "never"}])
    self.assertEqual(ask(models).no_answer, NoAnswer.REJECTED)
    self.assertEqual(len(model.sent), 1)

  def test_too_long_is_reported_not_raised(self):
    models, _, _, _, _ = make([{"error": {"status": 400, "message": "maximum context length is 1000 tokens"}}])
    self.assertEqual(ask(models).no_answer, NoAnswer.TOO_LONG)

  def test_near_the_deadline_no_call_starts(self):
    models, _, model, _, _ = make([{"text": "never"}], time_left=100, stop_before_sec=240)
    self.assertEqual(ask(models).no_answer, NoAnswer.TIME_UP)
    self.assertEqual(model.sent, [])

  def test_the_cost_limit_stops_calls(self):
    models, _, model, _, _ = make([{"text": "a", "usage": {"input": 80, "output": 30}}, {"text": "b"}],
                                  token_limit=100)
    self.assertTrue(ask(models).ok)
    self.assertEqual(ask(models).no_answer, NoAnswer.BUDGET)
    self.assertEqual(len(model.sent), 1)

  def test_level_tools_images_and_cost_per_phase(self):
    models, _, model, _, _ = make([{"tool_calls": [{"name": "read", "arguments": {"path": "a.pdf"}}],
                                    "usage": {"input": 5, "output": 1}},
                                   {"phase": "q", "text": "a drawing", "usage": {"input": 7, "output": 2}}])
    reply = ask(models)
    self.assertEqual((reply.tool_calls[0].name, reply.tool_calls[0].args), ("read", {"path": "a.pdf"}))
    self.assertEqual(model.sent[0]["reasoning_effort"], "low")
    ask(models, phase="q", level="high", images=[b"png"])
    self.assertTrue(model.sent[1]["messages"][-1]["content"][1]["image_url"]["url"].startswith("data:image/png"))
    self.assertEqual((models.costs["p"].input_tokens, models.costs["q"].input_tokens, models.tokens_used()), (5, 7, 15))
    with self.assertRaises(ValueError):
      ask(models, level="extreme")

  def test_the_log_holds_counts_only_and_matches_the_usage_reports(self):
    models, session, _, _, folder = make([{"text": "one", "usage": {"input": 7, "output": 2}},
                                          {"error": {"status": 400, "message": SECRET}}], log_dir="logs")
    ask(models)
    ask(models)
    text = open(os.path.join(folder, "logs", "models.jsonl")).read()
    self.assertNotIn(SECRET, text)
    rows = [json.loads(line) for line in text.splitlines()]
    self.assertEqual([r["outcome"] for r in rows], ["ok", "rejected"])
    self.assertEqual(rows[0]["label"], "p step")
    self.assertGreater(rows[0]["question_chars"], 0)
    self.assertEqual(sum(r["input_tokens"] for r in rows), sum(u[1] for u in session.usages))


if __name__ == "__main__":
  unittest.main()
