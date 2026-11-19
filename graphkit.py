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

"""Task graph builder, harness v3 Stage A (design: ple-research/knowledge/harness-v3-design.md).

Runs in the harness process (needs spaCy), deterministic, no model calls. Input: the instruction and the output
of `engkit.py build` (documents.json, text/, records/) fetched from the task container.

  python graphkit.py spec <instruction.md> [--files DIR]        A1 only: the task specification
  python graphkit.py build --eng DIR --instruction F [--diag]    A1-A5: graph.json (+ diagnostics)
  python graphkit.py query --eng DIR <key> [--depth 1|2]         a node and its neighbours

Every node is a key -> value pair: {"id", "class", "key", "value", "attrs", "source"}. Edges are triples
[from, predicate, to, attrs]. Nothing here is specific to one task: entity types are discovered from the task's
own text; the fixed vocabularies are general English and general document conventions.
"""

import json
import os
import re
import sys
import time
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rulekit as rk  # noqa: E402  general extraction helpers (tiers, sections, clauses, citations)

# numeric libraries under spaCy: one thread each (the harness container has 2 CPUs; oversubscription made parsing
# up to 30x slower in local tests)
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "BLIS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
  os.environ.setdefault(_v, "1")

# ---------------------------------------------------------------- spaCy (loaded once, lazily)
_NLP = None


def nlp():
  global _NLP
  if _NLP is None:
    import spacy
    _NLP = spacy.load("en_core_web_sm", disable=["ner"])
    _NLP.max_length = 3_000_000
  return _NLP


# ---------------------------------------------------------------- graph store
class Graph:
  """Nodes are key-value pairs with a class; edges are (from, predicate, to, attrs) triples."""

  def __init__(self):
    self.nodes, self.edges = {}, []
    self.by_key = defaultdict(set)
    self.counters = Counter()

  def add(self, prefix, cls, key, value=None, attrs=None, source=None, width=5):
    self.counters[prefix] += 1
    nid = f"{prefix}{self.counters[prefix]:0{width}d}"
    self.nodes[nid] = {"id": nid, "class": cls, "key": key, "value": value or {}, "attrs": attrs or {},
                       "source": source or {}}
    if key:
      self.by_key[norm_key(key)].add(nid)
    return nid

  def link(self, a, pred, b, **attrs):
    self.edges.append([a, pred, b, attrs] if attrs else [a, pred, b])

  def dump(self):
    return {"nodes": self.nodes, "edges": self.edges, "keys": {k: sorted(v) for k, v in self.by_key.items()}}


def norm_key(s):
  return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


# ---------------------------------------------------------------- A1: instruction -> task specification
FILE_EXT = r"xlsx|xlsm|csv|tsv|dxf|dwg|md|docx|doc|pdf|json|zip|txt|ifc|png|svg|py|html|xml|ya?ml|pptx|geojson|kml|step|stp"
FILE_RE = re.compile(r"`(/?(?:[\w.~-]+/)*[\w][\w .,()&+-]*?\.(?:" + FILE_EXT + r"))`"        # backticked: may hold spaces
                     r"|(?<![\w/.-])(/?(?:[\w.~-]+/)*[\w][\w.()&+-]*\.(?:" + FILE_EXT + r"))(?![\w])", re.I)
DELIVER_LEMMA = {"save", "deliver", "produce", "return", "submit", "write", "put", "create", "issue", "output", "upload",
                 "provide", "prepare", "draft", "name", "call", "package", "export", "place", "send", "publish", "store"}


def verb_before(sent, char_off):
  """Lemma of the nearest verb before a character offset inside a spaCy sentence ('' if none)."""
  best = ""
  for t in sent:
    if t.idx - sent.start_char >= char_off:
      break
    lead = t.i == sent.start and t.lower_ in DELIVER_LEMMA          # imperative at the start, often mis-tagged
    if lead or (t.pos_ in ("VERB", "AUX") and t.lemma_.lower() not in ("be", "have", "do", "will", "shall", "must", "may", "can")):
      best = t.lemma_.lower()
  return best


def file_of(m):
  return (m.group(1) or m.group(2)).strip()
DIR_RE = re.compile(r"`((?:/?[\w.-]+/)+)`")
DELIVER_VERB = re.compile(r"\b(save|deliver|produce|return|submit|write|put|create|issue|output|upload|provide|prepare|"
                          r"draft|name[sd]?|called|package|export|place)\b", re.I)
HEAD_KIND = [("verifier", r"verifier access|blind variant"),
             ("judging", r"judg|grad|assess|scor|how .* (checked|reviewed|evaluated)|evaluat|what is scored|tolerance"),
             ("deliverable", r"deliver|output|produce|submi|packag|format|schema|what to|expected|answer|register|note|"
                             r"where to put"),
             ("situation", r"situation|background|given|inputs?\b|brief|context|coordinates|goal|objective|concerns?"),
             ("constraint", r"constraint|rule|requirement|licens|attribution")]
DATE_PAT = (r"\b\d{1,2}/\d{1,2}/\d{4}\b|\b(?:19|20)\d\d-\d\d-\d\d\b|\b(?:January|February|March|April|May|June|July|"
            r"August|September|October|November|December)\s+\d{1,2},?\s+\d{4}\b")
DATE_CTX = re.compile(r"(as (?:they stand |of )?(?:at|on|of)|as of|dated|by|before|on|no later than|effective)\s*$", re.I)
BINDING = re.compile(r"\b(must|shall|do not|don't|never|only|exactly|at (?:least|most)|no (?:more|less) than|required|"
                     r"may not|cannot|not exceed|every|each|all)\b", re.I)
ID_RE = re.compile(r"(?<![\w-])([A-Z]{1,4})-?(\d{1,4})(?![\w-])")


def md_sections(text):
  """Splits markdown into sections by headings: [{level, title, text}] (a preamble has level 0)."""
  out, cur = [], {"level": 0, "title": "(preamble)", "lines": []}
  fence = False
  for line in text.splitlines():
    if line.strip().startswith("```"):
      fence = not fence
    m = None if fence else re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", line)
    if m:
      out.append(cur)
      cur = {"level": len(m.group(1)), "title": m.group(2).strip(), "lines": []}
    else:
      cur["lines"].append(line)
  out.append(cur)
  for s in out:
    s["text"] = "\n".join(s.pop("lines")).strip()
  return [s for s in out if s["text"] or s["level"]]


def head_kind(title, parents):
  for t in [title] + parents[::-1]:
    for kind, pat in HEAD_KIND:
      if re.search(pat, t or "", re.I):
        return kind
  return "other"


def corpus_names(files_dir):
  names = set()
  if files_dir and os.path.isdir(files_dir):
    for d, _, fs in os.walk(files_dir):
      for f in fs:
        names.add(f.lower())
  return names


def build_spec(g, text, files_dir=None, names=None):
  """A1. Adds spec nodes to g from the instruction text. Returns the spec summary dict."""
  inputs = names if names is not None else corpus_names(files_dir)
  secs = md_sections(text)
  stack = []
  task = g.add("K", "task", "task", {"text": text}, {"words": len(text.split())}, {"doc": "instruction"})
  title = next((s["title"] for s in secs if s["level"] == 1), "") or (re.split(r"(?<=[.!?])\s", text.strip(), 1)[0][:160])
  g.nodes[task]["value"]["title"] = title
  spec = {"task": task, "title": title, "sections": [], "deliverables": [], "inputs": [], "parts": [], "asks": [],
          "constraints": [], "judging": [], "dates": [], "items": [], "dirs": []}
  deliv = {}                                       # normalised name -> node id
  cur_deliv = None
  for s in secs:
    while stack and stack[-1]["level"] >= s["level"] > 0:
      stack.pop()
    kind = head_kind(s["title"], [x["title"] for x in stack])
    sid = g.add("K", "instruction section", s["title"], {"text": s["text"][:20000]}, {"level": s["level"], "kind": kind},
                {"doc": "instruction"})
    g.link(sid, "part_of", task)
    spec["sections"].append((s["level"], s["title"], kind))
    if s["level"]:
      stack.append(s)

    # deliverables named in a heading ("### 1. `calc_book.xlsx`")
    for m in FILE_RE.finditer(s["title"]):
      name = os.path.basename(file_of(m))
      if name.lower() not in deliv:
        deliv[name.lower()] = g.add("K", "deliverable", name, {"path": file_of(m)}, {"named_in": "heading"},
                                    {"doc": "instruction", "section": s["title"]})
        g.link(deliv[name.lower()], "part_of", task)
      cur_deliv = deliv[name.lower()]

    # files listed as bullets with a description: "- `takeoff.csv` -- one row per ...: `a, b, c`"
    for line in s["text"].splitlines():
      m = re.match(r"^\s*[-*•]\s+`?([\w./-]+\.(?:" + FILE_EXT + r"))`?\s*(?:--|—|–|:|-)\s*(.*)$", line, re.I)
      if m and os.path.basename(m.group(1)).lower() not in inputs:
        name = os.path.basename(m.group(1))
        if name.lower() not in deliv:
          deliv[name.lower()] = g.add("K", "deliverable", name, {"path": m.group(1)}, {"named_in": "list"},
                                      {"doc": "instruction", "section": s["title"], "sentence": line.strip()[:300]})
          g.link(deliv[name.lower()], "part_of", task)
        cols = [c.strip() for b in re.findall(r"`([^`\n]+)`", m.group(2)) for c in b.split(",")]
        cols = [c for c in cols if re.fullmatch(r"[A-Za-z_][\w%/.()-]*", c)]
        if len(cols) >= 2:
          add_part(g, spec, name, cols, line.strip(), s["title"], deliv[name.lower()], deliv)

    for sent in nlp()(s["text"]).sents:
      st = sent.text.strip()
      if not st:
        continue
      # files: deliverable when the sentence asks to save/produce it, or the section is about deliverables,
      # and the file is not one of the task's input files
      for m in FILE_RE.finditer(st):
        path = file_of(m)
        name = os.path.basename(path)
        off = sent.text.find(m.group(0))
        verb = verb_before(sent, off if off >= 0 else len(sent.text))
        out_verb = verb in DELIVER_LEMMA
        if not out_verb and (name.lower() in inputs or (verb and kind != "deliverable")):
          if name not in spec["inputs"]:
            spec["inputs"].append(name)
          continue
        if out_verb or kind == "deliverable":
          if name.lower() not in deliv:
            deliv[name.lower()] = g.add("K", "deliverable", name, {"path": path}, {"named_in": "sentence"},
                                        {"doc": "instruction", "section": s["title"], "sentence": st[:300]})
            g.link(deliv[name.lower()], "part_of", task)
      for m in DIR_RE.finditer(st):
        off = sent.text.find(m.group(0))
        if m.group(1) not in spec["dirs"] and verb_before(sent, off if off >= 0 else 0) in DELIVER_LEMMA:
          spec["dirs"].append(m.group(1))
      for m in re.finditer(DATE_PAT, st):
        ctx = st[max(0, m.start() - 40):m.start()]
        spec["dates"].append({"date": m.group(0), "context": (DATE_CTX.search(ctx).group(1) if DATE_CTX.search(ctx) else ""),
                              "sentence": st[:200]})
      if kind in ("judging", "verifier"):
        nid = g.add("K", "judging rule", st[:80], {"text": st}, {"section": s["title"], "kind": kind}, {"doc": "instruction"})
        g.link(nid, "part_of", task)
        spec["judging"].append(st)
        continue
      root = sent.root
      imperative = root.tag_ == "VB" and not any(c.dep_ in ("nsubj", "nsubjpass", "expl") for c in root.children)
      ask = imperative or "?" in st or re.search(r"\bwhether\b", st, re.I)
      if ask:
        nid = g.add("K", "ask", st[:80], {"text": st}, {"section": s["title"], "imperative": imperative},
                    {"doc": "instruction"})
        g.link(nid, "part_of", task)
        spec["asks"].append(st)
      if BINDING.search(st) and not ask:
        nid = g.add("K", "instruction constraint", st[:80], {"text": st}, {"section": s["title"]}, {"doc": "instruction"})
        g.link(nid, "part_of", task)
        spec["constraints"].append(st)

    # parts of a deliverable (sheets, tables, file layouts) and their columns. Forms seen in instructions:
    #   **Name** — ... `col`, `col` ...          (a bold label with backticked columns in the same paragraph)
    #   Sheet `name`:  then a code block "a, b, c" (the first code block after a label = its columns; later code
    #                                               blocks under the same label = required rows or values)
    #   a markdown table header row | a | b |       (columns of the current label)
    label, label_cols = None, None
    for blk in re.split(r"(```.*?```)", s["text"], flags=re.S):
      if blk.startswith("```"):
        body = blk.strip("`").split("\n", 1)[-1]
        toks = [t for t in re.split(r"[,\s]+", body) if t]
        if len(toks) >= 2 and all(re.fullmatch(r"[A-Za-z_][\w%/.()-]*", t) for t in toks):
          tgt = label or (g.nodes[cur_deliv]["key"] if cur_deliv else None)
          if tgt is None:
            continue
          if label_cols is None:
            label_cols = add_part(g, spec, tgt, toks, body, s["title"], cur_deliv, deliv)
          else:
            g.nodes[label_cols]["value"].setdefault("required_rows", []).extend(toks)
        continue
      for para in re.split(r"\n\s*\n", blk):
        # one paragraph may define several parts: "**A** — `x`, `y`. **B** — `z`."
        labels = list(re.finditer(r"(?:^|(?<=[\s.;]))(?:[-*]\s*)?\*\*([^*\n]{1,80})\*\*\s*(?:[—–:-]|\()", para))
        if labels and not para[:labels[0].start()].strip(" -*"):
          made = False
          for k, lm in enumerate(labels):
            seg = para[lm.start(): labels[k + 1].start() if k + 1 < len(labels) else len(para)]
            cols, values, rows_req = columns_of(seg[lm.end() - lm.start():])
            if cols:
              pid = add_part(g, spec, lm.group(1).strip().strip("`"), cols, seg, s["title"], cur_deliv, deliv)
              if values:
                g.nodes[pid]["value"]["allowed_values"] = values
              if rows_req:
                g.nodes[pid]["value"]["required_rows"] = rows_req
              made = True
          if made:
            continue
        m = re.search(r"\b(?:sheet|tab|worksheet|table|section)\s+`([^`\n]{1,60})`", para, re.I)
        if m:
          label, label_cols = m.group(1), None
        rows = [r for r in para.splitlines() if r.strip().startswith("|")]
        if len(rows) >= 2 and re.match(r"^\|?\s*:?-{3,}", rows[1].strip()):
          hdr = [c.strip().strip("`") for c in rows[0].strip().strip("|").split("|")]
          tgt = label or (g.nodes[cur_deliv]["key"] if cur_deliv else "table")
          add_part(g, spec, tgt, hdr, para, s["title"], cur_deliv, deliv)

  # items: ids that come in a family of 3 or more with the same prefix (C01, C02, ...)
  # (a family = same prefix, same digit count, same separator; "X01 … X07" / "X01 to X07" ranges are expanded)
  fam = defaultdict(set)
  for m in ID_RE.finditer(text):
    fam[(m.group(1), len(m.group(2)), "-" in m.group(0))].add(m.group(0))
  for m in re.finditer(r"`?\b([A-Z]{1,4})(-?)(\d{1,4})`?\s*(?:…|\.\.\.|to|through|–|-)\s*`?\1\2(\d{1,4})\b", text):
    a, b, w = int(m.group(3)), int(m.group(4)), len(m.group(3))
    if 0 < b - a <= 200 and len(m.group(4)) == w:
      for k in range(a, b + 1):
        fam[(m.group(1), w, m.group(2) == "-")].add(f"{m.group(1)}{m.group(2)}{k:0{w}d}")
  for (pre, _, _), ids in sorted(fam.items()):
    if len(ids) >= 3:
      for i in sorted(ids):
        nid = g.add("K", "item", i, {}, {"family": pre}, {"doc": "instruction"})
        g.link(nid, "part_of", task)
      spec["items"].append((pre, sorted(ids)))
  books = [n for n in deliv.values() if re.search(r"\.(xlsx|xlsm)$", g.nodes[n]["key"], re.I)]
  if len(books) == 1:
    for i, (name, cols, owner) in enumerate(spec["parts"]):
      if not owner:
        pid = next(k for k, v in g.nodes.items() if v["class"] == "deliverable part" and v["key"] == name)
        g.link(pid, "part_of", books[0])
        spec["parts"][i] = (name, cols, g.nodes[books[0]]["key"] + " (the only workbook)")
  spec["deliverables"] = [(g.nodes[n]["key"], g.nodes[n]["value"]["path"], g.nodes[n]["attrs"]["named_in"]) for n in deliv.values()]
  return spec


def columns_of(para):
  """Backticked column names in a paragraph. Backticks inside parentheses are allowed values of the column before, but
  only when the parenthesis lists nothing else (at most one qualifying word, e.g. "(OSHA `A`/`B`/`C`)"); a parenthesis
  with free text ("(structure ids, or `START` / `END`)", "(`Y` on exactly one row per item)") describes, it does not
  restrict. Backticks after a bare "for" ("`parameter`, `value` for `a`, `b`") are required rows, not columns."""
  cols, values, rows, depth, last, after_for = [], {}, [], 0, None, False
  pend, free, pos = [], [], 0
  for m in re.finditer(r"`([^`\n]{1,60})`|(\()|(\))|\b(for)\b", para):
    if depth:
      free.append(para[pos:m.start()])
    pos = m.end()
    if m.group(2):
      depth += 1
      if depth == 1:
        pend, free = [], []
    elif m.group(3):
      depth = max(0, depth - 1)
      if depth == 0 and last and pend:
        words = [w for w in re.findall(r"[A-Za-z]{2,}", " ".join(free)) if w.lower() not in ("or", "and")]
        if len(words) <= 1:
          values.setdefault(last, []).extend(pend)
        pend = []
    elif m.group(4):
      if depth:
        free.append("for")
      elif cols:
        after_for = True
    else:
      c = m.group(1)
      if FILE_RE.fullmatch("`" + c + "`") or c.startswith("/"):
        continue
      if depth and last:
        pend.append(c)
      elif not depth and after_for:
        rows.append(c)
      elif not depth:
        cols.append(c)
        last = c
  return cols, values, rows


def add_part(g, spec, name, cols, text, section, cur_deliv, deliv):
  owner = cur_deliv or (next(iter(deliv.values())) if len(deliv) == 1 else None)
  pid = g.add("K", "deliverable part", name, {"columns": cols, "text": text[:1500]}, {"section": section},
              {"doc": "instruction"})
  if owner:
    g.link(pid, "part_of", owner)
  spec["parts"].append((name, cols, g.nodes[owner]["key"] if owner else ""))
  return pid


def spec_md(spec):
  L = [f"# Task specification: {spec['title']}", ""]
  L.append("## Sections of the instruction")
  L += [f"- {'#' * lv if lv else '(preamble)'} {t} → **{k}**" for lv, t, k in spec["sections"]]
  L.append("\n## Deliverables")
  L += [f"- `{n}` (path `{p}`, named in {w})" for n, p, w in spec["deliverables"]] or ["- (none found)"]
  if spec["dirs"]:
    L.append("\nOutput folders mentioned: " + ", ".join(f"`{d}`" for d in spec["dirs"]))
  L.append("\n## Deliverable parts (sheets / sections with their columns)")
  L += [f"- **{n}** ({o or 'owner unknown'}): " + ", ".join(f"`{c}`" for c in cols) for n, cols, o in spec["parts"]] or ["- (none)"]
  L.append("\n## Input files named")
  L += [f"- {x}" for x in spec["inputs"]] or ["- (none)"]
  L.append("\n## Items (id families)")
  L += [f"- {p}: {', '.join(ids)}" for p, ids in spec["items"]] or ["- (none)"]
  L.append("\n## Dates")
  L += [f"- {d['date']} ({d['context'] or 'no context word'}): {d['sentence']}" for d in spec["dates"]] or ["- (none)"]
  L.append(f"\n## Asks ({len(spec['asks'])})")
  L += [f"{i}. {a}" for i, a in enumerate(spec["asks"], 1)]
  L.append(f"\n## Constraints stated in the instruction ({len(spec['constraints'])})")
  L += [f"{i}. {a}" for i, a in enumerate(spec["constraints"], 1)]
  L.append(f"\n## Judging rules ({len(spec['judging'])})")
  L += [f"{i}. {a}" for i, a in enumerate(spec["judging"], 1)]
  return "\n".join(L) + "\n"


# ---------------------------------------------------------------- A2-A5: documents, rules, data, entities, graph
# General vocabularies (English and document conventions only; nothing from any task).
STOP_HEAD = {  # nouns too general to be an engineering entity type on their own
  "requirement", "requirements", "section", "paragraph", "article", "chapter", "part", "appendix", "table", "figure",
  "item", "items", "value", "values", "use", "case", "type", "types", "information", "time", "date", "page", "number",
  "work", "contractor", "owner", "engineer", "project", "document", "documents", "provision", "provisions", "condition",
  "conditions", "way", "manner", "purpose", "example", "note", "notes", "exception", "reference", "references", "basis",
  "accordance", "compliance", "addition", "order", "result", "results", "method", "methods", "procedure", "approval",
  "point", "area", "areas", "system", "systems", "level", "unit", "units", "side", "end", "kind", "form", "list", "set",
  "amount", "extent", "portion", "means", "event", "need", "lack", "rest", "other", "others", "one", "ones", "thing",
  "detail", "details", "range", "minimum", "maximum", "total", "percent", "subject", "respect", "regard", "effect",
  "standard", "standards", "criteria", "criterion", "code", "codes", "rule", "specification", "specifications", "data",
  "design", "location", "installation", "construction", "submittal", "review", "drawing", "drawings", "report", "study",
  "government", "agency", "department", "office", "person", "personnel", "user", "party", "parties", "state", "practice"}
QUAL_ADJ = {"minimum", "maximum", "min", "max", "required", "additional", "applicable", "appropriate", "following",
            "necessary", "respective", "specified", "such", "same", "other", "certain", "various", "separate", "each",
            "every", "all", "any", "no", "both", "either", "least", "most", "more", "less", "further", "new", "given",
            "particular", "specific", "suitable", "acceptable", "adequate", "proper", "typical", "actual", "approved"}
PLACE_VERBS = {"locate", "install", "place", "set", "mount", "route", "bury", "encase", "support", "anchor", "connect",
               "construct", "build", "erect", "embed", "position", "space", "separate", "terminate"}
ABBR_DEF = re.compile(r"\b([A-Za-z][A-Za-z -]{2,60}?)\s*\(([A-Z][A-Z0-9&/-]{1,9})\)")
TABLE_NUM = re.compile(r"^[-+$(]?\d[\d,]*(?:\.\d+)?%?\)?$")
FORMULA = re.compile(r"(?<![=<>!])\b[A-Za-z][\w']{0,8}\s*=\s*[^=\s][^=]{2,}")


def unit_like(tok):
  return bool(re.fullmatch(rk.UNIT, tok.text)) or tok.like_num


def term_of(chunk):
  """A normalised entity term from a spaCy noun chunk: modifiers + singular head, without determiners, numbers,
  units or qualifier adjectives. Returns (term, head) or None."""
  root = chunk.root
  if root.pos_ not in ("NOUN", "PROPN") or unit_like(root) or len(root.text) < 3 or not root.is_alpha:
    return None
  if root.pos_ == "PROPN" and not root.text.isupper():
    return None                                        # a name (project, place, firm): an instance, not a type
  toks = []
  # a participle or noun right before the chunk that modifies its root ("fueling points")
  first = chunk[0]
  if first.i > 0:
    prev = first.doc[first.i - 1]
    if prev.head == root and prev.dep_ in ("amod", "compound", "nmod") and prev.tag_ in ("VBG", "NN", "NNS") and prev.is_alpha:
      toks.append(prev)
  for t in chunk:
    if t.dep_ in ("det", "nummod", "poss", "predet", "case", "punct") or t.pos_ in ("DET", "NUM", "PRON", "PUNCT", "ADP"):
      continue
    if unit_like(t) or t.lower_ in QUAL_ADJ or not re.search(r"[a-z]", t.lower_):
      continue
    toks.append(t)
  if not toks or toks[-1] != root:
    return None
  head = singular(root)
  words = [t.lower_ for t in toks[:-1]] + [head]
  words = [re.sub(r"[^a-z0-9-]", "", w) for w in words]
  words = [w for w in words if w]
  term = " ".join(words[-4:])
  if head in STOP_HEAD and len(words) == 1:
    return None
  return term, head


def singular(tok):
  w = tok.lower_
  if w.endswith("a") or tok.tag_ not in ("NNS", "NNPS") and not (tok.text.isupper() and w.endswith("s")):
    return w                                           # data, criteria, media stay as written
  lem = tok.lemma_.lower()
  if lem != w:
    return lem
  for a, b in (("ies", "y"), ("sses", "ss"), ("ches", "ch"), ("shes", "sh"), ("xes", "x"), ("s", "")):
    if w.endswith(a) and not w.endswith("ss"):
      return w[: -len(a)] + b
  return w


def sentence_terms(doc):
  """[(term, head, role)] for one parsed sentence; role = 'subject', 'object' or 'mention'."""
  out = []
  for ch in doc.noun_chunks:
    r = term_of(ch)
    if not r:
      continue
    dep = ch.root.dep_
    role = "subject" if dep in ("nsubj", "nsubjpass") else "object" if dep in ("pobj", "dobj", "attr") else "mention"
    nxt = doc[ch.end: ch.end + 5]
    if any(t.like_num and t.i + 1 < len(doc) and unit_like(doc[t.i + 1]) and not doc[t.i + 1].like_num for t in nxt):
      role += "+measured"
    out.append((r[0], r[1], role))
  return out


def is_tabular(text):
  toks = text.replace("|", " ").split()
  if len(toks) < 6:
    return False
  letters = [ch for ch in text if ch.isalpha()]
  if len(text) > 200 and letters and sum(ch.isupper() for ch in letters) / len(letters) >= 0.7:
    return True                                        # long all-caps block: a rate schedule or form, not prose
  nums = sum(1 for t in toks if TABLE_NUM.match(t))
  return nums / len(toks) >= 0.35 or text.count(" | ") >= 4


def plain_singular(w):
  if w.endswith("a") or w.endswith("ss") or len(w) <= 3:
    return w
  for a, b in (("ies", "y"), ("ches", "ch"), ("shes", "sh"), ("xes", "x"), ("s", "")):
    if w.endswith(a):
      return w[: -len(a)] + b
  return w


def ngram_terms(text, vocab, nmin=2, nmax=4):
  """Vocabulary terms (2-4 words) found in a text by word n-grams, last word singular: catches what the parser
  splits wrongly ("poles and pull boxes" -> 'pull box')."""
  w = re.findall(r"[a-z][a-z0-9-]*", text.lower())
  out = set()
  for n in range(nmin, nmax + 1):
    for i in range(len(w) - n + 1):
      t = " ".join(w[i:i + n - 1] + [plain_singular(w[i + n - 1])])
      if t in vocab:
        out.add(t)
  return out


def pred_family(sent_text, kind, root_lemma):
  low = sent_text.lower()
  if kind == "prohibition":
    return "prohibits"
  if re.search(r"\bnot (less|lower|smaller) than\b|\bat least\b|\bminimum\b|\bno (less|lower) than\b|\bor (more|greater)\b", low):
    return "min"
  if re.search(r"\bnot (more|greater|higher|larger) than\b|\bat most\b|\bmaximum\b|\bnot exceed|\bno (more|greater) than\b|\bor less\b", low):
    return "max"
  if root_lemma in PLACE_VERBS:
    return "location" if root_lemma in ("locate", "place", "position", "set", "space", "separate") else "installation"
  return "must satisfy"


def header_row(rows):
  """Index of the header row in a sheet: the first row with >= 2 text cells, no numbers, followed by a data row."""
  for i, r in enumerate(rows[:40]):
    cells = [c for c in r[1:] if c not in ("", None)]
    if len(cells) >= 2 and all(isinstance(c, str) and not TABLE_NUM.match(c) for c in cells) and i + 1 < len(rows):
      if len([c for c in rows[i + 1][1:] if c not in ("", None)]) >= 2:
        return i
  return None


def build_graph(eng, instruction_path, diag=False, write=True):
  t0 = time.time()
  ek = json.load(open(os.path.join(eng, "documents.json")))
  docs = ek["documents"]
  text = open(instruction_path, encoding="utf8", errors="replace").read() if instruction_path else ""
  g = Graph()
  names = {os.path.basename(d["path"]).lower() for d in docs}
  spec = build_spec(g, text, names=names)
  stats = Counter()

  # ---- tiers and documents (as v2: rulekit.classify, revision groups)
  tier_id = {}
  for tid, label, role, _ in sorted(rk.TIERS + [rk.TIER_OTHER + ("",), rk.TIER_INACTIVE + ("",)], key=lambda t: t[0]):
    tier_id[tid] = g.add("H", "tier", tid, {"label": label, "role": role}, {"governing": tid in rk.GOVERNING}, width=2)
  g.link(tier_id["H03"], "overrides_for_project", tier_id["H02"])
  g.link(tier_id["H01"], "is_floor_for", tier_id["H02"])
  g.link(tier_id["H04"], "clarifies", tier_id["H02"])
  doc_id, doc_pages = {}, {}
  dirs = [os.path.dirname(d["path"]) for d in docs]
  common = os.path.commonpath(dirs) if dirs and all(dirs) else ""   # a shared top folder is not evidence of type
  for d in docs:
    tid, label, _ = rk.classify({**d, "path": os.path.relpath(d["path"], common) if common else d["path"]})
    nid = g.add("D", "document", os.path.basename(d["path"]),
                {"path": d["path"], "title": d.get("title", ""), "relations": d.get("relations", [])},
                {"ext": d["ext"], "revision": d.get("revision", ""), "flags": d.get("flags", []), "tier": tid,
                 "tier_label": label, "status": "inactive" if tid == "H00" else "current",
                 "pages": d.get("pages") or d.get("sheets") or ""}, width=3)
    doc_id[d["path"]] = nid
    g.link(nid, "in_tier", tier_id[tid])
    doc_pages[d["path"]] = rk.read_pages(d)
  for key, paths in (ek.get("revision_groups") or {}).items():
    ranked = sorted(paths, key=lambda p: rk.rev_rank(g.nodes[doc_id[p]]["attrs"]["revision"]))
    for p in ranked[:-1]:
      a, b = g.nodes[doc_id[p]], g.nodes[doc_id[ranked[-1]]]
      if a["attrs"]["revision"] and a["attrs"]["revision"] != b["attrs"]["revision"]:
        g.link(a["id"], "older_revision_of", b["id"])
        if a["attrs"]["status"] == "current":
          a["attrs"]["status"] = "older revision (check)"

  # ---- A3 data: tables (sheets, CSV) and drawings, from engkit records
  id_cols = defaultdict(list)                                   # entity word -> [(doc, value, record id)]
  layer_nodes = []
  for d in docs:
    rf = d.get("records_file")
    if not rf or not os.path.exists(rf):
      continue
    rec = json.load(open(rf))
    did = doc_id[d["path"]]
    if rec["kind"] == "tables":
      for t in rec["tables"]:
        rows = t["rows"]
        if not rows:
          continue
        h = header_row(rows)
        cols = [str(c) if c not in ("", None) else f"col{j}" for j, c in enumerate(rows[h][1:], 1)] if h is not None else \
               [f"col{j}" for j in range(1, max(len(r) for r in rows))]
        notes = [" ".join(str(c) for c in r[1:] if c not in ("", None)) for r in rows[:h]] if h else []
        body = rows[h + 1:] if h is not None else rows
        if len(cols) == 2 and h is None:                       # key-value sheet ("boring_id, B-1")
          cols = ["field", "value"]
        tkey = f"{os.path.basename(d['path'])}" + (f" / {t['sheet']}" if t["sheet"] else "")
        tid_ = g.add("T", "data table", tkey, {"columns": cols, "notes": notes[:12], "rows": len(body)},
                     {"tier": g.nodes[did]["attrs"]["tier"]}, {"doc": did, "sheet": t["sheet"]}, width=4)
        g.link(tid_, "in_doc", did)
        stats["data tables"] += 1
        idc = [j for j, c in enumerate(cols) if re.search(r"(?:^|[_ ])(id|no|number|tag|mark)$", c.lower()) and len(c) > 3]
        for r in body:
          cells = {cols[j - 1] if j - 1 < len(cols) else f"col{j}": v for j, v in enumerate(r[1:], 1) if v not in ("", None)}
          if not cells:
            continue
          rid = g.add("W", "data record", f"{tkey} #{r[0]}", {"cells": cells}, {}, {"doc": did, "sheet": t["sheet"], "row": r[0]})
          g.link(rid, "row_of", tid_)
          stats["data records"] += 1
          for j in idc:
            v = r[j + 1] if j + 1 < len(r) else ""
            if v not in ("", None):
              word = re.sub(r"(?:[_ ])?(id|no|number|tag|mark)$", "", cols[j].lower()).replace("_", " ").strip()
              if word:
                id_cols[word].append((did, str(v), rid))
    elif rec["kind"] == "drawing":
      by_layer = defaultdict(list)
      for o in rec["objects"]:
        by_layer[o["layer"]].append(o)
      for lay, objs in sorted(by_layer.items()):
        lid = g.add("L", "drawing layer", lay, {"objects": Counter(o["type"] for o in objs), "units": rec["units"]},
                    {}, {"doc": did}, width=4)
        g.link(lid, "in_doc", did)
        layer_nodes.append(lid)
        for o in objs:
          if o["type"] in ("TEXT", "MTEXT", "INSERT", "CIRCLE", "POINT", "LWPOLYLINE", "POLYLINE"):
            key = o.get("text") or o.get("block") or f"{o['type']} on {lay}"
            oid = g.add("O", "drawing object", key[:120], o, {}, {"doc": did, "layer": lay}, width=5)
            g.link(oid, "on_layer", lid)
            stats["drawing objects"] += 1

  # ---- A2 rules: sections, clauses (layout paragraphs), requirements (binding sentences); tabular blocks -> data
  cand = []                                                    # candidate clauses before entity resolution
  for d in docs:
    pages = doc_pages.get(d["path"]) or []
    did = doc_id[d["path"]]
    dn = g.nodes[did]
    tier = dn["attrs"]["tier"]
    if not pages or tier == "H11" or d["ext"] not in rk.RULE_EXT or d["ext"] == ".dxf":
      continue
    if d["ext"] in (".xlsx", ".xlsm", ".csv", ".tsv") and tier not in ("H03", "H04", "H05", "H06"):
      continue                                                 # data sheets: rows are records (above), not rules
    pages = rk.strip_running(pages)
    titles = {}
    for sec in rk.sections_of(d, pages):
      sid = g.add("S", "section", f"{os.path.basename(d['path'])} {sec['number']}".strip(),
                  {"title": sec["title"]}, {"number": sec["number"]}, {"doc": did, "page": sec["page"]})
      g.link(sid, "in_doc", did)
      if sec["number"]:
        titles.setdefault(sec["number"], sec["title"])
      parents = [titles.get(pn, "") for pn in rk.parent_numbers(sec["number"])]
      for ctext in rk.clause_blocks(sec["lines"]):
        if is_tabular(ctext):
          wid = g.add("W", "data record", f"{os.path.basename(d['path'])} p.{sec['page']} table text", {"text": ctext[:3000]},
                      {"kind": "table text"}, {"doc": did, "section": sid, "page": sec["page"]})
          g.link(wid, "in_doc", did)
          stats["table-text records"] += 1
          continue
        if FORMULA.search(ctext) and (re.search(r"\bwhere\b", ctext, re.I) or len(FORMULA.findall(ctext)) >= 2):
          mid = g.add("M", "method", (sec["title"] or "formula")[:100], {"text": ctext[:3000]},
                      {"clause": sec["number"]}, {"doc": did, "section": sid, "page": sec["page"]}, width=4)
          g.link(mid, "in_doc", did)
          stats["methods"] += 1
        sents = [x for x in rk.split_sentences(ctext) if len(x) >= 12 and len(re.findall(r"[A-Za-z]", x)) >= 8]
        sents = [x for x in sents if not rk.is_heading(x)]
        info = []
        for x in sents:
          kind, terms, adv, nums = rk.classify_sentence(x)
          if tier in rk.CORE and rk.XREF.search(x) and kind in (None, "advisory"):
            kind = "adoption"
          info.append((kind, terms, adv, nums))
        if not any(k for k, _, _, _ in info):
          continue
        cand.append({"doc": did, "sid": sid, "sec": sec, "parents": parents, "text": ctext, "sents": sents, "info": info,
                     "tier": tier, "status": dn["attrs"]["status"]})

  # ---- A4 entities: parse every candidate sentence, section title and the instruction with spaCy
  parse_texts, slots = [], []
  for ci, c in enumerate(cand):
    if c["tier"] == "H00":
      continue                                                 # inactive documents: recorded, not parsed
    for si, x in enumerate(c["sents"]):
      parse_texts.append(x[:1500]); slots.append(("s", ci, si))
    parse_texts.append(c["sec"]["title"] or ""); slots.append(("t", ci, 0))
    for k, pt in enumerate(c["parents"][:3]):
      parse_texts.append(pt); slots.append(("p", ci, k))
  ins_sents = []
  stack = []
  for sec in md_sections(text) if text else []:
    while stack and stack[-1]["level"] >= sec["level"] > 0:
      stack.pop()
    kind = head_kind(sec["title"], [x["title"] for x in stack])
    if sec["level"]:
      stack.append(sec)
    if kind in ("judging", "verifier"):
      continue
    body = re.sub(r"```.*?```", " ", sec["text"], flags=re.S)
    body = re.sub(r"`[^`\n]*`", " ", body)                      # column names, file names, values
    ins_sents += [x.text for x in nlp()(body[:100000]).sents]
  for x in ins_sents:
    parse_texts.append(x[:1500]); slots.append(("i", 0, 0))
  t1 = time.time()
  parsed = defaultdict(list)                                   # slot -> [(term, head, role)]
  root_of = {}
  ins_terms = Counter()
  uniq = list(dict.fromkeys(parse_texts))                       # titles repeat per clause: parse each text once
  done = {}
  for text_, pdoc in zip(uniq, nlp().pipe(uniq, batch_size=256)):
    done[text_] = (sentence_terms(pdoc), pdoc[:].root.lemma_.lower() if len(pdoc) else "")
  stats["texts parsed"] = len(uniq)
  stats["texts total"] = len(parse_texts)
  for slot, text_ in zip(slots, parse_texts):
    terms, root_lemma = done[text_]
    if slot[0] == "i":
      for term, _, _ in terms:
        ins_terms[term] += 1
      continue
    parsed[slot] = terms
    if slot[0] == "s":
      root_of[slot] = root_lemma
  stats["spaCy seconds"] = round(time.time() - t1, 1)

  # vocabulary: a term counts once per clause; kept when it appears in >= 2 clauses, in the instruction, or names an
  # id column of the data
  freq, head_of, examples, roles = Counter(), {}, defaultdict(list), defaultdict(Counter)
  for ci, c in enumerate(cand):
    seen = set()
    for si in range(len(c["sents"])):
      for term, head, role in parsed.get(("s", ci, si), []):
        head_of[term] = head
        roles[term][role] += 1
        if term not in seen:
          seen.add(term)
          freq[term] += 1
          if len(examples[term]) < 3:
            examples[term].append(c["sents"][si][:200])
  for term in ins_terms:
    head_of.setdefault(term, term.split()[-1])
  abbr = {}
  for c in cand:
    for m in ABBR_DEF.finditer(c["text"]):
      long, short = m.group(1).strip().lower(), m.group(2)
      words = long.split()[-len(short):] if len(short) <= len(long.split()) else long.split()
      if words and "".join(w[0] for w in words).upper() == re.sub(r"[^A-Z]", "", short.upper())[:len(words)]:
        abbr[" ".join(words)] = short
  vocab = {t for t, n in freq.items() if n >= 2} | set(ins_terms) | {w for w in id_cols if w}
  vocab = {t for t in vocab if len(t) >= 3 and not (t in STOP_HEAD)}
  # is_a: the longest proper suffix that is itself a term (else the head word when it is a term)
  parent = {}
  for t in vocab:
    w = t.split()
    for k in range(1, len(w)):
      suf = " ".join(w[k:])
      if suf in vocab:
        parent[t] = suf
        break
  # classes by cues (decision Q2): dimension / physical object / unclassified (no model call)
  placed = Counter()
  for ci, c in enumerate(cand):
    for si in range(len(c["sents"])):
      if root_of.get(("s", ci, si), "") in PLACE_VERBS:
        for term, _, role in parsed.get(("s", ci, si), []):
          if role.startswith("subject"):
            placed[term] += 1
  children = Counter(p for p in parent.values())
  ent_id = {}
  for t in sorted(vocab):
    r = roles[t]
    meas = sum(v for k, v in r.items() if k.endswith("measured"))
    tot = sum(r.values()) or 1
    if t in id_cols or placed[t] >= 2:
      cls = "physical object"
    elif meas >= 2 and meas / tot >= 0.25:
      cls = "dimension"
    else:
      cls = "unclassified"
    ent_id[t] = g.add("E", "entity type", t, {"aliases": [abbr[t]] if t in abbr else [], "examples": examples.get(t, [])},
                      {"class": cls, "clauses": freq.get(t, 0), "in_instruction": ins_terms.get(t, 0),
                       "roles": dict(r), "subtypes": children.get(t, 0)}, width=4)
    if t in abbr:
      g.by_key[norm_key(abbr[t])].add(ent_id[t])
  for t, p in parent.items():
    g.link(ent_id[t], "is_a", ent_id[p])
  for word, insts in id_cols.items():
    if word in ent_id:
      for did, v, rid in insts[:2000]:
        iid = g.add("I", "entity instance", v, {}, {}, {"doc": did}, width=5)
        g.link(iid, "instance_of", ent_id[word])
        g.link(iid, "described_by", rid)
  for lid in layer_nodes:
    words = [w.rstrip("s") for w in re.split(r"[^a-z]+", g.nodes[lid]["key"].lower()) if len(w) > 2]
    for w in words:
      for t in (w, w + "s"):
        if t in ent_id:
          g.link(lid, "depicts", ent_id[t])

  # in-scope set: terms of the instruction and of scope/template documents, and their is_a ancestors
  ins_text = " ".join(ins_sents)
  for t in ngram_terms(ins_text, vocab):
    ins_terms[t] += 1
  for t in list(ins_terms):
    w = t.split()
    for k in range(len(w) - 1):                         # modifiers of an instruction term ("tree" in "tree survey")
      for j in range(k + 1, len(w)):
        sub = " ".join(w[k:j])
        if sub in vocab and sub not in STOP_HEAD:
          ins_terms[sub] += 0
  in_scope = {t for t in ins_terms if t in ent_id}
  for c in cand:
    if c["tier"] in ("H06",):
      for si in range(len(c["sents"])):
        in_scope |= {term for term, _, _ in parsed.get(("s", cand.index(c), si), []) if term in ent_id}
  for t in list(in_scope):
    p = parent.get(t)
    while p and p not in STOP_HEAD and (" " in p or p in ins_terms):
      in_scope.add(p)
      p = parent.get(p)
  for t in in_scope:
    g.nodes[ent_id[t]]["attrs"]["in_scope"] = True
  stats["entity types"] = len(ent_id)
  stats["in-scope entity types"] = len(in_scope)

  # ---- clauses and requirements with the D2 lookup order; triples; citations
  doc_ident = {nid: rk.ident(g.nodes[nid]["value"]["path"] + " " + g.nodes[nid]["value"]["title"]) for nid in doc_id.values()}
  ext_ref = {}
  clause_ids = []
  for ci, c in enumerate(cand):
    own = [{term for term, _, _ in parsed.get(("s", ci, si), []) if term in ent_id} | ngram_terms(c["sents"][si], vocab)
           for si in range(len(c["sents"]))]
    sec_ents = {term for term, _, _ in parsed.get(("t", ci, 0), []) if term in ent_id}
    par_ents, par_src = set(), ""
    for k in range(len(c["parents"][:3])):
      pe = {term for term, _, _ in parsed.get(("p", ci, k), []) if term in ent_id}
      if pe:
        par_ents, par_src = pe, f"parent section ({k + 1} up)"
        break
    cl = set().union(*own) if own else set()
    cl_src = {e: "clause" for e in cl} or {e: "section" for e in sec_ents} or {e: par_src for e in par_ents}
    binding = any(k and k != "advisory" for k, _, _, _ in c["info"])
    cid = g.add("C", "clause", f"{g.nodes[c['doc']]['key']} §{c['sec']['number']}".strip(),
                {"text": c["text"][:2500], "section_title": c["sec"]["title"]},
                {"tier": c["tier"], "doc_status": c["status"], "kind": "binding" if binding else "advisory",
                 "entities": cl_src, "requirements": [], "cites": []},
                {"doc": c["doc"], "section": c["sid"], "clause": c["sec"]["number"], "page": c["sec"]["page"]})
    g.link(cid, "in_section", c["sid"])
    clause_ids.append(cid)
    for e, src in cl_src.items():
      g.link(cid, "constrains", ent_id[e], source=src)
    for si, x in enumerate(c["sents"]):
      kind, terms, adv, nums = c["info"][si]
      if not kind:
        continue
      if own[si]:
        ents, src = own[si], "sentence"
      else:
        ents, src = set(), ""
        if rk.PRONOUN_START.match(x):
          for j in range(si - 1, -1, -1):
            if own[j]:
              ents, src = own[j], "clause (previous sentence)"
              break
        if not ents:
          rest = set().union(*(own[:si] + own[si + 1:])) if len(own) > 1 else set()
          if rest:
            ents, src = rest, "clause"
        if not ents and sec_ents:
          ents, src = sec_ents, "section"
        if not ents and par_ents:
          ents, src = par_ents, par_src
        if not ents:
          src = "unresolved"
      cites, cite_secs = rk.parse_cites(x)
      root = root_of.get(("s", ci, si), "")
      fam = pred_family(x, kind, root)
      rid = g.add("R", "requirement", f"{g.nodes[cid]['key']} req", {"text": x[:900], "values": nums[:8]},
                  {"kind": kind, "predicate": fam, "verb": root, "entities": sorted(ents), "entity_source": src,
                   "tier": c["tier"], "doc_status": c["status"], "cites": cites,
                   "cite_sections": [list(y) for y in cite_secs if y[1]]},
                  {"doc": c["doc"], "clause": c["sec"]["number"], "page": c["sec"]["page"]})
      g.nodes[cid]["attrs"]["requirements"].append(rid)
      g.link(rid, "part_of", cid)
      stats["requirement " + kind] += 1
      for e in sorted(ents):
        g.link(rid, "constrains", ent_id[e], source=src)
      # triples: subject term --predicate--> object terms (the action, with the requirement as its source)
      subj = [term for term, _, role in parsed.get(("s", ci, si), []) if role.startswith("subject") and term in ent_id]
      objs = [term for term, _, role in parsed.get(("s", ci, si), []) if role.startswith("object") and term in ent_id]
      for sbj in subj[:2]:
        for ob in [o for o in objs if o != sbj][:3]:
          g.link(ent_id[sbj], fam, ent_id[ob], requirement=rid, verb=root, values=nums[:3])
          stats["triples"] += 1
      for ref in cites:
        cr = rk.ident(ref)
        hit = [nid for nid, y in doc_ident.items() if cr and cr in y and nid != c["doc"]]
        for h in hit[:3]:
          g.link(rid, "cites", h)
          for r_, sr in cite_secs:
            if sr and rk.ident(r_) == cr:
              g.link(rid, "cites_section", h, section=sr)
        if not hit:
          if cr not in ext_ref:
            ext_ref[cr] = g.add("X", "external reference", ref, {}, {"in_corpus": False}, width=4)
          g.link(rid, "cites", ext_ref[cr])
      g.nodes[cid]["attrs"]["cites"] = sorted(set(g.nodes[cid]["attrs"]["cites"]) | set(cites))

  # ---- relevance levels (as v2, with the discovered in-scope set)
  adopted_docs, adopted_secs = set(), defaultdict(set)
  for e in g.edges:
    a = g.nodes[e[0]]
    if e[1] in ("cites", "cites_section") and a["class"] == "requirement" and a["attrs"]["tier"] in rk.CORE \
       and a["attrs"]["doc_status"] == "current" and a["attrs"]["kind"] != "advisory":
      adopted_docs.add(e[2])
      if e[1] == "cites_section":
        adopted_secs[e[2]].add(e[3]["section"])
  chain_docs = set()
  for e in g.edges:
    a = g.nodes[e[0]]
    if e[1] == "cites" and a["class"] == "requirement" and a["source"]["doc"] in adopted_docs \
       and g.nodes[e[2]]["class"] == "document" and e[2] not in adopted_docs and g.nodes[e[2]]["attrs"]["tier"] not in rk.CORE:
      chain_docs.add(e[2])

  def sec_adopted(doc, num):
    nl = (num or "").lower()
    for p in adopted_secs.get(doc, ()):
      pl = p.lower()
      if nl and (nl == pl or nl.startswith(pl + ".") or nl.startswith(pl + "-") or nl == f"appendix {pl}"):
        return p
    return None

  for cid in clause_ids:
    x = g.nodes[cid]
    hit = bool(set(x["attrs"]["entities"]) & in_scope)
    t, doc = x["attrs"]["tier"], x["source"]["doc"]
    if t == "H00" or x["attrs"]["doc_status"].startswith("inactive"):
      lv = "X4"
    elif t in rk.CORE:
      lv = "L1" if (t != "H02" or hit) else "X5"
    elif sec_adopted(doc, x["source"]["clause"]):
      lv = "L2"
      x["attrs"]["adopted_as"] = sec_adopted(doc, x["source"]["clause"])
    elif doc in adopted_docs:
      lv = "L3" if hit else "X1"
    elif doc in chain_docs:
      lv = "L3b" if hit else "X1"
    elif t in ("H07", "H08", "H09", "H10"):
      lv = "L5"
    else:
      lv = "L4" if hit else "X2"
    x["attrs"]["level"] = lv
    for r in x["attrs"]["requirements"]:
      g.nodes[r]["attrs"]["level"] = lv
    stats[f"clauses {lv}"] += 1

  data = {"built": time.strftime("%Y-%m-%d %H:%M:%S"), "seconds": round(time.time() - t0, 1), "stats": dict(stats),
          "in_scope": sorted(in_scope), **g.dump()}
  if write:                                                    # the CLI writes the graph; the harness keeps it in memory
    with open(os.path.join(eng, "graph.json"), "w") as f:
      json.dump(data, f)
  print(f"graph: {len(g.nodes)} nodes, {len(g.edges)} edges, {data['seconds']} s; " +
        ", ".join(f"{k} {v}" for k, v in sorted(stats.items())))
  if diag:
    write_diag(eng, data, spec)
  return data


# ---------------------------------------------------------------- query (T4) and index lines
class View:
  """Read access to a built graph: lookup by key, neighbours at depth 1-2, one-line index entries."""

  def __init__(self, data):
    self.d = data
    self.n = data["nodes"]
    self.adj = defaultdict(list)
    for e in data["edges"]:
      self.adj[e[0]].append((e[1], e[2], "out", e[3] if len(e) > 3 else {}))
      self.adj[e[2]].append((e[1], e[0], "in", e[3] if len(e) > 3 else {}))

  def find(self, key):
    k = norm_key(key)
    if key in self.n:
      return [key]
    hits = self.d["keys"].get(k, [])
    if hits:
      return hits
    words = set(k.split())
    return [nid for kk, ids in self.d["keys"].items() if words and words <= set(kk.split()) for nid in ids][:20]

  def line(self, nid):
    x = self.n[nid]
    a, v = x["attrs"], x["value"]
    c = x["class"]
    if c == "requirement":
      return f"{nid} [{a.get('level', '?')} {a['predicate']}] {v['text'][:160]}"
    if c == "clause":
      return f"{nid} [clause {a.get('level', '?')}] {x['key']}: {v['text'][:120]}"
    if c == "entity type":
      return f"{nid} [entity, {a['class']}] {x['key']} ({a['clauses']} clauses)"
    if c == "data table":
      return f"{nid} [table] {x['key']}: {v['rows']} rows; columns {', '.join(map(str, v['columns'][:12]))}"
    if c == "data record":
      body = v.get("cells") or v.get("text", "")
      return f"{nid} [record] {x['key']}: {json.dumps(body)[:160] if isinstance(body, dict) else body[:160]}"
    return f"{nid} [{c}] {x['key'][:140]}"

  def neighbours(self, nid, depth=1, limit=60):
    out, seen, frontier = [], {nid}, [nid]
    for d in range(depth):
      nxt = []
      for a in frontier:
        for pred, b, direction, attrs in self.adj[a]:
          if b in seen:
            continue
          seen.add(b)
          nxt.append(b)
          out.append((d + 1, pred, direction, b))
          if len(out) >= limit:
            return out
      frontier = nxt
    return out


def write_diag(eng, data, spec):
  D = os.path.join(eng, "graph-diag")
  os.makedirs(D, exist_ok=True)
  v = View(data)
  n = data["nodes"]
  open(os.path.join(D, "spec.md"), "w").write(spec_md(spec))
  by = defaultdict(list)
  for x in n.values():
    by[x["class"]].append(x)
  L = ["# Documents", "| id | tier | status | file | clauses | data |", "|---|---|---|---|---|---|"]
  cl_per = Counter(x["source"]["doc"] for x in by["clause"])
  dt_per = Counter(x["source"].get("doc") for x in by["data table"]) + Counter(x["source"].get("doc") for x in by["data record"]
                                                                             if x["attrs"].get("kind") == "table text")
  for x in by["document"]:
    L.append(f"| {x['id']} | {x['attrs']['tier']} | {x['attrs']['status']} | {x['key']} | {cl_per[x['id']]} | {dt_per[x['id']]} |")
  open(os.path.join(D, "documents.md"), "w").write("\n".join(L) + "\n")
  ents = sorted(by["entity type"], key=lambda x: (-int(bool(x["attrs"].get("in_scope"))), -x["attrs"]["clauses"]))
  parent = {e[0]: e[2] for e in data["edges"] if e[1] == "is_a"}
  inst = Counter(e[2] for e in data["edges"] if e[1] == "instance_of")
  L = [f"# Entity types ({len(ents)}; in scope {sum(1 for x in ents if x['attrs'].get('in_scope'))})",
       "| id | term | class | in scope | clauses | in instruction | is a | aliases | instances | example |",
       "|---|---|---|---|---|---|---|---|---|---|"]
  for x in ents:
    a = x["attrs"]
    L.append(f"| {x['id']} | {x['key']} | {a['class']} | {'yes' if a.get('in_scope') else ''} | {a['clauses']} | "
             f"{a['in_instruction']} | {n[parent[x['id']]]['key'] if x['id'] in parent else ''} | "
             f"{', '.join(x['value']['aliases'])} | {inst.get(x['id'], '')} | {(x['value']['examples'] or [''])[0][:90]} |")
  open(os.path.join(D, "entities.md"), "w").write("\n".join(L) + "\n")
  L = ["# Data", "## Tables"]
  L += [f"- {x['id']} {x['key']}: {x['value']['rows']} rows; columns: {', '.join(map(str, x['value']['columns'][:20]))}"
        for x in by["data table"]]
  L.append("\n## Drawing layers")
  dep = defaultdict(list)
  for e in data["edges"]:
    if e[1] == "depicts":
      dep[e[0]].append(n[e[2]]["key"])
  L += [f"- {x['id']} {x['key']} ({n[x['source']['doc']]['key']}): {dict(x['value']['objects'])} -> {dep.get(x['id'], [])}"
        for x in by["drawing layer"]]
  tt = [x for x in by["data record"] if x["attrs"].get("kind") == "table text"]
  L.append(f"\n## Table text taken out of the rules ({len(tt)} blocks; first 40)")
  L += [f"- {x['id']} {x['key']}: {x['value']['text'][:200]}" for x in tt[:40]]
  open(os.path.join(D, "data.md"), "w").write("\n".join(L) + "\n")
  L = [f"# Methods (formula clauses): {len(by['method'])}"]
  L += [f"## {x['id']} {x['key']} ({n[x['source']['doc']]['key']} p.{x['source'].get('page')})\n{x['value']['text'][:1200]}\n"
        for x in by["method"][:150]]
  open(os.path.join(D, "methods.md"), "w").write("\n".join(L) + "\n")
  lv = Counter(x["attrs"].get("level") for x in by["clause"])
  rq = Counter(x["attrs"].get("level") for x in by["requirement"])
  tok = Counter()
  for x in by["clause"]:
    tok[x["attrs"].get("level")] += len(x["value"]["text"]) // 4
  L = ["# Rules by level", "| level | clauses | requirements | tokens (est.) |", "|---|---|---|---|"]
  for k in ["L1", "L2", "L3", "L3b", "L4", "L5", "X1", "X2", "X4", "X5"]:
    L.append(f"| {k} | {lv.get(k, 0)} | {rq.get(k, 0)} | {tok.get(k, 0):,} |")
  for k in ("L1", "L2"):
    L.append(f"\n## {k} clauses")
    for x in by["clause"]:
      if x["attrs"].get("level") == k:
        L.append(f"- **{x['id']}** {x['key']} p.{x['source']['page']} — entities {x['attrs']['entities']}\n  {x['value']['text'][:600]}")
        for r in x["attrs"]["requirements"]:
          ra = n[r]["attrs"]
          L.append(f"    - {r} [{ra['kind']} / {ra['predicate']}] {ra['entities']} ({ra['entity_source']})")
  open(os.path.join(D, "rules.md"), "w").write("\n".join(L) + "\n")
  tri = [e for e in data["edges"] if len(e) > 3 and "requirement" in e[3]]
  L = [f"# Triples (entity --predicate--> entity): {len(tri)}; first 300"]
  L += [f"- {n[e[0]]['key']} --{e[1]} ({e[3].get('verb')}; {', '.join(e[3].get('values') or [])})--> {n[e[2]]['key']}  "
        f"[{e[3]['requirement']} {n[e[3]['requirement']]['attrs'].get('level')}]" for e in tri[:300]]
  open(os.path.join(D, "triples.md"), "w").write("\n".join(L) + "\n")
  ins = sorted((x for x in by["entity type"] if x["attrs"]["in_instruction"]), key=lambda x: -x["attrs"]["clauses"])[:4]
  for x in ins:
    L = [f"# query: {x['key']} (depth 2)", v.line(x["id"]), ""]
    for d, pred, direction, b in v.neighbours(x["id"], depth=2, limit=120):
      L.append(f"{'  ' * d}{'->' if direction == 'out' else '<-'} {pred}: {v.line(b)}")
    open(os.path.join(D, f"query-{re.sub(r'[^a-z0-9]+', '-', x['key'])}.md"), "w").write("\n".join(L) + "\n")
  print(f"diagnostics: {D}/")


# ---------------------------------------------------------------- CLI
def main():
  args = sys.argv[1:]

  def opt(name, default=None):
    if name in args:
      i = args.index(name)
      v = args[i + 1]
      del args[i:i + 2]
      return v
    return default

  if not args:
    print(__doc__)
    return
  cmd = args.pop(0)
  if cmd == "spec":
    files = opt("--files")
    out = opt("--out")
    text = open(args[0], encoding="utf8", errors="replace").read()
    g = Graph()
    spec = build_spec(g, text, files)
    md = spec_md(spec)
    if out:
      os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
      open(out, "w").write(md)
      print(f"{out}: {len(spec['deliverables'])} deliverables, {len(spec['parts'])} parts, {len(spec['asks'])} asks, "
            f"{len(spec['constraints'])} constraints, {len(spec['judging'])} judging, items {[p for p, _ in spec['items']]}")
    else:
      print(md)
  elif cmd == "build":
    eng = opt("--eng")
    ins = opt("--instruction")
    build_graph(eng, ins, diag="--diag" in args)
  elif cmd == "query":
    eng = opt("--eng")
    depth = int(opt("--depth", "1"))
    v = View(json.load(open(os.path.join(eng, "graph.json"))))
    for nid in v.find(" ".join(args))[:5]:
      print(v.line(nid))
      for d, pred, direction, b in v.neighbours(nid, depth=depth):
        print(f"{'  ' * d}{'->' if direction == 'out' else '<-'} {pred}: {v.line(b)}")
  else:
    print(__doc__)


if __name__ == "__main__":
  main()
