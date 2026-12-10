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
  - Columns are filled by their names (case, spaces and "_" ignored): an id column takes the record's id; a finding
    column (finding, conflict, issue, description, discrepancy) what conflicts; a documents column the sources, each
    as "document page"; an evidence column the quotes; a decision column what was used; a reason column why. A column
    with any other name is left blank.
  - Written like the register (deliverables/register.py, whose helpers it uses): the rows below the header replaced
    each time; a CSV whole; a findings file inside a zip lives beside the zip. Never fails the run.
"""

from __future__ import annotations

import json
import posixpath
import shlex
from typing import Any

from ..memory.memory import Memory
from .entities import DeliverableSpec, FindingsResult, FindingsSpec
from .register import csv_text, unpack_if_zipped, workbook_bytes

FIELDS = {
    "id": ("findingid", "id", "ref", "refid", "no", "number"),
    "finding": ("finding", "conflict", "issue", "description", "discrepancy", "findingdescription", "title"),
    "documents": ("documents", "document", "sources", "source", "references", "reference", "location", "locations"),
    "evidence": ("evidence", "quotes", "quote", "values"),
    "decision": ("decision", "resolution", "action", "recommendation", "valueused"),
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
  rows = []
  for record_id, fields in memory.conn.execute("SELECT id, fields FROM records WHERE kind = 'finding' AND current = 1 "
                                               "ORDER BY row"):
    values = json.loads(fields or "{}")
    sources = [s for s in values.get("sources") or [] if isinstance(s, dict)]
    rows.append({"id": record_id, "finding": str(values.get("conflict", "")),
                 "documents": "; ".join(" ".join(str(s.get(k) or "") for k in ("document", "page")).strip()
                                        for s in sources),
                 "evidence": " | ".join(str(q) for q in values.get("quotes") or []),
                 "decision": str(values.get("decision", "") or ""), "reason": str(values.get("reason", "") or "")})
  return rows
