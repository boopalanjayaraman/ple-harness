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

"""Harness v6 (self-contained: it uses nothing outside this folder): the control harness (plan, work, check),
unchanged, over v5's model access layer, for cost tracking: dollars counted after every call with thinking counted as
output, a dollar limit, and the raw token counts in the local log.

| file              | holds |
|-------------------|-------|
| harness.py        | the control harness: planner, worker, verifier and fix rounds (`solve`) |
| models.py         | the model access layer (from v5): `Models.call(ModelRequest) -> ModelReply` |
| model_logger.py   | the model layer's logging (from v5): usage reports, the local counts log |
| test_model.py     | the test model (from v5): prepared answers, no network |
| call_trace.py     | dev runs only: every call's full request and reply, for the run log viewer (run-log-viewer/FORMAT.md) |
| entities/         | the model layer's data types, one per file |
| replay_free.json  | the test model's answers for a free run |
| devtools/         | run on our machine only: score.py (local scoring), upload_langfuse.py (send dev-run traces to Langfuse) |
| tests/            | offline tests with the test model |
"""
