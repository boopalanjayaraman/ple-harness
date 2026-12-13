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

"""The `record` tool: add or update a requirement, fact, finding, decision, calculation, work item, precedence, or
deliverable entry, with its source; working memory checks each quote at its cited page.

A record from a superseded or lower-ranked document comes back as a warning; the model keeps it by recording it again
with confirm = true. A conflict it finds (same fact name, different values) comes back as a note.

Decision: a rejected record is a failed step (its reason comes back, and an error is opened under the key "record");
the next accepted record closes it.
"""

from __future__ import annotations

import posixpath
from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec
from .paths import task_path

from ..deliverables.spec import FINAL_MESSAGE
from ..deliverables.spec_shape import shape_problems
from ..memory.entities import DeliverableEntry
from ..memory.memory import KINDS, record_from_fields

SPEC = ToolSpec(name="record", description="Add or update a requirement, fact, finding, decision, calculation, "
                "work_item, precedence, precedence_none or deliverable, with its source and an exact quote.",
                fields={"kind": ("string", "requirement, fact, finding, decision, calculation, work_item, "
                                           "precedence, precedence_none, deliverable"),
                        "id": ("string", "only to update a record that exists; never on a new record"),
                        "fields": ("object", "the kind's fields, as listed under Record fields"),
                        "confirm": ("boolean", "keep it despite a precedence warning")},
                required=["kind", "fields"])


def absolute_paths(fields: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
  """A deliverable's path and template made absolute (tools/paths.py; a relative path was read from another folder
  in the Dec 2 run); "final message" and app targets stay as they are."""
  def under_root(path: Any) -> Any:
    if not isinstance(path, str) or not path or path == FINAL_MESSAGE or ":" in path:
      return path
    return task_path(ctx, path)
  fields = dict(fields)
  fields["name"] = under_root(fields.get("name", ""))
  expected = fields.get("expected")
  if isinstance(expected, dict) and "template" in expected:
    expected = {**expected, "template": under_root(expected["template"])}
  # The register's and the findings list's file: a bare name is a file beside this deliverable (a zip's member);
  # else as any path.
  for key in ("register", "findings"):
    if isinstance(expected, dict) and isinstance(expected.get(key), dict) and expected[key].get("file"):
      file = str(expected[key]["file"])
      beside = posixpath.join(posixpath.dirname(fields["name"]), file) if "/" not in file else under_root(file)
      expected = {**expected, key: {**expected[key], "file": beside}}
  if expected is not None:
    fields["expected"] = expected
  return fields


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  kind, fields = str(args["kind"]), dict(args.get("fields") or {})
  # 1. A deliverable entry: what the task asks to hand in (deliverable preparation reads these).
  if kind == "deliverable":
    fields = absolute_paths(fields, ctx)
    problems = shape_problems(fields.get("name", ""), fields.get("expected", {}), str(fields.get("format", "")))
    if problems:
      return ToolOutput(text="", ok=False, error="deliverable not recorded: " + "; ".join(problems), error_key="record")
    entry = DeliverableEntry(**{k: v for k, v in fields.items() if k in DeliverableEntry.__dataclass_fields__})
    ctx.memory.set_deliverable(entry)
    return ToolOutput(text=f"deliverable recorded: {entry.name}", error_key="record")
  if kind not in KINDS:
    return ToolOutput(text="", ok=False, error=f"unknown kind {kind}", error_key="record")
  if kind == "calculation" and getattr(ctx.memory, "solve_only", False):
    # V6_PLAN2: solve is the only way to calculate, and it records each result itself.
    return ToolOutput(text="", ok=False, error="calculations are recorded by solve only: calculate with solve",
                      error_key="record")

  # 2. A record: added, or a new version of an existing one.
  confirmed = bool(args.get("confirm"))
  if args.get("id") and not ctx.memory.conn.execute("SELECT 1 FROM records WHERE id = ?", (str(args["id"]),)).fetchone():
    return ToolOutput(text="", ok=False, error=f"no record {args['id']}: give an id only to update a record that "
                      "exists; to add a new one, leave id out", error_key="record")
  if args.get("id"):
    result = ctx.memory.update_record(str(args["id"]), fields, confirmed=confirmed)
  else:
    try:
      result = ctx.memory.add_record(record_from_fields(kind, fields), confirmed=confirmed)
    except TypeError as exc:
      takes = ", ".join(KINDS[kind][0].__dataclass_fields__)
      return ToolOutput(text="", ok=False, error=f"bad fields for a {kind}: {exc}; a {kind} takes: {takes}",
                        error_key="record")

  # 3. A warning to confirm is an answer, not a failure; a rejection is a failure.
  if result.warning:
    return ToolOutput(text=f"not recorded yet: {result.reason}")
  if not result.accepted:
    return ToolOutput(text="", ok=False, error=f"rejected: {result.reason}", error_key="record")
  notes = "".join(f"\n{n}" for n in result.notes)
  return ToolOutput(text=f"recorded {result.record_id}{notes}", error_key="record")
