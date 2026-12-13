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

"""Added to the work instructions with the computation runtime on (V6_COMPUTE, PRD-10)."""

COMPUTE = """

Calculate in code, never in your head: use solve, or a script that records each result with its unit, inputs and the
requirements it applies. A result that fails a requirement's limits is reported to you at once; fix it or record why.
- solve runs a short Python script in the harness's container. inputs are record ids (facts, requirements,
  calculations): INPUTS[id] is a quantity with its unit (or a text). files are task files: FILES[name] is a copy's path.
  Fill RESULT[name] with Q(value, unit) (Q(value, "dimensionless") for a pure number) or a text (a size "4/0"); each
  becomes a calculation record. checks names the requirements the results apply: each is tested against its limits.
- The script may use Q and blocks: blocks.solve_equations(["v = q / a", ...], {{"q": "m**3/s"}}, {{"v": Q(2, "m/s"),
  "a": Q(0.01, "m**2")}}) solves for the unknowns in either direction (.values; NotConverged gives the leftover error);
  blocks.lookup(rows, key_column, key, value_column, rule) with rule exact, next_higher, next_lower or interpolate
  (never interpolates unless told); blocks.select(rows, {{"rule name": lambda r: ...}}, measure) keeps the rows passing
  every rule and gives the best (NoneLeft says which rule removed the last); blocks.choose({{group: [{{"cost": ...,
  resource: ...}}]}}, {{resource: limit}}) picks one option per group at least cost; blocks.evaluate_workbook(path,
  ["Sheet!B7"]) evaluates a workbook's own formulas; blocks.distance, length, inside, intersects on coordinates;
  blocks.cheapest_path(width, height, start, goal, blocked, extra) on a grid; blocks.fluid_property("D", "Water",
  T=Q(20, "degC"), P=Q(1, "atm")) and blocks.constant(name). Units convert with .to(unit); a mismatch fails.
- Use the task's documents and workbooks first; library values only where they give none. The script can't reach the
  network, start programs or write outside its folder, and stops at its time limit.
- In scripts run with run, record each result with agent_mem.note_calculation(name, result, unit, inputs, script,
  work_item=..., requirements=[...])."""
