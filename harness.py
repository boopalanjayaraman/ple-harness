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

"""The ple-harness entry: `serve.py` serves `solve()` over the PLE serve protocol.

`solve` runs the harness version the `HARNESS` setting names:
- unset: the control harness (`control/harness.py`, plan-work-verify; Arm A);
- `v3`: the task-graph harness (`v3/pipeline.py`);
- `v4`: the staged pipeline (`v4/pipeline.py`);
- `v5`: phases with a fresh-eyes review and rounds (`v5/orchestrator.py`);
- `v6`: one model in one loop, working through code and files (`v6/harness.py`; the earlier v6 is at tag v6-control-copy);
- `v7`: the slim harness: the control's loop with the intake module, a money limit, a finish gate and app tools
  (`v7/harness.py`).

Shared code lives in `common/`: the model settings and call helpers (`llm.py`), document extraction run in the task
container (`engkit.py`), and the extraction helpers (`rulekit.py`).
"""

import os

HARNESS = os.environ.get("HARNESS", "")


async def solve(session):
  """Runs the selected harness version on one task session and returns its final message."""
  # pylint: disable=import-outside-toplevel
  if HARNESS == "v3":
    from v3 import pipeline
    return await pipeline.solve(session)
  if HARNESS == "v4":
    from v4 import pipeline
    return await pipeline.solve(session)
  if HARNESS == "v5":
    from v5 import orchestrator
    return await orchestrator.solve(session)
  if HARNESS == "v6":
    from v6 import harness as v6
    return await v6.solve(session)
  if HARNESS == "v7":
    from v7 import harness as v7
    return await v7.solve(session)
  from control import harness as control
  return await control.solve(session)
