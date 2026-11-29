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

"""The tools the model can ask the harness to use, one file per group (PRD-2):

  files      list_files, search, read
  drawings   view_page
  compute    run_python, record_fact
  knowledge  set_deliverables, add_requirements, fix_requirement, list_requirements, add_conflict
  design     write_check, run_checks, accept_failure, save_version
  outputs    write_file, make_zip, check_deliverables

A tool's handler takes (the run's state, the arguments) and returns a ToolResult. Adding a tool is one more entry in
its file's TOOLS list.
"""

from __future__ import annotations

from typing import Any

from ..entities import Tool


def param(description: str, kind: str = "string", **extra: Any) -> dict[str, Any]:
  """One argument's JSON schema."""
  return {"type": kind, "description": description, **extra}


def registry() -> dict[str, Tool]:
  """Every tool, by name."""
  from . import compute, design, drawings, files, knowledge, outputs  # pylint: disable=import-outside-toplevel
  return {tool.name: tool for group in (files, drawings, compute, knowledge, design, outputs) for tool in group.TOOLS}
