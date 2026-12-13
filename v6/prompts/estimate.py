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

"""Added to the work instructions with the estimate engine on (V6_ESTIMATE, PRD-15)."""

ESTIMATE = """

Price with the estimate engine: build the take-off from the design, take every rate from a recorded requirement or
fact, and apply the markups in the order the estimating basis states. Never type a cost by hand.
- Record the estimating basis as cost-basis requirements: each markup's rate with its base, escalation, the labor
  rate build-up, where equipment and material rates come from, and for life-cycle cost the study period and discount
  rate; each rate you use as a requirement or a fact with its source.
- In solve, give every quantity and rate's record id as an input, then: est = blocks.estimate({{"currency": "USD",
  "alternatives": [{{"name": "A", "work_item": "W01", "permitted": "dec-2", "lines": [{{"code": "...",
  "quantity": "calc-3", "labor_hours_per_unit": "fact-4", "labor_rate": "req-7", "equipment_price": ...,
  "material_price": ..., "subcontract_price": ...}}]}}], "markups": [{{"name": "overhead", "rate": "req-9", "base": "direct"}}, {{"name":
  "profit", "rate": "req-10"}}], "recommend": True}}, INPUTS); RESULT.update(blocks.estimate_records(est)). A markup's
  base is "direct", "running" (the default: the direct cost and every markup before it) or a list of names;
  "life_cycle" adds study_years, discount_rate, escalation and annual costs. A rate naming no record is refused.
  Only an alternative that names in "permitted" a decision you recorded (naming the requirements it meets) can be
  recommended; with none permitted, none is.
- To write it with live formulas, copy the workbook in (files), call blocks.write_estimate(FILES[name], sheet,
  {{header: field}}, est, level="alternative" or "line", key=the key column) and copy it back (outputs: {{name: its
  path}}). Fields: alternative, work_item, labor_hours, labor_cost, equipment, material, subcontract, direct,
  rate:<markup> (a fraction) or rate_pct:<markup> (a percentage), markup:<markup>, total, life_cycle, recommended;
  per line: code, quantity, unit, labor_hours_per_unit, labor_rate, equipment_price, material_price,
  subcontract_price and the costs. Its report lists any formula that doesn't recalculate to the engine's value.
- In pass 1, price each draft with the engine from the rates recorded so far, and state missing rates as
  assumptions."""
