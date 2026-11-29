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

"""General extraction helpers for the graph builder (graphkit.py): document tiers, sections, clauses (layout
paragraphs), binding sentences, citations. General English and document conventions only; nothing task-specific.
"""

import os
import re
from collections import Counter


# Binding-language lexicon (S3). Over-inclusive on purpose.
MANDATORY = (r"\bshall\b|\bmust\b|\b(is|are) required\b|\brequired to\b|\brequires?\b|\bdo not\b|\bdoes not\b(?= (apply|govern))|"
             r"\bnot (be )?(permitted|allowed|authorized|acceptable)\b|\bprohibit\w*|\bnot to exceed\b|\bshall not\b|"
             r"\bnot less than\b|\bnot more than\b|\bno (less|more|greater|fewer) than\b|\bat (least|most)\b|"
             r"\bminimum\b|\bmaximum\b|\blimit(ed)? to\b|\bexceed\w*\b|\bin accordance with\b|\bcomply\b|\bcompliance\b|"
             r"\bpermitted only\b|\bonly\b(?=[^.]{0,60}\b(permitted|allowed|used|installed|acceptable)\b)|\bgoverns?\b|"
             r"\btakes? precedence\b|\bapplies\b|\bapply\b|\b(?:is|are) not (?:to be )?[a-z]+ed\b")

PASSIVE_NEG = r"\b(?:is|are) not (?:to be )?(?:placed|installed|used|located|routed|allowed|permitted|run|buried|applied|accepted)\b"

IMPERATIVE = (r"^(?:note:\s*|\(?[a-z0-9]{1,3}[.)]\s*)?(maintain|provide|install|use|locate|design|size|apply|include|"
              r"ensure|verify|submit|classify|calculate|compute|base|treat|report|record|list|select|price|"
              r"evaluate|assume|exclude|place|route|encase|protect|limit|keep)\b")

ADVISORY = r"\bshould\b|\bmay\b|\brecommend\w*|\bpreferred\b|\bconsider\b|\bencouraged\b"

UNIT = (r"(?:ft|feet|foot|in\.?|inch(?:es)?|mm|cm|m|km|mi|%|percent|A|kA|V|kV|kVA|MVA|kW|MW|W|HP|hp|kcmil|AWG|"
        r"lb/ft|lbf|lbs?|kips?|psi|psf|ksi|kPa|MPa|Pa|°\s?[CF]|deg(?:rees)? ?[CF]?|[CF]\b|s|sec(?:onds)?|min(?:utes)?|"
        r"h|hr|hours?|days?|years?|gpm|cfm|fpm|mph|m/s|K·m/W|°C·cm/W|Ω|ohms?|%/yr|USD|\$)")

NUM_UNIT = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s?(" + UNIT + r")(?![A-Za-z])")

SEC_TOKEN = re.compile(r"(?:(?i:appendix)\s+([A-H])\b)|(?<![\w.])([A-Z]-\d{1,2}(?:\.\d{1,3}){0,4}|\d{1,2}(?:[-.]\d{1,3}){1,4})(?![\w.])"
                       r"(?!\s?" + UNIT + r"(?![A-Za-z]))")

COMPARATOR = (r"\bnot (less|more) than\b|\bno (less|more|greater) than\b|\bat (least|most)\b|\bminimum\b|\bmaximum\b|"
              r"\bmin\.|\bmax\.|≤|≥|<=|>=|\bor (less|more|greater)\b|\bwithin\b|\bexceed|\bup to\b|\bbeyond\b|\bbelow\b|\babove\b")

# Cross-reference patterns (document identifiers cited inside clauses).
XREF = re.compile(r"\b(UFC\s?\d-\d{3}-\d{2}|UFGS[\s-]?\d{2}\s?\d{2}\s?\d{2}(?:\.\d+)?|UFS\s?\d-\d{3}-\d{2}|"
                  r"NFPA\s?\d{1,4}[A-Z]?|NEC|IEEE\s?(?:Std\.?\s?)?C?\d{2,4}(?:\.\d+)*|ASTM\s?[A-Z]\s?\d{1,4}|"
                  r"\d{1,2}\s?CFR\s?\d{1,4}(?:\.\d+)*|ACI\s?\d{3}(?:\.\d)?|AISC\s?\d{3}|ASCE\s?\d{1,2}(?:-\d{2})?|"
                  r"AWS\s?D\d\.\d|ASHRAE\s?\d{1,3}(?:\.\d)?|EP\s?\d{4}-\d-\d{1,2}|EM\s?\d{3,4}-\d-\d{1,4}|"
                  r"IBC|IECC|ANSI\s?[A-Z]?\d{1,4}(?:\.\d+)*|NESC|UL\s?\d{2,4}|Section\s\d{2}\s\d{2}\s\d{2}|"
                  r"\b\d{2}\s\d{2}\s\d{2}\b)", re.I)

# Document tiers (S1): checked in this order on the file name and title. The precedence among
# governing tiers is resolved by the governance rules (G1-G14): codes are the floor; the stricter
# requirement governs where both bind; a project addendum overrides the owner standard; a project's
# own stated order of precedence (a governance clause) overrides this generic order.
TIERS = [
  ("H11", "template", "form only; never a source of requirements", r"template|\bblank\b|\bform\b"),
  ("H03", "addendum / amendment / modification", "changes earlier documents for this project",
   r"addend|amendment|\bamd\s?\d*|\bbulletin\b|change order|modification|\bmod\s?\d"),
  ("H04", "RFI response / clarification", "answers a question; binding where it says so", r"\brfi\b|request for information|clarification"),
  ("H05", "approved submittal", "approved product data; binding for that product", r"submittal|shop drawing|\bapproved\b"),
  ("H01", "code / regulation / public standard", "floor: non-negotiable for compliance",
   r"\bufc\b|\bufgs\b|\bufs\b|\bnfpa\b|\bnec\b|\bieee\b|\bansi\b|\bastm\b|\basce\b|\baci\b|\baisc\b|\baws\b|\bashrae\b|"
   r"\bibc\b|\biecc\b|\bosha\b|\bcfr\b|\biso\b|\biec\b|\bnesc\b|\bul\s?\d|\bnema\b|\baashto\b|\bfhwa\b|\bep\s?\d{4}|"
   r"\bem\s?\d{3,4}|\betl\b|\bmil std|engineer (pamphlet|manual)|unified facilities|"
   r"\d\s?cfr\s?\d|code of federal regulations"),
  ("H06", "scope / solicitation / contract", "what is asked; binding on deliverables and method",
   r"\brfp\b|\bsow\b|statement of work|\bscope\b|solicitation|\bcontract\b|task order|instruction|section 01|^task\b"),
  ("H02", "project design criteria / owner standard", "project/owner requirements; stricter than code where they say so",
   r"design standard|design criteria|basis of design|\bbod\b|criteria|standard|guideline|policy|directive|"
   r"specification|\bspec\b|manual"),
  ("H07", "drawing", "shows the design or existing conditions", r"drawing|\bsheet\b|\bplan\b|\b[a-z]{1,2}-\d{3}\b|\.dxf$|\.dwg$"),
  ("H08", "report / survey / data", "facts and existing conditions",
   r"report|study|survey|geotech|boring|\blog\b|test|calc|analysis|inventory|\bdata\b|schedule"),
  ("H09", "vendor / cost data", "prices, rates, product data",
   r"quote|quotation|price|catalog|datasheet|data sheet|cut sheet|\brates?\b|wage|payroll|burden|ppi|index"),
  ("H10", "correspondence / administrative", "context; binding only if it says so",
   r"transmittal|letter|email|\.eml$|minutes|memo|cover|readme"),
]

TIER_OTHER = ("H12", "other / unclassified", "read in context")

TIER_INACTIVE = ("H00", "superseded / cancelled / not basis of design", "never applied; recorded as set aside")

GOVERNING = {"H01", "H02", "H03", "H04", "H05", "H06"}

CORE = {"H02", "H03", "H04", "H05", "H06"}           # the project's own governing documents

RULE_EXT = {".pdf", ".docx", ".doc", ".txt", ".md", ".eml", ".xlsx", ".xlsm", ".csv", ".tsv", ".dxf", ".html", ".htm",
            ".xml", ".rtf", ""}                     # document formats; source code and model inputs are not rule sources

SECREF = re.compile(r"[\s,]*(?:\([^)]{0,40}\)\s*,?\s*)?(?:§\s*|sec(?:tion)?\.?\s*|para(?:graph)?\.?\s*|table\s+|"
                    r"appendix\s+|chapter\s+|part\s+)?([A-Z]-\d{1,2}(?:\.\d{1,3}){0,4}|\d{1,2}(?:[-.]\d{1,3}){0,4}|[A-H](?![A-Za-z]))",
                    re.I)

INACTIVE_FLAGS = {"SUPERSEDED", "CANCELLED", "WITHDRAWN", "NOT-BASIS-OF-DESIGN", "VOID", "OBSOLETE", "ARCHIVE"}

ABBREV = {"ft", "in", "no", "fig", "sec", "para", "e.g", "i.e", "etc", "approx", "min", "max", "vol", "ch", "art",
          "rev", "inc", "u.s", "st", "dia", "nos", "pp", "ref", "eq", "eqs", "std", "amd", "mod", "dept", "co", "corp",
          "vs", "a.m", "p.m", "lb", "lbs", "sq", "cu", "yd", "hr", "sect", "tbl", "approx", "nom", "typ"}

CLAUSE_RE = re.compile(r"^\s*((?:[A-Z]-)?\d{1,2}(?:[-.]\d{1,3}){1,5}(?:\.[a-z])?|[A-Z]\.\d{1,2}(?:\.\d{1,2})*|"
                       r"(?:SECTION|Section|PART|Part|CHAPTER|Chapter|APPENDIX|Appendix|ARTICLE|Article)\s+[A-Z0-9][\w.-]*|"
                       r"(?:Table|TABLE|Figure|FIGURE)\s+[A-Z]?\d{1,2}(?:[-.]\d{1,2})*[A-Za-z]?)\.?\s+(\S.{0,160})$")

NUM_ONLY_RE = re.compile(r"^\s*((?:[A-Z]-)?\d{1,2}(?:[-.]\d{1,3}){1,5}(?:\.[a-z])?)\.?\s*$")

TOC_RE = re.compile(r"\.{5,}|(?:\. ){4,}")

CITE_TAIL = re.compile(r"(?:[(,§]|\b(?:UFC|UFGS|UFS|EP|EM|CFR|NFPA|IEEE|ANSI|ASTM|ACI|AISC|ASCE|section|sections|"
                       r"paragraph|paragraphs|para|table|appendix|and|or|to|see|per|of|in)\.?)\s*$", re.I)
                                                    # a line ending like this continues on the next line

INT_HEAD_RE = re.compile(r"^\s*(\d{1,2})\.?\s+([A-Z][A-Z0-9 ,/&()'-]{3,80})$")   # "4 SITE DISTRIBUTION"

def classify(doc):
  flags = set(doc.get("flags") or [])
  if flags & INACTIVE_FLAGS:
    return TIER_INACTIVE
  spaced = lambda x: re.sub(r"[_\-]+", " ", x.lower())
  base = spaced(os.path.basename(doc["path"]))
  name = base + " " + spaced(doc.get("title") or "")
  folders = [spaced(x) for x in doc["path"].split("/")[:-1]]
  for tid, label, role, pat in TIERS[:1]:
    if re.search(pat, base, re.I):
      return (tid, label, role)
  for tid, label, role, pat in TIERS[1:]:
    if re.search(pat, base if tid == "H07" else name, re.I):
      return (tid, label, role)
  folder_text = " ".join(folders)
  for tid, label, role, pat in TIERS[1:]:
    if tid != "H02" and re.search(pat, folder_text, re.I):
      return (tid, label, role)
  return TIER_OTHER

def rev_rank(rev):
  r = (rev or "").lower()
  r = re.sub(r"^(rev(ision)?|r|change|c)[ ._-]?", "", r)
  if r.isdigit():
    return (1, int(r))
  if r.isalpha():
    return (0, r)
  return (0, r)

def read_pages(doc):
  tf = doc.get("text_file")
  if not tf or not os.path.exists(tf):
    return []
  with open(tf, encoding="utf8", errors="replace") as f:
    raw = f.read()
  parts = re.split(r"^=== page (\d+) ===\n", raw, flags=re.M)
  pages = []
  for i in range(1, len(parts) - 1, 2):
    pages.append((int(parts[i]), parts[i + 1]))
  return pages

# ---------------------------------------------------------------- S2 sections and S3 candidates
def strip_running(pages):
  """Removes lines that repeat on more than 30% of pages (running headers and footers)."""
  if len(pages) < 4:
    return pages
  cnt = Counter()
  for _, t in pages:
    for l in set(x.strip() for x in t.splitlines() if x.strip()):
      cnt[l] += 1
  limit = max(3, int(0.3 * len(pages)))
  rep = {l for l, c in cnt.items() if c >= limit and len(l) < 120}
  return [(n, "\n".join(x for x in t.splitlines() if x.strip() not in rep)) for n, t in pages]

def split_sentences(text):
  text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
  text = re.sub(r"\s*\n\s*", " ", text).strip()
  out, start = [], 0
  for m in re.finditer(r"[.;!?](?=\s+(?:\(?[A-Z0-9\"“]))", text):
    end = m.end()
    prev = re.search(r"([A-Za-z.]+)\.$", text[start:end])
    if m.group(0) == "." and prev and prev.group(1).lower().rstrip(".") in ABBREV:
      continue
    if m.group(0) == "." and re.search(r"\b\d+\.$", text[start:end]) and end - start < 12:
      continue
    s = text[start:end].strip()
    if s:
      out.append(s)
    start = end
  tail = text[start:].strip()
  if tail:
    out.append(tail)
  return out

def sections_of(doc, pages):
  """Yields sections: dict(number, title, page, body lines). Line-based for prose; one per row for sheets."""
  secs = []
  cur = {"number": "", "title": "(start of document)", "page": pages[0][0] if pages else 1, "lines": []}
  sheet = doc["ext"] in (".xlsx", ".xlsm", ".csv", ".tsv")
  dxf = doc["ext"] == ".dxf"
  pending = None
  for pno, text in pages:
    for line in text.splitlines():
      s = line.strip()
      if not s:
        cur["lines"].append("")
        continue
      if TOC_RE.search(s):            # table of contents line: not content
        pending = None
        continue
      if not sheet and not dxf:
        m0 = NUM_ONLY_RE.match(s)
        if m0:                         # number alone on its line: the title follows on the next line
          pending = m0.group(1)
          continue
        if pending:
          secs.append(cur)
          cur = {"number": pending, "title": s[:120], "page": pno, "lines": [s]}
          pending = None
          continue
      if sheet:
        m = re.match(r"=== sheet (.+) ===", s)
        if m:
          secs.append(cur)
          cur = {"number": f"sheet {m.group(1)}", "title": m.group(1), "page": pno, "lines": []}
        else:
          cur["lines"].append(s.replace("\t", " | ") + ".")
          cur["lines"].append("")      # one row = one paragraph
        continue
      if dxf:
        m = re.match(r"\[(.+?)\] \(([-\d.]+), ([-\d.]+)\) (.*)", s)
        if m:
          cur["lines"].append(f"{m.group(4)} [drawing text, layer {m.group(1)}].")
          cur["lines"].append("")
        continue
      m = CLAUSE_RE.match(s) or INT_HEAD_RE.match(s)
      if m and (CITE_TAIL.search(next((x for x in reversed(cur["lines"]) if x.strip()), ""))
                or re.fullmatch(r"\d-\d{3}-\d{2}", m.group(1).strip())):
        m = None                       # "(UFC" + newline + "3-550-01 3-11.1.2 ...": a wrapped citation, not a heading
      if m and not re.match(r"^\d{1,2}[-.]\d{1,3}[-.]\d{2,4}\b.*\d{4}", s):
        secs.append(cur)
        cur = {"number": m.group(1).strip(), "title": m.group(2).strip()[:120], "page": pno, "lines": [m.group(2)]}
      else:
        if re.match(r"^(note|notes|exception|exceptions)\s*[:.-]", s, re.I):
          cur["lines"].append("")
        cur["lines"].append(s)
  secs.append(cur)
  return [x for x in secs if any(l.strip() for l in x["lines"])]

def paragraphs(lines):
  buf = []
  for l in lines + [""]:
    if l.strip():
      buf.append(l)
    elif buf:
      yield "\n".join(buf)
      buf = []

def classify_sentence(s):
  low = s.lower()
  mand = sorted({m.group(0).lower() for m in re.finditer(MANDATORY, s, re.I)})
  imp = re.match(IMPERATIVE, low)
  adv = sorted({m.group(0).lower() for m in re.finditer(ADVISORY, s, re.I)})
  nums = [f"{a} {b}".strip() for a, b in NUM_UNIT.findall(s)]
  comp = bool(re.search(COMPARATOR, s, re.I))
  kind = None
  if re.search(r"\bshall not\b|\bmust not\b|\bdo not\b|\bnot (be )?(permitted|allowed|authorized)|\bprohibit|" + PASSIVE_NEG, low):
    kind = "prohibition"
  elif mand or imp:
    kind = "limit" if (nums and comp) else "mandatory"
  elif nums and comp:
    kind = "limit"
  elif adv:
    kind = "advisory"
  terms = mand + ([imp.group(1)] if imp else [])
  return kind, terms, adv, nums

# ---------------------------------------------------------------- helpers for S2/S3
PRONOUN_START = re.compile(r"^(?:note:\s*|\(?[a-z0-9]{1,3}[.)]\s*)?(it|its|they|their|them|this|these|those|that|such|"
                           r"the same|each|either|both|which|said)\b", re.I)

GOVERNANCE_RE = re.compile(r"order of precedence|takes? precedence|shall govern|\bgoverns?\b|in case of conflict|"
                           r"in the event of (a )?conflict|more stringent|most stringent|stricter", re.I)

def is_heading(t):
  """A short title-case line with no binding words ("Design Loading.", "Pole Types"): context, not a rule."""
  t = t.strip()
  w = re.findall(r"[A-Za-z][\w'/-]*", t)
  if not w or len(t) > 70 or len(w) > 7 or re.search(MANDATORY, t, re.I) or re.search(r"\d\s?" + UNIT, t):
    return False
  return all(x[0].isupper() for x in w if len(x) > 3)

LIST_ITEM = re.compile(r"^(?:[•▪◦●\-–*]|\(?[a-z]{1,2}[.)]|\(?\d{1,2}[.)])\s")

def ident(s):
  return re.sub(r"[^a-z0-9]", "", s.lower())

def parent_numbers(num):
  """§3-11.5.5 -> 3-11.5, 3-11, 3; 3.7.9 -> 3.7, 3; B-2.1 -> B-2, B."""
  out, x = [], num or ""
  if not re.match(r"^(?:[A-Z]-)?\d", x):
    return out
  while True:
    m = re.match(r"^(.*\w)[.-][^.-]+$", x)
    if not m:
      break
    x = m.group(1)
    out.append(x)
  return out

def clause_blocks(lines):
  """Layout paragraphs of a section, cleaned up (decision D3). Returns clause texts."""
  out, kinds = [], []                      # kinds: "text", "list", "table"
  head = ""
  for b in paragraphs(lines):
    t = re.sub(r"(\w)-\n(\w)", r"\1\2", b)
    t = re.sub(r"\s*\n\s*", " ", t).strip()
    if not t:
      continue
    if is_heading(t):                      # heading block: carried into the next clause as context
      head = (head + " " + t).strip()
      continue
    if head:
      t = head.rstrip(".:") + ": " + t
      head = ""
    if out:
      prev, pk = out[-1], kinds[-1]
      short = len(t) < 40 and not re.search(r"[.!?]$", t)
      if prev.endswith(":") or (pk == "list" and LIST_ITEM.match(t)):
        out[-1] = prev + " " + t; kinds[-1] = "list"          # lead-in ':' + its list items
        continue
      if not re.search(r"[.:;!?)\]\"”]$", prev) and re.match(r"^[a-z(,;]", t):
        out[-1] = prev + " " + t                               # broken across a page or column
        continue
      if short and (pk == "table" or (len(prev) < 40 and not re.search(r"[.!?]$", prev))) and len(prev) < 1200:
        out[-1] = prev + " | " + t; kinds[-1] = "table"        # run of short cells
        continue
    out.append(t)
    kinds.append("text")
  res = []
  for t in out:                                                # split very long blocks at sentence boundaries
    if len(t) <= 2000:
      res.append(t)
      continue
    buf = ""
    for s in split_sentences(t):
      if buf and len(buf) + len(s) > 1500:
        res.append(buf)
        buf = ""
      buf = (buf + " " + s).strip()
    if buf:
      res.append(buf)
  return res

def parse_cites(s):
  """Document identifiers in a sentence, each with every section number listed after it."""
  cites, cite_secs = [], []
  ms = list(XREF.finditer(s))
  for i, m in enumerate(ms):
    ref = re.sub(r"\s+", " ", m.group(0)).strip()
    cites.append(ref)
    seg = s[m.end(): ms[i + 1].start() if i + 1 < len(ms) else len(s)]
    seg = re.sub(r"^\s*\([^)]{0,40}\)", "", seg)              # "(2016, Change 3)"
    here = []
    sm = re.match(r"[\s,]*(?:§\s*|sec(?:tion)?\.?\s*|para(?:graph)?\.?\s*|part\s+)?(\d{1,2})(?![\w.-])", seg, re.I)
    if sm and (ref.upper().startswith("UFGS") or re.match(r"\d{2} \d{2}", ref) or "section" in ref.lower()):
      here.append(sm.group(1))                                 # "UFGS 33 71 02 3" = part 3
    for t in SEC_TOKEN.finditer(seg):
      here.append(t.group(1) or t.group(2))
    cite_secs += [(ref, x) for x in here] or [(ref, "")]
  return sorted(set(cites)), cite_secs
