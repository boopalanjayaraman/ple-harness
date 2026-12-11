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

"""Optimisation (PRD-10): one option per group, chosen together at least total cost within linear limits, as a
mixed-integer program (SciPy's milp).

Each option is a mapping with "cost" and its use of each limited resource ({"cost": 120, "width": 3}); limits give
each resource's maximum over the whole choice. No feasible choice raises ValueError.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

from .entities import OptimiseResult


def choose(groups: dict[str, list[dict[str, Any]]], limits: dict[str, float] | None = None) -> OptimiseResult:
  """The cheapest choice of exactly one option in every group, within the limits."""
  # 1. One 0/1 variable per option, in group order.
  options = [(group, n, option) for group, choices in groups.items() for n, option in enumerate(choices)]
  cost = np.array([float(o["cost"]) for _, _, o in options])

  # 2. Exactly one option per group; each resource within its limit.
  constraints = []
  for group in groups:
    row = np.array([1.0 if g == group else 0.0 for g, _, _ in options])
    constraints.append(LinearConstraint(row, 1, 1))
  for resource, most in (limits or {}).items():
    row = np.array([float(o.get(resource, 0)) for _, _, o in options])
    constraints.append(LinearConstraint(row, -np.inf, float(most)))

  # 3. Solved; the chosen option of each group.
  found = milp(cost, constraints=constraints, integrality=np.ones(len(options)), bounds=Bounds(0, 1))
  if not found.success:
    raise ValueError(f"no choice fits the limits: {found.message}")
  choice = {g: n for (g, n, _), x in zip(options, found.x) if x > 0.5}
  return OptimiseResult(choice=choice, cost=float(found.fun))
