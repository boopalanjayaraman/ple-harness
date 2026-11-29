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

"""RunState: one task's run, shared by the phases and the tools: the records (deliverables, requirements,
conflicts, facts, rule checks, phase summaries, review problems) and the helpers to reach the task container.

Decisions:
  - The records live here, in the harness; a copy is saved as state.json in the working folder, where the rule
    checks (code run in the container) read it.
  - The working folder (default /tmp/v5) is outside the task's folders, so nothing the harness keeps for itself is
    ever graded. Some graders read every file changed under the task's folder.
  - A requirement's source is checked strictly: its quote must appear in the document, ignoring only case,
    spacing, punctuation and words split across lines.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import shlex
import unicodedata
from typing import Any

from .entities import Check, Conflict, Deliverable, Requirement

WORK = os.environ.get("V5_WORK", "/tmp/v5")
PLACEHOLDER = "[draft placeholder]"   # written into early drafts; the final check flags any left


def normalise(text: str) -> str:
  """Lower-case letters and digits only, single-spaced, with words split across lines joined again."""
  text = unicodedata.normalize("NFKC", text or "").lower()
  text = re.sub(r"-\s*\n\s*", "", text)
  return re.sub(r"[^0-9a-z]+", " ", text).strip()


class RunState:

  def __init__(self, session: Any, work: str = WORK):
    self.session = session
    self.instruction: str = session.instruction
    self.root = session.workdir.rstrip("/") or "/"   # the task's folder
    self.work = work.rstrip("/")                      # our working folder

    # The records.
    self.deliverables: list[Deliverable] = []
    self.requirements: dict[str, Requirement] = {}
    self.conflicts: dict[str, Conflict] = {}
    self.facts: dict[str, str] = {}
    self.checks: dict[str, Check] = {}
    self.summaries: dict[str, str] = {}              # phase -> its summary
    self.problems: list[dict[str, Any]] = []         # the latest review's problems
    self.final_summary = ""                          # Produce's summary: the final message

    # What Prepare found.
    self.files: list[str] = []                       # every task file, relative to the task's folder
    self.docs: list[dict[str, Any]] = []             # the index (documents.json)
    self.overview = ""                               # the start of the index, shown to every phase

    self.ctl: Any = None                             # the running phase's PhaseResult (see loop.py)
    self._texts: dict[str, str] = {}                 # documents' text, read once for checking quotes
    self._counters: dict[str, int] = {}

  # ------------------------------------------------------------------------------------------ helpers
  def path(self, *parts: str) -> str:
    """A path in the working folder."""
    return "/".join([self.work, *parts])

  def new_id(self, prefix: str) -> str:
    self._counters[prefix] = self._counters.get(prefix, 0) + 1
    return f"{prefix}{self._counters[prefix]:03d}"

  async def sh(self, command: str, timeout: int = 120) -> str:
    """Runs a shell command in the task container, from the task's folder, and returns its output."""
    result = await self.session.exec(f"cd {shlex.quote(self.root)} && {command}", timeout_sec=timeout)
    return result.get("output", "") + ("\n(timed out)" if result.get("timed_out") else "")

  def resolve(self, path: str) -> str:
    """An absolute path: relative paths are taken from the task's folder."""
    path = (path or "").strip()
    while path.startswith("./"):
      path = path[2:]
    return path if path.startswith("/") else f"{self.root}/{path}"

  def inside(self, path: str) -> bool:
    """Whether a path is in the task's folder or the working folder: the only places the tools write."""
    path = os.path.normpath(self.resolve(path))
    folders = (os.path.normpath(self.root), os.path.normpath(self.work))
    return any(path == f or path.startswith(f + "/") for f in folders)

  # ------------------------------------------------------------------------------------------ sources
  def find_document(self, name: str) -> dict[str, Any] | None:
    """The index entry for a document named by its path (or the end of its path)."""
    name = (name or "").strip()
    exact = next((d for d in self.docs if name in (d["path"], d["abs"])), None)
    return exact or next((d for d in self.docs if name and d["path"].endswith(name)), None)

  async def verify(self, requirement: Requirement) -> None:
    """Sets `verified`: whether the requirement's quote is in its source (the instruction or a document)."""
    # The source's text.
    if requirement.file.strip().lower() in ("instruction", "the instruction"):
      text = self.instruction
    else:
      doc = self.find_document(requirement.file)
      if doc is None or not doc.get("text_file"):
        requirement.verified = False   # no such document, or no text could be extracted from it
        return
      if doc["path"] not in self._texts:
        raw = await self.session.read_file(doc["text_file"])
        self._texts[doc["path"]] = raw.decode("utf-8", "replace")
      text = self._texts[doc["path"]]

    # The quote must be in it.
    quote = normalise(requirement.quote)
    requirement.verified = bool(quote) and quote in normalise(text)

  # ------------------------------------------------------------------------------------------ what the model sees
  def deliverable_names(self) -> list[str]:
    """Every deliverable's file name, and every zip member's."""
    names = {os.path.basename(d.path) for d in self.deliverables}
    names |= {member for d in self.deliverables for member in d.contains}
    return sorted(names)

  def render(self, part: str) -> str:
    """One part of the records as short text lines, for a phase's opening message."""
    if part == "deliverables":
      rows = [f"- {d.path} ({d.kind}" + (f"; contains {', '.join(d.contains)}" if d.contains else "") + f") [{d.status}]"
              for d in self.deliverables]
    elif part == "requirements":
      rows = [f"- {r.id} ({r.kind}; {', '.join(r.applies_to) or 'all'}): {r.text} <- {r.file} p{r.page} {r.clause}"
              + ("" if r.verified else " [SOURCE NOT FOUND]") for r in self.requirements.values()]
    elif part == "conflicts":
      rows = [f"- {c.id} {c.topic}: {c.decision} ({c.rule})" for c in self.conflicts.values()]
    elif part == "facts":
      rows = [f"- {name} = {value}" for name, value in self.facts.items()]
    elif part == "checks":
      rows = [f"- {c.id} [{c.status}" + (f", accepted: {c.accepted}" if c.accepted else "") + f"] {c.description} "
              f"({', '.join(c.requirement_ids)}) {c.message}" for c in self.checks.values()]
    elif part == "summaries":
      rows = [f"### {phase}\n{text}" for phase, text in self.summaries.items() if text]
    else:
      raise ValueError(f"no part {part!r}")
    return "\n".join(rows) or "(none yet)"

  async def save(self) -> None:
    """Saves the records as state.json in the working folder (the rule checks read it)."""
    data: dict[str, Any] = {"root": self.root, "facts": self.facts, "summaries": self.summaries,
                            "problems": self.problems,
                            "deliverables": [dataclasses.asdict(d) for d in self.deliverables]}
    for name in ("requirements", "conflicts", "checks"):
      data[name] = {key: dataclasses.asdict(item) for key, item in getattr(self, name).items()}
    await self.session.write_file(self.path("state.json"), json.dumps(data, indent=1))
