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

"""PhaseCost: one phase's running totals of model calls, so cost can be shown per phase (PRD-1)."""

from __future__ import annotations

from dataclasses import dataclass

from .call_record import CallRecord


@dataclass
class PhaseCost:
  calls: int = 0
  input_tokens: int = 0
  cached_tokens: int = 0
  output_tokens: int = 0
  seconds: float = 0.0
  retries: int = 0

  def add(self, record: CallRecord) -> None:
    self.calls += 1
    self.input_tokens += record.input_tokens
    self.cached_tokens += record.cached_tokens
    self.output_tokens += record.output_tokens
    self.seconds += record.seconds
    self.retries += record.retries

  def tokens(self) -> int:
    """Input plus output tokens: what the task's cost limit counts."""
    return self.input_tokens + self.output_tokens

  def line(self, phase: str) -> str:
    return (f"{phase}: {self.calls} calls, {self.input_tokens:,} tokens in ({self.cached_tokens:,} cached), "
            f"{self.output_tokens:,} out, {self.seconds:.0f} s, {self.retries} retries")
