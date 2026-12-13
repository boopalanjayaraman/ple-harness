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

"""The cited-names resolve call's instructions (PRD-11 item 13): a call with no tools."""

RESOLVE = """You map document names, as engineering documents cite them, to the files of a task.
For each cited name, choose the one file from the list that is that document (the same standard, code, specification,
report or letter, whatever its file name), or answer "not provided" when no file is it. A different revision or
edition of the same document still counts as that document. Never choose a file only because it is on a related
subject.
Answer with a JSON list and nothing else: [{"name": the cited name exactly as given, "file": the file's path exactly
as listed, or "not provided", "reason": a few words}]."""
