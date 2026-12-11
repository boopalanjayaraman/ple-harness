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

"""Equation solver (PRD-10): a set of equations solved for whichever values are unknown, in either direction (the
pipe given the flow, or the flow given the pipe), in base SI.

Decisions:
  - Equations are text: "lhs = rhs" or an expression meaning "= 0"; names are the knowns' and unknowns' names.
  - Knowns are quantities; they go in as base SI magnitudes. Each unknown names the unit its result comes back in;
    it is solved in that unit's base SI unit.
  - Several starting points are tried (the guesses given, then 1, 10, 0.1, 100, 1000); the first that brings every
    equation's leftover error under 1e-6 (relative to the terms' size) wins. Otherwise NotConverged, with the
    smallest leftover error found.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import sympy
from scipy import optimize

from .entities import EquationResult
from .units import Q

STARTS = (1.0, 10.0, 0.1, 100.0, 1000.0)
TOLERANCE = 1e-6


class NotConverged(Exception):
  """No starting point solved the equations; residual is the smallest leftover error found."""

  def __init__(self, residual: float):
    super().__init__(f"did not converge: leftover error {residual:.3g}")
    self.residual = residual


def solve_equations(equations: list[str], unknowns: dict[str, str], knowns: dict[str, Any],
                    guesses: dict[str, float] | None = None) -> EquationResult:
  """The unknowns (name -> the unit wanted) from the equations and the knowns (name -> quantity)."""
  # 1. The equations as expressions equal to zero, with the knowns put in as base SI magnitudes.
  symbols = {name: sympy.Symbol(name) for name in [*knowns, *unknowns]}
  values = {symbols[n]: float(Q(v).to_base_units().magnitude) for n, v in knowns.items()}
  expressions = []
  for text in equations:
    left, _, right = text.partition("=")
    expression = sympy.sympify(f"({left}) - ({right})" if right else left, locals=symbols)
    expressions.append(expression.subs(values))
  names = list(unknowns)
  residuals = sympy.lambdify([symbols[n] for n in names], expressions, "numpy")

  # 2. Each starting point in turn, until one solves every equation.
  def errors(x: np.ndarray) -> np.ndarray:
    return np.asarray(residuals(*x), dtype=float)
  best = float("inf")
  starts = ([float((guesses or {}).get(n, 1.0)) for n in names],) + tuple([s] * len(names) for s in STARTS)
  for start in starts:
    found = optimize.least_squares(errors, np.asarray(start, dtype=float))
    scale = max(1.0, float(np.max(np.abs(found.x))))
    leftover = float(np.max(np.abs(errors(found.x)))) if expressions else 0.0
    best = min(best, leftover)
    if leftover <= TOLERANCE * scale:
      # 3. Each unknown back in the unit asked for.
      result = {n: Q(float(x), Q(1, unknowns[n]).to_base_units().units).to(unknowns[n]) for n, x in zip(names, found.x)}
      return EquationResult(values=result, residual=leftover)
  raise NotConverged(best)
