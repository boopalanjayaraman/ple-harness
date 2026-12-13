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

"""write_findings: the task's findings list written by code from the current finding records, into the file, sheet
and columns the deliverable spec names (D-52: on Dec 10, 8 findings were recorded and every findings check failed
with "finding not found", because the list was left to a build script that never ran).

Decisions:
  - One row per current finding, in the order recorded.
  - Columns are filled by their names (case, spaces and "_" ignored); a column with any other name is left blank:
      - id: the record's id;
      - document: each source's file name with its revision (the documents table's revision, unless the name holds it);
      - location: each source's page with its clause or table, in the same order as the documents;
      - defect (finding, conflict, issue, description, discrepancy): what is wrong, with the values;
      - correction: what it should be (the record's correction; an older record without one gives its decision);
      - evidence: the quotes; decision: what was used; reason: why.
    On Dec 11 the defect and correction columns were left empty and document and location both held full paths, so
    the grader found none of the 4 findings (run18 fix 1).
  - Written like the register (deliverables/register.py, whose helpers it uses): the rows below the header replaced
    each time; a CSV whole; a findings file inside a zip lives beside the zip. Never fails the run.
"""

from __future__ import annotations

import json
import posixpath
import re
import shlex
from typing import Any

from ..memory.memory import Memory
from .entities import DeliverableSpec, FindingsResult, FindingsSpec
from .register import csv_text, unpack_if_zipped, workbook_bytes

FIELDS = {
    "id": ("findingid", "id", "ref", "refid", "no", "number"),
    "document": ("document", "documents", "sources", "source", "references", "reference", "file"),
    "location": ("location", "locations", "page", "pages", "where"),
    "defect": ("defect", "finding", "conflict", "issue", "description", "discrepancy", "findingdescription", "title",
               "error", "problem"),
    "correction": ("correction", "corrected", "correctvalue", "fix", "valueused"),
    "evidence": ("evidence", "quotes", "quote", "values"),
    "decision": ("decision", "resolution", "action", "recommendation"),
    "reason": ("reason", "basis", "rationale", "justification"),
}


def findings_spec(spec: DeliverableSpec) -> FindingsSpec | None:
  return next((o.findings for o in spec.outputs if o.findings is not None), None)


async def write_findings(spec: DeliverableSpec, memory: Memory, session: Any) -> FindingsResult:
  """Writes the findings list from the records; what was written, or why not."""
  findings = findings_spec(spec)
  if findings is None:
    return FindingsResult(note="the spec names no findings list")
  try:
    # 1. The rows, from the current findings.
    rows = findings_rows(memory)

    # 2. The file: taken out of its zip when it is only inside one.
    await unpack_if_zipped(spec, findings, session)

    # 3. Written: a CSV whole, or a workbook's sheet below its header.
    if findings.file.lower().endswith(".csv"):
      data = csv_text(findings.columns, rows, FIELDS)
    else:
      data, _ = await workbook_bytes(findings, rows, session, FIELDS, default_sheet="Findings")
    await session.exec(f"mkdir -p {shlex.quote(posixpath.dirname(findings.file))}")
    await session.write_file(findings.file, data)
    return FindingsResult(file=findings.file, rows=len(rows))
  except Exception as exc:  # pylint: disable=broad-except
    return FindingsResult(file=findings.file, note=f"not written: {type(exc).__name__}: {exc}")


def findings_rows(memory: Memory) -> list[dict[str, str]]:
  """One row of named values per current finding."""
  revisions = {r[0]: r[1] for r in memory.conn.execute("SELECT path, revision FROM documents")}
  rows = []
  for record_id, fields in memory.conn.execute("SELECT id, fields FROM records WHERE kind = 'finding' AND current = 1 "
                                               "ORDER BY row"):
    values = json.loads(fields or "{}")
    sources = [s for s in values.get("sources") or [] if isinstance(s, dict)]
    decision = str(values.get("decision", "") or "")
    rows.append({"id": record_id, "finding": str(values.get("conflict", "")), "defect": str(values.get("conflict", "")),
                 "document": "; ".join(document_name(str(s.get("document") or ""), revisions) for s in sources),
                 "location": "; ".join(location(s) for s in sources),
                 "correction": str(values.get("correction", "") or "") or decision,
                 "evidence": " | ".join(str(q) for q in values.get("quotes") or []),
                 "decision": decision, "reason": str(values.get("reason", "") or "")})
  return rows


def document_name(path: str, revisions: dict[str, str]) -> str:
  """A source's file name with its revision ("E-001_One-Line.pdf, Rev B"), unless the name already holds it."""
  name = posixpath.basename(path)
  revision = next((str(r) for p, r in revisions.items() if r and (p == path or p.endswith("/" + path))), "")
  bare = re.sub(r"^rev(ision)?[\s._-]*", "", revision.strip(), flags=re.IGNORECASE)
  # The name holds it as "Rev C", "_RevC", "Rev3" (a bare letter alone would match inside any word).
  if not bare or re.search(rf"rev(ision)?[\s._-]*{re.escape(bare)}(?![a-z0-9])", name, re.IGNORECASE):
    return name
  return f"{name}, Rev {bare}"


def location(source: dict) -> str:
  """A source's page with its clause or table: "p3, Table 2"."""
  return ", ".join(str(source.get(k)) for k in ("page", "clause", "cell") if source.get(k))
