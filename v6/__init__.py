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

"""Harness v6, being rebuilt: one model in one loop, working through code and files (the v6 single-loop design).
Self-contained: it imports nothing from outside this folder (the competition image keeps only the entry), and never
from v5. The control-harness copy that was here is kept at the git tag v6-control-copy.

| folder or file    | holds |
|-------------------|-------|
| harness.py        | the loop: start (intake, seeded precedence item), calls and tools, last chance, hand-in, the same end (`solve`) |
| instructions.py   | the instructions every call opens with |
| replay_loop.json  | the test model's answers for a free run |
| runlog/           | the run log contract (PRD-9): FORMAT.md, the writer, the reader, the record classes |
| memory/           | working memory (PRD-5): memory.db and its views; the bridges and the script helper for the task container |
| intake/           | intake and index (PRD-4): every task file into memory, the file overview; one converter per file type |
| tools/            | the tool layer (PRD-6): one tool per file, run, capped, logged and failure-handled by layer.py |
| context/          | the context builder (PRD-7): the request for every call, cut by code |
| deliverables/     | deliverable preparation (PRD-8): spec, check, packaging, final message; writers later |
| models.py         | the model access layer (PRD-1, from v5): `Models.call(ModelRequest) -> ModelReply` |
| model_logger.py   | the model layer's logging (from v5): usage reports, the local counts log |
| test_model.py     | the test model (from v5): prepared answers, no network |
| entities/         | the model layer's data types, one per file |
| session.py        | the platform's session, typed (from v5) |
| engkit.py         | v5's document index, search and text extractor (a starting point for intake) |
| devtools/         | run on our machine only: score.py (v6's earlier copy), upload_langfuse.py |
| tests/            | offline tests |

"""
