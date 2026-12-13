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

"""The `submit_review` tool: the review's whole output in one call (V6_PLAN2 on): a verdict, the gaps, the checks made.

Decisions:
  - Code checks the review's shape (loop/review2_shape.py); a review of the wrong shape is refused with every problem.
  - A review of the right shape ends the review: the loop reads it from the tool context and turns each new gap into a
    fix item.
  - Offered only in the review with V6_PLAN2 on (the tool layer refuses it elsewhere).
"""

from __future__ import annotations

from typing import Any

from .entities import ToolContext, ToolOutput, ToolSpec

from ..loop.review2_shape import parse_review

SPEC = ToolSpec(name="submit_review", description="Submit the review in one call: the verdict, the gaps and the "
                "checks made, in the structure the instructions give.",
                fields={"verdict": ("string", "pass or gaps"),
                        "gaps": ("array", "[{id, where, kind, work_item, problem, evidence, fix}]"),
                        "checked": ("array", "one line per check, with what you found")},
                required=["verdict", "gaps", "checked"])


async def run(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
  # 1. Its shape; refused whole when wrong.
  review, problems = parse_review(args)
  if review is None:
    return ToolOutput(text="", ok=False, error="the review was not taken; fix its shape and submit it again: "
                      + "; ".join(problems[:20]), error_key="submit_review")

  # 2. Taken: the loop reads it when the review ends.
  ctx.submitted_review = review
  return ToolOutput(text=f"review taken: {review.verdict}, {len(review.gaps)} gaps", finished=True,
                    error_key="submit_review")
