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

"""parse_review: a submit_review call's arguments read into a SubmittedReview, with every problem of shape (V6_PLAN2).

Decisions:
  - The keys the review prompt's output names, with their types. A gap's kind is one of the prompt's seven.
  - "pass" only with no gaps, and "gaps" only with at least one, as the prompt says.
  - Gap ids are unique; a gap with an empty where, problem or fix can't be worked, so it is a shape problem.
"""

from __future__ import annotations

from typing import Any

from .entities import ReviewGap, SubmittedReview
from .plan2_shape import objects, strings

VERDICTS = ("pass", "gaps")
GAP_KINDS = ("missing part", "wrong value", "untraced number", "requirement not met", "register", "finding", "report")
NEEDED = ("id", "where", "problem", "fix")


def parse_review(args: dict[str, Any]) -> tuple[SubmittedReview | None, list[str]]:
  """The review, or None with the reasons its shape is wrong."""
  problems: list[str] = []
  # 1. The verdict and the checks.
  verdict = str(args.get("verdict", "")).strip().lower()
  if verdict not in VERDICTS:
    problems.append('verdict: "pass" or "gaps"')
  checked = strings(args.get("checked"), "checked", problems)

  # 2. Each gap: its fields, its kind, a unique id.
  gaps, seen = [], set()
  for n, raw in enumerate(objects(args.get("gaps"), "gaps", problems)):
    gap = ReviewGap(**{name: str(raw.get(name, "") or "").strip() for name in ReviewGap.__dataclass_fields__})
    where = f"gaps[{n}] ({gap.id or 'no id'})"
    problems += [f"{where}: {name} is empty" for name in NEEDED if not getattr(gap, name)]
    if gap.kind not in GAP_KINDS:
      problems.append(f"{where}: kind must be one of: {', '.join(GAP_KINDS)}")
    if gap.id in seen:
      problems.append(f"{where}: the id is used twice")
    seen.add(gap.id)
    gaps.append(gap)

  # 3. The verdict agrees with the gaps.
  if verdict == "pass" and gaps:
    problems.append('verdict "pass" only when the gaps list is empty')
  if verdict == "gaps" and not gaps and "gaps" not in [p.split(":")[0] for p in problems]:
    problems.append('verdict "gaps" needs at least one gap')
  if problems:
    return None, problems
  return SubmittedReview(verdict=verdict, gaps=gaps, checked=checked), []
