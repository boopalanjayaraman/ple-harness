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

"""PRD-7 acceptance tests for the context builder, with no model calls.

Two kinds: synthetic conversations (always run), and a replay of v5's Nov 30 paid run, rebuilt from its saved files
(run only where those git-ignored dev files exist; set V6_REPLAY_V5_AGENT to its agent folder to use another run).
The replay passes each tool result through v6's tool-layer cap, as v6 would have shown it.
"""

import json
import os
import unittest

from v6.context.builder import ContextBuilder
from v6.context.entities import FixedOpening
from v6.tools.layer import CAP_TOKENS, CHARS_PER_TOKEN, PREVIEW_LINES

ENTRY = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
V5_AGENT = os.environ.get("V6_REPLAY_V5_AGENT", os.path.join(
    ENTRY, "v5/runs/score/20261130-071920-paid-mv/mv-conveyance-study/attempt1/jobs/dev/"
    "mv-conveyance-study__ufWW9Vo/agent"))


def step(n: int, results: list[str], said: str = "") -> list[dict]:
  """One step: an assistant message (saying `said`) asking for len(results) tool calls, and their results."""
  calls = [{"id": f"s{n}t{k}", "type": "function", "function": {"name": "read", "arguments": "{}"}}
           for k in range(len(results))]
  return [{"role": "assistant", "content": said or f"thinking at step {n}", "tool_calls": calls}] + \
         [{"role": "tool", "tool_call_id": f"s{n}t{k}", "content": r} for k, r in enumerate(results)]


def replay(builder: ContextBuilder, opening: FixedOpening, steps: list[list[dict]]) -> list:
  """One build per step, the conversation growing by a step each time (as in a run)."""
  conversation, builds = [], []
  for n, s in enumerate(steps, 1):
    conversation += s
    builds.append(builder.build(opening, conversation, json.dumps({"step": n}), f"summary at step {n}"))
  return builds


def check_invariants(test: unittest.TestCase, builds: list, limit: int) -> None:
  """What every replay must show (PRD-7's acceptance criteria)."""
  previous = None
  for n, b in enumerate(builds):
    # No request over the limit; the opening identical; state and summary last.
    test.assertLessEqual(b.size_tokens, limit, f"build {n}")
    test.assertEqual(b.messages[0], builds[0].messages[0])
    test.assertEqual(b.instructions, builds[0].instructions)
    test.assertTrue(b.messages[-1]["content"].startswith("# state.json"))

    # Every tool call has its result (or stub); the model's messages are never cut.
    ids = {c["id"] for m in b.messages if m.get("role") == "assistant" for c in m.get("tool_calls") or []}
    results = {m["tool_call_id"] for m in b.messages if m.get("role") == "tool"}
    test.assertEqual(ids, results, f"build {n}")
    test.assertTrue(all(not m["content"].startswith("[older") for m in b.messages if m.get("role") == "assistant"))

    # Stable: with no new cut, the previous request (without its state) is the start of this one.
    if previous is not None and not b.cuts:
      test.assertEqual(previous.messages[:-1], b.messages[:len(previous.messages) - 1], f"build {n}")
    previous = b


class ContextBuilderTest(unittest.TestCase):

  def opening(self):
    return FixedOpening(instructions="Work in code.", task_instruction="Do the task." * 50,
                        file_overview="a.pdf | pdf", memory_schema="tables ...",
                        tools=[{"type": "function", "function": {"name": "read"}}])

  def test_under_the_limit_nothing_is_cut(self):
    builds = replay(ContextBuilder(limit_tokens=100_000), self.opening(), [step(n, ["short"] * 3) for n in range(10)])
    self.assertEqual(sum(len(b.cuts) for b in builds), 0)
    check_invariants(self, builds, 100_000)

  def test_cuts_are_rare_and_large_and_stay_cut(self):
    # Capped results (6,000 characters), three a step, against a limit with the real limit's proportions.
    big = "x" * 6000
    builds = replay(ContextBuilder(limit_tokens=60_000), self.opening(), [step(n, [big] * 3) for n in range(40)])
    check_invariants(self, builds, 60_000)
    cutting = [n for n, b in enumerate(builds) if b.cuts]
    self.assertLess(len(cutting), len(builds) / 3)                    # rare: not on almost every call
    self.assertTrue(all(len(builds[n].cuts) >= 3 for n in cutting))   # large: several results at once
    for b in builds:                                                  # the last two steps in full
      self.assertNotIn("[older", json.dumps(b.messages[-7:-1]))

  def test_when_stubs_are_not_enough_the_oldest_steps_are_dropped_and_said(self):
    # Long model messages are never cut, so stubbing results cannot bring the request under the limit.
    builds = replay(ContextBuilder(limit_tokens=20_000, keep_steps=2), self.opening(),
                    [step(n, ["r"], said="z" * 9000) for n in range(12)])
    self.assertTrue(any(c.kind == "drop" for b in builds for c in b.cuts))
    self.assertTrue(all(c.reason for b in builds for c in b.cuts))
    self.assertTrue(all(b.size_tokens <= 20_000 for b in builds))

  def test_the_estimate_is_calibrated_on_the_last_real_count(self):
    # A request whose reasoning fields fill most of its characters but count little: the real count (given by the
    # gateway) sets tokens per character, and the next estimate follows it with the 10% margin.
    builder = ContextBuilder(limit_tokens=100_000)
    conversation = step(1, ["r"], said="hello")
    conversation[0]["reasoning_content"] = "y" * 40_000
    first = builder.build(self.opening(), conversation, "{}", "")
    self.assertGreater(first.size_tokens, 10_000)              # characters / 4: about 11,000
    builder.observe(4_000)                                     # the gateway counted 4,000
    again = builder.build(self.opening(), conversation, "{}", "")
    self.assertAlmostEqual(again.size_tokens, 4_400, delta=50)

  @unittest.skipUnless(os.path.isdir(V5_AGENT), "v5's paid-run files are not on this machine")
  def test_replaying_v5_paid_run(self):
    opening, steps = v5_conversation(V5_AGENT)
    builder = ContextBuilder()
    builds = replay(builder, opening, steps)
    check_invariants(self, builds, 100_000)
    cutting = [n for n, b in enumerate(builds) if b.cuts]
    print(f"\nv5 replay: {len(steps)} steps, {sum(len(s) - 1 for s in steps)} tool results; largest request "
          f"{max(b.size_tokens for b in builds):,} tokens; cuts at builds {cutting} "
          f"({sum(len(b.cuts) for b in builds)} results stubbed)")
    self.assertLess(len(cutting), len(builds) / 3)


def v5_conversation(agent: str) -> tuple[FixedOpening, list[list[dict]]]:
  """v5's Nov 30 paid run as v6 would have seen it: its opening, and per working step (fold calls left out) the
  tool calls it made, each result capped by v6's tool layer.

  The calls' tool results come from trajectory.json in order; ple-harness.txt says where each model call ended
  (a models.jsonl write), so the commands between two ends belong to the call that ended first."""
  with open(os.path.join(agent, "v5", "r1-requirements.json")) as f:
    snapshot = json.load(f)
  opening = FixedOpening(instructions=snapshot[0], task_instruction=snapshot[1]["content"], file_overview="",
                         memory_schema="", tools=[])
  with open(os.path.join(agent, "trajectory.json")) as f:
    trajectory = json.load(f)
  results = []
  for s in trajectory["steps"]:
    contents = {r.get("source_call_id"): r.get("content") or "" for r in (s.get("observation") or {}).get("results", [])}
    results += [contents.get(c["tool_call_id"], "") for c in s.get("tool_calls") or [] if c["function_name"] == "exec"]
  with open(os.path.join(agent, "v5", "models.jsonl")) as f:
    labels = [json.loads(line)["label"] for line in f]

  # Commands per model call: those after its end and before the next call's end.
  per_call, current, n = [[] for _ in labels], None, 0
  with open(os.path.join(agent, "ple-harness.txt")) as f:
    for line in f:
      if line.startswith("write_file") and "models.jsonl" in line:
        current = 0 if current is None else current + 1
      elif line.startswith("exec ") and current is not None:
        per_call[min(current, len(labels) - 1)].append(results[n])
        n += 1
      elif line.startswith("exec "):
        n += 1   # before the first call: the harness's own preparation
  cap = CAP_TOKENS * CHARS_PER_TOKEN
  capped = lambda r: r if len(r) <= cap else "\n".join(r.splitlines()[:PREVIEW_LINES])[:cap - 200] + \
      f"\n[... {len(r):,} characters in total; the full result is saved at artifacts/x.txt]"
  steps = [step(k, [capped(r) for r in rs]) for k, (label, rs) in enumerate(zip(labels, per_call))
           if "fold" not in label and rs]
  return opening, steps


if __name__ == "__main__":
  unittest.main()
