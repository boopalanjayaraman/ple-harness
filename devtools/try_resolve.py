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

"""Dev tool: try the harness's cited-name resolution (v6/loop/resolve.py) with the real model on a real dev task's
files, outside a task run. Never part of the submission.

  python3 devtools/try_resolve.py <run's memory.db> [--names 60]
  (needs MODEL_PROXY_KEY and the kit's model proxy at http://127.0.0.1:4000, as devtools/score.py's runs have)

What it does:
  1. Takes citation-like names (standards, codes, guide specifications, regulations) from the governing and current
     documents' text in the run's memory, each with the passage that cites it, as requirements' cites would give them.
  2. Sends them and the task's real file list to the model in the one-pass request the harness makes.
  3. Compares each answer with an independent check: whether the name's number appears in a file's path or title.
     Agreements are counted; every disagreement is listed to be judged by reading the file titles.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from v6.loop import resolve  # noqa: E402  pylint: disable=wrong-import-position
from v6.memory.memory import Memory  # noqa: E402  pylint: disable=wrong-import-position

CITED = re.compile(r"\b(UFC\s?\d-\d{3}-\d{2}|UFGS\s?\d{2}\s?\d{2}\s?\d{2}(?:\.\d+)?|EP\s?\d{4}-\d-\d+|ER\s?\d{4}-\d-\d+|"
                   r"UFS\s?\d-\d{3}-\d{2}|NFPA\s?\d+|IEEE\s?C?\d+(?:\.\d+)*|\d{2}\s?CFR\s?\d+(?:\.\d+)?|ASTM\s?[A-Z]\d+)", re.I)


def digits(text: str) -> str:
  return "".join(re.findall(r"\d+", text))


def names_from(memory: Memory, limit: int) -> list[tuple[str, str, list[str]]]:
  """(name, the passage that cites it, files whose path or title holds its number): every name with a file first,
  then names without one, up to the limit."""
  documents = memory.conn.execute("SELECT path, title FROM documents").fetchall()
  found: dict[str, tuple[str, str]] = {}
  for (text,) in memory.conn.execute("SELECT p.text FROM pages p JOIN documents d ON d.id = p.document_id "
                                     "WHERE d.status IN ('governing', 'current')"):
    for match in CITED.finditer(text or ""):
      name = re.sub(r"\s+", " ", match.group())
      if resolve.same(name) not in found:
        found[resolve.same(name)] = (name, " ".join(text[max(0, match.start() - 120):match.end() + 60].split()))
  rows = []
  for name, context in found.values():
    number = digits(name)
    expected = [p for p, t in documents if number and len(number) >= 4 and
                (number in digits(p) or number in digits(t or ""))]
    rows.append((name, context, expected))
  rows.sort(key=lambda r: (not r[2], r[0]))
  return rows[:limit]


def ask(text: str) -> tuple[str, dict]:
  """One call through the kit's model proxy, as the harness makes it (high thinking, no tools)."""
  body = json.dumps({"model": "gemini-4-argon", "reasoning_effort": "high", "max_completion_tokens": 16000,
                     "messages": [{"role": "system", "content": resolve.INSTRUCTIONS},
                                  {"role": "user", "content": text}]}).encode()
  request = urllib.request.Request("http://127.0.0.1:4000/v1/chat/completions", data=body, headers={
      "Content-Type": "application/json", "Authorization": f"Bearer {os.environ['MODEL_PROXY_KEY']}"})
  with urllib.request.urlopen(request, timeout=900) as reply:
    data = json.loads(reply.read())
  return data["choices"][0]["message"].get("content") or "", data.get("usage") or {}


def main() -> int:
  ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
  ap.add_argument("memory_db")
  ap.add_argument("--names", type=int, default=resolve.MAX_NAMES)
  args = ap.parse_args()

  # 1. A copy of the run's memory, the names with their context, and the file list.
  folder = tempfile.mkdtemp()
  shutil.copy(args.memory_db, os.path.join(folder, "memory.db"))
  memory = Memory.open(folder)
  rows = names_from(memory, args.names)
  text = resolve.request_text([(n, c) for n, c, _ in rows], resolve.file_list(memory))

  # 2. The model's answer.
  started = time.monotonic()
  reply, usage = ask(text)
  answer = {resolve.same(a.get("name")): a for a in resolve.read_answer(reply)}
  titles = dict(memory.conn.execute("SELECT path, title FROM documents").fetchall())

  # 3. Compared with the independent check.
  counts: dict[str, int] = {}
  listed = []
  for name, _, expected in rows:
    given = answer.get(resolve.same(name), {})
    file = str(given.get("file") or "(left out)")
    if expected and file in expected:
      kind = "agree: file"
    elif not expected and file == "not provided":
      kind = "agree: not provided"
    elif file not in titles and file != "not provided":
      kind = "answer is not a listed file"
    elif expected and file == "not provided":
      kind = "model says not provided; check found a file"
    elif not expected:
      kind = "model found a file; check found none"
    else:
      kind = "different files"
    counts[kind] = counts.get(kind, 0) + 1
    if not kind.startswith("agree"):
      listed.append(f"- {name}: model -> {file} ({titles.get(file, '')}); check -> {expected or 'none'}; "
                    f"reason: {given.get('reason', '')}")
  print(f"{len(rows)} names, {sum(1 for r in rows if r[2])} with a file by the check; "
        f"{time.monotonic() - started:.0f} s; usage {usage}")
  print("counts:", json.dumps(counts))
  print("\n".join(listed))
  return 0


if __name__ == "__main__":
  sys.exit(main())
