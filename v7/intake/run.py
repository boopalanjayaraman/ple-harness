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
"""run_v7_intake: the six intake phases in order, on every task (PRD-V7S-03), with telemetry per phase.

Decisions:
  - Not capped while testing (override 2): only score.py's whole-task spend limit, when set, stops its calls.
  - V7_STOP_AFTER_PHASE0 stops after the free Python base and writes a rough upper bound of Phases 1-4's cost into
    the summary: the pause-and-ask check before a paid intake run. V7_STOP_AFTER_PHASE2 stops after the routing.
  - Dev runs only: V7_RESUME_DB starts from an earlier run's memory.db (its Phase 0 and triage, and with
    V7_RESUME_AFTER=phase2 its routing too), so a changed later phase is not paid for twice. Pictures whose PNG is
    gone are rendered again in Phase 4. V7_COMPARE_CHUNK_PAGES with V7_COMPARE_DOCS scans those documents again at
    another chunk size in a copy of the database (its telemetry phase is chunk_scan_<size>); in dev runs the copy is
    saved next to the run log.
  - Each phase's telemetry row goes to intake_telemetry, and to the run log as an intake_telemetry record.
"""

from __future__ import annotations

import dataclasses
import os
import shutil
import time
from typing import Any

from v6.intake.task_folder import task_folder
from v6.memory.memory import Memory

from ..entities import IntakeResult, PhaseTelemetry, V7Settings
from ..money import Meter
from . import schema
from .calls import IntakeCaller
from .phase0 import add_xml_text, find_soffice, run_phase0
from .precedence import run_precedence
from .scan import Scanner
from .schema import EXTRACTED_TABLES
from .summary import estimate_cost, save_telemetry, write_summary
from .triage import run_triage
from .vision import run_vision

V7 = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


async def run_v7_intake(session: Any, settings: V7Settings, meter: Meter, run_log: Any = None,
                        model: Any = None, stop_after_phase0: bool = False) -> tuple[Memory, IntakeResult]:
  """All phases; gives back the memory and the result (summary, telemetry, folders)."""
  task = session.instruction
  telemetry: list[PhaseTelemetry] = []
  caller = IntakeCaller(session, settings, meter, run_log, model)

  if settings.resume_db:
    # Dev runs: an earlier run's memory, with its Phase 0 and triage (and routing after phase2).
    memory, result = await resume(session, settings)
  else:
    # 1. The database: v6's tables and v7's.
    memory = Memory.open(settings.memory_dir)
    schema.add_tables(memory.conn)

    # 2. Phase 0, the Python base.
    result, base = await run_phase0(session, memory, settings)
    telemetry.append(base)
    await log_phase(run_log, base)
    if stop_after_phase0:
      estimate = estimate_cost(memory, settings, len(task))
      result.stopped = f"stopped after Phase 0 (V7_STOP_AFTER_PHASE0); estimate of Phases 1-4: {estimate}"
      return memory, finish(memory, result, telemetry, settings, note=result.stopped)

    # 3. Phase 1, triage.
    started = time.monotonic()
    await run_triage(memory, caller, settings, task)
    telemetry.append(await log_phase(run_log, caller.telemetry("triage", time.monotonic() - started)))

  # 4. Phase 2, precedence and routing (skipped when resuming after it).
  if not (settings.resume_db and settings.resume_after == "phase2"):
    started = time.monotonic()
    await run_precedence(memory, caller, task, settings)
    telemetry.append(await log_phase(run_log, caller.telemetry("precedence", time.monotonic() - started)))
  if settings.stop_after_phase2:
    # A dev run of the routing alone (V7_STOP_AFTER_PHASE2): the chunk scan and vision wait for a review.
    result.cost_usd = meter.intake_cost()
    result.stopped = "stopped after Phase 2 (V7_STOP_AFTER_PHASE2): routing set, nothing scanned or read by vision"
    return memory, finish(memory, result, telemetry, settings, note=result.stopped)

  # 5. Phase 3, chunk scan, quote check, 1-hop promotion.
  started = time.monotonic()
  scanner = Scanner(memory, caller, settings)
  await scanner.run()
  telemetry.append(await log_phase(run_log, caller.telemetry("chunk_scan", time.monotonic() - started,
                                                             splits=scanner.splits)))

  # 6. Phase 4, vision.
  started = time.monotonic()
  await run_vision(session, memory, caller, settings)
  telemetry.append(await log_phase(run_log, caller.telemetry("vision_pass", time.monotonic() - started)))

  # 7. Dev runs: the same documents scanned again at another chunk size, in a copy.
  if settings.compare_chunk_pages and settings.compare_docs:
    telemetry.append(await compare_chunks(session, memory, caller, settings, run_log))

  # 8. Phase 5, the summary.
  result.cost_usd = meter.intake_cost()
  if scanner.failed_chunks:
    result.stopped = f"{scanner.failed_chunks} chunks gave no usable answer"
  return memory, finish(memory, result, telemetry, settings, note=result.stopped)


async def resume(session: Any, settings: V7Settings) -> tuple[Memory, IntakeResult]:
  """The earlier run's memory copied in (nothing extracted kept), with the folders and the XML text it may lack."""
  source = settings.resume_db if os.path.isabs(settings.resume_db) else os.path.join(V7, settings.resume_db)
  os.makedirs(settings.memory_dir, exist_ok=True)
  shutil.copy(source, os.path.join(settings.memory_dir, "memory.db"))
  memory = Memory.open(settings.memory_dir)
  schema.add_tables(memory.conn)
  with memory.conn:
    for table in (*EXTRACTED_TABLES, "vision_notes", "intake_telemetry"):
      memory.conn.execute(f"DELETE FROM {table}")
    try:
      memory.conn.execute("DELETE FROM extracted_fts")
    except Exception:  # pylint: disable=broad-except
      pass
  folder = task_folder(memory, session.workdir)
  await add_xml_text(session, memory, session.workdir.rstrip("/") or "/")
  return memory, IntakeResult(task_folder=folder, output_folder=f"{folder}/output", soffice=await find_soffice(session))


async def compare_chunks(session: Any, memory: Memory, caller: IntakeCaller, settings: V7Settings,
                         run_log: Any) -> PhaseTelemetry:
  """Dev runs: the named documents scanned again at compare_chunk_pages in a copy of the database."""
  started = time.monotonic()
  names = [n.strip() for n in settings.compare_docs.split(",") if n.strip()]
  ids = [r["id"] for r in memory.conn.execute("SELECT id, path FROM documents") if any(n in r["path"] for n in names)]
  # 1. A copy of the database without those documents' rows.
  folder = settings.memory_dir.rstrip("/") + f"_chunk{settings.compare_chunk_pages}"
  os.makedirs(folder, exist_ok=True)
  memory.snapshot(os.path.join(folder, "memory.db"))
  copy = Memory.open(folder)
  marks = ",".join("?" * len(ids))
  with copy.conn:
    for table in EXTRACTED_TABLES:
      column = "source_doc_id" if table == "extracted_refs" else "doc_a_id" if table == "extracted_conflicts" \
          else "document_id"
      copy.conn.execute(f"DELETE FROM {table} WHERE {column} IN ({marks})", ids)
  # 2. The scan at the other size, under its own telemetry phase.
  phase = f"chunk_scan_{settings.compare_chunk_pages}"
  scanner = Scanner(copy, caller, dataclasses.replace(settings, chunk_pages=settings.compare_chunk_pages), phase)
  await scanner.scan_documents(ids)
  telemetry = await log_phase(run_log, caller.telemetry(phase, time.monotonic() - started, splits=scanner.splits))
  # 3. Dev runs: the copy saved next to the run log.
  if run_log is not None and run_log.content_allowed:
    try:
      with open(os.path.join(folder, "memory.db"), "rb") as f:
        await session.write_file(f"{os.path.dirname(run_log.path)}/{run_log.run_id}.{phase}.memory.db", f.read())
    except Exception:  # pylint: disable=broad-except
      pass
  return telemetry


def finish(memory: Memory, result: IntakeResult, telemetry: list[PhaseTelemetry], settings: V7Settings,
           note: str = "") -> IntakeResult:
  save_telemetry(memory, telemetry)
  result.telemetry = telemetry
  result.summary = write_summary(memory, telemetry, settings, result.soffice, note=note)
  return result


async def log_phase(run_log: Any, telemetry: PhaseTelemetry) -> PhaseTelemetry:
  """One intake_telemetry record in the run log (numbers only); logging never stops the run."""
  if run_log is not None:
    try:
      await run_log._write("intake_telemetry", telemetry)   # pylint: disable=protected-access
    except Exception:  # pylint: disable=broad-except
      pass
  return telemetry


async def copy_summary(session: Any, settings: V7Settings, text: str) -> None:
  """intake_summary.md into the task container, for code to read."""
  try:
    await session.write_file(f"{settings.task_mem_dir}/intake_summary.md", text)
  except Exception:  # pylint: disable=broad-except
    pass

