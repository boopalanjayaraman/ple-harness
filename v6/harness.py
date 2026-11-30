# Copyright 2026 Google LLC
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

"""Harness v6: the control harness (Arm A), unchanged, with every model call made through v5's model layer
(`models.py`), for cost tracking: dollars counted after every call (thinking counted as output), a dollar limit
(V6_USD_LIMIT), and the raw token counts in the local log. Selected with HARNESS=v6.

What differs from control/harness.py, all at the model call:
  - The call goes through `Models.call`, which retries, reports usage and logs; the control harness's own retry
    (common/llm.recover) and usage report are gone. Each call names its role (plan, work, check, fix) as its phase,
    so cost is shown per role.
  - A call refused for the dollar limit, the deadline or a rejection ends the step with the answer so far; the steps
    after it are then refused at once, so the run ends with what is on disk.
  - The settings the control harness took from common/llm are defined here, so v6 uses nothing outside its folder.
  - Dev runs only: every model call and tool call also goes to the call trace (call_trace.py), for the run log
    viewer; `run_tool` therefore also gives each result's full size before clipping.

The control harness, as it was:

Plan-work-verify harness running three specialized agent roles per task.

1. The planner inspects the task's files and writes a plan describing each
   deliverable, its path and format, and how to verify it.
2. The worker executes the task using the plan; its answer becomes the final
   message.
3. The verifier starts with a fresh conversation containing only the task, the
   plan, and the worker's summary. It inspects the deliverables and replies
   `PASS` or lists specific gaps, which are sent back to the worker for up to
   `MAX_FIX_ROUNDS` rounds while sufficient time remains.

The planner and verifier receive only `bash` and `read_file` and are instructed
not to modify any files.
"""

import asyncio
import json
import os
import time

from .call_trace import CallTrace, now
from .entities import ModelRequest, NoAnswer
from .models import Models

# From common/llm.py, unchanged for Gemini (the only model family the competition takes now).
LEVEL = os.environ.get("REASONING_EFFORT") or "high"   # the thinking level of every call
WRAP_UP_SEC = 240   # a fix round wraps up this long before the time limit, and a wrap-up call may take as long
MAX_NUDGES = 3      # times in a row an empty or cut-off reply gets a "continue" before the step stops
CUT_KEEP = 1000     # characters a tool result keeps once the context is full

WRAP_UP = {
    "role": "user",
    "content": "Time is up for this step. Stop and reply with your answer.",
}
RESULT_CHARS = 20_000  # a longer tool result loses its middle
# the planner wraps up once it has used this share of the task's time
PLAN_SHARE = 0.1
# the worker wraps up when this share is left, to keep time for checking and
# fixing
CHECK_SHARE = 0.25
# a check or a fix round starts only with this long to work before its own
# wrap-up
MIN_STEP_SEC = 120
MAX_FIX_ROUNDS = 2

PLANNER = """You plan an engineering task that another engineer will carry out in a Linux container with no internet \
access. Inspect the task's files with your tools (bash starts in {workdir}), but do not create or change any file. \
Then reply with the plan: each deliverable with its exact path and format, what it must contain, the data and method \
to use, and how to check it."""

WORKER = """You are an expert engineer working on a task in a Linux container with no internet access. Your tools \
act inside it, and bash starts in {workdir}. A plan for the task follows it; use it, and correct it where the files \
show it is wrong. Compute with code, not by hand. Write each deliverable exactly where and in the format the task \
asks, then open it again to check it. When you are done, reply without calling a tool: a short summary of each \
deliverable, where it is, and the key results."""

VERIFIER = """You check an engineer's work on a task in a Linux container. You get the task, the plan, and the \
engineer's summary of what was delivered. Open every deliverable with your tools (bash starts in {workdir}) and check \
it against the task: the path, the format, every part the task asks for, and the key numbers, recomputed. Do not \
create or change any file. If everything holds, reply with the single word PASS and nothing else. Otherwise reply \
with a numbered list of the gaps, each specific enough to fix."""


def tool(name, description, **params):
  """Builds an OpenAI function-tool definition dictionary.

  Args:
    name: Tool function name.
    description: Human-readable tool description.
    **params: Parameter names mapped to their JSON Schema type strings.

  Returns:
    An OpenAI function-tool specification dictionary.
  """
  return {
      "type": "function",
      "function": {
          "name": name,
          "description": description,
          "parameters": {
              "type": "object",
              "properties": {k: {"type": v} for k, v in params.items()},
              "required": list(params),
          },
      },
  }


TOOLS = [
    tool(
        "bash",
        "Run a bash command (120 s limit) and return its exit code and output.",
        command="string",
    ),
    tool("read_file", "Read a text file.", path="string"),
    tool(
        "write_file",
        "Create or overwrite a file; parent folders are created.",
        path="string",
        content="string",
    ),
]
READ_ONLY = TOOLS[:2]

def clip(text):
  """Truncates `text` in the middle if it exceeds `RESULT_CHARS` characters.

  Args:
    text: Tool output string to clip.

  Returns:
    The original string if within `RESULT_CHARS`, or a middle-truncated string.
  """
  if len(text) <= RESULT_CHARS:
    return text
  half = RESULT_CHARS // 2
  return (
      f"{text[:half]}\n[... {len(text) - RESULT_CHARS} characters cut"
      f" ...]\n{text[-half:]}"
  )


async def run_tool(session, fn):
  """Executes a single tool call in the task container and returns its output.

  Rewrites `fn["arguments"]` as canonical JSON (or `"{}"` if invalid) so the
  conversation history remains valid for strict endpoints. Any tool failure is
  returned as an error string for the model.

  Args:
    session: Active `taskbridge.Session` connected to the task container.
    fn: Function-call dictionary containing `name` and `arguments`.

  Returns:
    The clipped tool output or error string to send back to the model, and the
    size of the full output before clipping (v6: for the dev-run call trace).
  """
  name = fn["name"]
  try:
    args = json.loads(fn["arguments"] or "{}")
    if not isinstance(args, dict):
      raise TypeError("not a JSON object")
    fn["arguments"] = json.dumps(args, allow_nan=False)
  except (TypeError, ValueError) as exc:
    fn["arguments"] = "{}"
    error = f"error: the arguments are not a JSON object ({exc}); send the call again"
    return error, len(error)
  try:
    if name == "bash":
      result = await session.exec(args["command"])
      text = f"exit code {result['exit_code']}\n{result['output']}"
      return clip(text), len(text)
    if name == "read_file":
      text = (await session.read_file(args["path"])).decode("utf-8", "replace")
      return clip(text), len(text)
    if name == "write_file":
      size = await session.write_file(args["path"], args["content"])
      text = f"wrote {size} bytes to {args['path']}"
    else:
      text = f"error: there is no tool named {name}"
    return text, len(text)
  # The platform's TaskError (not imported: v6 uses nothing outside its folder), a missing argument (KeyError), or
  # content with an unpaired surrogate (ValueError).
  except Exception as exc:  # pylint: disable=broad-except
    text = f"error: {type(exc).__name__}: {exc}"
    return text, len(text)


def conversation(system, session, prompt):
  """Creates the initial `[system, user]` message list for a role.

  Args:
    system: System prompt template containing `{workdir}`.
    session: Active `taskbridge.Session` providing `workdir`.
    prompt: Initial user message content.

  Returns:
    A two-element list of OpenAI chat message dictionaries.
  """
  return [
      {"role": "system", "content": system.format(workdir=session.workdir)},
      {"role": "user", "content": prompt},
  ]


async def agent(session, models, phase, messages, tools, until, final=False):
  trace = models.trace   # the dev-run call trace, or None
  """Runs the tool-calling loop on `messages` until the model answers.

  Prompts the model to wrap up immediately once fewer than `until` seconds
  remain on the task clock. When `final` is `True`, updates
  `session.final_message` with each non-empty response.

  Args:
    session: Active `taskbridge.Session` for the task.
    models: The model layer (cost tracking, retries, usage reports).
    phase: The role making the calls (plan, work, check, fix), for cost per role.
    messages: Mutable conversation history list.
    tools: List of OpenAI tool definitions available to this role.
    until: Remaining task time threshold (in seconds) at which this step wraps
      up.
    final: Whether to record responses in `session.final_message`.

  Returns:
    The final text response produced by this agent step.
  """
  # head: the start of an answer cut off at the output limit
  nudges, head, calls = 0, "", 0
  while True:
    left = session.time_left()  # None when the task has no time limit
    wrap_up = left is not None and left < until
    if wrap_up and messages[-1:] != [WRAP_UP]:  # asked once, also on a retry
      messages.append(dict(WRAP_UP))
    # A call still running when the wrap-up starts is stopped. The wrap-up call
    # itself gets at most WRAP_UP_SEC and stops at the time limit; if it takes
    # longer, the step returns head, its answer so far.
    if left is None:
      timeout = None
    elif wrap_up:
      timeout = min(WRAP_UP_SEC, left)
    else:
      timeout = left - until
    # The model layer retries temporary failures itself, reports usage, prices the call and logs it.
    calls += 1
    request = ModelRequest(messages[0]["content"], messages[1:], f"{phase} step {calls}", phase, LEVEL, tools,
                           tool_choice="none" if wrap_up else "auto")
    try:
      reply = await asyncio.wait_for(models.call(request), timeout)
    except asyncio.TimeoutError:
      if wrap_up:
        return head
      continue
    if reply.no_answer == NoAnswer.TOO_LONG:
      if await shorten(session, messages):   # the context is full: shorten the oldest tool results, then again
        if trace:
          trace.note_fold("context full: older tool results cut")
        continue
      return head
    if not reply.ok:   # the dollar limit, the deadline, or a rejection: the step ends with its answer so far
      await session.log(f"{phase}: no answer ({reply.no_answer}); the step ends")
      return head
    cut = reply.finish_reason == "length"
    text = head + reply.text
    if final and text:
      session.final_message = text
    # sent back as returned: Gemini refuses a tool call without its thought
    # signature
    turn = dict(reply.message)
    if wrap_up or not reply.tool_calls:
      turn.pop("tool_calls", None)  # calls made at the wrap-up are not run
      if reply.text:
        # a fix round, or the request to go on after a cut-off reply, continues
        # from this answer
        messages.append(turn)
      if wrap_up or (reply.text and not cut) or nudges == MAX_NUDGES:
        return text
      nudges, head = nudges + 1, text
      messages.append({
          "role": "user",
          "content": (
              "Your reply was cut off; continue where it stopped."
              if cut
              else "Continue, and finish with your answer."
          ),
      })
      continue
    nudges, head = 0, ""
    messages.append(turn)
    ran = []   # each tool call's name, inputs, result message, full size, start and duration, for the trace
    for call in turn["tool_calls"]:
      await session.log(
          f"{call['function']['name']} {call['function']['arguments'][:200]}"
      )
      tool_started, clock = now(), time.monotonic()
      content, full_chars = await run_tool(session, call["function"])
      result = {"role": "tool", "tool_call_id": call["id"], "content": content}
      messages.append(result)
      ran.append((call["function"], result, full_chars, tool_started, time.monotonic() - clock))
    if left is not None:
      messages[-1]["content"] += (
          f"\n[{int((session.time_left() - until) // 60)} minutes left for this"
          " step]"
      )
    # The trace gets the results as the model will see them (the time note above included).
    if trace:
      for fn, result, full_chars, tool_started, seconds in ran:
        await trace.tool(fn["name"], json.loads(fn["arguments"]), result, full_chars, tool_started, seconds)


async def solve(session):
  """Executes the planner, worker, and verifier loop for `session`.

  Args:
    session: Active `taskbridge.Session` for the task.

  Returns:
    The final summary message from the worker.
  """
  total = session.time_left()
  trace = CallTrace.open(session)   # None unless this is a dev run (see call_trace.py)
  models = Models(session, trace=trace)
  if trace:
    settings = models.settings
    await trace.start("v6", settings.model, {"level": LEVEL, "usd_limit": settings.usd_limit,
                                             "prices": vars(settings.prices), "wrap_up_sec": WRAP_UP_SEC})

  def until(share):
    """Computes the remaining seconds when `share` of total task time is left.

    Args:
      share: Fraction of total task time remaining (`0.0` to `1.0`).

    Returns:
      Remaining seconds threshold, or `0` if the task has no time limit.
    """
    return 0 if total is None else total * share

  def time_for(wrap_up):
    """Checks whether at least `MIN_STEP_SEC` remains before `wrap_up`.

    Args:
      wrap_up: Remaining seconds threshold at which the next step wraps up.

    Returns:
      `True` if there is no deadline or at least `MIN_STEP_SEC` before
      `wrap_up`.
    """
    left = session.time_left()
    return left is None or left - wrap_up >= MIN_STEP_SEC

  task = session.instruction
  plan = await agent(
      session,
      models,
      "plan",
      conversation(PLANNER, session, task),
      READ_ONLY,
      until(1 - PLAN_SHARE),
  )
  await session.log(f"plan: {plan[:1000]}")
  work = conversation(WORKER, session, f"{task}\n\n## Plan\n{plan}")
  summary = await agent(session, models, "work", work, TOOLS, until(CHECK_SHARE), final=True)
  for _ in range(MAX_FIX_ROUNDS):
    if not time_for(until(CHECK_SHARE / 2)):
      break
    review = (
        f"## Task\n{task}\n\n## Plan\n{plan}\n\n## The engineer's"
        f" summary\n{summary}"
    )
    verdict = await agent(
        session,
        models,
        "check",
        conversation(VERIFIER, session, review),
        READ_ONLY,
        until(CHECK_SHARE / 2),
    )
    await session.log(f"verifier: {verdict[:1000]}")
    # PASS alone in any letter case (Markdown emphasis and a full stop aside),
    # or an empty reply, names no gaps
    if verdict.strip("*_. \r\n\t").upper() in ("", "PASS") or not time_for(
        WRAP_UP_SEC
    ):
      break
    work.append({
        "role": "user",
        "content": (
            "A reviewer checked your files and found these"
            f" gaps:\n{verdict}\n\nFix them, then reply with your updated"
            " summary."
        ),
    })
    summary = (
        await agent(session, models, "fix", work, TOOLS, WRAP_UP_SEC, final=True) or summary
    )
  for phase, cost in models.costs.items():
    await session.log(cost.line(phase))
  if trace:
    await trace.end("completed", summary or session.final_message)
  return summary or session.final_message


async def shorten(session, messages):
  """Truncates the older half of long tool results to `CUT_KEEP` characters (from common/llm.py, unchanged).

  Repeated calls truncate progressively newer results. Claude's thinking blocks
  are kept intact because each block's signature is self-contained and Claude
  rejects tool loops if the latest assistant turn loses its thinking block.

  Args:
    session: Active `taskbridge.Session` for the task.
    messages: The conversation, modified in place.

  Returns:
    Whether any tool result was truncated.
  """
  long = [
      n
      for n, m in enumerate(messages)
      if m["role"] == "tool" and len(m["content"]) > 2 * CUT_KEEP
  ]
  if not long:
    return False
  cut = long[: max(1, len(long) // 2)]
  for n in cut:
    messages[n]["content"] = (
        messages[n]["content"][:CUT_KEEP]
        + "\n[... cut to save context; run the tool again if needed]"
    )
  await session.log(f"context full: cut {len(cut)} old tool results")
  return True

