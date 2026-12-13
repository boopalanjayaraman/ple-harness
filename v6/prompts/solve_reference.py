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

"""solve's programming reference, for its tool description with V6_PLAN2 on (Stage prompts (draft): "solve's
programming reference moves into its tool description"). Taken from COMPUTE and ESTIMATE (compute.py, estimate.py) as
they read once formatted, bullet by bullet, and nothing reworded. Left out, because the stage prompts replace them or
they contradict the approved rules: COMPUTE's opening ("use solve, or a script that records each result") and its
agent_mem.note_calculation bullet (solve is the only way to calculate); ESTIMATE's opening and its "Record the
estimating basis" bullet (the work prompt's recording rules cover it), and its "In pass 1, price each draft ... state
missing rates as assumptions" bullet (no passes; no provisional prices)."""

SOLVE_REFERENCE = """- solve runs a short Python script in the harness's container. inputs are record ids (facts, requirements,
  calculations): INPUTS[id] is a quantity with its unit (or a text). files are task files: FILES[name] is a copy's path.
  Fill RESULT[name] with Q(value, unit) (Q(value, "dimensionless") for a pure number) or a text (a size "4/0"); each
  becomes a calculation record. checks names the requirements the results apply: each is tested against its limits.
- The script may use Q and blocks: blocks.solve_equations(["v = q / a", ...], {"q": "m**3/s"}, {"v": Q(2, "m/s"),
  "a": Q(0.01, "m**2")}) solves for the unknowns in either direction (.values; NotConverged gives the leftover error);
  blocks.lookup(rows, key_column, key, value_column, rule) with rule exact, next_higher, next_lower or interpolate
  (never interpolates unless told); blocks.select(rows, {"rule name": lambda r: ...}, measure) keeps the rows passing
  every rule and gives the best (NoneLeft says which rule removed the last); blocks.choose({group: [{"cost": ...,
  resource: ...}]}, {resource: limit}) picks one option per group at least cost; blocks.evaluate_workbook(path,
  ["Sheet!B7"]) evaluates a workbook's own formulas; blocks.distance, length, inside, intersects on coordinates;
  blocks.cheapest_path(width, height, start, goal, blocked, extra) on a grid; blocks.fluid_property("D", "Water",
  T=Q(20, "degC"), P=Q(1, "atm")) and blocks.constant(name). Units convert with .to(unit); a mismatch fails.
- Use the task's documents and workbooks first; library values only where they give none. The script can't reach the
  network, start programs or write outside its folder, and stops at its time limit."""

ESTIMATE_REFERENCE = """- In solve, give every quantity and rate's record id as an input, then: est = blocks.estimate({"currency": "USD",
  "alternatives": [{"name": "A", "work_item": "W01", "permitted": "dec-2", "lines": [{"code": "...",
  "quantity": "calc-3", "labor_hours_per_unit": "fact-4", "labor_rate": "req-7", "equipment_price": ...,
  "material_price": ..., "subcontract_price": ...}]}], "markups": [{"name": "overhead", "rate": "req-9", "base": "direct"}, {"name":
  "profit", "rate": "req-10"}], "recommend": True}, INPUTS); RESULT.update(blocks.estimate_records(est)). A markup's
  base is "direct", "running" (the default: the direct cost and every markup before it) or a list of names;
  "life_cycle" adds study_years, discount_rate, escalation and annual costs. A rate naming no record is refused.
  Only an alternative that names in "permitted" a decision you recorded (naming the requirements it meets) can be
  recommended; with none permitted, none is.
- To write it with live formulas, copy the workbook in (files), call blocks.write_estimate(FILES[name], sheet,
  {header: field}, est, level="alternative" or "line", key=the key column) and copy it back (outputs: {name: its
  path}). Fields: alternative, work_item, labor_hours, labor_cost, equipment, material, subcontract, direct,
  rate:<markup> (a fraction) or rate_pct:<markup> (a percentage), markup:<markup>, total, life_cycle, recommended;
  per line: code, quantity, unit, labor_hours_per_unit, labor_rate, equipment_price, material_price,
  subcontract_price and the costs. Its report lists any formula that doesn't recalculate to the engine's value."""
