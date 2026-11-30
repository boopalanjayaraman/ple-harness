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

"""MessageEntry: one distinct message, stored once (dev runs only)."""

from dataclasses import dataclass
from typing import Any


@dataclass
class MessageEntry:
  message_id: str                 # made from the message's exact JSON text
  message: dict[str, Any]         # in the chat format sent (role, content, tool_calls, tool_call_id ...)
