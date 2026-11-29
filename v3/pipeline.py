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

"""Harness v3: everything through the graph (design: ple-research/knowledge/harness-v3-design.md).

Stage A  the harness builds the task graph (no model): engkit extracts the documents in the task container, the
         harness fetches the extraction and builds the graph here (graphkit, spaCy).
Stage B  the model plans in a fixed JSON form; a reviewer writes a blind checklist of what the objective needs, then
         maps it to the plan; code checks coverage. Gaps go back to the planner (at most PLAN_ROUNDS).
Stage C  each plan task runs in a fresh, small context: its goal, index lines of the rules, data, methods and earlier
         results for its entities, and the requirements it must answer for. The model reaches content only through
         graph tools; it never gets a file tool or a path to read. Tool results are kept in a context memory: the
         conversation holds the newest one in full and stubs for the rest, fetched again with get(id).
Stage D  the harness checks the deliverables and the answered requirements in code, runs one fix task if needed,
         and writes the requirement register itself.
"""

import asyncio
import gzip
import io
import json
import os
import re
import tarfile
import tempfile
import time
from collections import Counter, defaultdict

import openai

from common import llm as h

from . import graphkit as gk

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the repository root
ENG = "/tmp/eng"                      # extraction output in the task container
WORK = "/tmp/work"                    # the model's code runs here (an empty folder, not the task folder)
CALL_CAP_TOKENS = int(os.environ.get("CALL_CAP_TOKENS", "30000"))
MAX_TASKS = int(os.environ.get("MAX_TASKS", "8"))
MAX_CALLS_PER_TASK = int(os.environ.get("MAX_CALLS_PER_TASK", "40"))
PLAN_ROUNDS = 2
INDEX_LINES = {"rules": 45, "data": 20, "methods": 8, "work": 30}
TASK_TIME_SEC = float(os.environ.get("TASK_TIME_SEC", "21600"))   # the competition's limit, when the session sends none
STALL_SEC = float(os.environ.get("STALL_SEC", "600"))   # a model call with no answer this long is sent again
DIAG_DIR = os.environ.get("V3_DIAG_DIR", "")   # dev runs only: each call's context is saved here (task content!)
STUB_ARGS = os.environ.get("V3_STUB_ARGS", "1") == "1"
STOP_AFTER = os.environ.get("V3_STOP_AFTER", "")   # dev only: "B" stops after planning, "T1" after the first task
PLAN_SHARE, CHECK_SHARE = 0.12, 0.15


def tok(s):
  return len(s) // 4


# ---------------------------------------------------------------- prompts (written for v3; nothing from v1/v2)
PRINCIPLES = """How you work in this harness:
- All content of the task's documents reaches you through the task graph. The graph holds the project's documents \
as clauses and requirements (each with a level: L1 the project's own governing documents, L2 code sections the \
project adopts, L3 codes the project cites, L4 other codes), the project data (table rows, drawing objects with \
coordinates), formula clauses (methods), entity types (things the rules are about) and the results of earlier work. \
You have no file tools and do not need any.
- Superseded or inactive documents are marked in the graph; never apply them.
- Ids you see (R..., C..., W..., T..., M..., E..., X...) are stable; cite them in your answers."""

PLANNER_SYS = PRINCIPLES + """

You are the planning engineer. Plan from what is in front of you: the task, its specification, the project \
overview (every document, data table and drawing in the task graph) and the constraint families of the governing \
documents. You do not research the documents; the engineers who carry out the tasks do, with graph tools. Reply \
with a plan that another engineer will carry out task by task. Each task gets a fresh context: only its goal, \
the graph index for its entities, and the results of the tasks it depends on. So each task must be self-contained \
and name the entities (in plain words) whose rules and data it needs.

Reply with the plan as JSON in a ```json block, exactly in this form:
{"tasks": [{"id": "T1", "goal": "...", "deliverable_parts": ["..."], "items": ["..."], "entities": ["..."], \
"depends_on": [], "method": "...", "done_when": "..."}]}
Rules for the plan:
- 3 to MAX_TASKS tasks, in execution order. T1 writes a complete first version of every deliverable (every part, \
every item, provisional values allowed) so something gradable exists early. The last task completes and checks \
every deliverable against the specification.
- deliverable_parts names the deliverables and their parts (sheets, sections, files) as the specification names \
them; items names the item ids the task covers; entities are the physical, design, cost or regulatory things the \
task works on; depends_on lists earlier task ids whose results it uses.
- Every deliverable part and every item of the specification must be covered by some task.
- A part marked "written by the harness" (the requirement register) is not a task for anyone: the harness writes it \
from the requirements each task answers for.
- Name entities in plain engineering words (what the task designs, checks or prices)."""

CHECKLIST_SYS = PRINCIPLES + """

You are an independent reviewing engineer. You have NOT seen any plan. Your job is a checklist against which a plan \
can be checked, written from what is in front of you: the task, its specification, and the constraint families the \
harness found in the project's governing documents. You do not research the documents; the harness tracks every \
individual requirement separately. List what a complete answer needs: each deliverable and part, each item, each \
calculation the outcome depends on, each constraint family the design must satisfy, and each judged aspect. One line \
per need, specific enough that someone can tell whether a plan covers it. Reply with JSON in a ```json block:
{"checklist": [{"id": "K1", "need": "...", "kind": "deliverable|item|calculation|constraint|judging"}]}"""

MAPPING_SYS = PRINCIPLES + """

You are the same reviewing engineer. You get your own checklist and a plan written by someone else. For each \
checklist line, name the plan task that delivers it, or null if no task does. Do not be generous: a task covers a \
need only if its goal, parts or method clearly include it. Also name any task that bundles more separate pieces of \
work than one engineer can carry out in one sitting (it should be split), with the reason. Reply with JSON in a \
```json block:
{"mapping": [{"check": "K1", "task": "T2", "note": "..."}], "overloaded": [{"task": "T1", "reason": "..."}]}"""

WORKER_SYS = PRINCIPLES + """

You are the engineer carrying out ONE task of a plan. Work only on this task.
- graph_query(key) returns a node and its neighbours as one-line index entries with ids; get(id) returns the full \
content of one node (long ones in pages). Ask for one thing at a time; each result shows at most about 2k tokens.
- Look up rules and data with graph_query and get; compute with run_python. Code runs in an empty work folder; it \
reads task data only through the `gapi` module there: gapi.get(id) -> dict of a node, gapi.rows(table_id) -> list of \
row dicts, gapi.copy_document(doc_id, dest) copies a source document (for example a template workbook) to dest. Do \
not open, list or search the task's folders from code.
- Save every calculation as a script in the work folder and re-run it rather than retyping numbers. Write \
deliverables only to the output folder named in your task (absolute path; `output/` in the work folder points to it).
- The requirements listed under "Requirements you answer for" were assigned to this task by the harness. For each \
one, call answer with its outcome: applied (with the value you used and what it applies to), not_applicable (with \
the reason), or noted (informational). You may also answer for any other requirement you apply.
- A part marked "written by the harness" (the requirement register) is written by the harness from your answers; \
do not write it yourself.
- When the task is done, call finish with your results (each with a name, value, unit and where it is stored) and a \
short report. finish is refused while requirements assigned to you are unanswered."""


# ---------------------------------------------------------------- tool definitions
def fn(name, desc, props, req):
  return {"type": "function", "function": {"name": name, "description": desc,
                                            "parameters": {"type": "object", "properties": props, "required": req}}}


T_QUERY = fn("graph_query", "Look up a key in the task graph (an entity in plain words, a document name, a clause or "
             "section, an item id, a table name, or a node id). Returns the node(s) and their neighbours as one-line "
             "index entries with ids.",
             {"key": {"type": "string"}, "depth": {"type": "integer", "description": "1 (default) or 2"},
              "only": {"type": "string", "description": "optional: requirement, clause, data, method, entity, document"}},
             ["key"])
T_GET = fn("get", "Full content of one node: a clause with its requirements, a requirement, a data table (with "
           "rows; use start to page), a data record, a drawing layer with its objects, a method, or an earlier result.",
           {"id": {"type": "string"}, "start": {"type": "integer", "description": "first row for tables (default 0)"}},
           ["id"])
T_RUN = fn("run_python", "Run Python 3 code in the work folder (120 s limit). Returns stdout and stderr. Use the gapi "
           "module for task data. Save scripts to files and re-run them.",
           {"code": {"type": "string"}, "save_as": {"type": "string", "description": "optional script file name"}},
           ["code"])
T_ANSWER = fn("answer", "Record outcomes for requirements (by id).",
              {"outcomes": {"type": "array", "items": {"type": "object", "properties": {
                  "id": {"type": "string"},
                  "outcome": {"type": "string", "enum": ["applied", "not_applicable", "noted"]},
                  "value": {"type": "string", "description": "the value or limit used, with unit"},
                  "applies_to": {"type": "string", "description": "items or parts it applies to"},
                  "note": {"type": "string"}}, "required": ["id", "outcome"]}}},
              ["outcomes"])
T_FINISH = fn("finish", "End this task with its results and a short report.",
              {"results": {"type": "array", "items": {"type": "object", "properties": {
                  "name": {"type": "string"}, "value": {"type": "string"}, "unit": {"type": "string"},
                  "where": {"type": "string"}}, "required": ["name", "value"]}},
               "report": {"type": "string"}},
              ["report"])
TASK_TOOLS = [T_QUERY, T_GET, T_RUN, T_ANSWER, T_FINISH]


# ---------------------------------------------------------------- run state
class Run:
  def __init__(self, session):
    self.s = session
    self.data = None
    self.view = None
    self.spec = None
    self.results = {}                 # result id -> {"task", "name", "value", "unit", "where", "text"}
    self.memory = {}                  # tool-result id -> full text (context memory)
    self.answers = {}                 # requirement id -> outcome dict
    self.obligations = defaultdict(list)   # task id -> [requirement ids]
    self.audit = []                   # file-access events seen in the model's code
    self.calls = []                   # per-call size log
    self.n_mem = 0
    self.local = None                 # local folder with the fetched extraction

  async def log(self, text):
    await self.s.log(text)
    if DIAG_DIR:                      # dev runs: the log is also written as it goes, not only at the end
      try:
        await self.s.write_file(f"{DIAG_DIR}/harness-log.txt", time.strftime("%H:%M:%S ") + text + "\n", append=True)
      except Exception:  # pylint: disable=broad-exception-caught
        pass


async def diag(run, name, text):
  if not DIAG_DIR:
    return
  try:
    await run.s.write_file(f"{DIAG_DIR}/{name}", text)
  except Exception:  # pylint: disable=broad-exception-caught
    pass


# ---------------------------------------------------------------- Stage A
async def stage_a(run):
  s = run.s
  with open(os.path.join(ROOT, "common", "engkit.py"), encoding="utf8") as f:
    await s.write_file(f"{ENG}/engkit.py", f.read())
  r = await s.exec(f"mkdir -p {WORK} && cd {json.dumps(s.workdir)} && ENGKIT_DEADLINE=480 ENGKIT_OUT={ENG} "
                   f"python3 {ENG}/engkit.py build {json.dumps(s.workdir)} > {ENG}/build.log 2>&1; echo exit $?",
                   timeout_sec=600)
  await run.log(f"stage A: extraction {r.get('output', '').strip()[-200:]}")
  r = await s.exec(f"cd {ENG} && tar czf bundle.tgz documents.json text records 2>/dev/null; "
                   f"split -b 9000000 -d bundle.tgz bundle.part. && ls bundle.part.*", timeout_sec=300)
  parts = [p for p in r.get("output", "").split() if p.startswith("bundle.part.")]
  blob = b"".join([await s.read_file(f"{ENG}/{p}") for p in sorted(parts)])
  run.local = tempfile.mkdtemp(prefix="v3eng-")
  with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tf:
    tf.extractall(run.local, filter="data")
  dj = os.path.join(run.local, "documents.json")
  docs = json.load(open(dj))
  for d in docs["documents"]:
    for k in ("text_file", "records_file"):
      if d.get(k):
        d[k] = d[k].replace(ENG, run.local, 1)
  json.dump(docs, open(dj, "w"))
  ins = os.path.join(run.local, "instruction.md")
  open(ins, "w").write(s.instruction or "")
  t0 = time.time()
  run.data = await asyncio.to_thread(gk.build_graph, run.local, ins, False, False)
  run.view = gk.View(run.data)
  run.spec = spec_of(run.data)
  st = run.data["stats"]
  await run.log(f"stage A: graph {len(run.data['nodes'])} nodes in {time.time() - t0:.0f} s; "
                + ", ".join(f"{k} {v}" for k, v in sorted(st.items())))
  # data for the model's code (gapi): tables with rows, records, drawing objects, methods, document paths
  keep = {"data table", "data record", "drawing layer", "drawing object", "method", "document", "entity instance"}
  nodes = {k: v for k, v in run.data["nodes"].items() if v["class"] in keep}
  rows = defaultdict(list)
  for e in run.data["edges"]:
    if e[1] == "row_of":
      rows[e[2]].append(e[0])
  payload = gzip.compress(json.dumps({"nodes": nodes, "rows": rows, "root": s.workdir}).encode())
  for i in range(0, len(payload), 9_000_000):
    await s.write_file(f"{WORK}/.gapi.json.gz", payload[i:i + 9_000_000], append=i > 0)
  await s.write_file(f"{WORK}/gapi.py", GAPI)
  absd = [d["path"] for d in run.spec["deliverables"] if d["path"].startswith("/")]
  run.outdir = os.path.dirname(absd[0]) if absd else os.path.join(s.workdir, "output")
  r = await s.exec(f"mkdir -p {json.dumps(run.outdir)} && ln -sfn {json.dumps(run.outdir)} {WORK}/output && ls -ld {WORK}/output",
                   timeout_sec=30)
  await run.log(f"stage A: deliverables go to {run.outdir} (work folder link: {r.get('output', '').strip()[-120:]})")


GAPI = '''"""Task data for your code (written by the harness). Do not open the task's folders directly."""
import gzip, json, os, shutil
_D = None
def _d():
  global _D
  if _D is None:
    _D = json.load(gzip.open(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".gapi.json.gz")))
  return _D
def get(node_id):
  """The node (dict with class, key, value, attrs, source) for a data, drawing, method or document id."""
  return _d()["nodes"][node_id]
def rows(table_id):
  """The rows of a data table as a list of dicts (column -> value)."""
  return [_d()["nodes"][r]["value"]["cells"] for r in _d()["rows"].get(table_id, [])]
def objects(layer_id):
  """The drawing objects on a layer (type, x, y, points, text, ...)."""
  return [n["value"] for n in _d()["nodes"].values() if n["class"] == "drawing object" and n["source"].get("layer") == _d()["nodes"][layer_id]["key"] and n["source"].get("doc") == _d()["nodes"][layer_id]["source"].get("doc")]
def copy_document(doc_id, dest):
  """Copy a source document (e.g. a template workbook) to dest, to fill it in."""
  src = os.path.join(_d()["root"], _d()["nodes"][doc_id]["value"]["path"])
  os.makedirs(os.path.dirname(os.path.abspath(dest)) or ".", exist_ok=True)
  shutil.copy(src, dest)
  return dest
'''


def spec_of(data):
  n = data["nodes"]
  sp = {"deliverables": [], "parts": [], "items": [], "asks": [], "constraints": [], "judging": [], "dates": [],
        "title": ""}
  part_owner = {e[0]: e[2] for e in data["edges"] if e[1] == "part_of"}
  for x in n.values():
    c = x["class"]
    if c == "task":
      sp["title"] = x["value"].get("title", "")
    elif c == "deliverable":
      sp["deliverables"].append({"id": x["id"], "name": x["key"], "path": x["value"].get("path", "")})
    elif c == "deliverable part":
      own = part_owner.get(x["id"])
      sp["parts"].append({"id": x["id"], "name": x["key"], "columns": x["value"].get("columns", []),
                          "allowed": x["value"].get("allowed_values", {}), "rows": x["value"].get("required_rows", []),
                          "owner": n[own]["key"] if own and n[own]["class"] == "deliverable" else ""})
    elif c == "item":
      sp["items"].append(x["key"])
    elif c == "ask":
      sp["asks"].append(x["value"]["text"])
    elif c == "instruction constraint":
      sp["constraints"].append(x["value"]["text"])
    elif c == "judging rule":
      sp["judging"].append(x["value"]["text"])
  return sp


def spec_text(sp, full=False):
  L = [f"## Specification (extracted from the instruction by the harness)"]
  L.append("Deliverables: " + "; ".join(f"{d['name']} ({d['path']})" for d in sp["deliverables"]) if sp["deliverables"]
           else "Deliverables: (no file named; see the instruction)")
  reg = register_part(sp)
  for p in sp["parts"]:
    L.append(f"- part {p['name']} of {p['owner'] or '?'}: columns {', '.join(p['columns'])}"
             + (f"; required rows {', '.join(p.get('rows') or [])}" if p.get("rows") else "")
             + (f"; allowed values {json.dumps(p['allowed'])}" if p["allowed"] and full else "")
             + (" -- written by the harness from the answered requirements" if reg and p["name"] == reg["name"] else ""))
  if sp["items"]:
    L.append("Items: " + ", ".join(sp["items"]))
  if full:
    for k in ("asks", "constraints", "judging"):
      if sp[k]:
        L.append(f"{k.capitalize()}:")
        L += [f"- {x[:400]}" for x in sp[k]]
  return "\n".join(L)


# ---------------------------------------------------------------- graph access for tools and indexes
LEVEL_RANK = {"L1": 0, "L2": 1, "L3": 2, "L3b": 3, "L4": 4, "L5": 5}


def entity_ids(run, words):
  """Entity-type ids for plain-word entity names (exact key, alias, then n-gram match in the vocabulary)."""
  v = run.view
  if not hasattr(run, "vocab"):
    run.vocab = {x["key"]: k for k, x in v.n.items() if x["class"] == "entity type"}
  vocab = run.vocab
  out = []
  for w in words:
    k = gk.norm_key(w)
    hits = [i for i in v.d["keys"].get(k, []) if v.n[i]["class"] == "entity type"]
    if not hits:
      hits = [vocab[t] for t in gk.ngram_terms(w, vocab, 1, 4) if t in vocab]
    if not hits and gk.plain_singular(k) in vocab:
      hits = [vocab[gk.plain_singular(k)]]
    out += hits
  return list(dict.fromkeys(out))


def reqs_for(run, ents, levels=("L1", "L2", "L3", "L3b", "L4")):
  v = run.view
  seen, out = set(), []
  kids = defaultdict(list)
  for e in v.d["edges"]:
    if e[1] == "is_a":
      kids[e[2]].append(e[0])
  targets = set(ents)
  for e in ents:
    targets |= set(kids.get(e, []))
  for t in targets:
    for pred, b, direction, _ in v.adj[t]:
      if direction == "in" and pred == "constrains" and v.n[b]["class"] == "requirement" and b not in seen:
        a = v.n[b]["attrs"]
        if a.get("level") in levels and a["kind"] != "advisory" and a["doc_status"] == "current":
          seen.add(b)
          out.append(b)
  out.sort(key=lambda r: (LEVEL_RANK.get(v.n[r]["attrs"].get("level"), 9), r))
  return out


def req_line(run, rid):
  x = run.view.n[rid]
  a = x["attrs"]
  doc = run.view.n[x["source"]["doc"]]["key"]
  return f"{rid} [{a.get('level')} {a['predicate']}] {doc} §{x['source'].get('clause') or 'p.' + str(x['source'].get('page'))}: " \
         f"{x['value']['text'][:170]}"


def data_for(run, words, limit):
  """Data tables, drawing layers and methods ranked by overlap with the words."""
  v = run.view
  ws = {w for t in words for w in gk.norm_key(t).split() if len(w) > 2}
  ws |= {gk.plain_singular(w) for w in ws}
  scored = []
  for k, x in v.n.items():
    if x["class"] not in ("data table", "drawing layer", "method"):
      continue
    d = v.n.get(x["source"].get("doc"), {})
    if d.get("attrs", {}).get("status", "current") != "current":
      continue                                       # superseded / inactive documents never reach an index
    txt = gk.norm_key(x["key"] + " " + " ".join(map(str, x["value"].get("columns", []))) + " "
                      + " ".join(x["value"].get("notes", [])) + " " + x["value"].get("text", "")[:600])
    tw = set(txt.split()) | {gk.plain_singular(w) for w in txt.split()}
    sc = len(ws & tw)
    if sc:
      scored.append((-sc, k))
  scored.sort()
  return [k for _, k in scored[:limit]]


def doc_status_tag(run, nid):
  """'' for nodes of current documents; a loud marker for anything from a superseded / inactive document."""
  v = run.view
  x = v.n.get(nid) or {}
  d = v.n.get((x.get("source") or {}).get("doc")) if x.get("class") != "document" else x
  st = (d or {}).get("attrs", {}).get("status", "current")
  return "" if st == "current" else f" [FROM A {st.upper()} DOCUMENT ({(d or {}).get('key', '')}): never apply it]"


def node_text(run, nid, start=0):
  if nid in run.view.n and doc_status_tag(run, nid):
    return doc_status_tag(run, nid).strip() + "\n" + _node_text(run, nid, start)
  return _node_text(run, nid, start)


def _node_text(run, nid, start=0):
  v = run.view
  if nid in run.results:
    r = run.results[nid]
    return f"{nid} result of task {r['task']}: {r['name']} = {r['value']} {r.get('unit', '')} ({r.get('where', '')})"
  if nid in run.memory:
    return run.memory[nid]
  if nid not in v.n:
    return f"no node {nid}"
  x = v.n[nid]
  c = x["class"]
  src = v.n[x["source"]["doc"]]["key"] if x["source"].get("doc") in v.n else ""
  if c == "clause":
    reqs = "\n".join(f"  - {req_line(run, r)}" for r in x["attrs"]["requirements"])
    return (f"{nid} clause {x['key']} (level {x['attrs'].get('level')}, page {x['source'].get('page')}, "
            f"section title: {x['value'].get('section_title', '')})\n{x['value']['text']}\nRequirements:\n{reqs}")
  if c == "requirement":
    cl = next((b for p, b, d, _ in v.adj[nid] if p == "part_of" and d == "out"), "")
    return (f"{req_line(run, nid)}\nfull text: {x['value']['text']}\nvalues: {x['value'].get('values')}; entities: "
            f"{x['attrs']['entities']} ({x['attrs']['entity_source']}); cites: {x['attrs'].get('cites')}; clause {cl}")
  if c == "data table":
    rows = [b for p, b, d, _ in v.adj[nid] if p == "row_of" and d == "in"]
    body = [json.dumps(v.n[r]["value"]["cells"]) for r in rows[start:start + 40]]
    return (f"{nid} table {x['key']} ({src}): {len(rows)} rows; columns {x['value']['columns']}\nnotes: "
            f"{x['value'].get('notes')}\nrows {start}-{start + len(body) - 1} (record ids {rows[start] if rows[start:] else ''}...):\n"
            + "\n".join(body) + ("\n(more rows: get with start)" if len(rows) > start + 40 else ""))
  if c == "drawing layer":
    objs = [v.n[b]["value"] for p, b, d, _ in v.adj[nid] if p == "on_layer" and d == "in"]
    return (f"{nid} drawing layer {x['key']} of {src} (units {x['value'].get('units')}): {len(objs)} objects\n"
            + "\n".join(json.dumps(o)[:300] for o in objs[start:start + 60]))
  if c == "document":
    return f"{nid} document {x['key']}: {json.dumps(x['attrs'])}; title {x['value'].get('title', '')}"
  return f"{nid} {c} {x['key']} ({src}): {json.dumps(x['value'])[:4000]}"


def query_text(run, key, depth=1, only=""):
  v = run.view
  ids = []
  if key in run.results or key in run.memory:
    return node_text(run, key)
  ents = entity_ids(run, [key])
  ids = ents or v.find(key)[:5]
  if not ids:
    return f"nothing in the graph matches '{key}'"
  out = []
  for nid in ids[:3]:
    out.append(v.line(nid) + doc_status_tag(run, nid))
    if v.n[nid]["class"] == "entity type":
      rs = reqs_for(run, [nid])
      if not only or only == "requirement":
        out += ["  requirements:"] + [f"    {req_line(run, r)}" for r in rs[:40]]
        if len(rs) > 40:
          out.append(f"    (+{len(rs) - 40} more at levels L3/L4)")
      if not only or only in ("data", "method"):
        dd = data_for(run, [v.n[nid]["key"]], 10)
        if dd:
          out += ["  data and methods:"] + [f"    {v.line(d)}" for d in dd]
      if not only or only == "entity":
        nb = [(p, b) for p, b, d, _ in v.adj[nid] if v.n[b]["class"] == "entity type"][:15]
        if nb:
          out.append("  related entities: " + "; ".join(f"{p} {v.n[b]['key']} ({b})" for p, b in nb))
    else:
      for d, pred, direction, b in v.neighbours(nid, depth=max(1, min(2, depth)), limit=50):
        if only and not v.n[b]["class"].startswith(only[:4]):
          continue
        out.append(f"{'  ' * d}{'->' if direction == 'out' else '<-'} {pred}: {v.line(b)}{doc_status_tag(run, b)}")
  return "\n".join(out)


# ---------------------------------------------------------------- tools
async def run_python(run, code, save_as=""):
  s = run.s
  root = s.workdir.rstrip("/")
  hits = [m for m in (root, "os.listdir", "os.walk", "glob.", "scandir", "subprocess", "/filesystem") if m in code]
  if hits:
    run.audit.append({"task": getattr(run, "task_id", ""), "found": hits, "code": code[:300]})
    await run.log(f"audit: model code touches files/processes: {hits}")
  name = re.sub(r"[^A-Za-z0-9_.-]", "_", save_as or f"snippet_{len(run.memory) + 1}.py")
  if not name.endswith(".py"):
    name += ".py"
  await s.write_file(f"{WORK}/{name}", code)
  r = await s.exec(f"cd {WORK} && timeout 115 python3 {name} 2>&1 | tail -c 60000", timeout_sec=120)
  return f"exit {r.get('exit_code')} ({name})\n{r.get('output', '')}"


async def run_tool(run, task, call):
  f = call["function"]
  try:
    args = json.loads(f.get("arguments") or "{}")
    if not isinstance(args, dict):
      raise TypeError("not an object")
    f["arguments"] = json.dumps(args, allow_nan=False)
  except (TypeError, ValueError) as exc:
    f["arguments"] = "{}"
    return f"error: the arguments are not a JSON object ({exc}); send the call again", False
  name = f["name"]
  try:
    if name == "graph_query":
      return query_text(run, str(args.get("key", "")), int(args.get("depth") or 1), str(args.get("only") or "")), False
    if name == "get":
      return node_text(run, str(args.get("id", "")).strip(), int(args.get("start") or 0)), False
    if task is None:
      return f"error: {name} is not available here", False
    if name == "run_python":
      return await run_python(run, str(args.get("code", "")), str(args.get("save_as") or "")), False
    if name == "answer":
      n = 0
      for o in args.get("outcomes") or []:
        rid = str(o.get("id", "")).strip()
        if rid in run.view.n and run.view.n[rid]["class"] == "requirement":
          run.answers[rid] = {**o, "task": task["id"]}
          n += 1
      left = [r for r in run.obligations[task["id"]] if r not in run.answers]
      return f"recorded {n} outcomes; {len(left)} assigned requirements still unanswered" + \
             (f": {', '.join(left[:40])}" if left else ""), False
    if name == "finish":
      left = [r for r in run.obligations[task["id"]] if r not in run.answers]
      task["finish_tries"] = task.get("finish_tries", 0) + 1
      if left and task["finish_tries"] <= 2:
        return (f"refused: answer these assigned requirements first ({len(left)}): {', '.join(left[:60])}"), False
      for i, r in enumerate(args.get("results") or [], 1):
        rid = f"{task['id']}.R{i}"
        run.results[rid] = {"task": task["id"], **{k: str(v) for k, v in r.items()}}
      task["report"] = str(args.get("report", ""))
      return "finished", True
    return f"error: there is no tool named {name}", False
  except Exception as exc:  # pylint: disable=broad-exception-caught
    return f"error: {type(exc).__name__}: {exc}", False


# ---------------------------------------------------------------- model loop with context memory
RESULT_LIMIT = 8000   # characters (~2k tokens) one tool result keeps in the conversation


def limit_result(text):
  if len(text) <= RESULT_LIMIT:
    return text
  return (text[:RESULT_LIMIT] + f"\n[... {len(text) - RESULT_LIMIT:,} more characters not shown: ask for less at a time "
          "(a narrower key, get(id, start) for table rows, or print less from code)]")


def compact(run, messages):
  """Context memory. Reasoning text of earlier model replies is dropped (the thought signatures of tool calls stay in
  the calls). Tool results stay in full while the call fits its budget; when it does not, the oldest results become
  one-line stubs (full text retrievable with get(id)), then the oldest long call arguments. The newest batch of
  results is never stubbed."""
  last_asst = max((i for i, m in enumerate(messages) if m["role"] == "assistant"), default=-1)
  for i, m in enumerate(messages):
    if m["role"] == "assistant" and i != last_asst:
      for k in ("reasoning_content", "thinking_blocks", "reasoning"):
        m.pop(k, None)
  last_tool = max((i for i, m in enumerate(messages) if m["role"] == "tool"), default=-1)
  first_of_last = last_tool
  while first_of_last > 0 and messages[first_of_last - 1]["role"] == "tool":
    first_of_last -= 1
  budget = int(CALL_CAP_TOKENS * 0.85)
  calib = getattr(run, "calib", 1.0)          # real prompt tokens per estimated token, from the last reply

  def size():
    return calib * sum(tok(json.dumps({k: v for k, v in m.items() if not k.startswith("_")})) for m in messages)

  for i, m in enumerate(messages):
    if size() <= budget:
      return
    if m["role"] == "tool" and i < first_of_last and not m.get("_stub") and len(m["content"]) > 300:
      mid = f"M{run.n_mem + 1}"
      run.n_mem += 1
      run.memory[mid] = m["content"]
      head = m["content"].strip().splitlines()[0][:160] if m["content"].strip() else ""
      m["content"] = f"[{mid}: {len(m['content'])} chars, stored; get('{mid}') for the full text] {head}"
      m["_stub"] = True
  for i, m in enumerate(messages):        # still over: the newest batch too, oldest first, keeping its last result
    if size() <= budget:
      break
    if m["role"] == "tool" and first_of_last <= i < last_tool and not m.get("_stub") and len(m["content"]) > 300:
      mid = f"M{run.n_mem + 1}"
      run.n_mem += 1
      run.memory[mid] = m["content"]
      head = m["content"].strip().splitlines()[0][:160] if m["content"].strip() else ""
      m["content"] = f"[{mid}: {len(m['content'])} chars, stored; get('{mid}') for the full text] {head}"
      m["_stub"] = True
  for i, m in enumerate(messages):
    if size() <= budget:
      return
    if STUB_ARGS and m["role"] == "assistant" and i < first_of_last - 1:
      txt = m.get("content")
      if isinstance(txt, str) and len(txt) > 600 and not m.get("_stub_text"):
        mid = f"M{run.n_mem + 1}"
        run.n_mem += 1
        run.memory[mid] = txt
        m["content"] = f"[{mid}: earlier reply text, stored] {txt[:200]}"
        m["_stub_text"] = True
      for c in m.get("tool_calls") or []:
        a = c["function"].get("arguments", "")
        if len(a) > 600 and not c.get("_stub"):
          mid = f"M{run.n_mem + 1}"
          run.n_mem += 1
          run.memory[mid] = a
          c["function"]["arguments"] = json.dumps({"stored_as": mid, "note": "earlier arguments, stored"})
          c["_stub"] = True


def sendable(messages):
  return [{k: v for k, v in m.items() if not k.startswith("_")} | (
      {"tool_calls": [{k: v for k, v in c.items() if not k.startswith("_")} for c in m["tool_calls"]]}
      if m.get("tool_calls") else {}) for m in messages]


async def loop(run, messages, tools, until, task=None, label=""):
  """Tool loop. Returns the final text (no tool call) or, for a task, the finish report."""
  waits, nudges, calls, after_wrap = iter(h.RETRY_WAITS), 0, 0, 0
  while True:
    compact(run, messages)
    out = sendable(messages)
    size = sum(tok(json.dumps(m)) for m in out)
    run.calls.append({"label": label, "tokens_est": size, "messages": len(out)})
    if size * getattr(run, "calib", 1.0) > CALL_CAP_TOKENS:
      await run.log(f"{label}: call of ~{int(size * getattr(run, 'calib', 1.0)):,} tokens (calibrated) exceeds the cap "
                    f"{CALL_CAP_TOKENS:,}")
      for m in messages[:-1]:
        if m["role"] == "tool" and len(m["content"]) > 600:
          m["content"] = m["content"][:600] + " [...]"
    left = run.s.time_left()
    wrap = (left is not None and left < until) or (task is not None and calls >= MAX_CALLS_PER_TASK)
    if wrap:
      after_wrap += 1
      if after_wrap > 4:
        await run.log(f"{label}: stopped after the wrap-up request")
        return (task or {}).get("report", "") if task is not None else ""
    if wrap and not (messages[-1]["role"] == "user" and messages[-1]["content"].startswith("Wrap up")):
      messages.append({"role": "user", "content": "Wrap up now: " + (
          "record your answers and call finish with what you have." if task else "reply with your answer now.")})
    limit = STALL_SEC if left is None else max(30, min(left - until, STALL_SEC) if not wrap else min(h.WRAP_UP_SEC, left))
    kw = {"tools": tools, "tool_choice": "auto"} if tools else {}
    t0 = time.time()
    try:
      reply = await asyncio.wait_for(h.client.chat.completions.create(
          model=h.MODEL, messages=h.marked(sendable(messages)), reasoning_effort=h.EFFORT,
          max_completion_tokens=h.MAX_OUTPUT_TOKENS, **kw), limit)
    except asyncio.TimeoutError:
      await run.log(f"{label}: no answer in {time.time() - t0:.0f} s (~{size:,} tokens sent); "
                    + ("wrapping up" if wrap else "sending again"))
      if wrap:
        return ""
      continue
    except openai.APIError as exc:
      if await h.recover(run.s, messages, exc, waits, until):
        continue
      raise
    waits = iter(h.RETRY_WAITS)
    calls += 1
    if reply.usage:
      det = getattr(reply.usage, "prompt_tokens_details", None)
      await run.s.usage(h.MODEL, reply.usage.prompt_tokens, reply.usage.completion_tokens,
                        getattr(det, "cached_tokens", 0) or 0)
      run.calls[-1]["prompt_tokens"] = reply.usage.prompt_tokens
      if size and reply.usage.prompt_tokens:
        run.calib = max(0.3, min(1.5, reply.usage.prompt_tokens / size))
    run.calls[-1]["seconds"] = round(time.time() - t0, 1)
    await run.log(f"{label}: call {calls} answered in {time.time() - t0:.0f} s; ~{size:,} tokens sent"
                  + (f", {reply.usage.prompt_tokens:,} prompt tokens" if reply.usage else ""))
    msg = reply.choices[0].message
    turn = msg.model_dump(exclude_none=True)
    if not msg.tool_calls:
      if msg.content:
        messages.append(turn)
      if task is None and msg.content:
        return msg.content
      if wrap and task is not None:
        task.setdefault("report", msg.content or "(wrapped up without a report)")
        return task["report"]
      nudges += 1
      if nudges > h.MAX_NUDGES:
        return msg.content or ""
      messages.append({"role": "user", "content": "Continue. Use the tools; end the task with finish." if task
                       else "Continue, and finish with your answer."})
      continue
    nudges = 0
    messages.append(turn)
    done = False
    for c in turn["tool_calls"]:
      await run.log(f"{label} {c['function']['name']} {c['function'].get('arguments', '')[:160]}")
      text, fin = await run_tool(run, task, c)
      done = done or fin
      messages.append({"role": "tool", "tool_call_id": c["id"], "content": limit_result(text)})
    if done:
      return task.get("report", "")


def conv(system, prompt):
  return [{"role": "system", "content": system}, {"role": "user", "content": prompt}]


def json_block(text):
  m = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text or "", re.S)
  for cand in reversed(m or [text or ""]):
    try:
      return json.loads(cand)
    except ValueError:
      pass
  try:
    return json.loads((text or "")[(text or "").index("{"):(text or "").rindex("}") + 1])
  except ValueError:
    return {}


# ---------------------------------------------------------------- Stage B
def project_overview(run):
  """What the graph holds, deterministically: each document (type, status) and each data table (columns, rows) and
  drawing, so the planner knows what exists without browsing for it."""
  v = run.view
  L = ["## Project overview (from the task graph)", "Documents (id, file, type, status):"]
  for k, x in sorted(v.n.items()):
    if x["class"] == "document":
      a = x["attrs"]
      L.append(f"- {k} {x['key']} | {a.get('tier_label', a.get('tier'))}"
               + ("" if a.get("status") == "current" else f" | {a['status'].upper()}"))
  L.append("Data tables (id, table, rows, columns):")
  for k, x in sorted(v.n.items()):
    if x["class"] == "data table":
      L.append(f"- {k} {x['key']} | {x['value']['rows']} rows | {', '.join(map(str, x['value']['columns'][:10]))}")
  lay = Counter(v.n[x["source"]["doc"]]["key"] for x in v.n.values() if x["class"] == "drawing layer")
  if lay:
    L.append("Drawings: " + "; ".join(f"{d} ({n} layers)" for d, n in lay.items()))
  return "\n".join(L)


def constraint_families(run, groups=40):
  """The governing (L1/L2) requirements grouped by the entity they constrain: a deterministic summary for the
  reviewer, so it does not have to research the documents."""
  v = run.view
  fam = defaultdict(list)
  for rid, x in v.n.items():
    a = x["attrs"]
    if x["class"] == "requirement" and a.get("level") in ("L1", "L2") and a["kind"] != "advisory" \
       and a["doc_status"] == "current":
      for e in (a["entities"] or ["(general)"])[:2]:
        fam[e].append(rid)
  L = ["## Constraint families in the project's governing documents (L1 project documents, L2 adopted code "
       "sections), by the entity they constrain: number of requirements, and examples"]
  for e, rs in sorted(fam.items(), key=lambda kv: -len(kv[1]))[:groups]:
    ex = "; ".join(f"{v.n[v.n[r]['source']['doc']]['key']} §{v.n[r]['source'].get('clause')}: {v.n[r]['value']['text'][:90]}"
                   for r in rs[:2])
    L.append(f"- {e}: {len(rs)} -- {ex}")
  return "\n".join(L)


def plan_checks(run, plan, mapping):
  sp = run.spec
  gaps = []
  tasks = plan.get("tasks") or []
  ids = [t.get("id") for t in tasks]
  if not 1 <= len(tasks) <= MAX_TASKS:
    gaps.append(f"the plan has {len(tasks)} tasks; it must have 3 to {MAX_TASKS}")
  for i, t in enumerate(tasks):
    for d in t.get("depends_on") or []:
      if d not in ids[:i]:
        gaps.append(f"{t.get('id')}: depends_on {d} is not an earlier task")
  covered = " ".join(" ".join([str(x) for x in (t.get("deliverable_parts") or [])] + [str(t.get("goal", "")), str(t.get("method", ""))])
                     for t in tasks).lower()
  for d in sp["deliverables"]:
    if d["name"].lower() not in covered:
      gaps.append(f"deliverable {d['name']} is not named by any task")
  reg = register_part(sp)
  reg_name = (reg or {}).get("name", "").lower()
  for p in sp["parts"]:
    if reg_name and p["name"].lower() == reg_name:
      continue                                   # the harness writes the register; no task does
    if p["name"].lower() not in covered:
      gaps.append(f"deliverable part {p['name']} ({p['owner']}) is not named by any task")
  items = {i for t in tasks for i in (t.get("items") or [])}
  for it in sp["items"]:
    if it not in items and it.lower() not in covered:
      gaps.append(f"item {it} is not covered by any task")
  for m in (mapping.get("mapping") or []):
    if reg_name and reg_name in str(m.get("need", "")).lower():
      continue                                   # checklist lines about the harness-written register
    if not m.get("task") or m.get("task") not in ids:
      gaps.append(f"checklist {m.get('check')}: {m.get('need', '')} -- no task delivers it ({m.get('note', '')})")
  for o in (mapping.get("overloaded") or []):
    if o.get("task") in ids and len(tasks) < MAX_TASKS:
      gaps.append(f"task {o.get('task')} bundles too much to carry out in one sitting; split it ({o.get('reason', '')})")
  return gaps


async def stage_b(run, until):
  task = run.s.instruction or ""
  base = f"## Task\n{task}\n\n{spec_text(run.spec, full=True)}"
  review = f"{base}\n\n{constraint_families(run)}"
  planner = PLANNER_SYS.replace("MAX_TASKS", str(MAX_TASKS))
  plan_in = f"{base}\n\n{project_overview(run)}\n\n{constraint_families(run)}"
  msgs = conv(planner, plan_in)
  await diag(run, "B-planner-prompt.md", planner + "\n\n---\n\n" + plan_in)
  plan = json_block(await loop(run, msgs, None, until, label="planner"))
  await diag(run, "B-checklist-prompt.md", CHECKLIST_SYS + "\n\n---\n\n" + review)
  check = json_block(await loop(run, conv(CHECKLIST_SYS, review), None, until, label="checklist"))
  need = {k.get("id"): k.get("need", "") for k in check.get("checklist") or []}
  for rnd in range(PLAN_ROUNDS + 1):
    mp = json_block(await loop(run, conv(MAPPING_SYS, f"{review}\n\n## Your checklist\n{json.dumps(check)}\n\n## The plan\n"
                                         f"{json.dumps(plan)}"), None, until, label="mapping"))
    for m in mp.get("mapping") or []:
      m["need"] = need.get(m.get("check"), "")
    gaps = plan_checks(run, plan, mp)
    await run.log(f"plan round {rnd}: {len(plan.get('tasks') or [])} tasks, {len(gaps)} gaps")
    await diag(run, f"B-plan-{rnd}.json", json.dumps({"plan": plan, "checklist": check, "mapping": mp, "gaps": gaps}, indent=1))
    if not gaps or rnd == PLAN_ROUNDS:
      break
    msgs.append({"role": "user", "content": "A reviewer and the harness's coverage check found these gaps in your plan:\n"
                 + "\n".join(f"- {g}" for g in gaps) + "\nReply with the complete revised plan in the same JSON form."})
    plan = json_block(await loop(run, msgs, None, until, label="planner")) or plan
  tasks = [t for t in (plan.get("tasks") or []) if isinstance(t, dict)][:MAX_TASKS]
  if not tasks:
    tasks = [{"id": "T1", "goal": "Produce every deliverable of the task completely.", "deliverable_parts":
              [d["name"] for d in run.spec["deliverables"]], "items": run.spec["items"], "entities": [], "depends_on": [],
              "method": "", "done_when": "every deliverable written and checked"}]
  for i, t in enumerate(tasks, 1):
    t["id"] = str(t.get("id") or f"T{i}")
  return tasks


# ---------------------------------------------------------------- Stage C
def assign_obligations(run, tasks):
  """Requirements the harness holds a task responsible for: binding, current L1/L2 requirements, each assigned to the
  task whose entities overlap most (else the last task)."""
  v = run.view
  t_ents = {}
  for t in tasks:
    words = list(t.get("entities") or []) + [t.get("goal", ""), t.get("method", "")]
    t_ents[t["id"]] = set(entity_ids(run, words))
  for rid, x in v.n.items():
    if x["class"] != "requirement":
      continue
    a = x["attrs"]
    if a.get("level") not in ("L1", "L2") or a["kind"] == "advisory" or a["doc_status"] != "current":
      continue
    ents = set(entity_ids(run, a["entities"]))
    best = max(tasks, key=lambda t: (len(ents & t_ents[t["id"]]), -tasks.index(t)))
    tid = best["id"] if ents & t_ents[best["id"]] else tasks[-1]["id"]
    run.obligations[tid].append(rid)
  return t_ents


def task_prompt(run, tasks, t, ents):
  v = run.view
  words = [v.n[e]["key"] for e in ents]
  rules = [r for r in reqs_for(run, list(ents)) if r not in run.obligations[t["id"]]][:INDEX_LINES["rules"]]
  dm = data_for(run, words + list(t.get("items") or []), INDEX_LINES["data"] + INDEX_LINES["methods"])
  deps = set(t.get("depends_on") or [])
  if tasks.index(t):
    deps.add(tasks[tasks.index(t) - 1]["id"])
  work = [f"{rid} ({r['task']}) {r['name']} = {r['value']} {r.get('unit', '')} [{r.get('where', '')}]"
          for rid, r in run.results.items() if r["task"] in deps][:INDEX_LINES["work"]]
  reports = [f"{x['id']}: {x.get('report', '')[:700]}" for x in tasks if x["id"] in deps and x.get("report")]
  obl = [req_line(run, r) for r in run.obligations[t["id"]]]
  plan = "\n".join(f"{'>>' if x is t else '  '} {x['id']} {x.get('goal', '')[:160]}" for x in tasks)
  L = [f"## Your task {t['id']}", f"Output folder for deliverables: {getattr(run, 'outdir', '')} "
       f"(write them there; `output/` in your work folder is a link to it)", f"Goal: {t.get('goal', '')}", f"Deliverable parts: {', '.join(t.get('deliverable_parts') or [])}",
       f"Items: {', '.join(t.get('items') or []) or '(all, as the goal says)'}", f"Method: {t.get('method', '')}",
       f"Done when: {t.get('done_when', '')}", "", "## The plan", plan, "",
       "## The task as given (its deliverable formats are binding: exact sheet and column names, value codes, formats)",
       run.s.instruction or "", "", spec_text(run.spec), "",
       "## Entities of this task: " + (", ".join(f"{v.n[e]['key']} ({e})" for e in ents) or "(none matched; use graph_query)"),
       "", "## Rule index (more with graph_query / get)"] + (rules or ["(none)"]) + \
      ["", "## Data, drawings and methods index"] + ([v.line(d) for d in dm] or ["(none matched; use graph_query)"]) + \
      ["", "## Results of earlier tasks you build on"] + (reports + work or ["(none yet)"]) + \
      ["", f"## Requirements you answer for ({len(obl)})"] + (obl or ["(none assigned)"])
  return "\n".join(L)


async def run_task(run, tasks, t, until, ents):
  run.task_id = t["id"]
  prompt = task_prompt(run, tasks, t, ents)
  await run.log(f"task {t['id']}: start prompt ~{tok(prompt):,} tokens; {len(run.obligations[t['id']])} requirements to answer")
  await diag(run, f"C-{t['id']}-prompt.md", WORKER_SYS + "\n\n---\n\n" + prompt)
  msgs = conv(WORKER_SYS, prompt)
  report = await loop(run, msgs, TASK_TOOLS, until, task=t, label=t["id"])
  t["report"] = report or t.get("report", "")
  left = [r for r in run.obligations[t["id"]] if r not in run.answers]
  await run.log(f"task {t['id']}: done; {len(left)} assigned requirements unanswered; report {t['report'][:300]}")


# ---------------------------------------------------------------- Stage D: checks and the register
CHECKER = r'''
import json, os, sys, zipfile, csv
spec = json.load(open(sys.argv[1])); root = sys.argv[2]
EXTRACT = "/tmp/eng/zipcheck"        # members of zip deliverables are checked here (and the register written here)
def find(name, base=None):
  hits = []
  for d, _, fs in os.walk(base or root):
    if "/." in d: continue
    for f in fs:
      if f.lower() == name.lower(): hits.append(os.path.join(d, f))
  return sorted(hits, key=lambda p: ("output" not in p, len(p)))
out = {"deliverables": {}, "parts": {}, "in_zip": {}}
def outside(hdr, rows, allowed):
  """Values of columns whose allowed values the instruction lists, that are not among them (formulas skipped)."""
  res = {}
  for col, vals in allowed.items():
    if col not in hdr: continue
    j = hdr.index(col)
    bad = sorted({str(r[j]) for r in rows if j < len(r) and r[j] not in (None, "") and not str(r[j]).startswith("=")
                  and str(r[j]) not in vals})
    if bad: res[col] = {"allowed": vals, "found": bad[:8]}
  return res
zips = {}
import shutil
shutil.rmtree(EXTRACT, ignore_errors=True)
for k, d in enumerate([d for d in spec["deliverables"] if d["name"].lower().endswith(".zip")]):
  hit = find(d["name"])
  out["deliverables"][d["name"]] = hit[0] if hit else None
  if hit:
    try:
      with zipfile.ZipFile(hit[0]) as z:
        zips[d["name"]] = z.namelist(); z.extractall(os.path.join(EXTRACT, str(k)))
    except Exception as e: zips[d["name"]] = str(e)
for d in spec["deliverables"]:
  if d["name"].lower().endswith(".zip"): continue
  hit = find(d["name"])
  if not hit and os.path.isdir(EXTRACT):
    hit = find(d["name"], EXTRACT)
    if hit: out["in_zip"][d["name"]] = hit[0]
  out["deliverables"][d["name"]] = hit[0] if hit else None
out["zip_contents"] = zips
for p in spec["parts"]:
  owner = p["owner"].split(" (")[0]
  path = out["deliverables"].get(owner) or (find(owner)[0] if owner and find(owner) else None) \
         or ((find(owner, EXTRACT) or [None])[0] if owner and os.path.isdir(EXTRACT) else None)
  r = {"file": path, "found": False, "missing_columns": p["columns"]}
  try:
    if path and path.endswith((".xlsx", ".xlsm")):
      import openpyxl
      wb = openpyxl.load_workbook(path, read_only=True)
      ws = next((wb[s] for s in wb.sheetnames if s.lower() == p["name"].lower()), None)
      if ws is not None:
        hdr = [str(c).strip() for c in next(ws.iter_rows(min_row=1, max_row=1, values_only=True)) if c is not None]
        r = {"file": path, "found": True, "missing_columns": [c for c in p["columns"] if c not in hdr], "rows": ws.max_row - 1}
        rows = list(ws.iter_rows(min_row=2, values_only=True))
        r["values_outside"] = outside(hdr, rows, p.get("allowed") or {})
    elif path and path.endswith(".csv"):
      hdr = next(csv.reader(open(path)))
      r = {"file": path, "found": True, "missing_columns": [c for c in p["columns"] if c not in hdr]}
      r["values_outside"] = outside(hdr, list(csv.reader(open(path)))[1:], p.get("allowed") or {})
  except Exception as e:
    r["error"] = str(e)[:200]
  out["parts"][p["name"]] = r
print(json.dumps(out))
'''

REGISTER_WRITER = r'''
import json, os, sys, zipfile, csv, shutil
job = json.load(open(sys.argv[1]))
path, sheet, rows, cols = job["path"], job["sheet"], job["rows"], job["columns"]
if path.endswith((".xlsx", ".xlsm")):
  import openpyxl
  wb = openpyxl.load_workbook(path)
  name = next((s for s in wb.sheetnames if s.lower() == sheet.lower()), None)
  ws = wb[name] if name else wb.create_sheet(sheet)
  hdr = [c.value for c in ws[1]] if ws.max_row >= 1 else []
  if not any(hdr):
    for j, c in enumerate(cols, 1): ws.cell(1, j, c)
    hdr = cols
  if ws.max_row > 1: ws.delete_rows(2, ws.max_row - 1)
  for i, r in enumerate(rows, 2):
    for j, c in enumerate(hdr, 1):
      if c is not None: ws.cell(i, j, r.get(str(c), ""))
  wb.save(path)
else:
  with open(path, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); [w.writerow({c: r.get(c, "") for c in cols}) for r in rows]
for z in job["zips"]:
  if not os.path.exists(z): continue
  tmp = z + ".tmp"
  with zipfile.ZipFile(z) as zi, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zo:
    for it in zi.infolist():
      data = open(path, "rb").read() if os.path.basename(it.filename).lower() == os.path.basename(path).lower() else zi.read(it.filename)
      zo.writestr(it, data)
  shutil.move(tmp, z)
print("register rows written:", len(rows))
'''

REG_FIELD = [("document", r"document|source|standard|reference|authority"), ("clause", r"clause|section|article|paragraph|table"),
             ("requirement", r"requirement|description|text|rule|provision"), ("value", r"value|limit|criterion|quantity"),
             ("applies_to", r"appl|item|scope|circuit|element|member|location"), ("id", r"(^|_)id$|^no$|number"),
             ("unit", r"unit"), ("status", r"status|complian|outcome|result"), ("family", r"family|category|type|discipline"),
             ("page", r"page")]


def register_rows(run, columns):
  v = run.view
  rows = []
  applied = [(rid, a) for rid, a in run.answers.items() if a.get("outcome") == "applied"]
  applied.sort(key=lambda x: (LEVEL_RANK.get(v.n[x[0]]["attrs"].get("level"), 9), x[0]))
  for k, (rid, a) in enumerate(applied, 1):
    x = v.n[rid]
    d = v.n[x["source"]["doc"]]
    rev = d["attrs"].get("revision")
    f = {"document": d["key"] + (f" (rev {rev})" if rev and rev.lower() not in d["key"].lower() else ""),
         "clause": x["source"].get("clause") or f"p.{x['source'].get('page')}", "requirement": x["value"]["text"][:400],
         "value": a.get("value") or "; ".join(x["value"].get("values") or []), "applies_to": a.get("applies_to", ""),
         "id": f"REQ-{k:03d}", "unit": "", "status": "applied", "family": ", ".join(x["attrs"]["entities"][:3]),
         "page": str(x["source"].get("page", ""))}
    row = {}
    for c in columns:
      key = next((fk for fk, pat in REG_FIELD if re.search(pat, str(c), re.I)), None)
      row[str(c)] = f.get(key, "") if key else ""
    rows.append(row)
  return rows


def register_part(sp):
  for p in sp["parts"]:
    cols = " ".join(map(str, p["columns"])).lower()
    if "register" in p["name"].lower() or ("document" in cols and "clause" in cols):
      return p
  for d in sp["deliverables"]:
    if "register" in d["name"].lower():
      return {"name": "", "columns": ["req_id", "document", "clause", "requirement", "value", "applies_to"],
              "owner": d["name"]}
  return None


RECOVER = r'''
import json, os, shutil, sys
names, work, out, root = json.loads(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
def found(n, base):
  for d, _, fs in os.walk(base):
    if "/." in d: continue
    for f in fs:
      if f.lower() == n.lower(): return os.path.join(d, f)
for n in names:
  if found(n, root): continue
  hit = found(n, work) if os.path.isdir(work) else None
  if hit and not os.path.realpath(hit).startswith(os.path.realpath(out)):
    os.makedirs(out, exist_ok=True); shutil.copy(hit, os.path.join(out, n)); print("recovered", n, "from", hit)
'''


async def stage_d(run, tasks, until, fix=True):
  s = run.s
  await s.write_file(f"{ENG}/recover.py", RECOVER)
  names = [d["name"] for d in run.spec["deliverables"]]
  r = await s.exec(f"python3 {ENG}/recover.py {json.dumps(json.dumps(names))} {WORK} {json.dumps(getattr(run, 'outdir', s.workdir))} "
                   f"{json.dumps(s.workdir)}", timeout_sec=120)
  if r.get("output", "").strip():
    await run.log(f"stage D: deliverables written outside the output folder were moved: {r['output'].strip()[:400]}")
  await s.write_file(f"{ENG}/checker.py", CHECKER)
  await s.write_file(f"{ENG}/spec.json", json.dumps(run.spec))
  r = await s.exec(f"python3 {ENG}/checker.py {ENG}/spec.json {json.dumps(s.workdir)}", timeout_sec=120)
  try:
    found = json.loads(r.get("output", "").strip().splitlines()[-1])
  except (ValueError, IndexError):
    found = {"deliverables": {}, "parts": {}}
  gaps = [f"deliverable {k} not found" for k, p in found["deliverables"].items() if not p]
  gaps += [f"part {k}: {'missing' if not p.get('found') else 'missing columns ' + ', '.join(p['missing_columns'])}"
           for k, p in found["parts"].items() if not p.get("found") or p.get("missing_columns")]
  gaps += [f"part {k} column {c}: values {v['found']} are not among the values the instruction lists {v['allowed']} "
           f"(check the instruction's definition of {k}; correct them unless the instruction allows them)"
           for k, p in found["parts"].items() for c, v in (p.get("values_outside") or {}).items()]
  open_obl = [rid for t in tasks for rid in run.obligations[t["id"]] if rid not in run.answers]
  await run.log(f"stage D: {len(gaps)} deliverable gaps; {len(open_obl)} requirements unanswered; checks {json.dumps(found)[:600]}")
  await diag(run, "D-gaps.json", json.dumps({"gaps": gaps, "unanswered": open_obl}, indent=1))
  if fix and (gaps or open_obl) and (s.time_left() is None or s.time_left() - until > 600):
    fix = {"id": "FIX", "goal": "Fix these gaps found by the harness's checks: " + "; ".join(gaps[:30])
           + (f"; answer the unanswered requirements" if open_obl else ""),
           "deliverable_parts": [d["name"] for d in run.spec["deliverables"]], "items": run.spec["items"],
           "entities": [], "depends_on": [t["id"] for t in tasks], "method": "", "done_when": "every gap fixed"}
    run.obligations["FIX"] = open_obl
    await run_task(run, tasks + [fix], fix, until, set())
    tasks.append(fix)
  # the register: written by the harness from the answered requirements
  part = register_part(run.spec)
  if part:
    owner = part["owner"].split(" (")[0]
    path = (found["deliverables"].get(owner) or (found["parts"].get(part["name"], {}) or {}).get("file"))
    if not path:
      r = await s.exec(f"find {json.dumps(s.workdir)} -iname {json.dumps(owner)} -not -path '*/.*' | head -1", timeout_sec=60)
      path = r.get("output", "").strip()
    if path:
      rows = register_rows(run, part["columns"])
      zips = [p for p in found["deliverables"].values() if p and p.endswith(".zip")]
      job = {"path": path, "sheet": part["name"], "rows": rows, "columns": part["columns"], "zips": zips}
      await s.write_file(f"{ENG}/register.json", json.dumps(job))
      await s.write_file(f"{ENG}/register_writer.py", REGISTER_WRITER)
      r = await s.exec(f"python3 {ENG}/register_writer.py {ENG}/register.json", timeout_sec=120)
      await run.log(f"stage D: register -> {path} [{part['name']}]: {r.get('output', '')[-300:]}")
    else:
      await run.log(f"stage D: register part {part['name']} of {owner}: deliverable file not found; not written")
  return found


# ---------------------------------------------------------------- entry
async def solve(session):
  run = Run(session)
  if session.time_left() is None:     # no limit in the task message: assume the competition's limit
    session.deadline = time.monotonic() + TASK_TIME_SEC
    await run.log(f"no time limit received; assuming {TASK_TIME_SEC:.0f} s")
  total = session.time_left()
  await run.log(f"time limit: {total:.0f} s")

  def until(share):
    return 0 if total is None else total * share

  await stage_a(run)
  await diag(run, "A-spec.md", spec_text(run.spec, full=True))
  tasks = await stage_b(run, until(1 - PLAN_SHARE))
  if STOP_AFTER == "B":
    await run.log("stopped after stage B (V3_STOP_AFTER=B)")
    await diag(run, "D-calls.json", json.dumps({"calls": run.calls}, indent=1))
    return "stopped after planning (stage test)"
  t_ents = assign_obligations(run, tasks)
  await run.log("obligations: " + ", ".join(f"{t['id']} {len(run.obligations[t['id']])}" for t in tasks))
  for i, t in enumerate(tasks):
    left = session.time_left()
    end = until(CHECK_SHARE)
    if left is not None and left - end < 300:
      await run.log(f"no time left for tasks {[x['id'] for x in tasks[i:]]}")
      break
    t_until = end if left is None else left - (left - end) / (len(tasks) - i)
    await run_task(run, tasks, t, t_until, t_ents[t["id"]])
    if STOP_AFTER == "T1":
      tasks = tasks[:1]
      break
  found = await stage_d(run, tasks, until(CHECK_SHARE / 3), fix=STOP_AFTER != "T1")
  sizes = [c["tokens_est"] for c in run.calls]
  await run.log(f"calls {len(sizes)}; est. tokens per call: median {sorted(sizes)[len(sizes) // 2] if sizes else 0:,}, "
                f"max {max(sizes) if sizes else 0:,}; audit events {len(run.audit)}")
  await diag(run, "D-calls.json", json.dumps({"calls": run.calls, "audit": run.audit, "answers": run.answers,
                                               "obligations": run.obligations, "checks": found}, indent=1))
  last = tasks[-1].get("report", "") if tasks else ""
  inz = found.get("in_zip", {})
  zipn = next((k for k in found.get("deliverables", {}) if k.lower().endswith(".zip")), "the zip")
  files = "\n".join(f"- {k}: " + (f"inside {zipn}" if k in inz else str(v)) for k, v in found.get("deliverables", {}).items())
  return f"{last}\n\nDeliverables:\n{files}".strip()
