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

"""The retrieval layer: everything that fetches context for a model call goes through a Retriever.

Stages never search the knowledge base themselves. They ask a Retriever for:
  overview()                     the project overview for the planner (documents, tables, drawings)
  families()                     what the rules govern, with counts (planner, reviewer)
  rules_for(query, limit)        index lines of rules relevant to a work package's topics
  data_for(query, limit)         index lines of data tables and drawing layers relevant to them
  find(query, kind, limit)       the work package's search tool
  get(id, start)                 the work package's "show me this one in full" tool

KeywordRetriever (here) ranks by shared words. A different implementation (e.g. a GraphRetriever that follows links
rule -> thing -> item) only has to provide the same six methods; select it with V4_RETRIEVER. compare.py shows what
two retrievers return for the same saved records, side by side.
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter

from .records import DesignStore, KnowledgeBase, RequirementLedger


def words(s: str) -> set[str]:
  return {w[:-1] if w.endswith("s") and len(w) > 4 else w for w in re.findall(r"[a-z][a-z0-9-]{2,}", (s or "").lower())}


class Retriever:
  """The interface. Subclasses implement the six methods; they only read the knowledge base, ledger and store."""
  name = "base"

  def __init__(self, kb: KnowledgeBase, ledger: RequirementLedger | None = None, store: DesignStore | None = None):
    self.kb, self.ledger, self.store = kb, ledger or RequirementLedger(), store or DesignStore()

  def overview(self) -> str:
    raise NotImplementedError

  def families(self, top: int = 40) -> str:
    raise NotImplementedError

  def rules_for(self, query: str, limit: int = 30) -> list[str]:
    raise NotImplementedError

  def data_for(self, query: str, limit: int = 20) -> list[str]:
    raise NotImplementedError

  def find(self, query: str, kind: str = "all", limit: int = 30) -> str:
    raise NotImplementedError

  def get(self, key: str, start: int = 0) -> str:
    raise NotImplementedError


class KeywordRetriever(Retriever):
  """Ranks rules, tables and drawing layers by the words they share with the query."""
  name = "keyword"

  # ------------------------------------------------------------ for the planner
  def overview(self) -> str:
    kb = self.kb
    L = ["## Project overview", "Documents:"]
    L += [f"- {d.id} {os.path.basename(d.path)} | {d.kind}" + ("" if d.status == "current" else f" | {d.status.upper()}")
          for d in kb.documents.values()]
    L.append("Data tables:")
    L += [f"- {t.id} {t.name} | {len(t.rows)} rows | {', '.join(map(str, t.columns[:10]))}" for t in kb.tables.values()]
    L.append("Drawings: " + "; ".join(f"{g.id} {os.path.basename(kb.documents[g.doc_id].path)} ({len(g.layers)} layers)"
                                      for g in kb.drawings.values()))
    return "\n".join(L)

  def families(self, top: int = 40) -> str:
    c = Counter(a.lower() for r in self.kb.rules.values() for a in r.applies_to[:2])
    return "## Rule families (what the rules govern: number of rules)\n" + "; ".join(f"{k}: {n}" for k, n in c.most_common(top))

  # ------------------------------------------------------------ for a work package
  def _rule_line(self, r) -> str:
    return f"{r.id} [{r.level} {r.kind}] {os.path.basename(self.kb.documents[r.doc_id].path)} {r.clause}: {r.statement[:150]}"

  def rules_for(self, query: str, limit: int = 30) -> list[str]:
    q = words(query)
    hits = [(len(q & words(" ".join(r.applies_to + [r.statement, r.condition]))), r) for r in self.kb.rules.values()]
    hits = [h for h in hits if h[0]]
    hits.sort(key=lambda x: (-x[0], x[1].id))
    return [self._rule_line(r) for _, r in hits[:limit]]

  def data_for(self, query: str, limit: int = 20) -> list[str]:
    q, kb, hits = words(query), self.kb, []
    for t in kb.tables.values():
      if kb.documents[t.doc_id].status != "current":
        continue
      s = len(q & words(t.name + " " + " ".join(map(str, t.columns)) + " " + t.note))
      if s:
        hits.append((s, f"{t.id} [table] {t.name}: {len(t.rows)} rows; columns {', '.join(map(str, t.columns[:12]))}"))
    for g in kb.drawings.values():
      for lay, objs in g.layers.items():
        s = len(q & words(lay.replace("-", " ").replace("_", " ")))
        if s:
          hits.append((s, f"{g.id}:{lay} [drawing layer of {os.path.basename(kb.documents[g.doc_id].path)}] {len(objs)} objects"))
    hits.sort(key=lambda x: -x[0])
    return [h for _, h in hits[:limit]]

  def find(self, query: str, kind: str = "all", limit: int = 30) -> str:
    out = []
    if kind in ("rule", "all"):
      out += self.rules_for(query, limit)
    if kind in ("data", "drawing", "all"):
      out += self.data_for(query, limit)
      if kind == "drawing" and not out:
        out += [f"{g.id}:{lay} [drawing layer] {len(o)} objects" for g in self.kb.drawings.values() for lay, o in g.layers.items()]
    if kind in ("design", "all"):
      out += [f"design:{p} [design] items {', '.join(by)}" for p, by in self.store.rows.items()]
    return "\n".join(out[:limit]) or f"nothing matches '{query}'"

  def get(self, key: str, start: int = 0) -> str:
    kb = self.kb
    if key.startswith("design:"):
      return json.dumps(self.store.rows.get(key[7:], {}), indent=0)[:20000]
    if key in kb.rules:
      r = kb.rules[key]
      d = kb.documents[r.doc_id]
      return json.dumps({"rule": key, "document": os.path.basename(d.path), "status": d.status, "clause": r.clause,
                         "level": r.level, "kind": r.kind, "statement": r.statement, "quote": r.quote,
                         "applies_to": r.applies_to, "quantity": r.quantity.__dict__ if r.quantity else None,
                         "condition": r.condition}, indent=0)
    if key in self.ledger.entries:
      e = self.ledger.entries[key]
      return f"{key}: items {e.items}; owner {e.owner}; answered: {bool(e.answer)}\n" + self.get(e.rule_id)
    if key in kb.tables:
      t = kb.tables[key]
      st = kb.documents[t.doc_id].status
      head = (f"{key} table {t.name} ({'SUPERSEDED: never apply' if st != 'current' else 'current'}); "
              f"{len(t.rows)} rows; columns {t.columns}; notes {t.note}")
      return head + "\n" + "\n".join(json.dumps(r) for r in t.rows[start:start + 40]) + \
          (f"\n(more rows: get with start={start + 40})" if len(t.rows) > start + 40 else "")
    if ":" in key and key.split(":", 1)[0] in kb.drawings:
      g, lay = key.split(":", 1)
      objs = kb.drawings[g].layers.get(lay, [])
      return f"{key}: {len(objs)} objects (units {kb.drawings[g].units})\n" + "\n".join(json.dumps(o)[:300] for o in objs[start:start + 60])
    if key in kb.drawings:
      return f"{key} layers: " + "; ".join(f"{k} ({len(v)})" for k, v in kb.drawings[key].layers.items())
    if key in kb.documents:
      d = kb.documents[key]
      return f"{key} {d.path} | {d.kind} | {d.status} | rev {d.revision} | {d.note}"
    return f"no id {key}"


RETRIEVERS = {"keyword": KeywordRetriever}


def make(name: str, kb: KnowledgeBase, ledger: RequirementLedger | None = None, store: DesignStore | None = None) -> Retriever:
  return RETRIEVERS.get(name or "keyword", KeywordRetriever)(kb, ledger, store)
