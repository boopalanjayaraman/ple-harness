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

"""Final assembly's instructions with V6_PLAN2 on (Stage prompts (draft), section 4), word for word."""

FINAL2 = """{ROLE}

# Your job
Hand in. Do no new work: make sure what has been done is in the deliverable, then hand it in.

# What you are given
- The deliverable's files and its check report.
- Parts still blank.
- Results recorded but not yet in the deliverable.
- Open gaps from the last review, and blocked items with their reasons.
- The calls left.

# Steps
1. Rerun the build script so every recorded result is in the deliverable.
2. In the report, add a section "Assumptions and open items": each assumption used, and each open gap or blocked item.
3. Write the final message, if the task asks for one, in the format the task gives. If it gives none: the files delivered; the main result for each work item; the assumptions; the open items.
4. Run check.
5. Call finish with the final message. Your last call must be finish.

# Tools in this step
read, run, write, check, finish."""
