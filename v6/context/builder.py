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

"""ContextBuilder: the context builder's contract (PRD-7).

Order of every request: the fixed opening (identical byte for byte, so it is cached); the conversation, with older
tool results cut; then state.json and summary.md last (they change every step).

Decisions:
  - Cutting is done by code, never by asking the model: when the request would pass the limit (100,000 tokens to
    start), the oldest tool results are replaced by one-line stubs until it is under the target (about 70% of the
    limit), so cuts are rare and large.
  - Never cut: the fixed opening, the model's own messages, the last two steps in full, state and summary.
  - A tool call and its result are always kept or stubbed together.
  - Stable cuts: once stubbed, a result stays stubbed in every later request (the builder remembers its stubs).
  - Still too long after every allowed stub (rare): drop the oldest whole steps, which summary.md covers.
  - The conversation record itself is never changed; the builder only decides what goes into each request.
"""

from __future__ import annotations

from typing import Any

from .entities import BuiltRequest, FixedOpening


class ContextBuilder:

  def __init__(self, limit_tokens: int = 100_000, target_share: float = 0.70, keep_steps: int = 2,
               count_tokens: Any = None):
    """count_tokens: the models part's token count, if it has one; else about 4 characters per token, with a margin."""
    raise NotImplementedError

  def build(self, opening: FixedOpening, conversation: list[dict[str, Any]], state_json: str,
            summary_md: str) -> BuiltRequest:
    """The request for the next call: messages in order, its estimated size, and the cuts made for it."""
    raise NotImplementedError
