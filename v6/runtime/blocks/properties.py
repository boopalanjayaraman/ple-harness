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

"""Physical properties (PRD-10): fluid and material properties (CoolProp) and physical constants (SciPy), instead of
approximate textbook values; the task's documents come first, these are the fallback.

fluid_property takes CoolProp's own names ("D" density, "V" viscosity, "C" heat capacity, "L" conductivity, "H"
enthalpy) and two state quantities (T and P), and gives the value back with its SI unit."""

from __future__ import annotations

from typing import Any

from .units import Q

SI_UNITS = {"D": "kg/m**3", "V": "Pa*s", "C": "J/kg/K", "L": "W/m/K", "H": "J/kg", "S": "J/kg/K", "P": "Pa",
            "T": "K", "Q": "dimensionless"}
STATE_UNITS = {"T": "K", "P": "Pa"}


def fluid_property(name: str, fluid: str, **state: Any) -> Any:
  """A fluid's property at a state, e.g. fluid_property("D", "Water", T=Q(20, "degC"), P=Q(1, "atm"))."""
  from CoolProp.CoolProp import PropsSI  # pylint: disable=import-outside-toplevel
  (a, va), (b, vb) = [(k, float(Q(v).to(STATE_UNITS[k]).magnitude)) for k, v in state.items()]
  return Q(PropsSI(name, a, va, b, vb, fluid), SI_UNITS.get(name, "dimensionless"))


def constant(name: str) -> Any:
  """A physical constant by its CODATA name ("standard acceleration of gravity"), with its unit."""
  from scipy.constants import physical_constants  # pylint: disable=import-outside-toplevel
  value, unit, _ = physical_constants[name]
  return Q(value, unit.replace(" ", "*").replace("^", "**") or "dimensionless")
