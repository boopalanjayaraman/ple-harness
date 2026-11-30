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

"""Reads a run log of any format version into a RunLogContents (for the viewer and the tests)."""

from __future__ import annotations

from .entities import RunLogContents


def read_log(path: str) -> RunLogContents:
  """Every record of a log file, by type. An unreadable line (a run cut short) is counted, not fatal."""
  raise NotImplementedError


def rebuild_request(contents: RunLogContents, call_id: str) -> list[dict]:
  """The exact message list a call sent, rebuilt from the stored messages (dev logs only)."""
  raise NotImplementedError
