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

"""The estimate engine (PRD-15, D-62): the generic shape of an estimate, filled from the task's records. Nothing about
any task or discipline is in it: which markups, in what order, on what base, are the task's, given in the spec.

The spec (a mapping; every number is a record id among the solve call's inputs, so every number traces):
  currency      "USD"
  alternatives  [{"name", "work_item", "lines": [{"code", "quantity", "labor_hours_per_unit", "labor_rate",
                  "equipment_price", "material_price", "subcontract_price"}]}]   (a line's rates are optional)
  markups       [{"name", "rate", "base"}] in the order the basis applies them; base is "direct" (the direct cost),
                "running" (the direct cost and every markup before it; the default), or a list of "direct" and
                markup names
  life_cycle    optional {"study_years", "discount_rate", "escalation", "annual": [{"name", "cost", "from_year",
                "to_year"}]}: yearly costs escalated, then discounted to present value, added to the total
  recommend     true to recommend, per work item, the permitted alternative with the least life-cycle cost (or
                total); an alternative is permitted when it names, in "permitted", the decision record that permits it
                (a decision naming the requirements it rests on, among the inputs)

Decisions:
  - A rate that names no record among the inputs is refused (EstimateError), as is a labor rate missing where hours
    are given; units are checked (quantity times a unit rate must come out in the currency).
  - A markup rate is a fraction after unit conversion: a record of 9.5 with unit % is 0.095.
  - Only permitted alternatives can be recommended (the cheapest alternative may break a requirement). With a
    recommendation asked and none permitted for a work item, none is made: its record says "none permitted", and
    check ranks it as a gap.
"""

from __future__ import annotations

from typing import Any

from .entities import AlternativeCost, EstimateResult, LineCost, MarkupCost, Traced
from .units import Q

NONE_PERMITTED = "none permitted"
PRICES = (("equipment_price", "equipment"), ("material_price", "material"), ("subcontract_price", "subcontract"))


class EstimateError(Exception):
  """An estimate that can't be priced as given: a rate with no record, a missing rate, a markup with no base."""


def value_of(ref: Any, inputs: dict[str, Any], where: str) -> Any:
  """The quantity a record id stands for among the inputs; refused when it names no record."""
  if not isinstance(ref, str) or ref not in inputs:
    raise EstimateError(f"{where} names no record: {ref!r} is not among the solve call's inputs")
  if isinstance(inputs[ref], str):
    raise EstimateError(f"{where}: {ref} is a text, not a number")
  return inputs[ref]


def price_line(line: dict[str, Any], inputs: dict[str, Any], currency: str, where: str) -> LineCost:
  """One take-off line: its labor, equipment, material and subcontract costs from its unit rates."""
  # 1. The quantity, and the labor (hours per unit times the quantity, at the labor rate).
  quantity = value_of(line.get("quantity"), inputs, f"{where} quantity")
  rates, records = {}, {"quantity": line["quantity"]}
  zero = Q(0, currency)
  hours, labor = Q(0, "hour"), zero
  if "labor_hours_per_unit" in line:
    if "labor_rate" not in line:
      raise EstimateError(f"{where} gives labor hours but no labor_rate")
    for name in ("labor_hours_per_unit", "labor_rate"):
      rates[name], records[name] = value_of(line[name], inputs, f"{where} {name}"), line[name]
    hours = (quantity * rates["labor_hours_per_unit"]).to("hour")
    labor = (hours * rates["labor_rate"]).to(currency)

  # 2. Equipment, material and subcontract: the quantity at each unit price given.
  costs = {}
  for price, cost in PRICES:
    if price in line:
      rates[price], records[price] = value_of(line[price], inputs, f"{where} {price}"), line[price]
      costs[cost] = (quantity * rates[price]).to(currency)
  direct = labor + sum(costs.values(), zero)
  return LineCost(code=str(line.get("code", "")), quantity=quantity, rates=rates, records=records, labor_hours=hours,
                  labor_cost=labor, equipment=costs.get("equipment", zero), material=costs.get("material", zero),
                  subcontract=costs.get("subcontract", zero), direct=direct)


def apply_markups(direct: Any, steps: list[dict[str, Any]], inputs: dict[str, Any], currency: str,
                  where: str) -> list[MarkupCost]:
  """Each markup in order: its rate (a fraction) times its base."""
  markups, amounts = [], {"direct": direct}
  for step in steps:
    name = str(step["name"])
    rate = float(value_of(step.get("rate"), inputs, f"{where} markup {name}").to("dimensionless").magnitude)
    base_spec = step.get("base", "running")
    names = (list(amounts) if base_spec == "running" else ["direct"] if base_spec == "direct" else list(base_spec))
    missing = [b for b in names if b not in amounts]
    if missing:
      raise EstimateError(f"{where} markup {name}: its base names {', '.join(missing)}, not applied before it")
    base = sum((amounts[b] for b in names), Q(0, currency))
    amount = (base * rate).to(currency)
    markups.append(MarkupCost(name=name, rate=rate, record=step["rate"], base=base, base_names=names, amount=amount))
    amounts[name] = amount
  return markups


def life_cycle_cost(total: Any, settings: dict[str, Any], inputs: dict[str, Any], currency: str, where: str) -> Any:
  """The total now, plus each yearly cost escalated and discounted to present value over the study period."""
  years = int(value_of(settings["study_years"], inputs, f"{where} study_years").to("year").magnitude)
  discount = float(value_of(settings["discount_rate"], inputs, f"{where} discount_rate").to("dimensionless").magnitude)
  escalation = (float(value_of(settings["escalation"], inputs, f"{where} escalation").to("dimensionless").magnitude)
                if settings.get("escalation") else 0.0)
  present = total
  for item in settings.get("annual", []):
    cost = value_of(item["cost"], inputs, f"{where} {item.get('name', 'annual cost')}").to(currency)
    for year in range(int(item.get("from_year", 1)), min(int(item.get("to_year", years)), years) + 1):
      present = present + cost * (1 + escalation) ** year / (1 + discount) ** year
  return present


def estimate(spec: dict[str, Any], inputs: dict[str, Any]) -> EstimateResult:
  """The estimate priced: every line, each alternative's direct cost, markups in order, total and life-cycle cost,
  and the recommendation when asked."""
  currency = str(spec.get("currency", "USD"))
  alternatives = []
  for alternative in spec["alternatives"]:
    # 1. The lines, then the direct cost.
    where = f"alternative {alternative['name']}"
    lines = [price_line(line, inputs, currency, f"{where} line {line.get('code', n + 1)}")
             for n, line in enumerate(alternative["lines"])]
    direct = sum((line.direct for line in lines), Q(0, currency))

    # 2. The markups in order, the total, and the life-cycle cost when asked.
    markups = apply_markups(direct, spec.get("markups", []), inputs, currency, where)
    total = direct + sum((m.amount for m in markups), Q(0, currency))
    life = life_cycle_cost(total, spec["life_cycle"], inputs, currency, where) if spec.get("life_cycle") else None
    permitted = alternative.get("permitted") or ""
    if permitted and permitted not in inputs:
      raise EstimateError(f"{where} is permitted by {permitted!r}, which is not among the solve call's inputs")
    alternatives.append(AlternativeCost(name=str(alternative["name"]), work_item=str(alternative.get("work_item", "")),
                                        lines=lines, direct=direct, markups=markups, total=total, life_cycle=life,
                                        permitted=str(permitted)))

  # 3. The recommendation: per work item, the permitted alternative with the least life-cycle cost (else total);
  #    "none permitted" when the work item has none.
  recommended = {}
  if spec.get("recommend"):
    for alternative in alternatives:
      recommended.setdefault(alternative.work_item, (NONE_PERMITTED, None))
      best = recommended[alternative.work_item]
      cost = alternative.life_cycle if alternative.life_cycle is not None else alternative.total
      if alternative.permitted and (best[1] is None or cost < best[1]):
        recommended[alternative.work_item] = (alternative.name, cost)
  return EstimateResult(currency=currency, alternatives=alternatives,
                        recommended={k: v[0] for k, v in recommended.items()})


def estimate_records(result: EstimateResult) -> dict[str, Traced]:
  """The estimate as RESULT entries, each a calculation tagged "estimate" naming the records it used: per line its
  costs; per alternative its direct cost, each markup with its base, the total and the life-cycle cost; per work item
  the recommendation."""
  out: dict[str, Traced] = {}
  for alt in result.alternatives:
    used: list[str] = []
    for line in alt.lines:
      ids = list(dict.fromkeys(line.records.values()))
      used += ids
      for name in ("labor_hours", "labor_cost", "equipment", "material", "subcontract", "direct"):
        value = getattr(line, name)
        if value.magnitude or name == "direct":
          out[f"estimate/{alt.name}/line/{line.code}/{name}"] = Traced(value, ids, "estimate")
    used = list(dict.fromkeys(used))
    out[f"estimate/{alt.name}/direct"] = Traced(alt.direct, used, "estimate")
    for markup in alt.markups:
      out[f"estimate/{alt.name}/markup/{markup.name}/base"] = Traced(markup.base, used, "estimate")
      out[f"estimate/{alt.name}/markup/{markup.name}"] = Traced(markup.amount, [markup.record], "estimate")
    out[f"estimate/{alt.name}/total"] = Traced(alt.total, used + [m.record for m in alt.markups], "estimate")
    if alt.life_cycle is not None:
      out[f"estimate/{alt.name}/life_cycle"] = Traced(alt.life_cycle, used, "estimate")
    out[f"estimate/{alt.name}/permitted"] = Traced(alt.permitted or "no", [alt.permitted] if alt.permitted else [],
                                                   "estimate")
  permits = {a.name: a.permitted for a in result.alternatives}
  for work_item, name in result.recommended.items():
    out[f"estimate/{work_item or 'task'}/recommended"] = Traced(name, [permits[name]] if permits.get(name) else [],
                                                                "estimate")
  return out
