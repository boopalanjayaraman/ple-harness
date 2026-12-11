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

"""PRD-15's estimate engine and writer, on a synthetic estimate with known answers."""

import os
import tempfile
import unittest

import openpyxl

from v6.runtime import blocks
from v6.runtime.blocks import Q
from v6.runtime.blocks.estimating import EstimateError

INPUTS = {"calc-1": Q(100, "ft"), "fact-1": Q(0.5, "hour/ft"), "req-1": Q(40, "USD/hour"),
          "fact-2": Q(3, "USD/ft"), "fact-3": Q(10, "USD/ft"), "calc-2": Q(2, "each"), "fact-4": Q(500, "USD/each"),
          "req-2": Q(10, "%"), "req-3": Q(8, "percent"), "req-4": Q(1, "%"),
          "req-5": Q(3, "year"), "req-6": Q(5, "%"), "req-7": Q(2, "%"), "fact-5": Q(100, "USD")}
LINES = [{"code": "TR-1", "quantity": "calc-1", "labor_hours_per_unit": "fact-1", "labor_rate": "req-1",
          "equipment_price": "fact-2", "material_price": "fact-3"},
         {"code": "MH-1", "quantity": "calc-2", "subcontract_price": "fact-4"}]
MARKUPS = [{"name": "overhead", "rate": "req-2", "base": "direct"},
           {"name": "profit", "rate": "req-3"},                                  # running: direct + overhead
           {"name": "bond", "rate": "req-4", "base": ["direct", "profit"]}]


def spec(**more):
  return {"currency": "USD", "alternatives": [{"name": "A", "work_item": "W01", "lines": LINES}],
          "markups": MARKUPS, **more}


class EngineTest(unittest.TestCase):

  def test_lines_direct_cost_and_markups_in_order(self):
    result = blocks.estimate(spec(), INPUTS)
    alt = result.alternatives[0]
    tr, mh = alt.lines
    # TR-1: 50 h at $40 = 2,000; equipment 300; material 1,000. MH-1: subcontract 1,000. Direct 4,300.
    self.assertEqual((tr.labor_hours.magnitude, tr.labor_cost.magnitude, tr.direct.magnitude), (50, 2000, 3300))
    self.assertEqual((mh.subcontract.magnitude, alt.direct.magnitude), (1000, 4300))
    # Overhead 10 % of 4,300 = 430; profit 8 % of 4,730 = 378.4; bond 1 % of (4,300 + 378.4) = 46.784.
    self.assertEqual([round(m.amount.magnitude, 3) for m in alt.markups], [430, 378.4, 46.784])
    self.assertEqual([m.base_names for m in alt.markups], [["direct"], ["direct", "overhead"], ["direct", "profit"]])
    self.assertAlmostEqual(alt.total.magnitude, 5155.184)
    self.assertEqual(str(alt.total.units), "USD")

  def test_a_rate_naming_no_record_is_refused(self):
    with self.assertRaises(EstimateError) as raised:
      blocks.estimate({"alternatives": [{"name": "A", "lines": [{"code": "X", "quantity": "calc-1",
                                                                   "material_price": "fact-99"}]}]}, INPUTS)
    self.assertIn("line X material_price names no record: 'fact-99'", str(raised.exception))
    with self.assertRaises(EstimateError):
      blocks.estimate({"alternatives": [{"name": "A", "lines": [{"code": "X", "quantity": "calc-1",
                                                                   "material_price": 12.5}]}]}, INPUTS)

  def test_life_cycle_cost_matches_a_hand_calculation(self):
    life = {"study_years": "req-5", "discount_rate": "req-6", "escalation": "req-7",
            "annual": [{"name": "upkeep", "cost": "fact-5"}]}
    alt = blocks.estimate(spec(life_cycle=life), INPUTS).alternatives[0]
    hand = 5155.184 + sum(100 * 1.02 ** t / 1.05 ** t for t in (1, 2, 3))
    self.assertAlmostEqual(alt.life_cycle.magnitude, hand, places=6)

  def test_only_a_permitted_alternative_is_recommended(self):
    inputs = {**INPUTS, "dec-1": "A meets the cover and clearance rules", "dec-2": "B meets them"}
    two = spec(recommend=True)
    two["alternatives"][0]["permitted"] = "dec-1"
    two["alternatives"].append({"name": "B", "work_item": "W01", "lines": LINES[1:]})   # cheaper, not permitted
    result = blocks.estimate(two, inputs)
    self.assertEqual(result.recommended, {"W01": "A"})
    two["alternatives"][1]["permitted"] = "dec-2"                                        # now permitted: cheapest wins
    self.assertEqual(blocks.estimate(two, inputs).recommended, {"W01": "B"})
    records = blocks.estimate_records(blocks.estimate(two, inputs))
    self.assertEqual((records["estimate/W01/recommended"].value, records["estimate/W01/recommended"].inputs),
                     ("B", ["dec-2"]))
    self.assertEqual((records["estimate/A/permitted"].value, records["estimate/A/permitted"].inputs), ("dec-1", ["dec-1"]))

  def test_with_none_permitted_there_is_no_recommendation(self):
    result = blocks.estimate(spec(recommend=True), INPUTS)
    self.assertEqual(result.recommended, {"W01": "none permitted"})
    self.assertEqual(blocks.estimate_records(result)["estimate/A/permitted"].value, "no")
    with self.assertRaises(EstimateError):                                # a permitting record not among the inputs
      blocks.estimate({**spec(), "alternatives": [{"name": "A", "lines": LINES, "permitted": "dec-9"}]}, INPUTS)

  def test_estimate_records_name_what_they_used(self):
    records = blocks.estimate_records(blocks.estimate(spec(), INPUTS))
    self.assertEqual(records["estimate/A/line/TR-1/labor_cost"].inputs, ["calc-1", "fact-1", "req-1", "fact-2", "fact-3"])
    self.assertEqual(records["estimate/A/markup/profit"].inputs, ["req-3"])
    self.assertEqual({r.tag for r in records.values()}, {"estimate"})


class WriterTest(unittest.TestCase):

  def book(self, header):
    path = os.path.join(tempfile.mkdtemp(), "study.xlsx")
    book = openpyxl.Workbook()
    book.active.title = "Pricing"
    book.active.append(header)
    book.active.append(["W01"])
    book.save(path)
    return path

  def test_one_row_per_alternative_with_live_formulas_that_recalculate(self):
    header = ["item_id", "labor_cost", "equipment", "material", "subcontract", "direct", "oh_pct", "overhead",
              "profit_pct", "profit", "bond_pct", "bond", "total"]
    path = self.book(header)
    columns = {"labor_cost": "labor_cost", "equipment": "equipment", "material": "material",
               "subcontract": "subcontract", "direct": "direct", "oh_pct": "rate_pct:overhead", "overhead": "markup:overhead",
               "profit_pct": "rate:profit", "profit": "markup:profit", "bond_pct": "rate:bond", "bond": "markup:bond",
               "total": "total"}
    report = blocks.write_estimate(path, "Pricing", columns, blocks.estimate(spec(), INPUTS), key="item_id")
    self.assertEqual((report.rows, report.mismatches), (1, []))
    row = [c.value for c in openpyxl.load_workbook(path)["Pricing"][2]]
    self.assertEqual(row[0], "W01")                                   # written into the work item's own row
    self.assertEqual((row[1], row[5], row[7], row[9], row[11], row[12]),
                     (2000.0, "=B2+C2+D2+E2", "=G2/100*(F2)", "=I2*(F2+H2)", "=K2*(F2+J2)", "=F2+H2+J2+L2"))
    self.assertEqual(row[6], 10.0)                                    # a *_pct field holds a percentage
    self.assertEqual(report.formulas, 5)

  def test_one_row_per_line_with_formulas_from_quantity_and_unit_rates(self):
    header = ["code", "qty", "hrs_per_unit", "rate", "hours", "labor", "eq_price", "equipment", "mat_price",
              "material", "sub_price", "subcontract", "direct"]
    path = self.book(header)
    columns = dict(zip(header, ["code", "quantity", "labor_hours_per_unit", "labor_rate", "labor_hours", "labor_cost",
                                "equipment_price", "equipment", "material_price", "material", "subcontract_price",
                                "subcontract", "direct"]))
    report = blocks.write_estimate(path, "Pricing", columns, blocks.estimate(spec(), INPUTS), level="line", key="code")
    self.assertEqual((report.rows, report.mismatches), (2, []))
    sheet = openpyxl.load_workbook(path)["Pricing"]
    self.assertEqual([sheet.cell(3, n).value for n in (1, 5, 6, 13)], ["TR-1", "=B3*C3", "=E3*D3", "=F3+H3+J3+L3"])

  def test_live_formulas_can_be_left_off(self):
    path = self.book(["item_id", "direct", "total"])
    blocks.write_estimate(path, "Pricing", {"direct": "direct", "total": "total"}, blocks.estimate(spec(), INPUTS),
                          key="item_id", live=False)
    self.assertAlmostEqual(openpyxl.load_workbook(path)["Pricing"]["C2"].value, 5155.184)


if __name__ == "__main__":
  unittest.main()
