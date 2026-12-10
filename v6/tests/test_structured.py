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

"""XML and JSON files as searchable text (PRD-11 item 12), and the run's call limit (D-31)."""

import os
import tempfile
import unittest

from v6.entities import LoopSettings
from v6.intake.converters import converter_for, structured
from v6.memory.entities import Document


def convert(name: str, text: str):
  path = os.path.join(tempfile.mkdtemp(), name)
  with open(path, "w") as f:
    f.write(text)
  return structured.convert(path, Document(path=name, kind=name.rsplit(".", 1)[1], size=len(text)))


class StructuredTest(unittest.TestCase):

  def test_json_keys_and_values_sit_together_on_a_line(self):
    out = convert("settings.json", '{"breaker": {"pickup_a": 640, "delay_s": 0.3}}')
    self.assertIn('"pickup_a": 640', out.pages[0].text)
    self.assertIs(converter_for("a/b/settings.json"), structured)

  def test_xml_elements_with_their_attributes_and_text(self):
    out = convert("plan.xml", '<plan xmlns="urn:x"><circuit id="W01" kV="13.8">feeder one</circuit></plan>')
    self.assertEqual(out.pages[0].text.splitlines(), ["plan", '  circuit id="W01" kV="13.8": feeder one'])

  def test_a_file_that_will_not_parse_is_kept_as_text(self):
    self.assertEqual(convert("broken.json", "{not json").pages[0].text, "{not json")

  def test_a_run_has_no_call_cap_only_money_and_time(self):
    settings = LoopSettings()
    self.assertFalse(hasattr(settings, "max_calls"))                       # D-60
    self.assertEqual((settings.work_stop_sec, settings.run_end_sec), (4.25 * 3600, 4.5 * 3600))


if __name__ == "__main__":
  unittest.main()
