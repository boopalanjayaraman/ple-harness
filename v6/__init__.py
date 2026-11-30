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

"""Harness v6, being rebuilt (self-contained: it uses nothing outside this folder, and never imports from v5).

The control-harness copy that was here is kept at the git tag v6-control-copy. What is here now are starting points:

| file              | holds |
|-------------------|-------|
| models.py         | the model access layer (from v5): `Models.call(ModelRequest) -> ModelReply` |
| model_logger.py   | the model layer's logging (from v5): usage reports, the local counts log |
| test_model.py     | the test model (from v5): prepared answers, no network |
| call_trace.py     | dev runs only: every call's full request and reply (run-log-viewer/FORMAT.md) |
| entities/         | the model layer's data types, one per file |
| session.py        | the platform's session, typed (from v5) |
| engkit.py         | the document index, search and text extractor, run in the task container (from v5) |
| devtools/         | run on our machine only: score.py (v6's copy of the scoring tool; the shared one is devtools/score.py at the top), upload_langfuse.py (send dev-run traces to Langfuse) |
| tests/            | local_session.py: a stand-in session for offline tests |

There is no `solve` yet: HARNESS=v6 does not run until the new build adds one.
"""
