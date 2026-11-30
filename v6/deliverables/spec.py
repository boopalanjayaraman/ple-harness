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

"""make_spec: the deliverable spec (PRD-8).

Decisions:
  - Code reads the templates (sheet names, header rows); the model records what only the instruction says (paths,
    members, sections, final message) through the `record` tool as deliverable entries. Both land in the same spec,
    saved in working memory. No task-specific code: everything comes from the instruction and the templates.
"""

from __future__ import annotations

from ..memory.memory import Memory
from .entities import DeliverableSpec, TemplateFile


def spec_from_templates(templates: list[TemplateFile]) -> DeliverableSpec:
  """What the templates fix: each template's sheets and header rows (workbooks), sections (documents)."""
  raise NotImplementedError


def load_spec(memory: Memory) -> DeliverableSpec:
  """The current spec: the template part merged with the deliverable entries the model recorded."""
  raise NotImplementedError
