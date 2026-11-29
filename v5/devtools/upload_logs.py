#!/usr/bin/env python3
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

"""Upload the dev logs (each trial's agent/v5/models.jsonl) of a run folder to Google Cloud Logging (PRD-1).

  uv run --with google-cloud-logging python v5/devtools/upload_logs.py v5/runs/score/<run> --project <gcp-project>

Run on this machine after dev runs; the harness itself can reach only the model. Credentials come from
`gcloud auth application-default login`.
"""

import argparse
import json
import pathlib

from google.cloud import logging as gcl

ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
ap.add_argument("run", type=pathlib.Path)
ap.add_argument("--project", required=True)
a = ap.parse_args()
logger = gcl.Client(project=a.project).logger("ple-harness-v5")
n = 0
with logger.batch() as batch:
  for f in a.run.rglob("agent/v5/models.jsonl"):
    task = f.parents[2].name.split("__")[0]
    for line in f.read_text().splitlines():
      batch.log_struct(json.loads(line), labels={"run": a.run.name, "task": task})
      n += 1
print(f"uploaded {n} entries")
