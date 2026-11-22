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

"""Compare retrieval implementations on the same saved records (no model calls).

  python -m v4.compare <records folder> [retriever ...] [--out report.md]

The records folder is a run's V4_DIAG_DIR (2-knowledge.json, 3-ledger.json, 4-plan.json, 5-design.json). For every
work package it asks each retriever for the package's rule index and data index, and writes them side by side with
the overlap and with how many of the package's own requirements (from the ledger) each index contains.
"""

from __future__ import annotations

import json
import os
import re
import sys

from . import retrieval
from .records import load_kb, load_ledger, load_plan, load_store


def ids(lines: list[str]) -> list[str]:
  return [m.group(0) for line in lines for m in [re.match(r"[A-Z]+[0-9]+(:[^ ]+)?", line)] if m]


def compare(folder: str, names: list[str]) -> str:
  def rd(n):
    p = os.path.join(folder, n)
    return json.load(open(p)) if os.path.exists(p) else {}
  kb, ledger, plan, store = load_kb(rd("2-knowledge.json")), load_ledger(rd("3-ledger.json")), load_plan(rd("4-plan.json")), \
      load_store(rd("5-design.json"))
  rets = [retrieval.make(n, kb, ledger, store) for n in names]
  L = [f"# Retrieval comparison: {', '.join(r.name for r in rets)}",
       f"{len(kb.rules)} rules, {len(kb.tables)} tables, {len(kb.drawings)} drawings, {len(plan.packages)} packages", ""]
  for pk in plan.packages:
    q = " ".join(pk.topics + [pk.goal])
    own = {e.rule_id for e in ledger.entries.values() if e.owner == pk.id}
    L.append(f"## {pk.id}: {pk.goal[:120]}")
    got = {}
    for r in rets:
      rules, data = r.rules_for(q, 30), r.data_for(q, 25)
      got[r.name] = set(ids(rules + data))
      hit = len(own & set(ids(rules)))
      L.append(f"### {r.name}: {len(rules)} rules ({hit} of the package's {len(own)} requirements), {len(data)} data")
      L += [f"- {x}" for x in rules[:30] + data[:25]]
    if len(rets) > 1:
      a, b = got[rets[0].name], got[rets[1].name]
      L.append(f"overlap {rets[0].name} / {rets[1].name}: {len(a & b)} shared, {len(a - b)} only {rets[0].name}, "
               f"{len(b - a)} only {rets[1].name}")
    L.append("")
  return "\n".join(L)


def main():
  args = sys.argv[1:]
  out = None
  if "--out" in args:
    i = args.index("--out")
    out = args[i + 1]
    del args[i:i + 2]
  text = compare(args[0], args[1:] or ["keyword"])
  if out:
    open(out, "w").write(text)
    print(f"written {out}")
  else:
    print(text)


if __name__ == "__main__":
  main()
