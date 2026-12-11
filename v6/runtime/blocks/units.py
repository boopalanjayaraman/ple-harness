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

"""Units (PRD-10 requirement 1): every number carries a unit; quantities convert to base SI for solving and to the
unit a deliverable asks for; a mismatch raises pint's DimensionalityError, which solve reports as a unit error."""

from __future__ import annotations

import pint

# Currencies, which pint doesn't know: each its own dimension, so no currency converts into another silently (an
# exchange rate is the task's, recorded as a fact).
CURRENCIES = ("USD", "EUR", "GBP", "CAD", "AUD", "INR", "JPY", "CNY", "CHF", "NZD", "SGD", "AED", "SAR", "ZAR")

ureg = pint.UnitRegistry()
for _code in CURRENCIES:
  ureg.define(f"{_code} = [currency_{_code.lower()}]")
# Counting units estimates use, as pure numbers: an item, a lump sum.
ureg.define("each = 1 = ea = EA")
ureg.define("lump_sum = 1 = LS")
Q = ureg.Quantity


def known_unit(text: str) -> bool:
  """True when the units registry knows the unit ("A", "ft", "USD/h", "kV")."""
  try:
    ureg.Unit(str(text).strip())
    return True
  except Exception:  # pylint: disable=broad-except
    return False
