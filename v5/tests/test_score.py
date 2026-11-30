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

"""PRD-3 tests: the scoring tool's own logic (no kit run), and the test model's minimal script on a whole task."""

import importlib.util
import json
import pathlib
import tempfile
import unittest

from v5.tests import test_run

ROOT = pathlib.Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("score", ROOT / "v5" / "devtools" / "score.py")
score = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(score)


class ScoreTest(unittest.TestCase):

  def test_results_are_read_and_a_drop_is_flagged_worse(self):
    out = pathlib.Path(tempfile.mkdtemp())
    trial = out / "attempt1" / "t1__x"
    (trial / "verifier").mkdir(parents=True)
    (trial / "agent" / "v5").mkdir(parents=True)
    (out / "results.json").write_text(json.dumps({"tasks": [{"id": "t1", "score": 0.3, "seconds": 600,
                                                             "trial": "attempt1/t1__x", "tokens": {
                                                                 "input": 2_000_000, "cache": 1_000_000,
                                                                 "output": 100_000}}]}))
    (trial / "verifier" / "metrics.json").write_text('{"heldout": {"mean_p": 0.9, "hard_pass_rate": 0.2}}')
    (trial / "agent" / "v5" / "models.jsonl").write_text(
        '{"phase": "design", "input_tokens": 1000, "cached_tokens": 0, "output_tokens": 10, "seconds": 60}\n' * 2)
    row = score.read_task(out, "t1", {"input": 1.0, "cached": 0.1, "output": 10.0})
    self.assertAlmostEqual(row["usd"], 2.1)
    self.assertEqual((row["parts"], row["phases"]["design"]["calls"]), ({"p": 0.9, "h": 0.2}, 2))
    text = score.table({"label": "x", "commit": "abc", "model": "real", "tasks": [row]},
                       {"tasks": [{"task": "t1", "score": 0.374}]})
    self.assertIn("-0.074 **WORSE**", text)

  def test_the_entry_copy_sets_only_the_run_settings(self):
    dst = pathlib.Path(tempfile.mkdtemp())
    score.make_entry(dst, {"HARNESS": "v5", "V5_LOG_DIR": "/logs/agent/v5"})
    yaml = (dst / "submission.yaml").read_text()
    self.assertIn('  HARNESS: "v5"', yaml)
    self.assertIn('  V5_LOG_DIR: "/logs/agent/v5"', yaml)
    def without_run_settings(text):
      return [line for line in text.splitlines() if not line.startswith(("  HARNESS:", "  V5_LOG_DIR:"))]
    self.assertEqual(without_run_settings(yaml), without_run_settings((ROOT / "submission.yaml").read_text()))
    self.assertFalse((dst / "v5" / "docs").exists())   # git-ignored files are not built

  def test_the_minimal_test_model_script_runs_a_whole_task(self):
    script = json.loads((ROOT / "v5" / "tests" / "replay_minimal.json").read_text())
    message, _, _, root, _ = test_run.run_task(script)
    self.assertIn("submission.zip", message)
    self.assertIn("test model: drafts only", message)   # each phase got its own scripted answer
    self.assertTrue((pathlib.Path(root) / "output" / "submission.zip").exists())


if __name__ == "__main__":
  unittest.main()
