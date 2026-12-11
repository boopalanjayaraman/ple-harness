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

"""PRD-10's sandbox: a script runs in its own process with its inputs as quantities, gives back results with units,
and is stopped by limits and the guard, whatever its code looks like."""

import asyncio
import os
import tempfile
import unittest

from v6.runtime.entities import SandboxJob
from v6.runtime.sandbox import run_script


def run(script, inputs=None, wall_sec=60, cpu_sec=30):
  folder = os.path.join(tempfile.mkdtemp(), "job")
  return asyncio.run(run_script(SandboxJob(script=script, inputs=inputs or {}, files={}, folder=folder,
                                           cpu_sec=cpu_sec, wall_sec=wall_sec, memory_mb=1536, output_chars=2000)))


class SandboxTest(unittest.TestCase):

  def test_results_come_back_with_their_units(self):
    result = run("current = INPUTS['fact-1'] / INPUTS['fact-2']\n"
                 "RESULT['current'] = current.to('A')\nRESULT['size'] = '4/0'\nprint('sized')",
                 {"fact-1": {"value": 4800, "unit": "W"}, "fact-2": {"value": 240, "unit": "V"}})
    self.assertEqual(result.status, "ok", result.error)
    self.assertEqual(result.results, {"current": {"value": 20.0, "unit": "A"}, "size": {"text": "4/0"}})
    self.assertIn("sized", result.printed)

  def test_a_unit_mismatch_or_a_bare_number_is_a_unit_error(self):
    mismatch = run("RESULT['x'] = (INPUTS['a'] + Q(1, 'ft'))", {"a": {"value": 2, "unit": "A"}})
    self.assertEqual(mismatch.status, "unit error")
    self.assertIn("DimensionalityError", mismatch.error)
    bare = run("RESULT['x'] = 3.5")
    self.assertEqual(bare.status, "unit error")
    self.assertIn("no unit", bare.error)

  def test_equations_that_dont_converge_report_their_leftover_error(self):
    result = run("RESULT.update(blocks.solve_equations(['x**2 + 1 = 0'], {'x': 'dimensionless'}, {}).values)")
    self.assertEqual(result.status, "did not converge")
    self.assertGreater(result.residual, 0.5)

  def test_a_script_error_shows_only_the_scripts_own_lines(self):
    result = run("a = 1\nb = a / 0")
    self.assertEqual(result.status, "script error")
    self.assertIn('File "<script>", line 2', result.error)
    self.assertNotIn("child.py", result.error)

  def test_the_network_other_programs_and_writes_outside_are_refused(self):
    for script in ("import socket\nsocket.create_connection(('example.com', 80))",
                   "import subprocess\nsubprocess.run(['ls'])",
                   "import os\nos.system('ls')",
                   "open('/tmp/outside_solve.txt', 'w').write('x')",
                   "import ctypes\nctypes.CDLL(None)"):
      result = run(script)
      self.assertEqual(result.status, "script error", script)
      self.assertIn("not allowed in solve", result.error, script)
    inside = run("open('note.txt', 'w').write('x')\nRESULT['n'] = Q(1, 'dimensionless')")
    self.assertEqual(inside.status, "ok", inside.error)                 # its own folder is fine

  def test_a_script_over_its_time_is_stopped(self):
    result = run("while True:\n  pass", wall_sec=3, cpu_sec=2)
    self.assertEqual(result.status, "timed out")

  def test_the_scripts_environment_holds_no_harness_settings(self):
    os.environ["V6_SECRET_FOR_TEST"] = "x"
    result = run("import os\nRESULT['keys'] = ','.join(sorted(os.environ))")
    self.assertNotIn("V6_SECRET_FOR_TEST", result.results["keys"]["text"])


if __name__ == "__main__":
  unittest.main()
