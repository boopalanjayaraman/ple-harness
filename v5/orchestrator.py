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

"""The v5 orchestrator (PRD-2): runs the phases and the rounds, keeps the best version, does the final check.

  Prepare -> Requirements -> Conflicts -> Design -> Produce -> rebuild zips, check files -> Review
                ^__________ the earliest phase at fault, and those after it __________________|

A round is scored (deliverables that open, rule checks that pass, review problems). The best round's files are kept
(a tar in the working folder); a round no better than the best is undone, and the rounds stop. They also stop when
the review passes, after V5_MAX_ROUNDS (default 3), or when time or the token limit runs low. A failed step is
logged and the run goes on; the platform always gets the final message with the best files on disk.

With V5_LOG_DIR set (dev runs only), each phase's conversation is saved there too.
"""

from __future__ import annotations

import json
import os
import shlex
from typing import Any

from . import phases as ph
from .context import Conversation
from .loop import finish_tool, run_phase
from .models import Models
from .prepare import prepare
from .review import review
from .state import RunState
from .tools import outputs, registry

MAX_ROUNDS = int(os.environ.get("V5_MAX_ROUNDS") or 3)
RESERVE_SEC = 300   # held back for the hand-in, on top of the model layer's own stop


class Orchestrator:

  def __init__(self, session: Any, models: Models | None = None, state: RunState | None = None):
    self.session = session
    self.models = models or Models(session)
    self.state = state or RunState(session)
    self.tools = registry()
    self.total = session.time_left()
    self.reserve = RESERVE_SEC + self.models.settings.stop_before_sec
    self.best: tuple[float, str] | None = None   # (score, final summary) of the best round
    self.history: list[dict[str, Any]] = []

  async def run(self) -> str:
    st = self.state
    await self.log("v5: prepare")
    try:
      gaps = await prepare(st)
      st.summaries["prepare"] = f"{len(st.files)} files, all in the index" if not gaps else "; ".join(gaps[:10])
    except Exception as exc:  # pylint: disable=broad-except
      await self.failed("prepare", exc)
    start = 0
    for rnd in range(1, MAX_ROUNDS + 1):
      for name in ph.ORDER[start:]:
        if self.low():
          break
        await self.phase(name, rnd)
      await self.end_round()
      problems = None if self.low(for_review=True) else await self.review(rnd)
      st.problems = problems or []
      score = self.score(problems)
      kept = self.best is None or score > self.best[0]
      self.history.append({"round": rnd, "score": round(score, 3), "problems": len(st.problems), "kept": kept})
      if not kept:
        await self.restore_best()
        break
      await self.save_best(score)
      if not problems or self.low():
        break
      start = min(ph.ORDER.index(p["phase"]) for p in problems)
    await outputs.check_all(st)
    self.session.final_message = self.message()
    for name, cost in self.models.costs.items():   # cost per phase, counts only
      await self.log(cost.line(name))
    return self.session.final_message

  async def phase(self, name: str, rnd: int) -> None:
    st = self.state
    level, _, max_calls = ph.CONFIG[name]
    await self.log(f"v5: r{rnd}-{name}")
    try:
      convo = Conversation(st, ph.system_prompt(st, name), ph.opening(st, name, st.problems), f"r{rnd}-{name}")
      tools = {n: self.tools[n] for n in ph.TOOLS[name]}
      res = await run_phase(st, self.models, convo, tools, phase=name, level=level, max_calls=max_calls,
                            until=self.until(name, rnd), end_tool=finish_tool(ph.DONE[name]), log=self.log)
      st.summaries[name] = res.summary + (f"\nStill open: {'; '.join(res.gaps[:10])}" if res.gaps else "")
      if name == "produce" and res.summary:
        st.final_summary = res.summary
      await self.log(f"r{rnd}-{name} ended: {res.ended_by}, {res.calls} calls, {len(res.gaps)} gaps")
      await self.dev_log(f"r{rnd}-{name}.json", [convo.instructions] + convo.messages())
    except Exception as exc:  # pylint: disable=broad-except
      await self.failed(f"r{rnd}-{name}", exc)

  async def review(self, rnd: int) -> list[dict[str, Any]] | None:
    await self.log(f"v5: r{rnd}-review")
    try:
      until = None if self.total is None else max(self.reserve, self.session.time_left() - 0.05 * self.total)
      res = await review(self.state, self.models, self.tools, rnd=rnd, until=until, log=self.log)
      await self.log(f"r{rnd}-review: {'no report' if res.problems is None else len(res.problems)} problems")
      return res.problems
    except Exception as exc:  # pylint: disable=broad-except
      await self.failed(f"r{rnd}-review", exc)
      return None

  async def end_round(self) -> None:
    """Rebuilds each zip from its members' latest files, opens every deliverable, refreshes the final message."""
    try:
      await outputs.rebuild_zips(self.state)
      await outputs.check_all(self.state)
    except Exception as exc:  # pylint: disable=broad-except
      await self.failed("final check", exc)
    self.session.final_message = self.message()

  def until(self, name: str, rnd: int) -> float | None:
    """The time left on the task clock at which a phase wraps up: its share of the task's time in round 1, its share
    of what is left in later rounds."""
    if self.total is None:
      return None
    left = self.session.time_left()
    todo = ph.ORDER[ph.ORDER.index(name):]
    share = ph.CONFIG[name][1]
    span = share * self.total if rnd == 1 else (left - self.reserve) * share / sum(ph.CONFIG[n][1] for n in todo)
    return max(self.reserve, left - span)

  def low(self, for_review: bool = False) -> bool:
    left = self.session.time_left()
    need = self.reserve + (0.03 * self.total if for_review and self.total else 120)
    return self.models.over_budget() or (left is not None and left < need)

  def score(self, problems: list[dict[str, Any]] | None) -> float:
    ds, cs = self.state.deliverables, list(self.state.checks.values())
    files = sum(d.status == "ok" for d in ds) / len(ds) if ds else 0.0
    review_part = 0.5 if problems is None else 1 - min(len(problems), 10) / 10
    if not cs:
      return 0.6 * files + 0.4 * review_part
    return 0.4 * files + 0.4 * sum(c.status == "pass" for c in cs) / len(cs) + 0.2 * review_part

  def _kept_paths(self) -> str:
    paths = [p for d in self.state.deliverables for p in [d.path, *d.sources.values()]]
    return " ".join(shlex.quote(p) for p in paths)

  async def save_best(self, score: float) -> None:
    self.best = (score, self.state.final_summary)
    await self.state.sh(f"ls -d -- {self._kept_paths()} 2>/dev/null | tar czPf {self.state.path('best.tgz')} -T -")

  async def restore_best(self) -> None:
    await self.state.sh(f"tar xzPf {self.state.path('best.tgz')}")
    self.state.final_summary = self.best[1] if self.best else self.state.final_summary
    await self.log("the round was not better: the best round's files were put back")

  def message(self) -> str:
    files = "\n".join(f"- {d.path}" + (f" (contains {', '.join(d.contains)})" if d.contains else "")
                      for d in self.state.deliverables)
    summary = self.state.final_summary or "The work did not reach its final summary; the files below were produced."
    return summary + (f"\n\nFiles handed in:\n{files}" if files else "")

  async def log(self, text: str) -> None:
    await self.session.log(text)

  async def dev_log(self, name: str, data: Any) -> None:
    if self.models.settings.log_dir:
      await self.session.write_file(f"{self.models.settings.log_dir}/{name}", json.dumps(data, default=str)[:20_000_000])

  async def failed(self, step: str, exc: Exception) -> None:
    if type(exc).__name__ == "Cancelled":
      raise exc
    await self.log(f"{step} failed: {type(exc).__name__}: {str(exc)[:200]}")


async def solve(session: Any) -> str:
  """The v5 entry: runs one task and returns its final message."""
  orch = Orchestrator(session)
  try:
    return await orch.run()
  except Exception as exc:  # pylint: disable=broad-except
    await orch.failed("v5", exc)
    return orch.message()
