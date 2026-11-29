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

"""Harness v5 (self-contained: it uses nothing outside this folder): phases with a fresh-eyes review and rounds (PRD-2), over one model access layer (PRD-1).

| file              | holds |
|-------------------|-------|
| orchestrator.py   | the run: phases, rounds, keeping the best, the final check, the final message (`solve`) |
| prepare.py        | Prepare: file list, text and index, guessed deliverables, placeholders (no model) |
| phases.py         | each model phase's instructions, tools, thinking level, time share and "done when" check |
| loop.py           | one phase's back-and-forth between the model and its tools |
| review.py         | the fresh-eyes reviewer |
| context.py        | keeping the model's memory small |
| state.py          | the run's records and the helpers to reach the task container |
| models.py         | the model access layer: `Models.call(ModelRequest) -> ModelReply` |
| model_logger.py   | the model layer's logging: usage reports, the local counts log |
| test_model.py     | the test model: prepared answers, no network |
| entities/         | the data types, one per file |
| tools/            | the tools, one file per group |
| engkit.py         | the document extractor, run in the task container (v5's own copy of common/engkit.py) |
| devtools/         | run on our machine only: score.py (local scoring, PRD-3), upload_logs.py (dev logs to the cloud) |
| tests/            | offline tests with the test model |
"""
