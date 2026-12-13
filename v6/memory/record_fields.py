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

"""The fields each record kind takes, as the model is told them in the fixed opening of every call (the v6 design:
in the Dec 2 run, 25 of 44 refusals were records with guessed field names, or an id on a new record).

Decision: written out by hand, one block per kind with a short example, so it reads as guidance; a test keeps it in
step with the entities (every field of every kind is named here).
"""

from ..prompts.record_fields import RECORD_FIELDS  # pylint: disable=unused-import  (the text, in prompts/)
