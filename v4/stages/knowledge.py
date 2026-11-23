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

"""Stage 2: the knowledge base (what the documents say).

Code:  extracts every document (text, sheet rows, drawing objects), types each document and its status, and picks
       candidate passages (paragraphs with binding wording or limits; small data tables).
Model: turns each document's passages into rules, following guidelines/rules.md.
Code:  keeps a rule only if its quote is found word for word in the document; sets each rule's level from the
       document's place (governing, adopted code, cited code, other code, project data).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from collections import defaultdict

import rulekit as rk

from ..model import json_block
from ..records import DataTable, Document, Drawing, KnowledgeBase, Quantity, Rule
from .base import Stage

CHUNK_TOKENS = 12000           # passages per model call
DOC_TOKENS = 40000             # most passage tokens taken from one document
TOTAL_TOKENS = 400000          # most passage tokens overall
PARALLEL = 8                   # model calls at a time
SMALL_TABLE = 80               # tables up to this many rows are also offered as passages (data limits)
KIND = {"H00": "superseded", "H01": "code", "H02": "project standard", "H03": "addendum", "H04": "RFI response",
        "H05": "approved submittal", "H06": "scope", "H07": "drawing", "H08": "data", "H09": "cost data",
        "H10": "correspondence", "H11": "template", "H12": "other"}
GOVERNING = {"H02", "H03", "H04", "H05", "H06"}
STATUS_DOCS = {"H03", "H04", "H06", "H10"}   # addenda, RFI responses, scope, correspondence (transmittals): every
                                             # paragraph is a candidate, since status tables carry no "shall"
DATA = {"H07", "H08", "H09"}


def norm(s: str) -> str:
  s = (s or "").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
  s = s.replace("–", "-").replace("—", "-").replace(" ", " ")
  return re.sub(r"\s+", " ", s).strip().lower()


def header_row(rows: list[list]) -> int | None:
  for i, r in enumerate(rows[:40]):
    cells = [c for c in r[1:] if c not in ("", None)]
    if len(cells) >= 2 and all(isinstance(c, str) and not re.fullmatch(r"[-+$(]?\d[\d,.]*%?\)?", c) for c in cells) \
       and i + 1 < len(rows) and len([c for c in rows[i + 1][1:] if c not in ("", None)]) >= 2:
      return i
  return None


class KnowledgeStage(Stage):
  name = "2-knowledge"

  async def run(self, docs_json: dict, until: float, task: str = "") -> KnowledgeBase:
    """task: a short statement of the task (from the TaskSpec) so the model can judge what matters for it."""
    self.task = task
    kb = KnowledgeBase()
    docs = docs_json["documents"]
    dirs = [os.path.dirname(d["path"]) for d in docs]
    common = os.path.commonpath(dirs) if dirs and all(dirs) else ""
    tiers = {}
    for i, d in enumerate(docs, 1):
      did = f"D{i:03d}"
      tier = rk.classify({**d, "path": os.path.relpath(d["path"], common) if common else d["path"]})[0]
      tiers[did] = tier
      st = "superseded" if tier == "H00" else "current"
      kb.documents[did] = Document(id=did, path=d["path"], kind=KIND.get(tier, "other"), status=st,
                                   revision=d.get("revision", ""), note="; ".join(d.get("status_text") or [])[:300])
      pages = rk.read_pages(d)
      if pages:
        kb.texts[did] = "\n".join(t for _, t in pages)
      self.load_records(kb, did, d)
    passages = self.passages(kb, docs, tiers)
    await self.log(f"{len(kb.documents)} documents, {len(kb.tables)} tables, {len(kb.drawings)} drawings; "
                   f"{sum(len(v) for v in passages.values())} candidate passages in {len(passages)} documents "
                   f"(~{sum(len(b[1]) for v in passages.values() for b in v) // 4:,} tokens)")
    await self.extract_rules(kb, passages, tiers, until)
    await self.log(f"{len(kb.rules)} rules kept (quote found), {len(kb.rejected)} rejected (quote not found)")
    return kb

  # ------------------------------------------------------------ code: records
  @staticmethod
  def load_records(kb: KnowledgeBase, did: str, d: dict) -> None:
    rf = d.get("records_file")
    if not rf or not os.path.exists(rf):
      return
    rec = json.load(open(rf))
    base = os.path.basename(d["path"])
    if rec["kind"] == "tables":
      for t in rec["tables"]:
        rows = t["rows"]
        if not rows:
          continue
        h = header_row(rows)
        cols = [str(c) if c not in ("", None) else f"col{j}" for j, c in enumerate(rows[h][1:], 1)] if h is not None \
            else [f"col{j}" for j in range(1, max(len(r) for r in rows))]
        body = rows[h + 1:] if h is not None else rows
        notes = [" ".join(str(c) for c in r[1:] if c not in ("", None)) for r in rows[:h]] if h else []
        tid = f"T{len(kb.tables) + 1:03d}"
        kb.tables[tid] = DataTable(id=tid, doc_id=did, name=base + (f" / {t['sheet']}" if t["sheet"] else ""),
                                   columns=cols, note=" | ".join(notes)[:500],
                                   rows=[{cols[j - 1] if j - 1 < len(cols) else f"col{j}": v
                                          for j, v in enumerate(r[1:], 1) if v not in ("", None)} for r in body])
    elif rec["kind"] == "drawing":
      layers = defaultdict(list)
      for o in rec["objects"]:
        layers[o.get("layer", "")].append({k: v for k, v in o.items() if k != "layer"})
      gid = f"G{len(kb.drawings) + 1:02d}"
      kb.drawings[gid] = Drawing(id=gid, doc_id=did, units=rec.get("units", ""), layers=dict(layers))

  # ------------------------------------------------------------ code: candidate passages
  def passages(self, kb: KnowledgeBase, docs: list, tiers: dict) -> dict[str, list[tuple[str, str]]]:
    """doc id -> [(passage id, text)]: paragraphs with binding wording or a limit, from current documents. Codes
    (public standards) are taken only where the project's governing documents cite them."""
    cited = set()
    for did, t in tiers.items():
      if t in GOVERNING and did in kb.texts:
        for m in rk.XREF.finditer(kb.texts[did]):
          cited.add(rk.ident(m.group(0)))
    out, total = {}, 0
    order = sorted(kb.documents, key=lambda k: (0 if tiers[k] in GOVERNING or tiers[k] in STATUS_DOCS else
                                                1 if tiers[k] == "H01" else 2 if tiers[k] in DATA else 3, k))
    for did in order:
      doc = kb.documents[did]
      t = tiers[did]
      if doc.status != "current" or t == "H11" or did not in kb.texts:
        continue
      if t == "H01" and not any(c and c in rk.ident(doc.path) for c in cited):
        continue                                   # a code no project document cites
      d = next(x for x in docs if x["path"] == doc.path)
      blocks, size = [], 0
      for sec in rk.sections_of(d, rk.strip_running(rk.read_pages(d))):
        for k, text in enumerate(rk.clause_blocks(sec["lines"])):
          sents = rk.split_sentences(text)
          if t not in STATUS_DOCS and not any(rk.classify_sentence(s)[0] for s in sents):
            continue
          pid = f"{did}.{sec['number'] or 'p' + str(sec['page'])}.{k}"
          blocks.append((pid, f"[{sec['number'] or 'page ' + str(sec['page'])} {sec['title'][:60]}] {text}"))
          size += len(text) // 4
          if size > DOC_TOKENS:
            break
        if size > DOC_TOKENS:
          break
      for tid, tb in kb.tables.items():            # small data tables: values the design must use or respect
        if tb.doc_id == did and t in DATA and len(tb.rows) <= SMALL_TABLE:
          txt = f"[table {tb.name}; columns {', '.join(map(str, tb.columns))}] " + " / ".join(
              "; ".join(f"{k}={v}" for k, v in r.items()) for r in tb.rows)
          blocks.append((f"{did}.{tid}", txt[:6000]))
          size += min(len(txt), 6000) // 4
      if blocks and total + size <= TOTAL_TOKENS:
        out[did] = blocks
        total += size
    return out

  # ------------------------------------------------------------ model: rules, then code: quote check
  async def extract_rules(self, kb: KnowledgeBase, passages: dict, tiers: dict, until: float) -> None:
    jobs = []
    for did, blocks in passages.items():
      chunk, size = [], 0
      for b in blocks:
        if chunk and size + len(b[1]) // 4 > CHUNK_TOKENS:
          jobs.append((did, chunk))
          chunk, size = [], 0
        chunk.append(b)
        size += len(b[1]) // 4
      if chunk:
        jobs.append((did, chunk))
    sem = asyncio.Semaphore(PARALLEL)
    cited_secs = self.cited_sections(kb, tiers)

    async def one(did, chunk):
      async with sem:
        doc = kb.documents[did]
        body = "\n\n".join(f"<{pid}> {text}" for pid, text in chunk)
        prompt = (f"## The task these rules are for\n{self.task}\n\n"
                  f"## Document {did}: {os.path.basename(doc.path)} ({doc.kind}, {doc.status})\n\n## Passages\n{body}")
        reply = await self.ctx.model.ask(self.ctx.guideline("rules"), prompt, f"{self.name} {did}", until)
        return did, chunk, json_block(reply)

    for did, chunk, d in await asyncio.gather(*[one(did, ch) for did, ch in jobs]):
      text = {pid: norm(t) for pid, t in chunk}
      whole = norm(kb.texts.get(did, ""))
      for r in d.get("rules") or []:
        q = norm(str(r.get("quote", "")))
        if len(q) < 12 or not (q in text.get(str(r.get("block")), "") or q in whole):
          kb.rejected.append({"doc": did, **{k: r.get(k) for k in ("block", "quote", "statement")}})
          continue
        rid = f"R{len(kb.rules) + 1:04d}"
        qty = r.get("quantity") if isinstance(r.get("quantity"), dict) else None
        kb.rules[rid] = Rule(
            id=rid, doc_id=did, clause=str(r.get("clause") or ""), quote=str(r["quote"]), statement=str(r.get("statement") or ""),
            kind=str(r.get("kind") or "requirement"), applies_to=[str(a) for a in r.get("applies_to") or []],
            quantity=Quantity(**{k: str(qty.get(k, "")) for k in ("value", "unit", "comparator")}) if qty else None,
            condition=str(r.get("condition") or ""), relevance=str(r.get("relevance") or ""),
            level=self.level(did, str(r.get("clause") or ""), tiers, cited_secs, rk.ident(kb.documents[did].path)),
            verified=True)

  @staticmethod
  def cited_sections(kb: KnowledgeBase, tiers: dict) -> dict[str, set]:
    """Code document ident -> section numbers the governing documents cite."""
    out = defaultdict(set)
    for did, t in tiers.items():
      if t in GOVERNING and did in kb.texts:
        for s in rk.split_sentences(kb.texts[did]):
          for ref, sec in rk.parse_cites(s)[1]:
            if sec:
              out[rk.ident(ref)].add(sec.lower())
    return out

  @staticmethod
  def level(did: str, clause: str, tiers: dict, cited_secs: dict, doc_ident: str) -> str:
    t = tiers[did]
    if t in GOVERNING:
      return "governing"
    if t in DATA:
      return "project data"
    if t == "H01":
      secs = set().union(*[v for k, v in cited_secs.items() if k and k in doc_ident]) if cited_secs else set()
      c = clause.lower().lstrip("§ ")
      return "adopted code" if c and any(c == s or c.startswith(s + ".") or c.startswith(s + "-") for s in secs) \
          else "cited code"
    return "other"
