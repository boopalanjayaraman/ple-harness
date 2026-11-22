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

"""Stage 3: the requirement ledger (which rules bind which item, and who must answer each).

Code only. build(): one entry per kept rule from current documents at the levels that bind the project, with the items
it binds. assign(): after planning, each entry goes to the work package whose items and topics match it best. The
answers (written by the work packages) make the register.
"""

from __future__ import annotations

import re

from ..records import KnowledgeBase, LedgerEntry, Plan, RequirementLedger, TaskSpec
from .base import Stage

BINDING_LEVELS = ("governing", "adopted code", "project data", "cited code")


def words(s: str) -> set[str]:
  return {w[:-1] if w.endswith("s") and len(w) > 4 else w for w in re.findall(r"[a-z][a-z0-9-]{2,}", (s or "").lower())}


class LedgerStage(Stage):
  name = "3-ledger"

  def build(self, kb: KnowledgeBase, spec: TaskSpec) -> RequirementLedger:
    led = RequirementLedger()
    item_words = {i.id: words(i.description) - {"from", "the", "and", "to"} for i in spec.items}
    for rid, r in kb.rules.items():
      if r.level not in BINDING_LEVELS or kb.documents[r.doc_id].status != "current":
        continue
      text = " ".join([r.statement, r.quote, r.condition, " ".join(r.applies_to)])
      named = [i.id for i in spec.items if re.search(r"(?<![\w-])" + re.escape(i.id) + r"(?![\w-])", text)]
      if not named:     # an item described in the rule by its endpoints or name ("the gate house feeder")
        tw = words(text)
        named = [i for i, w in item_words.items() if len(w & tw) >= 2]
      eid = f"REQ-{len(led.entries) + 1:03d}"
      led.entries[eid] = LedgerEntry(id=eid, rule_id=rid, items=named or ["*"])
    return led

  def assign(self, led: RequirementLedger, kb: KnowledgeBase, plan: Plan) -> dict[str, int]:
    """Each entry to the package covering its items whose topics overlap the rule most (else the last package)."""
    counts = {p.id: 0 for p in plan.packages}
    pw = {p.id: words(" ".join(p.topics + [p.goal, p.method] + p.parts)) for p in plan.packages}
    for e in led.entries.values():
      r = kb.rules[e.rule_id]
      rw = words(" ".join(r.applies_to + [r.statement]))
      cands = [p for p in plan.packages if e.items == ["*"] or set(e.items) & set(p.items)] or plan.packages
      best = max(cands, key=lambda p: (len(rw & pw[p.id]), -plan.packages.index(p)))
      e.owner = best.id if rw & pw[best.id] else (cands[-1].id if cands else plan.packages[-1].id)
      counts[e.owner] += 1
    return counts
