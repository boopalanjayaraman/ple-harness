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

"""The records the stages pass to each other. Each is plain data (dataclasses), saved as JSON.

  TaskSpec            what must be delivered          (made by SpecStage)
  KnowledgeBase       what the documents say           (made by KnowledgeStage; read-only afterwards)
  RequirementLedger   which rules bind which item,     (made by LedgerStage; answered by WorkStage;
                      and how each was answered         becomes the register)
  Plan                who does what                     (made by PlanStage)
  DesignStore         what we are designing             (written by WorkStage; files are built from it)
  CheckReport         what is still wrong, and whose    (made by CheckStage)

Stages only talk through these records, so a stage's inside can change without touching the others.
"""

from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass, field
from typing import Any


def to_json(obj: Any) -> str:
  return json.dumps(dataclasses.asdict(obj), indent=1, default=str)


# ---------------------------------------------------------------- 1. TaskSpec: what must be delivered
@dataclass
class Column:
  name: str
  allowed: list[str] = field(default_factory=list)   # exhaustive list of codes, if the instruction gives one
  fmt: str = ""                                      # format rule in words, e.g. "polyline x1,y1; x2,y2"
  per_item: bool = True                              # whether the column holds an item id


@dataclass
class Part:
  """A part of a deliverable: a sheet, a CSV file, a section of a report or memo."""
  name: str
  kind: str = "table"                                # table | text
  columns: list[Column] = field(default_factory=list)
  required_rows: list[str] = field(default_factory=list)   # e.g. parameter names a table must list
  per_item: bool = True                              # one or more rows per item (else shared by all items)
  harness_written: bool = False                      # the register: written by the harness from the ledger
  description: str = ""                              # the instruction's own words for this part


@dataclass
class Deliverable:
  name: str                                          # file name, e.g. conveyance_study.xlsx
  path: str                                          # where it goes (absolute)
  kind: str                                          # xlsx | csv | md | docx | json | zip | other
  parts: list[Part] = field(default_factory=list)
  contains: list[str] = field(default_factory=list)  # for a zip: the deliverables packed in it


@dataclass
class Item:
  id: str
  description: str = ""


@dataclass
class TaskSpec:
  title: str
  output_dir: str
  deliverables: list[Deliverable] = field(default_factory=list)
  items: list[Item] = field(default_factory=list)
  asks: list[str] = field(default_factory=list)          # what the task asks to decide or produce
  constraints: list[str] = field(default_factory=list)   # rules stated in the instruction itself
  judging: list[str] = field(default_factory=list)       # how the work is judged
  as_of: str = ""                                        # "as of" date, if any

  def parts(self) -> list[tuple[Deliverable, Part]]:
    return [(d, p) for d in self.deliverables for p in d.parts]

  def part(self, name: str) -> Part | None:
    return next((p for _, p in self.parts() if p.name.lower() == name.lower()), None)


# ---------------------------------------------------------------- 2. KnowledgeBase: what the documents say
@dataclass
class Document:
  id: str
  path: str
  kind: str                      # e.g. "project standard", "code", "addendum", "data", "drawing", "template"
  status: str = "current"        # current | superseded | not basis of design
  revision: str = ""
  note: str = ""                 # why it has this status, with the evidence


@dataclass
class Quantity:
  value: str
  unit: str = ""
  comparator: str = ""           # ">=", "<=", "=", "range", ""


@dataclass
class Rule:
  """A binding requirement found in a document. The quote is verified against the document's text."""
  id: str
  doc_id: str
  clause: str                    # section / paragraph / table / page reference
  quote: str                     # the exact source words (verified)
  statement: str                 # the requirement in plain engineering words
  kind: str                      # limit | prohibition | requirement | method | precedence | data_limit
  applies_to: list[str] = field(default_factory=list)   # things it governs, in plain words
  quantity: Quantity | None = None
  condition: str = ""            # when it applies ("under roadways", "for Air Force projects")
  level: str = ""                # governing | adopted code | cited code | other code | project data
  relevance: str = ""            # why it matters for this task (the model's reasoning, one line)
  verified: bool = False


@dataclass
class DataTable:
  id: str
  doc_id: str
  name: str
  columns: list[str]
  rows: list[dict] = field(default_factory=list)
  note: str = ""


@dataclass
class Drawing:
  id: str
  doc_id: str
  units: str
  layers: dict[str, list[dict]] = field(default_factory=dict)   # layer -> objects (text, points, polylines...)


@dataclass
class KnowledgeBase:
  documents: dict[str, Document] = field(default_factory=dict)
  rules: dict[str, Rule] = field(default_factory=dict)
  tables: dict[str, DataTable] = field(default_factory=dict)
  drawings: dict[str, Drawing] = field(default_factory=dict)
  texts: dict[str, str] = field(default_factory=dict)          # doc id -> extracted text (for quote checks, lookup)
  rejected: list[dict] = field(default_factory=list)           # rules the model gave whose quote was not found
  citations: list[dict] = field(default_factory=list)          # codes/standards the project's documents cite:
  #   {"ref": "UFC 3-550-01", "sections": ["3-11.4.1"], "cited_by": ["D004"], "documents": ["D003"]}


# ---------------------------------------------------------------- 3. RequirementLedger: which rules bind which item
@dataclass
class CheckSpec:
  """A test the harness can compute on the design store: part.column <op> value, on rows where `where` holds."""
  part: str
  column: str
  op: str                        # ">=", "<=", "==", "!=", "in", "not in"
  value: str
  where: str = ""                # optional row filter "column == value"


@dataclass
class Answer:
  outcome: str                   # applied | not_applicable | noted
  statement: str = ""            # how it was applied, in engineering words
  value: str = ""                # the value or limit used, with unit
  sources: list[str] = field(default_factory=list)   # documents that supply the values (incl. data documents)
  check: CheckSpec | None = None
  by: str = ""                   # work package that answered


@dataclass
class LedgerEntry:
  id: str                        # REQ-001 ...
  rule_id: str
  items: list[str]               # items it binds ("*" = all)
  owner: str = ""                # work package that must answer it
  answer: Answer | None = None


@dataclass
class RequirementLedger:
  entries: dict[str, LedgerEntry] = field(default_factory=dict)

  def open_for(self, package_id: str) -> list[LedgerEntry]:
    return [e for e in self.entries.values() if e.owner == package_id and e.answer is None]


# ---------------------------------------------------------------- 4. Plan: who does what
@dataclass
class WorkPackage:
  id: str
  goal: str
  items: list[str]               # items it covers
  parts: list[str]               # design-store parts it fills
  topics: list[str] = field(default_factory=list)   # what it works on, in plain words (for rule/data lookup)
  depends_on: list[str] = field(default_factory=list)
  method: str = ""
  done_when: str = ""
  weight: float = 1.0            # share of time and calls (set from its items, parts and requirements)
  report: str = ""


@dataclass
class Plan:
  packages: list[WorkPackage] = field(default_factory=list)
  checklist: list[dict] = field(default_factory=list)   # the reviewer's blind checklist
  mapping: list[dict] = field(default_factory=list)
  gaps: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- 5. DesignStore: what we are designing
@dataclass
class DesignStore:
  """The design, organised by the specification's parts. rows[part][item] = list of row dicts; shared parts use the
  item key "*". texts[section] = narrative text for text parts (report, memo). Every write is validated against the
  TaskSpec and recorded in `history`."""
  rows: dict[str, dict[str, list[dict]]] = field(default_factory=dict)
  texts: dict[str, str] = field(default_factory=dict)
  history: list[dict] = field(default_factory=list)


# ---------------------------------------------------------------- 6. CheckReport: what is still wrong, and whose
@dataclass
class Failure:
  check: str                     # which check
  part: str
  item: str
  message: str                   # plain words: what is wrong and what it should be
  owner: str = ""                # work package that must fix it


@dataclass
class CheckReport:
  failures: list[Failure] = field(default_factory=list)
  passed: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- loading saved records (for tests and comparisons)
def _mk(cls, d):
  return cls(**{f.name: d[f.name] for f in dataclasses.fields(cls) if f.name in d})


def load_spec(d: dict) -> TaskSpec:
  dels = [Deliverable(**{**{k: v for k, v in x.items() if k != "parts"},
                         "parts": [Part(**{**{k: v for k, v in p.items() if k != "columns"},
                                           "columns": [_mk(Column, c) for c in p.get("columns", [])]})
                                   for p in x.get("parts", [])]}) for x in d.get("deliverables", [])]
  return TaskSpec(**{**{k: v for k, v in d.items() if k not in ("deliverables", "items")}, "deliverables": dels,
                     "items": [_mk(Item, i) for i in d.get("items", [])]})


def load_kb(d: dict) -> KnowledgeBase:
  rules = {}
  for k, r in d.get("rules", {}).items():
    q = r.get("quantity")
    rules[k] = Rule(**{**{x: y for x, y in r.items() if x != "quantity"}, "quantity": _mk(Quantity, q) if q else None})
  return KnowledgeBase(documents={k: _mk(Document, v) for k, v in d.get("documents", {}).items()}, rules=rules,
                       tables={k: _mk(DataTable, v) for k, v in d.get("tables", {}).items()},
                       drawings={k: _mk(Drawing, v) for k, v in d.get("drawings", {}).items()},
                       texts=d.get("texts", {}), rejected=d.get("rejected", []), citations=d.get("citations", []))


def load_plan(d: dict) -> Plan:
  return Plan(packages=[_mk(WorkPackage, p) for p in d.get("packages", [])], checklist=d.get("checklist", []),
              mapping=d.get("mapping", []), gaps=d.get("gaps", []))


def load_ledger(d: dict) -> RequirementLedger:
  out = RequirementLedger()
  for k, e in d.get("entries", {}).items():
    a = e.get("answer")
    if a:
      ck = a.get("check")
      a = Answer(**{**{x: y for x, y in a.items() if x != "check"}, "check": _mk(CheckSpec, ck) if ck else None})
    out.entries[k] = LedgerEntry(**{**{x: y for x, y in e.items() if x != "answer"}, "answer": a})
  return out


def load_store(d: dict) -> DesignStore:
  return _mk(DesignStore, d)
