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

"""The file overview: one short line per file, from the documents table, for the fixed opening of every call."""

from __future__ import annotations

from ..memory.memory import Memory


def make_overview(memory: Memory, max_tokens: int) -> str:
  """Path, type, pages, title, revision and date, status (possibly superseded), per file; within max_tokens (folders
  summarised by counts when over)."""
  raise NotImplementedError
