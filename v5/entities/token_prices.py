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

"""TokenPrices: the model's price for each token type, in US dollars per million tokens."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class TokenPrices:
  input: float = 0.0    # input tokens not read from the cache
  cached: float = 0.0   # input tokens read from the cache
  output: float = 0.0

  @classmethod
  def parse(cls, text: str) -> TokenPrices:
    """Reads "input=2,cached=0.2,output=10" (missing types cost 0)."""
    prices = cls()
    for part in (text or "").split(","):
      name, _, value = part.partition("=")
      if name.strip() in ("input", "cached", "output") and value.strip():
        setattr(prices, name.strip(), float(value))
    return prices

  def is_set(self) -> bool:
    return any((self.input, self.cached, self.output))

  def dollars(self, input_tokens: int, cached_tokens: int, output_tokens: int) -> float:
    """What one call cost. The input count includes the cached tokens, so the uncached part is the difference."""
    uncached = input_tokens - cached_tokens
    return (uncached * self.input + cached_tokens * self.cached + output_tokens * self.output) / 1_000_000
