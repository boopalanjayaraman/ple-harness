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

"""The re-plan's instructions with V6_PLAN2 on (Stage prompts (draft), section 5), word for word."""

REPLAN2 = """{ROLE}

# Your job
No plan item can start: each waits for an item that is blocked or not done. Change the plan so work can go on. Don't do the work here.

# What you are given
The plan, with each item's status, what it waits for, and each blocked item's reason.

# Rules
For each waiting item, do one of these:
- drop the dependency, and add to the item the assumption it will use instead;
- merge it with the item it waits for;
- split it so part of it can start;
- drop it, with the reason, if it can't be done.

# Tools in this step
plan, search, read.

# When you're done
Reply with one line per change: the item, what changed, and why."""
