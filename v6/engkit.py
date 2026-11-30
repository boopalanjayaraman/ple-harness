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

"""Engineering toolkit, copied into the task container by the harness and run there.

v6's copy of v5/engkit.py, unchanged (v6 uses nothing outside its folder). v5's copy of common/engkit.py had one
change: `text` also reads a file that is not in the index (a deliverable, a saved result) directly.

General document tooling (nothing task-specific):

  python3 engkit.py build <root>            index every file, extract text, build the document graph
  python3 engkit.py search <regex> [path]   search the extracted text, with document and page
  python3 engkit.py text <path> [p1-p2]     print the extracted text of one document (pages optional)
  python3 engkit.py dxf <path>              layers, text, and drawn lengths per layer of a DXF drawing
  python3 engkit.py checkreg <register>     check a requirement register (CSV or XLSX) against the corpus

Outputs go to /tmp/eng: index.md (overview), documents.json (document graph), text/ (one text file
per document, with "=== page N ===" markers). Uses optional libraries when present (pymupdf,
pdfplumber, openpyxl, ezdxf, python-docx) and degrades to whatever is installed.
"""

import csv
import json
import math
import os
import re
import sys
import time
import unicodedata
import zipfile

OUT = os.environ.get("ENGKIT_OUT", "/tmp/eng")
TEXT_DIR = os.path.join(OUT, "text")
REC_DIR = os.path.join(OUT, "records")   # structured records (rows, drawing objects) for the graph builder
MAX_ROWS = 20000
DEADLINE_SEC = float(os.environ.get("ENGKIT_DEADLINE", "420"))
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", "site-packages"}
TEXT_EXT = {".txt", ".md", ".csv", ".tsv", ".json", ".xml", ".eml", ".idf", ".yaml", ".yml",
            ".html", ".htm", ".ini", ".cfg", ".inp", ".dat", ".log", ".py", ".cc", ".hh", ".h",
            ".c", ".cpp", ".ifc", ".sql", ".tex", ".rst"}
# Status flags from text must be SELF-referential: a document that says it supersedes another is the
# current one, not a superseded one. Only the title area (first ~1,500 characters) is read for flags.
SELF_STATUS = [
    # a marker about the document itself ("SUPERSEDED BY REVISION 3", "SUPERSEDED - replaced by ..."); a bare
    # "Superseded <name>" at the start of a line is a reference to another document (a transmittal's status column,
    # a wage determination's "Superseded General Decision Number") and is not counted
    ("SUPERSEDED", r"\(\s*superseded\s*\)|\bsuperseded\s+by\b|\b(?:has|have)\s+been\s+superseded\b"
                   r"|\bis\s+superseded\b|^\s*superseded\s*[-–:]\s*\w|-\s*superseded\b"),
    ("CANCELLED", r"\(\s*cancell?ed\s*\)|\b(?:has|have)\s+been\s+(?:cancell?ed|rescinded)\b|\bis\s+cancell?ed\b"
                  r"|^\s*cancell?ed\s*[-–:]\s*\w|-\s*cancell?ed\b"),
    ("WITHDRAWN", r"\(\s*withdrawn\s*\)|\b(?:has|have)\s+been\s+withdrawn\b|\bis\s+withdrawn\b"),
    ("NOT-BASIS-OF-DESIGN", r"not\s+the\s+basis\s+of\s+design"),
    ("DRAFT", r"\(\s*draft\s*\)|^\s*draft\b|not\s+for\s+construction"),
]
# Phrases worth showing the model but NOT turned into flags: they often refer to other documents.
MENTIONS = r"(supersed\w*|cancell?ed|rescind\w*|amend\w*|in lieu of|takes precedence|shall govern|governs?|" \
           r"reference only|must not be used|do not use|not the basis of design)\b"
NAME_STATUS = [("SUPERSEDED", r"supersed"), ("CANCELLED", r"cancel|rescind"), ("ARCHIVE", r"archive"),
               ("OBSOLETE", r"obsolete|_old\b|\bold_"), ("VOID", r"\bvoid"), ("TEMPLATE", r"template"),
               ("DRAFT", r"draft")]
REV_RE = re.compile(r"(?:\b|_)(rev(?:ision)?[ ._-]?([a-z0-9]{1,3}))(?=\b|_|\.|$)|(?:\b|_)(r(\d{1,2})(?:[._]\d)?)(?=_|\.|$)"
                    r"|(?:\b|_)(change[ _-]?(\d{1,2}))(?=\b|_|\.|$)|(?:\b|_)(c(\d{1,2}))(?=\.|_|$)", re.I)
DATE_RE = re.compile(r"\b(20\d\d|19\d\d)[-_](\d\d)[-_](\d\d)\b|\b(\d{1,2})\s+(January|February|March|April|May|June|"
                     r"July|August|September|October|November|December)\s+(\d{4})\b", re.I)


def norm(s):
  """NFKC-normalise (maps mathematical alphanumerics to plain letters) and tidy whitespace."""
  return unicodedata.normalize("NFKC", s or "").replace(" ", " ")


def safe_name(rel):
  return re.sub(r"[^A-Za-z0-9._-]+", "_", rel)[-180:] + ".txt"


def doc_key(name):
  n = os.path.splitext(name)[0].lower()
  n = re.sub(r"[_\- ]?(superseded|cancell?ed|archive|old|draft|final|current|issued|void|ifc)\b", "", n)
  n = re.sub(r"[_\- ]?rev(ision)?[ _.-]?[a-z0-9]{1,3}\b", "", n)
  n = re.sub(r"[_\- ]?(r\d{1,2}([._]\d)?|v\d{1,2}|change[ _-]?\d{1,2}|c\d{1,2})\b", "", n)
  n = re.sub(r"[_\- ]?(19|20)\d\d([_\-.]\d\d){0,2}\b", "", n)
  return re.sub(r"[^a-z0-9]+", "", n)


# ---------------------------------------------------------------- extraction
def pdf_pages(path):
  """Page texts. With pymupdf, one layout block (≈ paragraph) per chunk, separated by a blank line."""
  try:
    try:
      import pymupdf as fitz
    except ImportError:
      import fitz  # older pymupdf
    with fitz.open(path) as d:
      return ["\n\n".join(b[4].strip() for b in p.get_text("blocks") if b[6] == 0 and b[4].strip()) for p in d]
  except Exception:
    pass
  try:
    import pdfplumber
    with pdfplumber.open(path) as d:
      return [(p.extract_text() or "") for p in d.pages]
  except Exception:
    pass
  try:
    import subprocess
    out = subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, text=True, timeout=120).stdout
    return out.split("\f")
  except Exception:
    return []


def xlsx_text(path):
  try:
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
  except Exception as e:
    return [f"(could not open workbook: {e})"], 0
  parts = []
  for ws in wb.worksheets:
    parts.append(f"=== sheet {ws.title} ===")
    n = 0
    for row in ws.iter_rows(values_only=True):
      if any(v is not None for v in row):
        parts.append("\t".join("" if v is None else str(v) for v in row))
        n += 1
        if n >= 3000:
          parts.append("(sheet truncated at 3000 rows)")
          break
  return parts, len(wb.sheetnames)


def docx_text(path):
  try:
    import docx  # python-docx
    d = docx.Document(path)
    lines = [p.text for p in d.paragraphs if p.text.strip()]
    for t in d.tables:
      for r in t.rows:
        lines.append(" | ".join(c.text.strip() for c in r.cells))
    return lines
  except Exception:
    try:
      x = zipfile.ZipFile(path).read("word/document.xml").decode("utf8", "replace")
      return [re.sub(r"<[^>]+>", "", p) for p in re.findall(r"<w:p[ >].*?</w:p>", x, re.S) if re.sub(r"<[^>]+>", "", p).strip()]
    except Exception as e:
      return [f"(could not read docx: {e})"]


def dxf_summary(path, detail=False):
  try:
    import ezdxf
    doc = ezdxf.readfile(path)
  except Exception as e:
    return [f"(could not read DXF: {e})"]
  msp = doc.modelspace()
  units = {0: "unitless", 1: "inches", 2: "feet", 4: "mm", 5: "cm", 6: "m"}.get(doc.header.get("$INSUNITS", 0), "?")
  lines = [f"units: {units}"]
  layers = {}
  texts = []
  for e in msp:
    t = e.dxftype(); lay = e.dxf.layer
    L = layers.setdefault(lay, {"entities": {}, "length": 0.0, "polylines": []})
    L["entities"][t] = L["entities"].get(t, 0) + 1
    try:
      if t == "LINE":
        L["length"] += math.dist(e.dxf.start[:2], e.dxf.end[:2])
      elif t in ("LWPOLYLINE", "POLYLINE"):
        pts = [tuple(p[:2]) for p in (e.get_points() if t == "LWPOLYLINE" else [v.dxf.location for v in e.vertices])]
        closed = bool(e.closed) if hasattr(e, "closed") else False
        seg = sum(math.dist(a, b) for a, b in zip(pts, pts[1:])) + (math.dist(pts[-1], pts[0]) if closed and len(pts) > 2 else 0)
        L["length"] += seg
        L["polylines"].append((round(seg, 3), closed, [(round(x, 3), round(y, 3)) for x, y in pts]))
      elif t in ("TEXT", "MTEXT"):
        s = e.dxf.text if t == "TEXT" else e.plain_text()
        p = e.dxf.insert
        texts.append((lay, round(p[0], 2), round(p[1], 2), norm(s).replace("\n", " / ")))
      elif t == "CIRCLE":
        L.setdefault("circles", []).append((round(e.dxf.center[0], 3), round(e.dxf.center[1], 3), round(e.dxf.radius, 4)))
    except Exception:
      pass
  lines.append("layers (entity counts; total drawn length of lines and polylines on the layer):")
  for lay, L in sorted(layers.items()):
    lines.append(f"  {lay}: {L['entities']}  drawn length {L['length']:.3f}")
    if detail:
      for seg, closed, pts in L["polylines"][:40]:
        lines.append(f"     polyline length {seg} {'closed' if closed else 'open'} vertices {pts[:12]}{' ...' if len(pts) > 12 else ''}")
      for c in L.get("circles", [])[:60]:
        lines.append(f"     circle centre ({c[0]}, {c[1]}) radius {c[2]}")
  lines.append("text entities (layer, x, y, text):")
  for lay, x, y, s in texts[: (2000 if detail else 400)]:
    lines.append(f"  [{lay}] ({x}, {y}) {s}")
  return lines


def extract(path, ext):
  """Returns (list of page strings, info dict)."""
  info = {}
  if ext == ".pdf":
    pages = [norm(p) for p in pdf_pages(path)]
    info["pages"] = len(pages)
    return pages, info
  if ext in (".xlsx", ".xlsm"):
    parts, n = xlsx_text(path); info["sheets"] = n
    return ["\n".join(parts)], info
  if ext == ".docx":
    return [norm("\n".join(docx_text(path)))], info
  if ext == ".dxf":
    return ["\n".join(dxf_summary(path))], info
  if ext in TEXT_EXT or ext == "":
    try:
      with open(path, "r", encoding="utf8", errors="replace") as f:
        s = f.read(400_000)
      if os.path.getsize(path) > 400_000:
        s += f"\n(file truncated for indexing: {os.path.getsize(path)} bytes in total; read it with Python for the full content)"
      return [norm(s)], info
    except Exception as e:
      return [f"(could not read: {e})"], info
  return [], info


# ---------------------------------------------------------------- structured records (harness v3, Stage A3)
def _cell(v):
  if v is None:
    return ""
  if isinstance(v, float) and v.is_integer():
    return int(v)
  return v if isinstance(v, (int, float)) else norm(str(v)).strip()


def records(path, ext):
  """Rows of sheets / CSV files and objects of drawings, as JSON-able data. None for other types."""
  if ext in (".xlsx", ".xlsm"):
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    tables = []
    for ws in wb.worksheets:
      rows = []
      for i, row in enumerate(ws.iter_rows(values_only=True), 1):
        if any(v is not None and str(v).strip() for v in row):
          rows.append([i] + [_cell(v) for v in row])
          if len(rows) >= MAX_ROWS:
            break
      tables.append({"sheet": ws.title, "rows": rows})
    return {"kind": "tables", "tables": tables}
  if ext in (".csv", ".tsv"):
    with open(path, newline="", encoding="utf8", errors="replace") as f:
      rows = [[i] + [norm(c).strip() for c in r] for i, r in enumerate(csv.reader(f, delimiter="\t" if ext == ".tsv" else ","), 1)
              if any(c.strip() for c in r)][:MAX_ROWS]
    return {"kind": "tables", "tables": [{"sheet": "", "rows": rows}]}
  if ext == ".dxf":
    import ezdxf
    doc = ezdxf.readfile(path)
    units = {0: "unitless", 1: "inches", 2: "feet", 4: "mm", 5: "cm", 6: "m"}.get(doc.header.get("$INSUNITS", 0), "?")
    objs = []
    for e in doc.modelspace():
      t, lay = e.dxftype(), e.dxf.layer
      o = {"type": t, "layer": lay}
      try:
        if t in ("TEXT", "MTEXT"):
          o.update(text=norm(e.dxf.text if t == "TEXT" else e.plain_text()).replace("\n", " / "),
                   x=round(e.dxf.insert[0], 3), y=round(e.dxf.insert[1], 3))
        elif t == "LINE":
          o.update(points=[[round(e.dxf.start[0], 3), round(e.dxf.start[1], 3)], [round(e.dxf.end[0], 3), round(e.dxf.end[1], 3)]])
        elif t in ("LWPOLYLINE", "POLYLINE"):
          pts = [tuple(p[:2]) for p in (e.get_points() if t == "LWPOLYLINE" else [v.dxf.location for v in e.vertices])]
          o.update(points=[[round(x, 3), round(y, 3)] for x, y in pts], closed=bool(getattr(e, "closed", False)))
        elif t == "CIRCLE":
          o.update(x=round(e.dxf.center[0], 3), y=round(e.dxf.center[1], 3), r=round(e.dxf.radius, 4))
        elif t == "POINT":
          o.update(x=round(e.dxf.location[0], 3), y=round(e.dxf.location[1], 3))
        elif t == "INSERT":
          o.update(block=e.dxf.name, x=round(e.dxf.insert[0], 3), y=round(e.dxf.insert[1], 3),
                   attribs={a.dxf.tag: norm(a.dxf.text) for a in getattr(e, "attribs", [])})
        else:
          continue
      except Exception:
        continue
      objs.append(o)
      if len(objs) >= MAX_ROWS:
        break
    return {"kind": "drawing", "units": units, "objects": objs}
  return None


# ---------------------------------------------------------------- build
def build(root):
  t0 = time.time()
  os.makedirs(TEXT_DIR, exist_ok=True)
  files = []
  for d, dirs, fs in os.walk(root):
    dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS and not x.startswith("."))
    if os.path.abspath(d).startswith(os.path.abspath(OUT)):
      continue
    for f in sorted(fs):
      if f.startswith(".") or f.endswith((".pyc", ".keep")):
        continue
      files.append(os.path.join(d, f))
      if len(files) >= 4000:
        break
  docs = []
  for p in files:
    rel = os.path.relpath(p, root); ext = os.path.splitext(p)[1].lower(); name = os.path.basename(p)
    rec = {"path": rel, "abs": p, "ext": ext, "bytes": os.path.getsize(p), "key": doc_key(name),
           "flags": [], "status_text": [], "revision": "", "dates": [], "title": "", "text_file": ""}
    low = rel.lower()
    for flag, pat in NAME_STATUS:
      if re.search(pat, low):
        rec["flags"].append(flag)
    m = REV_RE.search(name)
    if m:
      rec["revision"] = next(g for g in m.groups() if g)
    if time.time() - t0 < DEADLINE_SEC:
      try:
        pages, info = extract(p, ext)
      except Exception as e:
        pages, info = [f"(extraction failed: {e})"], {}
      rec.update(info)
      try:
        r = records(p, ext)
        if r:
          os.makedirs(REC_DIR, exist_ok=True)
          rf = os.path.join(REC_DIR, safe_name(rel)[:-4] + ".json")
          with open(rf, "w") as f:
            json.dump(r, f)
          rec["records_file"] = rf
      except Exception as e:
        rec["records_error"] = str(e)[:200]
      if pages:
        tf = os.path.join(TEXT_DIR, safe_name(rel))
        with open(tf, "w", encoding="utf8") as f:
          for i, pg in enumerate(pages, 1):
            f.write(f"=== page {i} ===\n{pg}\n")
        rec["text_file"] = tf
        head = "\n".join(pages[:2])[:6000]
        title_area = head[:1500]
        first = [l.strip() for l in head.splitlines() if len(l.strip()) > 3]
        rec["title"] = " | ".join(first[:2])[:160]
        for flag, pat in SELF_STATUS:
          # case-insensitive only in the first lines; upper-case markers anywhere in the title area
          mm = re.search(pat, title_area[:600], re.I | re.M) or re.search(pat.upper().replace("\\B", "\\b").replace("\\S", "\\s"), title_area, re.M)
          if mm:
            a = max(0, mm.start() - 80); b = min(len(title_area), mm.end() + 100)
            rec["status_text"].append(f"{flag}: ...{re.sub(r'[ \t\r\n]+', ' ', title_area[a:b]).strip()}...")
            if flag not in rec["flags"]:
              rec["flags"].append(flag)
        for mm in re.finditer(r"\bthis\s+(?:revision|edition|document|standard|memorandum|letter|amendment|addendum)"
                              r"\s+(supersedes|amends|replaces|cancels)\s+([^.\n]{3,120})", head, re.I):
          rec.setdefault("relations", []).append(f"{mm.group(1).upper()}: {re.sub(r'[ \t\r\n]+', ' ', mm.group(2)).strip()}")
        for mm in re.finditer(MENTIONS + r"[^.\n]{0,120}", head, re.I):
          rec.setdefault("mentions", []).append(re.sub(r"[ \t\r\n]+", " ", mm.group(0))[:160])
          if len(rec["mentions"]) >= 4:
            break
        rec["dates"] = sorted({"".join(g for g in d if g) and " ".join(g for g in d if g) for d in DATE_RE.findall(head)})[:4]
    else:
      rec["title"] = "(not extracted: indexing time limit; use `engkit.py text` to extract on demand)"
    docs.append(rec)
  groups = {}
  for r in docs:
    if len(r["key"]) >= 5:
      groups.setdefault(r["key"], []).append(r["path"])
  groups = {k: v for k, v in groups.items() if len(v) > 1}
  for r in docs:
    r["same_document_other_versions"] = [x for x in groups.get(r["key"], []) if x != r["path"]]
  with open(os.path.join(OUT, "documents.json"), "w") as f:
    json.dump({"root": root, "documents": docs, "revision_groups": groups}, f, indent=1)
  write_index(root, docs, groups, time.time() - t0)
  print(open(os.path.join(OUT, "index.md")).read()[:20000])


def write_index(root, docs, groups, secs):
  L = [f"# Document index of {root}", f"{len(docs)} files, indexed in {secs:.0f} s. Extracted text: {TEXT_DIR}/ "
       "(one file per document, '=== page N ===' markers). Search: `python3 /tmp/eng/engkit.py search '<regex>'`.", ""]
  flagged = [d for d in docs if d["flags"]]
  if flagged:
    L.append("## Documents flagged by their OWN status (file name or title area) - check before using or citing")
    for d in flagged:
      L.append(f"- `{d['path']}` **{', '.join(d['flags'])}**" + (f" (rev {d['revision']})" if d["revision"] else ""))
      for s in d["status_text"][:2]:
        L.append(f"    - {s}")
    L.append("")
  rel = [d for d in docs if d.get("relations")]
  if rel:
    L.append("## Stated relations (this document supersedes / amends / replaces another)")
    for d in rel:
      L.append(f"- `{d['path']}`: " + "; ".join(d["relations"][:3]))
    L.append("")
  men = [d for d in docs if d.get("mentions") and not d["flags"]]
  if men:
    L.append("## Status-related wording near the start of other documents (often about OTHER documents; read in context)")
    for d in men:
      L.append(f"- `{d['path']}`: " + " || ".join(d["mentions"][:2]))
    L.append("")
  if groups:
    L.append("## Same document, more than one file (revisions or copies): decide which governs")
    for k, v in groups.items():
      L.append(f"- {' | '.join(v)}")
    L.append("")
  L.append("## All files")
  L.append("| path | type | size | pages/sheets | rev | flags | title |")
  L.append("|---|---|---|---|---|---|---|")
  for d in docs:
    ps = d.get("pages") or d.get("sheets") or ""
    L.append(f"| {d['path']} | {d['ext'] or '-'} | {d['bytes']:,} | {ps} | {d['revision']} | {','.join(d['flags'])} | {d['title'][:90]} |")
  with open(os.path.join(OUT, "index.md"), "w") as f:
    f.write("\n".join(L) + "\n")


# ---------------------------------------------------------------- queries
def load_docs():
  with open(os.path.join(OUT, "documents.json")) as f:
    return json.load(f)


def search(pattern, scope=None, limit=60):
  rx = re.compile(pattern, re.I)
  n = 0
  for d in load_docs()["documents"]:
    if not d["text_file"] or (scope and scope.lower() not in d["path"].lower()):
      continue
    page = 0
    lines = open(d["text_file"], encoding="utf8", errors="replace").read().splitlines()
    for i, line in enumerate(lines):
      m = re.match(r"=== page (\d+) ===", line)
      if m:
        page = int(m.group(1)); continue
      if rx.search(line):
        ctx = " ".join(x.strip() for x in lines[max(0, i - 1): i + 2])
        flags = f" [{','.join(d['flags'])}]" if d["flags"] else ""
        print(f"{d['path']}{flags} p{page}: {ctx[:400]}")
        n += 1
        if n >= limit:
          print(f"(stopped at {limit} hits; narrow the pattern or pass a path)"); return


def text(path, pages=None):
  docs = load_docs()["documents"]
  hit = [d for d in docs if path in (d["path"], d["abs"]) or d["path"].endswith(path)]
  if not hit and os.path.isfile(path):   # a file outside the index (a deliverable, a saved result): read it directly
    hit = [{"abs": path, "ext": os.path.splitext(path)[1].lower(), "text_file": ""}]
  if not hit:
    print("no such document in the index"); return
  d = hit[0]
  if not d["text_file"]:
    pg, _ = extract(d["abs"], d["ext"])
    s = "".join(f"=== page {i} ===\n{p}\n" for i, p in enumerate(pg, 1))
  else:
    s = open(d["text_file"], encoding="utf8", errors="replace").read()
  if pages:
    a, _, b = pages.partition("-"); a = int(a); b = int(b or a)
    parts = re.split(r"(?==== page \d+ ===)", s)
    s = "".join(p for p in parts if (m := re.match(r"=== page (\d+) ===", p)) and a <= int(m.group(1)) <= b)
  print(s[:60000])


def read_register(path):
  rows = []
  if path.lower().endswith((".xlsx", ".xlsm")):
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    for ws in wb.worksheets:
      it = ws.iter_rows(values_only=True); hdr = None
      for r in it:
        if hdr is None:
          if r and any(isinstance(v, str) and v.strip().lower() == "document" for v in r):
            hdr = [str(v).strip().lower() if v else "" for v in r]
          continue
        if any(v is not None for v in r):
          rows.append({hdr[i]: ("" if v is None else str(v)) for i, v in enumerate(r) if i < len(hdr)})
      if hdr:
        break
  else:
    with open(path, newline="", encoding="utf8", errors="replace") as f:
      rd = csv.DictReader(f)
      rows = [{(k or "").strip().lower(): (v or "") for k, v in r.items()} for r in rd]
  return rows


def checkreg(path):
  """Flags register rows that cite a document not in the corpus, a flagged (superseded/cancelled/...)
  document, or a clause whose identifier does not appear in the cited document's text."""
  docs = load_docs()["documents"]
  rows = read_register(path)
  if not rows:
    print("no rows found (needs a header row with a 'document' column)"); return
  texts = {}

  def tokens(s):
    s = s.lower().replace("_", " ")
    s = re.sub(r"\brev(?:ision)?[\s.\-]*([a-z0-9]{1,3})\b", r"rev\1", s)   # "Rev 4" / "rev_4" -> "rev4"
    s = re.sub(r"\bchange[\s\-]*(\d{1,2})\b", r"change\1", s)
    return [t for t in re.findall(r"[a-z0-9]+", s) if len(t) > 1 or t.isdigit()]

  def find_doc(cite):
    ct = set(tokens(cite)); best, score = None, 0.0
    for d in docs:
      dt = set(tokens(os.path.splitext(os.path.basename(d["path"]))[0] + " " + d["title"]))
      s = len(ct & dt) / max(1, len(ct))
      revs = {t for t in ct if t.startswith("rev")}
      if revs and revs & dt:
        s += 0.5                      # the cited revision matches this file's revision
      elif revs and any(t.startswith("rev") for t in dt):
        s -= 0.3                      # this file carries a different revision
      if not d["flags"]:
        s += 0.01                     # on a tie, prefer the unflagged document
      if s > score:
        best, score = d, s
    return best, score

  bad = 0
  for i, r in enumerate(rows, 1):
    doc = r.get("document", ""); clause = r.get("clause", "")
    issues = []
    d, s = find_doc(doc)
    if not doc.strip():
      issues.append("no document")
    elif s < 0.5:
      issues.append("document not found in the corpus (may be fine for a national code adopted by reference, cited by name)")
    else:
      if any(f in d["flags"] for f in ("SUPERSEDED", "CANCELLED", "WITHDRAWN", "VOID", "NOT-BASIS-OF-DESIGN", "ARCHIVE", "OBSOLETE")):
        resolution = " ".join(r.values()).lower()
        if not re.search(r"supersed|cancel|not govern|set aside|withdrawn|not the basis|reference only", resolution):
          issues.append(f"cites a flagged document ({', '.join(d['flags'])}) as if it governed")
      if clause.strip() and d["text_file"]:
        if d["path"] not in texts:
          texts[d["path"]] = open(d["text_file"], encoding="utf8", errors="replace").read().lower()
        ids = re.findall(r"\d+(?:[.\-]\d+)+[a-z]?|\b[a-z]?\d+\.\d+\b|table\s*[\w.\-]+|article\s*\d+", clause.lower())
        if ids and not any(x.replace(" ", "") in texts[d["path"]].replace(" ", "") for x in ids):
          issues.append(f"clause '{clause}' not found in the text of {d['path']}")
    if len(re.findall(r"\d+(?:\.\d+)?", r.get("value", ""))) > 3:
      issues.append("several values in one row: split it into one row per requirement (never drop one)")
    if issues:
      bad += 1
      print(f"row {i}: {doc} | {clause} -> " + "; ".join(issues))
  print(f"\n{len(rows)} rows checked, {bad} with issues ({100 * (1 - bad / len(rows)):.0f}% clean).")


def main():
  if len(sys.argv) < 2:
    print(__doc__); return
  cmd, args = sys.argv[1], sys.argv[2:]
  if cmd == "build":
    build(args[0] if args else os.getcwd())
  elif cmd == "search":
    search(args[0], args[1] if len(args) > 1 else None)
  elif cmd == "text":
    text(args[0], args[1] if len(args) > 1 else None)
  elif cmd == "dxf":
    print("\n".join(dxf_summary(args[0], detail=True))[:80000])
  elif cmd == "checkreg":
    checkreg(args[0])
  else:
    print(__doc__)


if __name__ == "__main__":
  main()
