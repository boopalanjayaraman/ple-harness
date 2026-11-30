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

"""Memory: the working memory's contract (PRD-5). Every other component uses only these methods.

Decisions:
  - One SQLite database (memory.db) in the memory folder, with FTS5 full-text search over page text and record
    wording; a plain scan if FTS5 is missing.
  - Every record is checked against its source: the quoted text must appear at the cited document and page, ignoring
    spacing and line breaks; otherwise it is rejected with the reason.
  - History, never overwrite: an update is a new version that replaces the old one by id.
  - One writer at a time; every write is a transaction, so a crash never leaves a half-written database.
  - Nothing is written outside the memory folder (/tmp/agent_mem/ in a run).
"""

from __future__ import annotations

from .entities import (ActionEntry, AppAction, Calculation, Decision, DeliverableEntry, DocTable, Document,
                       ErrorEntry, Fact, Finding, GeometryItem, ImageEntry, Page, PlanChange, PlanItem, QueryResult,
                       RecordResult, RecordView, Requirement, SearchHit, SearchQuery, ViewFiles, WorkItem)

AnyRecord = Requirement | Fact | Finding | Decision | Calculation | WorkItem


class Memory:

  @classmethod
  def open(cls, folder: str) -> Memory:
    """The memory in `folder`: created if new, reopened if it exists."""
    raise NotImplementedError

  # ------------------------------------------------------------------ extracted content (written by intake)
  def add_document(self, document: Document) -> int:
    raise NotImplementedError

  def add_page(self, page: Page) -> int:
    raise NotImplementedError

  def add_table(self, table: DocTable) -> int:
    raise NotImplementedError

  def add_geometry(self, item: GeometryItem) -> int:
    raise NotImplementedError

  def add_image(self, image: ImageEntry) -> int:
    raise NotImplementedError

  # ------------------------------------------------------------------ records (written through the tools)
  def add_record(self, record: AnyRecord) -> RecordResult:
    """Adds a requirement, fact, finding, decision, calculation or work item after the source check; gives back its
    id, or a rejection with the reason."""
    raise NotImplementedError

  def update_record(self, record_id: str, changes: dict) -> RecordResult:
    """A new version with the changed fields (source-checked again if the source or quote changed); the old version
    is kept as history."""
    raise NotImplementedError

  # ------------------------------------------------------------------ looking things up
  def search(self, query: SearchQuery) -> list[SearchHit]:
    """Pages and records matching the words and filters, short, each with its id and source."""
    raise NotImplementedError

  def get(self, item_id: str) -> RecordView:
    """One record (or page, or table) in full, with its source and history."""
    raise NotImplementedError

  def list_records(self, query: SearchQuery) -> list[SearchHit]:
    """Every record matching the filters (no words needed), as a short table. Named list_records, not list."""
    raise NotImplementedError

  def query(self, sql: str, limit: int) -> QueryResult:
    """Read-only SQL on a read-only connection; at most `limit` rows."""
    raise NotImplementedError

  def schema_text(self) -> str:
    """The tables and columns, described for the model (part of the fixed opening)."""
    raise NotImplementedError

  # ------------------------------------------------------------------ the plan (a priority queue)
  def plan(self, change: PlanChange) -> PlanItem:
    """Adds, updates, reorders or blocks a plan item; gives back the item as it now is."""
    raise NotImplementedError

  def next_ready(self) -> PlanItem | None:
    """The highest-priority item whose dependencies are done; open errors and failed hard requirements first."""
    raise NotImplementedError

  # ------------------------------------------------------------------ what happened
  def log_action(self, action: ActionEntry) -> int:
    raise NotImplementedError

  def log_error(self, error: ErrorEntry) -> int:
    """Opens an error."""
    raise NotImplementedError

  def resolve_errors(self, tool: str, key: str, resolution: str) -> int:
    """Closes the open errors of the same tool and step key (a later success); gives back how many were closed."""
    raise NotImplementedError

  def log_app_action(self, action: AppAction) -> int:
    raise NotImplementedError

  def find_app_action(self, app: str, action: str, target: str, content: str) -> AppAction | None:
    """An identical change already made through an app (so it is not repeated by mistake), or None."""
    raise NotImplementedError

  def set_deliverable(self, deliverable: DeliverableEntry) -> None:
    """Adds or replaces a deliverable's entry: its spec, status and latest check result."""
    raise NotImplementedError

  # ------------------------------------------------------------------ views and checkpoint
  def write_views(self, budget: dict) -> ViewFiles:
    """Regenerates state.json (at most 1,000 tokens) and summary.md (capped) from the tables."""
    raise NotImplementedError

  def save_checkpoint(self, loop_state: dict) -> None:
    """Writes checkpoint.json (via a temporary file swapped in) with what the loop needs to resume."""
    raise NotImplementedError

  def load_checkpoint(self) -> dict | None:
    """The loop state saved by the last checkpoint, or None."""
    raise NotImplementedError
