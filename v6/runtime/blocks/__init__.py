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

"""The building blocks a `solve` script uses (PRD-10): generic, tested, with no discipline formulas inside.

  units        Q, ureg, known_unit         quantities with units (pint); a mismatch fails loudly
  solver       solve_equations             equations solved for whichever values are unknown (SymPy, SciPy)
  tables       lookup                      a table value by an explicit rule (exact, next higher/lower, interpolate)
  catalog      select                      the best row passing every rule, or which rule removed the last ones
  optimise     choose                      one option per group at least cost within linear limits (SciPy MILP)
  spreadsheet  evaluate_workbook           a workbook's formulas evaluated by a formula engine (formulas)
  geometry     distance, length, inside... distances, clearances, lengths, intersections, containment (Shapely)
  mapsearch    cheapest_path               cheapest path on a grid with blocked and extra-cost cells (networkx)
  properties   fluid_property, constant    fluid properties and physical constants (CoolProp, SciPy)
  estimating   estimate, estimate_records  an estimate from records: lines, direct cost, markups in order, totals,
                                           alternatives, life-cycle cost (PRD-15)
  estimate_writer  write_estimate          the estimate into a workbook sheet, with live formulas (PRD-15)

Imported lazily by name, so a script pays only for the blocks it uses.
"""

from __future__ import annotations

import importlib
from typing import Any

_WHERE = {"Q": "units", "ureg": "units", "known_unit": "units", "solve_equations": "solver", "NotConverged": "solver",
          "lookup": "tables", "select": "catalog", "NoneLeft": "catalog", "choose": "optimise",
          "evaluate_workbook": "spreadsheet", "distance": "geometry", "length": "geometry", "inside": "geometry",
          "intersects": "geometry", "cheapest_path": "mapsearch", "fluid_property": "properties",
          "constant": "properties", "Traced": "entities", "estimate": "estimating", "estimate_records": "estimating", "EstimateError": "estimating",
          "write_estimate": "estimate_writer"}


def __getattr__(name: str) -> Any:
  if name not in _WHERE:
    raise AttributeError(name)
  return getattr(importlib.import_module(f".{_WHERE[name]}", __name__), name)
