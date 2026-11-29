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

"""The phase loop (PRD-2): one phase's back-and-forth between the model and its tools.

The model calls tools until it calls the phase's end tool: `finish`, or `report_problems` in the review.

Decisions:
  - A finish is checked against the phase's "done when" test. While gaps remain it is sent back with the gaps
    listed, at most MAX_REFUSALS times; then the phase ends anyway and the gaps are recorded, so a phase that cannot
    be completed never loops forever.
  - At the phase's call limit or time limit, the model is asked once to finish, and may then call only the end tool.
  - An answer in words, with no tool call, is taken as a finish with those words as the summary.
  - A failing tool returns its error to the model as the tool's result; it never stops the run.
"""

from __future__ import annotations

from typing import Any

from .entities import ModelRequest, NoAnswer, PhaseResult, Tool, ToolResult
from .tools import param

MAX_REFUSALS = 2
WRAP_UP = "This phase's time or steps are used up. Call finish now, with your summary."
PHASES = ("requirements", "conflicts", "design", "produce")


def finish_tool(done_when: Any) -> Tool:
  """The end tool of a work phase: ends it once its "done when" check finds no gaps (or after MAX_REFUSALS)."""

  async def finish(state: Any, args: dict[str, Any]) -> ToolResult:
    gaps = await done_when(state)
    if gaps and state.ctl.refusals < MAX_REFUSALS:
      state.ctl.refusals += 1
      return ToolResult("Not done yet:\n" + "\n".join(f"- {gap}" for gap in gaps))
    state.ctl.summary, state.ctl.gaps = args.get("summary", ""), gaps
    return ToolResult("phase finished", done=True)

  return Tool("finish", "End this phase with a summary: what was done, the key results with their sources, what is "
              "still open. The harness first checks the phase is done.", {"summary": param("the summary")},
              ["summary"], finish)


def report_tool() -> Tool:
  """The end tool of the review: records the problems found, each with the phase that caused it."""

  async def report_problems(state: Any, args: dict[str, Any]) -> ToolResult:
    problems = [p for p in args["problems"] if isinstance(p, dict) and p.get("problem")]
    for p in problems:   # an unknown phase is taken as produce, the last one
      p["phase"] = p.get("phase") if p.get("phase") in PHASES else "produce"
    state.ctl.problems = problems
    return ToolResult("report received", done=True)

  problem = {"type": "object", "required": ["problem", "phase"], "properties": {
      "problem": param("what is wrong or missing, and where"),
      "phase": param("the earliest phase that caused it", enum=list(PHASES))}}
  return Tool("report_problems", "Report every problem found, each with the earliest phase that caused it; an empty "
              "list when the work is right.", {"problems": param("the problems", "array", items=problem)},
              ["problems"], report_problems)


async def run_phase(state: Any, models: Any, convo: Any, tools: dict[str, Tool], *, phase: str, level: str,
                    max_calls: int, until: float | None, end_tool: Tool, log: Any) -> PhaseResult:
  """Runs one phase until its end tool is called or a limit is reached.

  `until` is the time left on the task's clock at which the phase wraps up (None when there is no clock).
  """
  result = state.ctl = PhaseResult()   # the end tools write the summary, gaps and problems here
  all_tools = [tool.schema() for tool in tools.values()] + [end_tool.schema()]
  wrapping_up = False

  while True:
    # The limits: after the one wrap-up call, the phase ends.
    if wrapping_up:
      result.ended_by = "limit"
      break
    time_left = state.session.time_left()
    if result.calls >= max_calls or (until is not None and time_left is not None and time_left <= until):
      wrapping_up = True
      result.refusals = MAX_REFUSALS   # at the wrap-up, a finish is taken as it is
      convo.add_user(WRAP_UP)

    # Ask the model for its next step.
    await convo.fold(models, phase)
    reply = await models.call(ModelRequest(
        convo.instructions, convo.messages(), f"{phase} step {result.calls + 1}", phase, level,
        tools=[end_tool.schema()] if wrapping_up else all_tools))
    result.calls += 1

    # No answer: when the conversation is too long, fold it and ask again; otherwise the phase ends.
    if reply.no_answer == NoAnswer.TOO_LONG and await convo.fold(models, phase, too_long=True):
      wrapping_up = False
      continue
    if not reply.ok:
      result.ended_by = reply.no_answer
      break
    convo.add(reply.message)

    # An answer in words: taken as a finish (the review must report with its tool).
    if not reply.tool_calls:
      if end_tool.name != "finish":
        result.ended_by = "no report"
        break
      outcome = await end_tool.handler(state, {"summary": reply.text})
      if outcome.done:
        result.ended_by = "finish"
        break
      convo.add_user(outcome.text + "\nThen call finish.")
      continue

    # Run each tool the model asked for, and give it the results.
    images, done = [], False
    for call in reply.tool_calls:
      outcome = await run_tool(state, call, end_tool if call.name == end_tool.name else
                               None if wrapping_up else tools.get(call.name))
      await log(f"{phase}: {call.name}" + (" (error)" if outcome.text.startswith("error") else ""))
      await convo.add_result(call.id, outcome.text)
      images += outcome.images
      done = done or outcome.done
    if images:
      convo.add_images(images)
    if done:
      result.ended_by = "finish"
      break
  return result


async def run_tool(state: Any, call: Any, tool: Tool | None) -> ToolResult:
  """Runs one tool call; any failure becomes an error the model reads."""
  if call.error:
    return ToolResult(f"error: {call.error}; send the call again")
  if tool is None:
    return ToolResult(f"error: no tool named {call.name} here")
  try:
    return await tool.handler(state, call.args)
  except Exception as exc:  # pylint: disable=broad-except
    if type(exc).__name__ == "Cancelled":   # the platform stopped the task: not a tool failure
      raise
    return ToolResult(f"error: {type(exc).__name__}: {exc}"[:500])
