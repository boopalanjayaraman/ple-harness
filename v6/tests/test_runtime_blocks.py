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

"""PRD-10's building blocks, each on a small synthetic case with a known answer."""

import datetime
import os
import tempfile
import unittest

import openpyxl
import pint

from v6.runtime import blocks
from v6.runtime.blocks import Q


class BlocksTest(unittest.TestCase):

  def test_units_convert_and_a_mismatch_fails_loudly(self):
    self.assertAlmostEqual(Q(12, "in").to("ft").magnitude, 1.0)
    with self.assertRaises(pint.DimensionalityError):
      Q(3, "A").to("ft")
    self.assertTrue(blocks.known_unit("kV"))
    self.assertFalse(blocks.known_unit("furlongz"))

  def test_the_same_equations_solve_forward_and_inverse(self):
    # Flow through a pipe: q = v * pi * d**2 / 4.
    equations = ["q = v * 3.141592653589793 * d**2 / 4"]
    forward = blocks.solve_equations(equations, {"q": "m**3/s"}, {"v": Q(2, "m/s"), "d": Q(100, "mm")})
    self.assertAlmostEqual(forward.values["q"].magnitude, 0.015708, places=5)
    inverse = blocks.solve_equations(equations, {"d": "mm"}, {"v": Q(2, "m/s"), "q": Q(0.015708, "m**3/s")},
                                     guesses={"d": 0.1})
    self.assertAlmostEqual(inverse.values["d"].magnitude, 100.0, places=1)

  def test_no_solution_reports_the_leftover_error(self):
    with self.assertRaises(blocks.NotConverged) as raised:
      blocks.solve_equations(["x**2 + 1 = 0"], {"x": "dimensionless"}, {})
    self.assertGreater(raised.exception.residual, 0.5)

  def test_each_lookup_rule_and_no_interpolation_unless_asked(self):
    table = [{"size": 10, "rating": 100}, {"size": 20, "rating": 180}, {"size": 40, "rating": 300}]
    self.assertEqual(blocks.lookup(table, "size", 20, "rating").value, 180)
    self.assertEqual(blocks.lookup(table, "size", 25, "rating", "next_higher").value, 300)
    self.assertEqual(blocks.lookup(table, "size", 25, "rating", "next_lower").value, 180)
    self.assertAlmostEqual(blocks.lookup(table, "size", 30, "rating", "interpolate").value, 240.0)
    with self.assertRaises(LookupError):
      blocks.lookup(table, "size", 25, "rating")                       # exact: never interpolated
    with self.assertRaises(LookupError):
      blocks.lookup(table, "size", 50, "rating", "interpolate")         # outside the table

  def test_catalog_selection_says_which_rule_removed_the_last_rows(self):
    rows = [{"size": 1, "amps": 100, "cost": 5}, {"size": 2, "amps": 150, "cost": 7}, {"size": 3, "amps": 200, "cost": 9}]
    best = blocks.select(rows, {"carries 140 A": lambda r: r["amps"] >= 140}, "cost")
    self.assertEqual((best.row["size"], best.passed), (2, 2))
    with self.assertRaises(blocks.NoneLeft) as raised:
      blocks.select(rows, {"carries 140 A": lambda r: r["amps"] >= 140, "costs under 6": lambda r: r["cost"] < 6}, "cost")
    self.assertEqual((raised.exception.rule, raised.exception.removed), ("costs under 6", 2))

  def test_optimisation_picks_the_cheapest_choice_within_the_limits(self):
    groups = {"a": [{"cost": 10, "width": 5}, {"cost": 20, "width": 1}], "b": [{"cost": 10, "width": 5},
                                                                               {"cost": 30, "width": 1}]}
    self.assertEqual(blocks.choose(groups).choice, {"a": 0, "b": 0})
    limited = blocks.choose(groups, {"width": 6})
    self.assertEqual((limited.choice, limited.cost), ({"a": 1, "b": 0}, 30.0))

  def test_a_workbooks_formulas_are_evaluated(self):
    path = os.path.join(tempfile.mkdtemp(), "book.xlsx")
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Calc"
    sheet["A1"], sheet["A2"], sheet["A3"], sheet["A4"] = 2, 3, "=A1*A2+1", "=SUM(A1:A3)"
    book.save(path)
    self.assertEqual(blocks.evaluate_workbook(path, ["Calc!A3", "A4"]), {"Calc!A3": 7.0, "A4": 12.0})
    # A cell formatted as a date comes back as a date, as the workbook shows it.
    sheet["B1"], sheet["B2"] = datetime.datetime(2026, 1, 5), "=B1+3"
    sheet["B2"].number_format = "yyyy-mm-dd"
    book.save(path)
    self.assertEqual(blocks.evaluate_workbook(path, ["Calc!B2"]), {"Calc!B2": datetime.datetime(2026, 1, 8)})

  def test_geometry_and_the_cheapest_path_around_blocked_cells(self):
    self.assertAlmostEqual(blocks.distance((0, 0), [(3, -1), (3, 1)]), 3.0)
    self.assertAlmostEqual(blocks.length([(0, 0), (3, 4), (3, 10)]), 11.0)
    self.assertTrue(blocks.inside((1, 1), [(0, 0), (2, 0), (2, 2), (0, 2)]))
    self.assertFalse(blocks.inside([(1, 1), (3, 3)], [(0, 0), (2, 0), (2, 2), (0, 2)]))
    straight = blocks.cheapest_path(5, 3, (0, 1), (4, 1))
    self.assertEqual(straight.cost, 4.0)
    around = blocks.cheapest_path(5, 3, (0, 1), (4, 1), blocked={(2, 1), (2, 2)})
    self.assertEqual((around.cost, (2, 0) in around.path), (6.0, True))
    costly = blocks.cheapest_path(5, 3, (0, 1), (4, 1), blocked={(2, 2)}, extra={(2, 1): 10})
    self.assertEqual(costly.cost, 6.0)                                   # around the crossing, not through it

  def test_properties_come_with_their_units(self):
    density = blocks.fluid_property("D", "Water", T=Q(20, "degC"), P=Q(1, "atm"))
    self.assertAlmostEqual(density.to("kg/m**3").magnitude, 998.2, delta=0.5)
    self.assertAlmostEqual(blocks.constant("standard acceleration of gravity").to("m/s**2").magnitude, 9.80665)


if __name__ == "__main__":
  unittest.main()
