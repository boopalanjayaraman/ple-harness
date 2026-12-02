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

"""The DXF converter, on a small synthetic drawing: layers, lines, polylines (both kinds) with coordinates, text with
positions, and the entities not kept counted."""

import os
import tempfile
import unittest

from v6.intake.converters import dxf
from v6.memory.entities import Document

# The drawing as group-code pairs, one pair per two tokens ("_" stands for a space inside a text value).
PAIRS = """0 SECTION 2 TABLES 0 TABLE 2 LAYER 0 LAYER 2 E-POWER 0 LAYER 2 E-TEXT 0 ENDTAB 0 ENDSEC
0 SECTION 2 ENTITIES
0 LINE 8 E-POWER 10 0.0 20 0.0 11 120.5 21 0.0
0 LWPOLYLINE 8 E-POWER 90 3 10 0.0 20 0.0 10 50.0 20 0.0 10 50.0 20 30.0
0 POLYLINE 8 E-POWER 10 0.0 20 0.0 0 VERTEX 8 E-POWER 10 1.0 20 2.0 0 VERTEX 8 E-POWER 10 3.0 20 4.0 0 SEQEND
0 TEXT 8 E-TEXT 10 12.5 20 7.25 1 MH-3
0 MTEXT 8 E-TEXT 10 40.0 20 9.0 11 1.0 21 0.0 1 {\\fArial;DUCT_BANK\\PSEE_NOTE_4}
0 CIRCLE 8 E-POWER 10 5.0 20 5.0 40 2.0
0 ENDSEC 0 EOF"""
DRAWING = "\n".join(t.replace("_", " ") for t in PAIRS.split()) + "\n"


class DxfTest(unittest.TestCase):

  def convert(self):
    path = os.path.join(tempfile.mkdtemp(), "E-101.dxf")
    with open(path, "w") as f:
      f.write(DRAWING)
    return dxf.convert(path, Document(path="E-101.dxf", kind="dxf", size=len(DRAWING)))

  def test_lines_and_polylines_with_their_coordinates(self):
    shapes = {g.kind: g for g in self.convert().geometry if g.kind not in ("TEXT", "MTEXT")}
    self.assertEqual(shapes["LINE"].coordinates, [[0.0, 0.0], [120.5, 0.0]])
    self.assertEqual(shapes["LWPOLYLINE"].coordinates, [[0.0, 0.0], [50.0, 0.0], [50.0, 30.0]])
    self.assertEqual(shapes["POLYLINE"].coordinates, [[1.0, 2.0], [3.0, 4.0]])
    self.assertEqual({g.layer for g in shapes.values()}, {"E-POWER"})

  def test_text_with_its_position_and_plain_wording(self):
    texts = [(g.coordinates, g.attributes["text"]) for g in self.convert().geometry if g.attributes]
    self.assertEqual(texts, [([[12.5, 7.25]], "MH-3"), ([[40.0, 9.0]], "DUCT BANK\nSEE NOTE 4")])

  def test_pages_give_the_layers_and_the_text_for_search(self):
    out = self.convert()
    first = out.pages[0].text
    self.assertIn("5 entities kept on 2 layers; not kept: CIRCLE 1", first)
    self.assertIn("layer E-POWER: 1 line, 1 lwpolyline, 1 polyline", first)
    self.assertIn("[E-TEXT] (12.50, 7.25) MH-3", out.pages[1].text)


if __name__ == "__main__":
  unittest.main()
